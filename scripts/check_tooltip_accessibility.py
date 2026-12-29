#!/usr/bin/env python3
"""核对 Tooltip 描述关联、共享图标隐藏与纯图标按钮名称。

`Tooltip` 用 `useId` 生成稳定描述 id，克隆实际触发控件并把描述 id 合并进已有的
`aria-describedby`，描述以常驻视觉隐藏的 `role="tooltip"` 节点提供，视觉浮层标记
`aria-hidden="true"`，避免 400ms 延迟挂载前缺少关联，也避免提示出现后重复播报。
`Icons.tsx` 的 44 个导出图标默认 `aria-hidden="true"` 且位于 `{...props}` 之前，
允许调用方显式覆盖；`ConversationArea.tsx` 与 `MessageActionToolbar.tsx` 的 11 个纯图标操作按钮显式提供
`aria-label`。结构侧核对关键源码约束与按钮标签；行为侧用 Node 24 直接加载从真实
`Tooltip.tsx` 提取的纯函数，模拟图标属性展开顺序并核对按钮扫描器的正反样例。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TOOLTIP = "apps/desktop/src/renderer/src/components/Tooltip.tsx"
ICONS = "apps/desktop/src/renderer/src/components/Icons.tsx"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
TOOLBAR = "apps/desktop/src/renderer/src/components/MessageActionToolbar.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

ICON_COUNT = 44
ICON_BUTTON_COUNT = 11
ICON_BUTTON_CLASS = re.compile(r"user-msg-action-btn|msg-action-btn|scroll-to-bottom-btn")
DEAD_ICON_EXPORTS = ("IconPlay", "IconPause")
DEAD_ICON_EXPORT_PATTERN = re.compile(
    r"(?m)^export const (IconPlay|IconPause)\s*:"
)

TOOLTIP_FRAGMENTS = (
    'import React, { cloneElement, isValidElement, useEffect, useId, useLayoutEffect, useRef, useState } from "react";',
    "const descriptionId = useId();",
    "export function tooltipDescribedBy(",
    'return [existing, descriptionId].filter(Boolean).join(" ") || undefined;',
    "const describedChild = isValidElement(children)",
    '? (children as React.ReactElement<{ "aria-describedby"?: string }>)',
    "const trigger = describedChild",
    "? cloneElement(describedChild, {",
    '"aria-describedby": tooltipDescribedBy(',
    'describedChild.props["aria-describedby"],',
    "content ? descriptionId : undefined,",
    '<span id={descriptionId} className="visually-hidden" role="tooltip">',
    'className="ui-tooltip tooltip-surface"',
    "Math.max(0, delay)",
    'window.addEventListener("scroll", hide, true)',
    "tooltipShift(tooltipBox(nextAnchor, size, position),",
    "transform: TRANSFORMS[position],",
)

CONVERSATION_FRAGMENTS = (
    'aria-label="编辑消息"',
    'aria-label="从此节点回溯 (Rewind)"',
    'aria-label="复制"',
    'aria-label="引用"',
    "aria-label={retryTitle}",
    'aria-label={unseenBelow > 0 ? `回到底部（${unseenBelowLabel} 条新消息）` : "回到底部"}',
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const {
  tooltipAnchor, tooltipBox, tooltipShift, tooltipDescribedBy,
} = await import(pathToFileURL(process.argv[1]).href);

const rect = { left: 100, right: 140, top: 20, bottom: 44, width: 40, height: 24 };
const describedBy = [
  tooltipDescribedBy(undefined, "r1"),
  tooltipDescribedBy("hint-1", "r1"),
  tooltipDescribedBy("hint-1", undefined),
  tooltipDescribedBy(undefined, undefined) ?? null,
  tooltipDescribedBy("", "r1"),
  tooltipDescribedBy("a b", "r1"),
];
const anchors = ["top", "bottom", "left", "right"].map(position => tooltipAnchor(rect, position));
const boxes = ["top", "bottom", "left", "right"].map(position =>
  tooltipBox({ x: 120, y: 12 }, { width: 80, height: 20 }, position));
const shifts = [
  tooltipShift({ left: -10, top: -20, width: 100, height: 40 }, { width: 300, height: 200 }),
  tooltipShift({ left: 50, top: 50, width: 100, height: 40 }, { width: 300, height: 200 }),
  tooltipShift({ left: 260, top: 180, width: 100, height: 40 }, { width: 300, height: 200 }),
  tooltipShift({ left: 0, top: 0, width: 400, height: 60 }, { width: 300, height: 200 }),
];
process.stdout.write(JSON.stringify({ describedBy, anchors, boxes, shifts }));
"""

EXPECTED_DESCRIBED = ("r1", "hint-1 r1", "hint-1", None, "r1", "a b r1")
EXPECTED_ANCHORS = (
    {"x": 120, "y": 12},
    {"x": 120, "y": 52},
    {"x": 92, "y": 32},
    {"x": 148, "y": 32},
)
EXPECTED_BOXES = (
    {"left": 80, "top": -8, "width": 80, "height": 20},
    {"left": 80, "top": 12, "width": 80, "height": 20},
    {"left": 40, "top": 2, "width": 80, "height": 20},
    {"left": 120, "top": 2, "width": 80, "height": 20},
)
EXPECTED_SHIFTS = (
    {"x": 18, "y": 28},
    {"x": 0, "y": 0},
    {"x": -68, "y": -28},
    {"x": 8, "y": 8},
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _matching_brace(text: str, start: int) -> int:
    depth = 0
    quote: str | None = None
    index = start
    while index < len(text):
        char = text[index]
        if quote is not None:
            if char == "\\":
                index += 2
                continue
            if char == quote:
                quote = None
        elif char in "\"'`":
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return index
        index += 1
    raise ValueError("未闭合的 JSX 花括号表达式")


def _opening_tags(source: str, name: str) -> list[tuple[int, str]]:
    """提取 JSX 起始标签原文与行号；跳过引号、模板字符串与花括号表达式中的 `>`。"""
    tags: list[tuple[int, str]] = []
    pattern = re.compile(rf"<{name}\b")
    index = 0
    while True:
        match = pattern.search(source, index)
        if match is None:
            return tags
        cursor = match.end()
        depth = 0
        quote: str | None = None
        while cursor < len(source):
            char = source[cursor]
            if quote is not None:
                if char == "\\":
                    cursor += 2
                    continue
                if char == quote:
                    quote = None
            elif char in "\"'`":
                quote = char
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
            elif char == ">" and depth == 0:
                break
            cursor += 1
        if cursor >= len(source):
            raise ValueError(f"未闭合的 <{name}> 起始标签")
        line = source.count("\n", 0, match.start()) + 1
        tags.append((line, source[match.start():cursor + 1]))
        index = cursor + 1


def _jsx_attributes(tag: str) -> list[tuple[str, str | None]]:
    """解析 JSX 起始标签内的属性名与原始值；展开属性返回 `...props` 名称。"""
    index = 1
    while index < len(tag) and (tag[index].isalnum() or tag[index] in "._-"):
        index += 1
    attributes: list[tuple[str, str | None]] = []
    while index < len(tag):
        while index < len(tag) and tag[index].isspace():
            index += 1
        if index >= len(tag) or tag[index] in "/>":
            break
        if tag[index] == "{":
            end = _matching_brace(tag, index)
            attributes.append((tag[index + 1:end].strip(), None))
            index = end + 1
            continue
        start = index
        while index < len(tag) and (tag[index].isalnum() or tag[index] in "_:-"):
            index += 1
        name = tag[start:index]
        if not name:
            index += 1
            continue
        while index < len(tag) and tag[index].isspace():
            index += 1
        if index < len(tag) and tag[index] == "=":
            index += 1
            while index < len(tag) and tag[index].isspace():
                index += 1
            if index < len(tag) and tag[index] in "\"'":
                quote = tag[index]
                value_start = index + 1
                index += 1
                while index < len(tag) and tag[index] != quote:
                    index += 1
                value = tag[value_start:index]
                index += 1
            elif index < len(tag) and tag[index] == "{":
                end = _matching_brace(tag, index)
                value = tag[index:end + 1]
                index = end + 1
            else:
                value = ""
        else:
            value = "true"
        attributes.append((name, value))
    return attributes


def _icon_tags() -> list[tuple[str, str]]:
    source = _read(ICONS)
    blocks = re.split(r"(?m)(?=^export const Icon[A-Za-z0-9]+:)", source)[1:]
    icons: list[tuple[str, str]] = []
    for block in blocks:
        match = re.match(r"^export const (Icon[A-Za-z0-9]+):", block)
        if match is None:
            raise ValueError(f"{ICONS} 存在无法识别的图标导出块")
        tags = _opening_tags(block, "svg")
        if len(tags) != 1:
            raise ValueError(f"{match.group(1)} 应包含 1 个 <svg>，实际 {len(tags)}")
        icons.append((match.group(1), tags[0][1]))
    return icons


def _dead_icon_export_errors(source: str) -> list[str]:
    matches = {match.group(1) for match in DEAD_ICON_EXPORT_PATTERN.finditer(source)}
    return [
        name
        for name in DEAD_ICON_EXPORTS
        if name in matches
    ]


def _icon_button_report(source: str) -> tuple[list[int], list[int]]:
    targets: list[int] = []
    missing: list[int] = []
    for line, tag in _opening_tags(source, "button"):
        attributes = _jsx_attributes(tag)
        class_value = next((value for name, value in attributes if name == "className"), None)
        if class_value is None or ICON_BUTTON_CLASS.search(class_value) is None:
            continue
        targets.append(line)
        if not any(name in {"aria-label", "aria-labelledby"} for name, _ in attributes):
            missing.append(line)
    return targets, missing


def _simulate_icon_attributes(tag: str, props: dict[str, str]) -> dict[str, str]:
    result: dict[str, str] = {}
    for name, value in _jsx_attributes(tag):
        if name == "...props":
            result.update(props)
        elif name.startswith("..."):
            raise ValueError(f"无法模拟未知展开属性：{name}")
        else:
            result[name] = value if value is not None else "true"
    return result


def _tooltip_pure_source(source: str) -> str:
    start = source.find("const GAP")
    end = source.find("export const Tooltip")
    if start < 0 or end < 0 or end <= start:
        raise ValueError(f"{TOOLTIP} 无法定位 GAP 至 Tooltip 组件之间的纯函数区")
    return source[start:end]


def _check_tooltip_structures() -> int:
    tooltip = _read(TOOLTIP)
    checked = _expect(TOOLTIP_FRAGMENTS, tooltip, TOOLTIP)
    if tooltip.count('role="tooltip"') != 1:
        raise ValueError(f'{TOOLTIP} 只能有一个 role="tooltip"（常驻视觉隐藏描述节点）')
    checked += 1
    overlays = [tag for _, tag in _opening_tags(tooltip, "div") if 'className="ui-tooltip tooltip-surface"' in tag]
    if len(overlays) != 1 or 'aria-hidden="true"' not in overlays[0] or "role=" in overlays[0]:
        raise ValueError(f"{TOOLTIP} 的视觉浮层必须标记 aria-hidden 且不再声明 role")
    checked += 1
    if re.search(
        r'\{content && \(\s*<span id=\{descriptionId\} className="visually-hidden" role="tooltip">\s*'
        r"\{content\}\s*</span>\s*\)\}",
        tooltip,
    ) is None:
        raise ValueError(f"{TOOLTIP} 的描述节点必须仅在 content 非空时渲染")
    checked += 1
    wrappers = [tag for _, tag in _opening_tags(tooltip, "div") if "ref={triggerRef}" in tag]
    if len(wrappers) != 1 or "aria-describedby" in wrappers[0]:
        raise ValueError(f"{TOOLTIP} 的 aria-describedby 只能加在触发控件上，不得挂在外层容器")
    checked += 1
    start = tooltip.find("const describedChild = isValidElement(children)")
    end = tooltip.find(": children;", start)
    if start < 0 or end < 0:
        raise ValueError(f"{TOOLTIP} 缺少触发控件克隆段")
    if "aria-label" in tooltip[start:end] or "aria-labelledby" in tooltip[start:end]:
        raise ValueError(f"{TOOLTIP} 的克隆不得改写 aria-label / aria-labelledby（避免影响 accessible name）")
    checked += 1
    return checked


def _check_icon_structures() -> int:
    source = _read(ICONS)
    dead_exports = _dead_icon_export_errors(source)
    if dead_exports:
        raise ValueError(f"Icons.tsx 不得恢复无消费者导出：{', '.join(dead_exports)}")
    icons = _icon_tags()
    if len(icons) != ICON_COUNT:
        raise ValueError(f"{ICONS} 应导出 {ICON_COUNT} 个共享图标，实际 {len(icons)}")
    svg_total = len(re.findall(r"<svg\b", source))
    if svg_total != ICON_COUNT:
        raise ValueError(f"{ICONS} 应包含 {ICON_COUNT} 个 <svg>，实际 {svg_total}")
    if "export interface IconProps extends React.SVGProps<SVGSVGElement> {" not in source:
        raise ValueError(f"{ICONS} 的 IconProps 必须继承 React.SVGProps<SVGSVGElement> 以允许覆盖属性")
    for name, tag in icons:
        if tag.count('aria-hidden="true"') != 1:
            raise ValueError(f'{name} 的 <svg> 必须默认设置一次 aria-hidden="true"')
        if "{...props}" not in tag:
            raise ValueError(f"{name} 的 <svg> 缺少 {{...props}}")
        if tag.index('aria-hidden="true"') > tag.index("{...props}"):
            raise ValueError(f'{name} 的 aria-hidden="true" 必须位于 {{...props}} 之前')
    return 5


def _check_conversation_structures() -> int:
    conversation = _read(CONVERSATION) + "\n" + _read(TOOLBAR)
    checked = _expect(CONVERSATION_FRAGMENTS, conversation, f"{CONVERSATION} + {TOOLBAR}")
    targets, missing = _icon_button_report(conversation)
    if len(targets) != ICON_BUTTON_COUNT:
        raise ValueError(
            f"会话区纯图标按钮数量变化：期望 {ICON_BUTTON_COUNT}，实际 {len(targets)}（行 {targets}）"
        )
    checked += 1
    if missing:
        raise ValueError("以下纯图标按钮缺少 aria-label / aria-labelledby：行 " + "、".join(map(str, missing)))
    checked += 1
    return checked


def _check_tooltip_behaviors() -> int:
    pure = _tooltip_pure_source(_read(TOOLTIP))
    with tempfile.TemporaryDirectory() as directory:
        target = Path(directory) / "tooltipPure.ts"
        target.write_text(pure, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target)],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=True,
                timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node Tooltip 描述关联试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node Tooltip 描述关联试算失败，请核对 Node.js 24+ 与 Tooltip.tsx"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的 Tooltip 描述关联结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回有效的 Tooltip 描述关联对象")
    expected = {
        "describedBy": list(EXPECTED_DESCRIBED),
        "anchors": [dict(item) for item in EXPECTED_ANCHORS],
        "boxes": [dict(item) for item in EXPECTED_BOXES],
        "shifts": [dict(item) for item in EXPECTED_SHIFTS],
    }
    for key, wanted in expected.items():
        actual = payload.get(key)
        if actual != wanted:
            raise ValueError(f"Node Tooltip {key} 结果不符：期望 {wanted!r}，实际 {actual!r}")
    return sum(len(value) for value in expected.values())


def _check_icon_behaviors() -> int:
    source = _read(ICONS)
    for name in DEAD_ICON_EXPORTS:
        mutation = source + f"\nexport const {name}: React.FC<IconProps> = () => null;\n"
        if name not in _dead_icon_export_errors(mutation):
            raise ValueError(f"无消费者图标导出回流 mutation 未拒绝：{name}")
    icons = _icon_tags()
    for name, tag in icons:
        default = _simulate_icon_attributes(tag, {})
        if default.get("aria-hidden") != "true":
            raise ValueError(f"{name} 默认展开后未隐藏：aria-hidden={default.get('aria-hidden')!r}")
    checked = len(DEAD_ICON_EXPORTS) + 1
    override = {"aria-hidden": "false", "aria-label": "复制"}
    for name, tag in icons:
        merged = _simulate_icon_attributes(tag, override)
        if merged.get("aria-hidden") != "false" or merged.get("aria-label") != "复制":
            raise ValueError(
                f"{name} 不允许调用方覆盖语义：aria-hidden={merged.get('aria-hidden')!r}，"
                f"aria-label={merged.get('aria-label')!r}"
            )
    checked += 1
    return checked


def _check_button_scanner_behaviors() -> int:
    cases = (
        (
            '<button type="button" className="msg-action-btn" title="复制"><IconCopy /></button>',
            ([1], [1]),
        ),
        (
            '<button type="button" className="msg-action-btn" aria-label="复制"><IconCopy /></button>',
            ([1], []),
        ),
        (
            '<button type="button" className="msg-action-btn" aria-labelledby="label-1"><IconCopy /></button>',
            ([1], []),
        ),
        (
            '<button type="button" className="approval-btn" onClick={() => go()}><span>确定</span></button>',
            ([], []),
        ),
        (
            '{show && <button\n  className={`msg-action-btn ${active}`}\n'
            '  onClick={() => { if (a > b) go(); }}\n><IconCopy /></button>}',
            ([1], [1]),
        ),
    )
    for source, expected in cases:
        actual = _icon_button_report(source)
        if actual != expected:
            raise ValueError(f"按钮扫描器行为不符：期望 {expected}，实际 {actual}")
    return len(cases)


def _check_behaviors() -> int:
    return (
        _check_tooltip_behaviors()
        + _check_icon_behaviors()
        + _check_button_scanner_behaviors()
    )


def _check_documentation(structures: int, behaviors: int) -> int:
    docs = _read(DOCS)
    if "`check_tooltip_accessibility.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_tooltip_accessibility.py")
    summary = f"共 {structures} 项结构、{behaviors} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_tooltip_accessibility.py 检查 {summary}")
    return 2


def check_tooltip_accessibility() -> tuple[int, int]:
    structures = (
        _check_tooltip_structures()
        + _check_icon_structures()
        + _check_conversation_structures()
    )
    behaviors = _check_behaviors()
    _check_documentation(structures, behaviors)
    return structures, behaviors


def main() -> int:
    try:
        structures, behaviors = check_tooltip_accessibility()
    except (OSError, ValueError) as error:
        print(f"Tooltip 与共享图标无障碍核对失败，{error}", file=sys.stderr)
        return 2
    print(f"Tooltip 与共享图标无障碍一致：{structures} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
