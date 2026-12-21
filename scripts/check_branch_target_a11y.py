#!/usr/bin/env python3
"""核对分支目标按钮在真实组件 DOM 中的可访问名称与键盘行为。

`scripts/branch_target_a11y.mjs` 用 esbuild 打包真实 `BranchDialog.tsx`，在 jsdom
中挂载 React 组件，再用 `dom-accessibility-api` 计算按钮名称、用 user-event 驱动
Tab / Enter / Space。这里只负责运行该检查、汇总失败并确认文档记录的数字没有漂移。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
NODE_SCRIPT = "scripts/branch_target_a11y.mjs"
DOCS = "docs/TECHNICAL_REFERENCE.md"
HEADING = "### `check_branch_target_a11y.py`"
LINK = "[`check_branch_target_a11y.py`](#check_branch_target_a11ypy)"


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _run_node() -> tuple[int, int]:
    try:
        result = subprocess.run(
            ["node", str(ROOT / NODE_SCRIPT)],
            cwd=ROOT, capture_output=True, text=True, check=True, timeout=180,
        )
    except FileNotFoundError:
        raise ValueError("无法运行 node，请安装 Node.js 24+") from None
    except subprocess.TimeoutExpired:
        raise ValueError("真实组件 DOM 可访问名称检查超时") from None
    except subprocess.CalledProcessError as error:
        detail = (error.stderr or error.stdout).strip()
        raise ValueError(
            "真实组件 DOM 可访问名称检查失败，请核对 Node.js 24+、jsdom 与相关依赖"
            + (f"：{detail[:500]}" if detail else "")
        ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("真实组件 DOM 可访问名称检查未返回有效 JSON") from None
    if not isinstance(payload, dict):
        raise ValueError("真实组件 DOM 可访问名称检查结果不是对象")
    failures = payload.get("failures")
    if not isinstance(failures, list):
        raise ValueError("真实组件 DOM 可访问名称检查缺少 failures 列表")
    if failures:
        shown = "；".join(str(item) for item in failures[:5])
        more = f"；另有 {len(failures) - 5} 项" if len(failures) > 5 else ""
        raise ValueError(shown + more)
    assertions = payload.get("assertions")
    cases = payload.get("cases")
    if not isinstance(assertions, int) or assertions <= 0:
        raise ValueError("真实组件 DOM 可访问名称检查的断言数无效")
    if not isinstance(cases, int) or cases <= 0:
        raise ValueError("真实组件 DOM 可访问名称检查的用例数无效")
    return assertions, cases


def _check_documentation(assertions: int, cases: int) -> None:
    docs = _read(DOCS)
    if HEADING not in docs:
        raise ValueError(f"{DOCS} 缺少 check_branch_target_a11y.py 的小节")
    if LINK not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_branch_target_a11y.py 链接")
    section = docs[docs.index(HEADING) + len(HEADING):]
    following = section.find("\n### ")
    if following >= 0:
        section = section[:following]
    summary = f"共 {assertions} 项断言、{cases} 个真实 DOM 用例"
    if summary not in section:
        raise ValueError(f"{DOCS} 需在 check_branch_target_a11y.py 小节说明检查 {summary}")


def check_branch_target_a11y() -> tuple[int, int]:
    assertions, cases = _run_node()
    _check_documentation(assertions, cases)
    return assertions, cases


def main() -> int:
    try:
        assertions, cases = check_branch_target_a11y()
    except (OSError, ValueError) as error:
        print(f"分支目标可访问名称核对失败，{error}", file=sys.stderr)
        return 2
    print(f"分支目标可访问名称一致：{assertions} 项断言、{cases} 个真实 DOM 用例")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
