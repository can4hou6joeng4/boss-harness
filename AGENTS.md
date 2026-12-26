# Repository Guidelines

## 项目定位

本项目是面向招聘任务的 Agent Harness，定位为「招聘垂直领域的 Pi」。

招聘领域能力经 [`boss-agent-cli`](https://github.com/can4hou6joeng4/boss-agent-cli) 子进程接入；本仓库负责执行循环、模型接入、上下文与会话状态、审批 / 中断，以及 Electron 桌面工作台。后续设计与贡献均应围绕这一定位展开。

仓库公开采用 [MIT License](LICENSE)。源码候选号随合入递增，写在根 `package.json`、`harness/pyproject.toml` 与 [CHANGELOG.md](CHANGELOG.md)；实际发布以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 和[项目状态](docs/STATUS.md)为准。候选不等于发布。

## 上游与参考项目

- **业务上游：`boss-agent-cli`**。只经 CLI argv 与七键 JSON 信封适配，不 import 上游模块。本地工具为明确允许清单；`boss schema` 仅发现能力，不自动授权。
- **架构参考：[Pi](https://github.com/earendil-works/pi)**（MIT）。参考其轻量 Harness 的职责划分；本仓库独立实现，不复制 Pi 源码、不新增 Pi 依赖。引用具体机制时记录固定 commit、兼容约定与适配差异，见 [UPSTREAM.md](UPSTREAM.md)。
- **其他参考项目**：[open-vetta](https://github.com/openvetta/open-vetta)、[deepseek-harness](https://github.com/deepseek-ai/deepseek-harness)、[dsh-superagent-prototype](https://github.com/deepseek-ai/dsh-superagent-prototype)、[agent-desktop](https://github.com/vercel-labs/agent-desktop)。只借鉴架构与交互模式，不复制代码；任何采纳点须落到本仓库已有能力边界内，先建 Issue 再实现。外部项目链接不代表其维护者背书。

### Pi 源码阅读入口

涉及下列机制设计或修改时，先阅读对应文档与源码，再说明本项目的采用方式及理由：

- [Agent 内核](https://github.com/earendil-works/pi/tree/main/packages/agent)：执行循环、工具调用、事件流、steering 与 follow-up。
- [Coding Agent](https://github.com/earendil-works/pi/tree/main/packages/coding-agent)：会话与上下文、扩展、技能、交互与嵌入。
- [模型接入](https://github.com/earendil-works/pi/tree/main/packages/ai)：多供应商接口与流式响应。
- [终端界面](https://github.com/earendil-works/pi/tree/main/packages/tui)：终端组件与渲染（桌面 UI 另有独立设计参照）。
- [持久化运行框架](https://github.com/earendil-works/pi/tree/main/packages/durable)：标注为实验性，采用前须评估接口稳定性；当前未引入该包。

## 技术栈与目录

| 路径 | 职责 |
| --- | --- |
| `apps/desktop` | Electron 主进程、preload、React 工作台（electron-vite） |
| `packages/protocol` | JSON-RPC、会话条目及通知契约 |
| `packages/app-client` | 进程连接、双向请求、握手、超时及重连 |
| `packages/shared` | 共享小工具 |
| `harness/src/boss_harness` | Python 内核：执行、上下文、持久化、模型接入 |
| `harness/src/boss_harness/tools` | 招聘提示、工具契约、CLI 适配及平台暂停规则 |
| `docs/` | 使用、桌面、内核、状态与发布文档，入口见 [docs/README.md](docs/README.md) |

要求：Node.js 24+；Python 内核声明 ≥ 3.10（读 Codex TOML 需 3.11+，开发建议 3.12）；桌面最低 macOS 13。

常用命令见 [README.md](README.md) 与 [CONTRIBUTING.md](CONTRIBUTING.md)：`npm ci`、`npx install-electron --no`、`npm run check`、`npm run typecheck`、`npm run build`、`BOSS_HARNESS_PROVIDER=none npm run dev`。测试脚本与夹具按约定不进入 Git。

## 架构与设计原则

- **原语优先**：提供清晰、稳定的基础能力，通过工具与技能组合招聘流程，避免将具体业务流程固化进运行内核。
- **职责清晰**：区分通用执行机制、招聘领域逻辑、平台适配和交互呈现。
- **工具契约明确**：明确输入、结构化输出、错误及副作用；允许清单外的能力不可执行。
- **用户可控**：中断、转向、继续执行和会话追溯须可解释；写操作逐次审批。
- **模型可替换**：业务规则和工具契约与具体模型、供应商解耦。

## 开发、验证与交付

每次变更先开 Issue，写清现象、影响、验收条件，再经独立分支和 PR 交付；PR 正文用 `Closes #N` 关联。改动保持聚焦，参考外部 Issue / PR 时记录链接、状态、固定 commit、许可证与采用方式；外部描述不能代替本地复现。

验证重点：工具契约、执行状态、中断 / 审批、异常恢复、上游兼容。自动化测试使用模拟工具、脱敏数据和临时目录；涉及真实平台时明确操作范围并核对实际结果。提交与 PR 约定见 [CONTRIBUTING.md](CONTRIBUTING.md)，要点：

- 提交只有单行主题 `type(scope): 中文描述`（小写英文 type / scope），无正文、尾注、Co-authored-by 或 AI 标注；squash 合并主题同样适用。
- 只提交生产代码与文档：测试用例、夹具、模拟工具、离线 provider、测试脚本与测试专用配置一律不提交；临时探针放 `/tmp` 或 `.local-tests/`。按路径显式 `git add`，禁止 `git add -A` / `git add .`。
- PR 合并前最新 head 的必需检查须通过，不用管理员绕过。
- 每个交付 PR 递增源码候选号并同步版本文件与 CHANGELOG；实际预发布聚合自上次发布以来的全部候选。tag、GitHub Release 与资产上传按 [RELEASING.md](RELEASING.md) 执行，npm / PyPI 注册表发布与第三方社区发送仍需单独授权。
- README 只写稳定事实与导航，不追加版本更新说明；版本变化写 CHANGELOG 与 Release。

## 招聘领域与操作边界

代码交付授权不等于招聘平台操作授权。对外沟通、投递及批量操作须有明确用户授权；认证、验证码、风控或限流要求停止相关操作。超时或断连后的外部写操作先核对实际结果，不自动重发。

报告区分平台事实、模型判断和用户偏好；分页本页数量不等于全量总数。凭据和私密招聘记录不得进入代码、样例、Issue、PR 或公开日志。安全问题按 [SECURITY.md](SECURITY.md) 私下报告。

## UI Copy & Hierarchy
- **Avoid unnecessary secondary labels and descriptions. Let the layout do the explaining.**
- Communicate hierarchy through spacing, grouping, alignment, and typographic contrast rather than explanatory prose.
- **Do not add:**
  - Generic subtitles under obvious page/section headings (e.g., "Manage your projects below").
  - Redundant key prefixes when values are self-evident (prefer `Admin` badge over `Role: Admin`).
  - Restated helper text that repeats the input label or placeholder.
- **Keep text only when it resolves real ambiguity:** validation constraints, destructive action warnings, unit/currency clarifications, and accessibility attributes (`aria-label`, `sr-only`).
