#!/usr/bin/env python3
"""供构建前检查复用的离线样式颜色解析与 WCAG 对比度计算辅助。

这里的样式检查只需覆盖仓库实际使用的有限 CSS 语法：主题令牌、十六进制与
rgb/rgba 颜色、嵌套 var() 以及透明颜色叠层。共享这套离线计算口径，避免对比度
回归检查依赖浏览器或各写一份不同的颜色算法。

本模块只使用 Python 标准库，只解析传入的本地 CSS 文本；不访问网络、不启动
浏览器、不读取凭据或真实用户数据。
"""

from __future__ import annotations

from dataclasses import dataclass
import re

from legacy_cascade import (
    parse_rules,
    split_css_declarations,
    strip_comments as strip_css_comments,
    unescape_css,
)


HEX_COLOR = re.compile(
    r"#([0-9a-fA-F]{3}|[0-9a-fA-F]{4}|[0-9a-fA-F]{6}|[0-9a-fA-F]{8})\Z"
)
RGB_COLOR = re.compile(r"rgba?\(([^)]*)\)\Z", re.IGNORECASE)
RULE_BLOCK = re.compile(r"([^{}]+)\{([^{}]*)\}")


@dataclass(frozen=True)
class Color:
    red: float
    green: float
    blue: float
    alpha: float


def strip_comments(css: str) -> str:
    return strip_css_comments(css)


def rule_bodies(css: str, selector: str) -> list[str]:
    pattern = re.compile(
        r"(?m)^" + re.escape(selector) + r"\s*\{([^}]*)\}", re.MULTILINE
    )
    return [match.group(1) for match in pattern.finditer(strip_comments(css))]


def rule_body(css: str, selector: str) -> str | None:
    bodies = rule_bodies(css, selector)
    return bodies[0] if bodies else None


def rule_blocks(css: str) -> list[tuple[str, str]]:
    """按源码顺序返回简单声明块，忽略深层花括号外的媒体查询外壳。"""
    return [
        (" ".join(match.group(1).split()), match.group(2))
        for match in RULE_BLOCK.finditer(strip_comments(css))
    ]


def declarations(body: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for declaration in split_css_declarations(strip_comments(body)):
        name, separator, value = declaration.partition(":")
        if not separator:
            continue
        normalized = unescape_css(name).strip()
        if not normalized:
            continue
        if not normalized.startswith("--"):
            normalized = normalized.lower()
        values[normalized] = value.strip()
    return values


def _custom_properties(body: str) -> dict[str, str]:
    return {
        name: value
        for name, value in declarations(body).items()
        if name.startswith("--")
    }


def theme_variables(tokens_css: str) -> dict[str, dict[str, str]]:
    rules = parse_rules(tokens_css)
    root_rules = [
        rule
        for rule in rules
        if not rule.contexts
        and unescape_css(rule.selector).strip().lower() == ":root"
    ]
    light_rules = [
        rule
        for rule in rules
        if not rule.contexts
        and unescape_css(rule.selector).strip().lower()
        == "html:not(.dark)"
    ]
    if not root_rules:
        raise ValueError("tokens.css 缺少 :root 主题令牌")
    if not light_rules:
        raise ValueError("tokens.css 缺少 html:not(.dark) 浅色主题令牌")

    def merged(bodies: list[str]) -> dict[str, str]:
        variables: dict[str, str] = {}
        for body in bodies:
            variables.update(_custom_properties(body))
        return variables

    dark = merged([rule.body for rule in root_rules])
    light = {**dark, **merged([rule.body for rule in light_rules])}
    return {"dark": dark, "light": light}


def resolve_value(
    value: str, variables: dict[str, str], depth: int = 0
) -> str:
    if depth > 32:
        raise ValueError(f"CSS var() 嵌套过深：{value}")
    text = value.strip()
    start = text.find("var(")
    if start < 0:
        return text
    position = start + 4
    level = 1
    comma = -1
    while position < len(text) and level:
        character = text[position]
        if character == "(":
            level += 1
        elif character == ")":
            level -= 1
        elif character == "," and level == 1 and comma < 0:
            comma = position
        position += 1
    if level:
        raise ValueError(f"CSS var() 括号不完整：{value}")
    if comma >= 0:
        name = text[start + 4:comma].strip()
        fallback = text[comma + 1:position - 1].strip()
    else:
        name = text[start + 4:position - 1].strip()
        fallback = None
    if name in variables:
        replacement = resolve_value(variables[name], variables, depth + 1)
    elif fallback is not None:
        replacement = resolve_value(fallback, variables, depth + 1)
    else:
        raise ValueError(f"未定义的 CSS 变量：{name}")
    return resolve_value(
        text[:start] + replacement + text[position:], variables, depth + 1
    )


def _percent_channel(value: str) -> float:
    if value.endswith("%"):
        return float(value[:-1]) * 255 / 100
    return float(value)


def _percent_alpha(value: str) -> float:
    if value.endswith("%"):
        return float(value[:-1]) / 100
    return float(value)


def parse_color(value: str) -> Color:
    text = value.strip()
    if text.lower() == "transparent":
        return Color(0.0, 0.0, 0.0, 0.0)
    hex_match = HEX_COLOR.fullmatch(text)
    if hex_match:
        digits = hex_match.group(1)
        if len(digits) in (3, 4):
            red, green, blue = (int(char * 2, 16) for char in digits[:3])
            alpha = int(digits[3] * 2, 16) / 255 if len(digits) == 4 else 1.0
        elif len(digits) in (6, 8):
            red, green, blue = (
                int(digits[index:index + 2], 16) for index in (0, 2, 4)
            )
            alpha = int(digits[6:8], 16) / 255 if len(digits) == 8 else 1.0
        else:
            raise ValueError(f"不支持的颜色：{value}")
        return Color(float(red), float(green), float(blue), alpha)
    rgb_match = RGB_COLOR.fullmatch(text)
    if rgb_match:
        raw = rgb_match.group(1).strip()
        parts = [part for part in re.split(r"[,\s/]+", raw) if part]
        if len(parts) not in (3, 4):
            raise ValueError(f"不支持的颜色：{value}")
        red, green, blue = (_percent_channel(part) for part in parts[:3])
        alpha = _percent_alpha(parts[3]) if len(parts) == 4 else 1.0
        if not all(0 <= channel <= 255 for channel in (red, green, blue)):
            raise ValueError(f"颜色通道超出范围：{value}")
        if not 0 <= alpha <= 1:
            raise ValueError(f"颜色透明度超出范围：{value}")
        return Color(red, green, blue, alpha)
    raise ValueError(f"不支持的颜色：{value}")


def resolve_color(value: str, variables: dict[str, str]) -> Color:
    return parse_color(resolve_value(value, variables))


def composite(foreground: Color, background: Color) -> Color:
    output_alpha = foreground.alpha + background.alpha * (1 - foreground.alpha)
    if output_alpha == 0:
        return Color(0.0, 0.0, 0.0, 0.0)
    channels = [
        (
            (foreground_channel * foreground.alpha)
            + (background_channel * background.alpha * (1 - foreground.alpha))
        )
        / output_alpha
        for foreground_channel, background_channel in (
            (foreground.red, background.red),
            (foreground.green, background.green),
            (foreground.blue, background.blue),
        )
    ]
    return Color(channels[0], channels[1], channels[2], output_alpha)


def relative_luminance(color: Color) -> float:
    if color.alpha < 1:
        raise ValueError("相对亮度要求不透明颜色")

    def linear(channel: float) -> float:
        value = channel / 255
        if value <= 0.04045:
            return value / 12.92
        return ((value + 0.055) / 1.055) ** 2.4

    return (
        0.2126 * linear(color.red)
        + 0.7152 * linear(color.green)
        + 0.0722 * linear(color.blue)
    )


def contrast_ratio(foreground: Color, background: Color) -> float:
    if background.alpha < 1:
        raise ValueError("对比度背景必须是不透明颜色")
    visible = (
        foreground
        if foreground.alpha >= 1
        else composite(foreground, background)
    )
    first = relative_luminance(visible)
    second = relative_luminance(background)
    return (max(first, second) + 0.05) / (min(first, second) + 0.05)


def format_hex(color: Color) -> str:
    return "#{:02x}{:02x}{:02x}".format(
        round(color.red), round(color.green), round(color.blue)
    )
