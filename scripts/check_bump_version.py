#!/usr/bin/env python3
"""核对版本同步脚本同步齐全、按完整 SemVer 递增、且不写坏半棵树。

`scripts/bump_version.py` 是每次候选都要跑的写盘工具，写错一半会留下版本漂移的
源码树。这里除了固定它的常量与分支，还在临时目录里复制一份最小仓库，真实执行
脚本：干跑只报告不落盘、`--write` 把十二处版本来源与变更记录标题一起改到位、按完整
SemVer 排序拒绝降级 / 同版本 / 正式版退回同基线 rc、不支持的版本参数与正式版
参数拒绝、首条标题与当前版本无关时拒绝；正式版目标把 npm 与 Python 两处都写成
无后缀形式，且不误改使用指南里的 JSON-RPC `0.2.0` 协议版本。
"""

from __future__ import annotations

from pathlib import Path
import json
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = "scripts/bump_version.py"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    "NPM_FILES = (",
    '"package.json",',
    '"apps/desktop/package.json",',
    '"packages/protocol/package.json",',
    '"packages/app-client/package.json",',
    '"packages/shared/package.json",',
    '"package-lock.json",',
    'PY_FILES = ("harness/pyproject.toml", "harness/src/boss_harness/__init__.py")',
    'CARGO_FILE = "native/desktop/Cargo.toml"',
    'for relative in (CARGO_FILE, "native/desktop/Cargo.lock"):',
    "def _candidate_inputs(argument: str) -> tuple[str, str, str]:",
    'base = _current_npm().split("-")[0]',
    "def _version_key(version: str) -> tuple[int, int, int, int, int]:",
    "if _version_key(new_npm) <= _version_key(old_npm):",
    'raise ValueError(f"目标版本必须按 SemVer 递增：{old_npm} → {new_npm}")',
    "if heading.group(1) not in (old_npm, new_npm):",
    "if write:",
    'return f"将更新 {len(planned)} 个文件',
)

OLD_NPM = "0.2.0-rc.999"
OLD_PY = "0.2.0rc999"
NEW_NPM = "0.2.0-rc.1000"
NEW_PY = "0.2.0rc1000"

FILES = {
    "package.json": '{\n  "name": "fixture",\n  "version": "%s"\n}\n',
    "apps/desktop/package.json": '{\n  "name": "@fixture/desktop",\n  "version": "%s"\n}\n',
    "packages/protocol/package.json": '{\n  "name": "@fixture/protocol",\n  "version": "%s"\n}\n',
    "packages/app-client/package.json": '{\n  "name": "@fixture/app-client",\n  "version": "%s"\n}\n',
    "packages/shared/package.json": '{\n  "name": "@fixture/shared",\n  "version": "%s"\n}\n',
}

TOUCHED = (
    "package.json",
    "apps/desktop/package.json",
    "packages/protocol/package.json",
    "packages/app-client/package.json",
    "packages/shared/package.json",
    "package-lock.json",
    "harness/pyproject.toml",
    "harness/src/boss_harness/__init__.py",
    "docs/USER_GUIDE.md",
    "CHANGELOG.md",
)

CARGO_FILES = ("native/desktop/Cargo.toml", "native/desktop/Cargo.lock")


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _fixture(directory: Path, changelog_heading: str = OLD_NPM) -> None:
    for relative, template in FILES.items():
        path = directory / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(template % OLD_NPM, encoding="utf-8")
    lock = {"name": "fixture", "version": OLD_NPM, "packages": {"": {"version": OLD_NPM}}}
    (directory / "package-lock.json").write_text(json.dumps(lock, indent=2) + "\n", encoding="utf-8")
    (directory / "harness/src/boss_harness").mkdir(parents=True, exist_ok=True)
    (directory / "harness/pyproject.toml").write_text(
        f'[project]\nname = "fixture"\nversion = "{OLD_PY}"\n', encoding="utf-8")
    (directory / "harness/src/boss_harness/__init__.py").write_text(
        f'__version__ = "{OLD_PY}"\n', encoding="utf-8")
    (directory / CARGO_FILES[0]).parent.mkdir(parents=True, exist_ok=True)
    (directory / CARGO_FILES[0]).write_text(
        f'[package]\nname = "boss-harness-native"\nversion = "{OLD_NPM}"\n', encoding="utf-8")
    (directory / CARGO_FILES[1]).write_text(
        f'[[package]]\nname = "boss-harness-native"\nversion = "{OLD_NPM}"\n', encoding="utf-8")
    (directory / "docs").mkdir(exist_ok=True)
    (directory / "docs/USER_GUIDE.md").write_text(
        f"当前源码使用 npm `{OLD_NPM}` / Python `{OLD_PY}` 与 JSON-RPC `0.2.0`。\n", encoding="utf-8")
    (directory / "CHANGELOG.md").write_text(
        f"## {changelog_heading} - 2026-12-01\n\n- 示例条目。\n", encoding="utf-8")


def _run(directory: Path, *arguments: str) -> subprocess.CompletedProcess:
    # bump_version.py 用 __file__ 的 parents[1] 定位仓库根，必须放在 fixture/scripts/ 下。
    script = directory / "scripts" / "bump_version.py"
    if not script.exists():
        script.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / SCRIPT, script)
    return subprocess.run(
        [sys.executable, str(script), *arguments],
        cwd=directory, capture_output=True, text=True, timeout=120,
    )


def _check_behaviors() -> int:
    passed = 0
    with tempfile.TemporaryDirectory() as temporary:
        dry = Path(temporary) / "dry"
        dry.mkdir()
        _fixture(dry)

        # 干跑：报告但不落盘。
        before = (dry / "package.json").read_text(encoding="utf-8")
        result = _run(dry, "1000")
        if result.returncode != 0:
            raise ValueError(f"干跑失败：{(result.stderr or result.stdout).strip()[:300]}")
        if "加 --write 落盘" not in result.stdout:
            raise ValueError(f"干跑未提示需要 --write：{result.stdout.strip()[:200]}")
        if (dry / "package.json").read_text(encoding="utf-8") != before:
            raise ValueError("干跑不应改写 package.json")
        passed += 3

        # 落盘：同步所有版本来源，变更记录正文不被覆盖。
        result = _run(dry, "1000", "--write")
        if result.returncode != 0:
            raise ValueError(f"落盘失败：{(result.stderr or result.stdout).strip()[:300]}")
        for relative in (*TOUCHED, *CARGO_FILES):
            text = (dry / relative).read_text(encoding="utf-8")
            if NEW_NPM not in text and NEW_PY not in text:
                raise ValueError(f"落盘后 {relative} 未包含新版本")
        changelog = (dry / "CHANGELOG.md").read_text(encoding="utf-8")
        if not changelog.startswith(f"## {NEW_NPM} - 2026-12-01"):
            raise ValueError(f"落盘后变更记录标题未更新：{changelog.splitlines()[0]!r}")
        if "- 示例条目。" not in changelog:
            raise ValueError("落盘后变更记录正文被覆盖")
        passed += 3

        # 跨基线候选：完整 `-rc.N` 参数改写版本文件，且 JSON-RPC 协议版本不被误改。
        result = _run(dry, "0.3.0-rc.1", "--write")
        if result.returncode != 0:
            raise ValueError(f"跨基线候选落盘失败：{(result.stderr or result.stdout).strip()[:300]}")
        for relative in (*TOUCHED, *CARGO_FILES):
            text = (dry / relative).read_text(encoding="utf-8")
            if "0.3.0-rc.1" not in text and "0.3.0rc1" not in text:
                raise ValueError(f"跨基线候选落盘后 {relative} 未包含新版本")
        guide = (dry / "docs/USER_GUIDE.md").read_text(encoding="utf-8")
        if "JSON-RPC `0.2.0`" not in guide:
            raise ValueError("跨基线候选落盘后 JSON-RPC 协议版本被误改")
        changelog = (dry / "CHANGELOG.md").read_text(encoding="utf-8")
        if not changelog.startswith("## 0.3.0-rc.1 - 2026-12-01"):
            raise ValueError(f"跨基线候选落盘后变更记录标题未更新：{changelog.splitlines()[0]!r}")
        passed += 3

        # 正式版目标：npm 与 Python 两处都写成无后缀形式。
        result = _run(dry, "1.0.0", "--write")
        if result.returncode != 0:
            raise ValueError(f"正式版落盘失败：{(result.stderr or result.stdout).strip()[:300]}")
        for relative in (*TOUCHED, *CARGO_FILES):
            text = (dry / relative).read_text(encoding="utf-8")
            if "1.0.0" not in text:
                raise ValueError(f"正式版落盘后 {relative} 未包含新版本")
        package = (dry / "package.json").read_text(encoding="utf-8")
        if '"version": "1.0.0"' not in package:
            raise ValueError(f"正式版落盘后 npm 版本不是无后缀形式：{package!r}")
        pyproject = (dry / "harness/pyproject.toml").read_text(encoding="utf-8")
        if 'version = "1.0.0"' not in pyproject:
            raise ValueError(f"正式版落盘后 Python 版本不是无后缀形式：{pyproject!r}")
        if "1.0.0rc" in package or "1.0.0rc" in pyproject:
            raise ValueError("正式版目标不应产生 rc 后缀")
        changelog = (dry / "CHANGELOG.md").read_text(encoding="utf-8")
        if not changelog.startswith("## 1.0.0 - 2026-12-01"):
            raise ValueError(f"正式版落盘后变更记录标题未更新：{changelog.splitlines()[0]!r}")
        passed += 4

        # 候选号未递增：拒绝且不落盘。
        before = (dry / "package.json").read_text(encoding="utf-8")
        result = _run(dry, "0", "--write")
        if result.returncode != 2 or "必须按 SemVer 递增" not in result.stderr:
            raise ValueError(f"未拒绝降级：exit={result.returncode} {result.stderr.strip()[:200]}")
        if (dry / "package.json").read_text(encoding="utf-8") != before:
            raise ValueError("拒绝降级时不应改写 package.json")
        passed += 2

        # 同版本：拒绝且不落盘。
        before = (dry / "package.json").read_text(encoding="utf-8")
        result = _run(dry, "1.0.0", "--write")
        if result.returncode != 2 or "目标版本与当前版本相同" not in result.stderr:
            raise ValueError(f"未拒绝同版本：exit={result.returncode} {result.stderr.strip()[:200]}")
        if (dry / "package.json").read_text(encoding="utf-8") != before:
            raise ValueError("拒绝同版本时不应改写 package.json")
        passed += 2

        # 非法参数：拒绝。
        result = _run(dry, "abc")
        if result.returncode != 2 or "不支持的版本参数" not in result.stderr:
            raise ValueError(f"未拒绝非法参数：exit={result.returncode} {result.stderr.strip()[:200]}")
        passed += 1
        result = _run(dry, "1.0.0-beta.1")
        if result.returncode != 2 or "不支持的版本参数" not in result.stderr:
            raise ValueError(f"未拒绝不兼容预发布格式：exit={result.returncode} {result.stderr.strip()[:200]}")
        passed += 1

        # 正式版之后的新候选链：更高基线的 rc 候选可继续递增。
        result = _run(dry, "1.0.1-rc.1")
        if result.returncode != 0:
            raise ValueError(f"正式版后的新候选被拒绝：{(result.stderr or result.stdout).strip()[:200]}")
        passed += 1

    with tempfile.TemporaryDirectory() as temporary:
        # 正式版退回同基线 rc：拒绝且不落盘。
        rollback = Path(temporary) / "rollback"
        rollback.mkdir()
        _fixture(rollback, changelog_heading="0.2.0")
        for relative in FILES:
            path = rollback / relative
            path.write_text(path.read_text(encoding="utf-8").replace(OLD_NPM, "0.2.0"),
                            encoding="utf-8")
        (rollback / "package-lock.json").write_text(
            json.dumps({"name": "fixture", "version": "0.2.0",
                        "packages": {"": {"version": "0.2.0"}}}, indent=2) + "\n",
            encoding="utf-8")
        (rollback / "harness/pyproject.toml").write_text(
            '[project]\nname = "fixture"\nversion = "0.2.0"\n', encoding="utf-8")
        (rollback / "harness/src/boss_harness/__init__.py").write_text(
            '__version__ = "0.2.0"\n', encoding="utf-8")
        (rollback / "docs/USER_GUIDE.md").write_text(
            "当前源码使用 npm `0.2.0` / Python `0.2.0` 与 JSON-RPC `0.2.0`。\n", encoding="utf-8")
        before = (rollback / "package.json").read_text(encoding="utf-8")
        result = _run(rollback, "0.2.0-rc.1000", "--write")
        if result.returncode != 2 or "必须按 SemVer 递增" not in result.stderr:
            raise ValueError(f"未拒绝正式版退回 rc：exit={result.returncode} {result.stderr.strip()[:200]}")
        if (rollback / "package.json").read_text(encoding="utf-8") != before:
            raise ValueError("拒绝正式版退回 rc 时不应改写 package.json")
        passed += 2

        # 首条标题既不是当前版本也不是目标版本：拒绝且不落盘。
        stray = Path(temporary) / "stray"
        stray.mkdir()
        _fixture(stray, changelog_heading="0.2.0-rc.700")
        before = (stray / "package.json").read_text(encoding="utf-8")
        result = _run(stray, "1000", "--write")
        if result.returncode != 2 or "既不是当前版本" not in result.stderr:
            raise ValueError(f"未拒绝无关首条标题：exit={result.returncode} {result.stderr.strip()[:200]}")
        if (stray / "package.json").read_text(encoding="utf-8") != before:
            raise ValueError("拒绝无关首条标题时不应改写 package.json")
        passed += 2

    return passed


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`scripts/bump_version.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 bump_version.py")
    if f"共 {structure} 项结构、{behavior} 项行为" not in docs:
        raise ValueError(
            f"{DOCS} 需说明 check_bump_version.py 检查 共 {structure} 项结构、{behavior} 项行为")


def check_bump_version() -> tuple[int, int]:
    text = _read(SCRIPT)
    structure = _expect(FRAGMENTS, text, SCRIPT)
    # 反向断言：不得退回只改 package.json 或不做递增校验的旧形态。
    if '"package-lock.json",' not in text:
        raise ValueError(f"{SCRIPT} 必须同步 lockfile 版本")
    if "if _version_key(new_npm) <= _version_key(old_npm):" not in text:
        raise ValueError(f"{SCRIPT} 必须按完整 SemVer 拒绝目标版本未递增")
    structure += 2
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_bump_version()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"版本同步脚本核对失败，{error}", file=sys.stderr)
        return 2
    print(f"版本同步脚本一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
