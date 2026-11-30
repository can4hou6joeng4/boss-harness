#!/usr/bin/env python3
"""核对导出默认值的解析、整体回退与唯一写入。

导出对话框会记住上次的视图与格式；记录损坏、类型不对或任一枚举非法都必须
回到同一组默认值，不能把半份偏好带进下一次导出。这里固定命名空间键、整体
回退条件与唯一写入点，行为侧把真实 `exportDefaults.ts` 与 `uiStorage.ts`
复制到临时目录、改写导入，由 Node 注入可控 `localStorage` 驱动解析边界、
读写与异常回退。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
EXPORT = "apps/desktop/src/renderer/src/data/exportDefaults.ts"
STORAGE = "apps/desktop/src/renderer/src/data/uiStorage.ts"

EXPECTED = 26

NODE_SCRIPT = """\
import {
  EXPORT_DEFAULTS_KEY,
  DEFAULT_EXPORT_DEFAULTS,
  parseExportDefaults,
  serializeExportDefaults,
  readExportDefaults,
  rememberExportDefaults,
} from "./exportDefaults.ts";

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

const DEFAULT_JSON = JSON.stringify({ view: "branch", format: "markdown" });
function isDefault(value: unknown): boolean {
  return JSON.stringify(value) === DEFAULT_JSON;
}

expect("命名空间键", EXPORT_DEFAULTS_KEY === "boss-harness.ui.exportDefaults");
expect("默认值", isDefault(DEFAULT_EXPORT_DEFAULTS));
expect("解析 null", isDefault(parseExportDefaults(null)));
expect("解析 undefined", isDefault(parseExportDefaults(undefined)));
expect("解析非字符串", isDefault(parseExportDefaults(7 as any)));
expect("解析空字符串", isDefault(parseExportDefaults("")));
expect("解析损坏 JSON", isDefault(parseExportDefaults("{")));
expect("解析 JSON null", isDefault(parseExportDefaults("null")));
expect("解析数组", isDefault(parseExportDefaults("[]")));
expect("解析数字字面量", isDefault(parseExportDefaults("42")));
expect("解析字符串字面量", isDefault(parseExportDefaults('"x"')));
expect(
  "非法视图整体回退",
  isDefault(parseExportDefaults('{"view":"full","format":"json"}')),
);
expect(
  "非法格式整体回退",
  isDefault(parseExportDefaults('{"view":"log","format":"pdf"}')),
);
expect(
  "枚举大小写敏感",
  isDefault(parseExportDefaults('{"view":"Branch","format":"markdown"}')),
);
const logJson = parseExportDefaults('{"view":"log","format":"json"}');
expect("保留合法组合", logJson.view === "log" && logJson.format === "json");
const branchHtml = parseExportDefaults('{"view":"branch","format":"html"}');
expect("保留另一组合", branchHtml.view === "branch" && branchHtml.format === "html");
const withUnknown = parseExportDefaults(
  '{"view":"log","format":"html","threadId":"secret","title":"x"}',
) as Record<string, unknown>;
expect(
  "未知键忽略",
  Object.keys(withUnknown).length === 2 &&
    !("threadId" in withUnknown) &&
    !("title" in withUnknown),
);
expect(
  "规范序列化",
  serializeExportDefaults("log", "html") === '{"view":"log","format":"html"}' &&
    serializeExportDefaults("branch", "markdown") === DEFAULT_JSON,
);

store.clear();
expect("空存储读取", isDefault(readExportDefaults()));
store.set(EXPORT_DEFAULTS_KEY, '{"view":"log","format":"json"}');
const stored = readExportDefaults();
expect("读取合法存储", stored.view === "log" && stored.format === "json");
mode = "throw";
expect("读取异常回退", isDefault(readExportDefaults()));
mode = "ok";

store.clear();
rememberExportDefaults("log", "html");
expect(
  "写入规范字符串",
  store.get(EXPORT_DEFAULTS_KEY) === '{"view":"log","format":"html"}',
);
const written = JSON.parse(store.get(EXPORT_DEFAULTS_KEY)!) as Record<string, unknown>;
expect("写入只含两个键", Object.keys(written).length === 2);
const roundTrip = readExportDefaults();
expect("写入后可读回", roundTrip.view === "log" && roundTrip.format === "html");
store.set("other", "value");
rememberExportDefaults("branch", "json");
expect("不触碰其他键", store.get("other") === "value");
mode = "throw";
let raised = false;
try {
  rememberExportDefaults("log", "markdown");
} catch {
  raised = true;
}
expect("写入异常不抛出", !raised);
mode = "ok";
store.clear();

console.log(`PASS ${passed}`);
"""

FRAGMENTS = (
    'import { UI_STORAGE_PREFIX } from "./uiStorage";',
    "export interface ExportDefaults {",
    'view: "branch" | "log";',
    'format: "markdown" | "json" | "html";',
    "export const EXPORT_DEFAULTS_KEY = `${UI_STORAGE_PREFIX}exportDefaults`;",
    'export const DEFAULT_EXPORT_DEFAULTS: ExportDefaults = { view: "branch", format: "markdown" };',
    "export function parseExportDefaults(raw: string | null | undefined): ExportDefaults {",
    'if (typeof raw !== "string") return DEFAULT_EXPORT_DEFAULTS;',
    "value = JSON.parse(raw);",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return DEFAULT_EXPORT_DEFAULTS;',
    'const valid = record.view === "branch" || record.view === "log";',
    'const formatValid = record.format === "markdown" || record.format === "json" || record.format === "html";',
    "if (!valid || !formatValid) return DEFAULT_EXPORT_DEFAULTS;",
    'export function serializeExportDefaults(view: ExportDefaults["view"], format: ExportDefaults["format"]): string {',
    "return JSON.stringify({ view, format });",
    "export function readExportDefaults(): ExportDefaults {",
    "return parseExportDefaults(localStorage.getItem(EXPORT_DEFAULTS_KEY));",
    'export function rememberExportDefaults(view: ExportDefaults["view"], format: ExportDefaults["format"]): void {',
    "localStorage.setItem(EXPORT_DEFAULTS_KEY, serializeExportDefaults(view, format));",
)

STORAGE_FRAGMENTS = (
    'export const UI_STORAGE_PREFIX = "boss-harness.ui.";',
)

ORDERED = (
    # 解析：类型 → JSON → 对象 → 两个枚举 → 整体回退。
    (
        "export function parseExportDefaults(raw: string | null | undefined): ExportDefaults {",
        'if (typeof raw !== "string") return DEFAULT_EXPORT_DEFAULTS;',
        "value = JSON.parse(raw);",
        'if (!value || typeof value !== "object" || Array.isArray(value)) return DEFAULT_EXPORT_DEFAULTS;',
        'const valid = record.view === "branch" || record.view === "log";',
        'const formatValid = record.format === "markdown" || record.format === "json" || record.format === "html";',
        "if (!valid || !formatValid) return DEFAULT_EXPORT_DEFAULTS;",
    ),
    # 写入：唯一 setItem，值只来自规范序列化。
    (
        'export function rememberExportDefaults(view: ExportDefaults["view"], format: ExportDefaults["format"]): void {',
        "localStorage.setItem(EXPORT_DEFAULTS_KEY, serializeExportDefaults(view, format));",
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
    if 'from "./uiStorage";' not in source:
        raise ValueError(f"{EXPORT} 的导入结构已变化，需要更新改写")
    return source.replace('from "./uiStorage";', 'from "./uiStorage.ts";')


def _check_structure(source: str, storage: str) -> int:
    checked = 0
    checked += _expect(FRAGMENTS, source, EXPORT)
    checked += _expect(STORAGE_FRAGMENTS, storage, STORAGE)
    for group in ORDERED:
        checked += _ordered(group, source, EXPORT)
    # 反向断言：三个入口都要有异常回退；写入只有一处；偏好不夹带会话与路径。
    if source.count("catch {") != 3:
        raise ValueError(f"{EXPORT} 解析、读取与写入都必须捕获异常并回退默认")
    if source.count("localStorage.setItem(") != 1:
        raise ValueError(f"{EXPORT} 只允许一处写入，且必须写入规范序列化结果")
    for forbidden in ("threadId", "title", "filePath", "suggestedFileName", "content"):
        if forbidden in source:
            raise ValueError(f"{EXPORT} 不得保存 {forbidden}，只允许视图与格式两个枚举")
    return checked + 3


def _check_behaviors() -> int:
    source = _read(EXPORT)
    storage = _read(STORAGE)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "exportDefaults.ts").write_text(_rewrite(source), encoding="utf-8")
        (folder / "uiStorage.ts").write_text(storage, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("导出默认值行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"导出默认值行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_export_defaults.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_export_defaults.py")
    if "共 32 项结构、26 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_export_defaults.py 检查 32 项结构、26 项行为")
    return 2


def check_export_defaults() -> tuple[int, int]:
    source = _read(EXPORT)
    storage = _read(STORAGE)
    structure = _check_structure(source, storage)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_export_defaults()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"导出默认值核对失败，{error}", file=sys.stderr)
        return 2
    print(f"导出默认值一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
