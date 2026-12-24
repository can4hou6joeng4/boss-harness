# 项目状态与待验收范围

本页说明 BOSS Harness 当前可核实的能力、尚未完成的范围与不承诺的事项。版本号以根 [package.json](../package.json) 和 [CHANGELOG](../CHANGELOG.md) 为准；实际发布以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准。

> **English summary**: `main` is the development branch. The latest published prerelease is `v0.2.0-rc.1488`; its tag, release notes and downloadable asset hashes were checked on 2026-12-24. Later source candidates on `main` have not been published. The desktop is built from source and has no standalone installer. npm / PyPI publishing, real-model and real-platform acceptance, and signed installers remain pending. See the [English overview](../README.md#english-overview) for architecture and setup.

## 发布状态

- `main` 是开发分支，源码候选号随合并推进，不等同于已发布版本。
- 截至 2026-12-24，最新实际预发布为 [`v0.2.0-rc.1488`](https://github.com/can4hou6joeng4/boss-harness/releases/tag/v0.2.0-rc.1488)。桌面从源码构建，尚无独立安装包或签名发行。
- 本次自上一实际预发布 [`v0.2.0-rc.1473`](https://github.com/can4hou6joeng4/boss-harness/releases/tag/v0.2.0-rc.1473)（发布提交 `aa500b5e5c0b9981386d2a575136b83aa9455053`）聚合 `rc.1474`–`rc.1486` 共 12 次用户可见源码合入：`rc.1474` 平台登录浏览器改用内存分区，避免认证 cookie 落盘与分区目录累积（[Issue #5010](https://github.com/can4hou6joeng4/boss-harness/issues/5010)、[PR #5088](https://github.com/can4hou6joeng4/boss-harness/pull/5088)）；`rc.1475` steering 提交失败逐项隔离（[Issue #5013](https://github.com/can4hou6joeng4/boss-harness/issues/5013)、[PR #5104](https://github.com/can4hou6joeng4/boss-harness/pull/5104)）；`rc.1476` 会话头 v2-only 决策补正式决策记录（[Issue #5031](https://github.com/can4hou6joeng4/boss-harness/issues/5031)、[PR #5095](https://github.com/can4hou6joeng4/boss-harness/pull/5095)）；`rc.1477` 修复 app-client 请求代际竞态（[Issue #5021](https://github.com/can4hou6joeng4/boss-harness/issues/5021)、[PR #5093](https://github.com/can4hou6joeng4/boss-harness/pull/5093)）；`rc.1478` 显示器拓扑变化前保存窗口位置，且关窗确认后的退出不再二次弹窗（[Issue #5025](https://github.com/can4hou6joeng4/boss-harness/issues/5025)、[PR #5099](https://github.com/can4hou6joeng4/boss-harness/pull/5099)）；`rc.1479` 修复重新排队按 `clientUserMessageId` 的幂等性缺失（[Issue #5022](https://github.com/can4hou6joeng4/boss-harness/issues/5022)、[PR #5098](https://github.com/can4hou6joeng4/boss-harness/pull/5098)）；`rc.1480` 握手校验服务端协议版本（[Issue #5020](https://github.com/can4hou6joeng4/boss-harness/issues/5020)、[PR #5097](https://github.com/can4hou6joeng4/boss-harness/pull/5097)）；`rc.1482` 凭据写入补 fsync、旧目录接管失败重建 userData（[Issue #5027](https://github.com/can4hou6joeng4/boss-harness/issues/5027)、[PR #5103](https://github.com/can4hou6joeng4/boss-harness/pull/5103)）；`rc.1484` 文档一致性修正：检查计数守卫、开发安装命令与 CONTRIBUTING 失实描述（[Issue #5028](https://github.com/can4hou6joeng4/boss-harness/issues/5028)、[PR #5105](https://github.com/can4hou6joeng4/boss-harness/pull/5105)）；`rc.1486` 1.0 信封 command 错配时拒绝并暂停（[Issue #5008](https://github.com/can4hou6joeng4/boss-harness/issues/5008)、[PR #5096](https://github.com/can4hou6joeng4/boss-harness/pull/5096)）。`rc.1481`、`rc.1483`、`rc.1485` 为跳号（对应交付改由后续候选或仍在途的并行 PR 承载），不计入。远程 annotated tag（对象 `759f8fbf43768afafcb21e8176ffb031e641818f`）指向发布提交 `ad69a0d12c4bb732d4fc8b6d8ec0e90b543eb00f`；发布准备见 [PR #5114](https://github.com/can4hou6joeng4/boss-harness/pull/5114)，发布提交主干 Source build 与 Python 3.10–3.14 矩阵均成功。
- 2026-12-24 从 GitHub Release 重新下载四项资产，以下为实测 SHA-256，与 GitHub 预发布资产摘要及 Release 记录一致（`isDraft=false`、`isPrerelease=true`）：
  - `boss_harness-0.2.0rc1488-py3-none-any.whl`（498675 字节）：`3051fc23…bdfb`。
  - `boss_harness-0.2.0rc1488.tar.gz`（453989 字节）：`0b840f79…7e6e`。
  - `build-info.json`（1916 字节，`859f34b9…6330`）：记录 `schemaVersion: 3`、`sourceCommit: ad69a0d12c4bb732d4fc8b6d8ec0e90b543eb00f` 与发布工具链固定解析出的 `pythonVersion`（防漂移，由发布 CI 写入）。
  - `SHA256SUMS.txt`（288 字节，`09cbb781…9b56`）：与前两项资产的官方摘要一并上传。
- 远程四项资产回下载后，`shasum -a 256 -c SHA256SUMS.txt` 全部通过；wheel 与 sdist 分别在全新 Python 3.12 隔离 HOME 安装，均报告 `boss-harness 0.2.0rc1488`，执行 `--check --provider none --format json` 返回 `ok=true`。本次未重新执行真实 Electron 桌面交互、真实模型、真实招聘 CLI、真实平台、Windows / Linux 整机或独立安装包验收；`--provider none` 不代表禁止招聘 CLI 或平台网络，npm / PyPI 发布与第三方社区发送未执行。
- 本次预发布后候选阈值重置为 0/5，后续准备见 [Issue #2351](https://github.com/can4hou6joeng4/boss-harness/issues/2351)。
- Python wheel / sdist 可构建并隔离安装，但尚未发布到 npm 或 PyPI。
- 社区介绍草稿保存在 [Issue #2312](https://github.com/can4hou6joeng4/boss-harness/issues/2312)，尚未向外部渠道发送；发送目标与正文按[对外介绍](../RELEASING.md#对外介绍)的规则单独确认。
- 源码采用 MIT 许可证；仓库可见性与许可证不因发布候选而改变。

## 已具备

- 执行循环：流式回合、steering / follow-up 队列、逐次审批与停止、连续同名同参调用的内存态提醒（仅提示、不阻断、不持久化）、任务读取保留结算失败恢复原因；模型流对超长用量数字串按有限边界收敛，不因十进制位数限制中断；服务端要求等待超过本机 8 秒上限的 `Retry-After`（含标准 HTTP-date 写法）停止自动重试，不提前重发或消耗共享恢复预算；模型错误 `provider_code` 在脱敏会改写时拒绝该字段；Anthropic 上下文窗口超限显式归类为 `CONTEXT_OVERFLOW`，未知 / 缺失停止原因、未关闭内容块、非法块索引 / 顺序与零工具 `tool_use` 均失败关闭且不重试；OpenAI `message` / `reasoning` 输出项 `item.id` 冲突在产出正文或终态前失败关闭；OpenAI SDK 流内 `APIError` 按结构化瞬时错误在首个可见内容前重试并共用恢复预算；模型重试起点 / 终点通知在宿主边界统一脱敏；关闭重试退避中的模型流会归还尚未提交的恢复预算，惰性流在首次迭代前取消不再发起底层 SDK 请求；并行工具执行不再阻塞内核关闭；自动拒答或审批到期 / 失效回包失败时释放待答请求槽位，成功后重复响应不二次发送；持久化与恢复。
- 上下文：预算（含合法的小于等于 0 输入预算回执，其余核心计数仍要求非负安全整数）、分段摘要、自动压缩与溢出恢复；摘要前对超大工具结果和超长材料做确定性预算投影（普通规模逐字节不变，原始记录不改写；投影后仍超预算时明确失败）；摘要任务可查询；模型摘要为空、超长或过短 / 纯占位时按压缩失败处理、不写检查点；超长工具结果与模型可见预览按中间截断保留头尾（失败结果的 `recovery=` 与成功结果的 `total` 不再被切掉），极小预算下摘要长度不越界；工作区常驻说明（有界、只读、每回合重新读取，内容不授予工具权限）；工作区技能与常驻说明拒绝祖先符号链接越界，读写、枚举、创建、替换与删除统一从已解析工作区根逐级检查并 fail-closed；工作区说明写入增加摘要前置条件与冲突拒绝（存在分支摘要时按当前分支配额校准，冲突写入明确拒绝而不覆盖）；用户级技能根经符号链接解析并核对真实父目录与根目录所有权、权限与 ACL，共享 / sticky / 他人所有 / 平台能力缺失等情形一律 fail closed，错误文案不含外部绝对路径或目录名。
- 会话：append-only JSONL、SQLite 索引、冻结快照、会话头未知或畸形版本失败关闭、分支（含被放弃分支摘要与按当前分支的末回合状态，损坏叶指针沿用有效分支）、中断回合续接（只读预检、已完成工具不重跑）、归档与删除、默认导出对 Windows / UNC 路径特殊字符、撇号、闭合引号与延续路径、多换行环境变量赋值、RFC 9110 `token` 自定义认证 scheme 与转义嵌套 JSON 凭据做边界脱敏，并保持 `includeToolResults=true` 内层 JSON 可解析；导出与上下文编辑区分 Harness 失败 / 阻断提示与未完成模型输出（两者都不会进入后续模型上下文）；审批裁决与归档的跨实例读改写在同一 SQLite 写事务内完成；非 WAL 索引初始化遇短暂写锁按有界退避重试，WAL 切换失败关闭，sidecar 权限竞态按单调截止时间重试，不再阻断启动；恢复循环容忍非字符串回合状态，畸形状态收敛为错误终态而不阻断健康会话；启动清理 checkpoint 遗留候选并收紧 sidecar 锁边界，摘要 checkpoint 提交后的目录同步失败不再被误判为未提交；链式续接保留累计已完成工具调用与同会话旧回合终态屏障；导出工具参数键名与用量标识先脱敏再截断，默认导出对工具参数键名、工具执行状态、审批时间、默认错误码与队列标识 / 失败码按默认口径打码个人信息，`includeToolResults=true` 保持既有的凭据与路径脱敏口径、不另做个人信息打码；会话导出队列块纳入 `maxBytes` 字节预算，超预算时明确失败而不静默截断；会话导出的 Markdown / HTML 回合标题使用中文千分位，JSON 的 `turns[].index` 保持数值。
- 工具边界：14 个 allowlist 工具（12 个只读工具与需逐次审批的 `boss_hr_greet`、`boss_hr_resume`）均为业务工具；模型另固定获得 1 个只读内核工具 `read_session_tool_result`，默认审批策略下共 15 个工具，桌面只读会话为 12 个招聘只读工具加该内核工具，桌面新建会话固定使用只读策略；业务 CLI 的浏览器来源可按进程覆盖（`BOSS_HARNESS_BROWSER_SOURCE`），只在启动阶段校验取值，不读取浏览器或 Cookie，支持上游 `httpx-only`；`boss_hr_greet.lid` 允许空串并原样传递 `--lid=`，Windows 子进程设置 `BOSS_MCP_LITERAL_ARGV=1` 避免上游 Click 二次展开参数；全部平台的内核子进程固定 `PYTHONIOENCODING=utf-8`，不修改宿主环境；CLI 2.0 的 `INVALID_PARAM` 失败回执接受合法祖先命名空间与入口诊断根 `boss`；生命周期 hook 与请求策略的文本预览先对完整文本脱敏再按原上限截断，PEM 私钥规则不跨越下一次 `BEGIN`，空 stdout 的 CLI 错误消息先对完整 stderr 脱敏再截断到 400 字符；CLI 失败回执的 `error` / `data` / `hints` / `pagination` 字符串值先递归脱敏再返回，避免上游回显的凭据进入会话记录或模型上下文。
- 桌面：
  - 渲染层白名单不暴露同步 `context/compact` 与未使用的 `attachment/add`、`attachment/read`；桌面附件只在渲染层经文件选择器、拖入或粘贴的浏览器 `File` 读取文本，不提交工作区路径。
  - 审批卡、会话查找与通知面板：刷新失败提示、最近刷新时间、页面重新可见时立即刷新，未读徽标轮询统一经页面可见性判定；审批截止时间只接受带秒与时区且日历字段合法的完整 ISO 时间，无法解析时回退初始化期限，明确合法的过去时间仍拒绝；期限换算的有限数值溢出饱和到有限边界，不产生 `Infinity`；期限超过单次计时器上限时按真实剩余时间分段续排，提前唤醒或时钟回拨按剩余时间重排，到期只触发一次且取消可清除续排。
  - 平台登录：登录取消、失败或风控阻断后清空旧页面身份；取消、重开与主框架加载失败按代际 / attempt 归属隔离，迟到回执不得取消新登录尝试；面板在切换会话、浏览器实例、状态或可用性后清空旧浏览器错误与遮挡提示，只采纳最新控制回执；登录打开失败时按会话收起本次尝试的分栏，不再残留空白分栏。
  - 任务队列面板：暂停项重试与撤回、批量重新排队（进行中保持进度与停止入口）、完整输入核对与读取失败后的焦点回退、把排队 follow-up 转为当前回合 steering。提交结果未知时可核对原请求，结果只结算发起时的草稿与提交代数，同编号重试的新尝试受到保护。
  - 提交与确认状态：Composer 发送回调异常（rejected Promise 或同步抛出）解除 `submitting` 提交锁并保留正文、附件与技能，队列发送保留原请求标识并提供「恢复待确认消息」与「核对服务端队列」，内核明确 RPC 拒绝时才清除待核对请求；结构化提问卡先置 `submitting`、以同步 ref 防连点，只按发送回执（`true` / `undefined` / `false` / `"uncertain"`）迁移到 `sent` / `rejected` / `uncertain`，失败与待核对分支保留选择与卡片并提供「重试提交」，不自动重发；内联确认（分支替换 / 建议模板 / 工作区离开）取消后共用焦点钩子，把焦点交还触发控件或其合理兜底目标，用户已移动焦点时不抢占；提交型 RPC 错误保留其错误语义、避免误报未生效，搜索关键词高亮与设置焦点环的对比度经无障碍核对，Tooltip 补齐描述关联并在纯图标场景隐藏冗余文本。
  - 技能选择器与工作区技能管理（工作区、用户级与内置来源）；自动压缩策略设置。
  - 应用内模型配置：桌面与内核仅接受 ASCII `http://` / `https://` 模型端点，拒绝 userinfo、查询参数、片段、点段、歧义 IPv4、BOM 与 Unicode 歧义写法，历史无效配置不回显原始端点或凭据；设置页保存线路、端点、模型、凭据与推理强度（凭据经系统凭据加密，界面只显示是否已设置），保存覆盖启动环境同名变量；重启内核前确认进行中的回合，重启与重新连接后核对内核报告的线路是否生效；保存后到重启前的待重启横幅常驻在模型配置行（关闭设置再打开仍在），模型服务测试同时说明结果来自旧配置，内核被重建（含崩溃后的自动恢复）后两者自动清除。保存与重启互斥；线路核对只接受最新一次结果，保存、重启与重新连接都会作废在途核对；关闭设置、切换分区、打开快捷键、登录、退出应用与关闭窗口都会确认未保存的模型草稿与自动压缩默认值，保存失败与重启失败使用警示样式；模型配置读取失败时保存返回 `read-failed` 且不覆盖磁盘上的已有凭据。保存期间模型表单的 10 个控件全部禁用，保存、重启内核与重新连接三者互斥；模型配置读取失败时可就地重新读取，读取在途显示忙碌态，重试结算后把焦点交给表单或交回入口按钮；配置写入使用进程内唯一临时名、`wx` 排他创建、0600 权限与原子替换。
  - 窗口装饰按平台分支：macOS 用 `hiddenInset` 把系统红绿灯嵌入自绘标题栏，其余平台用系统默认标题栏与跟随明暗主题的不透明底色；自绘装饰圆点只在 macOS 渲染。
  - 桌面配置目录隔离：设置 `BOSS_HARNESS_USER_DATA_DIR` 时，窗口状态、应用内模型配置与 Chromium 存储归入同一所选目录，且不读取或迁移旧产品目录；未设置或空白时保持既有启动与旧目录接管。
  - 启动失败与手动配置自检：内核、协议、Python 与 Unicode 版本展示，协议不一致提示，错误与警告分列，结果可复制；手动与自动自检共享单进程额度，自检进程关闭后才释放额度，确认退出时取消排队并最多等待已启动自检关闭 2 秒；本地 CLI 连接检查的成功文案不再固定宣称 v1 JSON 契约，缺失登录态在平台在线验证前先阻断。
  - 驾驶舱恢复上次查看的分区并按秒推进运行时长；运行时长与回合结束通知共用同一文案，半秒及以上进位，无法识别时显示「未知」。搜索面板记住「含已归档」勾选。
  - 文本上限与内核同源：会话用量说明、驾驶舱工具描述、通知分组标题、本地 Markdown 导出标题与输入区引用片段、输入区技能标签名称与描述、渲染异常摘要与详情、渲染层内核错误文案、审批系统通知标题与正文、平台登录失败诊断消息、剪贴板写入失败原因、队列刷新原因与撤回预览、续接预检回执的提示 / 原因 / 原因码、界面加载与崩溃诊断页原因、附件读取失败原因、分支摘要读取失败原因、导出弹窗内核拒绝原因按 Unicode 码点截断并保留既有 RPC 错误码 / `data.code` 后缀；技能目录回执（标识、名称、描述）、未加载问题清单（标识、原因）、上下文编辑回执（身份、原文、当前文本与原因）、上下文回执（核心文本、可选标识、诊断文本、分支摘要问题清单、工作区说明路径与系统提示分节）、分支摘要标识（条目、回退 / 摘要任务与废弃回合 id）、摘要任务标识（线程、贯穿 / 目标 / 起点 / 保留条目与废弃回合 id）、整理计划标识、搜索回执标识 / 标题 / 片段、待审批回执标识 / 名称 / 摘要 / 参数摘要 / 会话计数键、分支分页端点与当前分支回合的标识 / 时间 / 预览字段、输入区草稿项目标识与会话恢复条目 id 按 Unicode 码点校验，会话恢复重复提示与失败详情、用量映射重复回合 / 摘要任务标识提示按 Unicode 码点截断；队列与回合技能 id 按 1–200 个 Unicode 码点校验；输入区历史调取 20000 字符上限按 Unicode 码点判断，粘贴转附件阈值按 5000 个 Unicode 码点判断；emoji 等补充平面字符不再被按 UTF-16 码元误判。
  - 模型与摘要字段按 Unicode 码点统一：桌面模型目录、会话列表、恢复快照、连接报告、连接提示、握手状态、驾驶舱与主进程模型切换按 Unicode 码点校验 200 码点模型；桌面模型配置上限为 200 码点并拒绝空白，与内核一致；自动压缩默认模型、摘要任务回执与 `session/error` 提示正文按 Unicode 码点校验或截断，emoji 等补充平面字符不再被按 UTF-16 码元误判。
  - 计数与字节数使用中文千分位（包括删除聊天确认框的本机清理计数、长会话回合序号、分支目标与用量 / CSV 回合标签）；附件大小不足 1000 字节按字节显示，达到后按十进制 KB 就近取整。上下文构成的读屏占比相加为 100，色条仍按精确比例绘制。
  - 归档能力缺失时本地记录不生效；开关关闭时在状态行说明未包含的已归档聊天，提示经 live region 播报。
- 协议：stdio JSON-RPC `0.2.0`；握手、请求预算、错误码与通知有静态核对，真实 stdio 进程还核对畸形帧后的存活、通知静默、超长帧有序退出与信号关闭；请求期限超过平台计时器单次上限时分段等待，避免计时线程溢出后请求永不结算。
- 工程检查包括源码与配置核对、离线行为验证、依赖审计和 TypeScript 检查；发布资产清单校验 wheel / sdist 归档成员，拒绝越界路径、不安全类型与重复别名。CI 构建 Electron 源码和 Python 分发包，验证 Python 包的隔离安装，并在 Python 3.10–3.14 上运行部分检查和源码编译。各脚本的覆盖范围见[构建前检查](TECHNICAL_REFERENCE.md#构建前检查)。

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
