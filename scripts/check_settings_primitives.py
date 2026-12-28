#!/usr/bin/env python3
"""核对设置页行与开关 primitives 的展示边界、接线与样式迁移。

设置弹窗的 `SettingRow` 与 `Switch` 原先作为局部组件定义在 `SettingsDialog.tsx`，
`.settings-row*` / `.settings-switch*` 样式混在 `settings.css`。这里固定抽离后的
`SettingsPrimitives.tsx` 只导出纯展示的 `SettingRow` 与 `SettingsSwitch`，保留
原有 DOM、class、ARIA、`disabled` 与 `type="button"` 行为；`SettingsDialog.tsx`
只保留状态、副作用与业务接线并导入 primitives；独立样式表承载行与开关规则，
`settings.css` 不再残留已迁出的选择器，同时 `ConnectionSettings.tsx` 继续通过
全局样式链使用 `.settings-row*`。行为侧用合成源码确认漏 ARIA、去掉 `type`、
绕过 `disabled`、常驻渲染描述、引入 hook / 定时器 / 网络 / 存储 / RPC、残留旧
样式或漏 620px 响应式规则都会被检出。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from doc_counts import require_documented_counts  # noqa: E402

COMPONENT = "apps/desktop/src/renderer/src/components/SettingsPrimitives.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
CONNECTION = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
STYLES = "apps/desktop/src/renderer/src/styles/settings-primitives.css"
SETTINGS_STYLES = "apps/desktop/src/renderer/src/styles/settings.css"
APPEARANCE_STYLES = "apps/desktop/src/renderer/src/styles/settings-appearance.css"
CONNECTION_STYLES = "apps/desktop/src/renderer/src/styles/connection.css"
DOCS = "docs/TECHNICAL_REFERENCE.md"

COMPONENT_FRAGMENTS = (
    'import type { ReactNode } from "react";',
    'import "../styles/settings-primitives.css";',
    "export interface SettingRowProps {",
    "title: string;",
    "description?: string;",
    "children: ReactNode;",
    "className?: string;",
    'export function SettingRow({ title, description, children, className = "" }: SettingRowProps) {',
    "<div className={`settings-row ${className}`}>",
    '<div className="settings-row-copy">',
    '<div className="settings-row-title">{title}</div>',
    '{description && <p className="settings-row-description">{description}</p>}',
    '<div className="settings-row-control">{children}</div>',
    "export interface SettingsSwitchProps {",
    "checked: boolean;",
    "onChange: () => void;",
    "label: string;",
    "disabled?: boolean;",
    "export function SettingsSwitch({ checked, onChange, label, disabled = false }: SettingsSwitchProps) {",
    '<button type="button" role="switch" aria-checked={checked} aria-label={label} className="settings-switch" disabled={disabled} onClick={onChange} />;',
)
DIALOG_FRAGMENTS = (
    'import { SettingRow, SettingsSwitch } from "./SettingsPrimitives";',
    'import "../styles/settings.css";',
    '<SettingsSwitch label="紧凑会话"',
    '<SettingsSwitch label="减少动态效果"',
    '<SettingsSwitch label="自动压缩" checked={compaction.enabled} disabled={compactionFieldsDisabled}',
    '<SettingsSwitch label="审批提示音"',
)
STYLE_FRAGMENTS = (
    ".settings-row {",
    "display: flex;",
    "justify-content: space-between;",
    "border-bottom: 1px solid var(--cpui-border);",
    "gap: 22px;",
    "min-height: 74px;",
    "padding: 18px 0;",
    ".settings-row-copy {",
    ".settings-row-title {",
    "color: var(--cpui-foreground);",
    ".settings-row-description {",
    "color: var(--cpui-muted);",
    ".settings-row-control {",
    "max-width: 48%;",
    ".settings-switch {",
    "border: 1px solid var(--cpui-border);",
    "width: 34px;",
    "height: 20px;",
    "background: var(--cpui-surface);",
    "transition: background-color var(--cpui-motion-fast), border-color var(--cpui-motion-fast), color var(--cpui-motion-fast);",
    ".settings-switch::after {",
    "background: var(--cpui-muted);",
    "transition: transform var(--cpui-motion-fast), background-color var(--cpui-motion-fast);",
    '.settings-switch[aria-checked="true"] {',
    "border-color: var(--cpui-accent);",
    "background: var(--cpui-accent);",
    '.settings-switch[aria-checked="true"]::after {',
    "background: var(--cpui-background);",
    "transform: translateX(14px);",
    ".settings-switch:hover {",
    "background: color-mix(in srgb, var(--cpui-foreground) 8%, var(--cpui-surface));",
    ".settings-switch:focus-visible {",
    "outline: var(--cpui-focus-ring-width) solid var(--cpui-ring);",
    ".settings-switch:disabled {",
    "opacity: .5;",
    "@media (prefers-reduced-motion: reduce) {",
    "transition-duration: 0.01ms;",
    ".settings-row-theme {",
    "min-height: 132px;",
    "@media (max-width: 620px) {",
    "  .settings-row { flex-wrap: wrap; gap: 12px; }",
    "  .settings-row-control { max-width: 100%; }",
)
CONNECTION_FRAGMENTS = (
    "settings-row",
    "connection-check-row",
)
APPEARANCE_FRAGMENTS = (
    ".settings-theme-picker {",
    ".settings-theme-option {",
    ".settings-theme-preview {",
)
CONNECTION_STYLE_FRAGMENTS = (
    ".connection-check-row {",
)
LOCAL_DEFINITIONS = (
    "function SettingRow(",
    "function Switch(",
    "function SettingsSwitch(",
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _fragment_problems(text: str, fragments: tuple[str, ...], label: str) -> list[str]:
    return [f"{label}缺少：{fragment}" for fragment in fragments if fragment not in text]


def _purity_problems(text: str) -> list[str]:
    found: list[str] = []
    if re.search(r"\buse[A-Z][A-Za-z0-9_]*\(", text):
        found.append("设置 primitives 不得调用 React hook")
    for token, message in (
        ("setInterval", "不得创建定时器"),
        ("setTimeout", "不得创建延时任务"),
        ("requestAnimationFrame", "不得创建动画帧任务"),
        ("fetch(", "不得发起网络请求"),
        ("localStorage", "不得读写本地存储"),
        ("sessionStorage", "不得读写会话存储"),
        ("indexedDB", "不得读写 IndexedDB"),
        ("document.", "不得直接操作 DOM"),
        ("window.", "不得直接访问 window"),
        ("Date.now", "不得自行读取当前时间"),
        ("createPortal", "不得创建 portal"),
        ("harnessBridge", "不得接入内核桥"),
        ("api.request", "不得发起 RPC 请求"),
    ):
        if token in text:
            found.append(f"设置 primitives{message}")
    return found


def _wiring_problems(dialog: str, component: str) -> list[str]:
    found: list[str] = []
    if 'from "./SettingsPrimitives"' not in dialog:
        found.append("SettingsDialog 必须导入 SettingsPrimitives")
    if "from \"./SettingsPrimitives\"" in component:
        found.append("SettingsPrimitives 不得反向导入 SettingsDialog")
    for definition in LOCAL_DEFINITIONS:
        if definition in dialog:
            found.append(f"SettingsDialog 不得保留局部定义 {definition}")
    if len(re.findall(r"<SettingRow\b", dialog)) != 21:
        found.append("SettingsDialog 必须保留 21 处 SettingRow 接线")
    if len(re.findall(r"<SettingsSwitch\b", dialog)) != 4:
        found.append("SettingsDialog 必须保留 4 处 SettingsSwitch 接线")
    if re.search(r"<Switch\b", dialog):
        found.append("SettingsDialog 不得保留旧 Switch 标记")
    if "settings-row" in component and "<div className={`settings-row ${className}`}>" not in component:
        found.append("SettingRow 必须保留 className 合并")
    return found


def _style_problems(styles: str, settings_styles: str, appearance_styles: str, connection_styles: str, connection: str) -> list[str]:
    found = _fragment_problems(styles, STYLE_FRAGMENTS, STYLES)
    for legacy in (
        "var(--text-main)",
        "var(--text-muted)",
        "var(--border-subtle",
        "var(--border-active",
        "var(--panel-bg-hover)",
        "var(--btn-primary-bg)",
        "var(--btn-primary-text)",
        "filter: brightness",
    ):
        if legacy in styles:
            found.append(f"settings-primitives.css 不得回流旧视觉令牌：{legacy}")
    if ".settings-row" in settings_styles:
        found.append("settings.css 不得残留 .settings-row* 选择器")
    if ".settings-switch" in settings_styles:
        found.append("settings.css 不得残留 .settings-switch* 选择器")
    found.extend(_fragment_problems(connection, CONNECTION_FRAGMENTS, CONNECTION))
    found.extend(_fragment_problems(appearance_styles, APPEARANCE_FRAGMENTS, APPEARANCE_STYLES))
    found.extend(_fragment_problems(connection_styles, CONNECTION_STYLE_FRAGMENTS, CONNECTION_STYLES))
    return found


def _expect_value(actual, expected, label: str) -> int:
    if actual != expected:
        raise ValueError(f"设置 primitives 守卫变化 {label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _expect_detected(problems: list[str], label: str) -> int:
    if not problems:
        raise ValueError(f"设置 primitives 守卫变化 {label}：未检出")
    return 1


def _check_behaviors() -> int:
    component = _read(COMPONENT)
    dialog = _read(DIALOG)
    styles = _read(STYLES)
    settings_styles = _read(SETTINGS_STYLES)
    appearance_styles = _read(APPEARANCE_STYLES)
    connection_styles = _read(CONNECTION_STYLES)
    connection = _read(CONNECTION)
    checked = 0
    checked += _expect_value(len(_purity_problems(component)), 0, "干净 primitives 组件")
    checked += _expect_detected(
        _purity_problems(component + "\nconst [value] = useState(0);"),
        "primitives 组件引入状态 hook")
    checked += _expect_detected(
        _purity_problems(component + "\nsetTimeout(() => {}, 1_000);"),
        "primitives 组件创建延时任务")
    checked += _expect_detected(
        _purity_problems(component + '\nfetch("/api");'),
        "primitives 组件发起网络请求")
    checked += _expect_detected(
        _purity_problems(component + '\nlocalStorage.getItem("key");'),
        "primitives 组件读写存储")
    checked += _expect_detected(
        _purity_problems(component + "\nwindow.boss.request();"),
        "primitives 组件接入 RPC")
    checked += _expect_value(
        len(_fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)),
        0, "干净 primitives 片段")
    checked += _expect_detected(
        _fragment_problems(component.replace('type="button" ', ""), COMPONENT_FRAGMENTS, COMPONENT),
        "开关缺少 type=button")
    checked += _expect_detected(
        _fragment_problems(component.replace("aria-checked={checked} ", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "开关缺少 aria-checked")
    checked += _expect_detected(
        _fragment_problems(component.replace("aria-label={label} ", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "开关缺少 aria-label")
    checked += _expect_detected(
        _fragment_problems(component.replace(" disabled={disabled}", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "开关绕过 disabled")
    checked += _expect_detected(
        _fragment_problems(component.replace(" onClick={onChange}", ""), COMPONENT_FRAGMENTS, COMPONENT),
        "开关绕过 onChange")
    checked += _expect_detected(
        _fragment_problems(
            component.replace(
                '{description && <p className="settings-row-description">{description}</p>}',
                '<p className="settings-row-description">{description}</p>'),
            COMPONENT_FRAGMENTS, COMPONENT),
        "描述常驻渲染")
    checked += _expect_detected(
        _fragment_problems(
            component.replace("<div className={`settings-row ${className}`}>", '<div className="settings-row">'),
            COMPONENT_FRAGMENTS, COMPONENT),
        "设置行丢失 className 合并")
    checked += _expect_value(len(_wiring_problems(dialog, component)), 0, "干净设置弹窗接线")
    checked += _expect_detected(
        _wiring_problems(dialog + "\nfunction SettingRow() {}", component),
        "弹窗恢复局部 SettingRow 定义")
    checked += _expect_detected(
        _wiring_problems(dialog.replace('import { SettingRow, SettingsSwitch } from "./SettingsPrimitives";', ""), component),
        "弹窗缺少 primitives 导入")
    checked += _expect_detected(
        _wiring_problems(dialog.replace("<SettingRow ", "<div "), component),
        "弹窗减少 SettingRow 接线")
    checked += _expect_detected(
        _wiring_problems(dialog.replace("<SettingsSwitch ", "<Switch "), component),
        "弹窗恢复旧 Switch 标记")
    checked += _expect_value(
        len(_style_problems(styles, settings_styles, appearance_styles, connection_styles, connection)),
        0, "干净设置 primitives 样式")
    checked += _expect_detected(
        _style_problems(styles.replace("  .settings-row { flex-wrap: wrap; gap: 12px; }\n", ""), settings_styles, appearance_styles, connection_styles, connection),
        "样式缺少 620px 行换行规则")
    checked += _expect_detected(
        _style_problems(styles.replace("  .settings-row-control { max-width: 100%; }\n", ""), settings_styles, appearance_styles, connection_styles, connection),
        "样式缺少 620px 控制区宽度规则")
    checked += _expect_detected(
        _style_problems(styles.replace("max-width: 48%;", "max-width: 100%;"), settings_styles, appearance_styles, connection_styles, connection),
        "样式缺少宽窗控制区宽度上限")
    checked += _expect_detected(
        _style_problems(styles.replace('.settings-switch[aria-checked="true"] {', '.settings-switch {'), settings_styles, appearance_styles, connection_styles, connection),
        "样式缺少开关选中态")
    checked += _expect_detected(
        _style_problems(styles, settings_styles + "\n.settings-row { display: block; }", appearance_styles, connection_styles, connection),
        "旧样式表残留设置行")
    checked += _expect_detected(
        _style_problems(styles, settings_styles + "\n.settings-switch { display: none; }", appearance_styles, connection_styles, connection),
        "旧样式表残留设置开关")
    checked += _expect_detected(
        _style_problems(styles, settings_styles, appearance_styles, connection_styles.replace(".connection-check-row {", ""), connection),
        "旧样式表丢失连接检查行关联规则")
    checked += _expect_detected(
        _style_problems(styles.replace("var(--cpui-border)", "var(--border-subtle)", 1), settings_styles, appearance_styles, connection_styles, connection),
        "设置 primitives 回流旧边框令牌")
    checked += _expect_detected(
        _style_problems(styles.replace(".settings-switch:focus-visible {", ".settings-switch:focus-visible-removed {"), settings_styles, appearance_styles, connection_styles, connection),
        "设置开关缺少 focus-visible 契约")
    checked += _expect_detected(
        _style_problems(styles.replace(".settings-switch:disabled {", ".settings-switch:disabled-removed {"), settings_styles, appearance_styles, connection_styles, connection),
        "设置开关缺少 disabled 契约")
    checked += _expect_detected(
        _style_problems(styles.replace("@media (prefers-reduced-motion: reduce) {", "@media (prefers-reduced-motion: no-preference) {"), settings_styles, appearance_styles, connection_styles, connection),
        "设置开关缺少 reduced-motion 契约")
    return checked


def _structure() -> int:
    component = _read(COMPONENT)
    dialog = _read(DIALOG)
    connection = _read(CONNECTION)
    styles = _read(STYLES)
    settings_styles = _read(SETTINGS_STYLES)
    appearance_styles = _read(APPEARANCE_STYLES)
    connection_styles = _read(CONNECTION_STYLES)
    problems = (
        _fragment_problems(component, COMPONENT_FRAGMENTS, COMPONENT)
        + _fragment_problems(dialog, DIALOG_FRAGMENTS, DIALOG)
        + _fragment_problems(appearance_styles, APPEARANCE_FRAGMENTS, APPEARANCE_STYLES)
        + _fragment_problems(connection_styles, CONNECTION_STYLE_FRAGMENTS, CONNECTION_STYLES)
        + _fragment_problems(connection, CONNECTION_FRAGMENTS, CONNECTION)
        + _purity_problems(component)
        + _wiring_problems(dialog, component)
        + _style_problems(styles, settings_styles, appearance_styles, connection_styles, connection)
    )
    if problems:
        raise ValueError("设置 primitives 组件或样式不一致：" + "；".join(problems))
    return (
        len(COMPONENT_FRAGMENTS)
        + len(DIALOG_FRAGMENTS)
        + len(STYLE_FRAGMENTS)
        + len(APPEARANCE_FRAGMENTS)
        + len(CONNECTION_STYLE_FRAGMENTS)
        + len(CONNECTION_FRAGMENTS)
        + len(LOCAL_DEFINITIONS)
    )


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_settings_primitives.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_settings_primitives.py")
    require_documented_counts(
        docs, DOCS, "check_settings_primitives.py", structure, behavior
    )


def check_settings_primitives() -> tuple[int, int]:
    structure = _structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_settings_primitives()
    except (OSError, ValueError) as error:
        print(f"设置 primitives 守卫失败，{error}", file=sys.stderr)
        return 2
    print(f"设置 primitives 一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
