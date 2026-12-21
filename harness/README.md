# boss-harness

BOSS Harness 的 Python 内核，以 stdio JSON-RPC `0.2.0` 服务端形式运行：负责执行循环、上下文预算与压缩、会话持久化与恢复、审批与停止，以及受限工作区技能加载。

- 不监听端口：只通过标准输入输出与桌面外壳通信，外壳不 import 内核代码。
- 招聘动作只经 `boss-agent-cli` 子进程完成；默认 14 个工具中 12 个只读，`boss_hr_greet` 与 `boss_hr_resume` 需要逐次批准，这 14 项均为业务工具。模型另固定获得 1 个只读内核工具 `read_session_tool_result`：默认审批策略下共 15 个，桌面只读会话为 12 个招聘只读工具加该内核工具。
- 模型线路支持 OpenAI Responses-compatible 与 Anthropic Messages-compatible 端点，以及 `none`；不支持 Chat Completions。`none` 走不调用模型的确定性回合，仍可调用招聘 CLI，不等于离线。

## 安装已发布的内核

在 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 打开要安装的预发布，把该页的 wheel 和 `SHA256SUMS.txt` 下载到同一目录。wheel 只包含 Python 内核，不包含 Electron 桌面，也不包含招聘 CLI。

在下载目录执行以下命令，把 `完整文件名.whl` 换成下载的实际文件名，不使用通配符。先计算 wheel 的 SHA-256（也可用 `sha256sum './完整文件名.whl'`）：

```sh
shasum -a 256 './完整文件名.whl'
```

仅当摘要与 `SHA256SUMS.txt` 中同名条目完全一致时，才在独立虚拟环境中安装；如果清单缺少该条目或摘要不匹配，停止安装。

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python './完整文件名.whl'
.venv/bin/boss-harness --version
.venv/bin/boss-harness --help
```

用 `--version` 核对安装的是所选版本；`--help` 列出该版本实际支持的参数，预发布之间可能变化。桌面与内核按同一源码版本配套使用，不要把旧预发布 wheel 与当前源码桌面混用。

## 从源码安装

从主仓库源码安装（尚未发布到 PyPI）：

```bash
git clone https://github.com/can4hou6joeng4/boss-harness.git
cd boss-harness
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ./harness
.venv/bin/boss-harness --check --provider none
```

`--check` 默认输出 JSON；加 `--format text` 可输出终端可读文本。

桌面外壳、协议包与完整使用说明在主仓库：<https://github.com/can4hou6joeng4/boss-harness>

变更记录见 [CHANGELOG](https://github.com/can4hou6joeng4/boss-harness/blob/main/CHANGELOG.md)。

MIT 许可。
