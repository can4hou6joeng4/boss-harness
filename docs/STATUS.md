# 项目状态与待验收范围

本页说明 BOSS Harness 当前可核实的能力、尚未完成的范围与不承诺的事项。版本号以根 [package.json](../package.json) 和 [CHANGELOG](../CHANGELOG.md) 为准；实际发布以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准。

> **English summary**: `main` is the development branch. The latest published prerelease is `v0.2.0-rc.1097`; its tag, release notes and downloadable asset hashes were re-checked on 2026-12-02. Later source candidates on `main` have not been published. The desktop is built from source and has no standalone installer. npm / PyPI publishing, real-model and real-platform acceptance, and signed installers remain pending. See the [English overview](../README.md#english-overview) for architecture and setup.

## 发布状态

- `main` 是开发分支，源码候选号随合并推进，不等同于已发布版本。
- 最新实际预发布为 [`v0.2.0-rc.1097`](https://github.com/can4hou6joeng4/boss-harness/releases/tag/v0.2.0-rc.1097)。桌面从源码构建，尚无独立安装包或签名发行。
- 该预发布聚合了 `v0.2.0-rc.1087` 之后合入 `main` 的 7 项桌面可见修复（rc.1089、rc.1090、rc.1091、rc.1093、rc.1094、rc.1096、rc.1097），涵盖队列计数、保留目标、工具结果分段范围、分支弹窗与侧栏队列徽标的千分位，自动压缩触发原因、执行中工具卡正文与徽标的统一文案，以及暂停队列项撤回按钮的悬停文案；rc.1088 为状态同步工程项，rc.1092 与 rc.1095 为指南修正。发布资产：wheel 418492 字节 / `dd67d61a515c74aacad82c078a528f867ca551da329102fd9aaa65f18041f727`，sdist 379061 字节 / `e7eff3e9903c61c5b3b1ab81eef1e0b4b074ad66e72c6c771f088748d500f6b2`，`build-info.json` 609 字节 / `8c59a79444498d87c12f0a4def9d55a6ee5005d806f14aa69d260334e4435559`，`SHA256SUMS.txt` 288 字节 / `24733816a89a410983be482e87ec440deb5b15b822d073a9089c45075d5c6c20`。
- 该预发布的发布记录已于 2026-12-02 核对：远程 annotated tag（对象 `ab6a69052087ecf4ddb215e4b244857d137d1818`）指向提交 `fdf9386b5daa8fefee710594deb58116e7a85e99`；Release 正文与 `build-info.json`（`schemaVersion: 2`，`sourceRef: refs/heads/main`，`builtAt: 2026-12-02T09:47:00Z`）指向同一提交；从 GitHub 下载的 wheel、sdist 与清单的 SHA-256 与 `SHA256SUMS.txt` 一致，`shasum -a 256 -c` 全部 OK，四个资产与本地构建逐字节一致。发布资产由该提交的 `git archive` 使用 Python 3.12.13 构建，wheel 与 sdist 中的 59 项内核源码与 tag 归档逐字一致（sdist 仅多 `PKG-INFO` 与打包用文件），并在新建 Python 3.12 隔离环境分别安装两种分发包通过（`--version` 均为 `boss-harness 0.2.0rc1097`，`--check --provider none` 通过）；2026-12-02 发布后在同一提交的独立归档目录中补验 `npm ci`（Node.js 24.19.0、npm 11.17.0）、完整 `npm run check`、`npm run typecheck` 与 `npm run build`，全部退出 0。该提交的主干 Build（46854362783，Python 3.10–3.14、Source build）结论为 success。这次核对由项目维护流程执行，不是第三方审计。独立依赖安装跳过 Electron 二进制下载，本批未新增真实 Electron 交互验收；此前 rc.1079 的关窗确认与 React 19 生产构建记录不能代替本批或 Windows / Linux 原生验收。没有调用真实模型或招聘平台；验证材料仅留本地，具体范围与限制见 Release 正文。
- `v0.2.0-rc.1097` 发布后阈值重置为 0/5；此后合入的用户可见候选与下一次发布的准备记录滚动维护在 [Issue #2351](https://github.com/can4hou6joeng4/boss-harness/issues/2351)，包含固定的候选提交、变化范围、构建与验收结果；实际发布须从最终 tag 提交重新构建并复核。
- Python wheel / sdist 可构建并隔离安装，但尚未发布到 npm 或 PyPI。
- 社区介绍草稿保存在 [Issue #2312](https://github.com/can4hou6joeng4/boss-harness/issues/2312)，尚未向外部渠道发送；发送目标与正文按[对外介绍](../RELEASING.md#对外介绍)的规则单独确认。
- 源码采用 MIT 许可证；仓库可见性与许可证不因发布候选而改变。

## 已具备

- 执行循环：流式回合、steering / follow-up 队列、逐次审批与停止、连续同名同参调用的内存态提醒（仅提示、不阻断、不持久化）、持久化与恢复。
- 上下文：预算、分段摘要、自动压缩与溢出恢复；摘要任务可查询；模型摘要为空、超长或过短 / 纯占位时按压缩失败处理、不写检查点；超长工具结果与模型可见预览按中间截断保留头尾（失败结果的 `recovery=` 与成功结果的 `total` 不再被切掉）；工作区常驻说明（有界、只读、每回合重新读取，内容不授予工具权限）。
- 会话：append-only JSONL、SQLite 索引、冻结快照、分支（含被放弃分支摘要与按当前分支的末回合状态）、中断回合续接（只读预检、已完成工具不重跑）、归档与删除、导出脱敏。
- 工具边界：14 个 allowlist 工具（13 个只读工具与需逐次审批的 `boss_hr_greet`）；桌面新建会话固定使用只读策略；业务 CLI 的浏览器来源可按进程覆盖（`BOSS_HARNESS_BROWSER_SOURCE`），只在启动阶段校验取值，不读取浏览器或 Cookie。
- 桌面：
  - 审批卡、会话查找与通知面板：刷新失败提示、最近刷新时间、页面重新可见时立即刷新，未读徽标轮询统一经页面可见性判定。
  - 任务队列面板：暂停项重试与撤回、批量重新排队（进行中保持进度与停止入口）、完整输入核对与读取失败后的焦点回退、把排队 follow-up 转为当前回合 steering。提交结果未知时可核对原请求，结果只结算发起时的草稿与提交代数，同编号重试的新尝试受到保护。
  - 技能选择器与工作区技能管理；自动压缩策略设置。
  - 应用内模型配置：设置页保存线路、端点、模型、凭据与推理强度（凭据经系统凭据加密，界面只显示是否已设置），保存覆盖启动环境同名变量；重启内核前确认进行中的回合，重启与重新连接后核对内核报告的线路是否生效；保存后到重启前的待重启横幅常驻在模型配置行（关闭设置再打开仍在），模型服务测试同时说明结果来自旧配置，内核被重建（含崩溃后的自动恢复）后两者自动清除。保存与重启互斥；线路核对只接受最新一次结果，保存、重启与重新连接都会作废在途核对；关闭设置、切换分区、打开快捷键、登录、退出应用与关闭窗口都会确认未保存的模型草稿与自动压缩默认值，保存失败与重启失败使用警示样式；模型配置读取失败时保存返回 `read-failed` 且不覆盖磁盘上的已有凭据。保存期间模型表单的 10 个控件全部禁用，保存、重启内核与重新连接三者互斥；模型配置读取失败时可就地重新读取，读取在途显示忙碌态，重试结算后把焦点交给表单或交回入口按钮。
  - 窗口装饰按平台分支：macOS 用 `hiddenInset` 把系统红绿灯嵌入自绘标题栏，其余平台用系统默认标题栏与跟随明暗主题的不透明底色；自绘装饰圆点只在 macOS 渲染。
  - 启动失败与手动配置自检：内核、协议、Python 与 Unicode 版本展示，协议不一致提示，错误与警告分列，结果可复制。
  - 驾驶舱恢复上次查看的分区并按秒推进运行时长；运行时长与回合结束通知共用同一文案，半秒及以上进位，无法识别时显示「未知」。搜索面板记住「含已归档」勾选。
  - 计数与字节数使用中文千分位；附件大小不足 1000 字节按字节显示，达到后按十进制 KB 就近取整。上下文构成的读屏占比相加为 100，色条仍按精确比例绘制。
  - 归档能力缺失时本地记录不生效；开关关闭时在状态行说明未包含的已归档聊天，提示经 live region 播报。
- 协议：stdio JSON-RPC `0.2.0`；握手、请求预算、错误码与通知有静态核对，真实 stdio 进程还核对畸形帧后的存活、通知静默、超长帧有序退出与信号关闭。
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
