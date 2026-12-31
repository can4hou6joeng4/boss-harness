#!/usr/bin/env python3
"""核对 session/error 通知的形状校验与单行摘要。

提示条把正文直接渲染为 React 子节点：对象或数组会让整屏落入错误边界，
非字符串的会话标识会污染错误缓存。结构侧固定会话标识上限、正文的空白
折叠与按 Unicode 码点判断上限和截断、缺省正文的通用文案，以及无法识别时
整条丢弃；行为侧把真实 `sessionErrorNotice.ts` 与共享 `shared/index.ts`
复制到临时目录、改写导入，由 Node 驱动形状校验、码点边界与截断行为。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DOCS = "docs/TECHNICAL_REFERENCE.md"
NOTICE = "apps/desktop/src/renderer/src/data/sessionErrorNotice.ts"
SHARED = "packages/shared/src/index.ts"

EXPECTED = 34

NODE_SCRIPT = """\
import { codePointLength } from "./shared.ts";
import { SESSION_ERROR_FALLBACK, providerFailureSummary, sessionErrorNoticeOf } from "./sessionErrorNotice.ts";

let passed = 0;
function expect(label: string, condition: boolean): void {
  if (!condition) {
    console.error(`FAIL ${label}`);
    process.exit(1);
  }
  passed += 1;
}
const same = (a: any, b: any): boolean => JSON.stringify(a) === JSON.stringify(b);
const clip = (input: string): string => sessionErrorNoticeOf({ threadId: "t", message: input })?.message ?? "";
const loneSurrogate = (input: string): boolean => [...input].some(character => {
  const point = character.codePointAt(0) ?? 0;
  return point >= 0xd800 && point <= 0xdfff;
});

expect(
  "非对象被拒绝",
  sessionErrorNoticeOf(null) === null
    && sessionErrorNoticeOf(undefined) === null
    && sessionErrorNoticeOf("x") === null
    && sessionErrorNoticeOf([]) === null,
);
expect("缺会话标识被拒绝", sessionErrorNoticeOf({}) === null);
const arrayLike: any = [];
arrayLike.threadId = "t";
expect("数组参数被拒绝", sessionErrorNoticeOf(arrayLike) === null);
expect("空会话标识被拒绝", sessionErrorNoticeOf({ threadId: "" }) === null);
expect("超长会话标识被拒绝", sessionErrorNoticeOf({ threadId: "a".repeat(201) }) === null);
expect(
  "上限会话标识可用",
  same(sessionErrorNoticeOf({ threadId: "a".repeat(200) }), {
    threadId: "a".repeat(200),
    message: SESSION_ERROR_FALLBACK,
  }),
);
expect(
  "缺省正文回退通用文案",
  same(sessionErrorNoticeOf({ threadId: "t" }), { threadId: "t", message: SESSION_ERROR_FALLBACK }),
);
expect(
  "null 正文回退通用文案",
  same(sessionErrorNoticeOf({ threadId: "t", message: null }), {
    threadId: "t",
    message: SESSION_ERROR_FALLBACK,
  }),
);
expect(
  "空白正文回退通用文案",
  same(sessionErrorNoticeOf({ threadId: "t", message: "  \\n\\t " }), {
    threadId: "t",
    message: SESSION_ERROR_FALLBACK,
  }),
);
expect(
  "非字符串正文被拒绝",
  sessionErrorNoticeOf({ threadId: "t", message: {} }) === null
    && sessionErrorNoticeOf({ threadId: "t", message: 42 }) === null,
);
expect(
  "正文本原样保留",
  same(sessionErrorNoticeOf({ threadId: "t", message: "出错了" }), {
    threadId: "t",
    message: "出错了",
  }),
);
expect(
  "空白折叠为单空格",
  sessionErrorNoticeOf({ threadId: "t", message: "  a\\n\\n b\\tc  " })?.message === "a b c",
);
expect(
  "会话标识原样保留",
  sessionErrorNoticeOf({ threadId: " abc ", message: "x" })?.threadId === " abc ",
);
const long = "字".repeat(600);
expect("六百字不截断", sessionErrorNoticeOf({ threadId: "t", message: long })?.message === long);
const longer = "字".repeat(601);
const clipped = sessionErrorNoticeOf({ threadId: "t", message: longer })?.message ?? "";
expect(
  "超限截断补省略号",
  clipped === "字".repeat(599) + "…" && clipped.length === 600,
);
const ascii600 = "a".repeat(600);
expect("600 个 ASCII 码点不截断", clip(ascii600) === ascii600);
const emoji600 = "😀".repeat(600);
expect("600 个 emoji 码点不截断", clip(emoji600) === emoji600 && codePointLength(emoji600) === 600);
const mixed600 = "😀a".repeat(300);
expect("600 个混合码点不截断", clip(mixed600) === mixed600 && codePointLength(mixed600) === 600);
const ascii601 = "a".repeat(601);
const asciiClip = clip(ascii601);
expect(
  "601 个 ASCII 码点按码点截断",
  asciiClip === "a".repeat(599) + "…" && codePointLength(asciiClip) === 600,
);
const emoji601 = "😀".repeat(601);
const emojiClip = clip(emoji601);
expect(
  "601 个 emoji 保留 599 个码点",
  emojiClip === "😀".repeat(599) + "…" && codePointLength(emojiClip) === 600 && !loneSurrogate(emojiClip),
);
const mixed601 = mixed600 + "x";
const mixedClip = clip(mixed601);
expect(
  "601 个混合码点按码点截断",
  mixedClip === "😀a".repeat(299) + "😀…"
    && codePointLength(mixedClip) === 600
    && (mixedClip as any).isWellFormed() === true,
);
const trailing = "a".repeat(598) + " " + "b".repeat(5);
expect(
  "截断后去掉尾部空白再补省略号",
  clip(trailing) === "a".repeat(598) + "…" && codePointLength(clip(trailing)) === 599,
);
const surrogate = "a".repeat(598) + "\\u{1F600}" + "bc";
const safe = sessionErrorNoticeOf({ threadId: "t", message: surrogate })?.message ?? "";
expect(
  "补充平面字符不被切开",
  safe === "a".repeat(598) + "\\u{1F600}…" && !loneSurrogate(safe) && codePointLength(safe) === 600,
);
const keys = Object.keys(sessionErrorNoticeOf({ threadId: "t", extra: 1 }) ?? {}).sort();
expect("多余字段被丢弃", same(keys, ["message", "threadId"]));
const auth = sessionErrorNoticeOf({ threadId: "t", message: "上游 401", errorInfo: { provider: "openai", source: "http_error", statusCode: 401, retryable: false } });
expect(
  "401 保留白名单字段并映射检查凭据",
  auth?.errorInfo?.provider === "openai" && auth?.errorInfo?.statusCode === 401
    && providerFailureSummary(auth?.errorInfo ?? { provider: "openai", source: "http_error" }) === "模型认证失败，请检查模型配置与凭据；不可自动重试，请检查模型配置",
);
const forbidden = sessionErrorNoticeOf({ threadId: "t", message: "上游 403", errorInfo: { provider: "anthropic", source: "http_error", statusCode: 403 } });
expect("403 映射检查凭据", forbidden?.errorInfo?.statusCode === 403
  && providerFailureSummary(forbidden?.errorInfo ?? { provider: "anthropic", source: "http_error" }) === "模型认证失败，请检查模型配置与凭据");
const quota = sessionErrorNoticeOf({ threadId: "t", message: "额度", errorInfo: { provider: "openai", source: "http_error", statusCode: 402 } });
expect("402 映射充值或换模型", quota?.errorInfo?.statusCode === 402
  && providerFailureSummary(quota?.errorInfo ?? { provider: "openai", source: "http_error" }).includes("模型额度不足，请充值或更换模型"));
const quotaCode = sessionErrorNoticeOf({ threadId: "t", message: "额度", errorInfo: { provider: "openai", source: "http_error", providerCode: "insufficient_quota" } });
expect("配额码映射充值或换模型", quotaCode?.errorInfo?.providerCode === "insufficient_quota"
  && providerFailureSummary(quotaCode?.errorInfo ?? { provider: "openai", source: "http_error" }).includes("充值"));
const overflow = sessionErrorNoticeOf({ threadId: "t", message: "超长", errorInfo: { provider: "anthropic", source: "stream_error", code: "CONTEXT_OVERFLOW" } });
expect("上下文溢出映射压缩或切换模型", overflow?.errorInfo?.code === "CONTEXT_OVERFLOW"
  && providerFailureSummary(overflow?.errorInfo ?? { provider: "anthropic", source: "stream_error" }).includes("压缩上下文或切换模型"));
const retry = sessionErrorNoticeOf({ threadId: "t", message: "500", errorInfo: { provider: "openai", source: "http_error", statusCode: 500, retryable: true } });
expect("retryable=true 映射可重试", retry?.errorInfo?.retryable === true
  && providerFailureSummary(retry?.errorInfo ?? { provider: "openai", source: "http_error" }).includes("可重试"));
const transport = sessionErrorNoticeOf({ threadId: "t", message: "断网", errorInfo: { provider: "openai", source: "transport_error", transportCause: "read_timeout", transportCode: "ETIMEDOUT", retryable: true } });
expect("传输错误复用固定原因标签", transport?.errorInfo?.transportCause === "read_timeout"
  && providerFailureSummary(transport?.errorInfo ?? { provider: "openai", source: "transport_error" }).includes("读取响应超时"));
const strip = sessionErrorNoticeOf({ threadId: "t", message: "x", errorInfo: { provider: "openai", source: "http_error", statusCode: 401, rawText: "secret upstream" } });
expect("errorInfo 多余字段被丢弃", strip?.errorInfo?.provider === "openai"
  && same(Object.keys(strip?.errorInfo ?? {}).sort(), ["provider", "source", "statusCode"]));
const invalid = [
  null, "x", [], { provider: "other", source: "http_error" },
  { provider: "openai", source: "request_policy", code: "CHECK_BUSY" },
  { provider: "openai", source: "http_error", code: "OTHER" },
  { provider: "openai", source: "http_error", providerCode: "bad code!" },
  { provider: "openai", source: "http_error", providerCode: "a".repeat(129) },
  { provider: "openai", source: "http_error", statusCode: 99 },
  { provider: "openai", source: "http_error", statusCode: 600 },
  { provider: "openai", source: "http_error", statusCode: 401.5 },
  { provider: "openai", source: "http_error", statusCode: "401" },
  { provider: "openai", source: "http_error", retryable: "yes" },
  { provider: "openai", source: "transport_error", transportCause: "weird" },
  { provider: "openai", source: "transport_error", transportCode: "EUNKNOWN" },
];
expect(
  "不合法 errorInfo 整块丢弃并保留正文",
  invalid.every(value => {
    const notice = sessionErrorNoticeOf({ threadId: "t", message: "原正文", errorInfo: value });
    return notice?.message === "原正文" && notice.errorInfo === undefined
      && same(Object.keys(notice ?? {}).sort(), ["message", "threadId"]);
  }),
);
const noMessage = sessionErrorNoticeOf({ threadId: "t", errorInfo: { provider: "openai", source: "http_error", statusCode: 503 } });
expect("缺省正文仍回退通用文案", noMessage?.message === SESSION_ERROR_FALLBACK && noMessage?.errorInfo?.statusCode === 503);

console.log(`PASS ${passed}`);
"""

FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "const ID_LIMIT = 200;",
    "const MESSAGE_LIMIT = 600;",
    'export const SESSION_ERROR_FALLBACK = "任务遇到错误，请检查后重试。";',
    "export interface SessionErrorNotice {",
    "threadId: string;",
    "message: string;",
    "errorInfo?: SessionProviderFailure;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "function compact(value: string): string {",
    'const collapsed = value.replace(/\\s+/g, " ").trim();',
    "if (codePointLength(collapsed) <= MESSAGE_LIMIT) return collapsed;",
    "return `${sliceCodePoints(collapsed, MESSAGE_LIMIT - 1).trimEnd()}…`;",
    'const PROVIDERS: ReadonlySet<string> = new Set(["openai", "anthropic"]);',
    'const SOURCES: ReadonlySet<string> = new Set(["http_error", "stream_error", "transport_error"]);',
    "const PROVIDER_CODE_PATTERN = /^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$/;",
    "function providerFailureOf(value: unknown): SessionProviderFailure | undefined {",
    'if (typeof raw.provider !== "string" || !PROVIDERS.has(raw.provider)) return undefined;',
    'if (typeof raw.source !== "string" || !SOURCES.has(raw.source)) return undefined;',
    'if (raw.code !== "CONTEXT_OVERFLOW") return undefined;',
    "if (typeof raw.providerCode !== \"string\" || !PROVIDER_CODE_PATTERN.test(raw.providerCode)) return undefined;",
    'if (typeof raw.statusCode !== "number" || !Number.isInteger(raw.statusCode)',
    "|| raw.statusCode < 100 || raw.statusCode > 599) return undefined;",
    'if (typeof raw.retryable !== "boolean") return undefined;',
    'if (typeof raw.transportCause !== "string" || TRANSPORT_LABELS[raw.transportCause] === undefined) return undefined;',
    'if (typeof raw.transportCode !== "string" || !TRANSPORT_CODES.has(raw.transportCode)) return undefined;',
    "export function providerFailureSummary(info: SessionProviderFailure): string {",
    'parts.push("上下文超出模型限制，请压缩上下文或切换模型");',
    'parts.push("模型认证失败，请检查模型配置与凭据");',
    'parts.push("模型额度不足，请充值或更换模型");',
    'parts.push(`模型传输异常：${TRANSPORT_LABELS[cause] ?? TRANSPORT_LABELS.unknown}`);',
    'parts.push("模型请求过于频繁");',
    'parts.push("模型服务暂时不可用");',
    'if (info.retryable === true) parts.push("可重试");',
    'else if (info.retryable === false) parts.push("不可自动重试，请检查模型配置");',
    "export function sessionErrorNoticeOf(params: unknown): SessionErrorNotice | null {",
    "if (!params || typeof params !== \"object\" || Array.isArray(params)) return null;",
    "const raw = params as Record<string, unknown>;",
    "if (typeof raw.threadId !== \"string\" || raw.threadId.length === 0 || raw.threadId.length > ID_LIMIT) return null;",
    "if (raw.message !== undefined && raw.message !== null && typeof raw.message !== \"string\") return null;",
    'const message = typeof raw.message === "string" ? compact(raw.message) : "";',
    "const errorInfo = providerFailureOf(raw.errorInfo);",
    "const notice: SessionErrorNotice = { threadId: raw.threadId, message: message || SESSION_ERROR_FALLBACK };",
    "if (errorInfo) notice.errorInfo = errorInfo;",
    "return notice;",
)
ORDERED = (
    # 摘要：按码点切分 → 折叠空白 → 按码点判上限 → 按码点截断并补省略号。
    (
        "function sliceCodePoints(text: string, limit: number): string {",
        'return Array.from(text).slice(0, limit).join("");',
        "function compact(value: string): string {",
        'const collapsed = value.replace(/\\s+/g, " ").trim();',
        "if (codePointLength(collapsed) <= MESSAGE_LIMIT) return collapsed;",
        "return `${sliceCodePoints(collapsed, MESSAGE_LIMIT - 1).trimEnd()}…`;",
    ),
    # 结构化错误分类：白名单校验在前，固定文案映射在后，最后进入通知形状校验。
    (
        "function providerFailureOf(value: unknown): SessionProviderFailure | undefined {",
        "export function providerFailureSummary(info: SessionProviderFailure): string {",
        "export function sessionErrorNoticeOf(params: unknown): SessionErrorNotice | null {",
        "const errorInfo = providerFailureOf(raw.errorInfo);",
        "return notice;",
    ),
    # 通知校验：参数形状、会话标识、正文类型、结构化分类，最后回退通用文案。
    (
        "export function sessionErrorNoticeOf(params: unknown): SessionErrorNotice | null {",
        "if (!params || typeof params !== \"object\" || Array.isArray(params)) return null;",
        "const raw = params as Record<string, unknown>;",
        "if (typeof raw.threadId !== \"string\" || raw.threadId.length === 0 || raw.threadId.length > ID_LIMIT) return null;",
        "if (raw.message !== undefined && raw.message !== null && typeof raw.message !== \"string\") return null;",
        'const message = typeof raw.message === "string" ? compact(raw.message) : "";',
        "const errorInfo = providerFailureOf(raw.errorInfo);",
        "const notice: SessionErrorNotice = { threadId: raw.threadId, message: message || SESSION_ERROR_FALLBACK };",
        "if (errorInfo) notice.errorInfo = errorInfo;",
        "return notice;",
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
    rewritten = source.replace(
        'import { codePointLength } from "@boss-harness/shared";',
        'import { codePointLength } from "./shared.ts";',
    )
    if 'from "./shared.ts"' not in rewritten:
        raise ValueError(f"{NOTICE} 的共享导入已变化，需要更新改写")
    return rewritten


def _check_structure(source: str) -> int:
    checked = 0
    checked += _expect(FRAGMENTS, source, NOTICE)
    for group in ORDERED:
        checked += _ordered(group, source, NOTICE)
    # 反向断言：不得按 UTF-16 码元判断上限或切正文；空白正文必须回退通用文案；
    # 多余字段不得进入结果。
    if "collapsed.length" in source or "safeSlice" in source or "collapsed.slice(" in source:
        raise ValueError(f"{NOTICE} 的上限判断与截断必须按 Unicode 码点，不能按 UTF-16 码元")
    if 'message: message || ""' in source:
        raise ValueError(f"{NOTICE} 的空白正文必须回退通用文案")
    if "..." in source:
        raise ValueError(f"{NOTICE} 的结果不得夹带多余字段")
    if source.count("SESSION_ERROR_FALLBACK") != 2:
        raise ValueError(f"{NOTICE} 的通用文案只在定义与兜底各出现一次")
    summary_start = source.find("export function providerFailureSummary(")
    summary_end = source.find("\n}", summary_start)
    if summary_start < 0 or summary_end <= summary_start:
        raise ValueError(f"{NOTICE} 缺少 providerFailureSummary")
    summary_block = source[summary_start:summary_end]
    if "raw." in summary_block or "message" in summary_block:
        raise ValueError(f"{NOTICE} 的错误分类只能按白名单协议字段映射固定文案，不得读取原始文本")
    if source.count("providerFailureOf(raw.errorInfo)") != 1:
        raise ValueError(f"{NOTICE} 的 errorInfo 校验入口必须唯一")
    return checked + 6


def _check_behaviors() -> int:
    source = _read(NOTICE)
    shared = _read(SHARED)
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(shared, encoding="utf-8")
        (folder / "sessionErrorNotice.ts").write_text(_rewrite(source), encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        result = subprocess.run(
            ["node", str(harness)], capture_output=True, text=True, timeout=120
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError("会话错误提示行为用例失败：" + detail[:400])
    if f"PASS {EXPECTED}" not in result.stdout:
        raise ValueError(f"会话错误提示行为用例数量不符：{result.stdout.strip()}")
    return EXPECTED


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_session_error_notice.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_session_error_notice.py")
    if "共 73 项结构、34 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_session_error_notice.py 检查 85 项结构、33 项行为")
    return 2


def check_session_error_notice() -> tuple[int, int]:
    source = _read(NOTICE)
    structure = _check_structure(source)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_session_error_notice()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"会话错误提示核对失败，{error}", file=sys.stderr)
        return 2
    print(f"会话错误提示一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
