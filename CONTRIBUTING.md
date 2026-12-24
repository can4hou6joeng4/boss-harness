# 贡献与交付约定

本项目建设面向招聘任务的 Agent Harness。业务接入通过 `boss-agent-cli` 子进程完成；通用执行循环、上下文、会话状态及交互控制由本项目负责。

## 从问题到变更

每轮先写明招聘场景、用户价值、问题证据和验收条件。参与讨论时遵守[行为准则](CODE_OF_CONDUCT.md)，报告问题前先看[支持与问题分流](SUPPORT.md)。参考本仓库及外部仓库的 Issue / PR 时记录链接、状态、固定 commit、许可证、兼容影响和采用方式；外部 PR 的描述不能代替本地复现或实际平台验证。来源记录见 [UPSTREAM.md](UPSTREAM.md)。

改动保持聚焦，通过独立分支和 PR 交付。不得直接把外部流程、自动采集或批量沟通固化进通用执行器。读取上游能力目录不扩大本地工具允许清单。

依赖升级或新增依赖须先核对许可证与漏洞：`.github/workflows/dependency-review.yml` 通过显式 `allow-licenses` 仅在 PR 放行当前盘点确认的 `0BSD`、`Apache-2.0`、`BlueOak-1.0.0`、`BSD-2-Clause`、`BSD-3-Clause`、`CC0-1.0`、`CC-BY-4.0`、`ISC`、`MIT`、`MPL-2.0`、`Unicode-3.0`、`Zlib`，并保留 `fail-on-severity: high`；这组许可对所有被审查依赖生效。`allow-dependencies-licenses` 只豁免四个仓库自有 npm workspace 包的许可证检查：`pkg:npm/boss-harness-desktop`、`pkg:npm/@boss-harness/app-client`、`pkg:npm/@boss-harness/protocol` 与 `pkg:npm/@boss-harness/shared`；漏洞检查仍覆盖它们。新增许可证或扩大 PURL 豁免前须先单独审查，并同步工作流、`scripts/check_workflows.py` 与技术参考；不得用注释、重命名、关闭 `license-check` 或改用 `deny-licenses` 绕过。原生桌面依赖的必需许可文本见 [`native/desktop/THIRD_PARTY_NOTICES.md`](native/desktop/THIRD_PARTY_NOTICES.md)。

工作流引用的第三方 Actions 必须固定到完整 40 位 commit SHA，并在行尾用 `# v<主版本>` 之类注释记录对应上游版本，以免上游移动可变标签后 CI 执行与审计不同的代码。`scripts/check_workflows.py` 拒绝 `@vN`、`@main` 等可变引用、短 SHA 与缺少版本注释的写法；新增或升级 Action 时先用 `gh api repos/<owner>/<repo>/git/ref/tags/<tag>`（或 `commits/<tag>`）解析标签当前的完整提交 SHA，解析不到就停下记录阻断，不虚构哈希。仓库级 `sha_pinning_required` 分支保护属远端管理员设置，需另行授权。

## 本地验证与构建

使用 Node.js 24+ 与 `uv`；Python 内核声明支持 3.10+，完整显式模型配置可独立运行，读取 Codex TOML 配置需要 3.11+，开发建议 3.12；运行 `npm run check` 的全部检查脚本还需 Python 3.11+（脚本含 `check_versions.py` 等，依赖 3.11 才有的 `tomllib`，见[构建前检查](docs/TECHNICAL_REFERENCE.md#构建前检查)）。配置来源与优先级见[使用指南](docs/USER_GUIDE.md#模型配置来源)。让编码 Agent 协作完成环境安装与首次自检的流程见 [SETUP.md](SETUP.md)，其中同样不包含真实模型或平台操作。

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

以上命令用于开发检查，允许使用工作树中的未提交改动；发布构建必须按 [RELEASING.md](RELEASING.md) 从指定提交的 `git archive` 隔离目录执行，避免未跟踪文件进入资产。

`npm run check` 在本地运行全部 `scripts/check_*.py`，须先准备上面的 Python 环境（检查脚本需 3.11+，见上文）并执行 `npm ci`；绝大多数脚本不启动 Electron，但 `check_workspace_empty_states.py` 在已安装 Electron 运行时且有图形会话时会真实启动 Chromium 探针（无图形会话的 macOS 可能超时失败而非跳过），因此执行该脚本前仍建议完成 `npx install-electron --no`。CI 把这些检查分布在 Source build 与 Python 版本矩阵中，两类任务联合覆盖全量脚本；单个 Source build 通过不能代替最新提交的整套 CI 检查通过。新增脚本的接入方式、解释器选择与各项覆盖范围见[构建前检查](docs/TECHNICAL_REFERENCE.md#构建前检查)。

Source build 在其检查子集之后执行 npm 依赖安装与审计、TypeScript 检查和 Electron 源码构建。Python 构建生成 wheel、sdist、构建清单和 SHA-256 摘要，分别隔离安装两种分发包并运行 `boss-harness --check --provider none`，最后上传 `python-dist` 工作流产物。Python 3.10–3.14 的矩阵先安装 npm 依赖，再运行另一组检查和源码编译；两组检查有部分重叠。

变更还需完成适用的工具契约、执行状态、中断、审批、异常恢复和上游兼容验证。离线验证使用模拟工具、脱敏数据和独立临时目录，避免调用真实平台或读取真实会话。

**测试材料仅保留本地**：测试用例、夹具、模拟工具、离线 provider、测试脚本和测试专用配置均不得提交，包括放在业务目录里的测试内容。本地工作区可能有额外的测试命令；Git 源码中的构建流程不依赖这些材料。PR 记录本地验证命令、结果及限制，不能把未随仓库交付的测试描述为远程 CI 已运行。

**契约检查随源码交付**：仓库内 `scripts/check_*.py` 是随源码交付的契约检查，不是本地测试夹具，不得删除、弱化或改作临时探针；`npm run check` 按文件名遍历执行全部脚本，CI 在 Source build 与 Python 版本矩阵中联合覆盖。新增脚本必须同步 `.github/workflows/build.yml` 的执行步骤、`scripts/check_ci_script_coverage.py` 的覆盖清单与 `docs/TECHNICAL_REFERENCE.md` 的「构建前检查」小节，并在脚本内保持结构断言、行为断言与所写计数一致；不得用注释、跳过开关或改名让检查静默失效。

**候选版本同步顺序**：交付 PR 递增源码候选号时先用 `scripts/bump_version.py` 不带 `--write` 干跑，干跑只输出一行汇总（待更新文件数量与首尾版本），核对其符合预期后加 `--write` 落盘，再用 `git diff` 逐处核对根包、工作区包、锁文件、Python 包、使用指南版本行与 CHANGELOG 首条标题的目标改动；随后在 CHANGELOG 顶部补写本候选的条目（严格递减，不覆盖既有条目），最后运行 `scripts/check_versions.py` 复核版本一致性。

桌面 Electron 版本以[桌面包配置](apps/desktop/package.json)与[锁文件](package-lock.json)为准，当前为 Electron 45.7.0；Electron 44 起要求 macOS 13+，因此当前桌面最低 macOS 为 13，该要求不适用于独立 Python 内核 wheel。Windows / Linux 的桌面启动与界面尚未在真实系统验收。Electron 42 起不再通过 postinstall 自动下载运行时；`npx install-electron --no` 执行官方下载与校验，需要网络。源码构建 CI 不启动 Electron，执行运行验证前须确认本机二进制安装成功。

### Electron 运行时安装失败的处理

`npx install-electron --no` 失败时先分辨错误类别，再决定重试还是停止；重试与停止条件如下表。

| 失败类别 | 处理方式 |
| --- | --- |
| 瞬时网络错误（超时、DNS 解析失败、连接中断） | 等网络恢复后重试同一命令一次；重试仍失败即停止 |
| 校验或不匹配（下载内容的校验和与官方摘要不符） | 停止，不重试 |
| 平台或架构不支持（当前系统没有对应的 Electron 发行版） | 停止，不重试 |
| 权限或磁盘不足（无写入权限、空间不足） | 停止，先由用户处理权限或磁盘 |
| 无法归类或重试后仍失败 | 停止，把原始错误交给用户 |

选择停止时，把原始错误输出交给用户，不要自行降级处理。禁止用跳过下载、关闭校验或改用非官方来源的方式绕过失败（例如 `ELECTRON_SKIP_BINARY_DOWNLOAD` 一类跳过下载的开关，或手动放置来路不明的二进制）；这些做法不能作为修复手段。安装成功后，运行 `npx electron --version` 做最低验证，输出的版本必须与锁文件锁定的 Electron 版本（当前 45.7.0）一致；不一致或命令失败同样按停止条件处理。`SETUP.md` 的 Electron 安装步骤引用本节口径。

桌面依赖或宿主改动还需运行实际 Electron 验证，覆盖生产 preload、renderer、IPC 拒绝边界、重连及隔离登录视图。类型检查与构建通过不能代替真实平台或安装包验收。

## 业务请求与认证契约

新增或修改领域工具前，按固定业务 commit 追踪命令、服务、平台适配与实际客户端，分别记录一次 Harness 派发、一个逻辑页面、补取及底层尝试的范围；“只读”不能代替网络次数、本地写入或认证来源约束。只统计逻辑方法调用的替身，不能证明客户端内部没有重试或刷新。

兼容验收应覆盖限流后成功、持续限流、认证过期后成功及风控直接失败，核对尝试次数、刷新、最终信封和隐藏事件是否可见。使用惰性 HTTP / 认证 / 等待替身及临时状态，禁止真实网络；区分命令层、真实客户端重试层和实际平台验收。对本地探针断言网络尝试为零，不能只拦截后忽略被吞掉的异常。

Harness 的暂停门禁约束可见的最终错误及已支持的部分停止元数据。上游隐藏的中间响应不能由成功信封推断；没有稳定的控制接口时，须明确兼容缺口，不使用自由文本解析、运行时 monkeypatch 或强制浏览器来源伪造无重试保证。

后续工具只开放场景需要的原语和参数，明确来源事实、请求/认证约束、未知分页或阅读状态及停止/恢复条件。读取列表不连带授权回复、导出、简历交换或浏览器凭据导入。若场景要求首次限制即停或禁止刷新，而上游无法施加或验证这些要求，应先解决对应业务契约，再将该场景接入。

## 提交和 PR

- 主题固定为 `type(scope): 中文描述`；类型和范围使用小写英文。
- 每个 commit 只有单行主题，无正文、尾注、署名或 AI 标注。
- 显式暂存生产文件，逐项核对 `git diff --cached --name-status` 和 `git diff --cached --check`，排除测试、凭据、真实个人信息及本地研究材料。
- PR 标题使用单行 `type(scope): 中文描述`，正文用单独一行 `Closes #N` 关联 Issue，并说明场景、行为变化、来源、上游兼容、验证结果及尚未完成事项。新功能及接口变化同步更新文档和变更记录。
- 每个用户可见变更核对 README 与使用指南中的入口、操作步骤、限制和当前能力；影响首次使用或主要流程时在同一 PR 更新相应段落。README 只写定位、入口、启动步骤、安全边界与文档导航等稳定事实，不写具体版本号、批次修复清单或逐项检查细节；数值上限、错误码与逐项行为写进使用指南、桌面交互指南或技术参考，版本变化写进 CHANGELOG。纯内部修复可不改 README，但 PR 应说明文档影响，不能只向 CHANGELOG 追加记录而长期遗漏使用说明。
- 合并前确认 PR 的最新提交已通过必需检查、审查意见已处理；保留仓库保护规则，不用管理员绕过。采用仓库允许的合并方式；最终提交主题仍须满足上述约定。
- 不改写已有公开历史或已发布 tag。旧分支清理限定为本轮创建且已合并的分支。

## 版本与发布

版本分两层管理，功能、修复和兼容影响按 SemVer 选择版本：

- **源码候选号**标识 `main` 上的一次合入。每个合入的交付 PR（含文档与工程检查改动）把候选号递增一次，同步根包、各工作区包、锁文件、Python 包与使用指南的版本行，并在 [CHANGELOG.md](CHANGELOG.md) 顶部写入一条条目，记录关联 Issue、行为变化与验证范围。CHANGELOG 不设「未发布」小节；版本一致性由 `scripts/check_versions.py` 核对。
- **实际预发布**指 annotated tag、对应的 GitHub Release 及其资产，聚合自上次发布以来的全部源码候选。它通过独立 release PR 准备，发布说明记录来源、验证及已知限制，具体步骤见[发布约定](RELEASING.md)。

源码候选号递增不等于发布。累计至少 5 个影响使用者的 PR，或距上次发布满 7 天且有新交付时，准备一次实际预发布；较大的新增能力、兼容变化或用户要求也可提前触发。先汇总已合并变化、README 与验收范围，再开独立 release PR。发布准备不能长期让位于缺陷选题；实际 tag、Release 与注册表发布仍须有对应授权。

发布前从干净 Git 树构建并检查最终内容，确保测试材料、本地状态、凭据和研究资料未进入产物。核对远程 tag、合并 commit、发布资产及哈希；如发布包到注册表，还须独立安装并验证入口与版本。失败不得标记为已发布，也不得通过替换公开 tag 掩盖问题。

当前 `npm run build` 只生成 Electron main / preload / renderer 文件，Python wheel 是独立内核，桌面仍依赖仓库布局及 Python 环境；不能据此宣称已有独立安装包。仓库可见性与 MIT 许可证已确定，安装包方式和分发目标另行确认后才能进行对应发布。

## 项目介绍与社区协作

准备实际预发布时，只检查项目首页的定位、启动方式、发布状态说明、许可证与安装范围是否准确；详细交互行为维护在使用指南与桌面交互指南，逐批修复记录留在 CHANGELOG 与 Release。不要把近期进展或版本更新说明追加到 README。同时准备一份可复用的简短介绍。外部介绍优先使用对方明确提供的 showcase、项目展示或集成讨论入口；普通 bug Issue 不承载推广内容。只写可验证能力、具体版本、来源与限制，不暗示参考项目官方背书，不把本地离线验证说成真实平台验收。

向第三方仓库发布 Issue、Discussion、PR 或评论前，确认具体目标、内容与发送授权；有持续授权时按其范围执行，避免重复联系或批量撒发。源码可见、MIT 许可证授权与稳定产品分别描述；对外介绍按 [LICENSE](LICENSE) 说明源码采用 MIT。外部发布后记录实际链接与反馈，后续只在有新版本、集成进展或维护者回应时更新。详见 [发布约定](RELEASING.md#对外介绍)。

## 招聘操作边界

代码交付授权不等于招聘平台操作授权。对外沟通、投递及批量操作须有明确用户授权；认证、验证码、风控或限流要求停止相关操作。超时或断连后的外部写操作先核对实际结果，不自动重发。

报告区分平台事实、模型判断和用户偏好；分页的本页数量不等于全量总数，未知是否有下一页不能当成已查完。凭据和私密招聘记录不得进入代码、样例、Issue、PR 或公开日志。
