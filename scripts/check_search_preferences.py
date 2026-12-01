#!/usr/bin/env python3
"""核对搜索面板「含已归档」的本地偏好解析与回退。

上次勾选「含已归档」后，重新打开搜索面板应保持勾选；首次使用、记录损坏或
存储不可用时回到未勾选。这里固定命名空间键、只接受精确的 "1"、读写异常
回退，并要求勾选切换统一经同一个函数写回记录。行为侧把真实
`searchPreferences.ts` 与 `uiStorage.ts` 复制到临时目录、改写导入，由 Node
注入可控 `localStorage` 驱动解析边界、读写与异常回退。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
MODULE = "apps/desktop/src/renderer/src/data/searchPreferences.ts"
STORAGE = "apps/desktop/src/renderer/src/data/uiStorage.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"

EXPECTED = 16

NODE_SCRIPT = """\
import {
  SEARCH_ARCHIVED_KEY,
  parseIncludeArchived,
  readIncludeArchived,
  rememberIncludeArchived,
} from "./searchPreferences.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}

const store = new Map<string, string>();
let mode: "ok" | "throw" = "ok";
globalThis.localStorage = {
  getItem(key: string): string | null {
    if (mode === "throw") throw new Error("blocked");
    return store.has(key) ? store.get(key)! : null;
  },
  setItem(key: string, value: string): void {
    if (mode === "throw") throw new Error("blocked");
    store.set(key, String(value));
  },
  removeItem(key: string): void {
    if (mode === "throw") throw new Error("blocked");
    store.delete(key);
  },
} as any;

expect("命名空间键", SEARCH_ARCHIVED_KEY === "boss-harness.ui.searchIncludeArchived");
expect("空存储读取回退未勾选", readIncludeArchived() === false);
expect("解析 1 为勾选", parseIncludeArchived("1") === true);
expect("解析 0 为未勾选", parseIncludeArchived("0") === false);
expect("解析 null 回退未勾选", parseIncludeArchived(null) === false);
expect("解析空串回退未勾选", parseIncludeArchived("") === false);
expect("解析 true 回退未勾选", parseIncludeArchived("true") === false);
expect("解析 yes 回退未勾选", parseIncludeArchived("yes") === false);
expect(
  "首尾空白不修剪",
  parseIncludeArchived(" 1") === false && parseIncludeArchived("1 ") === false,
);
store.set(SEARCH_ARCHIVED_KEY, "1");
expect("读取已存勾选", readIncludeArchived() === true);
store.set(SEARCH_ARCHIVED_KEY, "1.0");
expect("读取损坏值回退未勾选", readIncludeArchived() === false);
rememberIncludeArchived(true);
expect("记录勾选写入键", store.get(SEARCH_ARCHIVED_KEY) === "1" && readIncludeArchived() === true);
rememberIncludeArchived(false);
expect("记录未勾选写入 0", store.get(SEARCH_ARCHIVED_KEY) === "0" && readIncludeArchived() === false);
store.set("other", "value");
rememberIncludeArchived(true);
expect("记录不触碰其他键", store.get("other") === "value");
mode = "throw";
expect("读取异常回退未勾选", readIncludeArchived() === false);
let writeRaised = false;
try {
  rememberIncludeArchived(true);
} catch {
  writeRaised = true;
}
expect("写入异常不抛出", !writeRaised);

console.log(`PASS ${passed}`);
"""

MODULE_FRAGMENTS = (
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    'export const SEARCH_ARCHIVED_KEY = UI_STORAGE_PREFIX + "searchIncludeArchived";',
    "export function parseIncludeArchived(raw: string | null): boolean {",
    'return raw === "1";',
    "export function readIncludeArchived(): boolean {",
    "return parseIncludeArchived(localStorage.getItem(SEARCH_ARCHIVED_KEY));",
    "export function rememberIncludeArchived(include: boolean): void {",
    'localStorage.setItem(SEARCH_ARCHIVED_KEY, include ? "1" : "0");',
)

STORAGE_FRAGMENTS = (
    'export const UI_STORAGE_PREFIX = "boss-harness.ui.";',
)

COMPONENT_FRAGMENTS = (
    'import { readIncludeArchived, rememberIncludeArchived } from "../data/searchPreferences";',
    "const [includeArchived, setIncludeArchived] = useState(readIncludeArchived);",
    "const updateIncludeArchived = (include: boolean) => {",
    "setIncludeArchived(include);",
    "rememberIncludeArchived(include);",
    "setSelectedKey(null);",
    "onChange={event => updateIncludeArchived(event.target.checked)}",
)

ORDERED = (
    # 切换勾选：先更新界面，再记录；只能有这一个写入入口。
    (
        "const updateIncludeArchived = (include: boolean) => {",
        "setIncludeArchived(include);",
        "rememberIncludeArchived(include);",
    ),
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _ordered(fragments: tuple[str, ...], text: str, label: str) -> int:
    position = -1
    for fragment in fragments:
        index = text.find(fragment, position + 1)
        if index < 0:
            raise ValueError(f"{label} 缺少或顺序变化：{fragment}")
        position = index
    return len(fragments)


def _rewrite(source: str) -> str:
    rewritten = source.replace('from "./uiStorage";', 'from "./uiStorage.ts";')
    if 'from "./uiStorage.ts";' not in rewritten:
        raise ValueError(f"{MODULE} 的导入结构已变化，需要更新改写")
    return rewritten


def _check_structure() -> int:
    module = _read(MODULE)
    storage = _read(STORAGE)
    component = _read(COMPONENT)
    checked = _expect(MODULE_FRAGMENTS, module, MODULE)
    checked += _expect(STORAGE_FRAGMENTS, storage, STORAGE)
    checked += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    for group in ORDERED:
        checked += _ordered(group, component, COMPONENT)
    # 反向断言：读写都要有异常回退；首次打开不得硬编码未勾选；切换必须统一经 updateIncludeArchived。
    if module.count("catch {") != 2:
        raise ValueError(f"{MODULE} 读写本地存储都必须捕获异常并退回未勾选")
    if "const [includeArchived, setIncludeArchived] = useState(false)" in component:
        raise ValueError(f"{COMPONENT} 首次打开不得硬编码未勾选，必须读取本地记录")
    if component.count("setIncludeArchived(") != 1:
        raise ValueError(f"{COMPONENT} 的勾选切换必须统一经 updateIncludeArchived 记录")
    if component.count("rememberIncludeArchived(") != 1:
        raise ValueError(f"{COMPONENT} 只能在切换函数里记录勾选")
    return checked + 4


def _check_behaviors() -> int:
    module = _read(MODULE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "searchPreferences.ts").write_text(_rewrite(module), encoding="utf-8")
        (folder / "uiStorage.ts").write_text(_read(STORAGE), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("搜索归档偏好行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"搜索归档偏好行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_search_preferences.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_search_preferences.py")
    if "(#check_search_preferencespy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_search_preferences.py 链接")
    if "共 23 项结构、16 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_search_preferences.py 检查 23 项结构、16 项行为")


def check_search_preferences() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_search_preferences()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"搜索归档偏好核对失败，{error}", file=sys.stderr)
        return 2
    print(f"搜索归档偏好一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
