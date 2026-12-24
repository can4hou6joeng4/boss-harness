# BOSS Harness

<p align="center">
  <strong>面向招聘任务的 Agent Harness</strong><br>
  在桌面工作台里，把模型回合、招聘工具和可恢复会话连接成一条有边界的工作流。
</p>

<p align="center">
  <a href="https://github.com/can4hou6joeng4/boss-harness/actions/workflows/build.yml"><img src="https://github.com/can4hou6joeng4/boss-harness/actions/workflows/build.yml/badge.svg" alt="Build"></a>
  <a href="https://github.com/can4hou6joeng4/boss-harness/releases"><img src="https://img.shields.io/github/v/release/can4hou6joeng4/boss-harness?include_prereleases" alt="Latest release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/can4hou6joeng4/boss-harness" alt="License"></a>
  <a href="https://github.com/can4hou6joeng4/boss-harness/issues"><img src="https://img.shields.io/github/issues/can4hou6joeng4/boss-harness" alt="Issues"></a>
  <a href="https://github.com/can4hou6joeng4/boss-harness/pulls"><img src="https://img.shields.io/github/issues-pr/can4hou6joeng4/boss-harness" alt="Pull requests"></a>
  <a href="https://github.com/can4hou6joeng4/boss-harness/stargazers"><img src="https://img.shields.io/github/stars/can4hou6joeng4/boss-harness" alt="Stars"></a>
</p>

<div align="center">

[English](#english-overview) · [快速开始](#快速开始) · [试跑一条任务](#试跑一条任务) · [常见问题](#常见问题) · [文档索引](docs/README.md) · [项目状态](docs/STATUS.md) · [版本变化](CHANGELOG.md)

</div>

> `boss-agent-cli` 负责招聘平台接入；BOSS Harness 负责模型适配、执行循环、权限边界、会话状态和桌面交互。内核参考 Pi 的 Agent Harness / Durable 设计思想，但按本项目的招聘安全契约独立实现。

**当前状态**：`main` 是开发分支，桌面从源码构建，尚无独立安装包或签名发行。已发布版本以 [Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准，逐版本变化见 [CHANGELOG](CHANGELOG.md)，已具备、待验收与非目标范围见[项目状态](docs/STATUS.md)。

## 项目定位

BOSS Harness 不是把招聘平台包成一个聊天接口，而是把「模型想做什么」与「实际允许做什么」分开：

- **执行与扩展**：固定 14 项工具 allowlist（12 项只读，招聘者打招呼与查看简历需逐次审批）；这里的 14 项均为业务工具，模型另固定获得 1 个只读内核工具 `read_session_tool_result`，默认审批策略下模型共见 15 个工具，桌面只读会话为 12 个招聘只读工具加该内核工具。能力发现不会增加权限；招聘动作只以 argv 子进程调用 `boss-agent-cli`。
- **平台动作**：写操作与敏感简历查看逐次审批，结果未知时先核对；不自动翻页、不批量沟通、不绕过平台风控。
- **会话与证据**：append-only JSONL + SQLite 索引，冻结快照、摘要、分支和导出都保留来源与边界。
- **资源与隐私**：上下文、附件、工具结果、技能和导出都有显式预算；模型与普通 renderer 不接收平台 Cookie；业务 CLI 的浏览器来源可按进程覆盖，`inherit` 表示不覆盖上游配置。

**适合**：希望把模型接入招聘工作流，同时需要本地状态、可恢复会话和明确审批边界的开发者与小团队。

**不适合**：批量投递、批量打招呼、自动绕过验证码 / 风控，或把未发布源码候选当作生产安装包。

## 界面

桌面工作台包含首页、最近聊天、会话、技能与工具等视图；交互与限制见[桌面交互指南](docs/DESKTOP_GUIDE.md)。界面会继续迭代，这里不使用示例数据截图描述当前能力。

## 先找到你要的入口

| 你的目标 | 从这里开始 |
| --- | --- |
| 只安装已发布的 Python 内核 | [安装已发布的内核](#安装已发布的内核) |
| 从源码启动桌面并完成第一次只读查询 | [从源码启动桌面](#从源码启动桌面) → [试跑一条任务](#试跑一条任务) |
| 了解桌面交互与故障提示 | [桌面交互指南](docs/DESKTOP_GUIDE.md) → [使用指南](docs/USER_GUIDE.md) |
| 配置 OpenAI Responses、Anthropic Messages 或无模型模式 | [模型与运行时配置](#模型与运行时配置) → [使用指南](docs/USER_GUIDE.md) |
| 评估查询范围、权限和隐私边界 | [安全边界](#安全边界) → [内核与业务契约参考](docs/TECHNICAL_REFERENCE.md) |
| 接入自定义工具或参与贡献 | [模块与扩展](#模块与扩展) → [贡献与交付约定](CONTRIBUTING.md) |

## 快速开始

有两种进入方式：已发布的 Python 内核 wheel 用于脚本化或嵌入调用；完整桌面工作台目前从源码启动，尚无独立安装包。两者都先准备 Python 3.10+（读取 Codex TOML 配置需要 3.11+，开发建议 3.12）和 `uv`。

### 安装已发布的内核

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

### 从源码启动桌面

桌面需要 Node.js 24+、Python 3.10+ 与本仓库依赖；macOS 上还需要 macOS 13 或更高版本（Electron 44 起的最低要求，具体版本以桌面包配置与锁文件为准），这不是独立 Python 内核 wheel 的要求。Windows / Linux 的桌面启动与界面尚未在真实系统验收；开发检查只核对平台分支返回值。`npm ci` 不会通过 postinstall 自动下载 Electron 运行时，`npx install-electron --no` 需要联网从官方源下载并校验。只验证桌面能否连接本地内核，不需要安装招聘 CLI 或登录；使用招聘工具前再按[上游 CLI 设置](docs/USER_GUIDE.md#上游-cli-设置)配置 [`boss-agent-cli`](https://github.com/can4hou6joeng4/boss-agent-cli)（其 README 提供安装命令）。先退出正在运行的桌面实例，再克隆并进入仓库根目录：

```sh
git clone https://github.com/can4hou6joeng4/boss-harness.git
cd boss-harness

uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ./harness
npm ci
npx install-electron --no

trial_dir="$(mktemp -d "${TMPDIR:-/tmp}/boss-harness-first-run.XXXXXX")"
mkdir "$trial_dir/desktop"
BOSS_HARNESS_DIR="$trial_dir/state" .venv/bin/boss-harness --check --provider none --format text
BOSS_HARNESS_USER_DATA_DIR="$trial_dir/desktop" BOSS_HARNESS_DIR="$trial_dir/state" BOSS_HARNESS_PROVIDER=none npm run dev
```

CPUI 原生桌面目前处于分阶段迁移预览，尚未替代 Electron 默认入口。安装 Rust 1.89+ 后，可在仓库根目录运行 `npm run dev:native` 查看原生窗口、只读会话详情、当前会话队列和受限运行能力；能力与边界见[迁移说明](docs/NATIVE_DESKTOP.md)。

在同一终端执行自检与启动，首次验证使用同一个临时内核状态目录。`BOSS_HARNESS_DIR` 只作用于内核会话和附件等状态；`BOSS_HARNESS_USER_DATA_DIR` 必须指向已存在、可读写的绝对目录，本示例使用新建的空桌面配置目录，使窗口状态、模型配置与 Chromium 存储都只写入该目录，不读取或迁移日常配置。未设置或为空时仍使用正常桌面配置。退出桌面后，后续启动可省略这两个目录覆盖，恢复平时的状态路径；复用非空验证目录时会沿用其中已有的模型与界面设置。

自检出现 `MODEL_DISABLED` 属于预期结果；未安装招聘 CLI 时出现的 `BOSS_CLI_UNAVAILABLE` 同属预期警告，两者都不改变退出码 0。确认报告没有错误后再启动桌面，看到已连接本地 Harness 即完成验证。`none` 只禁用模型，招聘 CLI 仍可运行，首次验证到连接成功为止。也可以让编码 Agent 按 [SETUP.md](SETUP.md) 协助安装、自检与首次启动。

招聘 CLI 兼容基线与自检：本项目已对照 `boss-agent-cli` 4.0.0（固定提交 `79135a94fc7737c6fae5c13d92bab160f7f6fd55`）核对 argv 调用与七键 JSON 信封（`ok`、`schema_version`、`command`、`data`、`pagination`、`error`、`hints`）。适配只经子进程 argv，不 import 上游模块；当前接受 `schema_version` 1.0 与 2.0 及其退出码。`--check` 只发现可执行文件，不运行 CLI、查询版本或核对登录，所以自检通过不代表上游版本匹配或平台可用。实际调用遇到未知 `schema_version`、操作名或退出码不符时，以 `CLI_CONTRACT_ERROR` 结束该调用并暂停回合，提示核对上游版本；这表示契约不匹配，不代表操作已经执行。更完整的核对记录见 [UPSTREAM.md](UPSTREAM.md)。

## 试跑一条任务

桌面启动并完成上游 CLI 配置后，可以按下面的顺序从只读入口开始：

1. 确保 `boss-agent-cli` 已安装，并按[上游 CLI 设置](docs/USER_GUIDE.md#上游-cli-设置)确认本项目能找到其可执行文件。
2. 输入 `/tools`，查看上游当前提供的能力目录；它不是本地授权清单，实际可调用范围仍受 Harness allowlist 限制。
3. 输入 `/search Python`，确认上游 CLI 和工作区连接正常。
4. 要试用自然语言搜索，先按[模型配置来源](docs/USER_GUIDE.md#模型配置来源)配置 OpenAI Responses 或 Anthropic Messages 线路，再用对应的 `BOSS_HARNESS_PROVIDER` 重新启动桌面。例如，配置 OpenAI 后运行 `BOSS_HARNESS_PROVIDER=openai npm run dev`，再输入 `上海 Python，20–50K，3–5 年，本科，先看第一页`。
5. 回合运行中发送新消息，选择转向当前回合，或将它排到当前回合结束后的队列。
6. 按 `⌘⇧K` 打开「运行状态」，核对内核线路、并发与保留回合、待审批调用、工具与模型目录。更多界面行为见[桌面交互指南](docs/DESKTOP_GUIDE.md)。

桌面新建的会话固定使用只读工具策略：`boss_hr_greet` 与 `boss_hr_resume` 不在工具清单中，模型看到 12 个招聘只读工具加 `read_session_tool_result`，也不会出现打招呼或简历查看的审批卡。默认审批策略的会话包含 14 个招聘工具加该内核工具，共 15 个；逐次审批只出现在以审批策略创建的会话中，创建方式与桌面展示见[桌面会话的执行权限](docs/USER_GUIDE.md#桌面会话的执行权限)。

<details>
<summary>展开：这条搜索请求经过了什么</summary>

```text
自然语言条件
    ↓
模型生成结构化 boss_search 参数
    ↓
Harness 校验条件、页码和工具权限
    ↓
boss-agent-cli 查询指定逻辑页
    ↓
桌面展示结果、来源与分页事实
    ↓
用户决定是否查看下一页或继续追问
```

系统不会自动翻页、放宽条件或补取职位详情。下一页需要保留原条件并明确提交新的页码。
</details>

## 能力地图

| 你想解决的问题 | BOSS Harness 的做法 |
| --- | --- |
| 让模型帮我找职位 | 将自然语言转换为结构化条件，只查询明确的逻辑页，并保留来源和分页事实。 |
| 让任务持续推进 | 用串行工具批次、`steering`、`follow-up` 和持久队列管理消息进入回合的时机。 |
| 避免招聘操作被重复执行 | 工具调用有稳定身份、逐次审批和结果未知边界；断连后先核对，不凭猜测重放。 |
| 让长会话可追溯、可恢复 | 原始记录写入 append-only JSONL，SQLite 提供可重建的索引；冻结快照、摘要和分支都保留来源切点，读取按响应预算分页。 |
| 换一条路继续会话 | 会话内分支可切回任意已结束回合，被放弃分支可生成摘要（默认关闭）；中断回合经只读预检后续接，已完成的工具不重跑，新写操作仍逐次审批。 |
| 控制上下文大小 | 每次模型请求前估算预算，可自动或手动摘要更早的回合；已结束消息可替换或排除，原始记录保留。 |
| 让每个回合带上项目约定 | 从工作区 `.boss-harness/CONTEXT.md`（兼容 `.boss-cli/CONTEXT.md`）读取有界、只读的常驻说明，每回合重新读取；内容作为上下文，不授予或扩大工具权限。 |
| 读取较大的附件与工具结果 | 超出响应预算的正文不整份返回，改按游标分段读回；引用绑定内容摘要，内容变化时拒绝混用版本。 |
| 核对用量与任务归属 | 用量面板按回合、摘要任务与合计展示 provider 上报；`task/read` 只读查询回合、队列或摘要任务的持久状态，不恢复也不重放任务。 |
| 在不同模型线路间切换 | OpenAI Responses-compatible、Anthropic Messages-compatible 和 `none` 共享同一套回合与工具契约；不支持 Chat Completions。 |
| 在桌面里观察与管理 | Electron / React 工作台当前显示回合、工具、队列和上下文状态，并提供技能选择、会话归档删除与脱敏导出；CPUI 原生 Rust 工作台提供只读会话详情与当前会话队列，并正按[迁移阶段说明](docs/NATIVE_DESKTOP.md)重建。 |
| 在桌面里持续工作 | 窗口位置与尺寸跨启动恢复；渲染进程崩溃时有限次自动重载，之后显示无脚本诊断页；窗口不在前台时，待审批请求与较久回合结束会通过系统通知提醒。 |

各项的数值上限、错误码与操作步骤见[使用指南](docs/USER_GUIDE.md)、[桌面交互指南](docs/DESKTOP_GUIDE.md)和[内核与业务契约参考](docs/TECHNICAL_REFERENCE.md)。

## 工作方式

```mermaid
flowchart LR
    U[桌面工作台<br/>Electron / React] <-->|stdio JSON-RPC| H[Agent Harness<br/>Python]
    H --> M[OpenAI Responses / Anthropic Messages / none]
    H --> G[工具 allowlist<br/>审批与暂停门禁]
    G -->|argv 子进程| B[boss-agent-cli<br/>招聘平台接入]
    H --> S[JSONL + SQLite + 快照]
    H --> Q[回合队列与恢复]
```

| 组件 | 负责什么 | 交互结果 |
| --- | --- | --- |
| Electron / React 工作台 | 输入、消息、工具详情、队列、设置和上下文面板 | 用户能看到任务处于哪个回合、是否排队以及是否需要处理暂停。 |
| Python Agent Harness | 模型流、工具编排、审批、超时、持久化和恢复 | 一次回合的事实按顺序写入，可在重启后继续读取。 |
| `boss-agent-cli` | 招聘平台的登录、搜索、沟通列表和平台状态 | Harness 只派发已声明的业务契约，不替上游猜测分页或认证事实。 |
| JSONL + SQLite | 正文、事件、索引和快照 | 原始记录保留，索引可重建，冷读和恢复有明确预算。 |

完整交互清单见[桌面交互指南](docs/DESKTOP_GUIDE.md)，请求预算与恢复契约见[内核与业务契约参考](docs/TECHNICAL_REFERENCE.md)。

## 安全边界

数据离开本机只经过两条路径：当前配置的模型线路（OpenAI Responses-compatible 或 Anthropic Messages-compatible 端点；不支持 Chat Completions）会收到完成回合与摘要所需的上下文，包括系统提示、消息（含附件正文）、工具定义与结果、工作区常驻说明及摘要任务内容，`none` 线路不调用模型；招聘工具经本机 `boss-agent-cli` 按其自身登录状态与浏览器来源访问平台。平台登录使用隔离分区，Cookie 只在登录流程内交给上游 CLI，模型与普通 renderer 不接收。会话记录、附件文件与界面偏好保存在本机状态目录与浏览器存储；本仓库代码不包含遥测、崩溃上报或自动更新检查，也不会向其他服务上传这些内容。

- 读取职位或沟通列表不会自动回复、投递、导出简历或翻页；招聘者打招呼与查看候选人简历需要逐次审批，桌面新建的只读会话不包含这两个工具。简历查看在上游声明为 `effect: unknown`，可能消耗查看额度，中断或结果未知时应先核对平台状态。
- 超时、断连或持久化异常可能使外部操作处于结果未知状态；内核会暂停并要求先核对，不自动重放。
- 模型与普通 renderer 不接收平台 Cookie；业务 CLI 的认证、浏览器来源、缓存和网络重试仍由其自身契约决定。
- `none` 只表示不调用模型，不表示不调用招聘 CLI，也不代表不会访问平台。
- 代码交付授权不等于招聘平台操作授权；对外沟通、投递和批量操作需要用户明确授权。

不要把凭据、Cookie 或真实招聘记录放入仓库、Issue、PR 或公开日志。发现可能影响状态目录保护、JSON-RPC 边界、工具审批或导出脱敏的问题时，请按[安全政策](SECURITY.md)通过非公开渠道报告，不要在公开 Issue 中附带可利用细节。

## 常见问题

**这和把模型直接接到招聘网站有什么区别？**

模型只负责提出结构化调用；Harness 负责校验参数、限制工具范围、逐次审批需批准操作并持久化每一步。模型无法通过能力发现扩大权限，也不能绕过审批直接触达平台。

**为什么招聘工具 allowlist 默认只有 14 项？**

默认招聘工具 allowlist 按最小权限固定为 12 项只读工具与 2 项需逐次审批的 `boss_hr_greet`、`boss_hr_resume`；模型还会固定获得 1 个只读内核工具 `read_session_tool_result`，用于分段读取当前会话已保存的大工具结果，不调用招聘平台，也不增加招聘权限或审批范围（默认审批策略下模型共可见 15 个工具，桌面只读会话下为 12 项招聘只读工具加该内核工具）。扩展招聘工具需要显式声明 schema、handler 与审批属性，不会因为上游新增命令自动获得权限。

**会话和附件存在哪里？会离开本机吗？**

会话、附件与界面偏好保存在本机状态目录与浏览器存储。数据只沿两条路径离开本机：当前配置的模型线路接收完成回合与摘要所需的上下文；招聘工具经本机 `boss-agent-cli` 按其登录状态与浏览器来源访问平台。本仓库代码不包含遥测、崩溃上报或自动更新检查。

**需要审批的调用超时或断连后会重放吗？**

不会。结果未知时内核会暂停并要求先核对，不凭猜测重试；中断回合续接时已完成的工具也不会重跑，新的写操作与简历查看仍需逐次审批。

**没有模型 Key 可以做什么？**

使用 `none` 可以做本地自检、查看工具目录并执行只读命令；`none` 只禁用模型，不禁止招聘 CLI 或平台网络。自然语言回合需要配置 OpenAI Responses-compatible 或 Anthropic Messages-compatible 线路。

**支持哪些招聘平台和账号？**

平台接入由 `boss-agent-cli` 提供，本项目不内置平台协议。平台支持范围、登录方式与风控行为以上游 CLI 为准；平台登录使用隔离浏览器分区，模型与普通 renderer 不接收平台 Cookie。

**搜索为什么找不到已归档的聊天？**

归档会话默认不参与全局搜索。搜索面板底部提供「含已归档」开关并记住上次选择；开关关闭时，若仍有已归档聊天命中关键词，状态行下方会说明未包含的数量与开关位置，结果行对归档命中标注「已归档」。若未归档聊天为空而其余聊天都已归档，空态会说明「所有聊天都已归档」并指向底部同一开关。若内核未声明 `threadSearchArchived`（旧内核），空态会说明当前内核无法纳入归档，并提示升级内核。

**侧栏为什么看不到「已归档」分组？**

归档不会删除聊天，但「已归档」分组是本地显示偏好，默认关闭。在侧栏的显示选项中勾选「显示已归档的聊天」即可展开；所有聊天都已归档时，最近聊天页的空态也会提供「在侧栏显示已归档」入口。关闭分组不影响归档数据，也不影响搜索面板的「含已归档」开关。

**导出的会话会包含什么？脱敏到什么程度？**

导出默认省略工具结果，只保留结构与执行状态；凭据、环境变量、本机路径与候选人信息分别以固定标记打码，已知凭据连同 JSON 转义与 URL 编码形式一并替换。导出是只读操作：不修改会话，也不调用模型或工具。

**导出文件里的脱敏标记分别代表什么？**

导出正文用四个固定标记替代被替换的内容：`[已脱敏:凭据]`（API key、令牌、Cookie 等）、`[已脱敏:环境变量]`（`NAME=value` 形式的赋值）、`[已脱敏:本机路径]`（绝对路径通常只保留末段）、`[已打码:候选人信息]`（工具数据中识别到的姓名、邮箱、手机号等）。四类替换次数由导出文件自身给出：Markdown 与 HTML 在文末的「脱敏统计」，JSON 在顶层 `redaction.counts`，可作为分享前的核对清单；标记本身不含原文。

## 模型与运行时配置

桌面默认在「设置 → 模型与连接 → 模型配置」内直接保存线路、端点、模型与凭据，已保存字段覆盖启动环境中的同名变量，保存后点「重启内核」生效（细节见[模型配置来源](docs/USER_GUIDE.md#模型配置来源)）；下表的环境变量是脚本化与高级入口，未保存或已清除的字段继续继承环境。

桌面默认使用 OpenAI Responses-compatible 线路，通过 `BOSS_HARNESS_PROVIDER` 可选择 `openai`、`anthropic` 或 `none`：未设置或只有空白时按默认 `openai` 处理，只有显式设为 `auto` 才交给内核按凭据自动选择；内核 CLI 取消设置、留空或设为 `auto` 时都按凭据自动选择。

真实模型线路只有 OpenAI Responses-compatible 与 Anthropic Messages-compatible 两类，不支持 Chat Completions；Codex profile 的 `wire_api` 不是 `responses` 时会被拒绝，不能只改标识来适配只支持 Chat Completions 的服务。

| 场景 | 配置入口 |
| --- | --- |
| OpenAI Responses | `BOSS_HARNESS_OPENAI_BASE_URL`、`BOSS_HARNESS_OPENAI_API_KEY`；模型由命令行 `--model`、`BOSS_HARNESS_MODEL`、`BOSS_HARNESS_OPENAI_MODEL` 或 Codex profile 提供。 |
| 本地 Codex profile | 显式 OpenAI 配置缺项时，依次读取 `BOSS_HARNESS_CODEX_CONFIG`、`CODEX_HOME/config.toml`、`~/.codex/config.toml`。 |
| Anthropic Messages | 使用 `ANTHROPIC_*` 环境变量；`BOSS_HARNESS_ANTHROPIC_MODEL` 可指定默认模型。 |
| 桌面使用的解释器 | `BOSS_HARNESS_PYTHON`；未设置时使用仓库根目录的 `.venv/bin/python`，不存在则用 `python3`。 |
| 招聘 CLI 可执行文件 | 按 `BOSS_CLI_BIN`、并排的 `boss-agent-cli/.venv/bin/boss`、PATH 顺序查找。 |
| 两类本地状态 | `BOSS_CLI_DATA_DIR` 管理上游登录 / 平台状态；`BOSS_HARNESS_DIR` 管理本项目会话。 |
| 桌面配置目录 | `BOSS_HARNESS_USER_DATA_DIR` 指定现有且可读写的绝对目录，同时作为 Electron `userData` 与 `sessionData`；未设置或为空时沿用正常配置。 |

运行 `.venv/bin/boss-harness --check` 可做本地配置预检（加 `--format text` 输出终端可读文本）。配置优先级见[模型配置来源](docs/USER_GUIDE.md#模型配置来源)，请求期限、重试、审批期限、转向模式与附件配额等参数见[其他运行参数](docs/USER_GUIDE.md#其他运行参数)，检查码与故障排查见[本地配置自检](docs/USER_GUIDE.md#本地配置自检)和[桌面启动失败时的自检](docs/USER_GUIDE.md#桌面启动失败时的自检)。不要把 API key 或其他凭据写入仓库、配置样例或日志。

## 模块与扩展

内嵌 Python 应用可以通过 `ToolDefinition`、`ToolBundle` 和 `ApplicationService` 组合工具，或注入生命周期 hook。自定义工具仍须显式声明 schema、handler 和审批属性；任何外部或持久副作用都必须进入审批边界。默认招聘 bundle、平台登录能力和工具说明不会因为能力发现自动扩展。

需要评估请求预算、恢复、摘要、冷读、回合所有权或 JSON-RPC 契约时，请直接阅读[内核与业务契约参考](docs/TECHNICAL_REFERENCE.md)。

## 开发与验证

```sh
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -e ./harness
uv pip install --python .venv/bin/python build packaging
npm ci
npx install-electron --no
npm run check
npm run typecheck
npm run build
.venv/bin/python -m build ./harness --outdir dist/python
git diff --check
```

`npm run check` 在依赖安装后运行本地全量检查，涵盖源码与配置核对及离线行为验证；CI 由 Source build 与 Python 版本矩阵联合覆盖这些脚本，单项通过不能代替整套检查通过。运行条件和各脚本的覆盖范围见[构建前检查](docs/TECHNICAL_REFERENCE.md#构建前检查)。

以上命令可用于验证工作树中的未提交改动。提交与 PR 流程见[贡献与交付约定](CONTRIBUTING.md)，隔离发布构建见[发布约定](RELEASING.md#构建与验收)，待验收范围见[项目状态](docs/STATUS.md#待完成与待验收)。

## 项目导航

| 文档 | 内容 |
| --- | --- |
| [文档索引](docs/README.md) | 使用、桌面与内核文档的职责和入口。 |
| [让编码 Agent 协助安装](SETUP.md) | 从源码安装、自检与首次启动的分步指引；不包含凭据、模型调用与平台登录。 |
| [编码 Agent 仓库约定](AGENTS.md) | 项目定位、上游与参考项目、目录、验证、提交与招聘操作边界；供编码 Agent 与贡献者。 |
| [llms.txt](llms.txt) | 面向编码 Agent 的稳定入口：项目摘要、快速入口与契约文档的相对链接。 |
| [使用指南](docs/USER_GUIDE.md) | 模型配置、运行参数、自检、职位搜索、沟通列表、技能、队列和上游 CLI 设置。 |
| [桌面交互指南](docs/DESKTOP_GUIDE.md) | 搜索、审批、通知、会话查找、队列、长会话、界面偏好与导出行为。 |
| [内核与业务契约参考](docs/TECHNICAL_REFERENCE.md) | 请求边界、失败恢复、上下文预算、资源上限、模块接口与构建前检查。 |
| [项目状态与待验收范围](docs/STATUS.md) | 源码候选与实际发布的区别、已具备能力、待完成事项与非目标。 |
| [贡献与交付约定](CONTRIBUTING.md) | 开发约定、本地验证、提交格式、PR 与文档同步。 |
| [版本交付与项目介绍](RELEASING.md) | 版本节奏、版本一致性、发布验证与对外介绍。 |
| [版本变化](CHANGELOG.md) · [Releases](https://github.com/can4hou6joeng4/boss-harness/releases) | 每个源码候选的变化；已发布 tag、说明与可下载资产。 |
| [上游吸收记录](UPSTREAM.md) | Pi 等参考项目的来源、取舍和适配差异。 |
| [安全政策](SECURITY.md) · [支持与问题分流](SUPPORT.md) · [行为准则](CODE_OF_CONDUCT.md) | 安全报告渠道、提问入口与社区参与预期。 |

## English overview

BOSS Harness is an agent harness for recruiting tasks: a desktop workbench that connects model turns, recruiting tools, and recoverable sessions into one bounded workflow. Recruiting actions always run through the separately installed `boss-agent-cli` subprocess; this repository owns the execution loop, context, sessions, approvals, and the Electron shell.

- **Architecture**: Electron + React + TypeScript desktop shell, a Python ≥ 3.10 kernel, and a stdio JSON-RPC `0.2.0` process boundary. The shell does not import kernel code.
- **Requirements**: Node.js 24+ for the desktop source build; on macOS, Electron 44+ requires macOS 13 or later (see the desktop package and lock file for the pinned version). This desktop requirement does not apply to the standalone Python kernel wheel. Windows / Linux desktop startup and rendering have not been validated on real systems.
- **Source setup**: install Node.js 24+, Python 3.10+ (3.12 recommended), `uv`, and the repository dependencies; `npm ci` does not download the Electron runtime, so `npx install-electron --no` must fetch and verify it over the network. Then run `uv venv --python 3.12 .venv`, `uv pip install --python .venv/bin/python -e ./harness`, and launch with `BOSS_HARNESS_PROVIDER=none npm run dev`. The Chinese [Quick start](#快速开始) has the full first-run commands; this overview is not a complete installation guide.
- **Execution**: streaming turns, steering / follow-up queues, per-action approvals and stop, append-only JSONL history with SQLite indexing, context budgets and compaction tasks, bounded read-only workspace instructions re-read every turn, durable restore, branch-aware session state, and explicit turn continuation behind a read-only precheck (completed tools are not re-run; new writes still require per-call approval).
- **Safety boundary**: 14 allowlisted tools (12 read-only plus two actions—greeting and resume viewing—that require approval on every call) form the business allowlist. The model also always receives one read-only kernel tool, `read_session_tool_result`, so it sees 15 tools under the default approval policy; new desktop sessions are read-only and expose the 12 recruiting read-only tools plus that kernel tool. Capability discovery never grants permissions; the business CLI browser source can be overridden per process via `BOSS_HARNESS_BROWSER_SOURCE`; neither the model nor the workbench renderer receives platform cookies.
- **Data flow**: data leaves the machine along only two paths — the configured model route receives the context needed for a turn or summary (system prompt, messages including attachment text, tool definitions and results, workspace instructions, and summary jobs), and recruiting tools reach the platform through the local `boss-agent-cli`, which uses its own login state and browser source. Session records, attachment files, and UI preferences stay in local state directories and browser storage; the repository code contains no telemetry, crash reporting, or update checks.
- **Model routes**: OpenAI Responses-compatible endpoints (Codex or an explicit endpoint), Anthropic Messages-compatible endpoints, or `none`, sharing the same turn and tool contract. Chat Completions is not supported. `none` disables the model only; recruiting CLI commands can still run.
- **Desktop**: the renderer reaches the main process only through a single `window.boss` preload bridge over host-validated IPC, under a local-only CSP. The workbench shows the persistent turn queue, workspace skills and auto-compaction settings; platform login runs in an isolated browser partition and session export is sanitized.
- **Isolated desktop profile**: set `BOSS_HARNESS_USER_DATA_DIR` to an existing writable absolute directory before launch to place window state, saved model settings and Chromium storage under one chosen `userData` / `sessionData` directory without reading or migrating the normal profile. Leaving it unset or blank keeps normal startup and legacy adoption; invalid paths or conflicts with `--user-data-dir` / `--session-data` exit before the app opens instead of falling back.
- **Design notes**: the kernel follows Pi's agent-harness / durable design ideas but implements this project's recruiting safety contract independently. A read-only review log of external reference repositories is kept in [UPSTREAM.md](UPSTREAM.md); those projects are not upstreams and their links do not imply endorsement.
- **Status**: `main` is the development branch and source candidates are not releases; use [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) for published versions. The desktop is built from source and has no standalone installer yet. [Project status](docs/STATUS.md) lists implemented, pending and non-goal boundaries.

**Common questions**

- **How is this different from connecting a model directly to a recruiting site?** The model proposes structured calls; the harness validates parameters, limits tool scope, approves each consequential call, and persists every step. Capability discovery cannot widen permissions or bypass approval.
- **Why does the default recruiting allowlist have only 14 tools?** The default recruiting allowlist stays minimal: 12 read-only tools plus two actions—greeting and resume viewing—that require approval on every call. The model also always receives one read-only kernel tool, `read_session_tool_result`, to page through saved tool results in the current session without calling the recruiting platform; it does not widen recruiting permissions or approval scope, so the model sees 15 tools under the default approval policy, or the 12 recruiting read-only tools plus that kernel tool under the desktop read-only policy. Extending the allowlist needs an explicit schema, handler and approval attribute; new upstream commands do not grant permissions automatically.
- **Where are sessions and attachments stored?** In local state directories and browser storage. Data leaves the machine only along the model route and the local `boss-agent-cli`; the repository code contains no telemetry, crash reporting, or update checks.
- **What happens after a write times out or disconnects?** The kernel pauses and asks for verification instead of retrying from a guess. Continuing an interrupted turn does not re-run completed tools, and new writes still require per-call approval.
- **What can I do without a model key?** With `none` you can run local self-checks, inspect the tool catalog and execute read-only commands. `none` disables the model only; recruiting CLI commands can still run.
- **Which recruiting platforms are supported?** Platform access comes from `boss-agent-cli`; this repository does not embed platform protocols. Login runs in an isolated browser partition, and neither the model nor the ordinary renderer receives platform cookies.
- **Why can't search find an archived chat?** Archived sessions are excluded from global search by default. The search dialog has an "Include archived" toggle and remembers your last choice; while it is off, a note below the status line reports how many archived chats match the query but are not included, and archived hits are labeled in the results. If every chat is archived, the empty state says all chats are archived and points to the toggle. When the kernel does not support searching archived chats, the empty state explains that archived chats cannot be included until the kernel is upgraded.
- **Why is there no Archived group in the sidebar?** Archiving does not delete a chat, but the Archived group is a local display preference and is off by default. Enable "Show archived chats" in the sidebar display options; when every chat is archived, the Recent chats empty state also offers a button that turns the group on. Hiding the group does not affect archived data or the search dialog's "Include archived" toggle.
- **What does a session export include, and how is it redacted?** Tool results are omitted by default; the export keeps structure and execution status. Credentials, environment values, local paths and candidate details are replaced with fixed markers, and known credentials are replaced in JSON-escaped and URL-encoded forms too. Export is read-only: it does not modify the session or call the model and tools.
- **What do the redaction markers in an exported file mean?** The export uses four fixed markers for credentials, environment values, local paths and candidate details; replacement counts per category appear in the closing summary for Markdown and HTML and in the top-level `redaction.counts` for JSON, so a file can be checked before sharing, and the markers never contain the original text.

See [Quick start](#快速开始) for setup. After installing the dependencies in the [development guide](CONTRIBUTING.md), use `npm run check` for all local source and offline behavior checks. CI covers these scripts across Source build and the Python version matrix; a successful Source build alone does not mean the complete check suite passed.

Further documentation is available in Chinese in the [user guide](docs/USER_GUIDE.md), [desktop guide](docs/DESKTOP_GUIDE.md), and [technical reference](docs/TECHNICAL_REFERENCE.md). Coding agents can start from [llms.txt](llms.txt) and [AGENTS.md](AGENTS.md).

## License

本项目采用 [MIT License](LICENSE)；Python wheel / sdist 随附相同许可文本，第三方依赖遵循各自许可证。

欢迎通过 [Issues](https://github.com/can4hou6joeng4/boss-harness/issues) 反馈可复现的问题、使用场景或集成建议。向其他社区介绍本项目时，请遵守[发布约定中的对外介绍规则](RELEASING.md#对外介绍)，只写可验证的当前版本、来源与安装范围；参考项目的链接不代表其维护者背书。
