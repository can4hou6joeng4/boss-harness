use std::io::{Read, Write};
use std::path::PathBuf;
use std::process::{Child, ChildStdin, Command, Stdio};
use std::sync::mpsc::{self, Receiver, Sender, SyncSender};
use std::thread::{self, JoinHandle};
use std::time::{Duration, Instant};

use cpui::{App, AppControl, Options, Ui, Waker, Window};
use serde_json::{Value, json};

const MAX_FRAME_BYTES: usize = 8 * 1024 * 1024;
const REQUEST_TIMEOUT: Duration = Duration::from_secs(3);
const SHUTDOWN_TIMEOUT: Duration = Duration::from_secs(1);
const FRAME_QUEUE_CAPACITY: usize = 1;
const STDERR_CHUNK_BYTES: usize = 8192;

#[derive(Clone, Debug)]
enum ConnectionState {
    Starting,
    Ready { threads: Vec<ThreadRow> },
    Failed(String),
    Stopped,
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct ThreadRow {
    id: String,
    title: String,
}

enum WorkerCommand {
    SetWaker(Waker),
    Reconnect,
    RefreshThreads,
    Shutdown,
}

enum UiEvent {
    State(ConnectionState),
}

struct HarnessProcess {
    child: Child,
    stdin: Option<ChildStdin>,
    stdout: Receiver<Result<Value, String>>,
    next_id: u64,
}

impl HarnessProcess {
    fn spawn() -> Result<Self, String> {
        let python = std::env::var_os("BOSS_HARNESS_PYTHON").unwrap_or_else(|| "python3".into());
        let project_root = PathBuf::from(env!("CARGO_MANIFEST_DIR"))
            .ancestors()
            .nth(2)
            .ok_or_else(|| "无法定位项目目录".to_owned())?
            .to_path_buf();
        let python_path = std::env::var_os("BOSS_HARNESS_PYTHONPATH")
            .map(PathBuf::from)
            .unwrap_or_else(|| project_root.join("harness/src"));
        let python_path = if python_path.is_absolute() {
            python_path
        } else {
            std::env::current_dir()
                .map_err(|_| "无法解析 Harness 模块路径".to_owned())?
                .join(python_path)
        };
        let workspace = std::env::var_os("BOSS_HARNESS_WORKSPACE")
            .map(PathBuf::from)
            .unwrap_or_else(|| project_root.clone());
        let workspace = if workspace.is_absolute() {
            workspace
        } else {
            std::env::current_dir()
                .map_err(|_| "无法解析 Harness 工作目录".to_owned())?
                .join(workspace)
        };
        if !workspace.is_dir() {
            return Err("Harness 工作目录不可用".into());
        }
        let mut command = Command::new(python);
        command
            .args([
                "-m",
                "boss_harness",
                "--listen",
                "stdio://",
                "--provider",
                "none",
            ])
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::piped())
            .current_dir(workspace);
        command.env("PYTHONPATH", python_path);
        let child = command
            .spawn()
            .map_err(|error| format!("启动 Harness 失败：{error}"))?;
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let mut process = Self {
            child,
            stdin: None,
            stdout: receiver,
            next_id: 1,
        };
        let stdin = process
            .child
            .stdin
            .take()
            .ok_or_else(|| "Harness stdin 不可用".to_owned())?;
        let stdout = process
            .child
            .stdout
            .take()
            .ok_or_else(|| "Harness stdout 不可用".to_owned())?;
        let stderr = process
            .child
            .stderr
            .take()
            .ok_or_else(|| "Harness stderr 不可用".to_owned())?;
        process.stdin = Some(stdin);
        thread::Builder::new()
            .name("harness-rpc-reader".into())
            .spawn(move || read_frames(stdout, sender))
            .map_err(|error| format!("启动 RPC 读取线程失败：{error}"))?;
        thread::Builder::new()
            .name("harness-stderr-drain".into())
            .spawn(move || drain_stderr(stderr))
            .map_err(|error| format!("启动诊断读取线程失败：{error}"))?;
        Ok(process)
    }

    fn send(&mut self, frame: &Value) -> Result<(), String> {
        let mut encoded = serde_json::to_vec(frame).map_err(|_| "RPC 请求无法编码".to_owned())?;
        encoded.push(b'\n');
        if encoded.len() > MAX_FRAME_BYTES {
            return Err("RPC 请求超过 8 MiB 帧上限".into());
        }
        let stdin = self
            .stdin
            .as_mut()
            .ok_or_else(|| "Harness stdin 已关闭".to_owned())?;
        stdin
            .write_all(&encoded)
            .and_then(|_| stdin.flush())
            .map_err(|error| format!("写入 Harness RPC 失败：{error}"))
    }

    fn request(&mut self, method: &str, params: Value) -> Result<Value, String> {
        self.request_with_timeout(method, params, REQUEST_TIMEOUT)
    }

    fn request_with_timeout(
        &mut self,
        method: &str,
        params: Value,
        timeout: Duration,
    ) -> Result<Value, String> {
        let id = self.next_id;
        self.next_id += 1;
        self.send(&json!({"jsonrpc":"2.0", "id":id, "method":method, "params":params}))?;
        let frame = self
            .stdout
            .recv_timeout(timeout)
            .map_err(|_| format!("等待 Harness {method} 响应超时"))??;
        response_result(frame, id).map_err(|error| {
            if error == "rpc error" {
                format!("Harness {method} 请求失败")
            } else {
                error.to_owned()
            }
        })
    }

    fn notify(&mut self, method: &str, params: Value) -> Result<(), String> {
        self.send(&json!({"jsonrpc":"2.0", "method":method, "params":params}))
    }

    fn connect(&mut self) -> Result<Vec<ThreadRow>, String> {
        let initialize = self.request(
            "initialize",
            json!({
                "protocolVersion":"0.2.0",
                "clientInfo":{"name":"boss-harness-native","version":env!("CARGO_PKG_VERSION")},
                "capabilities":{"experimentalApi":false,"bidirectionalRequests":false}
            }),
        )?;
        if initialize["serverName"] != "boss-harness" || initialize["protocolVersion"] != "0.2.0" {
            return Err("Harness 身份或协议版本不匹配".into());
        }
        self.notify("initialized", json!({}))?;
        self.list_threads()
    }

    fn list_threads(&mut self) -> Result<Vec<ThreadRow>, String> {
        let response = self.request("thread/list", json!({"limit":30,"archived":false}))?;
        parse_thread_rows(&response)
    }

    fn stop(&mut self) {
        let _ = self.request_with_timeout("shutdown", json!({}), SHUTDOWN_TIMEOUT);
        self.stdin.take();
        let deadline = Instant::now() + Duration::from_secs(1);
        while Instant::now() < deadline {
            if self.child.try_wait().ok().flatten().is_some() {
                return;
            }
            thread::sleep(Duration::from_millis(40));
        }
        let _ = self.child.kill();
        let _ = self.child.wait();
    }
}

impl Drop for HarnessProcess {
    fn drop(&mut self) {
        self.stdin.take();
        if self.child.try_wait().ok().flatten().is_none() {
            let _ = self.child.kill();
            let _ = self.child.wait();
        }
    }
}

fn parse_thread_rows(response: &Value) -> Result<Vec<ThreadRow>, String> {
    let rows = response["threads"]
        .as_array()
        .ok_or_else(|| "Harness thread/list 响应缺少会话列表".to_owned())?;
    if rows.len() > 30 {
        return Err("Harness thread/list 响应超过请求数量".into());
    }
    rows.iter()
        .map(|row| {
            let id = row
                .get("id")
                .and_then(Value::as_str)
                .filter(|value| !value.is_empty() && value.len() <= 200)
                .ok_or_else(|| "Harness thread/list 返回无效会话标识".to_owned())?;
            let title = row
                .get("title")
                .and_then(Value::as_str)
                .filter(|value| value.chars().count() <= 500)
                .ok_or_else(|| "Harness thread/list 返回无效会话标题".to_owned())?;
            Ok(ThreadRow {
                id: id.to_owned(),
                title: title.to_owned(),
            })
        })
        .collect()
}

fn response_result(frame: Value, id: u64) -> Result<Value, &'static str> {
    if frame.get("jsonrpc").and_then(Value::as_str) != Some("2.0")
        || frame.get("id").and_then(Value::as_u64) != Some(id)
    {
        return Err("Harness 返回与当前请求不匹配的 JSON-RPC 帧");
    }
    match (frame.get("result"), frame.get("error")) {
        (Some(result), None) => Ok(result.clone()),
        (None, Some(_)) => Err("rpc error"),
        _ => Err("Harness 返回无效 JSON-RPC 响应"),
    }
}

fn read_frames(mut stdout: impl Read, sender: SyncSender<Result<Value, String>>) {
    let mut buffer = Vec::new();
    let mut chunk = [0_u8; 8192];
    loop {
        let count = match stdout.read(&mut chunk) {
            Ok(0) => break,
            Ok(count) => count,
            Err(error) => {
                let _ = sender.send(Err(format!("读取 Harness RPC 失败：{error}")));
                return;
            }
        };
        for byte in &chunk[..count] {
            if *byte == b'\n' {
                if buffer.is_empty() {
                    continue;
                }
                let frame = match serde_json::from_slice::<Value>(&buffer) {
                    Ok(frame) => frame,
                    Err(_) => {
                        let _ = sender.send(Err("Harness 返回无效 JSON-RPC 帧".into()));
                        return;
                    }
                };
                buffer.clear();
                if sender.send(Ok(frame)).is_err() {
                    return;
                }
            } else {
                if buffer.len() >= MAX_FRAME_BYTES - 1 {
                    let _ = sender.send(Err("Harness RPC 帧超过 8 MiB 上限".into()));
                    return;
                }
                buffer.push(*byte);
            }
        }
    }
    let message = if buffer.is_empty() {
        "Harness 连接已关闭"
    } else {
        "Harness 连接在 JSON-RPC 帧结束前关闭"
    };
    let _ = sender.send(Err(message.into()));
}

fn drain_stderr(mut stderr: impl Read) {
    let mut chunk = [0_u8; STDERR_CHUNK_BYTES];
    loop {
        match stderr.read(&mut chunk) {
            Ok(0) | Err(_) => return,
            Ok(_) => {}
        }
    }
}

fn worker(commands: Receiver<WorkerCommand>, events: Sender<UiEvent>) {
    let mut process: Option<HarnessProcess> = None;
    let mut waker = None;
    loop {
        let command = match commands.recv() {
            Ok(command) => command,
            Err(_) => break,
        };
        match command {
            WorkerCommand::SetWaker(value) => waker = Some(value),
            WorkerCommand::Reconnect => {
                if let Some(mut old) = process.take() {
                    old.stop();
                }
                let _ = events.send(UiEvent::State(ConnectionState::Starting));
                if let Some(waker) = &waker {
                    waker.wake();
                }
                let result = HarnessProcess::spawn()
                    .map(|child| {
                        process = Some(child);
                    })
                    .and_then(|()| process.as_mut().expect("created process").connect());
                match result {
                    Ok(threads) => {
                        let _ = events.send(UiEvent::State(ConnectionState::Ready { threads }));
                    }
                    Err(error) => {
                        process.take();
                        let _ = events.send(UiEvent::State(ConnectionState::Failed(error)));
                    }
                }
                if let Some(waker) = &waker {
                    waker.wake();
                }
            }
            WorkerCommand::Shutdown => {
                if let Some(mut child) = process.take() {
                    child.stop();
                }
                let _ = events.send(UiEvent::State(ConnectionState::Stopped));
                break;
            }
            WorkerCommand::RefreshThreads => {
                if let Some(child) = process.as_mut() {
                    match child.list_threads() {
                        Ok(threads) => {
                            let _ = events.send(UiEvent::State(ConnectionState::Ready { threads }));
                        }
                        Err(error) => {
                            process.take();
                            let _ = events.send(UiEvent::State(ConnectionState::Failed(error)));
                        }
                    }
                    if let Some(waker) = &waker {
                        waker.wake();
                    }
                }
            }
        }
    }
}

struct NativeApp {
    state: ConnectionState,
    commands: Sender<WorkerCommand>,
    events: Receiver<UiEvent>,
    initialized: bool,
    worker: Option<JoinHandle<()>>,
}

impl NativeApp {
    fn new() -> Self {
        let (command_tx, command_rx) = mpsc::channel();
        let (event_tx, event_rx) = mpsc::channel();
        let worker = thread::Builder::new()
            .name("harness-host".into())
            .spawn(move || worker(command_rx, event_tx))
            .expect("启动 Harness 宿主线程");
        Self {
            state: ConnectionState::Starting,
            commands: command_tx,
            events: event_rx,
            initialized: false,
            worker: Some(worker),
        }
    }
}

impl App for NativeApp {
    fn update(&mut self, app: &mut AppControl<'_>) {
        if !self.initialized {
            self.initialized = true;
            let _ = self.commands.send(WorkerCommand::SetWaker(app.waker()));
            let _ = self.commands.send(WorkerCommand::Reconnect);
        }
        while let Ok(event) = self.events.try_recv() {
            match event {
                UiEvent::State(state) => self.state = state,
            }
        }
    }

    fn ui(&mut self, ui: &mut Ui<'_>) {
        ui.column().p(28).gap(12).children(|ui| {
            ui.heading("BOSS Harness");
            ui.text("CPUI 原生桌面工作台");
            ui.separator();
            match &self.state {
                ConnectionState::Starting => {
                    ui.text("正在连接 Python Harness…");
                }
                ConnectionState::Ready { threads } => {
                    ui.text(format!("Harness 已连接 · {} 个会话", threads.len()));
                    if ui.button("刷新会话").clicked() {
                        let _ = self.commands.send(WorkerCommand::RefreshThreads);
                    }
                    if threads.is_empty() {
                        ui.text("暂无会话");
                    } else {
                        for thread in threads {
                            ui.text(&thread.title);
                        }
                    }
                }
                ConnectionState::Failed(message) => {
                    ui.text(message);
                }
                ConnectionState::Stopped => {
                    ui.text("Harness 已停止");
                }
            }
            if ui.button("重新连接").clicked() {
                let _ = self.commands.send(WorkerCommand::Reconnect);
            }
        });
    }

    fn close_requested(&mut self, _window: Window) -> bool {
        let _ = self.commands.send(WorkerCommand::Shutdown);
        true
    }
}

impl Drop for NativeApp {
    fn drop(&mut self) {
        let _ = self.commands.send(WorkerCommand::Shutdown);
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

fn main() -> Result<(), cpui::Error> {
    cpui::run(
        Options::new("BOSS Harness")
            .size(920.0, 640.0)
            .min_size(560.0, 420.0),
        NativeApp::new(),
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn frame_reader_accepts_fragmented_json_lines() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let input = b"{\"jsonrpc\":\"2.0\",\"id\":1}\n";
        let fragments = input.chunks(4).collect::<Vec<_>>().concat();
        let reader = thread::spawn(move || read_frames(&fragments[..], sender));
        let frame = receiver.recv().expect("frame").expect("valid JSON");
        assert_eq!(frame["id"], 1);
        assert!(receiver.recv().expect("EOF event").is_err());
        reader.join().expect("reader thread");
    }

    #[test]
    fn frame_reader_rejects_oversized_input() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        let input = vec![b'x'; MAX_FRAME_BYTES + 1];
        read_frames(&input[..], sender);
        let failure = receiver
            .recv()
            .expect("bounded-frame error")
            .expect_err("oversized frame");
        assert!(failure.contains("8 MiB"));
    }

    #[test]
    fn frame_reader_rejects_invalid_json() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        read_frames(&b"not-json\n"[..], sender);
        let failure = receiver
            .recv()
            .expect("JSON error")
            .expect_err("invalid frame");
        assert!(failure.contains("无效 JSON-RPC"));
    }

    #[test]
    fn frame_reader_rejects_truncated_final_frame() {
        let (sender, receiver) = mpsc::sync_channel(FRAME_QUEUE_CAPACITY);
        read_frames(&b"{\"jsonrpc\":\"2.0\",\"id\":1}"[..], sender);
        let failure = receiver
            .recv()
            .expect("truncation error")
            .expect_err("partial frame");
        assert!(failure.contains("帧结束前关闭"));
    }

    #[test]
    fn thread_list_projection_keeps_only_bounded_display_fields() {
        let response =
            json!({"threads":[{"id":"thread-1","title":"Backend role","cwd":"/private/path"}]});
        let rows = parse_thread_rows(&response).expect("valid thread list");
        assert_eq!(
            rows,
            vec![ThreadRow {
                id: "thread-1".into(),
                title: "Backend role".into()
            }]
        );
    }

    #[test]
    fn thread_list_projection_rejects_missing_or_oversized_fields() {
        assert!(parse_thread_rows(&json!({})).is_err());
        assert!(parse_thread_rows(&json!({"threads":[{"id":"","title":"title"}]})).is_err());
        assert!(
            parse_thread_rows(&json!({"threads":[{"id":"thread-1","title":"x".repeat(501)}]}))
                .is_err()
        );
        assert!(
            parse_thread_rows(
                &json!({"threads":vec![json!({"id":"thread-1","title":"title"}); 31]})
            )
            .is_err()
        );
    }

    #[test]
    fn response_router_rejects_notifications_and_other_request_ids() {
        assert!(response_result(json!({"jsonrpc":"2.0","method":"item/created"}), 1).is_err());
        assert!(response_result(json!({"jsonrpc":"2.0","id":2,"result":{}}), 1).is_err());
        assert_eq!(
            response_result(json!({"jsonrpc":"2.0","id":1,"result":{"ok":true}}), 1).unwrap()["ok"],
            true
        );
        assert!(
            response_result(
                json!({"jsonrpc":"2.0","id":1,"result":null,"error":{"code":-1}}),
                1
            )
            .is_err()
        );
    }
}
