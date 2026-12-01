#!/usr/bin/env python3
"""核对驾驶舱分区记忆的存储解析与回退。

打开驾驶舱时恢复上次查看的分区；首次打开、记录损坏或存储不可用时回到总览。
这里固定命名空间键、只接受四个分区标识的精确匹配、读写异常回退，并要求
键盘导航与点击都经同一个切换函数写入记录。行为侧把真实
`cockpitTabPreference.ts`、`cockpitTabs.ts` 与 `uiStorage.ts` 复制到临时目录、
改写导入，由 Node 注入可控 `localStorage` 驱动解析边界、读写与异常回退。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
MODULE = "apps/desktop/src/renderer/src/data/cockpitTabPreference.ts"
TABS = "apps/desktop/src/renderer/src/data/cockpitTabs.ts"
STORAGE = "apps/desktop/src/renderer/src/data/uiStorage.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"

EXPECTED = 14

NODE_SCRIPT = """\
import {
  COCKPIT_TAB_KEY,
  parseCockpitTab,
  readCockpitTab,
  rememberCockpitTab,
} from "./cockpitTabPreference.ts";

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

expect("命名空间键", COCKPIT_TAB_KEY === "boss-harness.ui.cockpitTab");
expect("空存储读取回退总览", readCockpitTab() === "overview");
expect(
  "四个合法分区原样解析",
  ["overview", "turns", "approvals", "catalog"].every(tab => parseCockpitTab(tab) === tab),
);
expect("解析 null 回退总览", parseCockpitTab(null) === "overview");
expect("解析空串回退总览", parseCockpitTab("") === "overview");
expect("解析未知值回退总览", parseCockpitTab("settings") === "overview");
expect("大小写不折叠", parseCockpitTab("Overview") === "overview");
expect(
  "首尾空白不修剪",
  parseCockpitTab(" overview") === "overview" && parseCockpitTab("overview ") === "overview",
);
store.set(COCKPIT_TAB_KEY, "approvals");
expect("读取已存分区", readCockpitTab() === "approvals");
store.set(COCKPIT_TAB_KEY, "bad");
expect("读取损坏值回退总览", readCockpitTab() === "overview");
rememberCockpitTab("catalog");
expect("记录写入键", store.get(COCKPIT_TAB_KEY) === "catalog" && readCockpitTab() === "catalog");
store.set("other", "value");
rememberCockpitTab("turns");
expect("记录不触碰其他键", store.get("other") === "value");
mode = "throw";
expect("读取异常回退总览", readCockpitTab() === "overview");
let writeRaised = false;
try {
  rememberCockpitTab("approvals");
} catch {
  writeRaised = true;
}
expect("写入异常不抛出", !writeRaised);

console.log(`PASS ${passed}`);
"""

FRAGMENTS = (
    'import { COCKPIT_TAB_KEYS, type CockpitTab } from "./cockpitTabs";',
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    'export const COCKPIT_TAB_KEY = UI_STORAGE_PREFIX + "cockpitTab";',
    "export function parseCockpitTab(raw: string | null): CockpitTab {",
    'return (COCKPIT_TAB_KEYS as readonly string[]).includes(raw ?? "") ? (raw as CockpitTab) : "overview";',
    "export function readCockpitTab(): CockpitTab {",
    "return parseCockpitTab(localStorage.getItem(COCKPIT_TAB_KEY));",
    "export function rememberCockpitTab(tab: CockpitTab): void {",
    "localStorage.setItem(COCKPIT_TAB_KEY, tab);",
)

STORAGE_FRAGMENTS = (
    'export const UI_STORAGE_PREFIX = "boss-harness.ui.";',
)

COMPONENT_FRAGMENTS = (
    'import { readCockpitTab, rememberCockpitTab } from "../data/cockpitTabPreference";',
    "const [activeTab, setActiveTab] = useState<CockpitTab>(() => readCockpitTab());",
    "const selectTab = (tab: CockpitTab) => {",
    "setActiveTab(tab);",
    "rememberCockpitTab(tab);",
    "selectTab(target.key);",
    "onClick={() => selectTab(tab.key)}",
)

ORDERED = (
    # 切换分区：先更新界面，再记录；键盘与点击共用这个函数。
    (
        "const selectTab = (tab: CockpitTab) => {",
        "setActiveTab(tab);",
        "rememberCockpitTab(tab);",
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
    rewritten = source.replace('from "./cockpitTabs";', 'from "./cockpitTabs.ts";')
    rewritten = rewritten.replace('from "./uiStorage";', 'from "./uiStorage.ts";')
    if 'from "./cockpitTabs.ts";' not in rewritten or 'from "./uiStorage.ts";' not in rewritten:
        raise ValueError(f"{MODULE} 的导入结构已变化，需要更新改写")
    return rewritten


def _check_structure() -> int:
    module = _read(MODULE)
    tabs = _read(TABS)
    storage = _read(STORAGE)
    component = _read(COMPONENT)
    checked = _expect(FRAGMENTS, module, MODULE)
    checked += _expect(STORAGE_FRAGMENTS, storage, STORAGE)
    checked += _expect(COMPONENT_FRAGMENTS, component, COMPONENT)
    if "export const COCKPIT_TAB_KEYS" not in tabs:
        raise ValueError(f"{TABS} 缺少分区标识清单")
    checked += 1
    for group in ORDERED:
        checked += _ordered(group, component, COMPONENT)
    # 反向断言：读写都要有异常回退；首次打开不得硬编码总览；切换必须统一经 selectTab。
    if module.count("catch {") != 2:
        raise ValueError(f"{MODULE} 读写本地存储都必须捕获异常并退回总览")
    if 'useState<CockpitTab>("overview")' in component:
        raise ValueError(f"{COMPONENT} 首次打开不得硬编码总览，必须读取本地记录")
    if component.count("setActiveTab(") != 1:
        raise ValueError(f"{COMPONENT} 的分区切换必须统一经 selectTab 记录")
    return checked + 3


def _check_behaviors() -> int:
    module = _read(MODULE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "cockpitTabPreference.ts").write_text(_rewrite(module), encoding="utf-8")
        (folder / "cockpitTabs.ts").write_text(_read(TABS), encoding="utf-8")
        (folder / "uiStorage.ts").write_text(_read(STORAGE), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("驾驶舱分区记忆行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"驾驶舱分区记忆行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> None:
    docs = _read(DOCS)
    if "`check_cockpit_tab_preference.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_cockpit_tab_preference.py")
    if "(#check_cockpit_tab_preferencepy)" not in docs:
        raise ValueError(f"{DOCS} 索引缺少 check_cockpit_tab_preference.py 链接")
    if "共 24 项结构、14 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_cockpit_tab_preference.py 检查 24 项结构、14 项行为")


def check_cockpit_tab_preference() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_cockpit_tab_preference()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"驾驶舱分区记忆核对失败，{error}", file=sys.stderr)
        return 2
    print(f"驾驶舱分区记忆一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
