#!/usr/bin/env python3
"""核对渲染层失败恢复与静态诊断页边界。

主窗口隐藏创建、等 `ready-to-show` 才显示，渲染层加载失败时必须主动显示窗口并留下
原因。崩溃恢复只在滚动窗口内有限次重载，超出预算改为无脚本、无外链的静态页；崩溃页
仅提供固定同页锚点「重新加载」，由主进程监听后重置预算并重新加载界面。诊断文本先做
代理对修复、截断与 HTML 转义，再放进 data URL。被新导航取代的旧加载以 `ERR_ABORTED`
失败，不能当成界面加载失败报告。
"""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
RECOVERY = "apps/desktop/src/main/rendererRecovery.ts"
LOAD = "apps/desktop/src/main/rendererLoadFailure.ts"
PAGE = "apps/desktop/src/main/rendererFailure.ts"
WINDOW = "apps/desktop/src/main/window.ts"
SHARED = "packages/shared/src/index.ts"
IMPORT_LINE = 'import { codePointLength } from "@boss-harness/shared";\n'
DETAIL_LIMIT = 300

RECOVERY_FRAGMENTS = (
    "export const RENDERER_CRASH_RELOAD_LIMIT = 2;",
    "export const RENDERER_CRASH_WINDOW_MS = 120_000;",
    '"abnormal-exit": "异常退出",',
    'killed: "被终止",',
    'crashed: "崩溃",',
    'oom: "内存不足",',
    '"launch-failed": "启动失败",',
    '"integrity-failure": "完整性校验失败",',
    'if (typeof reason !== "string" || !reason.trim()) return "未知原因";',
    "const known = Object.prototype.hasOwnProperty.call(REASON_LABELS, reason) ? REASON_LABELS[reason] : undefined;",
    "return known ?? reason;",
    'const rawReason = typeof details?.reason === "string" ? details.reason.trim() : "";',
    'const reason = rawReason || "unknown";',
    'const label = rawReason ? rendererGoneReasonLabel(rawReason) : "未知原因";',
    'const code = typeof details?.exitCode === "number" && Number.isSafeInteger(details.exitCode)',
    '? `，退出码 ${details.exitCode}` : "";',
    "return `${label}（${reason}${code}）`;",
    'const maxReloads = typeof options.maxReloads === "number" && Number.isSafeInteger(options.maxReloads) && options.maxReloads >= 0',
    "? options.maxReloads : RENDERER_CRASH_RELOAD_LIMIT;",
    'const windowMs = typeof options.windowMs === "number" && Number.isFinite(options.windowMs) && options.windowMs > 0',
    "? options.windowMs : RENDERER_CRASH_WINDOW_MS;",
    'const clock = typeof now === "number" && Number.isFinite(now) ? now : 0;',
    'previousReloads.filter(item => typeof item === "number" && Number.isFinite(item)',
    "&& item <= clock && item > clock - windowMs)",
    'if (!details || details.reason === "clean-exit") return { action: "ignore", reloads };',
    'if (reloads.length < maxReloads) return { action: "reload", reloads: [...reloads, clock] };',
    'message: `界面进程连续异常退出：${rendererGoneSummary(details)}；已自动重载 ${maxReloads} 次仍未恢复。`,',
)
LOAD_FRAGMENTS = (
    "export const NAVIGATION_ABORTED_ERRNO = -3;",
    'if (typeof error !== "object" || error === null) return false;',
    "const failure = error as NavigationFailure;",
    'return failure.errno === NAVIGATION_ABORTED_ERRNO || failure.code === "ERR_ABORTED";',
    "return isCurrent && !isAbortedNavigation(error);",
)
PAGE_FRAGMENTS = (
    'heading: "界面未能加载",',
    'hint: "正式构建请重新运行 npm run build；开发模式请确认渲染进程开发服务器已启动后重启应用。",',
    'heading: "界面进程已停止",',
    'hint: "会话与回合记录保存在本地内核，重新打开应用后可继续。若反复出现，请记录上面的原因并向项目反馈。",',
    'export const RENDERER_MANUAL_RELOAD_HASH = "#boss-harness-manual-reload";',
    "manualReload: true,",
    'function rendererPage(input: { heading: string; detail: string; hint: string; manualReload?: boolean }): string {',
    '<a href="${escape(RENDERER_MANUAL_RELOAD_HASH)}" style="color:#8bf">重新加载</a>',
    IMPORT_LINE.rstrip("\n"),
    f"const DETAIL_LIMIT = {DETAIL_LIMIT};",
    "const LONE_SURROGATE = /[\\uD800-\\uDBFF](?![\\uDC00-\\uDFFF])|(?<![\\uD800-\\uDBFF])[\\uDC00-\\uDFFF]/g;",
    'return text.replace(LONE_SURROGATE, "�");',
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "const text = input.detail.trim();",
    'const detail = wellFormed(codePointLength(text) > DETAIL_LIMIT ? sliceCodePoints(text, DETAIL_LIMIT) : text) || "未知原因";',
    "&amp;",
    "&lt;",
    "&gt;",
    "&quot;",
    "&#39;",
    "<title>${escape(input.heading)}</title>",
    '<h1 style="margin:0 0 12px;font-size:18px">${escape(input.heading)}</h1>',
    "escape(detail)",
    "escape(input.hint)",
    "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\">",
    "return `data:text/html;charset=utf-8,${encodeURIComponent(html)}`;",
)
WINDOW_FRAGMENTS = (
    "const reportFailure = (cause: string): void => {",
    "if (failureReported || window.isDestroyed() || window.webContents.isDestroyed()) return;",
    "failureReported = true;",
    'console.error("renderer load failed", cause);',
    "void window.loadURL(rendererFailurePage(cause))",
    "if (!window.isVisible()) window.show();",
    "if (!mainFrame || errorCode === -3) return;",
    "const load = devUrl ? window.loadURL(devUrl) : window.loadFile(entryFile);",
    "activeLoad = load;",
    "const showCrashPage = (cause: string): void => {",
    "activeLoad = null;",
    "void window.loadURL(rendererCrashPage(cause))",
    'window.webContents.on("render-process-gone", (_event, details) => {',
    "const decision = decideRendererRecovery(details, crashReloads, Date.now());",
    "crashReloads = decision.reloads;",
    'if (decision.action === "ignore" || window.isDestroyed() || window.webContents.isDestroyed()) return;',
    'if (decision.action === "reload") {',
    "if (!shouldReportLoadFailure(error, activeLoad === load)) return;",
    "showCrashPage(`界面进程异常退出：${rendererGoneSummary(details)}；自动重载失败：${reason(error)}`);",
    "const cause = decision.message ?? `界面进程异常退出：${rendererGoneSummary(details)}。`;",
    'console.error("renderer process gone; recovery exhausted", cause);',
    "import { RENDERER_MANUAL_RELOAD_HASH, rendererCrashPage, rendererFailurePage } from \"./rendererFailure\";",
    'window.webContents.on("did-navigate-in-page", (_event, url, isMainFrame) => {',
    "if (!isMainFrame || !crashPageActive || window.isDestroyed() || window.webContents.isDestroyed()) return;",
    'if (!url.startsWith("data:text/html;charset=utf-8,") || !url.endsWith(RENDERER_MANUAL_RELOAD_HASH)) return;',
    "crashReloads = [];",
    "showCrashPage(`界面进程异常退出：手动重新加载失败：${reason(error)}`);",
    "const initialLoad = loadRenderer();",
    "if (!shouldReportLoadFailure(error, activeLoad === initialLoad)) return;",
    "reportFailure(`${devUrl ?? entryFile}：${reason(error)}`);",
)

NODE_SCRIPT = r"""
const E = "😀";
const C = "中";
const { rendererFailurePage, rendererCrashPage } = await import("./rendererFailure.ts");
const PREFIX = "data:text/html;charset=utf-8,";
const decode = url => {
  if (typeof url !== "string" || !url.startsWith(PREFIX)) throw new Error("不是诊断 data URL");
  return decodeURIComponent(url.slice(PREFIX.length));
};
const detailHtmlOf = url => {
  const match = decode(url).match(/<p style="margin:0 0 12px;color:#f6c">(.*?)<\/p>/s);
  return match ? match[1] : "MISSING_DETAIL";
};
const shape = url => {
  const detail = detailHtmlOf(url);
  return [detail.isWellFormed(), Array.from(detail).length, detail.length, detail.endsWith("…")];
};
const failure = value => rendererFailurePage(value);
const crash = value => rendererCrashPage(value);
const trimmed = "  " + E.repeat(301) + "  ";
const failureHtml = decode(failure("原因"));
const crashHtml = decode(crash("原因"));
const result = {
  pages: [
    failureHtml.includes("<h1 style=\"margin:0 0 12px;font-size:18px\">界面未能加载</h1>"),
    failureHtml.includes("正式构建请重新运行 npm run build；开发模式请确认渲染进程开发服务器已启动后重启应用。"),
    crashHtml.includes("<h1 style=\"margin:0 0 12px;font-size:18px\">界面进程已停止</h1>"),
    crashHtml.includes("会话与回合记录保存在本地内核，重新打开应用后可继续。若反复出现，请记录上面的原因并向项目反馈。"),
    failureHtml.includes("Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\""),
    !failureHtml.includes("<script") && !failureHtml.includes("src=")
      && !failureHtml.includes("http://") && !failureHtml.includes("https://"),
    !crashHtml.includes("<script") && !crashHtml.includes("src=")
      && !crashHtml.includes("http://") && !crashHtml.includes("https://"),
  ],
  lengths: [
    shape(failure(E.repeat(300))),
    shape(failure(E.repeat(301))),
    shape(crash(E.repeat(301))),
    shape(failure("a".repeat(300))),
    shape(failure("a".repeat(301))),
    shape(failure(C.repeat(300))),
    shape(failure(C.repeat(301))),
    shape(failure("a" + E.repeat(299))),
    shape(failure("ab" + E.repeat(298))),
    shape(failure(trimmed)),
    shape(crash("a" + E.repeat(299))),
  ],
  exactness: [
    detailHtmlOf(failure(E.repeat(300))) === E.repeat(300),
    detailHtmlOf(failure(E.repeat(301))) === E.repeat(300),
    detailHtmlOf(crash(E.repeat(301))) === E.repeat(300),
    detailHtmlOf(failure("a" + E.repeat(299))) === "a" + E.repeat(299),
    detailHtmlOf(failure("ab" + E.repeat(298))) === "ab" + E.repeat(298),
    detailHtmlOf(failure(trimmed)) === E.repeat(300),
    detailHtmlOf(failure("  ok  ")) === "ok",
    detailHtmlOf(failure("a".repeat(301))) === "a".repeat(300),
    detailHtmlOf(failure(C.repeat(301))) === C.repeat(300),
  ],
  manualReload: [
    crashHtml.includes('<a href="#boss-harness-manual-reload" style="color:#8bf">重新加载</a>'),
    crashHtml.split("<a ").length - 1 === 1,
    !failureHtml.includes("boss-harness-manual-reload"),
    !failureHtml.includes("<a "),
    failureHtml.includes("Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\""),
    crashHtml.includes("Content-Security-Policy\" content=\"default-src 'none'; style-src 'unsafe-inline'\""),
  ],
  fallbacks: [
    detailHtmlOf(failure("")),
    detailHtmlOf(failure("  \n\t  ")),
    detailHtmlOf(crash("")),
    detailHtmlOf(crash(" \n ")),
    detailHtmlOf(failure("a\ud83db")),
    detailHtmlOf(failure("a\udc00b")),
    detailHtmlOf(failure("<&>\"'")),
    detailHtmlOf(failure(E.repeat(300) + "\ud83d")) === E.repeat(300),
    detailHtmlOf(failure("\ud83d" + E.repeat(301))) === "�" + E.repeat(299),
    detailHtmlOf(failure("x".repeat(299) + "\ud83d" + "y")) === "x".repeat(299) + "�",
  ],
};
process.stdout.write(JSON.stringify(result));
"""
EXPECTED = {
    "pages": (True, True, True, True, True, True, True),
    "lengths": (
        (True, 300, 600, False),
        (True, 300, 600, False),
        (True, 300, 600, False),
        (True, 300, 300, False),
        (True, 300, 300, False),
        (True, 300, 300, False),
        (True, 300, 300, False),
        (True, 300, 599, False),
        (True, 300, 598, False),
        (True, 300, 600, False),
        (True, 300, 599, False),
    ),
    "exactness": (True,) * 9,
    "manualReload": (True,) * 6,
    "fallbacks": (
        "未知原因",
        "未知原因",
        "未知原因",
        "未知原因",
        "a�b",
        "a�b",
        "&lt;&amp;&gt;&quot;&#39;",
        True,
        True,
        True,
    ),
}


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
        index = text.find(fragment)
        if index < 0 or index <= position:
            raise ValueError(f"{label} 缺少或首次出现顺序变化：{fragment}")
        position = index
    return len(fragments)


def _brief(value: object) -> str:
    text = repr(value)
    return text if len(text) <= 160 else f"{text[:157]}…"


def _run_node() -> dict:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        source = _read(PAGE)
        if IMPORT_LINE not in source:
            raise ValueError("目标模块缺少 codePointLength 导入，无法在隔离目录中试算")
        shared_uri = (folder / "shared.ts").as_uri()
        copied = source.replace(
            IMPORT_LINE,
            f"import {{ codePointLength }} from {json.dumps(shared_uri)};\n",
            1,
        )
        (folder / "rendererFailure.ts").write_text(copied, encoding="utf-8")
        harness = folder / "harness.mjs"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.CalledProcessError as error:
            detail = (error.stderr or error.stdout or "").strip()
            if len(detail) > 400:
                detail = detail[:397] + "…"
            raise ValueError(f"Node 诊断页行为检查失败：{detail or error.returncode}") from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的诊断页结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回诊断页行为矩阵")
    return payload


def _compare(payload: dict) -> int:
    total = 0
    for key, expected in EXPECTED.items():
        actual = payload.get(key)
        if not isinstance(actual, list):
            raise ValueError(f"Node 未返回 {key} 列表")
        if len(actual) != len(expected):
            raise ValueError(f"诊断页 {key} 用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
        for index, (got, want) in enumerate(zip(actual, expected)):
            serialized = json.loads(json.dumps(want))
            if got != serialized:
                raise ValueError(
                    f"诊断页 {key} 第 {index + 1} 个用例不符："
                    f"期望 {_brief(serialized)}，实际 {_brief(got)}"
                )
        total += len(expected)
    return total


def check_renderer_recovery() -> tuple[int, int]:
    recovery = _read(RECOVERY)
    load = _read(LOAD)
    page = _read(PAGE)
    window = _read(WINDOW)
    checked = 0
    checked += _expect(RECOVERY_FRAGMENTS, recovery, RECOVERY)
    checked += _expect(LOAD_FRAGMENTS, load, LOAD)
    checked += _expect(PAGE_FRAGMENTS, page, PAGE)
    checked += _expect(WINDOW_FRAGMENTS, window, WINDOW)
    # 恢复预算：参数逐项校验，滚动窗口过滤后再决定忽略 / 重载 / 报告。
    checked += _ordered(
        (
            "const maxReloads = typeof options.maxReloads",
            "const windowMs = typeof options.windowMs",
            "const clock = typeof now === \"number\"",
            "previousReloads.filter(item => typeof item === \"number\"",
            'if (!details || details.reason === "clean-exit") return { action: "ignore", reloads };',
            "if (reloads.length < maxReloads) return { action: \"reload\", reloads: [...reloads, clock] };",
            'action: "report",',
        ),
        recovery,
        RECOVERY,
    )
    # 加载失败：先判定当前导航，再显示窗口并留下固定诊断页。
    checked += _ordered(
        (
            "const reportFailure = (cause: string): void => {",
            "if (failureReported || window.isDestroyed() || window.webContents.isDestroyed()) return;",
            "failureReported = true;",
            "void window.loadURL(rendererFailurePage(cause))",
            "if (!window.isVisible()) window.show();",
        ),
        window,
        WINDOW,
    )
    # 崩溃：决策 → 保存预算 → 忽略退出 → 重载或诊断页。
    checked += _ordered(
        (
            'window.webContents.on("render-process-gone", (_event, details) => {',
            "const decision = decideRendererRecovery(details, crashReloads, Date.now());",
            "crashReloads = decision.reloads;",
            'if (decision.action === "ignore" || window.isDestroyed() || window.webContents.isDestroyed()) return;',
            'if (decision.action === "reload") {',
            "if (!shouldReportLoadFailure(error, activeLoad === load)) return;",
            "const cause = decision.message ??",
            "showCrashPage(cause);",
        ),
        window,
        WINDOW,
    )
    # 反向断言：诊断页不得含脚本或外链，已知原因查表不得走原型链。
    for forbidden in ("<script", "src=", "http://", "https://"):
        if forbidden in page:
            raise ValueError(f"{PAGE} 的诊断页不得包含 {forbidden}")
    checked += 1
    if "reason in REASON_LABELS" in recovery:
        raise ValueError(f"{RECOVERY} 的已知原因查表不得使用 in 运算符")
    checked += 1
    if "safeSlice" in page:
        raise ValueError(f"{PAGE} 的诊断页详情必须按 Unicode 码点截断，不能退回 safeSlice")
    checked += 1
    if ".length" in page:
        raise ValueError(f"{PAGE} 不得按 UTF-16 码元长度校验或截断诊断详情")
    checked += 1
    if page.count("codePointLength(") != 1:
        raise ValueError(f"{PAGE} 必须恰好调用一次 codePointLength")
    checked += 1
    if page.count("sliceCodePoints(") != 2:
        raise ValueError(f"{PAGE} 应定义一次 sliceCodePoints 并调用一次")
    checked += 1
    if page.count("DETAIL_LIMIT") != 3:
        raise ValueError(f"{PAGE} 的 DETAIL_LIMIT 必须只定义一次并用于一次上限判断和一次截取")
    checked += 1
    if page.count("rendererPage(") != 3:
        raise ValueError(f"{PAGE} 的加载失败与崩溃诊断页必须共用 rendererPage")
    checked += 1
    behaviors = _compare(_run_node())
    return checked, behaviors


def main() -> int:
    try:
        structure, behaviors = check_renderer_recovery()
    except ValueError as error:
        print(f"渲染层恢复边界核对失败，{error}", file=sys.stderr)
        return 2
    print(f"渲染层恢复边界一致：{structure} 项结构、{behaviors} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
