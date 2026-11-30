import { codePointLength } from "@boss-harness/shared";
import { UI_STORAGE_PREFIX } from "./uiStorage";
import { MESSAGE_SEARCH_MAX_LENGTH, MESSAGE_SEARCH_MIN_LENGTH } from "./searchStatus";

/** 最近搜索的本地存储键；只在渲染层使用，不参与协议。 */
export const RECENT_SEARCH_KEY = UI_STORAGE_PREFIX + "recentSearches";
/** 记入历史与展示的最少字符数（Unicode 码点），与弹窗触发消息搜索的阈值一致。 */
export const RECENT_SEARCH_MIN_LENGTH = MESSAGE_SEARCH_MIN_LENGTH;
export const RECENT_SEARCH_LIMIT = 5;

const normalize = (value: string) => value.normalize("NFKC").toLocaleLowerCase("zh-CN");

/** 去空白、限长、去重并截断；保留用户输入的原始大小写与全角写法。 */
function sanitize(values: unknown[], limit: number): string[] {
  const seen = new Set<string>();
  const result: string[] = [];
  for (const value of values) {
    if (typeof value !== "string") continue;
    const query = value.trim();
    if (codePointLength(query) < RECENT_SEARCH_MIN_LENGTH || codePointLength(query) > MESSAGE_SEARCH_MAX_LENGTH) continue;
    const key = normalize(query);
    if (seen.has(key)) continue;
    seen.add(key);
    result.push(query);
    if (result.length >= limit) break;
  }
  return result;
}

/** 解析存储里的数组；损坏或非数组一律回退为空，避免旧数据阻塞搜索。 */
export function parseRecentSearches(raw: string | null, limit = RECENT_SEARCH_LIMIT): string[] {
  if (!raw) return [];
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return [];
  }
  return Array.isArray(parsed) ? sanitize(parsed, limit) : [];
}

/** 把新查询放到最前；空查询不改变现有历史。 */
export function mergeRecentSearch(list: string[], query: string, limit = RECENT_SEARCH_LIMIT): string[] {
  if (!query.trim()) return sanitize(list, limit);
  return sanitize([query, ...list], limit);
}

function readRaw(): string | null {
  try {
    return localStorage.getItem(RECENT_SEARCH_KEY);
  } catch {
    // 隐私模式或存储被禁用：搜索照常可用，只是不保留历史。
    return null;
  }
}

export function readRecentSearches(): string[] {
  return parseRecentSearches(readRaw());
}

export function rememberRecentSearch(query: string): string[] {
  const next = mergeRecentSearch(readRecentSearches(), query);
  try {
    localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));
  } catch {
    // 写入失败只影响下次会话，当前弹窗仍显示刚记下的条目。
  }
  return next;
}

/**
 * 逐条移除：按与去重相同的归一化键匹配，大小写与全角写法不同的同一条也能删除，
 * 其余条目保留原始写法。删除最后一条时清理存储键，避免留下空数组；
 * 存储不可用时仍返回过滤后的当前列表，本次弹窗与一键清除的行为一致。
 */
export function removeRecentSearch(query: string): string[] {
  const key = normalize(query.trim());
  const next = readRecentSearches().filter(term => normalize(term) !== key);
  try {
    if (next.length) localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));
    else localStorage.removeItem(RECENT_SEARCH_KEY);
  } catch {
    // 写入失败只影响下次会话，当前弹窗仍移除该条。
  }
  return next;
}

export function clearRecentSearches(): void {
  try {
    localStorage.removeItem(RECENT_SEARCH_KEY);
  } catch {
    // 存储不可用时没有需要清理的数据。
  }
}

/**
 * 撤销一键清除：按清除前的顺序恢复并写回存储；非法或重复条目按同一规则过滤，
 * 空列表删除存储键。写入失败只影响下次会话，当前弹窗仍恢复刚清除的条目。
 */
export function restoreRecentSearches(terms: string[]): string[] {
  const next = sanitize(terms, RECENT_SEARCH_LIMIT);
  try {
    if (next.length) localStorage.setItem(RECENT_SEARCH_KEY, JSON.stringify(next));
    else localStorage.removeItem(RECENT_SEARCH_KEY);
  } catch {
    // 写入失败只影响下次会话，当前弹窗仍恢复刚清除的条目。
  }
  return next;
}
