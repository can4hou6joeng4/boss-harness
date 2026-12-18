#!/usr/bin/env python3
"""核对上游 CLI 浏览器来源覆盖边界，成功时输出核对项数量。

除源码与桌面片段扫描外，脚本直接调用 `resolve_browser_source_override`，
核对环境读取、去空白与大小写归一、空值与空串回落、显式 `inherit` 不覆盖、
显式值优先于环境、白名单校验与错误文案；并断言传给上游的集合恰好四个，
`inherit` 只作为本地别名存在，不会进入 argv。
"""

from __future__ import annotations

import ast
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
TOOLS = "harness/src/boss_harness/tools/boss_cli.py"
STARTUP = "harness/src/boss_harness/startup_check.py"
APPLICATION = "harness/src/boss_harness/application.py"
CONNECTIONS = "harness/src/boss_harness/connections.py"
REPORT = "apps/desktop/src/renderer/src/data/connectionReport.ts"
SETTINGS = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
TECHNICAL_REFERENCE = "docs/TECHNICAL_REFERENCE.md"

sys.path.insert(0, str(ROOT / "harness/src"))
from boss_harness.startup_check import _browser_check  # noqa: E402
from boss_harness.tools.boss_cli import (  # noqa: E402
    BROWSER_SOURCE_CHOICES,
    BROWSER_SOURCE_ENV,
    BROWSER_SOURCE_INHERIT,
    BROWSER_SOURCE_VALUES,
    resolve_browser_source_override,
)

VALUES = frozenset({"auto", "existing-browser", "stored-cookie", "httpx-only"})
CHOICES = VALUES | {"inherit"}
ENV = "BOSS_HARNESS_BROWSER_SOURCE"
TOOLS_FRAGMENTS = (
    f'BROWSER_SOURCE_ENV = "{ENV}"',
    'BROWSER_SOURCE_VALUES = frozenset({"auto", "existing-browser", "stored-cookie", "httpx-only"})',
    'BROWSER_SOURCE_INHERIT = "inherit"',
    "BROWSER_SOURCE_CHOICES = BROWSER_SOURCE_VALUES | {BROWSER_SOURCE_INHERIT}",
    "def resolve_browser_source_override(value: str | None = None) -> str | None:",
    "value = os.environ.get(BROWSER_SOURCE_ENV)",
    "normalized = value.strip().lower()",
    'if normalized in {"", BROWSER_SOURCE_INHERIT}:',
    "if normalized not in BROWSER_SOURCE_VALUES:",
    'choices = ", ".join(sorted(BROWSER_SOURCE_CHOICES))',
    "raise ValueError(f\"{BROWSER_SOURCE_ENV} 必须是以下值之一：{choices}\")",
    "self.browser_source = resolve_browser_source_override()",
    'self.browser_source_policy = self.browser_source or "inherit"',
    "if self.browser_source is not None:",
    'argv += ["--browser-source", self.browser_source]',
    "shell=False",
)
STARTUP_FRAGMENTS = (
    '"browserSource", "error", "BROWSER_SOURCE_INVALID"',
    "BROWSER_SOURCE_VALID",
    "将 BOSS_HARNESS_BROWSER_SOURCE 设为 inherit、auto、existing-browser、stored-cookie、httpx-only，或取消设置；",
    ENV,
)
APPLICATION_FRAGMENTS = (
    "browser_source_policy=getattr(self.tools, \"browser_source_policy\", None),",
    '"connection/check": lambda p: self.connections.start(_text(p, "target")),',
)
CONNECTIONS_FRAGMENTS = (
    "browser_source_policy: str | None = None,",
    'self.report["cli"]["browserSourcePolicy"] = browser_source_policy',
    'self.report["platform"]["browserSourcePolicy"] = browser_source_policy',
)
DESKTOP_FRAGMENTS = (
    'new Set(["inherit", "auto", "existing-browser", "stored-cookie", "httpx-only"])',
    "browserSourcePolicy",
    "BROWSER_SOURCE_LABELS",
    "招聘 CLI 浏览器来源",
)
SETTINGS_FRAGMENTS = (
    '"httpx-only": "httpx-only（不打开浏览器，只读走 httpx）"',
)


def _read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def _function(source: str, name: str) -> str:
    try:
        tree = ast.parse(source)
    except SyntaxError:
        raise ValueError(f"无法解析 {TOOLS}") from None
    for node in ast.walk(tree):
        if isinstance(node, ast.FunctionDef) and node.name == name:
            segment = ast.get_source_segment(source, node)
            if segment is not None:
                return segment
    raise ValueError(f"{TOOLS} 缺少 {name}")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(
            f"浏览器来源行为变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_error(call, message: str, label: str) -> int:
    try:
        call()
    except ValueError as error:
        if str(error) != message:
            raise ValueError(
                f"浏览器来源行为变化 {label}：期望 {message!r}，实际 {str(error)!r}"
            ) from None
        return 1
    raise ValueError(f"浏览器来源行为变化 {label}：期望 ValueError")


def _with_env(value: str | None, call):
    original = os.environ.get(BROWSER_SOURCE_ENV)
    if value is None:
        os.environ.pop(BROWSER_SOURCE_ENV, None)
    else:
        os.environ[BROWSER_SOURCE_ENV] = value
    try:
        return call()
    finally:
        if original is None:
            os.environ.pop(BROWSER_SOURCE_ENV, None)
        else:
            os.environ[BROWSER_SOURCE_ENV] = original


def _behavior_checks() -> int:
    choices = ", ".join(sorted(BROWSER_SOURCE_CHOICES))
    message = f"{BROWSER_SOURCE_ENV} 必须是以下值之一：{choices}"
    checked = _expect_value(
        _with_env(None, resolve_browser_source_override), None, "未设置")
    checked += _expect_value(resolve_browser_source_override(""), None, "空字符串")
    checked += _expect_value(resolve_browser_source_override("   "), None, "纯空白")
    checked += _expect_value(
        resolve_browser_source_override("inherit"), None, "显式 inherit")
    checked += _expect_value(
        resolve_browser_source_override(" InHerit "), None, "inherit 大小写与空白")
    checked += _expect_value(
        _with_env("inherit", resolve_browser_source_override), None, "环境 inherit")
    checked += _expect_value(
        _with_env("auto", lambda: resolve_browser_source_override("inherit")), None,
        "显式 inherit 覆盖环境")
    checked += _expect_value(resolve_browser_source_override("auto"), "auto", "auto")
    checked += _expect_value(resolve_browser_source_override("AUTO"), "auto", "大写")
    checked += _expect_value(
        resolve_browser_source_override(" Existing-Browser "), "existing-browser",
        "空白与大小写")
    checked += _expect_value(
        resolve_browser_source_override("stored-cookie"), "stored-cookie",
        "stored-cookie")
    checked += _expect_value(
        resolve_browser_source_override(" HTTPX-ONLY "), "httpx-only",
        "httpx-only 大小写与空白")
    checked += _expect_value(
        _with_env("httpx-only", resolve_browser_source_override),
        "httpx-only", "环境 httpx-only")
    checked += _expect_value(
        _with_env("existing-browser", resolve_browser_source_override),
        "existing-browser", "环境变量")
    checked += _expect_value(
        _with_env("existing-browser", lambda: resolve_browser_source_override("auto")),
        "auto", "显式优先")
    checked += _expect_value(
        _with_env("   ", resolve_browser_source_override), None, "环境空白")
    checked += _expect_value(
        _with_env(" \tauto\n", resolve_browser_source_override), "auto",
        "环境去空白")
    checked += _expect_error(
        lambda: resolve_browser_source_override("other"), message, "显式非法")
    checked += _expect_error(
        lambda: _with_env("other", resolve_browser_source_override), message,
        "环境非法")

    def unchanged() -> bool:
        before = os.environ.get(BROWSER_SOURCE_ENV)
        resolve_browser_source_override("auto")
        return os.environ.get(BROWSER_SOURCE_ENV) == before

    checked += _expect_value(_with_env(None, unchanged), True, "不写回环境")
    checked += _expect_value(
        _with_env(None, lambda: resolve_browser_source_override(" AUTO ")), "auto",
        "显式去空白")
    checked += _expect_value(
        resolve_browser_source_override("Stored-Cookie"), "stored-cookie",
        "部分大小写")
    checked += _expect_value(
        _with_env("", resolve_browser_source_override), None, "环境空串")
    checked += _expect_value(
        _with_env("AUTO", resolve_browser_source_override), "auto", "环境大写归一")
    checked += _expect_error(
        lambda: _with_env("auto", lambda: resolve_browser_source_override("other")),
        message, "显式非法优先于环境")
    checked += _expect_value(
        set(BROWSER_SOURCE_VALUES), {"auto", "existing-browser", "stored-cookie", "httpx-only"},
        "上游允许值集合")
    checked += _expect_value(
        BROWSER_SOURCE_INHERIT, "inherit", "inherit 常量")
    checked += _expect_value(
        set(BROWSER_SOURCE_CHOICES), set(VALUES) | {"inherit"}, "完整可选值集合")
    checked += _expect_value(
        BROWSER_SOURCE_INHERIT in BROWSER_SOURCE_VALUES, False,
        "inherit 不得进入上游集合")
    return checked


def _documentation_check(scenarios: int, startup_scenarios: int) -> None:
    """技术参考登记的浏览器来源行为场景数必须与实际执行数一致。"""
    text = _read(TECHNICAL_REFERENCE)
    fragments = (
        f"`resolve_browser_source_override`（{scenarios} 项）",
        f"`startup_check._browser_check()`（{startup_scenarios} 项）",
        "启动提示必须列出 `BROWSER_SOURCE_CHOICES` 的全部取值",
        "四种合法值",
        "上游允许值集合恰好四个",
    )
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError("技术参考与浏览器来源检查不一致：" + "、".join(missing))


def _startup_behavior_checks() -> int:
    valid = _with_env("httpx-only", _browser_check)
    checked = _expect_value(
        (valid.get("name"), valid.get("status"), valid.get("code")),
        ("browserSource", "ok", "BROWSER_SOURCE_VALID"),
        "启动自检接受 httpx-only",
    )
    invalid = _with_env("other", _browser_check)
    checked += _expect_value(
        (invalid.get("name"), invalid.get("status"), invalid.get("code"),
         "httpx-only" in invalid.get("hint", "")),
        ("browserSource", "error", "BROWSER_SOURCE_INVALID", True),
        "启动自检拒绝非法来源",
    )
    return checked


def check_browser_source() -> tuple[int, int]:
    tools = _read(TOOLS)
    checked = _expect(TOOLS_FRAGMENTS, tools, "boss_cli.py")
    resolver = _function(tools, "resolve_browser_source_override")
    # The policy must be a strict allowlist; no shell/exec construction and no implicit fallback.
    if "subprocess" in resolver or "Popen" in resolver:
        raise ValueError("浏览器来源解析不得启动子进程")
    if "strip().lower()" not in resolver:
        raise ValueError("浏览器来源必须先规范化再校验")
    checked += 2
    try:
        source = _read(TOOLS)
        tree = ast.parse(source)
    except SyntaxError:
        raise ValueError(f"无法解析 {TOOLS}") from None
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Set):
            for element in node.elts:
                if isinstance(element, ast.Constant) and isinstance(element.value, str):
                    found.add(element.value)
    if not VALUES <= found:
        raise ValueError("浏览器来源允许值与文档不一致：" + "、".join(sorted(VALUES - found)))
    checked += 1

    startup = _read(STARTUP)
    checked += _expect(STARTUP_FRAGMENTS, startup, "startup_check.py")
    if "inherit 表示不覆盖上游配置" not in startup:
        raise ValueError("启动自检提示缺少 inherit 不覆盖说明")
    checked += 1
    checked += _expect(APPLICATION_FRAGMENTS, _read(APPLICATION), "application.py")
    checked += _expect(CONNECTIONS_FRAGMENTS, _read(CONNECTIONS), "connections.py")
    checked += _expect(DESKTOP_FRAGMENTS, _read(REPORT) + _read(SETTINGS), "桌面连接报告")
    checked += _expect(SETTINGS_FRAGMENTS, _read(SETTINGS), "桌面连接设置")
    behaviors = _behavior_checks()
    startup_behaviors = _startup_behavior_checks()
    _documentation_check(behaviors, startup_behaviors)
    return 1, checked + behaviors + startup_behaviors


def main() -> int:
    try:
        resolver, guards = check_browser_source()
    except ValueError as error:
        print(f"浏览器来源边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"浏览器来源边界一致：{resolver} 个解析器、{guards} 项上游参数、展示防护与行为对照")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
