# 版本交付与项目介绍

本文约定如何把已合并的改进交付为可追溯版本，并同步使用说明与社区介绍。提交、PR、验证材料和招聘操作边界仍以 [CONTRIBUTING.md](CONTRIBUTING.md) 为准。

## 何时准备版本

候选期满足下列任一条件时，先做版本与文档汇总，再继续下一批能力或缺陷选题：

- 自上次发布起累计至少 5 个影响使用者的 PR。
- 距上次发布满 7 天，且有新的已合并变化。
- 主要能力、兼容边界或安装方式发生变化，或用户要求交付版本。

这是准备实际预发布的触发条件；发布仍需要对应授权。`main` 上的源码候选号随每个合入的交付 PR 递增并写入 CHANGELOG（见[贡献与交付约定](CONTRIBUTING.md#版本与发布)），它只标识一次合入，不代表已发布。一次实际发布聚合自上次发布以来的全部源码候选，tag 与发布提交的版本号一致，因此已发布的候选序号之间可以不连续。没有新变化时不空发版，构建或验收失败时记录阻碍与下一步，不标为已发布。

## 版本与文档一起准备

1. 从最新 `origin/main` 列出上次实际发布 tag 之后的提交与关联 PR，区分能力、修复、兼容变化和文档。以远程 tag / Release 为依据，不能只看主干中的版本字符串。
2. 建立发布 Issue，记录拟发布版本、基线、包含范围、验收、产物与未完成事项；已有待处理 release PR 时先核对其基线和变更范围，不直接沿用过期分支。
3. 按 SemVer 判断兼容影响。候选版本的 npm 拼写形如 `0.2.0-rc.N`，Python 使用对应的 PEP 440 拼写 `0.2.0rcN`；序号不设位数上限（`0.2.0-rc.101` 与 `0.2.0rc101` 同样有效）。版本排序按完整 SemVer：先比较 `MAJOR.MINOR.PATCH`，再比较候选号，同基线的正式版高于其 rc 候选；首个正式版发布或跨基线候选（如 `0.3.0-rc.1`）时，`scripts/bump_version.py` 直接接受完整版本号参数，并拒绝降级、同版本与正式版退回同基线 rc。桌面版本展示按不透明字符串处理；Python 发布脚本用 `packaging.version.Version` 解析并按 PEP 440 归一写入清单，因此 `--version` 应使用 `pyproject.toml` 的 Python 拼写。JSON-RPC 协议版本独立管理，不随候选号机械改变。
4. 在独立 release 分支同步根包、桌面包、各工作区包、锁文件与 Python 包的版本来源，然后用 Node.js 24+ 和 Python 3.11+ 执行 `npm run check`，运行整组[构建前检查](docs/TECHNICAL_REFERENCE.md#构建前检查)。其中 `scripts/check_versions.py` 核对 npm 实际发现的工作区、锁文件、`pyproject.toml`、内核 `__version__`、`CHANGELOG.md` 首条版本与按完整 SemVer 排序的版本链（正式版条目与 rc 条目可同链共存）、使用指南的源码版本行，以及许可证与包元数据。脚本成功时输出 Python 版本，Source build 复用该结果生成资产清单和核对隔离安装。运行时和关于页的版本展示另行核对。
5. 核对 CHANGELOG：它不设「未发布」小节，每个源码候选合入时已写入对应条目。逐条确认自上次实际发布以来各条目的链接、兼容影响与验证限制仍然准确，再把它们汇总进 Release 正文；不回头改写已合入条目的版本号或日期。
6. 核对 README 的定位、首次启动步骤与文档入口仍然准确：首页不写具体版本号，也不追加批次修复清单或候选自检细节。已发布版本状态写在[项目状态](docs/STATUS.md)，完整问题历史保留在 CHANGELOG、GitHub Release 与关联 PR。
7. 准备 Release 正文：定位、重点变化、升级方式、交付资产、来源、验证与限制。尚未执行的检查写为待执行，不能预先宣称通过。

版本文件清单应从当前源码核实；新增组件或动态版本来源后同步更新本次发布清单。不要把协议常量、上游 CLI 版本和历史 CHANGELOG 中的旧版本一起替换。

## 构建与验收

发布从指定提交的已跟踪内容构建。工作树里即使存在未跟踪图标、临时探针或本地配置，也不得随资产分发；先清理并重建输出目录，再把指定提交用 `git archive` 展开到新的临时目录，作为唯一的源码输入。以下命令应在同一个 shell 会话中执行，`SOURCE_DIR` 与 `COMMIT` 会被后续步骤复用：

```sh
set -euo pipefail
COMMIT="$(git rev-parse HEAD)"
git rev-parse --verify "$COMMIT^{commit}" >/dev/null
SOURCE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/boss-harness-release.XXXXXX")"
git archive "$COMMIT" | tar -x -C "$SOURCE_DIR"
test -f "$SOURCE_DIR/package.json"
test -f "$SOURCE_DIR/harness/pyproject.toml"
cd "$SOURCE_DIR"
```

归档目录没有 `.git`，因此先在原始仓库确认提交可解析，再展开归档；后续脚本在该目录中只校验提交格式，不能再次证明提交存在。

桌面源码检查与构建：

```sh
cd "$SOURCE_DIR"
npm ci
npm run typecheck
npm run build
```

Python 内核包构建使用满足项目要求的独立环境。发布环境由仓库根目录的 `requirements-release.txt` 锁定为 Python 3.12 的完整依赖闭包；`harness/pyproject.toml` 仍保留库使用者的依赖下限，二者职责不同。生成资产清单前先清空 `dist/python` 并重新构建，避免旧候选资产混入清单：

```sh
cd "$SOURCE_DIR"
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python --no-deps --requirement requirements-release.txt
.venv/bin/python -m pip check
rm -rf dist/python
.venv/bin/python -m build --no-isolation ./harness --outdir dist/python
```

`requirements-release.txt` 固定 `build`、`pip`、`packaging`、`pyproject-hooks`、`hatchling` 以及 `anthropic` / `openai` 的完整解析闭包。必须使用 `--no-deps` 安装，避免 pip 自行解析未登记的传递依赖，再由 `pip check` 核对已安装发行版的依赖全部满足；`scripts/release_assets.py` 还会逐项验证固定版本满足 `harness/pyproject.toml` 的构建与运行时兼容范围，并遍历已安装包元数据确认所有适用依赖均已固定且版本兼容。构建必须配合 `--no-isolation`：否则 `build` 会在隔离环境中重新解析未固定的构建后端。CI 的 Source build 使用同一文件与命令，避免本地和远端各自解析出不同版本。

发布链路上的第三方 Actions 同样固定到完整 40 位 commit SHA 并在行尾记录上游版本标签，避免上游移动可变标签后构建与审计执行不同代码；`scripts/check_workflows.py` 会拒绝可变引用与缺少版本注释的写法。仓库级 `sha_pinning_required` 分支保护与不可变 Release 属远端管理员设置，需另行授权。

`git archive` 只包含提交中的已跟踪文件；不要直接从普通工作树构建发布资产，也不要给构建后端传入额外文件或目录。Source build 在 wheel / sdist 之后运行 `scripts/release_assets.py`，生成 `build-info.json` 与 `SHA256SUMS.txt`，并把整个目录作为 `python-dist` 工作流产物上传。本地复现使用同一入口，`--commit "$COMMIT"` 必须是构建输入的完整提交；在包含 `.git` 的 Git 仓库中脚本会用 `git rev-parse --verify` 确认该提交可解析，隔离归档目录则只校验格式。需要标明触发来源时传 `--source-ref`（例如 CI 的 `$GITHUB_REF`），否则清单不包含该字段：

```sh
cd "$SOURCE_DIR"
SOURCE_VERSION="$(.venv/bin/python scripts/check_versions.py)"
.venv/bin/python scripts/release_assets.py \
  --version "$SOURCE_VERSION" \
  --commit "$COMMIT" \
  --source-ref "refs/heads/main" \
  --out-dir dist/python \
  dist/python/*.whl dist/python/*.tar.gz
```

需要固定构建时间以便复核时，追加 `--built-at 2026-11-16T04:30:00Z`。脚本只处理输出目录内显式列出的普通文件，拒绝符号链接、目录、重复文件名与保留输出名；保留名和重复名按大小写不敏感比较。读取 wheel / sdist 元数据前，脚本先校验归档内的全部成员：拒绝绝对路径、Windows 盘符前缀、反斜杠、NUL / 控制字符、空成员路径、空路径分量及 `.` / `..` 分量，拒绝去除目录尾斜杠并按 NFC 规范化后大小写不敏感比较重复的成员路径；wheel 校验中央目录与本地文件头中的 filename、UTF-8 标志以及每个成员的 `0x7075` Unicode Path 扩展，要求 CRC、UTF-8、目录标记与归一别名一致，拒绝符号链接、非常规文件 / 目录成员与多个顶层 `.dist-info` 目录；sdist 只接受普通文件与目录，拒绝符号链接、硬链接、GNU / PAX sparse 及设备 / FIFO 等特殊成员，且每个成员必须位于文件名确定的唯一根目录内。包名与版本按 `pyproject.toml` 和 PEP 440 归一后，与 wheel / sdist 文件名、sdist 根目录、wheel `METADATA`、sdist `PKG-INFO` 及 sdist 根 `pyproject.toml` 逐一核对，源 `harness/pyproject.toml` 的版本也必须与 `--version` 一致，不一致即失败。摘要按块流式计算，两个清单先写临时文件再原子替换。`build-info.json` 的 `schemaVersion` 为 `3`，保留项目名、Python 版本、源码提交（仓库内运行时仅接受可解析提交）、可选 `sourceRef`、`builtAt` 与资产的 `name` / `bytes` / `sha256`，并新增 `buildEnvironment`：记录实际解析的 Python 版本与实现、操作系统与机器架构、适用时的 CI runner、`buildBackend`（模块、包与版本，包名必须与模块顶层一致）、`buildTools`（`build` / `pip` / `packaging` / `pyproject-hooks`）、`runtimeDependencies` 与完整的 `resolvedPackages`。生成前脚本逐项核对实际安装的包版本与 `requirements-release.txt` 完全一致，验证 `harness/pyproject.toml` 约束与已安装包元数据依赖闭包，缺失、漂移、版本不兼容或未固定传递依赖直接失败，不写入清单；相同源码、锁定环境和固定 `--built-at` 下重复构建应得到相同哈希。schema 版本按整数递增，v1 / v2 历史清单保持各自字段布局，解析时必须按 schemaVersion 分流；`sourceRef` 只描述触发来源，不能替代提交。CI 的 `pull_request` 构建把临时 merge commit 记为 `sourceCommit`，同时用 `sourceRef: refs/pull/N/merge` 标明其可复现范围；该类产物不能当作已合并的稳定发布输入，实际发布须从最终 tag 提交重新构建。已发布 rc.15 的 `schemaVersion: 1` 使用 `release`、`source`（含 `commit` / `tree`）、`versions`（npm / python / protocol）、`build`、`assets[]`（`name` / `size` / `sha256`）、`license`、`verification`；`schemaVersion: 2` 为 `name`、`version`、`sourceCommit`、`builtAt`、`pythonVersion`、可选 `sourceRef` 与 `artifacts`，不含 `buildEnvironment`，三者结构不同，解析时必须按 schemaVersion 分流。`SHA256SUMS.txt` 覆盖 wheel、sdist 与最终 `build-info.json` 的摘要，不包含自身；生成后应执行 `sha256sum -c SHA256SUMS.txt`（macOS 可用 `shasum -a 256 -c SHA256SUMS.txt`）复核。工作流产物用于审阅与核对，不等于 GitHub Release 资产；实际发布仍须从 tag 提交重新构建、复核哈希后上传。

Source build 的 `Verify distributions install and start` 步骤调用 `scripts/verify_distributions.py`：wheel 与 sdist 各自获得全新虚拟环境、独立临时状态目录与干净 HOME，安装与运行全程离线（`--no-index` 与本地 wheelhouse，sdist 的 PEP 517 构建子进程同样离线；wheelhouse 按 `requirements-release.txt` 锁定闭包构建，带 ABI 的 `jiter` / `pydantic-core` 等 wheel 必须在运行机上现取以匹配平台与 Python 版本），并在隔离环境中导入真实 `openai` / `anthropic` SDK 与本地 provider 模块、核对关键公开符号；不读取真实凭据、不发起真实模型请求，结束后清理工作目录。本地复现使用同一入口：

```sh
python scripts/verify_distributions.py \
  --dist-dir dist/python \
  --version "$(python scripts/check_versions.py)" \
  --workdir "$TMPDIR"
```

按本次变更补充适用的真实 Electron 离线验收；使用临时 HOME、userData、工作区与内核目录，隔离凭据和真实会话。`none` 仅表示不调用模型，部分命令仍可调用招聘 CLI，不能把它当成平台网络隔离；验收应独立阻断并核对模型、真实回合、招聘工具与平台网络尝试。

逐项记录验证来源与范围：

| 验证项 | 可以说明什么 |
| --- | --- |
| TypeScript 检查与 Electron 构建 | 生产 main / preload / renderer 可构建；不能证明桌面操作已验收。 |
| 真实 Electron 离线交互 | 实际窗口、生产桥接与本地交互按记录通过；不能证明真实模型或招聘平台可用。 |
| wheel / sdist 构建和隔离安装 | 内核包的内容、元数据与命令入口按记录可用；不能证明已有独立桌面安装包。 |
| 最新提交的远程 CI | GitHub 上该提交实际执行的源码构建与审计；本地未入库探针不能计为 CI 覆盖。 |
| 真实模型 / 平台 / 签名安装包 | 只在取得对应授权并实际完成后记录；未执行时明确列为未验收。 |

检查 wheel、sdist 与其他拟上传资产的文件列表和元数据，排除测试材料、离线替身、临时配置、凭据、本地状态和个人资料；记录文件大小与 SHA-256。若拟发布到包注册表，还需单独确认分发目标、许可证、包名与隔离安装结果。

## 合并与发布

release PR 的最新 head 必须通过全部约定检查。核对审查意见、源码与资产来源后，按完整 40 位 head SHA 绑定 squash 合并；不得管理员绕过、force push 或替换已发布历史。

发布前将具体的版本、合并提交、Release 正文、资产清单与哈希作为可审阅结果，并确认本次授权覆盖哪些动作：

- 推送 annotated tag。
- 创建 GitHub Release，并标为候选预发布。
- 上传已核对的资产。
- 向 npm、PyPI 等注册表发布（当前未实际发布，仅作为需单独授权的可选渠道）。

已有相应持续授权时按其范围执行；没有覆盖的动作在准备完成后统一确认。源码 PR 的推送 / 合并授权，不自动覆盖 tag、Release、注册表或第三方社区发送。当前实际发布资产以 [GitHub Releases](https://github.com/can4hou6joeng4/boss-harness/releases) 为准；不要把 wheel、sdist 构建产物或候选版本说明写成已发布到包注册表。

使用明确的合并提交创建 annotated tag，推送后核对 tag 指向。GitHub Release 使用已存在的 tag，不依赖工具自动创建轻量 tag；候选版本标为 prerelease。发布完成后再次读取远程 Release，核对 tag、提交、正文、资产名与哈希。连接中断或结果未知时先核对远端实际状态，不重复创建或覆盖。

记录实际 Release 链接，并同步[项目状态](docs/STATUS.md)的已发布版本状态；README 的发布徽章与 Releases 链接不随版本修改。候选修复清单和验证细节留在 CHANGELOG 与 Release 正文。未提供独立安装包时保留源码启动说明；不能用 Electron 的 `out/` 目录宣称已经支持独立安装。发布新版本不等于更改仓库可见性或选定开源许可证。

## 对外介绍

每次准备实际预发布时同时准备短介绍，内容优先包含：

- 项目解决的具体问题，以及 Electron 工作台、Python Harness 和招聘 CLI 的职责边界。
- 可核实的当前版本、源码与 Release 链接、安装范围和许可证状态。
- 本项目自身的能力与接入方式；社区正文不表达参考或沿用其他仓库的关系，内部来源与许可证记录保留在 [UPSTREAM.md](UPSTREAM.md)。
- 验证范围和一个具体的反馈请求，例如会话恢复、审批边界或集成方式；避免只请求 star。

先阅读目标仓库的贡献与社区规则。优先选择其明确提供的 showcase、项目展示、集成讨论或相关应用入口；没有合适入口时先记录候选渠道，不在普通 bug Issue 中投放宣传。不得暗示官方合作或维护者背书，不重复发帖或批量联系。

发送前展示具体目标 URL、标题与正文；已有明确授权时按授权范围执行，没有时统一确认。草稿只能称为草稿，发送后才记录实际链接。对方明确拒绝、关闭不相关内容或要求转移渠道时遵从其规则。

对外只分享可公开的项目资料。模型凭据、招聘记录、个人资料、本机路径与私有配置不进入截图、示例、Issue、Discussion 或发布资产。按 [LICENSE](LICENSE) 说明源码采用 MIT；将项目向其他仓库介绍，不代表对方许可代码已被采用。
