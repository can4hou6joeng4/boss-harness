#!/usr/bin/env python3
"""核对搜索面板「含已归档」的本地偏好解析与回退。

上次勾选「含已归档」后，重新打开搜索面板应保持勾选；首次使用、记录损坏或
存储不可用时回到未勾选。内核对端未声明归档搜索能力（`searchArchived` 为假）
时，本地记录不得改变搜索范围。这里固定命名空间键、只接受精确的 "1"、读写
异常回退，并要求勾选切换统一经同一个函数写回记录、结果路径只使用
`effectiveIncludeArchived` 的有效值。行为侧把真实 `searchPreferences.ts` 与
`uiStorage.ts` 复制到临时目录、改写导入，由 Node 注入可控 `localStorage`
驱动解析边界、读写、异常回退、能力门组合与空态归档提示。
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
SHARED = "packages/shared/src/index.ts"
COMPONENT = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"

EXPECTED = 26

NODE_SCRIPT = """\
import {
  SEARCH_ARCHIVED_KEY,
  effectiveIncludeArchived,
  hiddenArchivedHint,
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
expect("能力存在且记录勾选时纳入归档", effectiveIncludeArchived(true, true) === true);
expect("能力存在但未勾选时不纳入", effectiveIncludeArchived(true, false) === false);
expect("能力缺失时忽略本地勾选", effectiveIncludeArchived(false, true) === false);
expect("能力缺失且未勾选时不纳入", effectiveIncludeArchived(false, false) === false);
expect(
  "归档命中为正整数时给出提示",
  hiddenArchivedHint(3) === "另有 3 个已归档聊天未包含；可在底部勾选「含已归档」。",
);
expect(
  "一千以上使用千分位",
  hiddenArchivedHint(1234) === "另有 1,234 个已归档聊天未包含；可在底部勾选「含已归档」。",
);
expect("零命中不提示", hiddenArchivedHint(0) === null);
expect("负数不提示", hiddenArchivedHint(-1) === null);
expect("小数不提示", hiddenArchivedHint(1.5) === null);
expect("NaN 不提示", hiddenArchivedHint(Number.NaN) === null);

console.log(`PASS ${passed}`);
"""

MODULE_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    'export const SEARCH_ARCHIVED_KEY = UI_STORAGE_PREFIX + "searchIncludeArchived";',
    "export function parseIncludeArchived(raw: string | null): boolean {",
    'return raw === "1";',
    "export function readIncludeArchived(): boolean {",
    "return parseIncludeArchived(localStorage.getItem(SEARCH_ARCHIVED_KEY));",
    "export function rememberIncludeArchived(include: boolean): void {",
    'localStorage.setItem(SEARCH_ARCHIVED_KEY, include ? "1" : "0");',
    "export function effectiveIncludeArchived(searchArchived: boolean, remembered: boolean): boolean {",
    "return searchArchived && remembered;",
    "export function hiddenArchivedHint(count: number): string | null {",
    "if (!Number.isInteger(count) || count <= 0) return null;",
    "return `另有 ${formatCount(count)} 个已归档聊天未包含；可在底部勾选「含已归档」。`;",
)

STORAGE_FRAGMENTS = (
    'export const UI_STORAGE_PREFIX = "boss-harness.ui.";',
)

COMPONENT_FRAGMENTS = (
    'import { effectiveIncludeArchived, hiddenArchivedHint, readIncludeArchived, rememberIncludeArchived } from "../data/searchPreferences";',
    "const [includeArchived, setIncludeArchived] = useState(readIncludeArchived);",
    "const updateIncludeArchived = (include: boolean) => {",
    "setIncludeArchived(include);",
    "rememberIncludeArchived(include);",
    "setSelectedKey(null);",
    "const includeArchivedScope = effectiveIncludeArchived(searchArchived, includeArchived);",
    "const hiddenArchivedCount = !includeArchivedScope",
    "? sessionRows(folders, query, { includeArchived: true }).filter(row => row.session.archived === true).length",
    "const archivedHint = searchArchived && query.trim() ? hiddenArchivedHint(hiddenArchivedCount) : null;",
    "const empty = searchEmptyCopy(query, shownMessageState, searchMessages, hiddenArchivedCount, searchArchived);",
    "const emptyVisible = !sessionOptions.length && !messageOptions.length && shownMessageState !== \"loading\";",
    "const archivedEmpty = emptyVisible && hiddenArchivedCount > 0 && (!query.trim() || !searchArchived);",
    '{emptyVisible && <div className="search-empty" id={emptyId} role={archivedEmpty ? "status" : undefined}>',
    "const listId = useId(), statusId = useId(), hintId = useId(), emptyId = useId();",
    "aria-describedby={archivedHint ? `${statusId} ${hintId}` : archivedEmpty ? `${statusId} ${emptyId}` : statusId}",
    "onChange={event => updateIncludeArchived(event.target.checked)}",
    "{archivedHint && <span className=\"search-archived-hint\" id={hintId} role=\"status\">{archivedHint}</span>}",
)

ORDERED = (
    # 切换勾选：先更新界面，再记录；只能有这一个写入入口。
    (
        "const updateIncludeArchived = (include: boolean) => {",
        "setIncludeArchived(include);",
        "rememberIncludeArchived(include);",
    ),
    # 归档提示跟在状态行后面、结果列表之前：任何结果状态下都显示一次，空态不重复。
    (
        '<p id={statusId} role="status">{status}</p>',
        '{archivedHint && <span className="search-archived-hint" id={hintId} role="status">{archivedHint}</span>}',
        '<div id={listId} role="listbox"',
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
    rewritten = rewritten.replace('from "@boss-harness/shared"', 'from "./shared.ts"')
    if 'from "./uiStorage.ts";' not in rewritten or 'from "./shared.ts"' not in rewritten:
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
    if component.count("hiddenArchivedHint(") != 1:
        raise ValueError(f"{COMPONENT} 空态归档提示必须只经 hiddenArchivedHint 计算一次")
    if component.count('className="search-archived-hint"') != 1:
        raise ValueError(f"{COMPONENT} 归档提示只能渲染一次，空态不得重复")
    # 提示必须能被屏幕阅读器感知：live region + 输入框描述；不得退回普通 span 或只描述状态行。
    if '<span className="search-archived-hint">{archivedHint}</span>' in component:
        raise ValueError(f"{COMPONENT} 归档提示必须是 live region 并带稳定 id")
    if "aria-describedby={statusId}" in component:
        raise ValueError(f"{COMPONENT} 输入框的 aria-describedby 必须在提示存在时包含提示 id")
    # 空态 live region 只服务归档专属文案；普通空态仍由状态行播报，避免重复打断。
    if component.count('role={archivedEmpty ? "status" : undefined}') != 1:
        raise ValueError(f"{COMPONENT} 归档专属空态必须按条件进入 live region")
    if component.count("id={emptyId}") != 1:
        raise ValueError(f"{COMPONENT} 空态 id 只能出现一次")
    # 结果路径只认「能力存在且勾选」的有效值，不得直接用裸 includeArchived。
    for banned, reason in (
        ("{ includeArchived }", "会话行不得直接使用裸勾选值"),
        ("MESSAGE_SEARCH_LIMIT, includeArchived)", "消息搜索请求必须使用有效值"),
        ("visibleThreadSearchHits(hitBatch, query, includeArchived,", "消息命中过滤必须使用有效值"),
        ("liveMessageSearchState(messageState, query, includeArchived,", "检索状态必须使用有效值"),
        ("[query, searchMessages, includeArchived]", "effect 依赖必须使用有效值"),
    ):
        if banned in component:
            raise ValueError(f"{COMPONENT} {reason}：出现 {banned}")
    return checked + 14


def _check_behaviors() -> int:
    module = _read(MODULE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "searchPreferences.ts").write_text(_rewrite(module), encoding="utf-8")
        (folder / "uiStorage.ts").write_text(_read(STORAGE), encoding="utf-8")
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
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
    if "共 53 项结构、26 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_search_preferences.py 检查 53 项结构、26 项行为")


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
