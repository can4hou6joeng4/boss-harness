#!/usr/bin/env python3
"""核对未发送草稿的本地持久化、消息引用与输入区边界规则。

`composerDraftStorage.ts` 只保存正文、技能 id 与历史调取前的原稿：单条正文按码点
限制长度，技能 id 过滤、去重后按每回合上限 `MAX_TURN_SKILLS` 保留前几项；解析时
按 Unicode 码点校验 1–200 个字符的 `projectId`、校验 `recallDraft`，用无原型对象
承接外部会话键；最多保留 20 条并稳定排序；未变条目沿用原时间戳；全空时删除存储键；
存储不可用或超限时静默回退。
`composerDraft.ts` 的 `appendQuote()` 按 Unicode 码点截取引用片段并追加到已有草稿，
保留正文、附件与技能，空引用与非法上限不改变原草稿。
`shouldPasteAsAttachment()` 按 Unicode 码点判断粘贴文本是否达到 5000 字符转附件阈值，
输入区 `onPaste` 只调用该判定，不按 UTF-16 码元提前转换 emoji 文本。
`settleRejectedComposerSubmit()` 在发送回调抛异常时解除普通发送的提交锁并保留草稿，
队列发送继续保留原请求编号并标记待核对；草稿 id 已变化时不改动当前草稿。
这里用 Node 在临时目录加载真实模块（改写共享包与无扩展名导入），逐项核对解析、
加载、保存、恢复、消息引用、粘贴转附件与提交结算。

技能数量上限另有一组对照：内核对超出上限的 `skillIds` 整条拒绝，所以草稿存储、
输入区技能菜单、技能标签与重试必须是同一个数。结构侧核对它们引用同一常量或
声明同一数值；行为侧在临时目录构造内核 `SkillCatalog`，确认该上限正是内核接受
的最大数量、多一项即被拒绝。

项目标识上限另有一组对照：内核 `SessionStore.create()` 对 `projectId` 以 Python `len()`
限 200 个字符，草稿存储必须采用同样的 Unicode 码点口径。行为侧在临时目录构造
`SessionStore`，确认 128 / 200 码点的 ASCII、emoji 与混合文本 `projectId` 被接受并在
`list_threads()` 中逐字返回，201 码点被拒绝。不启动内核进程、模型或招聘平台。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
STORAGE = "apps/desktop/src/renderer/src/data/composerDraftStorage.ts"
COMPOSER_DRAFT = "apps/desktop/src/renderer/src/data/composerDraft.ts"
UI_STORAGE = "apps/desktop/src/renderer/src/data/uiStorage.ts"
SHARED = "packages/shared/src/index.ts"
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
KERNEL = "harness/src"
DOCS = "docs/TECHNICAL_REFERENCE.md"

STORAGE_FRAGMENTS = (
    'import { MAX_MESSAGE_TEXT_LENGTH, MAX_TURN_SKILLS, createComposerDraft, type ComposerDraft } from "./composerDraft";',
    'export const COMPOSER_DRAFT_STORAGE_KEY = UI_STORAGE_PREFIX + "composerDrafts";',
    "export const MAX_DRAFT_TEXT_LENGTH = MAX_MESSAGE_TEXT_LENGTH;",
    "export const MAX_SESSION_DRAFTS = 20;",
    '? [...new Set(record.skillIds.filter((id): id is string => typeof id === "string" && id.trim().length > 0))].slice(0, MAX_TURN_SKILLS)',
    'const skillIds = [...new Set((draft.skillIds ?? []).filter(id => typeof id === "string" && id.trim().length > 0))].slice(0, MAX_TURN_SKILLS);',
    "const MAX_PROJECT_ID_LENGTH = 200;",
    "const STORE_VERSION = 1;",
    'if (typeof record.text !== "string" || codePointLength(record.text) > MAX_DRAFT_TEXT_LENGTH) return null;',
    'const recallDraft = typeof record.recallDraft === "string" && codePointLength(record.recallDraft) <= MAX_DRAFT_TEXT_LENGTH',
    'if (!record.text.trim() && skillIds.length === 0) return null;',
    'typeof record.updatedAt === "number" && Number.isFinite(record.updatedAt) && record.updatedAt >= 0',
    "record.projectId.trim() === record.projectId",
    "record.projectId.trim().length > 0 && codePointLength(record.projectId) <= MAX_PROJECT_ID_LENGTH",
    "const sessions = Object.entries(store.sessions)",
    ".sort(([idA, a], [idB, b]) => b.updatedAt - a.updatedAt || idA.localeCompare(idB))",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return empty;',
    "if (record.version !== STORE_VERSION) return empty;",
    "const sessions: Record<string, PersistedComposerDraft> = Object.create(null);",
    "if (!id.trim()) continue;",
    "return prune({ home: draftEntry(record.home) ?? undefined, sessions });",
    "export function loadComposerDraftStore(storage: DraftStorage | null = defaultStorage()): PersistedComposerDraftStore {",
    "return raw === null ? empty : parseComposerDraftStore(JSON.parse(raw));",
    "} catch { return empty; }",
    "if (codePointLength(draft.text) > MAX_DRAFT_TEXT_LENGTH) return null;",
    "const recallDraft = draft.recallDraft !== undefined && codePointLength(draft.recallDraft) <= MAX_DRAFT_TEXT_LENGTH ? draft.recallDraft : undefined;",
    "const unchanged = sameDraft(current, previousEntry)",
    '&& (id !== null || (previousEntry?.projectId ?? "") === (homeProjectId || ""));',
    "const entry: PersistedComposerDraft = { ...current, updatedAt: unchanged ? previousEntry!.updatedAt : now };",
    "if (id === null && homeProjectId) entry.projectId = homeProjectId;",
    "storage.removeItem(COMPOSER_DRAFT_STORAGE_KEY);",
    "storage.setItem(COMPOSER_DRAFT_STORAGE_KEY, JSON.stringify({ version: STORE_VERSION, ...pruned }));",
    "export function restoreComposerDraft(entry?: PersistedComposerDraft): ComposerDraft {",
    "return entry ? { ...draft, text: entry.recallDraft ?? entry.text, skillIds: entry.skillIds } : draft;",
    "export function restoreSessionDrafts(store: PersistedComposerDraftStore): Record<string, ComposerDraft> {",
    "return Object.fromEntries(Object.entries(store.sessions).map(([id, entry]) => [id, restoreComposerDraft(entry)]));",
)

# 输入区的三处判定都与同一常量比较；菜单页脚的数字也由它渲染。
COMPOSER_FRAGMENTS = (
    "return current.length >= MAX_TURN_SKILLS ? previous : { ...previous, skillIds: [...current, id] };",
    "disabled={submitting || (selectedSkillIds.length >= MAX_TURN_SKILLS && !selectedSkillIds.includes(skill.id))}",
    'selectedSkillIds.length >= MAX_TURN_SKILLS && <div className="composer-menu-footer">每回合最多选择 {MAX_TURN_SKILLS} 项技能。</div>}',
    "import { createComposerDraft, clearFoundQueueDraft, clearTransferredDraft,",
    "draftQueueIntent, settleRejectedComposerSubmit, shouldPasteAsAttachment, withQueueIntent,",
    "if (shouldPasteAsAttachment(text) && attachments.length < MAX_ATTACHMENTS && !readingRef.current && !readingAttachments && !submitting) {",
    "settle(previous => clearFoundQueueDraft(previous, pending));",
    "updateDraft(previous => settleRejectedComposerSubmit(previous, submitted.id, queueing, queueRequest));",
    ': "提交结果尚未确认；内容已保留在输入框，请先核对聊天记录再决定是否重发。");',
    '"队列提交结果尚未确认；可在队列面板核对，恢复原消息后再次提交会使用同一请求编号。"',
)

# 核对命中与发送成功共用同一边界：正文 / 附件按原请求清理，技能只移除已提交的 id。
QUEUE_CLEAR_FRAGMENTS = (
    "export function clearFoundQueueDraft(current: ComposerDraft, pending: QueueSubmission): ComposerDraft {",
    "const matchesPending = composedMessageText(current.text, current.attachments) === pending.text;",
    "skillIds: (current.skillIds ?? []).filter(id => !sentSkills.has(id)),",
)

QUOTE_FRAGMENTS = (
    'import { codePointLength } from "@boss-harness/shared";',
    "export const QUOTE_LIMIT = 100;",
    "function sliceCodePoints(text: string, limit: number): string {",
    'return Array.from(text).slice(0, limit).join("");',
    "if (!text || limit <= 0) return draft;",
    "const body = sliceCodePoints(text, limit);",
    'const quoted = `> ${body}${codePointLength(text) > limit ? "…" : ""}`;',
)

PASTE_FRAGMENTS = (
    "export const PASTE_ATTACHMENT_MIN_CHARS = 5000;",
    "export function shouldPasteAsAttachment(text: string): boolean {",
    "return codePointLength(text) >= PASTE_ATTACHMENT_MIN_CHARS;",
)

# 回调异常经同一结算函数：普通发送解锁，队列发送保留编号并标记待核对，冲突 id 不改动。
SETTLE_FRAGMENTS = (
    "export function settleRejectedComposerSubmit(",
    "if (current.id !== submittedId) return current;",
    "if (!queueing || !queueRequest) return { ...current, submitting: false };",
    "return { ...current, submitting: false, queueSubmission: { ...queueRequest, uncertain: true } };",
)

# 仍各自声明数值的两处：输入区技能标签的展示上限与重试请求的技能上限。
SIBLING_LIMITS = (
    ("apps/desktop/src/renderer/src/data/skillChips.ts", r"^export const SKILL_CHIP_LIMIT = (\d+);$", "输入区技能标签"),
    ("apps/desktop/src/renderer/src/data/messageRetry.ts", r"^const MAX_RETRY_SKILLS = (\d+);$", "重试请求"),
)

NODE_SCRIPT = r"""
import { pathToFileURL } from "node:url";
const {
  parseComposerDraftStore, loadComposerDraftStore, saveComposerDrafts,
  restoreComposerDraft, restoreSessionDrafts, COMPOSER_DRAFT_STORAGE_KEY,
} = await import(pathToFileURL(process.argv[1]).href);
const {
  MAX_TURN_SKILLS, QUOTE_LIMIT, PASTE_ATTACHMENT_MIN_CHARS, appendQuote, clearFoundQueueDraft,
  clearTransferredDraft, composerSendResult, settleRejectedComposerSubmit, shouldPasteAsAttachment, createComposerDraft,
} = await import(pathToFileURL(process.argv[2]).href);
const draft = (over = {}) => ({ id: "d1", text: "", textVersion: 0, attachments: [], skillIds: [], pendingReads: 0, submitting: false, ...over });
const ids = (total) => Array.from({ length: total }, (_, index) => `k${String(index).padStart(2, "0")}`);
const pasteCase = (text) => [Array.from(text).length, text.length, shouldPasteAsAttachment(text)];
const submitCase = async (mode, queueing = false, queueRequest) => {
  const submitted = draft({ text: "hello", attachments: [{ id: "a1", name: "a.txt", text: "x", size: 1 }], skillIds: ["s1"], submitting: true });
  let settled;
  try {
    const transferred = mode === "reject"
      ? await Promise.reject(new Error("boom"))
      : mode === "throw"
        ? (() => { throw new Error("boom"); })()
        : mode;
    const normalized = composerSendResult(transferred);
    settled = normalized === "sent"
      ? clearTransferredDraft(submitted, submitted)
      : normalized === "rejected" && queueing
        ? { ...submitted, submitting: false, queueSubmission: undefined }
        : settleRejectedComposerSubmit(submitted, submitted.id, queueing, queueRequest);
  } catch {
    settled = settleRejectedComposerSubmit(submitted, submitted.id, queueing, queueRequest);
  }
  return [
    settled.text,
    settled.attachments.length,
    settled.skillIds.slice(),
    settled.submitting,
    settled.queueSubmission?.uncertain ?? null,
    settled.queueSubmission?.id ?? null,
  ];
};
const box = (initial) => {
  const map = new Map();
  if (initial !== undefined) map.set(COMPOSER_DRAFT_STORAGE_KEY, JSON.stringify(initial));
  const removed = [];
  const set = [];
  return {
    map, removed, set,
    storage: {
      getItem: (key) => (map.has(key) ? map.get(key) : null),
      setItem: (key, value) => { set.push(key); map.set(key, String(value)); },
      removeItem: (key) => { removed.push(key); map.delete(key); },
    },
  };
};
const readStore = (b) => JSON.parse(b.map.get(COMPOSER_DRAFT_STORAGE_KEY));
const memory = (get) => ({ getItem: get, setItem: () => {}, removeItem: () => {} });
const quoteResult = (source, limit = QUOTE_LIMIT) => {
  const out = appendQuote(createComposerDraft("q"), source, limit);
  const start = out.text.startsWith("> ") ? 2 : -1;
  const end = start >= 0 ? out.text.indexOf("\n", start) : -1;
  const body = start >= 0 && end >= 0 ? out.text.slice(start, end) : null;
  return {
    body,
    codePoints: body === null ? -1 : Array.from(body).length,
    utf16: body === null ? -1 : body.length,
    wellFormed: body !== null && body.isWellFormed(),
    version: out.textVersion,
    endsWithBlankLine: out.text.endsWith("\n\n"),
  };
};
const results = {
  limit: MAX_TURN_SKILLS,
  parse: [
    parseComposerDraftStore(null),
    parseComposerDraftStore({ version: 2, sessions: {} }),
    parseComposerDraftStore({
      version: 1,
      home: { text: "hi", skillIds: ["a", "a", " ", "b"], updatedAt: 5, projectId: "p", recallDraft: "orig" },
      sessions: {},
    }),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, sessions: {
        a: { text: "  ", skillIds: [], updatedAt: 1 },
        b: { text: "", skillIds: ["x"], updatedAt: 2 },
      } });
      return [Object.keys(parsed.sessions), parsed.sessions.b.skillIds];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({
        version: 1,
        home: { text: "x".repeat(100001), skillIds: [], updatedAt: 1 },
        sessions: { emoji: { text: "😀".repeat(100000), skillIds: [], updatedAt: 2 } },
      });
      return [parsed.home === undefined, Object.keys(parsed.sessions), parsed.sessions.emoji.text.length];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, sessions: {
        a: { text: "t", skillIds: [], updatedAt: 1, recallDraft: 42 },
        b: { text: "t", skillIds: [], updatedAt: 1, recallDraft: "x".repeat(100001) },
        c: { text: "t", skillIds: [], updatedAt: 1, recallDraft: "ok" },
      } });
      return [parsed.sessions.a.recallDraft === undefined, parsed.sessions.b.recallDraft === undefined, parsed.sessions.c.recallDraft];
    })(),
    (() => {
      const bad = [" p", "p ", "", "p".repeat(201)];
      const parsed = parseComposerDraftStore({ version: 1, sessions: Object.fromEntries(
        bad.map((projectId, index) => [`s${index}`, { text: "t", skillIds: [], updatedAt: 1, projectId }]),
      ) });
      return bad.map((_, index) => parsed.sessions[`s${index}`].projectId === undefined);
    })(),
    (() => {
      const cases = [
        ["ascii128", "a".repeat(128)],
        ["emoji128", "😀".repeat(128)],
        ["mixed128", "a😀".repeat(64)],
        ["ascii200", "a".repeat(200)],
        ["mixed200", "a😀".repeat(100)],
        ["emoji200", "😀".repeat(200)],
        ["ascii201", "a".repeat(201)],
        ["mixed201", "a😀".repeat(100) + "a"],
        ["emoji201", "😀".repeat(201)],
        ["paddedEmoji", "😀".repeat(128) + " "],
        ["numeric", 7],
      ];
      const parsed = parseComposerDraftStore({ version: 1, sessions: Object.fromEntries(
        cases.map(([key, projectId]) => [key, { text: "项目草稿", skillIds: ["k01"], updatedAt: 2, projectId }]),
      ) });
      return cases.map(([key, projectId]) => {
        const entry = parsed.sessions[key];
        const kept = entry.projectId !== undefined;
        return [kept && entry.projectId === projectId, kept ? Array.from(entry.projectId).length : -1,
          kept ? entry.projectId.length : -1, entry.text, entry.skillIds];
      });
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, sessions: {
        a: { text: "t", skillIds: [], updatedAt: -1 },
        b: { text: "t", skillIds: [], updatedAt: "5" },
        c: { text: "t", skillIds: [], updatedAt: 7 },
      } });
      return [parsed.sessions.a.updatedAt, parsed.sessions.b.updatedAt, parsed.sessions.c.updatedAt];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, sessions: {
        " ": { text: "t", skillIds: [], updatedAt: 1 },
        ok: "nope",
        good: { text: "t", skillIds: [], updatedAt: 1 },
      } });
      return Object.keys(parsed.sessions);
    })(),
    (() => {
      const sessions = {};
      for (let index = 0; index < 22; index += 1) sessions[`s${String(index).padStart(2, "0")}`] = { text: "t", skillIds: [], updatedAt: index };
      const keys = Object.keys(parseComposerDraftStore({ version: 1, sessions }).sessions);
      return [keys.length, keys[0], keys[keys.length - 1]];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, sessions: {
        b: { text: "t", skillIds: [], updatedAt: 9 },
        a: { text: "t", skillIds: [], updatedAt: 9 },
      } });
      return Object.keys(parsed.sessions);
    })(),
    (() => {
      const parsed = parseComposerDraftStore(JSON.parse('{"version":1,"sessions":{"__proto__":{"text":"x","skillIds":[],"updatedAt":1}}}'));
      return [Object.keys(parsed.sessions), parsed.sessions["__proto__"].text, ({}).text === undefined,
        Object.getPrototypeOf(parsed.sessions) === Object.prototype];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, home: { text: "t", skillIds: ids(10), updatedAt: 1 }, sessions: {} });
      return [parsed.home.skillIds.length, parsed.home.skillIds[9]];
    })(),
    (() => {
      const parsed = parseComposerDraftStore({ version: 1, home: { text: "t", skillIds: ids(11), updatedAt: 1 },
        sessions: { s1: { text: "", skillIds: ids(12), updatedAt: 2 } } });
      return [parsed.home.skillIds, parsed.sessions.s1.skillIds.length, parsed.sessions.s1.skillIds[9]];
    })(),
    (() => {
      const noisy = ["k00", "k00", " ", 7, null, ...ids(11)];
      const parsed = parseComposerDraftStore({ version: 1, home: { text: "t", skillIds: noisy, updatedAt: 1 }, sessions: {} });
      return [parsed.home.skillIds.length, parsed.home.skillIds[0], parsed.home.skillIds[9]];
    })(),
  ],
  load: [
    loadComposerDraftStore(null),
    loadComposerDraftStore(memory(() => { throw new Error("denied"); })),
    loadComposerDraftStore(memory(() => "not json")),
    loadComposerDraftStore(memory(() => null)),
    (() => {
      const loaded = loadComposerDraftStore(memory(() => JSON.stringify({ version: 1, home: { text: "hi", skillIds: [], updatedAt: 3 } })));
      return [loaded.home.text, loaded.home.updatedAt];
    })(),
  ],
  save: [
    (() => { saveComposerDrafts(draft({ text: "t" }), {}, null, 10); return true; })(),
    (() => {
      const b = box();
      saveComposerDrafts(draft({
        text: "hi",
        skillIds: ["a", "a", " "],
        attachments: [{ id: "f", name: "f.txt", text: "x", size: 1 }],
        submitting: true,
      }), { s1: draft({ text: "later" }) }, b.storage, 50, "proj");
      const stored = readStore(b);
      return [stored.home.text, stored.home.projectId, stored.home.skillIds, Object.keys(stored.home),
        Object.keys(stored.sessions), stored.sessions.s1.text, stored.version];
    })(),
    (() => {
      const b = box({ version: 1, home: { text: "hi", skillIds: [], updatedAt: 111 }, sessions: { s1: { text: "old", skillIds: [], updatedAt: 222 } } });
      saveComposerDrafts(draft({ text: "hi" }), { s1: draft({ text: "new" }) }, b.storage, 999);
      const stored = readStore(b);
      return [stored.home.updatedAt, stored.sessions.s1.updatedAt];
    })(),
    (() => {
      const b = box({ version: 1, home: { text: "hi", skillIds: [], updatedAt: 111, projectId: "p1" }, sessions: {} });
      saveComposerDrafts(draft({ text: "hi" }), {}, b.storage, 999, "p2");
      const stored = readStore(b);
      return [stored.home.updatedAt, stored.home.projectId];
    })(),
    (() => {
      const b = box();
      const emoji = "😀".repeat(128);
      const mixed = "a😀".repeat(100);
      const value = draft({ text: "首页草稿", skillIds: ["k01"] });
      saveComposerDrafts(value, {}, b.storage, 50, emoji);
      const first = readStore(b);
      const loaded = loadComposerDraftStore(b.storage);
      saveComposerDrafts(value, {}, b.storage, 75, emoji);
      const second = readStore(b);
      saveComposerDrafts(value, {}, b.storage, 90, mixed);
      const third = readStore(b);
      const loadedThird = loadComposerDraftStore(b.storage);
      const firstKept = first.home.projectId !== undefined;
      const thirdKept = third.home.projectId !== undefined;
      return [firstKept && first.home.projectId === emoji, firstKept ? Array.from(first.home.projectId).length : -1,
        firstKept ? first.home.projectId.length : -1,
        loaded.home?.projectId === emoji, loaded.home?.text, loaded.home?.skillIds,
        second.home.updatedAt, third.home.updatedAt, thirdKept && third.home.projectId === mixed,
        thirdKept ? Array.from(third.home.projectId).length : -1, thirdKept ? third.home.projectId.length : -1,
        loadedThird.home?.projectId === mixed];
    })(),
    (() => {
      const b = box({ version: 1, home: { text: "old", skillIds: [], updatedAt: 1 } });
      saveComposerDrafts(draft(), {}, b.storage, 10, "proj");
      return [b.removed, b.set.length, b.map.size];
    })(),
    (() => {
      const b = box();
      b.storage.setItem = () => { throw new Error("quota"); };
      saveComposerDrafts(draft({ text: "t" }), {}, b.storage, 1);
      return true;
    })(),
    (() => {
      const b = box();
      saveComposerDrafts(draft({ text: "x".repeat(100001) }), { s1: draft({ text: "ok" }) }, b.storage, 1);
      const stored = readStore(b);
      return [stored.home === undefined, Object.keys(stored.sessions)];
    })(),
    (() => {
      const b = box();
      saveComposerDrafts(draft({ text: "hi" }), { " ": draft({ text: "x" }), s1: draft({ text: "y" }) }, b.storage, 1);
      return Object.keys(readStore(b).sessions);
    })(),
    (() => {
      const sessions = {};
      for (let index = 0; index < 21; index += 1) sessions[`s${String(index).padStart(2, "0")}`] = draft({ text: "t" });
      const b = box();
      saveComposerDrafts(draft({ text: "home" }), sessions, b.storage, 5);
      const keys = Object.keys(readStore(b).sessions);
      return [keys.length, keys.includes("s20"), keys.includes("s00")];
    })(),
    (() => {
      const b = box();
      saveComposerDrafts(draft({ text: "hi", skillIds: ids(12) }), { s1: draft({ skillIds: ids(11) }) }, b.storage, 5);
      const stored = readStore(b);
      return [stored.home.skillIds, stored.sessions.s1.skillIds.length, stored.sessions.s1.skillIds[9]];
    })(),
    (() => {
      const b = box();
      saveComposerDrafts(draft({ text: "hi", skillIds: ids(10) }), {}, b.storage, 5);
      return readStore(b).home.skillIds.length;
    })(),
    (() => {
      const b = box({ version: 1, home: { text: "hi", skillIds: ids(12), updatedAt: 111 }, sessions: {} });
      saveComposerDrafts(draft({ text: "hi", skillIds: ids(10) }), {}, b.storage, 999);
      const stored = readStore(b);
      return [stored.home.updatedAt, stored.home.skillIds.length];
    })(),
  ],
  restore: [
    (() => {
      const restored = restoreComposerDraft();
      return [restored.text, restored.skillIds, restored.attachments, typeof restored.id];
    })(),
    (() => {
      const restored = restoreComposerDraft({ text: "quoted", skillIds: ["s"], updatedAt: 1, recallDraft: "orig" });
      return [restored.text, restored.skillIds];
    })(),
    restoreComposerDraft({ text: "quoted", skillIds: [], updatedAt: 1 }).text,
    (() => {
      const first = restoreComposerDraft({ text: "t", skillIds: [], updatedAt: 1 });
      const second = restoreComposerDraft({ text: "t", skillIds: [], updatedAt: 1 });
      return [first.text, first.id !== second.id];
    })(),
    (() => {
      const restored = restoreSessionDrafts({ home: { text: "h", skillIds: [], updatedAt: 1 }, sessions: { a: { text: "x", skillIds: ["k"], updatedAt: 1, recallDraft: "orig" } } });
      return [Object.keys(restored), restored.a.text, restored.a.skillIds];
    })(),
    (() => {
      const loaded = loadComposerDraftStore(memory(() => JSON.stringify({ version: 1,
        home: { text: "h", skillIds: ids(12), updatedAt: 1 }, sessions: { a: { text: "", skillIds: ids(11), updatedAt: 1 } } })));
      const home = restoreComposerDraft(loaded.home);
      const sessions = restoreSessionDrafts(loaded);
      return [home.skillIds.length, home.skillIds[9], sessions.a.skillIds.length];
    })(),
    (() => {
      const projectId = "😀".repeat(128);
      const loaded = loadComposerDraftStore(memory(() => JSON.stringify({ version: 1,
        home: { text: "首页草稿", skillIds: ["k01"], updatedAt: 1, projectId }, sessions: {} })));
      const restored = restoreComposerDraft(loaded.home);
      const kept = loaded.home.projectId !== undefined;
      return [kept && loaded.home.projectId === projectId, kept ? loaded.home.projectId.length : -1,
        restored.text, restored.skillIds];
    })(),
  ],
  queueClear: [
    (() => {
      const pending = { text: "hello", intent: "steering", id: "q1", skillIds: ["a", "b"], uncertain: true };
      const cleared = clearFoundQueueDraft(draft({ text: "hello", textVersion: 2, skillIds: ["a", "b", "c"],
        submitting: true, queueSubmission: pending }), pending);
      return [cleared.text, cleared.attachments, cleared.skillIds, cleared.submitting,
        cleared.queueSubmission === undefined, cleared.textVersion];
    })(),
    (() => {
      const pending = { text: "hello\n\n附件：f.txt\n\nx", intent: "followUp", id: "q2", skillIds: ["a"], uncertain: true };
      const file = { id: "f1", name: "f.txt", text: "x", size: 1 };
      const cleared = clearFoundQueueDraft(draft({ text: "hello", textVersion: 3, attachments: [file], skillIds: ["a", "b"] }), pending);
      return [cleared.text, cleared.attachments.length, cleared.skillIds, cleared.textVersion];
    })(),
    (() => {
      const pending = { text: "hello", intent: "steering", id: "q3", skillIds: ["a", "b"], uncertain: true };
      const file = { id: "f1", name: "f.txt", text: "kept", size: 5 };
      const cleared = clearFoundQueueDraft(draft({ text: "edited", textVersion: 4, attachments: [file], skillIds: ["b", "c"] }), pending);
      return [cleared.text, cleared.attachments.length, cleared.skillIds, cleared.textVersion];
    })(),
    (() => {
      const pending = { text: "same", intent: "steering", id: "q4", skillIds: [], uncertain: true };
      const cleared = clearFoundQueueDraft(draft({ text: "same", skillIds: ["x", "y"] }), pending);
      return [cleared.text, cleared.skillIds, cleared.textVersion];
    })(),
    (() => {
      const pending = { text: "", intent: "steering", id: "q5", skillIds: ["k"], uncertain: true };
      const cleared = clearFoundQueueDraft(draft({ text: "", textVersion: 7, skillIds: ["k"] }), pending);
      return [cleared.text, cleared.textVersion, cleared.skillIds, cleared.queueSubmission === undefined];
    })(),
  ],
  quote: [
    quoteResult("a".repeat(100)),
    quoteResult("a".repeat(101)),
    quoteResult("😀".repeat(50)),
    quoteResult("😀".repeat(51)),
    quoteResult("😀".repeat(99)),
    quoteResult("😀".repeat(100)),
    quoteResult("😀".repeat(101)),
    quoteResult("a😀".repeat(50)),
    quoteResult("a😀".repeat(50) + "a"),
    quoteResult("😀", 1),
    quoteResult("😀😀", 1),
    quoteResult("😀😀", 2),
    quoteResult("😀😀😀", 2),
    quoteResult("  😀  "),
    quoteResult("😀".repeat(100) + "  "),
    (() => {
      const current = createComposerDraft("q");
      const empty = appendQuote(current, "", 100);
      const blank = appendQuote(current, " \n\t ", 100);
      const zero = appendQuote(current, "hello", 0);
      const negative = appendQuote(current, "hello", -1);
      return [empty === current, blank === current, zero === current, negative === current,
        current.text, current.textVersion];
    })(),
    (() => {
      const attachment = { id: "f1", name: "a.txt", text: "x", size: 1 };
      const current = { ...createComposerDraft("q"), text: "原稿", textVersion: 4, attachments: [attachment], skillIds: ["s1"] };
      const out = appendQuote(current, "引用", 100);
      return [out.text, current.text, out.textVersion, out.attachments === current.attachments,
        out.skillIds === current.skillIds, out.attachments.length, out.skillIds[0], out.text.endsWith("\n\n")];
    })(),
    (() => ["原稿", "原稿\n", "原稿\n\n"].map(text =>
      appendQuote({ ...createComposerDraft("q"), text }, "引用", 100).text))(),
    (() => {
      const custom = appendQuote(createComposerDraft("q"), "a".repeat(101), 100).text;
      const defaulted = appendQuote(createComposerDraft("q"), "a".repeat(101)).text;
      return [QUOTE_LIMIT, defaulted === custom, defaulted === `> ${"a".repeat(100)}…\n\n`];
    })(),
  ],
  pasteMin: PASTE_ATTACHMENT_MIN_CHARS,
  paste: [
    pasteCase(""),
    pasteCase("a".repeat(4999)),
    pasteCase("a".repeat(5000)),
    pasteCase("😀".repeat(2500)),
    pasteCase("😀".repeat(3000)),
    pasteCase("😀".repeat(4999)),
    pasteCase("😀".repeat(5000)),
    pasteCase("😀" + "a".repeat(4998)),
    pasteCase("😀" + "a".repeat(4999)),
    pasteCase("a😀".repeat(2499) + "a"),
    pasteCase("a😀".repeat(2500)),
  ],
  settle: [
    await submitCase(false),
    await submitCase("uncertain"),
    await submitCase("reject"),
    await submitCase("throw"),
    await submitCase(true),
    await submitCase(false, true),
    await submitCase("throw", true),
    await submitCase("throw", true, undefined),
    await submitCase("reject", true, { text: "hello", intent: "steering", id: "q1", skillIds: [], uncertain: false }),
    await submitCase("reject", true, { text: "hello", intent: "steering", id: "q2", skillIds: [], uncertain: false }),
    (() => {
      const other = draft({ id: "other", submitting: true });
      const settled = settleRejectedComposerSubmit(other, "d1", false);
      return settled === other;
    })(),
    (() => {
      const other = draft({ id: "other", submitting: true });
      const pending = { text: "hello", intent: "steering", id: "q3", skillIds: [], uncertain: false };
      const settled = settleRejectedComposerSubmit(other, "d1", true, pending);
      return settled === other;
    })(),
  ],
};
process.stdout.write(JSON.stringify(results));
"""

EXPECTED_PARSE = (
    {"sessions": {}},
    {"sessions": {}},
    {
        "home": {"text": "hi", "skillIds": ["a", "b"], "updatedAt": 5, "projectId": "p", "recallDraft": "orig"},
        "sessions": {},
    },
    [["b"], ["x"]],
    [True, ["emoji"], 200000],
    [True, True, "ok"],
    [True, True, True, True],
    [
        [True, 128, 128, "项目草稿", ["k01"]],
        [True, 128, 256, "项目草稿", ["k01"]],
        [True, 128, 192, "项目草稿", ["k01"]],
        [True, 200, 200, "项目草稿", ["k01"]],
        [True, 200, 300, "项目草稿", ["k01"]],
        [True, 200, 400, "项目草稿", ["k01"]],
        [False, -1, -1, "项目草稿", ["k01"]],
        [False, -1, -1, "项目草稿", ["k01"]],
        [False, -1, -1, "项目草稿", ["k01"]],
        [False, -1, -1, "项目草稿", ["k01"]],
        [False, -1, -1, "项目草稿", ["k01"]],
    ],
    [0, 0, 7],
    ["good"],
    [20, "s21", "s02"],
    ["a", "b"],
    [["__proto__"], "x", True, True],
    [10, "k09"],
    [[f"k{index:02d}" for index in range(10)], 10, "k09"],
    [10, "k00", "k09"],
)
EXPECTED_LOAD = (
    {"sessions": {}},
    {"sessions": {}},
    {"sessions": {}},
    {"sessions": {}},
    ["hi", 3],
)
EXPECTED_SAVE = (
    True,
    ["hi", "proj", ["a"], ["text", "skillIds", "updatedAt", "projectId"], ["s1"], "later", 1],
    [111, 999],
    [999, "p2"],
    [True, 128, 256, True, "首页草稿", ["k01"], 50, 90, True, 200, 300, True],
    [["boss-harness.ui.composerDrafts"], 0, 0],
    True,
    [True, ["s1"]],
    ["s1"],
    [20, False, True],
    [[f"k{index:02d}" for index in range(10)], 10, "k09"],
    10,
    [111, 10],
)
EXPECTED_RESTORE = (
    ["", [], [], "string"],
    ["orig", ["s"]],
    "quoted",
    ["t", True],
    [["a"], "orig", ["k"]],
    [10, "k09", 10],
    [True, 256, "首页草稿", ["k01"]],
)
EXPECTED_QUEUE_CLEAR = (
    ["", [], ["c"], False, True, 3],
    ["", 0, ["b"], 4],
    ["edited", 1, ["c"], 4],
    ["", ["x", "y"], 1],
    ["", 7, [], True],
)


def _quote_expected(body: str) -> dict:
    return {
        "body": body,
        "codePoints": len(body),
        "utf16": len(body.encode("utf-16-le")) // 2,
        "wellFormed": True,
        "version": 1,
        "endsWithBlankLine": True,
    }


EXPECTED_QUOTE = (
    _quote_expected("a" * 100),
    _quote_expected("a" * 100 + "…"),
    _quote_expected("😀" * 50),
    _quote_expected("😀" * 51),
    _quote_expected("😀" * 99),
    _quote_expected("😀" * 100),
    _quote_expected("😀" * 100 + "…"),
    _quote_expected("a😀" * 50),
    _quote_expected("a😀" * 50 + "…"),
    _quote_expected("😀"),
    _quote_expected("😀…"),
    _quote_expected("😀😀"),
    _quote_expected("😀😀…"),
    _quote_expected("😀"),
    _quote_expected("😀" * 100),
    [True, True, True, True, "", 0],
    ["原稿\n\n> 引用\n\n", "原稿", 5, True, True, 1, "s1", True],
    ["原稿\n\n> 引用\n\n"] * 3,
    [100, True, True],
)

EXPECTED_PASTE = (
    [0, 0, False],
    [4999, 4999, False],
    [5000, 5000, True],
    [2500, 5000, False],
    [3000, 6000, False],
    [4999, 9998, False],
    [5000, 10000, True],
    [4999, 5000, False],
    [5000, 5001, True],
    [4999, 7498, False],
    [5000, 7500, True],
)

EXPECTED_SETTLE = (
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["", 0, [], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, None, None],
    ["hello", 1, ["s1"], False, True, "q1"],
    ["hello", 1, ["s1"], False, True, "q2"],
    True,
    True,
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix() -> dict:
    # composerDraftStorage 无扩展名相对导入共享包；Node 的类型剥离只解析显式
    # 扩展名与真实 URL，所以复制到临时目录并改写导入，不改动仓库源文件。
    with tempfile.TemporaryDirectory() as directory:
        base = Path(directory)
        shared = (ROOT / SHARED).as_uri()
        (base / "uiStorage.ts").write_text(_read(UI_STORAGE), encoding="utf-8")
        (base / "composerDraft.ts").write_text(
            _read(COMPOSER_DRAFT).replace('from "@boss-harness/shared"', f'from "{shared}"'),
            encoding="utf-8",
        )
        target = base / "composerDraftStorage.ts"
        target.write_text(
            _read(STORAGE)
            .replace('from "@boss-harness/shared"', f'from "{shared}"')
            .replace(", type ComposerDraft } from", " } from")
            .replace('from "./composerDraft"', 'from "./composerDraft.ts"')
            .replace('from "./uiStorage"', 'from "./uiStorage.ts"'),
            encoding="utf-8",
        )
        try:
            result = subprocess.run(
                ["node", "--input-type=module", "--no-warnings", "-e", NODE_SCRIPT, str(target),
                 str(base / "composerDraft.ts")],
                cwd=ROOT, capture_output=True, text=True, check=True,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 草稿持久化试算失败，请核对 Node.js 24+ 与 composerDraftStorage.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的草稿持久化结果") from None
    if not isinstance(payload, dict):
        raise ValueError("Node 未返回草稿持久化矩阵")
    for key in ("parse", "load", "save", "restore", "quote", "paste", "settle"):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    limit = payload.get("limit")
    if not isinstance(limit, int) or isinstance(limit, bool) or limit < 1:
        raise ValueError("Node 未返回有效的 MAX_TURN_SKILLS")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"草稿持久化{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"草稿持久化{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _declared_limit(draft_source: str) -> int:
    match = re.search(r"^export const MAX_TURN_SKILLS = (\d+);$", draft_source, re.MULTILINE)
    if not match:
        raise ValueError(f"{COMPOSER_DRAFT} 缺少 MAX_TURN_SKILLS 的数字声明")
    return int(match.group(1))


def _declared_project_limit(storage_source: str) -> int:
    match = re.search(r"^const MAX_PROJECT_ID_LENGTH = (\d+);$", storage_source, re.MULTILINE)
    if not match:
        raise ValueError(f"{STORAGE} 缺少 MAX_PROJECT_ID_LENGTH 的数字声明")
    return int(match.group(1))


def _check_structure(storage: str, draft_source: str, composer: str, siblings: dict[str, str]) -> int:
    checked = _expect(STORAGE_FRAGMENTS, storage, STORAGE)
    checked += _expect(COMPOSER_FRAGMENTS, composer, COMPOSER)
    checked += _expect(QUEUE_CLEAR_FRAGMENTS, draft_source, COMPOSER_DRAFT)
    checked += _expect(QUOTE_FRAGMENTS, draft_source, COMPOSER_DRAFT)
    checked += _expect(PASTE_FRAGMENTS, draft_source, COMPOSER_DRAFT)
    checked += _expect(SETTLE_FRAGMENTS, draft_source, COMPOSER_DRAFT)
    limit = _declared_limit(draft_source)
    checked += 1
    # 反向断言：草稿存储与输入区不得再各写一个数。
    if re.search(r"\bMAX_SKILL_IDS\b", storage):
        raise ValueError(f"{STORAGE} 的技能上限必须引用 MAX_TURN_SKILLS，不得另设常量")
    if re.search(r"\.slice\(0, \d", storage):
        raise ValueError(f"{STORAGE} 的截断上限不得写成数字字面量")
    if re.search(r"(?:selectedSkillIds|current)\.length\s*>=\s*\d", composer):
        raise ValueError(f"{COMPOSER} 的技能数量必须与 MAX_TURN_SKILLS 比较")
    checked += 3
    # 反向断言：项目标识按 Unicode 码点计，与内核 Python len() 的 projectId 上限一致。
    if re.search(r"\bprojectId\.length\b", storage):
        raise ValueError(f"{STORAGE} 的项目标识上限必须按 Unicode 码点，不能按 UTF-16 码元")
    if storage.count("codePointLength(") != 5:
        raise ValueError(f"{STORAGE} 必须在正文、原稿与项目标识校验中恰好调用 5 次 codePointLength")
    checked += 2
    if "safeSlice" in draft_source:
        raise ValueError(f"{COMPOSER_DRAFT} 的引用片段不得退回 safeSlice")
    if re.search(r"\b(?:body|text)\.length\b", draft_source) or "substring(" in draft_source:
        raise ValueError(f"{COMPOSER_DRAFT} 的引用上限、截断与粘贴阈值不得按 UTF-16 码元")
    if "codePointLength(text) <= limit" in draft_source:
        raise ValueError(f"{COMPOSER_DRAFT} 的引用片段边界必须包含恰好等于上限的内容")
    checked += 3
    if re.search(r"\btext\.length\b", composer):
        raise ValueError(f"{COMPOSER} 的粘贴附件阈值不得退回 text.length")
    checked += 1
    for relative, pattern, label in SIBLING_LIMITS:
        match = re.search(pattern, siblings[relative], re.MULTILINE)
        if not match:
            raise ValueError(f"{relative} 缺少{label}的上限声明")
        if int(match.group(1)) != limit:
            raise ValueError(f"{relative} 的{label}上限 {match.group(1)} 与 MAX_TURN_SKILLS {limit} 不一致")
        checked += 1
    return checked


def _kernel_limit_checks(limit: int) -> int:
    # 内核对 skillIds 先比数量、后去重：桌面端只要多带一项，整条请求就被拒绝。
    kernel = str(ROOT / KERNEL)
    if kernel not in sys.path:
        sys.path.insert(0, kernel)
    try:
        from boss_harness.resources import SkillCatalog
        from boss_harness.session import MAX_SKILL_IDS
    except ImportError as error:
        raise ValueError(f"无法导入内核模块：{error}") from None
    checked = 0
    if MAX_SKILL_IDS != limit:
        raise ValueError(f"内核 MAX_SKILL_IDS 为 {MAX_SKILL_IDS}，与 MAX_TURN_SKILLS {limit} 不一致")
    checked += 1
    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory) / "skills"
        ids = [f"skill-{index:02d}" for index in range(limit + 1)]
        for skill_id in ids:
            (root / skill_id).mkdir(parents=True)
            (root / skill_id / "SKILL.md").write_text(
                f"---\nname: {skill_id}\ndescription: {skill_id} 的说明\n---\n正文", encoding="utf-8")
        catalog = SkillCatalog(root)
        try:
            accepted = len(catalog.load(ids[:limit])[1])
        except ValueError as error:
            raise ValueError(f"内核拒绝了 {limit} 项技能：{error}") from None
        if accepted != limit:
            raise ValueError(f"内核应载入恰好 {limit} 项技能，实际 {accepted} 项")
        checked += 1
        try:
            catalog.load(ids)
        except ValueError as error:
            if "skillIds" not in str(error):
                raise ValueError(f"内核拒绝 {limit + 1} 项技能的原因变化：{error}") from None
        else:
            raise ValueError(f"内核接受了 {limit + 1} 项技能，MAX_TURN_SKILLS {limit} 低于内核上限")
        checked += 1
    return checked


def _kernel_project_checks(limit: int) -> int:
    # 内核 thread/start.projectId 以 Python len() 限 200 个 Unicode 码点，草稿存储须同口径。
    kernel = str(ROOT / KERNEL)
    if kernel not in sys.path:
        sys.path.insert(0, kernel)
    try:
        from boss_harness.session import MAX_PROJECT_ID_CHARS, SessionStore
    except ImportError as error:
        raise ValueError(f"无法导入内核模块：{error}") from None
    checked = 0
    if MAX_PROJECT_ID_CHARS != limit:
        raise ValueError(f"内核 MAX_PROJECT_ID_CHARS 为 {MAX_PROJECT_ID_CHARS}，与 MAX_PROJECT_ID_LENGTH {limit} 不一致")
    checked += 1
    with tempfile.TemporaryDirectory() as directory:
        store = SessionStore(Path(directory) / "sessions")
        accepted = ["a" * 128, "a" * 200, "😀" * 128, "😀" * 200, "a😀" * 64, "a😀" * 100]
        for index, project_id in enumerate(accepted):
            thread = store.create(title=f"项目 {index}", projectId=project_id)
            if thread.get("projectId") != project_id:
                raise ValueError("内核创建会话时未逐字保留合法 projectId")
        listed = [item.get("projectId") for item in store.list_threads()]
        if sorted(listed, key=lambda value: value or "") != sorted(accepted):
            raise ValueError("内核会话列表未逐字返回合法 projectId")
        checked += 1
        try:
            store.create(title="超限项目", projectId="😀" * (limit + 1))
        except ValueError as error:
            if "projectId" not in str(error):
                raise ValueError(f"内核拒绝 {limit + 1} 个码点 projectId 的原因变化：{error}") from None
        else:
            raise ValueError(f"内核接受了 {limit + 1} 个码点的 projectId")
        checked += 1
    return checked


def _check_behaviors() -> int:
    payload = _node_matrix()
    checked = 0
    checked += _compare(payload["parse"], EXPECTED_PARSE, "解析")
    checked += _compare(payload["load"], EXPECTED_LOAD, "加载")
    checked += _compare(payload["save"], EXPECTED_SAVE, "保存")
    checked += _compare(payload["restore"], EXPECTED_RESTORE, "恢复")
    if not isinstance(payload.get("queueClear"), list):
        raise ValueError("Node 未返回队列命中清理用例")
    checked += _compare(payload["queueClear"], EXPECTED_QUEUE_CLEAR, "队列命中清理")
    checked += _compare(payload["quote"], EXPECTED_QUOTE, "消息引用")
    checked += _compare(payload["paste"], EXPECTED_PASTE, "粘贴转附件")
    checked += _compare(payload["settle"], EXPECTED_SETTLE, "提交结算")
    if payload.get("pasteMin") != 5000:
        raise ValueError(f"Node 导出的 PASTE_ATTACHMENT_MIN_CHARS 为 {payload.get('pasteMin')!r}，应为 5000")
    checked += 1
    limit = payload["limit"]
    declared = _declared_limit(_read(COMPOSER_DRAFT))
    if limit != declared:
        raise ValueError(f"Node 导出的 MAX_TURN_SKILLS 为 {limit}，与源码声明 {declared} 不一致")
    checked += 1
    checked += _kernel_limit_checks(limit)
    checked += _kernel_project_checks(_declared_project_limit(_read(STORAGE)))
    return checked


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_composer_drafts.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_composer_drafts.py")
    if "共 75 项结构、96 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_composer_drafts.py 检查 75 项结构、96 项行为")
    return 2


def check_composer_drafts() -> tuple[int, int]:
    siblings = {relative: _read(relative) for relative, _, _ in SIBLING_LIMITS}
    structure = _check_structure(_read(STORAGE), _read(COMPOSER_DRAFT), _read(COMPOSER), siblings)
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_composer_drafts()
    except (OSError, ValueError) as error:
        print(f"草稿持久化规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"草稿持久化规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
