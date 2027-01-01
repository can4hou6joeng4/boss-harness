use cpui::Ui;
use serde_json::Value;

use crate::skills::{
    MAX_ROOT_CHARS, MAX_SKILL_BYTES, ReadError, SkillBody, parse_skill_read, valid_descriptor,
};
use crate::{RpcError, accepts_event};

const MAX_EXISTING_ID_CHARS: usize = 200;
const MAX_CREATE_ID_CHARS: usize = 64;

const SKILL_CREATE_UNSUPPORTED: &str = "当前内核不支持创建技能";
const SKILL_CREATE_REJECTED_INVALID: &str = "创建被拒绝，请修改技能 id 或正文后重试";
const SKILL_CREATE_REJECTED_FAILED: &str = "技能创建失败，请核对目录后再试";
const SKILL_CREATE_UNCONFIRMED: &str = "技能创建结果未确认，请刷新目录后再试，不会自动重试";

const SKILL_WRITE_UNSUPPORTED: &str = "当前内核不支持修改技能";
const SKILL_WRITE_REJECTED_INVALID: &str = "修改被拒绝，请刷新技能正文后重试";
const SKILL_WRITE_REJECTED_FAILED: &str = "技能写入失败，请核对目录后再试";
const SKILL_WRITE_UNCONFIRMED: &str = "技能修改结果未确认，请刷新目录后再试，不会自动重试";

const SKILL_DELETE_UNSUPPORTED: &str = "当前内核不支持删除技能";
const SKILL_DELETE_REJECTED_INVALID: &str = "删除被拒绝，请刷新目录后再试";
const SKILL_DELETE_REJECTED_FAILED: &str = "技能删除失败，请核对目录后再试";
const SKILL_DELETE_UNCONFIRMED: &str = "技能删除结果未确认，请刷新目录后再试，不会自动重试";

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum MutationKind {
    Create,
    Write,
    Delete,
}

impl MutationKind {
    fn rejection_invalid(self) -> &'static str {
        match self {
            Self::Create => SKILL_CREATE_REJECTED_INVALID,
            Self::Write => SKILL_WRITE_REJECTED_INVALID,
            Self::Delete => SKILL_DELETE_REJECTED_INVALID,
        }
    }

    fn rejection_failed(self) -> &'static str {
        match self {
            Self::Create => SKILL_CREATE_REJECTED_FAILED,
            Self::Write => SKILL_WRITE_REJECTED_FAILED,
            Self::Delete => SKILL_DELETE_REJECTED_FAILED,
        }
    }

    fn unconfirmed(self) -> &'static str {
        match self {
            Self::Create => SKILL_CREATE_UNCONFIRMED,
            Self::Write => SKILL_WRITE_UNCONFIRMED,
            Self::Delete => SKILL_DELETE_UNCONFIRMED,
        }
    }

    fn unsupported(self) -> &'static str {
        match self {
            Self::Create => SKILL_CREATE_UNSUPPORTED,
            Self::Write => SKILL_WRITE_UNSUPPORTED,
            Self::Delete => SKILL_DELETE_UNSUPPORTED,
        }
    }
}

#[derive(Clone, PartialEq, Eq)]
pub(super) enum Mutation {
    Create {
        id: String,
        content: String,
    },
    Write {
        id: String,
        content: String,
        expected_digest: String,
    },
    Delete {
        id: String,
        expected_digest: String,
    },
}

impl std::fmt::Debug for Mutation {
    fn fmt(&self, formatter: &mut std::fmt::Formatter<'_>) -> std::fmt::Result {
        match self {
            Self::Create { id, .. } => formatter
                .debug_struct("Mutation::Create")
                .field("id", id)
                .field("content", &"[redacted]")
                .finish(),
            Self::Write {
                id,
                expected_digest,
                ..
            } => formatter
                .debug_struct("Mutation::Write")
                .field("id", id)
                .field("content", &"[redacted]")
                .field("expected_digest", expected_digest)
                .finish(),
            Self::Delete {
                id,
                expected_digest,
            } => formatter
                .debug_struct("Mutation::Delete")
                .field("id", id)
                .field("expected_digest", expected_digest)
                .finish(),
        }
    }
}

impl Mutation {
    pub(super) fn kind(&self) -> MutationKind {
        match self {
            Self::Create { .. } => MutationKind::Create,
            Self::Write { .. } => MutationKind::Write,
            Self::Delete { .. } => MutationKind::Delete,
        }
    }

    fn method(&self) -> &'static str {
        match self {
            Self::Create { .. } => "skills/create",
            Self::Write { .. } => "skills/write",
            Self::Delete { .. } => "skills/delete",
        }
    }

    fn params(&self) -> Value {
        match self {
            Self::Create { id, content } => skill_create_params(id, content),
            Self::Write {
                id,
                content,
                expected_digest,
            } => skill_write_params(id, content, expected_digest),
            Self::Delete {
                id,
                expected_digest,
            } => skill_delete_params(id, expected_digest),
        }
    }

    pub(super) fn request(&self) -> (&'static str, Value) {
        (self.method(), self.params())
    }

    fn target_id(&self) -> &str {
        match self {
            Self::Create { id, .. } | Self::Write { id, .. } | Self::Delete { id, .. } => id,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) struct MutationReceipt {
    pub(super) id: String,
}

pub(super) fn skill_create_params(id: &str, content: &str) -> Value {
    serde_json::json!({"id": id, "content": content})
}

pub(super) fn skill_write_params(id: &str, content: &str, expected_digest: &str) -> Value {
    serde_json::json!({"id": id, "content": content, "expectedDigest": expected_digest})
}

pub(super) fn skill_delete_params(id: &str, expected_digest: &str) -> Value {
    serde_json::json!({"id": id, "expectedDigest": expected_digest})
}

pub(super) fn valid_create_id(id: &str) -> bool {
    let mut chars = id.chars();
    let Some(first) = chars.next() else {
        return false;
    };
    if !first.is_ascii_lowercase() && !first.is_ascii_digit() {
        return false;
    }
    id.len() <= MAX_CREATE_ID_CHARS
        && chars.all(|ch| ch.is_ascii_lowercase() || ch.is_ascii_digit() || ch == '_' || ch == '-')
}

pub(super) fn valid_existing_id(id: &str) -> bool {
    let count = id.chars().count();
    count >= 1
        && count <= MAX_EXISTING_ID_CHARS
        && !matches!(id, "." | "..")
        && !id.contains(['/', '\\'])
        && !id.chars().any(|ch| (ch as u32) < 32 || (ch as u32) == 127)
}

fn valid_digest(digest: &str) -> bool {
    digest.len() == 64
        && digest
            .bytes()
            .all(|byte| byte.is_ascii_digit() || (b'a'..=b'f').contains(&byte))
}

pub(super) fn content_bytes_ok(content: &str) -> bool {
    content.len() <= MAX_SKILL_BYTES && !content.trim().is_empty()
}

fn error_data_code(error: &RpcError) -> Option<&str> {
    error
        .data
        .as_ref()
        .and_then(|data| data.get("code"))
        .and_then(Value::as_str)
}

pub(super) fn mutation_error(kind: MutationKind, error: &RpcError) -> (&'static str, bool) {
    if error.code == Some(-32601) {
        return (kind.unsupported(), false);
    }
    if error.code == Some(-32004) {
        let text = match error_data_code(error) {
            Some(code) if code.ends_with("_INVALID") => kind.rejection_invalid(),
            _ => kind.rejection_failed(),
        };
        return (text, true);
    }
    (kind.unconfirmed(), false)
}

fn parse_optional_root(response: &Value) -> Option<()> {
    if let Some(root) = response.get("root") {
        let root = root.as_str()?;
        if root.is_empty() || root.chars().count() > MAX_ROOT_CHARS {
            return None;
        }
    }
    Some(())
}

pub(super) fn parse_mutation_response(
    kind: MutationKind,
    expected_id: &str,
    response: &Value,
) -> Result<MutationReceipt, RpcError> {
    if !response.is_object() {
        return Err(RpcError::message("Harness 技能响应无效"));
    }
    parse_optional_root(response).ok_or_else(|| RpcError::message("Harness 技能响应根路径无效"))?;
    match kind {
        MutationKind::Create | MutationKind::Write => {
            let row = response
                .get("skill")
                .filter(|value| value.is_object())
                .ok_or_else(|| RpcError::message("Harness 技能响应缺少描述符"))?;
            let descriptor_id = valid_descriptor(row)
                .ok_or_else(|| RpcError::message("Harness 技能响应描述符无效"))?;
            let digest = row
                .get("digest")
                .and_then(Value::as_str)
                .filter(|value| valid_digest(value))
                .ok_or_else(|| RpcError::message("Harness 技能响应摘要无效"))?;
            let _ = digest;
            if descriptor_id != expected_id {
                return Err(RpcError::message("Harness 技能响应描述符标识不匹配"));
            }
            Ok(MutationReceipt {
                id: descriptor_id.to_owned(),
            })
        }
        MutationKind::Delete => {
            let returned = response
                .get("id")
                .and_then(Value::as_str)
                .filter(|value| valid_existing_id(value))
                .ok_or_else(|| RpcError::message("Harness 技能响应缺少有效标识"))?;
            if returned != expected_id {
                return Err(RpcError::message("Harness 技能响应标识不匹配"));
            }
            Ok(MutationReceipt {
                id: returned.to_owned(),
            })
        }
    }
}

pub(super) fn accepts_skill_mutation(
    event_generation: u64,
    current_generation: u64,
    event_request: u64,
    current_request: u64,
) -> bool {
    accepts_event(
        event_generation,
        current_generation,
        event_request,
        current_request,
    )
}

#[derive(Clone, Debug, PartialEq, Eq)]
enum EditorMode {
    Create,
    Edit { id: String, digest: String },
    Delete { id: String, digest: String },
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(super) enum EditorAction {
    None,
    Close,
    RequestEditBody { skill_id: String, request_id: u64 },
    Submit { request_id: u64, mutation: Mutation },
    ReloadCatalog,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(super) enum MutationOutcome {
    Ignored,
    Succeeded,
    Rejected,
    Uncertain,
}

pub(super) struct Editor {
    mode: Option<EditorMode>,
    expected_id: String,
    id_input: String,
    content: String,
    busy: bool,
    uncertain: bool,
    message: Option<String>,
    request_id: u64,
    body_request_id: u64,
    body_loading: bool,
    body_error: Option<ReadError>,
}

impl Default for Editor {
    fn default() -> Self {
        Self {
            mode: None,
            expected_id: String::new(),
            id_input: String::new(),
            content: String::new(),
            busy: false,
            uncertain: false,
            message: None,
            request_id: 0,
            body_request_id: 0,
            body_loading: false,
            body_error: None,
        }
    }
}

impl Editor {
    pub(super) fn reset(&mut self) {
        *self = Self {
            request_id: self.request_id.wrapping_add(1),
            body_request_id: self.body_request_id.wrapping_add(1),
            ..Self::default()
        };
    }

    pub(super) fn open_create(&mut self) {
        self.reset();
        self.mode = Some(EditorMode::Create);
    }

    pub(super) fn open_edit(&mut self, skill_id: String, digest: String) -> u64 {
        self.reset();
        self.mode = Some(EditorMode::Edit {
            id: skill_id,
            digest,
        });
        self.body_loading = true;
        self.body_request_id
    }

    pub(super) fn open_delete(&mut self, skill_id: String, digest: String) {
        self.reset();
        self.mode = Some(EditorMode::Delete {
            id: skill_id,
            digest,
        });
    }

    pub(super) fn close(&mut self) {
        self.reset();
    }

    pub(super) fn is_open(&self) -> bool {
        self.mode.is_some()
    }

    pub(super) fn on_catalog_changed(&mut self, writable: &[(String, String)]) {
        let Some(EditorMode::Edit { id, .. } | EditorMode::Delete { id, .. }) = self.mode.as_ref()
        else {
            return;
        };
        if self.busy || self.uncertain {
            return;
        }
        if !writable.iter().any(|(candidate, _)| candidate == id) {
            self.reset();
        }
    }

    pub(super) fn finish_edit_body(
        &mut self,
        generation: u64,
        current_generation: u64,
        request_id: u64,
        skill_id: &str,
        result: Result<SkillBody, ReadError>,
    ) {
        let Some(EditorMode::Edit { id, .. }) = self.mode.as_ref() else {
            return;
        };
        if id != skill_id
            || !self.body_loading
            || !accepts_event(
                generation,
                current_generation,
                request_id,
                self.body_request_id,
            )
        {
            return;
        }
        self.body_loading = false;
        match result {
            Ok(body) => {
                if let Some(EditorMode::Edit { digest, .. }) = self.mode.as_mut() {
                    *digest = body.digest().to_owned();
                }
                self.content = body.content().to_owned();
                self.body_error = None;
            }
            Err(error) => {
                self.body_error = Some(error);
            }
        }
    }

    pub(super) fn finish_mutation(
        &mut self,
        generation: u64,
        current_generation: u64,
        request_id: u64,
        kind: MutationKind,
        result: Result<MutationReceipt, RpcError>,
    ) -> MutationOutcome {
        let Some(mode) = self.mode.as_ref() else {
            return MutationOutcome::Ignored;
        };
        let mode_matches = matches!(
            (mode, kind),
            (EditorMode::Create, MutationKind::Create)
                | (EditorMode::Edit { .. }, MutationKind::Write)
                | (EditorMode::Delete { .. }, MutationKind::Delete)
        );
        if !mode_matches
            || !self.busy
            || !accepts_event(generation, current_generation, request_id, self.request_id)
        {
            return MutationOutcome::Ignored;
        }
        self.busy = false;
        match result {
            Ok(receipt) => {
                if self.expected_id != receipt.id {
                    return self.mark_uncertain(kind);
                }
                self.reset();
                MutationOutcome::Succeeded
            }
            Err(error) => {
                let (text, rejected) = mutation_error(kind, &error);
                if rejected {
                    self.message = Some(text.to_owned());
                    MutationOutcome::Rejected
                } else {
                    self.mark_uncertain(kind)
                }
            }
        }
    }

    fn mark_uncertain(&mut self, kind: MutationKind) -> MutationOutcome {
        self.uncertain = true;
        self.content.clear();
        self.message = Some(kind.unconfirmed().to_owned());
        MutationOutcome::Uncertain
    }

    fn take_body_retry(&mut self) -> Option<EditorAction> {
        let EditorMode::Edit { id, .. } = self.mode.as_ref()? else {
            return None;
        };
        self.body_request_id = self.body_request_id.wrapping_add(1);
        self.body_loading = true;
        self.body_error = None;
        Some(EditorAction::RequestEditBody {
            skill_id: id.clone(),
            request_id: self.body_request_id,
        })
    }

    fn begin_submit(&mut self, mutation: Mutation) -> EditorAction {
        self.request_id = self.request_id.wrapping_add(1);
        self.expected_id = mutation.target_id().to_owned();
        self.busy = true;
        self.message = None;
        EditorAction::Submit {
            request_id: self.request_id,
            mutation,
        }
    }

    pub(super) fn render(&mut self, ui: &mut Ui<'_>) -> EditorAction {
        let Some(mode) = self.mode.clone() else {
            return EditorAction::None;
        };
        match mode {
            EditorMode::Create => self.render_edit_dialog(ui, "新建技能", None),
            EditorMode::Edit { id, digest } => {
                self.render_edit_dialog(ui, "修改技能", Some((&id, &digest)))
            }
            EditorMode::Delete { id, .. } => self.render_delete_dialog(ui, &id),
        }
    }

    fn render_edit_dialog(
        &mut self,
        ui: &mut Ui<'_>,
        title: &str,
        target: Option<(&str, &str)>,
    ) -> EditorAction {
        let key = "skill-editor";
        let mut action = EditorAction::None;
        let shown = ui.dialog(key).title(title).children(|ui| {
            if let Some((id, _digest)) = target {
                ui.text(format!("技能 {id}"));
                if self.body_loading {
                    ui.row().gap(8).children(|ui| {
                        ui.spinner();
                        ui.text("正在读取技能正文…");
                    });
                } else if let Some(error) = self.body_error {
                    ui.alert(match error {
                        ReadError::Unsupported => "当前内核不支持读取技能正文",
                        ReadError::Failed => "技能正文读取失败，请重试",
                        ReadError::Busy => "技能正文读取繁忙，请稍后重试",
                    })
                    .danger();
                }
            } else if !self.uncertain {
                ui.text_input(&mut self.id_input)
                    .placeholder("技能 id：小写字母、数字、下划线、连字符")
                    .w_fill();
                if !self.id_input.is_empty() && !valid_create_id(&self.id_input) {
                    ui.text("技能 id 需以小写字母或数字开头，仅含小写字母、数字、下划线或连字符，最多 64 个字符。")
                        .text_sm()
                        .muted();
                }
            }
            if self.uncertain {
                if let Some(message) = &self.message {
                    ui.alert(message).danger();
                }
                ui.text("结果未确认，请先刷新目录核对当前状态。");
            } else if !self.body_loading && self.body_error.is_none() {
                ui.text_input(&mut self.content)
                    .placeholder("输入技能正文")
                    .multiline(12)
                    .w_fill();
                ui.text(format!("{} / {} 字节", self.content.len(), MAX_SKILL_BYTES))
                    .text_sm()
                    .muted();
                if let Some(message) = &self.message {
                    ui.alert(message).danger();
                }
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel = ui.button("取消").disabled(self.busy).response();
                ui.focus_on_open(&cancel);
                if cancel.clicked() && !self.busy {
                    ui.close_dialog(key);
                    action = EditorAction::Close;
                }
                if self.uncertain {
                    let reload = ui
                        .button("刷新目录")
                        .aria_label("刷新技能目录核对结果")
                        .primary()
                        .response();
                    if reload.clicked() {
                        ui.close_dialog(key);
                        action = EditorAction::ReloadCatalog;
                    }
                    return;
                }
                if let Some(error) = self.body_error {
                    let _ = error;
                    if ui.button("重试").aria_label("重试读取技能正文").clicked() {
                        if let Some(retry) = self.take_body_retry() {
                            action = retry;
                        }
                    }
                    return;
                }
                let ready = !self.busy && !self.body_loading;
                let submit = match target {
                    Some((id, digest)) => {
                        let can_save = ready && content_bytes_ok(&self.content);
                        if ui
                            .button("保存")
                            .aria_label("保存技能修改")
                            .primary()
                            .loading(self.busy)
                            .disabled(!can_save)
                            .clicked()
                        {
                            action = self.begin_submit(Mutation::Write {
                                id: id.to_owned(),
                                content: self.content.clone(),
                                expected_digest: digest.to_owned(),
                            });
                        }
                        Some(())
                    }
                    None => {
                        let can_save = ready
                            && valid_create_id(&self.id_input)
                            && content_bytes_ok(&self.content);
                        if ui
                            .button("创建")
                            .aria_label("创建技能")
                            .primary()
                            .loading(self.busy)
                            .disabled(!can_save)
                            .clicked()
                        {
                            action = self.begin_submit(Mutation::Create {
                                id: self.id_input.clone(),
                                content: self.content.clone(),
                            });
                        }
                        Some(())
                    }
                };
                let _ = submit;
            });
        });
        if shown.is_none() && ui.dialog_dismissed(key) && !self.busy {
            action = EditorAction::Close;
        }
        action
    }

    fn render_delete_dialog(&mut self, ui: &mut Ui<'_>, id: &str) -> EditorAction {
        let EditorMode::Delete {
            id: target_id,
            digest,
        } = self.mode.clone().unwrap_or(EditorMode::Delete {
            id: String::new(),
            digest: String::new(),
        })
        else {
            return EditorAction::None;
        };
        let key = "skill-delete";
        let mut action = EditorAction::None;
        let shown = ui.dialog(key).title("删除技能").children(|ui| {
            ui.text(format!(
                "确认删除技能 {id}？仅能删除工作区中只含 SKILL.md 的技能目录。"
            ));
            if self.uncertain {
                if let Some(message) = &self.message {
                    ui.alert(message).danger();
                }
                ui.text("删除结果未确认，请先刷新目录核对当前状态。");
            } else if let Some(message) = &self.message {
                ui.alert(message).danger();
            }
            ui.row().gap(8).justify_end().children(|ui| {
                let cancel = ui.button("取消").disabled(self.busy).response();
                ui.focus_on_open(&cancel);
                if cancel.clicked() && !self.busy {
                    ui.close_dialog(key);
                    action = EditorAction::Close;
                }
                if self.uncertain {
                    if ui
                        .button("刷新目录")
                        .aria_label("刷新技能目录核对结果")
                        .primary()
                        .clicked()
                    {
                        ui.close_dialog(key);
                        action = EditorAction::ReloadCatalog;
                    }
                    return;
                }
                if ui
                    .button("删除")
                    .aria_label("确认删除技能")
                    .danger()
                    .loading(self.busy)
                    .disabled(self.busy)
                    .clicked()
                {
                    action = self.begin_submit(Mutation::Delete {
                        id: target_id.clone(),
                        expected_digest: digest.clone(),
                    });
                }
            });
        });
        if shown.is_none() && ui.dialog_dismissed(key) && !self.busy {
            action = EditorAction::Close;
        }
        action
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;

    fn descriptor(id: &str) -> Value {
        json!({
            "id": id,
            "name": "Demo",
            "description": "A demo",
            "digest": "a".repeat(64),
            "bytes": 5,
            "source": "workspace"
        })
    }

    fn rpc_error(code: Option<i64>, data_code: Option<&str>) -> RpcError {
        RpcError {
            message: "rpc error with private content".to_owned(),
            code,
            data: data_code.map(|value| json!({"code": value})),
        }
    }

    #[test]
    fn validation_mirrors_electron_rules() {
        assert!(valid_create_id("demo_1-a"));
        assert!(!valid_create_id(""));
        assert!(!valid_create_id("Demo"));
        assert!(!valid_create_id("-demo"));
        assert!(!valid_create_id(&"a".repeat(65)));
        assert!(valid_create_id(&"a".repeat(64)));
        assert!(valid_existing_id("旧名-技能"));
        assert!(!valid_existing_id(""));
        assert!(!valid_existing_id("."));
        assert!(!valid_existing_id(".."));
        assert!(!valid_existing_id("a/b"));
        assert!(!valid_existing_id("a\\b"));
        assert!(!valid_existing_id("a\nb"));
        assert!(!valid_existing_id(&"a".repeat(201)));
        assert!(valid_digest(&"0a".repeat(32)));
        assert!(!valid_digest(&"A".repeat(64)));
        assert!(!valid_digest("abc"));
        assert!(content_bytes_ok("hello"));
        assert!(!content_bytes_ok("   \n\t"));
        assert!(!content_bytes_ok(&"x".repeat(MAX_SKILL_BYTES + 1)));
    }

    #[test]
    fn params_are_strict_and_debug_redacts_content() {
        assert_eq!(
            skill_create_params("demo", "secret body"),
            json!({"id": "demo", "content": "secret body"})
        );
        assert_eq!(
            skill_write_params("demo", "secret body", &"a".repeat(64)),
            json!({"id": "demo", "content": "secret body", "expectedDigest": "a".repeat(64)})
        );
        assert_eq!(
            skill_delete_params("demo", &"a".repeat(64)),
            json!({"id": "demo", "expectedDigest": "a".repeat(64)})
        );
        let mutation = Mutation::Create {
            id: "demo".into(),
            content: "secret body".into(),
        };
        let rendered = format!("{mutation:?}");
        assert!(!rendered.contains("secret body"));
        assert!(rendered.contains("redacted"));
    }

    #[test]
    fn parses_receipts_and_rejects_mismatches() {
        let response = json!({"skill": descriptor("demo"), "root": "/private/root"});
        let receipt = parse_mutation_response(MutationKind::Create, "demo", &response)
            .expect("valid receipt");
        assert_eq!(receipt.id, "demo");
        assert!(!format!("{receipt:?}").contains("/private/root"));

        assert!(parse_mutation_response(MutationKind::Create, "demo", &json!({})).is_err());
        assert!(
            parse_mutation_response(
                MutationKind::Create,
                "demo",
                &json!({"skill": descriptor("other")})
            )
            .is_err()
        );
        let mut bad = descriptor("demo");
        bad["digest"] = json!("XYZ");
        assert!(
            parse_mutation_response(MutationKind::Create, "demo", &json!({"skill": bad})).is_err()
        );
        assert!(
            parse_mutation_response(
                MutationKind::Create,
                "demo",
                &json!({"skill": descriptor("demo"), "root": 1})
            )
            .is_err()
        );
        assert!(
            parse_mutation_response(
                MutationKind::Create,
                "demo",
                &json!({"skill": descriptor("demo"), "root": ""})
            )
            .is_err()
        );

        assert_eq!(
            parse_mutation_response(MutationKind::Delete, "demo", &json!({"id": "demo"}))
                .expect("valid delete receipt")
                .id,
            "demo"
        );
        assert!(
            parse_mutation_response(MutationKind::Delete, "demo", &json!({"id": "other"})).is_err()
        );
        assert!(
            parse_mutation_response(
                MutationKind::Delete,
                "demo",
                &json!({"id": "demo", "root": 2})
            )
            .is_err()
        );
    }

    #[test]
    fn maps_fixed_errors_and_refresh_semantics() {
        let invalid = rpc_error(Some(-32004), Some("SKILL_WRITE_INVALID"));
        let (text, rejected) = mutation_error(MutationKind::Write, &invalid);
        assert_eq!(text, SKILL_WRITE_REJECTED_INVALID);
        assert!(rejected);
        assert!(!text.contains("private"));

        let failed = rpc_error(Some(-32004), Some("SKILL_DELETE_FAILED"));
        let (text, rejected) = mutation_error(MutationKind::Delete, &failed);
        assert_eq!(text, SKILL_DELETE_REJECTED_FAILED);
        assert!(rejected);

        for error in [
            rpc_error(Some(-32601), None),
            rpc_error(None, None),
            rpc_error(Some(-32010), None),
        ] {
            let (text, rejected) = mutation_error(MutationKind::Create, &error);
            assert!(!rejected);
            assert!(!text.contains("private"));
        }
    }

    #[test]
    fn mutation_events_bind_generation_request_and_mode() {
        let mut editor = Editor::default();
        editor.open_create();
        editor.id_input = "demo".into();
        editor.content = "secret draft".into();
        let request = match editor.begin_submit(Mutation::Create {
            id: "demo".into(),
            content: "hello".into(),
        }) {
            EditorAction::Submit { request_id, .. } => request_id,
            _ => panic!("expected submit"),
        };
        let receipt = MutationReceipt { id: "demo".into() };
        assert_eq!(
            editor.finish_mutation(1, 2, request, MutationKind::Create, Ok(receipt.clone())),
            MutationOutcome::Ignored
        );
        assert_eq!(
            editor.finish_mutation(2, 2, request + 1, MutationKind::Create, Ok(receipt.clone())),
            MutationOutcome::Ignored
        );
        assert_eq!(
            editor.finish_mutation(2, 2, request, MutationKind::Delete, Ok(receipt.clone())),
            MutationOutcome::Ignored
        );
        assert!(editor.is_open());
        assert_eq!(
            editor.finish_mutation(2, 2, request, MutationKind::Create, Ok(receipt)),
            MutationOutcome::Succeeded
        );
        assert!(!editor.is_open());
    }

    #[test]
    fn rejection_keeps_draft_unknown_clears_it() {
        let mut editor = Editor::default();
        editor.open_create();
        editor.id_input = "demo".into();
        editor.content = "secret draft".into();
        let request = match editor.begin_submit(Mutation::Create {
            id: "demo".into(),
            content: "secret draft".into(),
        }) {
            EditorAction::Submit { request_id, .. } => request_id,
            _ => panic!("expected submit"),
        };
        let rejected = editor.finish_mutation(
            1,
            1,
            request,
            MutationKind::Create,
            Err(rpc_error(Some(-32004), Some("SKILL_CREATE_INVALID"))),
        );
        assert_eq!(rejected, MutationOutcome::Rejected);
        assert_eq!(editor.content, "secret draft");
        assert!(editor.is_open());
        assert!(!editor.uncertain);
        editor.reset();

        editor.open_create();
        editor.id_input = "demo".into();
        editor.content = "secret draft".into();
        let request = match editor.begin_submit(Mutation::Create {
            id: "demo".into(),
            content: "secret draft".into(),
        }) {
            EditorAction::Submit { request_id, .. } => request_id,
            _ => panic!("expected submit"),
        };
        let unknown = editor.finish_mutation(
            1,
            1,
            request,
            MutationKind::Create,
            Err(rpc_error(None, None)),
        );
        assert_eq!(unknown, MutationOutcome::Uncertain);
        assert!(editor.uncertain);
        assert!(editor.content.is_empty());
        assert!(editor.is_open());
    }

    #[test]
    fn edit_body_load_guards_and_clears_on_close() {
        let mut editor = Editor::default();
        let request = editor.open_edit("demo".into(), "a".repeat(64));
        let body = parse_skill_read(&json!({"id":"demo","name":"Demo","description":"","digest":"a".repeat(64),"bytes":5,"content":"hello","limitBytes":65536}), "demo").unwrap();
        editor.finish_edit_body(1, 2, request, "demo", Ok(body));
        assert!(editor.body_loading);
        let body = parse_skill_read(&json!({"id":"demo","name":"Demo","description":"","digest":"a".repeat(64),"bytes":5,"content":"hello","limitBytes":65536}), "demo").unwrap();
        editor.finish_edit_body(2, 2, request, "other", Ok(body));
        assert!(editor.body_loading);
        let body = parse_skill_read(&json!({"id":"demo","name":"Demo","description":"","digest":"a".repeat(64),"bytes":5,"content":"hello","limitBytes":65536}), "demo").unwrap();
        editor.finish_edit_body(2, 2, request, "demo", Ok(body));
        assert!(!editor.body_loading);
        assert_eq!(editor.content, "hello");
        editor.close();
        assert!(!editor.is_open());
        assert!(editor.content.is_empty());
    }
}
