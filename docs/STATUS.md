# 项目状态与待验收范围

本页说明 BOSS Harness 当前可核实的能力、尚未完成的范围与不承诺的事项。版本号以根 [package.json](../package.json) 和 [CHANGELOG](../CHANGELOG.md) 为准；实际发布以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准。

> **English summary**: `main` is the development branch. The latest published prerelease is `v0.2.0-rc.993`; its tag, release notes and downloadable asset hashes were re-checked on 2026-12-01. Later source candidates on `main` have not been published. The desktop is built from source and has no standalone installer. npm / PyPI publishing, real-model and real-platform acceptance, and signed installers remain pending. See the [English overview](../README.md#english-overview) for architecture and setup.

## 发布状态

- `main` 是开发分支，源码候选号随合并推进，不等同于已发布版本。
- 最新实际预发布为 [`v0.2.0-rc.993`](https://github.com/can4hou6joeng4/boss-harness/releases/tag/v0.2.0-rc.993)。桌面从源码构建，尚无独立安装包或签名发行。
- 该预发布聚合了 `v0.2.0-rc.987` 之后合入 `main` 的 5 个源码候选（rc.989、rc.990、rc.991、rc.992、rc.993，全部影响使用者；rc.988 为状态同步工程项，不计）。发布资产：wheel 414990 字节 / `7db9413175a7fa3589e86bb751a4881ff4def3d1e2fa385d0140045ce03fd160`，sdist 375728 字节 / `2f3ecbb8da26fbdbeddc4b379e09f7000e8607f0f87058ffb5435c5e1051eeb3`，`build-info.json` 606 字节 / `41a662cecffb89e45f42146854176e6a67e41c64f5959ba72a4d4b024a927f1e`，`SHA256SUMS.txt` 286 字节 / `5bd4e140132e0ab7b412431451c459f59d1753ef803f682eea36e1806a0b8582`。
- 该预发布的发布记录已于 2026-12-01 核对：远程 annotated tag（对象 `21e71942faab844a75a0b46cdd8cf7b90f71c75f`）指向提交 `504d63d4d43fdcfe5dcec787c5ae6456537557a0`；Release 正文与 `build-info.json`（`schemaVersion: 2`）指向同一提交；从 GitHub 下载的 wheel、sdist 与清单的 SHA-256 与 `SHA256SUMS.txt` 一致。发布资产由该提交的 `git archive` 构建，wheel 与 sdist 各 59 项内核源码与归档逐字一致，并在新建 Python 3.12 隔离环境分别安装两种分发包通过（`--version`、`--help` 与 `--check --provider none`）；该提交的主干 Build（46617037368，Python 3.10–3.14、Source build）结论为 success。这次核对由项目维护流程执行，只覆盖发布记录与可下载资产，不是第三方审计，也没有重做桌面验收。
- `v0.2.0-rc.993` 发布后阈值重置为 0/5；此后尚无影响使用者的源码候选合入。下一次发布的准备记录滚动维护在 [Issue #2351](https://github.com/can4hou6joeng4/boss-harness/issues/2351)，包含固定的候选提交、变化范围、构建与验收结果；实际发布须从最终 tag 提交重新构建并复核。
- Python wheel / sdist 可构建并隔离安装，但尚未发布到 npm 或 PyPI。
- 社区介绍草稿保存在 [Issue #2312](https://github.com/can4hou6joeng4/boss-harness/issues/2312)，尚未向外部渠道发送；发送目标与正文按[对外介绍](../RELEASING.md#对外介绍)的规则单独确认。
- 源码采用 MIT 许可证；仓库可见性与许可证不因发布候选而改变。

## 已具备

- 执行循环：流式回合、steering / follow-up 队列、逐次审批与停止、连续同名同参调用的内存态提醒（仅提示、不阻断、不持久化）、持久化与恢复。
- 上下文：预算、分段摘要、自动压缩与溢出恢复；摘要任务可查询；工作区常驻说明（有界、只读、每回合重新读取，内容不授予工具权限）。
- 会话：append-only JSONL、SQLite 索引、冻结快照、分支（含被放弃分支摘要与按当前分支的末回合状态）、中断回合续接（只读预检、已完成工具不重跑）、归档与删除、导出脱敏。
- 工具边界：14 个 allowlist 工具（13 个只读工具与需逐次审批的 `boss_hr_greet`）；桌面新建会话固定使用只读策略；业务 CLI 的浏览器来源可按进程覆盖（`BOSS_HARNESS_BROWSER_SOURCE`），只在启动阶段校验取值，不读取浏览器或 Cookie。
- 桌面：审批卡、会话查找、任务队列面板（暂停项重试 / 撤回、完整输入核对与把排队 follow-up 转为当前回合 steering）、技能选择器与工作区技能管理、自动压缩策略设置、启动失败与手动配置自检（含内核、协议、Python 与 Unicode 版本展示、协议不一致提示、错误与警告分列与结果复制）、通知面板刷新失败提示与最近刷新时间、通知面板在页面重新可见时立即刷新、审批徽标轮询统一经页面可见性判定、驾驶舱恢复上次查看的分区并按秒推进运行时长、搜索面板记住「含已归档」勾选、缺少归档能力时本地记录不生效、开关关闭时在状态行说明未包含的已归档聊天（提示经 live region 播报）、空态说明聊天都已归档或旧内核无法纳入归档、最近聊天全部归档时空态说明数量与侧栏入口、侧栏归档分组关闭时说明并提供「在侧栏显示已归档」入口（按钮消失后焦点交回空态标题）、归档分组空提示区分没有归档与归档均已隐藏、隐藏计数按当前显示选项统计、归档会话输入区在分组关闭时提供「在侧栏显示已归档」入口并在侧栏收起时先展开、入口消失后的空态标题与提示区域保留可见焦点描边、最近聊天归档空态说明归档聊天被隐藏并区分筛选无匹配、侧栏归档空提示与最近聊天全隐藏空态提供「显示已隐藏的聊天」入口、归档会话分支切换提示说明分组可能未显示、归档会话输入区说明当前会话被隐藏并提供「显示已隐藏的聊天」入口、归档会话输入区可就地恢复并在成功后把焦点交回输入框、README 与桌面指南说明归档分组默认关闭、通知面板键盘焦点保持与待审批数量播报、队列撤回 / 重新排队 / 批量操作 / 编辑框关闭后的焦点接管、技能删除与审批提交结束后的焦点保持、审批通知打开后聚焦审批卡、新建技能后选中并聚焦新条目、保存 / 重新读取 / 刷新目录后的焦点接管、会话用量 / 分支列表 / 运行状态刷新与工作区说明关闭 / 保存后的焦点接管、工具结果分段翻页与整体复制后的焦点接管、上下文编辑提交与重新读取后的焦点接管、导出会话后的焦点接管、技能创建与保存失败后的焦点接管、自动压缩策略保存与重新读取后的焦点接管、连接动作 / 分支切换失败 / 通知测试 / 任务核对 / 上下文面板动作后的焦点接管、平台登录动作 / 快速提问发送 / 删除技能 / 停止任务 / 重命名会话 / 复制聊天标题 / 删除聊天 / 继续中断回合 / 工具清单重新读取 / 关闭模型重试提示后的焦点接管、页面重新可见时立即刷新分支摘要与压缩任务、相对时间、审批倒计时、驾驶舱时钟、工具耗时与模型重试倒计时、审批徽标过期说明、用量与附件分段读取、侧栏归档或恢复后把焦点交给移动后的会话行或分组标题、恢复聊天失败后焦点回到按钮且成功后保持忙碌直到列表回落、归档提示与恢复成功播报拆分为独立 live region、消息定位失败与技能队列提示的操作按钮移出播报范围、任务队列播报收窄为待处理计数摘要、侧栏隐藏 / 移动与移除分组后把焦点交给移动后的会话行或主分组标题、侧栏菜单对话框与队列完整输入窗口关闭后回到可用按钮、对话框与列表行同批卸载时下一帧确认焦点并补回退；平台登录使用隔离分区。
- 协议：stdio JSON-RPC `0.2.0`；握手、请求预算、错误码与通知有静态核对，真实 stdio 进程还核对畸形帧后的存活、通知静默、超长帧有序退出与信号关闭。
- 工程检查包括源码与配置核对、离线行为验证、依赖审计和 TypeScript 检查。CI 构建 Electron 源码和 Python 分发包，验证 Python 包的隔离安装，并在 Python 3.10–3.14 上运行部分检查和源码编译。各脚本的覆盖范围见[构建前检查](TECHNICAL_REFERENCE.md#构建前检查)。

## 待完成与待验收

- 独立安装包、代码签名与 macOS / Windows / Linux 完整安装验收。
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
