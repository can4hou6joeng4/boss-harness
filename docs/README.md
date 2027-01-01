# 文档索引

这里收录 README 之外的用户与开发者文档。首页定位、快速开始与项目导航见 [README](../README.md)。

| 文档 | 回答什么问题 |
| --- | --- |
| [使用指南](USER_GUIDE.md) | 模型配置来源、运行参数、自检、职位搜索、沟通列表、技能、队列、归档删除与上游 CLI 设置。 |
| [桌面交互指南](DESKTOP_GUIDE.md) | 搜索回执、审批与通知、会话查找、分支与长会话、界面偏好、导出和资料库等桌面行为。 |
| [CPUI-inspired 设计契约](CPUI_DESIGN_CONTRACT.md) | Electron/React 工作台的视觉 surface、token、焦点、窄窗、减少动效与渐进迁移边界。 |
| [CPUI 原生桌面预览](NATIVE_DESKTOP.md) | Rust 原生宿主的队列路径、JSON-RPC 边界、`--provider none` 演示范围与 Electron 迁移边界。 |
| [内核与业务契约参考](TECHNICAL_REFERENCE.md) | JSON-RPC 帧完整性、请求边界、失败恢复、上下文预算、结果状态、持久限制、模块接口与[构建前检查](TECHNICAL_REFERENCE.md#构建前检查)。 |
| [决策记录](DECISIONS.md) | 需要长期遵守、不能只从代码推断的产品与架构决策（动机、影响面、行为口径）；当前收录[会话头仅支持 v2](DECISIONS.md#2026-12-23会话头仅支持-v2历史格式拒绝且不提供迁移)。 |
| [Python 内核说明](../harness/README.md) | 内核的 wheel 校验安装、源码安装与 stdio 运行边界；不包含桌面安装包或发布元数据。 |
| [项目状态与待验收范围](STATUS.md) | 源码候选与实际发布的区别、已具备能力、待完成事项与非目标。 |

仓库根目录还有 [编码 Agent 仓库约定](../AGENTS.md)、[贡献与交付约定](../CONTRIBUTING.md)、[版本交付与项目介绍](../RELEASING.md)、[让编码 Agent 协助安装](../SETUP.md)、[安全政策](../SECURITY.md)、[支持与问题分流](../SUPPORT.md)、[行为准则](../CODE_OF_CONDUCT.md)、[上游吸收记录](../UPSTREAM.md) 和[版本变化](../CHANGELOG.md)。实际已发布 tag 与资产以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准。

文档只描述可从当前源码或已发布资产核实的行为；候选批次的修复计数与验证细节保留在 CHANGELOG 和 Release 正文，不在这里重复维护。

## 历史归档

以下内容只保留早期版本的逐项验证记录，不代表当前能力、当前版本或发布状态：

- [rc.15 详细变更与验证记录](changelog-rc15-details.md)
