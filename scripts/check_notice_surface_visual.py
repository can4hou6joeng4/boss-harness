#!/usr/bin/env python3
"""核对模型重试与分支摘要提示的 CPUI scoped surface 与既有行为契约。"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
MODEL_RETRY = "apps/desktop/src/renderer/src/components/ModelRetryNotice.tsx"
BRANCH_SUMMARY = "apps/desktop/src/renderer/src/components/BranchSummaryNotice.tsx"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
STYLE = "apps/desktop/src/renderer/src/styles/notice-surface.css"
LEGACY_STYLE = "apps/desktop/src/renderer/src/styles/replica.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

RETRY_ROOT = ".model-retry-notice.retry-notice-surface"
SUMMARY_ROOT = ".branch-summary-marker.branch-summary-surface"
REDUCED = "@media (prefers-reduced-motion: reduce)"
NARROW = "@media (max-width: 640px)"
ALLOWED_MEDIA = frozenset((NARROW, REDUCED))
ALLOWED_SELECTORS = frozenset((
    RETRY_ROOT,
    RETRY_ROOT + ".recovered",
    RETRY_ROOT + ".failed",
    RETRY_ROOT + ".aborted",
    ".retry-notice-surface .model-retry-icon",
    RETRY_ROOT + ".recovered .model-retry-icon",
    RETRY_ROOT + ".failed .model-retry-icon",
    RETRY_ROOT + ".aborted .model-retry-icon",
    ".retry-notice-surface .model-retry-body",
    ".retry-notice-surface .model-retry-title",
    ".retry-notice-surface .model-retry-countdown",
    ".retry-notice-surface .model-retry-detail",
    ".retry-notice-surface .model-retry-hint",
    ".retry-notice-surface .model-retry-dismiss",
    ".retry-notice-surface .model-retry-dismiss:hover",
    ".retry-notice-surface .model-retry-dismiss:focus-visible",
    ".retry-notice-surface .secondary-button",
    ".retry-notice-surface .secondary-button:hover",
    ".retry-notice-surface .secondary-button:focus-visible",
    ".retry-notice-surface .secondary-button:disabled",
    SUMMARY_ROOT,
    ".branch-summary-surface .branch-summary-icon",
    ".branch-summary-surface .branch-summary-main",
    ".branch-summary-surface .branch-summary-title",
    ".branch-summary-surface .branch-summary-detail",
    ".branch-summary-surface .branch-summary-toggle",
    ".branch-summary-surface .branch-summary-toggle:hover",
    ".branch-summary-surface .branch-summary-toggle:focus-visible",
    ".branch-summary-surface .branch-summary-body",
    ".branch-summary-surface .branch-summary-label",
    ".branch-summary-surface .branch-summary-text",
    ".branch-summary-surface .branch-summary-error",
))
ALLOWED_NON_CPUI_VARS = frozenset(("--radius-sm", "--radius-md", "--radius-lg"))
REQUIRED_TOKENS = (
    "--cpui-background",
    "--cpui-surface",
    "--cpui-foreground",
    "--cpui-muted",
    "--cpui-border",
    "--cpui-accent",
    "--cpui-danger",
    "--cpui-success",
    "--cpui-warning",
    "--cpui-space-1",
    "--cpui-space-2",
    "--cpui-space-3",
    "--cpui-control-height-sm",
    "--cpui-focus-ring-width",
    "--cpui-focus-ring-color",
    "--cpui-focus-ring-offset",
    "--cpui-motion-fast",
    "--cpui-motion-normal",
)
FOCUS_SELECTORS = (
    ".retry-notice-surface .model-retry-dismiss:focus-visible",
    ".retry-notice-surface .secondary-button:focus-visible",
    ".branch-summary-surface .branch-summary-toggle:focus-visible",
)
FORBIDDEN_STYLE = (
    (re.compile(r"!\s*important\b", re.I), "样式使用 !important"),
    (re.compile(r"@import\b", re.I), "样式引入外部资源"),
    (re.compile(r"\burl\s*\(", re.I), "样式引入外部 URL"),
    (re.compile(r"\\"), "样式包含 CSS 转义"),
    (re.compile(r"\b(?:transition|animation)\s*:\s*none\b", re.I), "禁止禁用动效"),
    (
        re.compile(
            r"\b(?:transition|animation)(?:-(?:duration|delay))?\s*:\s*[^;{}]*?"
            r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b",
            re.I,
        ),
        "动效使用零时长",
    ),
)
OLD_VAR = re.compile(r"--(?:bg-|text-|panel-|border-|btn-|accent-)")
VAR_REFERENCE = re.compile(r"var\(\s*(--[A-Za-z0-9_-]+)")
COLOR_FUNCTION = re.compile(r"\b(?:rgba?|hsla?|hwb|lab|lch|oklab|oklch|color)\s*\(", re.I)
HEX_COLOR = re.compile(r"#[0-9a-fA-F]{3,8}\b")
NAMED_COLORS = frozenset("""
aliceblue antiquewhite aqua aquamarine azure beige bisque black blanchedalmond blue
blueviolet brown burlywood cadetblue chartreuse chocolate coral cornflowerblue cornsilk
crimson cyan darkblue darkcyan darkgoldenrod darkgray darkgreen darkgrey darkkhaki
darkmagenta darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen
darkslateblue darkslategray darkslategrey darkturquoise darkviolet deeppink deepskyblue
dimgray dimgrey dodgerblue firebrick floralwhite forestgreen fuchsia gainsboro ghostwhite
gold goldenrod gray green greenyellow grey honeydew hotpink indianred indigo ivory khaki
lavender lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan
lightgoldenrodyellow lightgray lightgreen lightgrey lightpink lightsalmon lightseagreen
lightskyblue lightslategray lightslategrey lightsteelblue lightyellow lime limegreen linen
magenta maroon mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen
mediumslateblue mediumspringgreen mediumturquoise mediumvioletred midnightblue mintcream
mistyrose moccasin navajowhite navy oldlace olive olivedrab orange orangered orchid
palegoldenrod palegreen paleturquoise palevioletred papayawhip peachpuff peru pink plum
powderblue purple rebeccapurple red rosybrown royalblue saddlebrown salmon sandybrown
seagreen seashell sienna silver skyblue slateblue slategray slategrey snow springgreen
steelblue tan teal thistle tomato turquoise violet wheat white whitesmoke yellow
yellowgreen
""".split())
RUNTIME_PATTERNS = (
    (re.compile(r"\bfetch\s*\(|\b(?:XMLHttpRequest|WebSocket|EventSource)\b", re.I), "网络能力"),
    (re.compile(r"ipcRenderer|\bwindow\.boss\b|\bwindow\.require\b|\b(?:ipc|rpc)\.invoke\b", re.I), "IPC/RPC"),
    (re.compile(r"dangerouslySetInnerHTML|innerHTML|outerHTML|insertAdjacentHTML", re.I), "动态 HTML"),
    (re.compile(r"\b(?:eval|Function)\s*\(|\bimport\s*\(", re.I), "动态代码"),
    (re.compile(r"\b(?:localStorage|sessionStorage)\b|\bdocument\.cookie\b", re.I), "持久化或 cookie"),
    (re.compile(r"\b(?:setTimeout|setInterval|queueMicrotask|requestAnimationFrame|requestIdleCallback)\s*\(", re.I), "定时器"),
    (re.compile(r"\bpostMessage\s*\(", re.I), "跨窗口消息"),
)
LEGACY_SELECTOR = re.compile(
    r"\.(?:model-retry-notice|model-retry-icon|model-retry-body|model-retry-title"
    r"|model-retry-countdown|model-retry-detail|model-retry-hint|model-retry-dismiss"
    r"|branch-summary-marker|branch-summary-icon|branch-summary-main|branch-summary-title"
    r"|branch-summary-detail|branch-summary-toggle|branch-summary-body|branch-summary-label"
    r"|branch-summary-text|branch-summary-error|branch-summary-job)\b"
)


def read(relative: str) -> str:
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"无法读取 {relative}") from None


def without_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.S)


def split_selectors(prelude: str) -> tuple[str, ...]:
    result: list[str] = []
    buffer: list[str] = []
    depth = 0
    for char in prelude:
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        if char == "," and depth == 0:
            result.append("".join(buffer).strip())
            buffer = []
        else:
            buffer.append(char)
    result.append("".join(buffer).strip())
    return tuple(result)


def matching_brace(text: str, opening: int, end: int) -> int:
    depth = 1
    quote = ""
    escaped = False
    for index in range(opening + 1, end):
        char = text[index]
        if escaped:
            escaped = False
        elif char == "\\":
            escaped = True
        elif quote:
            if char == quote:
                quote = ""
        elif char in ("'", '"'):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
    return -1


def rules(css: str) -> list[tuple[str | None, tuple[str, ...], str, int]]:
    cleaned = without_comments(css)
    result: list[tuple[str | None, tuple[str, ...], str, int]] = []
    order = 0

    def walk(start: int, end: int, media: str | None) -> None:
        nonlocal order
        cursor = start
        while cursor < end:
            while cursor < end and (cleaned[cursor].isspace() or cleaned[cursor] == ";"):
                cursor += 1
            if cursor >= end:
                return
            opening = cleaned.find("{", cursor, end)
            if opening < 0:
                raise ValueError("样式存在未闭合内容")
            prelude = cleaned[cursor:opening].strip()
            closing = matching_brace(cleaned, opening, end)
            if closing < 0:
                raise ValueError("样式花括号不匹配")
            body = cleaned[opening + 1:closing]
            if prelude.startswith("@"):
                normalized = re.sub(r"\s+", " ", prelude).strip()
                if media is not None:
                    raise ValueError(f"不允许嵌套媒体查询：{prelude}")
                if normalized not in ALLOWED_MEDIA:
                    raise ValueError(f"发现不允许的 at-rule：{prelude}")
                walk(opening + 1, closing, normalized)
            else:
                selectors = split_selectors(prelude)
                if not prelude or any(not selector or selector not in ALLOWED_SELECTORS for selector in selectors):
                    raise ValueError(f"未允许 selector：{prelude}")
                if "{" in body or "}" in body:
                    raise ValueError(f"发现未解析的嵌套样式块：{prelude}")
                result.append((media, selectors, body.strip(), order))
                order += 1
            cursor = closing + 1

    walk(0, len(cleaned), None)
    return result


def declarations(body: str) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []
    for chunk in body.split(";"):
        if ":" not in chunk:
            continue
        name, value = chunk.split(":", 1)
        name = name.strip().lower()
        if name:
            result.append((name, value.strip()))
    return result


def variable_problems(cleaned: str) -> list[str]:
    problems: list[str] = []
    for name in VAR_REFERENCE.findall(cleaned):
        if name.startswith("--cpui-") or name in ALLOWED_NON_CPUI_VARS:
            continue
        if OLD_VAR.match(name):
            problems.append(f"样式残留旧主题变量：{name}")
        else:
            problems.append(f"样式使用未登记变量：{name}")
    return problems


def color_problems(parsed: list[tuple[str | None, tuple[str, ...], str, int]]) -> list[str]:
    problems: list[str] = []
    for _, selectors, body, _ in parsed:
        for name, value in declarations(body):
            if HEX_COLOR.search(value) or COLOR_FUNCTION.search(value):
                problems.append(f"{selectors[0]} 使用了硬编码颜色")
                break
            words = {word.lower() for word in re.findall(r"[A-Za-z-]+", value)}
            if words & NAMED_COLORS:
                problems.append(f"{selectors[0]} 使用了硬编码颜色")
                break
            if name == "content" or re.search(r"\battr\s*\(", value, re.I):
                problems.append(f"{selectors[0]} 使用 content/attr 属性内容")
                break
    return problems


def motion_problems(parsed: list[tuple[str | None, tuple[str, ...], str, int]]) -> list[str]:
    problems: list[str] = []
    base: dict[str, tuple[int, set[str]]] = {}
    overrides: dict[str, list[tuple[int, str]]] = {}
    for media, selectors, body, order in parsed:
        pairs = declarations(body)
        if media is None:
            kinds: set[str] = set()
            for name, value in pairs:
                if name == "transition" or name.startswith("transition-"):
                    kinds.add("transition")
                if name == "animation" or name.startswith("animation-"):
                    kinds.add("animation")
                if name in ("transition", "animation") and re.search(r"\bnone\b", value, re.I):
                    problems.append(f"{selectors[0]} 禁止禁用动效")
                if name.startswith(("transition", "animation")) and re.search(
                    r"(?<![\w.-])(?:0+(?:\.0+)?|\.0+)\s*(?:s|ms)\b", value, re.I
                ):
                    problems.append(f"{selectors[0]} 动效使用零时长")
            if kinds:
                for selector in selectors:
                    previous = base.get(selector)
                    if previous is None:
                        base[selector] = (order, kinds)
                    else:
                        base[selector] = (max(previous[0], order), previous[1] | kinds)
            continue
        if media != REDUCED:
            continue
        if not pairs:
            problems.append("reduced-motion 缺少精确 duration 声明")
            continue
        for name, value in pairs:
            if name not in ("transition-duration", "animation-duration"):
                problems.append(f"reduced-motion 只允许精确 duration 声明：{name}")
                continue
            if value != "0.01ms":
                problems.append(f"reduced-motion 时长必须精确 0.01ms：{name}: {value}")
                continue
            kind = "transition" if name == "transition-duration" else "animation"
            for selector in selectors:
                overrides.setdefault(selector, []).append((order, kind))
    for selector, (base_order, kinds) in base.items():
        entries = overrides.get(selector, [])
        if not entries:
            problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
            continue
        covered = {kind for _, kind in entries}
        for order, _ in entries:
            if order <= base_order:
                problems.append(f"reduced-motion 覆盖必须位于基础动效之后：{selector}")
                break
        missing = kinds - covered
        if missing:
            problems.append(f"reduced-motion 未覆盖基础动效：{selector}")
        if len(entries) != len(covered):
            problems.append(f"reduced-motion 存在重复覆盖：{selector}")
    for selector in overrides:
        if selector not in base:
            problems.append(f"reduced-motion selector 没有对应基础动效：{selector}")
    return problems


def style_problems(css: str) -> list[str]:
    cleaned = without_comments(css)
    problems = [message for pattern, message in FORBIDDEN_STYLE if pattern.search(cleaned)]
    problems += variable_problems(cleaned)
    if re.search(r"::(?:before|after|marker|selection|placeholder)\b", cleaned, re.I):
        problems.append("禁止伪元素")
    try:
        parsed = rules(cleaned)
    except ValueError as error:
        return problems + [str(error)]
    problems += color_problems(parsed)
    problems += motion_problems(parsed)
    return problems


def runtime_problems(source: str) -> list[str]:
    return [category for pattern, category in RUNTIME_PATTERNS if pattern.search(source)]


def structure_checks(
    model: str,
    branch: str,
    conversation: str,
    style: str,
    legacy: str,
) -> tuple[int, list[str]]:
    cleaned = without_comments(style)
    try:
        parsed = rules(cleaned)
    except ValueError as error:
        return 0, [str(error)]
    used = {selector for _, selectors, _, _ in parsed for selector in selectors}
    media = {context for context, _, _, _ in parsed if context is not None}
    checks = (
        (model.count('import "../styles/notice-surface.css";') == 1, "ModelRetryNotice 样式导入必须唯一"),
        (branch.count('import "../styles/notice-surface.css";') == 1, "BranchSummaryNotice 样式导入必须唯一"),
        (model.count("model-retry-notice retry-notice-surface ${status.phase}") == 1, "ModelRetryNotice surface marker 必须唯一"),
        (branch.count('className="branch-summary-marker branch-summary-surface"') == 1, "BranchSummaryMarker surface marker 必须唯一"),
        (branch.count("model-retry-notice branch-summary-job retry-notice-surface") == 1, "BranchSummaryJobNotice surface marker 必须唯一"),
        ("data-retry-phase={status.phase}" in model, "重试阶段 data 标记缺失"),
        (model.count('role="status" aria-live="polite"') == 1, "重试标题必须保留 status polite 播报"),
        (model.count('aria-hidden="true"') == 2, "重试图标与倒计时必须隐藏于无障碍树"),
        ('data-retry-dismiss aria-label="关闭重试提示"' in model, "关闭重试提示按钮 ARIA 契约缺失"),
        ('onDismiss && status.phase !== "waiting"' in model, "等待阶段不得出现关闭按钮"),
        (model.count("<button") == 1, "重试提示不得新增重发或操作按钮"),
        ("useLocalNow(status.phase === \"waiting\", 250)" in model and "retryRemainingSeconds(status, now)" in model, "倒计时只读观测契约缺失"),
        ("模型请求暂时失败，正在自动重试" in model and "模型请求已恢复" in model and "自动重试已停止" in model and "自动重试未能恢复" in model, "重试四态文案契约缺失"),
        ("仅重发本次模型请求，不会重放已执行的工具" in model, "只读重试边界说明缺失"),
        ('data-branch-summary={summary.entryId} role="note"' in branch, "分支摘要条目 role=note 或 data 标记缺失"),
        (branch.count("data-branch-summary-toggle aria-expanded={open} aria-controls={bodyId}") == 1, "分支摘要展开语义契约缺失"),
        (branch.count("id={bodyId} data-branch-summary-body") == 1, "分支摘要正文关联契约缺失"),
        ("readBranchSummary(threadId, summary.entryId)" in branch, "分支摘要按需读取回调缺失"),
        ('response.entryId !== summary.entryId || typeof response.summary !== "string"' in branch, "摘要响应归属校验缺失"),
        ("const BRANCH_SUMMARY_ERROR_LIMIT = 300;" in branch and "sliceCodePoints(value.message, BRANCH_SUMMARY_ERROR_LIMIT)" in branch, "摘要错误脱敏上限契约缺失"),
        ('role="status">正在读取正文' in branch and 'role="alert">读取失败' in branch, "摘要正文读取状态播报缺失"),
        (branch.count('role="alert"') == 2, "分支摘要失败播报契约改变"),
        (branch.count('aria-hidden="true"') == 2, "分支摘要装饰图标必须隐藏于无障碍树"),
        (branch.count("<button") == 3, "分支摘要提示按钮集合改变"),
        (branch.count('data-branch-summary-job={job.status}') == 1, "摘要任务状态标记缺失"),
        (branch.count("data-branch-summary-cancel ref={cancelButtonRef} disabled={cancelInFlight}") == 1, "取消摘要回执 ref 契约缺失"),
        (branch.count('data-branch-summary-dismiss ref={dismissButtonRef} aria-label="关闭摘要提示"') == 1, "关闭摘要提示按钮 ARIA 契约缺失"),
        ("Object.prototype.hasOwnProperty.call(FAILURES, job.code)" in branch, "摘要失败码自有键校验缺失"),
        (branch.count('role="status" aria-live="polite"') == 1, "摘要任务标题必须保留 status polite 播报"),
        ('cancelInFlight ? "正在取消…" : "取消摘要"' in branch, "取消摘要忙碌文案缺失"),
        ("<ModelRetryNotice status={currentModelRetry}" in conversation, "会话区 ModelRetryNotice 接线缺失"),
        ("<BranchSummaryMarker key={summary.entryId}" in conversation, "会话区 BranchSummaryMarker 接线缺失"),
        ("<BranchSummaryJobNotice job={sessionBranches.job} cancelInFlight={sessionBranches.cancelInFlight}" in conversation, "会话区 BranchSummaryJobNotice 接线缺失"),
        ("cancelButtonRef={branchSummaryCancelButton} dismissButtonRef={branchSummaryDismissButton}" in conversation, "会话区摘要焦点回执 ref 接线缺失"),
        (not LEGACY_SELECTOR.search(legacy), "replica.css 仍残留旧提示条样式"),
        (ALLOWED_SELECTORS <= used, "notice-surface.css 存在未出现的登记 selector 或遗漏样式"),
        (len(parsed) >= 32, "notice-surface.css 规则不完整"),
        (NARROW in media, "缺少 640px 窄窗规则"),
        (REDUCED in media, "缺少 reduced-motion 规则"),
        (all(selector in used for selector in FOCUS_SELECTORS), "可聚焦控件缺少 focus-visible 焦点环"),
        (all(token in style for token in REQUIRED_TOKENS), "CPUI token 不完整"),
    )
    problems = [message for condition, message in checks if not condition]
    return len(checks), problems


def expect(condition: bool, message: str) -> int:
    if not condition:
        raise ValueError(message)
    return 1


def assert_rejected(
    css: str,
    mutation: str,
    expected: str,
    label: str,
) -> int:
    problems = style_problems(css + "\n" + mutation)
    if not any(expected in problem for problem in problems):
        raise ValueError(f"样式变异未拒绝：{label}；诊断={problems}")
    return 1


def check_behavior(
    model: str,
    branch: str,
    conversation: str,
    style: str,
    legacy: str,
) -> int:
    passed = 0
    passed += expect(not style_problems(style), "样式存在禁止内容或作用域问题："
                     + "；".join(style_problems(style)))
    passed += expect(not runtime_problems(model), "ModelRetryNotice 新增危险 runtime："
                     + ",".join(runtime_problems(model)))
    passed += expect(not runtime_problems(branch), "BranchSummaryNotice 新增危险 runtime："
                     + ",".join(runtime_problems(branch)))

    mutations = (
        ("body { color: var(--cpui-muted); }", "未允许 selector", "未作用域 selector"),
        (".retry-notice-surface .model-retry-title, body { color: var(--cpui-muted); }", "未允许 selector", "逗号越界 selector"),
        (".retry-notice-surface-evil { color: var(--cpui-muted); }", "未允许 selector", "前缀绕过 selector"),
        (".retry-notice-surface * { color: var(--cpui-muted); }", "未允许 selector", "通配后代 selector"),
        (".retry-notice-surface .model-retry-title { color: #000; }", "硬编码颜色", "hex 颜色"),
        (".retry-notice-surface .model-retry-title { color: rgb(0, 0, 0); }", "硬编码颜色", "rgb 颜色"),
        (".retry-notice-surface .model-retry-title { color: rebeccapurple; }", "硬编码颜色", "命名颜色"),
        (".retry-notice-surface .model-retry-title { color: var(--text-main); }", "旧主题变量", "旧主题变量"),
        (".retry-notice-surface .model-retry-title { color: var(--legacy-surface); }", "未登记变量", "未登记变量"),
        (".retry-notice-surface .model-retry-title { color: var(--cpui-muted) !important; }", "!important", "!important"),
        (".retry-notice-surface .model-retry-title { background: url(https://example.invalid/x); }", "外部 URL", "外部 URL"),
        ("@import url(https://example.invalid/a.css);", "外部资源", "@import"),
        (".retry-notice-surface .model-retry-title { color: \\72 ed; }", "CSS 转义", "CSS 转义"),
        (".retry-notice-surface .model-retry-title { content: attr(data-secret); }", "content/attr", "content/attr"),
        (".retry-notice-surface::before { color: var(--cpui-muted); }", "未允许 selector", "伪元素"),
        ("@media (max-width: 700px) { .retry-notice-surface .model-retry-title { color: var(--cpui-muted); } }", "不允许的 at-rule", "未登记窄窗宽度"),
        ("@media (orientation: portrait) { .retry-notice-surface .model-retry-title { color: var(--cpui-muted); } }", "不允许的 at-rule", "任意媒体条件"),
        ("@media (max-width: 640px) { @media (prefers-reduced-motion: reduce) { .retry-notice-surface .model-retry-title { transition-duration: 0.01ms; } } }", "嵌套媒体查询", "嵌套媒体查询"),
        (".retry-notice-surface .model-retry-title { transition: none; }", "禁止禁用动效", "transition none"),
        (".retry-notice-surface .model-retry-title { transition: color 0s; }", "零时长", "零时长动效"),
        (".retry-notice-surface .model-retry-title { animation: fade 1s; }", "未覆盖基础动效", "基础动效缺少 reduced-motion 覆盖"),
    )
    for mutation, expected, label in mutations:
        passed += assert_rejected(style, mutation, expected, label)

    reduced_order_mutation = (
        "\n.retry-notice-surface .model-retry-dismiss { transition: color var(--cpui-motion-fast); }"
    )
    passed += assert_rejected(style, reduced_order_mutation, "覆盖必须位于基础动效之后", "reduced-motion 顺序错误")
    passed += assert_rejected(
        style,
        "\n@media (prefers-reduced-motion: reduce) { .retry-notice-surface .model-retry-title { transition-duration: 0.01s; } }",
        "0.01ms",
        "reduced-motion 错误时长",
    )
    passed += assert_rejected(
        style,
        "\n@media (prefers-reduced-motion: reduce) { .retry-notice-surface .model-retry-title { color: var(--cpui-muted); } }",
        "reduced-motion 只允许",
        "reduced-motion 非 duration 属性",
    )

    runtime_mutations = (
        'fetch("https://example.invalid")',
        'window.boss.request("x")',
        'new WebSocket("wss://example.invalid")',
        'localStorage.setItem("x", "y")',
        'setTimeout(() => {}, 1)',
        "document.cookie",
        "element.innerHTML = value",
        'eval("x")',
        'postMessage("x", "*")',
    )
    for mutation in runtime_mutations:
        passed += expect(runtime_problems(branch + "\n" + mutation), "runtime mutation 未拒绝：" + mutation)
        passed += expect(runtime_problems(model + "\n" + mutation), "ModelRetry runtime mutation 未拒绝：" + mutation)

    baseline_count, baseline_problems = structure_checks(model, branch, conversation, style, legacy)
    passed += expect(not baseline_problems, "结构基线异常：" + "；".join(baseline_problems))
    component_mutations = (
        ("model", model.replace("model-retry-notice retry-notice-surface ${status.phase}", "model-retry-notice ${status.phase}", 1), "ModelRetryNotice surface marker 必须唯一"),
        ("model", model.replace('data-retry-dismiss aria-label="关闭重试提示"', 'data-retry-dismiss aria-label="关闭提示"', 1), "关闭重试提示按钮 ARIA 契约缺失"),
        ("model", model.replace('onDismiss && status.phase !== "waiting"', 'onDismiss', 1), "等待阶段不得出现关闭按钮"),
        (
            "model",
            model.replace(
                'onDismiss && status.phase !== "waiting" && <button',
                '<button type="button" />{onDismiss && status.phase !== "waiting" && <button',
                1,
            ),
            "重试提示不得新增重发或操作按钮",
        ),
        ("branch", branch.replace('data-branch-summary={summary.entryId} role="note"', "data-branch-summary={summary.entryId}", 1), "role=note"),
        ("branch", branch.replace("aria-expanded={open} ", "", 1), "分支摘要展开语义契约缺失"),
        ("branch", branch.replace("const BRANCH_SUMMARY_ERROR_LIMIT = 300;", "const BRANCH_SUMMARY_ERROR_LIMIT = 500;", 1), "摘要错误脱敏上限契约缺失"),
        ("branch", branch.replace("data-branch-summary-cancel ref={cancelButtonRef}", "data-branch-summary-cancel ref={cancelButtonRef}-", 1), "取消摘要回执 ref 契约缺失"),
        ("branch", branch.replace("data-branch-summary-dismiss ref={dismissButtonRef} aria-label=\"关闭摘要提示\"", "data-branch-summary-dismiss ref={dismissButtonRef}", 1), "关闭摘要提示按钮 ARIA 契约缺失"),
        ("conversation", conversation.replace("cancelButtonRef={branchSummaryCancelButton} dismissButtonRef={branchSummaryDismissButton}", "", 1), "会话区摘要焦点回执 ref 接线缺失"),
        ("legacy", legacy + "\n.model-retry-notice { color: #fff; }", "replica.css 仍残留旧提示条样式"),
    )
    for kind, mutated, expected in component_mutations:
        if kind == "model":
            _, problems = structure_checks(mutated, branch, conversation, style, legacy)
        elif kind == "branch":
            _, problems = structure_checks(model, mutated, conversation, style, legacy)
        elif kind == "conversation":
            _, problems = structure_checks(model, branch, mutated, style, legacy)
        else:
            _, problems = structure_checks(model, branch, conversation, style, mutated)
        passed += expect(any(expected in problem for problem in problems), "结构变异未拒绝：" + expected)

    if baseline_count <= 0:
        raise ValueError("结构检查基线缺失")
    return passed


def check_documentation(docs: str, structure: int, behavior: int) -> int:
    if "`check_notice_surface_visual.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_notice_surface_visual.py")
    if "(#check_notice_surface_visualpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_notice_surface_visual.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_notice_surface_visual.py 检查 {summary}")
    return 1


def main() -> int:
    try:
        model = read(MODEL_RETRY)
        branch = read(BRANCH_SUMMARY)
        conversation = read(CONVERSATION)
        style = read(STYLE)
        legacy = read(LEGACY_STYLE)
        docs = read(DOCS)
        structure, problems = structure_checks(model, branch, conversation, style, legacy)
        if problems:
            raise ValueError("结构契约失败：" + "；".join(problems))
        behavior = check_behavior(model, branch, conversation, style, legacy)
        check_documentation(docs, structure, behavior)
    except (OSError, ValueError) as error:
        print(f"Notice surface visual 检查失败：{error}", file=sys.stderr)
        return 1
    print(f"Notice surface visual: {structure} structural checks, {behavior} behavior checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
