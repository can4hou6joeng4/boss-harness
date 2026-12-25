@AGENTS.md

# CLAUDE.md

Guidance for Claude Code when working in this repository.

`AGENTS.md` is the binding governance doc (positioning, principles, domain boundaries, contribution expectations). This file only adds operational context; do not duplicate or override AGENTS.md.

## 项目定位

面向招聘任务的 Agent Harness（「招聘垂直领域的 Pi」）。业务动作经 `boss-agent-cli` 子进程完成；本仓库负责执行循环、上下文、会话、审批 / 中断与 Electron 桌面壳。

## 技术栈与目录（已落地）

桌面外壳：**Electron + React + TypeScript**（electron-vite）。内核：**Python ≥ 3.10**（开发建议 3.12）。进程边界：**stdio JSON-RPC `0.2.0`**；外壳不 import 内核代码。

```
apps/desktop/          Electron：main / preload / renderer
packages/protocol/     协议类型与常量
packages/app-client/   子进程启动与 JSON-RPC 客户端
packages/shared/       共享小工具
harness/               Python 内核（stdio JSON-RPC 服务端）
docs/                  本机设计 / 建设笔记（见 docs/README.md；按本地约定不进 Git）
```

当前版本：`0.2.0-rc.4`（npm）/ `0.2.0rc4`（Python）；协议 `0.2.0`。

## 常用命令

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ./harness
npm ci
npx install-electron --no
npm run typecheck
npm run build
BOSS_HARNESS_PROVIDER=none npm run dev
```

仓库内系统 `python3` 若低于 3.10，须使用 `.venv`。Electron 运行时需 `npx install-electron --no` 单独下载校验。

本地可能另有 `npm test` / `npm run smoke` 等脚本与夹具；按项目约定**测试材料不提交**。远程 CI 以源码构建与审计为准，不以未入库测试描述为已跑通。

## 内核要点（对照源码，勿写过时数字）

- 工具桥只经进程边界调用上游；二进制顺序：`BOSS_CLI_BIN` → 并排 `boss-agent-cli/.venv/bin/boss` → `PATH`。`BOSS_CLI_DATA_DIR` 与 `BOSS_CLI_HARNESS_DIR` 分离。
- 默认允许清单 **14** 个工具：13 只读 + `boss_hr_greet` 需逐次批准。`boss schema` 不授予新权限。
- Provider：`openai`（Responses / Codex 或显式 `BOSS_HARNESS_OPENAI_*`）、`anthropic`（`ANTHROPIC_*`）、`none`。不要把仅存在于本机 exclude 路径中的离线替身写成对外能力。
- 已具备：流式回合、审批 / 停止、持久化与恢复、上下文预算与压缩任务、内核 steering / follow-up 队列、受限工作区技能加载（`.boss-cli/skills/*/SKILL.md`）、浏览器来源覆盖 `BOSS_HARNESS_BROWSER_SOURCE`。
- 桌面侧任务队列面板、技能选择器、正式压缩策略 UI、独立安装包与真实平台完整验收仍待完成。细节以 [README.md](README.md)、[CHANGELOG.md](CHANGELOG.md)、[UPSTREAM.md](UPSTREAM.md) 为准。

涉及执行循环、上下文、模型接入、持久化等机制时，先按 AGENTS.md 的 Pi 阅读入口核对固定 commit，再说明采用方式。提交格式：单行 `type(scope): 中文描述`，无正文 / 尾注 / 署名 / AI 标注，见 CONTRIBUTING.md 与 AGENTS.md。按路径显式暂存生产代码，测试材料（含 `/tmp` 探针）一律不提交。
