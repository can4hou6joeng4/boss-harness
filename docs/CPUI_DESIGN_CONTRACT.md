# CPUI-inspired 设计契约

本页定义 Electron/React 工作台采用 CPUI-inspired 视觉语言时必须保持的稳定边界。这里的 CPUI 指视觉与交互参考，不表示把 [DEEIX-AI/cpui](https://github.com/DEEIX-AI/cpui) 作为运行时依赖。

## 目标与非目标

- 统一 surface、card、状态、焦点、密度、窄窗和减少动效规则，让桌面工作台的不同页面具有可组合的视觉原语。
- 通过小范围 surface 切片逐步迁移现有界面，保留会话、审批、队列、登录和恢复行为。
- 不在当前主线引入 Rust UI runtime，不替换 Electron 宿主、React renderer、JSON-RPC、preload 或现有打包链。
- 不把具体招聘流程、平台权限或模型供应商规则固化到视觉层。

## 宿主与安全边界

- `apps/desktop` 继续由 Electron main、preload 和 React renderer 组成；窗口管理、通知、safeStorage、IPC 和 `contextBridge` 的职责不变。
- 登录页面继续使用受控的 `WebContentsView` 与既有平台暂停 / 风控边界。视觉切片不得新增登录请求、网络请求、跨窗口消息或凭据读取。
- `packages/protocol`、`packages/app-client` 与 Python 内核的契约不因视觉调整而改变。UI 只消费已有安全投影和结构化状态。
- 每个切片都必须证明没有新增 `window.boss`、IPC/RPC、网络、存储、定时器、动态代码或危险 HTML 能力；需要行为变更时另立 Issue。

## Surface 契约

每个独立视觉切片都遵守以下规则：

1. 在组件根节点使用唯一、语义明确的 marker class，例如 `.tool-result-surface`。保留已有行为依赖的 class，不以视觉 class 替换它。
2. 样式选择器必须从该 marker 开始，并通过 direct-child 或明确后代表达结构；禁止通配后代、逗号带出作用域、恶意前缀和媒体查询中的越界选择器。
3. 颜色、间距、控件高度、边框、焦点环和动效使用 `tokens.css` 中的 `--cpui-*` 令牌。切片不得写入硬编码颜色、外部 `url()`、`!important` 或会改变全局布局的规则。
4. 每个切片提供窄窗规则、`prefers-reduced-motion` 规则和独立 visual guard。guard 应包含真实 selector 解析、危险 runtime 检查和针对越界变异的反向用例。
5. 视觉层不能隐藏必需内容或改变状态机；加载、空态、失败、禁用、忙碌、审批和队列状态必须继续由现有组件状态驱动。

## Token、焦点与可访问性

- surface 使用 `--cpui-background`、`--cpui-surface`、`--cpui-border`、`--cpui-foreground`、`--cpui-muted-foreground`、`--cpui-accent`、`--cpui-ring` 等语义令牌；`--cpui-muted` 仅保留兼容映射，不用于新增文字颜色；紧凑密度使用 `--cpui-space-*` 与控件高度令牌。
- 可交互元素必须保留原有 `aria-label`、`title`、`role`、`disabled`、`aria-pressed`、live region 和 `data-*` 契约。新增按钮或链接必须有可见 `:focus-visible` 焦点环。
- 复制、审批、停止、重试、队列恢复和消息编辑等操作必须保留原有回调、确认、忙碌保护、焦点回执和错误播报。视觉切片不得把写操作变成自动执行。
- 文字层级通过间距、分组和令牌对比表达；不添加重复的副标题、字段前缀或无实际帮助的说明。

## 窄窗与动效

- `699px` 继续作为桌面壳层收窄和导航隐藏的既有断点；切片不得改变该断点的交互语义。
- `640px` 是 CPUI surface 的紧凑布局断点，通常收紧 padding、gap、按钮尺寸或改为单列；必须保留内容顺序和键盘可达性。
- `@media (prefers-reduced-motion: reduce)` 使用近零时长（`0.01ms`）和必要的 `scroll-behavior: auto`，不要用 `transition: none` 或 `animation: none` 破坏终态事件。
- 窄窗与减少动效规则必须限定在切片作用域，除非修改的是已登记的全局 token。

## 迁移顺序

1. **只读、低副作用 surface**：空态、工具结果、工具卡片、会话列表、资料库卡片和回到底部按钮。
2. **工作台壳层**：导航栏、标题栏、项目侧栏、最近会话和页面 surface。
3. **低风险操作区**：消息工具栏、Composer 和队列提示；保持复制、引用、重试、反馈、草稿和停止契约。
4. **高副作用区域**：计划卡、审批卡、登录和平台交互。必须在前序切片稳定、行为守卫齐全后再处理。

真正的 Rust CPUI 原生壳若要评估，另开隔离 POC，先验证 JSON-RPC bridge、登录 `WebContentsView`、窗口恢复、审批、辅助功能和打包，不得阻塞 Electron 主线。

## 变更与验收

- 先为每个切片建立 Issue，写明范围、行为契约和验收条件；实现保持独立文件与最小 diff。
- 提交前运行专项 guard、相关行为 / 无障碍检查、`check_cpui_tokens.py`、`check_docs_links.py`、`check_ci_script_coverage.py`、`check_workflows.py`、`npm run typecheck`、`npm run build` 和 `git diff --check`。
- 每个候选切片递增源码候选号并同步 `CHANGELOG.md`；README 只描述稳定事实，`docs/STATUS.md` 只记录实际发布状态。候选号不等于 GitHub Release。
- 参考实现与检查入口：[`tokens.css`](../apps/desktop/src/renderer/src/styles/tokens.css)、[`TECHNICAL_REFERENCE.md`](TECHNICAL_REFERENCE.md)、[`check_cpui_tokens.py`](../scripts/check_cpui_tokens.py) 和 [`check_manifest.txt`](../scripts/check_manifest.txt)。

## 共享基座迁移边界

`replica.css` 中的 `.page-*`、`.dialog-*` 和 `.ui-popover` 是跨页面共享基座，不能按单个 surface 直接删除。Issue [#5430](https://github.com/can4hou6joeng4/boss-harness/issues/5430) 先建立消费者矩阵和 legacy guard，再决定是否迁移具体声明。

- `.page-*` 同时服务最近聊天、资料库、技能页、工作区说明和连接工具页；必须保留空态标题的 `:focus-visible`、页面搜索、699px / 640px 回退与页面级 scoped 覆盖。
- `.dialog-*` 同时服务项目与会话操作、队列、分支、导出、用量、技能编辑、回溯、快捷键和驾驶舱弹窗；必须保留 `ModalSurface` 焦点陷阱、Escape / Tab、回焦、radio、`role=alert` / `role=status` 与禁用按钮状态。
- `.ui-popover` 由 `Popover.tsx` 的统一 portal 挂载，必须保留 `role=menu`、动态焦点、方向键、Escape、outside-dismiss、定位和 reduced-motion；菜单消费者的 scoped 覆盖需逐一登记。
- `settings.css`、`thread-canvas.css`、`login-sidebar.css`、`with-summary`、compact density 与 699px / 899px 媒体回退属于明确保留项。共享基座守卫应拒绝裸、属性、`:is` / `:where`、转义和相似 class 回流，但允许已登记的 fallback。
