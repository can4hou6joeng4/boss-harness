# 项目状态与待验收范围

本页说明 BOSS Harness 当前可核实的能力、尚未完成的范围与不承诺的事项。版本号以根 [package.json](../package.json) 和 [CHANGELOG](../CHANGELOG.md) 为准；实际发布以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准。

> **English summary**: `main` is the development branch. The latest published prerelease is `v0.2.0-rc.1268`; its tag, release notes and downloadable asset hashes were checked on 2026-12-18. Later source candidates on `main` have not been published. The desktop is built from source and has no standalone installer. npm / PyPI publishing, real-model and real-platform acceptance, and signed installers remain pending. See the [English overview](../README.md#english-overview) for architecture and setup.

## 发布状态

- `main` 是开发分支，源码候选号随合并推进，不等同于已发布版本。
- 最新实际预发布为 [`v0.2.0-rc.1268`](https://github.com/can4hou6joeng4/boss-harness/releases/tag/v0.2.0-rc.1268)。桌面从源码构建，尚无独立安装包或签名发行。
- 本次聚合 rc.1262–rc.1268 的改动：rc.1262 同步 rc.1261 发布状态与复验范围；rc.1263 剪贴板写入失败原因按 Unicode 码点截断；rc.1264 会话恢复条目 id、重复提示与失败详情按 Unicode 码点校验与截断；rc.1265 用量映射重复回合 / 摘要任务标识提示按 Unicode 码点截断；rc.1266 分支摘要读取失败原因按 Unicode 码点截断；rc.1267 导出弹窗内核拒绝原因按 Unicode 码点截断并保留 RPC 错误码；rc.1268 准备本次预发布。远程 annotated tag（对象 `702d7d17d427fd1d050caf49e6fc30a4b99a6317`）指向发布提交 `0b2b8f532a589a411b92c593e992b9a0d4143b93`；发布准备见 [Issue #4701](https://github.com/can4hou6joeng4/boss-harness/issues/4701) 与 [PR #4702](https://github.com/can4hou6joeng4/boss-harness/pull/4702)，该提交的 8 项远程检查、主干 Build（50205368465）与 Dependency Graph（50205373568）均通过。
- 2026-12-18 从 GitHub Release 重新下载四项资产，以下为实测 SHA-256，与 GitHub 资产摘要及发布构建一致：
  - `boss_harness-0.2.0rc1268-py3-none-any.whl`（426876 字节）：`92f63ac0133eb81b741b124e8cf8886e2c7c2b42400c265d14dfb132a1211d4a`。
  - `boss_harness-0.2.0rc1268.tar.gz`（387078 字节）：`03d24b2af736d8d6f214aab4e84ffbc3b5b982b1a4954fb70679cc1a110b63b7`。
  - `build-info.json`（609 字节）：`b45f4f677147a6dfe1537cee9640f6349c6de7e6efcceb6d82bc1158bb0ed07c`。
  - `SHA256SUMS.txt`（288 字节）：`19e4b94086e5fdf9cfd33fcf93eec9ae9437089df238d75a46c6deb373a13f2f`。
- 正式 wheel / sdist 与远程回下载产物分别在全新 Python 3.12.13 隔离环境以 `--no-deps` 安装，均报告 `boss-harness 0.2.0rc1268`，`--check --provider none --format json` 返回 `ok=true`、0 错误与仅 1 项预期 `MODEL_DISABLED` 警告；两份分发包各 60 项内核源码与发布归档逐字一致。远程四项资产回下载后与本地构建逐字节一致，`shasum -a 256 -c` 全部通过；`build-info.json` 记录 `schemaVersion: 2`、`sourceRef: refs/heads/main` 与 `builtAt: 2026-12-18T01:59:23Z`；发布提交独立 `git archive` 归档内的 `npm ci`、完整 367 项检查、类型检查与源码构建通过。本次未重新执行真实 Electron 桌面交互、真实模型、真实招聘 CLI、真实平台、Windows / Linux 整机或独立安装包验收。
- 本次预发布后候选阈值重置为 0/5，后续准备见 [Issue #2351](https://github.com/can4hou6joeng4/boss-harness/issues/2351)。
- Python wheel / sdist 可构建并隔离安装，但尚未发布到 npm 或 PyPI。
- 社区介绍草稿保存在 [Issue #2312](https://github.com/can4hou6joeng4/boss-harness/issues/2312)，尚未向外部渠道发送；发送目标与正文按[对外介绍](../RELEASING.md#对外介绍)的规则单独确认。
- 源码采用 MIT 许可证；仓库可见性与许可证不因发布候选而改变。

## 已具备

- 执行循环：流式回合、steering / follow-up 队列、逐次审批与停止、连续同名同参调用的内存态提醒（仅提示、不阻断、不持久化）、持久化与恢复。
- 上下文：预算、分段摘要、自动压缩与溢出恢复；摘要任务可查询；模型摘要为空、超长或过短 / 纯占位时按压缩失败处理、不写检查点；超长工具结果与模型可见预览按中间截断保留头尾（失败结果的 `recovery=` 与成功结果的 `total` 不再被切掉），极小预算下摘要长度不越界；工作区常驻说明（有界、只读、每回合重新读取，内容不授予工具权限）。
- 会话：append-only JSONL、SQLite 索引、冻结快照、分支（含被放弃分支摘要与按当前分支的末回合状态）、中断回合续接（只读预检、已完成工具不重跑）、归档与删除、导出脱敏，并在导出与上下文编辑中区分 Harness 失败 / 阻断提示与未完成模型输出（两者都不会进入后续模型上下文）；导出工具参数键名与用量标识先脱敏再截断，默认导出对工具参数键名按默认口径打码个人信息，`includeToolResults=true` 保持既有的凭据与路径脱敏口径、不另做个人信息打码；会话导出的 Markdown / HTML 回合标题使用中文千分位，JSON 的 `turns[].index` 保持数值。
- 工具边界：14 个 allowlist 工具（13 个只读工具与需逐次审批的 `boss_hr_greet`）；桌面新建会话固定使用只读策略；业务 CLI 的浏览器来源可按进程覆盖（`BOSS_HARNESS_BROWSER_SOURCE`），只在启动阶段校验取值，不读取浏览器或 Cookie；CLI 2.0 的 `INVALID_PARAM` 失败回执接受合法祖先命名空间与入口诊断根 `boss`；生命周期 hook 与请求策略的文本预览先对完整文本脱敏再按原上限截断，PEM 私钥规则不跨越下一次 `BEGIN`，空 stdout 的 CLI 错误消息先对完整 stderr 脱敏再截断到 400 字符；CLI 失败回执的 `error` / `data` / `hints` / `pagination` 字符串值先递归脱敏再返回，避免上游回显的凭据进入会话记录或模型上下文。
- 桌面：
  - 审批卡、会话查找与通知面板：刷新失败提示、最近刷新时间、页面重新可见时立即刷新，未读徽标轮询统一经页面可见性判定；审批期限超过单次计时器上限时按真实剩余时间分段续排，提前唤醒或时钟回拨按剩余时间重排，到期只触发一次且取消可清除续排。
  - 平台登录：登录取消、失败或风控阻断后清空旧页面身份；面板在切换会话、浏览器实例、状态或可用性后清空旧浏览器错误与遮挡提示，只采纳最新控制回执；登录打开失败时按会话收起本次尝试的分栏，不再残留空白分栏。
  - 任务队列面板：暂停项重试与撤回、批量重新排队（进行中保持进度与停止入口）、完整输入核对与读取失败后的焦点回退、把排队 follow-up 转为当前回合 steering。提交结果未知时可核对原请求，结果只结算发起时的草稿与提交代数，同编号重试的新尝试受到保护。
  - 技能选择器与工作区技能管理（工作区、用户级与内置来源）；自动压缩策略设置。
  - 应用内模型配置：设置页保存线路、端点、模型、凭据与推理强度（凭据经系统凭据加密，界面只显示是否已设置），保存覆盖启动环境同名变量；重启内核前确认进行中的回合，重启与重新连接后核对内核报告的线路是否生效；保存后到重启前的待重启横幅常驻在模型配置行（关闭设置再打开仍在），模型服务测试同时说明结果来自旧配置，内核被重建（含崩溃后的自动恢复）后两者自动清除。保存与重启互斥；线路核对只接受最新一次结果，保存、重启与重新连接都会作废在途核对；关闭设置、切换分区、打开快捷键、登录、退出应用与关闭窗口都会确认未保存的模型草稿与自动压缩默认值，保存失败与重启失败使用警示样式；模型配置读取失败时保存返回 `read-failed` 且不覆盖磁盘上的已有凭据。保存期间模型表单的 10 个控件全部禁用，保存、重启内核与重新连接三者互斥；模型配置读取失败时可就地重新读取，读取在途显示忙碌态，重试结算后把焦点交给表单或交回入口按钮；配置写入使用进程内唯一临时名、`wx` 排他创建、0600 权限与原子替换。
  - 窗口装饰按平台分支：macOS 用 `hiddenInset` 把系统红绿灯嵌入自绘标题栏，其余平台用系统默认标题栏与跟随明暗主题的不透明底色；自绘装饰圆点只在 macOS 渲染。
  - 桌面配置目录隔离：设置 `BOSS_HARNESS_USER_DATA_DIR` 时，窗口状态、应用内模型配置与 Chromium 存储归入同一所选目录，且不读取或迁移旧产品目录；未设置或空白时保持既有启动与旧目录接管。
  - 启动失败与手动配置自检：内核、协议、Python 与 Unicode 版本展示，协议不一致提示，错误与警告分列，结果可复制；手动与自动自检共享单进程额度，自检进程关闭后才释放额度，确认退出时取消排队并最多等待已启动自检关闭 2 秒；本地 CLI 连接检查的成功文案不再固定宣称 v1 JSON 契约，缺失登录态在平台在线验证前先阻断。
  - 驾驶舱恢复上次查看的分区并按秒推进运行时长；运行时长与回合结束通知共用同一文案，半秒及以上进位，无法识别时显示「未知」。搜索面板记住「含已归档」勾选。
  - 文本上限与内核同源：会话用量说明、驾驶舱工具描述、通知分组标题、本地 Markdown 导出标题与输入区引用片段、输入区技能标签名称与描述、渲染异常摘要与详情、渲染层内核错误文案、审批系统通知标题与正文、平台登录失败诊断消息、剪贴板写入失败原因、队列刷新原因与撤回预览、续接预检回执的提示 / 原因 / 原因码、界面加载与崩溃诊断页原因、附件读取失败原因、分支摘要读取失败原因、导出弹窗内核拒绝原因按 Unicode 码点截断并保留既有 RPC 错误码 / `data.code` 后缀；技能目录回执（标识、名称、描述）、未加载问题清单（标识、原因）、上下文编辑回执（身份、原文、当前文本与原因）与会话恢复条目 id 按 Unicode 码点校验，会话恢复重复提示与失败详情、用量映射重复回合 / 摘要任务标识提示按 Unicode 码点截断；队列与回合技能 id 按 1–200 个 Unicode 码点校验；输入区历史调取 20000 字符上限按 Unicode 码点判断，粘贴转附件阈值按 5000 个 Unicode 码点判断；emoji 等补充平面字符不再被按 UTF-16 码元误判。
  - 模型与摘要字段按 Unicode 码点统一：桌面模型目录、会话列表、恢复快照、连接报告、连接提示、握手状态、驾驶舱与主进程模型切换按 Unicode 码点校验 200 码点模型；桌面模型配置上限为 200 码点并拒绝空白，与内核一致；自动压缩默认模型、摘要任务回执与 `session/error` 提示正文按 Unicode 码点校验或截断，emoji 等补充平面字符不再被按 UTF-16 码元误判。
  - 计数与字节数使用中文千分位（包括删除聊天确认框的本机清理计数、长会话回合序号、分支目标与用量 / CSV 回合标签）；附件大小不足 1000 字节按字节显示，达到后按十进制 KB 就近取整。上下文构成的读屏占比相加为 100，色条仍按精确比例绘制。
  - 归档能力缺失时本地记录不生效；开关关闭时在状态行说明未包含的已归档聊天，提示经 live region 播报。
- 协议：stdio JSON-RPC `0.2.0`；握手、请求预算、错误码与通知有静态核对，真实 stdio 进程还核对畸形帧后的存活、通知静默、超长帧有序退出与信号关闭；请求期限超过平台计时器单次上限时分段等待，避免计时线程溢出后请求永不结算。
- 工程检查包括源码与配置核对、离线行为验证、依赖审计和 TypeScript 检查。CI 构建 Electron 源码和 Python 分发包，验证 Python 包的隔离安装，并在 Python 3.10–3.14 上运行部分检查和源码编译。各脚本的覆盖范围见[构建前检查](TECHNICAL_REFERENCE.md#构建前检查)。

## 待完成与待验收

- 独立安装包、代码签名与 macOS / Windows / Linux 完整安装验收。
- Windows 与 Linux 的窗口渲染只在检查中按平台返回值核对，尚未在真实系统上验收。
- 真实模型线路、真实招聘平台账号与浏览器登录的完整验收。
- 旧分叉会话的续接摘要迁移：rc.422 之前创建的分叉没有重算继承的边界摘要，其续接会被拒绝（详见[技术参考](TECHNICAL_REFERENCE.md#中断回合续接)）；日志 append-only，尚无就地迁移方案。
- 下一次实际预发布：候选聚合与授权清单继续在 [Issue #2351](https://github.com/can4hou6joeng4/boss-harness/issues/2351) 滚动维护；候选预发布的 tag、GitHub Release 与资产上传按持续授权执行，发布后按[合并与发布](../RELEASING.md#合并与发布)再次核对远程记录；npm / PyPI 与社区发送仍需单独授权。
- npm / PyPI 发布渠道尚未启用，发布需单独授权。

## 非目标

- 自动投递、批量沟通或绕过平台风控与验证码。
- 在仓库、Issue 或日志中保存凭据、Cookie、真实候选人资料或真实会话。
- 把 Electron `out/` 目录或 CI 构建产物称作独立安装包。
- 用本地离线验证代替真实平台或签名安装包验收。

## 参与方式

- 先按[支持与问题分流](../SUPPORT.md)选择入口；缺陷使用 Bug 模板，建议使用 Feature 模板。
- 安全问题按[安全政策](../SECURITY.md)私下报告。
- 开发、验证、提交与 PR 约定见[贡献与交付约定](../CONTRIBUTING.md)。
- 候选版本节奏、构建与对外介绍见[版本交付与项目介绍](../RELEASING.md)。
