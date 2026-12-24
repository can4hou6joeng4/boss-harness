#!/usr/bin/env python3
"""并行执行 `scripts/check_manifest.txt` 登记的检查脚本。

CI 的 build 与 python-matrix 作业、本地 `npm run check` 都用这个入口：脚本按
清单顺序调度，默认并发 4（4 核 runner，避免 node 重脚本超卖），每个脚本独立
进程、stdout/stderr 实时透传；GitHub Actions 下用 `::group::<脚本名>` 折叠分
组。任一脚本失败不中断其余脚本，全部跑完后串行重跑失败脚本一次复核，吸收并
发资源争抢导致的偶发误报；退出码等于复核后仍失败的脚本数。`PYTHONDONTWRITEBYTECODE=1`
由调用方（工作流步骤或本脚本兜底）设置，消除并发 import 写 `__pycache__` 的
共享点。

清单每行 `Verify <步骤名>  scripts/check_<名称>.py`，保留原 build.yml 逐条
`run: python scripts/check_X.py` 步骤的名称，失败可定位到具体检查。清单与实际
`scripts/check_*.py` 文件的双向一致性由 `check_ci_script_coverage.py` 核对。
脚本路径后可选追加 `|<主版本>.<次版本>+` 版本约束（如 `scripts/check_codex_config.py|3.11+`）：
当前解释器低于约束时在本地与 CI 一律跳过并计入 skipped 汇总，不执行也不判失败。
"""

from __future__ import annotations

import argparse
import re
import os
from pathlib import Path
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "scripts/check_manifest.txt"
SCRIPT_GLOB = "check_*.py"
DEFAULT_PARALLELISM = 4
ENTRY_SEPARATOR = "=="
CONSTRAINT_PATTERN = re.compile(r"\|(\d+)\.(\d+)\+\Z")


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def parse_manifest(relative: str) -> list[tuple[str, str, tuple[int, int] | None]]:
    """解析清单为 (步骤名, 仓库相对脚本路径, 最低 (主, 次) 版本或 None) 列表。

    空行与注释跳过；脚本路径后的 `|<主版本>.<次版本>+` 是版本约束，低于该版本的解释器
    跳过该条目。
    """
    entries: list[tuple[str, str, tuple[int, int] | None]] = []
    for line in _read(relative).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        name, _, script = stripped.partition("  ")
        script = script.strip()
        minimum: tuple[int, int] | None = None
        constraint = CONSTRAINT_PATTERN.search(script)
        if constraint is not None:
            minimum = (int(constraint.group(1)), int(constraint.group(2)))
            script = script[: constraint.start()]
        entries.append((name.strip(), script, minimum))
    return entries


def select_entries(
    entries: list[tuple[str, str, tuple[int, int] | None]],
    *,
    only: tuple[str, ...] = (),
    exclude: tuple[str, ...] = (),
) -> list[tuple[str, str, tuple[int, int] | None]]:
    """按脚本筛选清单条目；筛选名可写文件名或 `scripts/` 相对路径。

    `only` 与 `exclude` 互斥校验由调用方负责。工作流里用完整路径形态书写，
    使 `check_workflows.py` 的矩阵文本引用守卫天然看到 `scripts/check_X.py`。
    """
    selected = entries
    if only:
        wanted = set(only)
        selected = [
            item for item in selected
            if item[1] in wanted or Path(item[1]).name in wanted
        ]
    if exclude:
        dropped = set(exclude)
        selected = [
            item for item in selected
            if item[1] not in dropped and Path(item[1]).name not in dropped
        ]
    return selected


def _run_one(
    entry: tuple[str, str, tuple[int, int] | None],
    *,
    python: str,
    github_group: bool,
    label_width: int,
) -> tuple[str, str, int, float]:
    name, script, _minimum = entry
    start = time.monotonic()
    if github_group:
        print(f"::group::{name}", flush=True)
    else:
        print(f"{ENTRY_SEPARATOR} {name} {ENTRY_SEPARATOR}", flush=True)
    try:
        completed = subprocess.run(
            [python, script],
            cwd=ROOT,
            check=False,
        )
        code = completed.returncode
    finally:
        if github_group:
            print("::endgroup::", flush=True)
    elapsed = time.monotonic() - start
    if code != 0:
        print(f"FAILED {script} exit={code}", flush=True)
    else:
        padded = name.ljust(label_width)
        print(f"ok {padded} {elapsed:6.2f}s", flush=True)
    return name, script, code, elapsed


def split_entries(
    entries: list[tuple[str, str, tuple[int, int] | None]],
    *,
    version: tuple[int, int],
) -> tuple[list[tuple[str, str, tuple[int, int] | None]],
           list[tuple[str, str, tuple[int, int] | None]]]:
    """按解释器 (主, 次) 版本拆分 (可执行, 跳过) 条目。"""
    runnable: list[tuple[str, str, tuple[int, int] | None]] = []
    skipped: list[tuple[str, str, tuple[int, int] | None]] = []
    for entry in entries:
        minimum = entry[2]
        if minimum is not None and version < minimum:
            skipped.append(entry)
        else:
            runnable.append(entry)
    return runnable, skipped


def run_checks(
    entries: list[tuple[str, str, tuple[int, int] | None]],
    *,
    python: str,
    parallelism: int,
    github_group: bool,
    serial_only: bool = False,
) -> int:
    """执行全部条目并复核失败；返回复核后仍失败的脚本数。"""
    if not entries:
        print("清单为空，没有可执行的检查脚本", file=sys.stderr)
        return 1
    label_width = max(len(name) for name, _, _ in entries)
    options = {"python": python, "github_group": github_group,
               "label_width": label_width}
    if serial_only or parallelism <= 1:
        results = [_run_one(entry, **options) for entry in entries]
    else:
        with ThreadPoolExecutor(max_workers=parallelism) as pool:
            results = list(pool.map(lambda entry: _run_one(entry, **options), entries))
    failed = [(entry, code) for entry, (_, _, code, _) in zip(entries, results)
              if code != 0]
    if not failed:
        print(f"全部 {len(entries)} 个检查脚本通过", flush=True)
        return 0
    print(f"并行阶段失败 {len(failed)} 个，串行重跑复核：", flush=True)
    still_failed: list[tuple[str, str, tuple[int, int] | None]] = []
    for entry, _ in failed:
        name, script = entry[0], entry[1]
        _, _, code, _ = _run_one(entry, **options)
        if code != 0:
            still_failed.append(entry)
    if still_failed:
        print(f"复核后仍有 {len(still_failed)} 个检查失败：", file=sys.stderr, flush=True)
        for name, script, _ in still_failed:
            print(f"FAILED {script}（{name}）", file=sys.stderr, flush=True)
        return len(still_failed)
    print(f"复核后全部 {len(entries)} 个检查脚本通过（首轮失败均为偶发）", flush=True)
    return 0


def _split_names(raw: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in raw.split(",") if part.strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", default=MANIFEST)
    parser.add_argument("--python", default=None,
                        help="解释器路径；默认沿用当前进程（本地为 .venv/bin/python）")
    parser.add_argument("--parallelism", type=int, default=DEFAULT_PARALLELISM)
    parser.add_argument("--only", default="", help="只跑这些脚本文件名，逗号分隔")
    parser.add_argument("--exclude", default="", help="排除这些脚本文件名，逗号分隔")
    parser.add_argument("--serial-only", action="store_true",
                        help="串行执行所选条目（版本敏感的必需检查前置）")
    arguments = parser.parse_args(argv)
    if arguments.only and arguments.exclude:
        parser.error("--only 与 --exclude 不能同时使用")
    os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    python = arguments.python or sys.executable
    if arguments.python is None:
        venv_python = ROOT / ".venv" / "bin" / "python"
        python = str(venv_python) if venv_python.is_file() else sys.executable
    entries = parse_manifest(arguments.manifest)
    known = {item[1] for item in entries} | {
        Path(item[1]).name for item in entries
    }
    for flag, names in (("--only", _split_names(arguments.only)),
                        ("--exclude", _split_names(arguments.exclude))):
        unknown = sorted(name for name in names if name not in known)
        if unknown:
            parser.error(f"{flag} 中的脚本不在清单内：" + "、".join(unknown))
    selected = select_entries(
        entries,
        only=_split_names(arguments.only),
        exclude=_split_names(arguments.exclude),
    )
    runnable, skipped = split_entries(selected, version=(
        sys.version_info.major, sys.version_info.minor))
    for name, script, minimum in skipped:
        print(
            f"skip {name}：需要 Python {minimum[0]}.{minimum[1]}+，"
            f"当前 {sys.version_info.major}.{sys.version_info.minor}",
            flush=True,
        )
    if skipped:
        print(f"按版本约束跳过 {len(skipped)} 个检查脚本", flush=True)
    if not runnable:
        print("版本约束跳过了全部检查脚本，没有可执行的条目", file=sys.stderr)
        return 1
    return run_checks(
        runnable,
        python=python,
        parallelism=arguments.parallelism,
        github_group=bool(os.environ.get("GITHUB_ACTIONS")),
        serial_only=arguments.serial_only,
    )


if __name__ == "__main__":
    raise SystemExit(main())
