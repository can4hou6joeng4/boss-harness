#!/usr/bin/env python3
"""核对最近搜索的阈值来源、去重、逐条移除与本地存储回退。

搜索弹窗的最近搜索存在渲染层本地存储：存储可能损坏、被禁用或写入失败，
阈值与消息搜索共用同一组常量。这里固定解析、去重、限长、逐条移除与回退行为，
避免把损坏数据带进渲染，或让两个阈值各自漂移。
"""

from __future__ import annotations

from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
RECENT = "apps/desktop/src/renderer/src/data/recentSearches.ts"
DIALOG = "apps/desktop/src/renderer/src/components/SearchDialog.tsx"

FRAGMENTS = (
    'import { MESSAGE_SEARCH_MAX_LENGTH, MESSAGE_SEARCH_MIN_LENGTH } from "./searchStatus";',
    'export const RECENT_SEARCH_KEY = UI_STORAGE_PREFIX + "recentSearches";',
    "export const RECENT_SEARCH_MIN_LENGTH = MESSAGE_SEARCH_MIN_LENGTH;",
    "export const RECENT_SEARCH_LIMIT = 5;",
    'const normalize = (value: string) => value.normalize("NFKC").toLocaleLowerCase("zh-CN");',
    'if (typeof value !== "string") continue;',
    "const query = value.trim();",
    "if (codePointLength(query) < RECENT_SEARCH_MIN_LENGTH || codePointLength(query) > MESSAGE_SEARCH_MAX_LENGTH) continue;",
    "const key = normalize(query);",
    "if (seen.has(key)) continue;",
    "result.push(query);",
    "if (result.length >= limit) break;",
    "if (!raw) return [];",
    "parsed = JSON.parse(raw);",
    "return Array.isArray(parsed) ? sanitize(parsed, limit) : [];",
    "if (!query.trim()) return sanitize(list, limit);",
    "return sanitize([query, ...list], limit);",
    "const next = mergeRecentSearch(readRecentSearches(), query);",
    "localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));",
    "return next;",
    "localStorage.removeItem(RECENT_SEARCH_KEY);",
    "export function restoreRecentSearches(terms: string[]): string[] {",
    "const next = sanitize(terms, RECENT_SEARCH_LIMIT);",
    "// 写入失败只影响下次会话，当前弹窗仍恢复刚清除的条目。",
)

REMOVE_FRAGMENTS = (
    "export function removeRecentSearch(query: string): string[] {",
    "const key = normalize(query.trim());",
    "const next = readRecentSearches().filter(term => normalize(term) !== key);",
    "if (next.length) localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));",
    "else localStorage.removeItem(RECENT_SEARCH_KEY);",
    "return next;",
)

DIALOG_FRAGMENTS = (
    "rememberRecentSearch, removeRecentSearch, restoreRecentSearches, RECENT_SEARCH_MIN_LENGTH",
    "const pendingRecentFocus = useRef<number | null>(null);",
    "const [recentUndo, setRecentUndo] = useState<{ terms: string[]; message: string; focusIndex: number } | null>(null);",
    "const undoRecentChange = (): void => {",
    "if (!recentUndo) return;",
    "pendingRecentFocus.current = recentUndo.focusIndex;",
    "setRecent(restoreRecentSearches(recentUndo.terms));",
    "setRecentUndo(null);",
    '<div className="search-recent" role="group" aria-label="最近搜索" ref={recentRef}>',
    '{recent.map((term, index) => <span className="search-recent-item" key={term}>',
    'className="search-recent-chip" title={term}',
    'aria-label={`从最近搜索中移除「${term}」`}',
    "onClick={() => { setRecentUndo({ terms: recent, message: `已移除「${term}」`, focusIndex: index }); pendingRecentFocus.current = index; setRecent(removeRecentSearch(term)); }}",
    'aria-label="清除最近搜索"',
    'onClick={() => { setRecentUndo({ terms: recent, message: "已清除最近搜索", focusIndex: 0 }); pendingRecentFocus.current = 0; clearRecentSearches(); setRecent([]); }}',
    '<span role="status">{recentUndo.message}</span>',
    '<button type="button" className="search-recent-undo-action" onClick={undoRecentChange}>撤销</button>',
    'const target = buttons?.length ? buttons[Math.min(index, buttons.length - 1)] : null;',
    "if (target) target.focus(); else inputRef.current?.focus();",
)

ORDERED = (
    # 读取：存储不可用时回退 null，不抛出。
    (
        "function readRaw(): string | null {",
        "    return localStorage.getItem(RECENT_SEARCH_KEY);",
        "  } catch {",
        "    // 隐私模式或存储被禁用：搜索照常可用，只是不保留历史。",
        "    return null;",
    ),
    # 解析：损坏 JSON 与非数组都回退为空。
    (
        "export function parseRecentSearches(raw: string | null, limit = RECENT_SEARCH_LIMIT): string[] {",
        "if (!raw) return [];",
        "  try {",
        "    parsed = JSON.parse(raw);",
        "  } catch {",
        "    return [];",
        "  return Array.isArray(parsed) ? sanitize(parsed, limit) : [];",
    ),
    # 写入：先合并再写，写入失败仍返回当前列表。
    (
        "export function rememberRecentSearch(query: string): string[] {",
        "const next = mergeRecentSearch(readRecentSearches(), query);",
        "  try {\n    localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));",
        "  } catch {",
        "  return next;",
    ),
    # 清除：存储不可用时没有需要清理的数据。
    (
        "export function clearRecentSearches(): void {",
        "  try {\n    localStorage.removeItem(RECENT_SEARCH_KEY);",
        "  } catch {",
    ),
    # 撤销清除：先按同一规则过滤，再按清除前的顺序写回；空列表删除存储键。
    (
        "export function restoreRecentSearches(terms: string[]): string[] {",
        "const next = sanitize(terms, RECENT_SEARCH_LIMIT);",
        "  try {\n    if (next.length) localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));",
        "    else localStorage.removeItem(RECENT_SEARCH_KEY);",
        "  } catch {",
        "  return next;",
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


def check_recent_search() -> int:
    recent = _read(RECENT)
    dialog = _read(DIALOG)
    checked = 0
    checked += _expect(FRAGMENTS, recent, RECENT)
    checked += _expect(REMOVE_FRAGMENTS, recent, RECENT)
    checked += _expect(DIALOG_FRAGMENTS, dialog, DIALOG)
    for group in ORDERED:
        checked += _ordered(group, recent, RECENT)
    # 反向断言：阈值只能引用消息搜索常量，不得重新写死数字。
    if re.search(r"RECENT_SEARCH_MIN_LENGTH\s*=\s*\d", recent):
        raise ValueError(f"{RECENT} 的最短长度必须引用 MESSAGE_SEARCH_MIN_LENGTH，不得写死数字")
    # 去重键必须先归一化，不得直接用原始大小写判断。
    if re.search(r"seen\.has\(query\)", recent):
        raise ValueError(f"{RECENT} 的去重必须使用 NFKC 小写归一化后的键")
    # 逐条移除必须用同一归一化键比对两侧，且不得把未过滤的原值写回。
    if re.search(r"filter\(term => term !== query\)", recent):
        raise ValueError(f"{RECENT} 的逐条移除必须用 NFKC 小写归一化键匹配")
    if re.search(r"JSON\.stringify\(readRecentSearches\(\)\)", recent):
        raise ValueError(f"{RECENT} 的逐条移除必须写回过滤后的列表")
    # 移除与清除都必须先记录焦点目标，不能让触发按钮卸载后焦点落回页面根部。
    if re.search(r"onClick=\{\(\) => setRecent\(removeRecentSearch\(term\)\)\}", dialog):
        raise ValueError(f"{DIALOG} 的逐条移除必须在更新列表前记录焦点目标")
    # 逐条移除与一键清除都必须先保存快照，否则撤销无从恢复。
    if "onClick={() => { pendingRecentFocus.current = index; setRecent(removeRecentSearch(term)); }}" in dialog:
        raise ValueError(f"{DIALOG} 的逐条移除必须在更新列表前保留撤销快照")
    if "onClick={() => { pendingRecentFocus.current = 0; clearRecentSearches(); setRecent([]); }}" in dialog:
        raise ValueError(f"{DIALOG} 的一键清除必须在清空前保留撤销快照")
    # 撤销必须写回同一过滤规则处理后的列表，不得把快照原样写进存储。
    if re.search(r"JSON\.stringify\(terms\)", recent):
        raise ValueError(f"{RECENT} 的撤销必须写回过滤后的列表")
    return checked + 8


def main() -> int:
    try:
        checked = check_recent_search()
    except ValueError as error:
        print(f"最近搜索核对失败，{error}", file=sys.stderr)
        return 2
    print(f"最近搜索一致：{checked} 项阈值来源、去重、逐条撤销、清除撤销、焦点回退与存储回退")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
