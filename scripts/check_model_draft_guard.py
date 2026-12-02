#!/usr/bin/env python3
"""核对模型配置草稿的未保存守卫。

设置页关闭或切换分区会把模型表单连同草稿一起卸载；与自动压缩默认值一样，
未保存的修改要先确认。`modelDraftGuard.ts` 保持纯函数：端点与模型按主进程的
保存语义去掉首尾空白后比较，输入凭据或勾选清除都算修改，草稿或权威视图尚未
就绪时不报告未保存。`ConnectionSettings` 向 `SettingsDialog` 上报状态并在卸载
时复位，`SettingsDialog` 的关闭、切换分区、打开快捷键与登录入口共用守卫。本脚本
静态核对接线与反向条件，并用 Node 直接加载真实模块覆盖边界。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
GUARD = "apps/desktop/src/renderer/src/data/modelDraftGuard.ts"
FORM = "apps/desktop/src/renderer/src/components/ConnectionSettings.tsx"
DIALOG = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
APP = "apps/desktop/src/renderer/src/shell/AppShell.tsx"
DOCS = "docs/TECHNICAL_REFERENCE.md"

GUARD_FRAGMENTS = (
    " * 模型配置草稿的未保存判定。",
    "export interface ModelDraftGuardInput {",
    "export function modelDraftDirty(input: ModelDraftGuardInput): boolean {",
    "  if (input.clear.openai || input.clear.anthropic) return true;",
    '  if (input.keys.openai.trim() !== "" || input.keys.anthropic.trim() !== "") return true;',
    "  if (draft === null || view === null) return false;",
    "    || draft.openai.baseUrl.trim() !== view.openai.baseUrl",
    "    || draft.anthropic.model.trim() !== view.anthropic.model;",
)

FORM_FRAGMENTS = (
    'import { modelDraftDirty } from "../data/modelDraftGuard";',
    "onModelDraftDirtyChange?: (dirty: boolean) => void }): JSX.Element {",
    "  const modelDirty = modelDraftDirty({ draft: modelDraft, view: modelView, keys: modelKeys, clear: modelClear });",
    "  useEffect(() => { onModelDraftDirtyChange?.(modelDirty); }, [modelDirty, onModelDraftDirtyChange]);",
    "  useEffect(() => () => { onModelDraftDirtyChange?.(false); }, [onModelDraftDirtyChange]);",
    "data-model-draft-dirty",
    # 常驻提示必须列出全部受保护的出口，不能只提关闭与切换分区。
    "有未保存的模型配置；关闭、切换分区、打开快捷键、登录、退出应用或关闭窗口前会先确认。",
)

DIALOG_FRAGMENTS = (
    "  // 模型配置表单的未保存状态由 ConnectionSettings 上报；与压缩草稿共用同一守卫。\n  const [modelDraftDirty, setModelDraftDirty] = useState(false);\n  const unsavedDraft = compactionDirty || modelDraftDirty;",
    '    if (unsavedDraft && draftGuard?.kind !== "close") { setDraftGuard({ kind: "close" }); return; }',
    '    if (unsavedDraft && !(draftGuard?.kind === "section" && draftGuard.next === next)) {',
    # 打开快捷键会关闭设置页，同样不能绕过模型草稿。
    '    if (unsavedDraft && draftGuard?.kind !== "shortcuts") { setDraftGuard({ kind: "shortcuts" }); return; }',
    'draftGuard.kind === "shortcuts" ? "有未保存的模型配置；再次点击将丢弃修改并打开快捷键。"',
    # 登录入口同样会收起设置并离开当前分区，确认后才放行。
    '    if (unsavedDraft && draftGuard?.kind !== "login") { setDraftGuard({ kind: "login" }); return; }',
    'draftGuard.kind === "login" ? "有未保存的模型配置；再次点击将丢弃修改并进入登录。"',
    "onLogin={onLogin ? requestLogin : undefined}",
    "onModelDraftDirtyChange={setModelDraftDirty}",
    # 合并后的未保存状态要经 AppShell 上报主进程，关窗与应用退出才能确认。
    "onUnsavedDraftChange?: (dirty: boolean) => void;",
    "useEffect(() => { onUnsavedDraftChange?.(unsavedDraft); }, [unsavedDraft, onUnsavedDraftChange]);",
    "data-model-draft-guard",
    "有未保存的自动压缩默认值；关闭、切换分区、打开快捷键、登录、退出应用或关闭窗口前会先确认。",
)

APP_FRAGMENTS = (
    "const [settingsDirty, setSettingsDirty] = useState(false);",
    "void window.boss?.reportUnsavedDraft?.(settingsDirty);",
    "onUnsavedDraftChange={setSettingsDirty}",
)

NODE_GUARD_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const { modelDraftDirty } = await import(pathToFileURL(process.argv[2]).href);
const view = () => ({ provider: "openai", effort: "high",
  openai: { baseUrl: "https://api.example.com/v1", model: "gpt-5" }, anthropic: { baseUrl: "", model: "" } });
const emptyKeys = () => ({ openai: "", anthropic: "" });
const emptyClear = () => ({ openai: false, anthropic: false });
const check = (draft, keys = emptyKeys(), clear = emptyClear(), current = view()) =>
  modelDraftDirty({ draft, view: current, keys, clear });
const absent = null;
process.stdout.write(JSON.stringify({
  unchanged: check(view()),
  provider: check({ ...view(), provider: "anthropic" }),
  effort: check({ ...view(), effort: "low" }),
  trimmed: check({ ...view(), openai: { baseUrl: "  https://api.example.com/v1 ", model: " gpt-5 " } }),
  model: check({ ...view(), openai: { baseUrl: "https://api.example.com/v1", model: "gpt-6" } }),
  anthropicModel: check({ ...view(), anthropic: { baseUrl: "", model: "claude-sonnet-5-5" } }),
  blankKey: check(view(), { openai: "   ", anthropic: "" }),
  typedKey: check(view(), { openai: "", anthropic: "sk-a" }),
  clearKey: check(view(), emptyKeys(), { openai: true, anthropic: false }),
  noDraft: check(absent),
  noView: modelDraftDirty({ draft: view(), view: null, keys: emptyKeys(), clear: emptyClear() }),
}));
"""


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _run_node(script: str, args: list[str], timeout: int = 120) -> object:
    with tempfile.TemporaryDirectory() as directory:
        harness = Path(directory) / "harness.mjs"
        harness.write_text(script, encoding="utf-8")
        try:
            completed = subprocess.run(
                ["node", "--no-warnings", str(harness), *args],
                cwd=ROOT, capture_output=True, text=True, timeout=timeout,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 模型草稿用例超时") from None
    if completed.returncode != 0:
        detail = (completed.stderr or completed.stdout).strip()[:400]
        raise ValueError("Node 模型草稿用例失败" + (f"：{detail}" if detail else ""))
    try:
        return json.loads(completed.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的模型草稿结果") from None


def _check_structure() -> int:
    structure = _expect(GUARD_FRAGMENTS, _read(GUARD), GUARD)
    structure += _expect(FORM_FRAGMENTS, _read(FORM), FORM)
    structure += _expect(DIALOG_FRAGMENTS, _read(DIALOG), DIALOG)
    structure += _expect(APP_FRAGMENTS, _read(APP), APP)
    dialog = _read(DIALOG)
    if dialog.count("unsavedDraft &&") != 4:
        raise ValueError(f"{DIALOG} 的关闭、切换分区、打开快捷键与登录必须同时考虑模型草稿（当前 {dialog.count('unsavedDraft &&')} 处）")
    structure += 1
    close_body = dialog[dialog.index("const requestClose = (): void => {"):dialog.index("const selectSection = (next: SettingsSection): void => {")]
    section_body = dialog[dialog.index("const selectSection = (next: SettingsSection): void => {"):dialog.index("// Esc 与关闭按钮、遮罩走同一守卫")]
    shortcuts_body = dialog[dialog.index("const openShortcuts = (): void => {"):dialog.index("const requestLogin = (): void => {")]
    login_body = dialog[dialog.index("const requestLogin = (): void => {"):dialog.index("if (!isOpen) return null;")]
    for name, body in (("关闭", close_body), ("切换分区", section_body), ("打开快捷键", shortcuts_body), ("登录", login_body)):
        if body.index("if (compactionSaving) return;") > body.index("unsavedDraft"):
            raise ValueError(f"{DIALOG} 的{name}守卫必须在保存压缩策略期间直接返回")
    if "onClose()" in login_body:
        raise ValueError(f"{DIALOG} 的登录守卫不得主动关闭设置：登录入口失败时设置必须保持打开")
    structure += 5
    return structure


def _check_behaviors() -> int:
    payload = _run_node(NODE_GUARD_SCRIPT, [str(ROOT / GUARD)], timeout=60)
    if not isinstance(payload, dict):
        raise ValueError("模型草稿结果不是对象")
    expected = {
        "unchanged": False, "provider": True, "effort": True, "trimmed": False,
        "model": True, "anthropicModel": True, "blankKey": False, "typedKey": True,
        "clearKey": True, "noDraft": False, "noView": False,
    }
    for key, want in expected.items():
        if payload.get(key) is not want:
            raise ValueError(f"{key} 判定不符：期望 {want}，实际 {payload.get(key)!r}")
    return len(expected)


def _check_documentation(structure: int, behavior: int) -> None:
    docs = _read(DOCS)
    if "`check_model_draft_guard.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_model_draft_guard.py")
    if "[`check_model_draft_guard.py`](#check_model_draft_guardpy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_model_draft_guard.py 链接")
    summary = f"共 {structure} 项结构、{behavior} 项行为"
    if summary not in docs:
        raise ValueError(f"{DOCS} 需说明 check_model_draft_guard.py 检查 {summary}")
    for fragment in ("modelDraftDirty", "未保存", "模型配置"):
        if fragment not in docs:
            raise ValueError(f"{DOCS} 的 check_model_draft_guard.py 小节缺少「{fragment}」说明")


def check_model_draft_guard() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation(structure, behavior)
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_model_draft_guard()
    except (OSError, ValueError) as error:
        print(f"模型草稿守卫规则失败，{error}", file=sys.stderr)
        return 2
    print(f"模型草稿守卫规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
