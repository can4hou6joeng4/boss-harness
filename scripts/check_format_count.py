#!/usr/bin/env python3
"""核对计数与字节数的统一展示口径。

渲染层的用量、上下文面板、导出、技能编辑与工作区说明都要把数字显示成固定的中文千分位，
不能各自调 `toLocaleString`：漏掉区域参数会跟随系统区域，非有限数会把 `NaN`
或 `Infinity` 直接画到界面上。这里固定 `packages/shared` 的 `formatCount`，要求渲染层
不再直接调用 `toLocaleString("zh-CN")`，并用 Node 加载真实函数核对千分位与非法值。

驾驶舱此前另建 `Intl.NumberFormat("en-US")`，与其余界面的千分位不是同一实现；
输入区附件芯片把字节数除以 1000 再向上取整，500 字节显示成「1 KB」，刚好 200,000
字节的文件显示成「201 KB」，看起来超过了「不超过 200 KB」的上限。两者都要接到
同一口径：驾驶舱计数走 `formatCount`，附件大小按十进制 KB 就近取整。

驾驶舱的工具描述上限为 600 个 Unicode 码点；此前按 UTF-16 码元判断并用
`safeSlice` 截断，500 / 600 个 emoji 会提前截成 300 个加省略号。这里同时用
Node 执行真实 `readCockpitTools()`，核对 ASCII、emoji、混合码点与代理对边界。
驾驶舱的模型目录与文本助手也按 Unicode 码点计数：保留 300 码点模型上限与
100 码点线路上限，避免合法 emoji 模型被按 UTF-16 码元丢弃。
"""

from __future__ import annotations

from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SHARED = "packages/shared/src/index.ts"
RENDERER = "apps/desktop/src/renderer/src"
COCKPIT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
COCKPIT_DATA = "apps/desktop/src/renderer/src/data/cockpitData.ts"
TOOL_CATALOG = "apps/desktop/src/renderer/src/data/toolCatalog.ts"
QUEUE_PANEL = "apps/desktop/src/renderer/src/shell/QueuePanel.tsx"
QUEUE_LIVE = "apps/desktop/src/renderer/src/data/queueLiveStatus.ts"
RESULT_DETAILS = "apps/desktop/src/renderer/src/components/ToolResultDetails.tsx"
BRANCH_DIALOG = "apps/desktop/src/renderer/src/components/BranchDialog.tsx"
USAGE_DIALOG = "apps/desktop/src/renderer/src/components/UsageDialog.tsx"
SIDEBAR = "apps/desktop/src/renderer/src/shell/ProjectSidebar.tsx"
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
COMPOSER_ATTACHMENTS = "apps/desktop/src/renderer/src/shell/ComposerAttachments.tsx"
BRANCH_SUMMARY = "apps/desktop/src/renderer/src/components/BranchSummaryNotice.tsx"
SETTINGS = "apps/desktop/src/renderer/src/components/SettingsDialog.tsx"
INDEX_HEALTH = "apps/desktop/src/renderer/src/data/sessionIndexHealth.ts"
SEARCH_PREFERENCES = "apps/desktop/src/renderer/src/data/searchPreferences.ts"
SEARCH_STATUS = "apps/desktop/src/renderer/src/data/searchStatus.ts"
RECENTS_NOTICE = "apps/desktop/src/renderer/src/data/recentsArchivedNotice.ts"
QUEUE_COMPACTION = "apps/desktop/src/renderer/src/shell/queueCompaction.ts"
ATTACHMENT_SIZE = "apps/desktop/src/renderer/src/data/attachmentSize.ts"
CONTEXT_EDIT = "apps/desktop/src/renderer/src/components/ContextEditDialog.tsx"
DIFF_CARD = "apps/desktop/src/renderer/src/shell/DiffCard.tsx"
DIFF_CARD_FILE_LIST = "apps/desktop/src/renderer/src/components/DiffCardFileList.tsx"
DIFF_REVIEW = "apps/desktop/src/renderer/src/components/UnifiedDiffModal.tsx"
RIGHT_PANEL = "apps/desktop/src/renderer/src/shell/RightPanel.tsx"
WORKSPACE_PAGES = "apps/desktop/src/renderer/src/shell/WorkspacePages.tsx"
LIBRARY_FILE_ROW = "apps/desktop/src/renderer/src/components/LibraryFileRow.tsx"
RECENT_SESSION_ROW = "apps/desktop/src/renderer/src/components/RecentSessionRow.tsx"
APP = "apps/desktop/src/renderer/src/App.tsx"
HARNESS_REPLICA = "apps/desktop/src/renderer/src/data/harnessReplica.ts"
CONVERSATION_AREA = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
WORKSPACE_SKILLS = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
DELETE_CLEANUP = "apps/desktop/src/renderer/src/data/deleteCleanup.ts"

SHARED_FRAGMENTS = (
    "export function formatCount(value: number): string {",
    'if (typeof value !== "number" || !Number.isFinite(value)) return "";',
    'return value.toLocaleString("zh-CN");',
)

COCKPIT_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "const text = formatCount(value);",
    "return text ? `${text}${suffix}` : \"未提供\";",
    "return formatCount(value);",
)

COCKPIT_DATA_FRAGMENTS = (
    'import { codePointLength, formatCount, formatDurationMs } from "@boss-harness/shared";',
    'import { toolListWithinLimit, toolSummaryOf, uniqueToolNames } from "./toolCatalog";',
    "return trimmed && codePointLength(trimmed) <= limit ? trimmed : undefined;",
    "const length = codePointLength(item);",
    "return length > 0 && length <= MAX_TEXT;",
    "if (!toolListWithinLimit(values)) throw",
    "if (isObject(value) && value.readOnly === true && value.requiresApproval === true) {",
    'throw new Error("内核工具清单包含冲突的权限标记");',
    "const tool = toolSummaryOf(value);",
    "if (!uniqueToolNames(tools)) throw",
    '`保留 ${formatCount(policy.keepRecentTokens)} token`',
    '`待处理 ${formatCount(queue.active)} 项`',
    '`可见待处理 ${formatCount(visible)} 项（旧内核未提供总数）`',
    r'排队 ${formatCount(queue.queued)} / 投递中 ${formatCount(queue.delivering)} / 暂停 ${formatCount(queue.paused)}${visibleNote}`;',
)

TOOL_CATALOG_FRAGMENTS = (
    "const description = safeDescription(raw.description);",
    "const points = Array.from(cleaned);",
    'return points.length > 600 ? `${points.slice(0, 600).join("")}…` : cleaned;',
)

QUEUE_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    '共 ${formatCount(total)} 项，已载入 ${formatCount(items.length)} 项',
    '列表已截断，已载入 ${formatCount(items.length)} 项',
    '仅显示 ${formatCount(visibleItems.length)} 项',
    '{formatCount(pendingCount)} 项待处理',
    '`重新排队全部暂停项（${formatCount(retryablePaused.length)}）`',
    '`撤回全部暂停项（${formatCount(removablePaused.length)}）`',
    '将撤回 {formatCount(removeTargets.length)} 条暂停消息',
    '另有 {formatCount(removeTargets.length - 3)} 条未展开',
    '`确认撤回 ${formatCount(removeTargets.length)} 条`',
)

QUEUE_LIVE_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'const pendingText = formatCount(pending);',
    'const visibleText = formatCount(visible);',
)

RESULT_FRAGMENTS = (
    '字符 ${number(chunk.offset + 1)}–${number(end)} / ${number(reference.characterLength)}',
)

BRANCH_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    '{formatCount(state.summaryIssueCount)} 条被放弃分支摘要未生效',
    '${formatCount(state.endpoints.length)} 个',
    '{formatCount(turns.length)} 个已结束回合',
    '${formatCount(state.turns.length)} 个',
    '第 {formatCount(endpoint.depth)} 回合',
    '第 {formatCount(index + 1)} 回合之后',
    'label: `第 ${formatCount(index + 1)} 回合之后`',
)

USAGE_DIALOG_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "const number = formatCount;",
    'return index >= 0 ? `第 ${number(index + 1)} 回合` : "不在当前视图";',
)

SIDEBAR_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    r'待处理 ${formatCount(queueActive)} 条：排队 ${formatCount(session.queueCounts.queued)} · 投递中 ${formatCount(session.queueCounts.delivering)} · 暂停 ${formatCount(queuePaused)}',
    r'有 ${formatCount(queueActive)} 条尚未形成回合的排队、投递中或暂停消息',
    r'暂停 ${formatCount(queuePaused)}',
    r'队列 ${formatCount(queueActive)}',
    '<span className="folder-count">{sessions.length ? formatCount(sessions.length) : ""}</span>',
    '待你处理（{formatCount(attention.length)}）',
    '显示已隐藏的聊天{hiddenCount ? `（${formatCount(hiddenCount)}）` : ""}',
    '显示已归档的聊天{archived.length ? `（${formatCount(archived.length)}）` : ""}',
    '已归档{archived.length ? `（${formatCount(archived.length)}）` : ""}',
)


BRANCH_SUMMARY_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    '概括 {formatCount(summary.abandonedTurnIds.length)} 个被放弃回合 · {formatCount(summary.characters)} 字符。',
    '已处理 ${formatCount(job.processedCharacters ?? 0)}/${formatCount(job.totalCharacters)} 字符',
    '模型请求 ${formatCount(job.modelRequestCount)} 次',
)

SETTINGS_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    '（共 ${formatCount(indexHealth.count)} 个）',
    '{formatCount(Number(compaction.keepRecentTokens))} token',
    '近期保留目标不低于当前模型的上下文窗口（{formatCount(compactionWindow)} token）',
)

INDEX_HEALTH_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'return health.count > 0 ? `${formatCount(health.count)} 个无法读取` : "正常";',
)

SEARCH_PREFERENCES_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'return `另有 ${formatCount(count)} 个已归档聊天未包含；可在底部勾选「含已归档」。`;',
)

SEARCH_STATUS_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    '可在底部勾选「含已归档」查看这 ${formatCount(hiddenArchived)} 个聊天。',
    '另有 ${formatCount(hiddenArchived)} 个已归档聊天未搜索；当前内核不支持搜索已归档聊天，升级后可纳入。',
    "const chats = formatCount(chatCount);",
    "return `找到 ${chats} 个聊天、${messageCount} 条消息`;",
)

RECENTS_NOTICE_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'const count = `${formatCount(options.total)} 个已归档聊天不在最近聊天中显示`;',
)
QUEUE_COMPACTION_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'if (policy.keepRecentTokens !== undefined) facts.push(`保留最近 ${formatCount(policy.keepRecentTokens)} token`);',
)
QUEUE_EDIT_FRAGMENTS = (
    'setEditError(`正文超过 ${formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限，修改未保存。`);',
    '<div className="queue-input-editor-meta"><span>{formatCount(editingDraftLength)} / {formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符</span>',
    ': editingDraftTooLong ? <>正文超过 {formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限</>',
)
CONTEXT_EDIT_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    'setError(`替换文本超过 ${formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符上限，未提交。`);',
    '{formatCount(draftLength)} / {formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符',
    '替换文本超过 {formatCount(CONTEXT_EDIT_MAX_TEXT_LENGTH)} 字符上限，无法提交；请精简后再试。',
)
DIFF_CARD_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "已编辑 {formatCount(fileCount)} 个文件",
    '<span className="codex-diff-stat--add">+{formatCount(additions)}</span>',
    '<span className="codex-diff-stat--del">−{formatCount(deletions)}</span>',
    ': `再显示 ${formatCount(extraFiles.length)} 个文件`}',
)
DIFF_CARD_FILE_LIST_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'export interface DiffCardFileListProps {',
    'initialFiles.map((file, idx) =>',
    'expanded && extraFiles.map((file, idx) =>',
    '<span className="codex-diff-stat--add">+{formatCount(file.additions)}</span>',
    '<span className="codex-diff-stat--del">−{formatCount(file.deletions)}</span>',
)
DIFF_REVIEW_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    '<span className="diff-added">+{formatCount(summary?.additions ?? 0)}</span><span className="diff-deleted">−{formatCount(summary?.deletions ?? 0)}</span>',
    '<small className="diff-added">+{formatCount(item.additions)}</small><small className="diff-deleted">−{formatCount(item.deletions)}</small>',
)
RIGHT_PANEL_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    '<b className="diff-added">+{formatCount(summary.additions)}</b><b className="diff-deleted">−{formatCount(summary.deletions)}</b>',
)
WORKSPACE_PAGES_FRAGMENTS = (
    'import { formatCount, formatRelativeTime } from "@boss-harness/shared";',
    '本会话累计新增 {formatCount(selected.additions)} 行、删除 {formatCount(selected.deletions)} 行，出现 {formatCount(selected.occurrences)} 次。',
    '文件 <span>{formatCount(visibleFiles.length)} / {formatCount(files.length)}</span>',
    '工具来源 <span>{formatCount(visibleSources.length)} / {formatCount(sources.length)}</span>',
)
LIBRARY_FILE_ROW_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    'export interface LibraryFileRowProps {',
    'export function LibraryFileRow({ file, onOpenFile }: LibraryFileRowProps) {',
    'onClick={() => onOpenFile(file.path)}',
    '· +{formatCount(file.additions)} −{formatCount(file.deletions)}{file.occurrences > 1 ? ` · ${formatCount(file.occurrences)} 次` : ""}',
)
APP_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    'showError(`首条消息连同项目上下文与附件共 ${formatCount(promptLength)} 字符，超过单条 ${formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限；请减少附件或精简正文后再发送，草稿已保留。`);',
    'label: `第 ${formatCount(index)} 回合之后（重新输入第 ${formatCount(index + 1)} 条消息）`',
)
HARNESS_REPLICA_FRAGMENTS = (
    'import { codePointLength, formatCount, stripIpcErrorWrapper } from "@boss-harness/shared";',
    "throw new Error(`会话快照条目数不一致：声明 ${formatCount(expectedCount)} 个，实际读取 ${formatCount(items.length)} 个`);",
)
CONVERSATION_AREA_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "` · 已完成 ${formatCount(currentContinuationCheck.response.completedToolCalls)} 次工具调用`",
)

WORKSPACE_SKILLS_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    '匹配 {formatCount(filteredSkills.length)} / {formatCount(props.skills.length)} 个可加载技能',
    '`${formatCount(filteredProblems.length)} 个未加载项匹配筛选` : `${formatCount(props.problems.length)} 个技能未能加载`',
)

DELETE_CLEANUP_FRAGMENTS = (
    'import { formatCount } from "@boss-harness/shared";',
    "if (draft.attachments.length > 0) parts.push(`${formatCount(draft.attachments.length)} 个附件`);",
    "if (skillCount > 0) parts.push(`${formatCount(skillCount)} 项已选技能`);",
    "if (feedbackCount > 0) parts.push(`${formatCount(feedbackCount)} 条消息反馈`);",
)

ATTACHMENT_FRAGMENTS = (
    "const KILOBYTE = 1000;",
    "export function attachmentSizeText(bytes: number): string {",
    'if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "";',
    "if (bytes < KILOBYTE) return `${bytes} B`;",
    "const kilobytes = bytes / KILOBYTE;",
    "const rounded = kilobytes < 10 ? Math.round(kilobytes * 10) / 10 : Math.round(kilobytes);",
    "return `${rounded} KB`;",
)

COMPOSER_FRAGMENTS = (
    'import { codePointLength, formatCount } from "@boss-harness/shared";',
    'import { attachmentSizeText } from "../data/attachmentSize";',
    "title={`${file.name} · ${attachmentSizeText(file.size)}`}",
    "<small>{attachmentSizeText(file.size)} · 文本</small>",
    "setNotice(`消息连同附件共 ${formatCount(textLength)} 字符，超过内核单条 ${formatCount(MAX_MESSAGE_TEXT_LENGTH)} 字符上限；请减少附件或精简正文后再发送。`);",
)

NODE_SCRIPT = """\
import { formatCount } from "./index.ts";

let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: ${JSON.stringify(actual)} !== ${JSON.stringify(expected)}`);
    process.exit(1);
  }
  passed += 1;
}

expect("0", formatCount(0), "0");
expect("999", formatCount(999), "999");
expect("1000", formatCount(1000), "1,000");
expect("1001", formatCount(1001), "1,001");
expect("1234567", formatCount(1234567), "1,234,567");
expect("负数", formatCount(-1500), "-1,500");
expect("小数", formatCount(1.5), "1.5");
expect("NaN", formatCount(NaN), "");
expect("Infinity", formatCount(Infinity), "");
expect("-Infinity", formatCount(-Infinity), "");
expect("非数字", formatCount("1000"), "");
expect("null", formatCount(null), "");
expect("undefined", formatCount(undefined), "");

console.log(`PASS ${passed}`);
"""

SIZE_SCRIPT = """\
import { attachmentSizeText } from "./attachmentSize.ts";

let passed = 0;
function expect(label, actual, expected) {
  if (actual !== expected) {
    console.error(`FAIL ${label}: ${JSON.stringify(actual)} !== ${JSON.stringify(expected)}`);
    process.exit(1);
  }
  passed += 1;
}

expect("0 字节", attachmentSizeText(0), "0 B");
expect("1 字节", attachmentSizeText(1), "1 B");
expect("999 字节", attachmentSizeText(999), "999 B");
expect("1000 字节", attachmentSizeText(1000), "1 KB");
expect("1499 字节", attachmentSizeText(1499), "1.5 KB");
expect("1500 字节", attachmentSizeText(1500), "1.5 KB");
expect("1999 字节", attachmentSizeText(1999), "2 KB");
expect("9999 字节", attachmentSizeText(9999), "10 KB");
expect("10000 字节", attachmentSizeText(10000), "10 KB");
expect("204800 字节", attachmentSizeText(204800), "205 KB");
expect("199999 字节", attachmentSizeText(199999), "200 KB");
expect("200000 字节", attachmentSizeText(200000), "200 KB");
expect("200001 字节", attachmentSizeText(200001), "200 KB");
expect("999999 字节", attachmentSizeText(999999), "1000 KB");
expect("负数", attachmentSizeText(-1), "");
expect("NaN", attachmentSizeText(NaN), "");
expect("Infinity", attachmentSizeText(Infinity), "");
expect("非数字", attachmentSizeText("1000"), "");

console.log(`PASS ${passed}`);
"""

TOOL_SCRIPT = """\
import { readCockpitTools } from "./cockpitData.ts";

let passed = 0;
function expect(label: string, actual: unknown, expected: unknown): void {
  if (actual !== expected) {
    console.error(
      `FAIL ${label}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
    );
    process.exit(1);
  }
  passed += 1;
}

const emoji = "\\u{1F600}";
function descriptionOf(value: unknown): string {
  return readCockpitTools([
    { name: "demo", description: value, readOnly: true, requiresApproval: false },
  ])[0]?.description ?? "<missing>";
}

expect("600 ASCII 保留", descriptionOf("a".repeat(600)), "a".repeat(600));
expect("601 ASCII 截断", descriptionOf("a".repeat(601)), "a".repeat(600) + "…");
expect("500 emoji 保留", descriptionOf(emoji.repeat(500)), emoji.repeat(500));
expect("600 emoji 保留", descriptionOf(emoji.repeat(600)), emoji.repeat(600));
expect("601 emoji 截断", descriptionOf(emoji.repeat(601)), emoji.repeat(600) + "…");
expect(
  "混合 600 码点保留",
  descriptionOf(emoji.repeat(300) + "a".repeat(300)),
  emoji.repeat(300) + "a".repeat(300),
);
expect(
  "混合 601 码点截断",
  descriptionOf(emoji.repeat(300) + "a".repeat(301)),
  emoji.repeat(300) + "a".repeat(300) + "…",
);
const cutAtAstral = descriptionOf("a".repeat(599) + emoji + "x");
expect("在补充平面字符后截断", cutAtAstral, "a".repeat(599) + emoji + "…");
expect(
  "结果无孤立代理",
  /[\\uD800-\\uDBFF](?![\\uDC00-\\uDFFF])|(?<![\\uD800-\\uDBFF])[\\uDC00-\\uDFFF]/.test(cutAtAstral),
  false,
);
expect("非字符串描述丢弃", descriptionOf(42), "<missing>");
expect("缺失描述丢弃", descriptionOf(undefined), "<missing>");
expect("控制符与空白清洗", descriptionOf("  工\\u0000\\u0085\\u202E具\\n\\t说明  "), "工 具 说明");
expect("Cf 不可见字符清洗", descriptionOf("a\\u200Bb\\u2060c\\uFEFFd\\u061Ce"), "a b c d e");
expect("先清洗再按码点截断", descriptionOf(" ".repeat(700) + emoji.repeat(601)), emoji.repeat(600) + "…");

const parsed = readCockpitTools([
  { name: "", description: "无效", readOnly: true, requiresApproval: false },
  { name: "demo", description: "规则", readOnly: true, requiresApproval: false, executionMode: "parallel", inputSchema: {}, maxModelResultBytes: 128 },
]);
expect("非法条目仍丢弃", parsed.length, 1);
expect("只读标记保持不变", parsed[0]?.readOnly, true);
expect("审批标记保持不变", parsed[0]?.requiresApproval, false);
expect("已知执行模式保持不变", parsed[0]?.executionMode, "parallel");
expect("工具摘要剥离内部字段", Object.keys(parsed[0]).sort().join(","), "description,executionMode,name,readOnly,requiresApproval");

function rejectReason(values: unknown): string {
  try {
    readCockpitTools(values);
    return "";
  } catch (error) {
    return error instanceof Error ? error.message : "unknown";
  }
}
expect("拒绝同名工具", rejectReason([parsed[0], parsed[0]]), "内核工具清单包含重复工具");
expect(
  "拒绝只读与审批冲突的权限标记",
  rejectReason([{ name: "conflict", description: "x", readOnly: true, requiresApproval: true }]),
  "内核工具清单包含冲突的权限标记",
);
expect(
  "冲突标记整份清单回退",
  rejectReason([
    { name: "ok", description: "x", readOnly: true, requiresApproval: false },
    { name: "conflict", description: "x", readOnly: true, requiresApproval: true },
  ]),
  "内核工具清单包含冲突的权限标记",
);
const tools = Array.from({ length: 257 }, (_, i) => ({ ...parsed[0], name: "demo_" + i }));
expect("允许 256 个工具", readCockpitTools(tools.slice(0, 256)).length, 256);
expect("拒绝超限清单", rejectReason(tools), "内核工具清单无法识别");

console.log(`PASS ${passed}`);
"""

MODEL_SCRIPT = """\
import { readCockpitModels } from "./cockpitData.ts";

let passed = 0;
function expect(label: string, actual: unknown, expected: unknown): void {
  if (actual !== expected) {
    console.error(
      `FAIL ${label}: expected ${JSON.stringify(expected)}, got ${JSON.stringify(actual)}`,
    );
    process.exit(1);
  }
  passed += 1;
}

const emoji = "\\u{1F600}";
const model = (id: unknown) => readCockpitModels([{ id, provider: "openai", configured: true, available: true }]);
const provider = (value: unknown) => readCockpitModels([{ id: "m", provider: value, configured: true, available: true }]);

expect("300 ASCII 保留", model("m".repeat(300)).length, 1);
expect("301 ASCII 丢弃", model("m".repeat(301)).length, 0);
expect("150 emoji 保留", model(emoji.repeat(150)).length, 1);
expect("200 emoji 保留", model(emoji.repeat(200))[0]?.id, emoji.repeat(200));
expect("300 emoji 保留", model(emoji.repeat(300))[0]?.id, emoji.repeat(300));
expect("301 emoji 丢弃", model(emoji.repeat(301)).length, 0);
expect("混合 300 码点保留", model(emoji + "a".repeat(299))[0]?.id, emoji + "a".repeat(299));
expect("混合 301 码点丢弃", model(emoji + "a".repeat(300)).length, 0);
expect("100 emoji 线路保留", provider(emoji.repeat(100))[0]?.provider, emoji.repeat(100));
expect("101 emoji 线路丢弃", provider(emoji.repeat(101)).length, 0);

console.log(`PASS ${passed}`);
"""

EXPECTED = 13
SIZE_EXPECTED = 18
TOOL_EXPECTED = 24
MODEL_EXPECTED = 10


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _require(relative: str, fragments: tuple[str, ...]) -> int:
    text = _read(relative)
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{relative} 缺少：" + "、".join(missing))
    return len(fragments)


def _structure() -> int:
    checked = _require(SHARED, SHARED_FRAGMENTS)
    checked += _require(COCKPIT, COCKPIT_FRAGMENTS)
    checked += _require(COCKPIT_DATA, COCKPIT_DATA_FRAGMENTS)
    checked += _require(TOOL_CATALOG, TOOL_CATALOG_FRAGMENTS)
    checked += _require(QUEUE_PANEL, QUEUE_FRAGMENTS)
    checked += _require(QUEUE_LIVE, QUEUE_LIVE_FRAGMENTS)
    checked += _require(RESULT_DETAILS, RESULT_FRAGMENTS)
    checked += _require(BRANCH_DIALOG, BRANCH_FRAGMENTS)
    checked += _require(USAGE_DIALOG, USAGE_DIALOG_FRAGMENTS)
    checked += _require(SIDEBAR, SIDEBAR_FRAGMENTS)
    checked += _require(BRANCH_SUMMARY, BRANCH_SUMMARY_FRAGMENTS)
    checked += _require(SETTINGS, SETTINGS_FRAGMENTS)
    checked += _require(INDEX_HEALTH, INDEX_HEALTH_FRAGMENTS)
    checked += _require(SEARCH_PREFERENCES, SEARCH_PREFERENCES_FRAGMENTS)
    checked += _require(SEARCH_STATUS, SEARCH_STATUS_FRAGMENTS)
    checked += _require(RECENTS_NOTICE, RECENTS_NOTICE_FRAGMENTS)
    checked += _require(QUEUE_COMPACTION, QUEUE_COMPACTION_FRAGMENTS)
    checked += _require(QUEUE_PANEL, QUEUE_EDIT_FRAGMENTS)
    checked += _require(CONTEXT_EDIT, CONTEXT_EDIT_FRAGMENTS)
    checked += _require(DIFF_CARD, DIFF_CARD_FRAGMENTS)
    checked += _require(DIFF_CARD_FILE_LIST, DIFF_CARD_FILE_LIST_FRAGMENTS)
    checked += _require(DIFF_REVIEW, DIFF_REVIEW_FRAGMENTS)
    checked += _require(RIGHT_PANEL, RIGHT_PANEL_FRAGMENTS)
    checked += _require(WORKSPACE_PAGES, WORKSPACE_PAGES_FRAGMENTS[1:])
    checked += _require(LIBRARY_FILE_ROW, LIBRARY_FILE_ROW_FRAGMENTS)
    checked += _require(RECENT_SESSION_ROW, ('import { formatRelativeTime } from "@boss-harness/shared";', "formatRelativeTime(session.updatedAt, now)"))
    checked += _require(APP, APP_FRAGMENTS)
    checked += _require(HARNESS_REPLICA, HARNESS_REPLICA_FRAGMENTS)
    checked += _require(CONVERSATION_AREA, CONVERSATION_AREA_FRAGMENTS)
    checked += _require(WORKSPACE_SKILLS, WORKSPACE_SKILLS_FRAGMENTS)
    checked += _require(DELETE_CLEANUP, DELETE_CLEANUP_FRAGMENTS)
    checked += _require(ATTACHMENT_SIZE, ATTACHMENT_FRAGMENTS)
    composer_text = _read(COMPOSER)
    attachments_text = _read(COMPOSER_ATTACHMENTS)
    checked += _require(COMPOSER, (COMPOSER_FRAGMENTS[0], COMPOSER_FRAGMENTS[4]))
    checked += _require(COMPOSER_ATTACHMENTS, COMPOSER_FRAGMENTS[1:4])
    cockpit = _read(COCKPIT)
    if "Intl.NumberFormat" in cockpit or "NUMBER.format" in cockpit:
        raise ValueError(f"{COCKPIT} 仍使用独立的数字格式化器")
    cockpit_data = _read(COCKPIT_DATA)
    catalog = _read(TOOL_CATALOG)
    if "safeSlice" in catalog or "cleaned.length" in catalog:
        raise ValueError(f"{TOOL_CATALOG} 的工具描述必须按 Unicode 码点截断，不得按 UTF-16 长度或偏移")
    if "trimmed.length <= limit" in cockpit_data or "item.length > 0 && item.length <= MAX_TEXT" in cockpit_data:
        raise ValueError(f"{COCKPIT_DATA} 的驾驶舱文本与模型目录必须按 Unicode 码点计数")
    if "TOOL_DESCRIPTION_LIMIT" in cockpit_data or "rawDescription" in cockpit_data:
        raise ValueError(f"{COCKPIT_DATA} 的工具描述必须统一经工具目录处理")
    composer = _read(COMPOSER) + "\n" + _read(COMPOSER_ATTACHMENTS)
    if "file.size / 1000" in composer or "Math.ceil(file.size" in composer:
        raise ValueError(f"{COMPOSER} 仍按字节除以 1000 向上取整展示附件大小")
    branch_dialog = _read(BRANCH_DIALOG)
    for stale in ("第 {endpoint.depth} 回合", "第 {index + 1} 回合之后", "label: `第 ${index + 1} 回合之后`"):
        if stale in branch_dialog:
            raise ValueError(f"{BRANCH_DIALOG} 仍直接拼接回合序号：{stale}")
    usage_dialog = _read(USAGE_DIALOG)
    if "第 ${index + 1} 回合" in usage_dialog:
        raise ValueError(f"{USAGE_DIALOG} 仍直接拼接回合序号")
    app = _read(APP)
    if "第 ${index} 回合之后（重新输入第 ${index + 1} 条消息）" in app:
        raise ValueError(f"{APP} 仍直接拼接初始分支目标序号")
    direct = []
    for path in (ROOT / RENDERER).rglob("*.tsx"):
        for line_number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
            if 'toLocaleString("zh-CN")' in line or "toLocaleString('zh-CN')" in line:
                direct.append(f"{path.relative_to(ROOT)}:{line_number}")
    if direct:
        raise ValueError("渲染层仍直接调用 toLocaleString：" + "、".join(direct))
    return checked + 9


def _run_node(folder: Path, script: str, name: str, expected: int, label: str) -> int:
    harness = folder / name
    harness.write_text(script, encoding="utf-8")
    result = subprocess.run(["node", str(harness)], capture_output=True, text=True, timeout=120)
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).strip()
        raise ValueError(f"{label}行为用例失败：" + detail[:400])
    if f"PASS {expected}" not in result.stdout:
        raise ValueError(f"{label}行为用例数量不符：{result.stdout.strip()}")
    return expected


def _behavior() -> tuple[int, int, int, int]:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "index.ts").write_text(_read(SHARED), encoding="utf-8")
        (folder / "attachmentSize.ts").write_text(_read(ATTACHMENT_SIZE), encoding="utf-8")
        cockpit_data = _read(COCKPIT_DATA).replace(
            'from "@boss-harness/shared"', 'from "./index.ts"'
        ).replace('from "./taskCheck"', 'from "./taskCheck.ts"').replace(
            'from "./toolCatalog"', 'from "./toolCatalog.ts"'
        )
        (folder / "toolCatalog.ts").write_text(_read(TOOL_CATALOG), encoding="utf-8")
        (folder / "cockpitData.ts").write_text(cockpit_data, encoding="utf-8")
        (folder / "taskCheck.ts").write_text(
            "export function labeledValue(_labels: Record<string, string>, value: string): string { return value; }\n",
            encoding="utf-8",
        )
        counts = _run_node(folder, NODE_SCRIPT, "harness.ts", EXPECTED, "计数展示")
        sizes = _run_node(folder, SIZE_SCRIPT, "sizeHarness.ts", SIZE_EXPECTED, "附件大小")
        tools = _run_node(folder, TOOL_SCRIPT, "toolHarness.ts", TOOL_EXPECTED, "工具摘要")
        models = _run_node(folder, MODEL_SCRIPT, "modelHarness.ts", MODEL_EXPECTED, "模型目录码点")
    return counts, sizes, tools, models


def main() -> int:
    try:
        structure = _structure()
        counts, sizes, tools, models = _behavior()
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"计数展示核对失败，{error}", file=sys.stderr)
        return 2
    print(
        f"计数展示一致：{structure} 项结构、{counts} 项计数行为、"
        f"{sizes} 项附件大小行为、{tools} 项工具摘要行为、{models} 项模型目录码点行为"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
