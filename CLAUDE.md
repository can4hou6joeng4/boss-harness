@AGENTS.md

# CLAUDE.md

Guidance for Claude Code when working in this repository.

`AGENTS.md` is the binding governance doc (positioning, principles, domain boundaries, contribution expectations). This file only adds operational context; do not duplicate or override AGENTS.md.

## 项目定位

面向招聘任务的 Agent Harness（「招聘垂直领域的 Pi」）。业务动作经 `boss-agent-cli` 子进程完成；本仓库负责执行循环、上下文、会话、审批 / 中断与 Electron 桌面壳。

## 技术栈与目录（已落地）

桌面外壳：**Electron + React + TypeScript**（electron-vite），需 Node.js 24+，macOS 最低 13。内核：**Python ≥ 3.10**（开发建议 3.12；读取 Codex TOML 配置与运行全部检查脚本需 3.11+）。进程边界：**stdio JSON-RPC `0.2.0`**；外壳不 import 内核代码。

```
apps/desktop/          Electron：main / preload / renderer
packages/protocol/     协议类型与常量
packages/app-client/   子进程启动与 JSON-RPC 客户端
packages/shared/       共享小工具
harness/               Python 内核（stdio JSON-RPC 服务端）
docs/                  使用、桌面、内核、状态与发布文档，入口见 docs/README.md
scripts/               随源码交付的契约检查（check_*.py）
```

版本号以根 `package.json`、`harness/pyproject.toml` 与 [CHANGELOG.md](CHANGELOG.md) 为准；源码候选号随每次交付递增，不等于已发布版本。实际发布以 GitHub Releases 与 [docs/STATUS.md](docs/STATUS.md) 为准。

## 常用命令

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ./harness
uv pip install --python .venv/bin/python build packaging
npm ci
npx install-electron --no
npm run check
npm run typecheck
npm run build
BOSS_HARNESS_PROVIDER=none npm run dev
```

`npm run check` 以并行 runner 运行全部 `scripts/check_*.py`；`npm run check:serial` 保留串行语义。系统 `python3` 低于要求时须使用 `.venv`（检查脚本需 Python 3.11+）。Electron 运行时需 `npx install-electron --no` 单独下载校验。

仓库不提交独立单元测试套件或夹具；`scripts/check_*.py` 是随源码交付的契约检查，不得删除、弱化或改作临时探针。临时探针放 `/tmp` 或 `.local-tests/`。CI 由 Source build 与 Python 版本矩阵联合覆盖全部检查，单项通过不代表整套通过。

## 内核要点（对照源码，勿写过时数字）

- 工具桥只经进程边界调用上游；二进制顺序：`BOSS_CLI_BIN` → 并排 `boss-agent-cli/.venv/bin/boss` → `PATH`。业务 CLI 数据目录 `BOSS_CLI_DATA_DIR` 与内核状态目录 `BOSS_HARNESS_DIR`（旧 `BOSS_CLI_HARNESS_DIR` 仍兼容读取）分离。
- 招聘工具允许清单 14 项：12 项只读 + `boss_hr_greet`、`boss_hr_resume` 逐次审批；模型另固定获得只读内核工具 `read_session_tool_result`（默认审批策略共 15 项，桌面只读会话为 12 项招聘只读工具加该内核工具）。`boss schema` 不授予新权限。
- Provider：`openai`（Responses；`codex` 为其别名）、`anthropic`、`none`、`auto`。桌面未设置 `BOSS_HARNESS_PROVIDER` 或只有空白时按 `openai`，仅显式 `auto` 交给内核按凭据自动选择；内核 CLI 未设置、留空或 `auto` 时按凭据自动选择（无 Anthropic 凭据回退 `none`）。不要把仅存在于本机 exclude 路径中的离线替身写成对外能力。
- 已具备：流式回合、审批 / 停止、持久化与恢复、上下文预算与自动压缩策略、内核 steering / follow-up 队列、桌面任务队列面板、多来源技能（工作区 `.boss-harness/skills/<id>/SKILL.md`，兼容读取旧 `.boss-cli/skills`；用户级 `~/.boss-harness/skills`；随包内置）与技能选择器、浏览器来源覆盖 `BOSS_HARNESS_BROWSER_SOURCE`。
- 尚未完成：独立安装包 / 代码签名与完整安装验收、Windows / Linux 真实系统桌面验收、真实模型线路与真实招聘平台 / 浏览器登录验收、旧分叉会话续接摘要迁移、npm / PyPI 发布（需单独授权）。细节以 [README.md](README.md)、[CHANGELOG.md](CHANGELOG.md)、[docs/STATUS.md](docs/STATUS.md)、[UPSTREAM.md](UPSTREAM.md) 为准。

涉及执行循环、上下文、模型接入、持久化等机制时，先按 AGENTS.md 的 Pi 阅读入口核对固定 commit，再说明采用方式。提交格式：单行 `type(scope): 中文描述`，无正文 / 尾注 / 署名 / AI 标注，见 CONTRIBUTING.md 与 AGENTS.md。按路径显式暂存生产代码与文档，测试材料（含 `/tmp` 探针）一律不提交。
