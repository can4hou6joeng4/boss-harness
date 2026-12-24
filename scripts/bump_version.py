#!/usr/bin/env python3
"""把源码树里的候选版本号一次性同步到目标版本。

每次候选都要同步八处 npm / Python 版本号、两处 Cargo 版本、`docs/USER_GUIDE.md` 当前候选行与 `CHANGELOG.md` 首条标题；手工同步容易漏改，而
`check_versions.py` 只在事后报错。这里把同一批改动收进一个命令：

- 六个 npm 包文件（根、desktop、三个 workspace 包与 lockfile）
- Python 内核的 `pyproject.toml` 与 `__init__.py`
- 原生桌面的 `Cargo.toml` 与 `Cargo.lock`
- `docs/USER_GUIDE.md` 的当前候选行
- `CHANGELOG.md` 首条标题

版本按完整 SemVer 排序：先比较 `MAJOR.MINOR.PATCH`，再比较候选号；同基线的
正式版高于其 rc 候选。目标可以是纯候选号（同基线递增，如 `1000`）、带 `-rc.N`
后缀的完整版本（跨基线候选，如 `0.3.0-rc.1`）或正式版（如 `0.2.0`、`1.0.0`）。
拒绝降级、同版本、正式版退回同基线 rc，以及不兼容的预发布格式（其他预发布
标签或 `a` / `b` 拼写）。
用法：`python scripts/bump_version.py 1000` 或
`python scripts/bump_version.py 0.3.0-rc.1` / `python scripts/bump_version.py 1.0.0`，
默认只报告改动，加 `--write` 落盘。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
NUMBER = r"(?:0|[1-9][0-9]*)"
RELEASE_VERSION = re.compile(rf"({NUMBER}\.{NUMBER}\.{NUMBER})(?:-rc\.({NUMBER}))?")
CHANGELOG_HEADING = re.compile(
    rf"^## ({NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.{NUMBER})?) - (\d{{4}}-\d{{2}}-\d{{2}})$",
    re.MULTILINE,
)

# 逐文件给出定位方式，避免盲替换：npm 包与 lockfile 都带引号，Python 侧用赋值行。
NPM_FILES = (
    "package.json",
    "apps/desktop/package.json",
    "packages/protocol/package.json",
    "packages/app-client/package.json",
    "packages/shared/package.json",
    "package-lock.json",
)
PY_FILES = ("harness/pyproject.toml", "harness/src/boss_harness/__init__.py")
CARGO_FILE = "native/desktop/Cargo.toml"
USER_GUIDE = "docs/USER_GUIDE.md"
CHANGELOG = "CHANGELOG.md"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _current_npm() -> str:
    """从根 package.json 读当前 npm 版本，作为本次要替换的旧值。"""
    text = _read("package.json")
    match = re.search(rf'"version": "({NUMBER}\.{NUMBER}\.{NUMBER}(?:-rc\.{NUMBER})?)"', text)
    if match is None:
        raise ValueError("package.json 缺少 MAJOR.MINOR.PATCH 或 MAJOR.MINOR.PATCH-rc.N 版本号")
    return match.group(1)


def _version_key(version: str) -> tuple[int, int, int, int, int]:
    """把版本号归一成完整 SemVer 排序键；rc 记 0、正式版记 1。"""
    match = RELEASE_VERSION.fullmatch(version)
    if match is None:
        raise ValueError(f"不支持的版本格式：{version}")
    major, minor, patch = (int(part) for part in match.group(1).split("."))
    candidate = match.group(2)
    return major, minor, patch, 0 if candidate is not None else 1, int(candidate or 0)


def _candidate_inputs(argument: str) -> tuple[str, str, str]:
    """把 `1000`、`0.2.0-rc.1000`、`0.3.0-rc.1` 或 `1.0.0` 归一成 (npm, python, 描述)。"""
    raw = argument.strip()
    match = RELEASE_VERSION.fullmatch(raw)
    if match is not None:
        base, candidate = match.group(1), match.group(2)
        if candidate is None:
            return raw, base, "正式版"
    elif re.fullmatch(NUMBER, raw):
        candidate = raw
        base = _current_npm().split("-")[0]
    else:
        raise ValueError(
            f"不支持的版本参数：{argument}（请输入候选号如 1000、"
            "MAJOR.MINOR.PATCH-rc.N 如 0.3.0-rc.1，或正式版 MAJOR.MINOR.PATCH 如 1.0.0）")
    return f"{base}-rc.{candidate}", f"{base}rc{candidate}", candidate


def _plan(old_npm: str, new_npm: str, new_py: str) -> list[tuple[str, str]]:
    """生成 (相对路径, 新内容) 列表；任何一处没找到旧值都直接报错。"""
    old_py = old_npm.replace("-rc.", "rc")
    planned: list[tuple[str, str]] = []

    for relative in NPM_FILES:
        text = _read(relative)
        if f'"{old_npm}"' not in text:
            raise ValueError(f"{relative} 中找不到当前版本 {old_npm}")
        planned.append((relative, text.replace(f'"{old_npm}"', f'"{new_npm}"')))

    for relative in PY_FILES:
        text = _read(relative)
        if old_py not in text:
            raise ValueError(f"{relative} 中找不到当前版本 {old_py}")
        planned.append((relative, text.replace(old_py, new_py)))

    for relative in (CARGO_FILE, "native/desktop/Cargo.lock"):
        cargo = _read(relative)
        old_cargo_version = f'version = "{old_npm}"'
        if old_cargo_version not in cargo:
            raise ValueError(f"{relative} 中找不到当前版本 {old_npm}")
        planned.append((relative, cargo.replace(old_cargo_version, f'version = "{new_npm}"', 1)))

    guide = _read(USER_GUIDE)
    if old_npm not in guide or old_py not in guide:
        raise ValueError(f"{USER_GUIDE} 的当前候选行未同时包含 {old_npm} 与 {old_py}")
    planned.append((USER_GUIDE, guide.replace(old_npm, new_npm).replace(old_py, new_py)))

    changelog = _read(CHANGELOG)
    heading = CHANGELOG_HEADING.search(changelog)
    if heading is None:
        raise ValueError(f"{CHANGELOG} 首条不是可识别的候选标题")
    # 首条可能已经先写成目标版本（先写正文再 bump 的常见顺序），两种都接受；
    # 但既不是旧版本也不是目标版本时拒绝，避免把无关标题改坏。
    if heading.group(1) not in (old_npm, new_npm):
        raise ValueError(
            f"{CHANGELOG} 首条标题为 {heading.group(1)}，既不是当前版本 {old_npm} 也不是目标版本 {new_npm}"
        )
    tail = changelog[heading.end():]
    planned.append((CHANGELOG, f"## {new_npm} - {heading.group(2)}" + tail))
    return planned


def bump(argument: str, write: bool) -> str:
    old_npm = _current_npm()
    new_npm, new_py, candidate = _candidate_inputs(argument)
    if new_npm == old_npm:
        raise ValueError(f"目标版本与当前版本相同：{new_npm}")
    if _version_key(new_npm) <= _version_key(old_npm):
        raise ValueError(f"目标版本必须按 SemVer 递增：{old_npm} → {new_npm}")

    planned = _plan(old_npm, new_npm, new_py)
    if write:
        for relative, content in planned:
            (ROOT / relative).write_text(content, encoding="utf-8")
        return f"已更新 {len(planned)} 个文件：{old_npm} → {new_npm}（Python {new_py}，{candidate}）"
    return f"将更新 {len(planned)} 个文件：{old_npm} → {new_npm}（Python {new_py}，{candidate}）；加 --write 落盘"


def main(argv: list[str]) -> int:
    arguments = [item for item in argv if item != "--write"]
    if len(arguments) != 1:
        print("用法：scripts/bump_version.py <候选号|MAJOR.MINOR.PATCH-rc.N|MAJOR.MINOR.PATCH> [--write]",
              file=sys.stderr)
        return 2
    try:
        print(bump(arguments[0], "--write" in argv))
    except (OSError, ValueError) as error:
        print(f"版本同步失败，{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
