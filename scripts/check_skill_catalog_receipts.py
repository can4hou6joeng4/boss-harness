#!/usr/bin/env python3
"""核对桌面技能目录回执的条目、问题清单、唯一标识与读取结果。

`skillCatalog.ts` 把 `skills/list` 条目和 `skills/read` 回执收敛成可渲染的事实：
标识、名称、描述的上限按 Unicode 码点计数，与内核 Python `len()` 一致；摘要保持原有
长度校验，字节数与上限必须是非负 / 正整数，可选截断标记必须是布尔；同目录标识必须
唯一，读取回执的标识必须与请求一致。`harnessBridge.ts` 的 `listSkills()` 同样按码点
过滤 `problems` 的 200 字符标识与 300 字符原因，避免丢弃内核按码点截断后的真实问题。
条目还要校验生效来源与覆盖关系：工作区技能可覆盖用户级与内置技能，用户级只可覆盖
内置技能，内置技能不可覆盖其他来源；桌面技能页与输入区菜单共用来源摘要，写入和
删除只对当前工作区技能开放。
这里把真实模块复制到临时目录、仅改写导入后由 Node 直接加载，逐项核对码点边界与回归
分支。
"""

from __future__ import annotations

import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
TARGET = "apps/desktop/src/renderer/src/data/skillCatalog.ts"
BRIDGE = "apps/desktop/src/renderer/src/data/harnessBridge.ts"
WORKSPACE_SKILLS = "apps/desktop/src/renderer/src/components/WorkspaceSkills.tsx"
COMPOSER = "apps/desktop/src/renderer/src/shell/Composer.tsx"
DATA_DIR = "apps/desktop/src/renderer/src/data"
PROTOCOL = "packages/protocol/src/index.ts"
SHARED = "packages/shared/src/index.ts"
DOCS = "docs/TECHNICAL_REFERENCE.md"

FRAGMENTS = (
    'import type { SkillDescriptor, SkillReadResponse, SkillSource } from "@boss-harness/protocol";',
    'import { codePointLength } from "@boss-harness/shared";',
    "const ID_LIMIT = 200;",
    "const NAME_LIMIT = 200;",
    "const DESCRIPTION_LIMIT = 2000;",
    "const DIGEST_LIMIT = 128;",
    'type SkillOverrideSource = "user" | "builtin";',
    'type SkillSourceLike = Pick<SkillDescriptor, "source" | "user" | "builtin">;',
    "function skillSourceValue(value: unknown): SkillSource | null {",
    'return value === "workspace" || value === "user" || value === "builtin" ? value : null;',
    "function skillOverridesValue(value: unknown): SkillOverrideSource[] | null {",
    "if (value === undefined) return [];",
    "if (!Array.isArray(value) || value.length > 2) return null;",
    'if (item !== "user" && item !== "builtin") return null;',
    "if (seen.has(item)) return null;",
    'if (value.length === 2 && value[0] !== "user") return null;',
    "function validSkillOverrides(source: SkillSource, overrides: SkillOverrideSource[]): boolean {",
    'if (source === "builtin") return overrides.length === 0;',
    'if (source === "user") return overrides.every(item => item === "builtin");',
    "function legacySkillSource(raw: Record<string, unknown>): SkillSource | null {",
    "if (raw.user === true && raw.builtin === true) return null;",
    'if (raw.user === true) return "user";',
    'if (raw.builtin === true) return "builtin";',
    "export function skillDescriptorOf(value: unknown): SkillDescriptor | null {",
    'if (!value || typeof value !== "object" || Array.isArray(value)) return null;',
    'if (typeof raw.id !== "string" || raw.id.length === 0 || codePointLength(raw.id) > ID_LIMIT) return null;',
    'if (typeof raw.name !== "string" || codePointLength(raw.name) > NAME_LIMIT) return null;',
    'if (typeof raw.description !== "string" || codePointLength(raw.description) > DESCRIPTION_LIMIT) return null;',
    'if (typeof raw.digest !== "string" || raw.digest.length === 0 || raw.digest.length > DIGEST_LIMIT) return null;',
    "if (!Number.isSafeInteger(raw.bytes) || (raw.bytes as number) < 0) return null;",
    'if (raw.nameTruncated !== undefined && typeof raw.nameTruncated !== "boolean") return null;',
    'if (raw.descriptionTruncated !== undefined && typeof raw.descriptionTruncated !== "boolean") return null;',
    'if (raw.user !== undefined && typeof raw.user !== "boolean") return null;',
    'if (raw.builtin !== undefined && typeof raw.builtin !== "boolean") return null;',
    "const explicitSource = raw.source === undefined ? null : skillSourceValue(raw.source);",
    "if (raw.source !== undefined && explicitSource === null) return null;",
    "const source = explicitSource ?? legacySkillSource(raw);",
    "if (source === null) return null;",
    'if ((raw.user === true && source !== "user") || (raw.builtin === true && source !== "builtin")) return null;',
    'if ((raw.user === false && source === "user") || (raw.builtin === false && source === "builtin")) return null;',
    "const overrides = skillOverridesValue(raw.overrides);",
    "if (overrides === null || !validSkillOverrides(source, overrides)) return null;",
    "id: raw.id,",
    "name: raw.name,",
    "description: raw.description,",
    "digest: raw.digest,",
    "bytes: raw.bytes as number,",
    "...(raw.nameTruncated === true ? { nameTruncated: true } : {}),",
    "...(raw.descriptionTruncated === true ? { descriptionTruncated: true } : {}),",
    "source,",
    "...(overrides.length > 0 ? { overrides } : {}),",
    '...(source === "user" ? { user: true } : {}),',
    '...(source === "builtin" ? { builtin: true } : {}),',
    "export function skillSourceOf(skill?: SkillSourceLike | null): SkillSource {",
    "const source = skillSourceValue(skill.source);",
    "if (source !== null) return source;",
    'if (skill.user === true && skill.builtin !== true) return "user";',
    'if (skill.builtin === true && skill.user !== true) return "builtin";',
    "export function skillSourceLabel(source: SkillSource): string {",
    'if (source === "user") return "用户";',
    'if (source === "builtin") return "内置";',
    'return "工作区";',
    'export function skillOverridesLabel(overrides?: readonly ("user" | "builtin")[]): string {',
    'if (overrides?.includes("user")) labels.push("用户级");',
    'if (overrides?.includes("builtin")) labels.push("内置");',
    'return labels.length > 0 ? `覆盖${labels.join("、")}` : "";',
    'export function skillSourceSummary(skill: SkillSourceLike & Pick<SkillDescriptor, "overrides">): string {',
    "const source = skillSourceOf(skill);",
    "const overrides = skillOverridesLabel(skill.overrides);",
    "return overrides ? `${skillSourceLabel(source)} · ${overrides}` : skillSourceLabel(source);",
    "export function uniqueSkillIds(items: { id: string }[]): boolean {",
    "return new Set(items.map(item => item.id)).size === items.length;",
    "export function skillReadOf(value: unknown, expectedId: string): SkillReadResponse | null {",
    "const descriptor = skillDescriptorOf(value);",
    "if (!descriptor || descriptor.id !== expectedId) return null;",
    'if (typeof raw.content !== "string") return null;',
    "if (!Number.isSafeInteger(raw.limitBytes) || (raw.limitBytes as number) <= 0) return null;",
    'const root = typeof raw.root === "string" ? raw.root : undefined;',
    "return { ...descriptor, content: raw.content, limitBytes: raw.limitBytes as number,",
    "...(root !== undefined ? { root } : {}) };",
)

BRIDGE_FRAGMENTS = (
    'import { codePointLength, formatRelativeTime, stripIpcErrorWrapper } from "@boss-harness/shared";',
    "&& codePointLength(item.id) > 0 && codePointLength(item.id) <= 200",
    "&& codePointLength(item.reason) > 0 && codePointLength(item.reason) <= 300)",
)

PROTOCOL_FRAGMENTS = (
    'export type SkillSource = "workspace" | "user" | "builtin";',
    "source?: SkillSource;",
    'overrides?: ("user" | "builtin")[];',
)

WORKSPACE_SKILLS_FRAGMENTS = (
    'import { skillReadOf, skillSourceOf, skillSourceSummary } from "../data/skillCatalog";',
    "const detailSource = detailSkill === null ? null : skillSourceOf(detailSkill);",
    "const detailOverrides = detailSkill?.overrides ?? [];",
    'const workspaceEditable = detailSource === "workspace";',
    "skillSourceSummary(skill)",
    "skillSourceSummary(detailSkill ?? selected)",
    "props.writable && shownDetail && workspaceEditable && !detailLoading",
    "props.deletable && shownDetail && workspaceEditable && !detailLoading",
    "当前工作区技能覆盖了同名的低层只读版本",
    'props.writable && shownDetail && workspaceEditable ? "保存修改后下一回合生效。" : ""',
)

COMPOSER_FRAGMENTS = (
    'import { skillSourceSummary } from "../data/skillCatalog";',
    "skillSourceSummary(skill)",
)

NODE_SCRIPT = r"""
const {
  skillDescriptorOf, uniqueSkillIds, skillReadOf,
  skillSourceOf, skillSourceLabel, skillOverridesLabel, skillSourceSummary,
} =
  await import("./skillCatalog.ts");
const base = () => ({
  id: "skill-1", name: "技能", description: "说明", digest: "d1", bytes: 100,
});
const read = over => skillReadOf({ ...base(), content: "正文", limitBytes: 4096, ...over }, "skill-1");
const withSource = (source, extra = {}) => skillDescriptorOf({ ...base(), source, ...extra });
const withOverrides = (source, overrides) => skillDescriptorOf({ ...base(), source, overrides });
const emoji = "\u{1F600}";
const mixed200 = emoji + "a".repeat(199);
const mixed201 = emoji + "a".repeat(200);
const mixedDescription2000 = emoji + "a".repeat(1999);
const mixedDescription2001 = emoji + "a".repeat(2000);
const withField = (field, value) => skillDescriptorOf({ ...base(), [field]: value });
const readField = (field, value, expectedId = field === "id" ? value : base().id) =>
  skillReadOf({ ...base(), content: "正文", limitBytes: 4096, [field]: value }, expectedId);
const overridesInput = ["user"];
const overridesParsed = withOverrides("workspace", overridesInput);
overridesInput.push("builtin");
const result = {
  descriptors: [
    skillDescriptorOf(null),
    skillDescriptorOf([]),
    skillDescriptorOf({}),
    skillDescriptorOf(base()),
    skillDescriptorOf({ ...base(), id: "" }),
    skillDescriptorOf({ ...base(), id: "s".repeat(201) }),
    skillDescriptorOf({ ...base(), name: "n".repeat(201) }),
    skillDescriptorOf({ ...base(), description: "d".repeat(2001) }),
    skillDescriptorOf({ ...base(), digest: "" }),
    skillDescriptorOf({ ...base(), digest: "d".repeat(129) }),
    skillDescriptorOf({ ...base(), bytes: -1 }),
    skillDescriptorOf({ ...base(), bytes: 1.5 }),
    skillDescriptorOf({ ...base(), bytes: "100" }),
    skillDescriptorOf({ ...base(), nameTruncated: true, descriptionTruncated: true }),
    skillDescriptorOf({ ...base(), nameTruncated: false, descriptionTruncated: false }),
    skillDescriptorOf({ ...base(), nameTruncated: "yes" }),
    skillDescriptorOf({ ...base(), descriptionTruncated: "yes" }),
    skillDescriptorOf({ ...base(), extra: "ignored" }),
    skillDescriptorOf({ ...base(), user: true }),
    skillDescriptorOf({ ...base(), user: false }),
    skillDescriptorOf({ ...base(), user: "yes" }),
    skillDescriptorOf({ ...base(), builtin: true }),
    skillDescriptorOf({ ...base(), builtin: false }),
    skillDescriptorOf({ ...base(), builtin: "yes" }),
  ],
  unique: [
    uniqueSkillIds([]),
    uniqueSkillIds([{ id: "a" }, { id: "b" }]),
    uniqueSkillIds([{ id: "a" }, { id: "a" }]),
    uniqueSkillIds([{ id: "a" }, { id: "b" }, { id: "a" }]),
  ],
  reads: [
    read({}),
    skillReadOf({ ...base(), content: "正文", limitBytes: 4096 }, "skill-2"),
    read({ content: undefined }),
    read({ content: 42 }),
    read({ limitBytes: 0 }),
    read({ limitBytes: -1 }),
    read({ limitBytes: 1.5 }),
    read({ limitBytes: undefined }),
    read({ root: ".boss-cli/skills" }),
    read({ root: undefined }),
    read({ root: 42 }),
    read({ digest: "" }),
    read({ extra: "ignored" }),
  ],
  boundaries: [
    withField("id", "i".repeat(200)),
    withField("id", "i".repeat(201)),
    withField("id", emoji.repeat(200)),
    withField("id", emoji.repeat(201)),
    withField("id", mixed200),
    withField("id", mixed201),
    withField("name", "n".repeat(200)),
    withField("name", "n".repeat(201)),
    withField("name", emoji.repeat(200)),
    withField("name", emoji.repeat(201)),
    withField("name", mixed200),
    withField("name", mixed201),
    withField("description", "d".repeat(2000)),
    withField("description", "d".repeat(2001)),
    withField("description", emoji.repeat(2000)),
    withField("description", emoji.repeat(2001)),
    withField("description", mixedDescription2000),
    withField("description", mixedDescription2001),
    withField("digest", "d".repeat(128)),
    withField("digest", "d".repeat(129)),
    withField("digest", emoji.repeat(65)),
  ],
  readBoundaries: [
    readField("name", emoji.repeat(200)),
    readField("name", emoji.repeat(201)),
    readField("name", mixed200),
    readField("name", mixed201),
    readField("name", "n".repeat(201)),
    readField("description", emoji.repeat(2000)),
    readField("description", emoji.repeat(2001)),
    readField("id", emoji.repeat(200)),
    readField("id", emoji.repeat(201)),
    skillReadOf({ ...base(), id: emoji.repeat(200), content: "正文", limitBytes: 4096 }, "skill-1"),
  ],
  sources: [
    withSource("workspace"),
    withSource("user"),
    withSource("builtin"),
    skillDescriptorOf({ ...base(), user: true, builtin: false }),
    skillDescriptorOf({ ...base(), user: false, builtin: true }),
    skillDescriptorOf({ ...base(), user: true, builtin: true }),
    skillDescriptorOf({ ...base(), source: null }),
    skillDescriptorOf({ ...base(), source: "other" }),
    withSource("workspace", { user: true }),
    withSource("workspace", { builtin: true }),
    withSource("user", { user: true }),
    withSource("user", { builtin: true }),
    withSource("user", { user: false }),
    withSource("user", { builtin: false }),
    withSource("builtin", { builtin: true }),
    withSource("builtin", { user: true }),
    withSource("builtin", { builtin: false }),
    withSource("builtin", { user: false }),
    withSource("workspace", { user: false, builtin: false }),
    withSource("user", { user: true, builtin: false }),
    withSource("builtin", { builtin: true, user: false }),
  ],
  overrides: [
    withOverrides("workspace", ["user"]),
    withOverrides("workspace", ["builtin"]),
    withOverrides("workspace", ["user", "builtin"]),
    withOverrides("workspace", []),
    withOverrides("user", []),
    withOverrides("user", ["builtin"]),
    withOverrides("user", ["user"]),
    withOverrides("user", ["user", "builtin"]),
    withOverrides("builtin", []),
    withOverrides("builtin", ["user"]),
    withOverrides("builtin", ["builtin"]),
    withOverrides("builtin", ["user", "builtin"]),
    withOverrides("workspace", null),
    withOverrides("workspace", "user"),
    withOverrides("workspace", ["user", "builtin", "user"]),
    withOverrides("workspace", ["workspace"]),
    withOverrides("workspace", [1]),
    withOverrides("workspace", ["user", "user"]),
    withOverrides("workspace", ["builtin", "builtin"]),
    withOverrides("workspace", ["builtin", "user"]),
    skillDescriptorOf({ ...base(), user: true, overrides: ["builtin"] }),
    overridesParsed?.overrides,
  ],
  sourcesOf: [
    skillSourceOf(),
    skillSourceOf(null),
    skillSourceOf({}),
    skillSourceOf({ source: "workspace" }),
    skillSourceOf({ source: "user" }),
    skillSourceOf({ source: "builtin" }),
    skillSourceOf({ user: true }),
    skillSourceOf({ user: true, builtin: false }),
    skillSourceOf({ builtin: true }),
    skillSourceOf({ builtin: true, user: false }),
    skillSourceOf({ user: true, builtin: true }),
  ],
  labels: [
    skillSourceLabel("workspace"),
    skillSourceLabel("user"),
    skillSourceLabel("builtin"),
    skillOverridesLabel(),
    skillOverridesLabel([]),
    skillOverridesLabel(["user"]),
    skillOverridesLabel(["builtin"]),
    skillOverridesLabel(["user", "builtin"]),
    skillOverridesLabel(["builtin", "user"]),
  ],
  summaries: [
    skillSourceSummary({ source: "workspace" }),
    skillSourceSummary({ source: "workspace", overrides: ["user"] }),
    skillSourceSummary({ source: "workspace", overrides: ["builtin"] }),
    skillSourceSummary({ source: "workspace", overrides: ["user", "builtin"] }),
    skillSourceSummary({ source: "user" }),
    skillSourceSummary({ source: "user", overrides: ["builtin"] }),
    skillSourceSummary({ source: "builtin" }),
    skillSourceSummary({}),
    skillSourceSummary({ user: true }),
    skillSourceSummary({ builtin: true }),
  ],
};
process.stdout.write(JSON.stringify(result));
"""

PROBLEM_NODE_SCRIPT = r"""
let response = null;
globalThis.window = {
  boss: {
    request: async (method) => {
      if (method !== "skills/list") throw new Error(`unexpected method ${method}`);
      return response;
    },
    status: async () => ({ running: true, repoRoot: "" }),
    reconnect: async () => ({ running: true, repoRoot: "" }),
    onNotification: () => () => {},
  },
};
const { listSkills } = await import("./harnessBridge.ts");
const call = async (payload) => { response = payload; return listSkills(); };
const skill = () => ({ id: "skill-1", name: "技能", description: "说明", digest: "d1", bytes: 100 });
const problem = (id, reason) => ({ id, reason });
const emoji = "\u{1F600}";
const emoji200 = emoji.repeat(200);
const emoji201 = emoji.repeat(201);
const mixed200 = emoji + "a".repeat(199);
const mixed201 = emoji + "a".repeat(200);
const mixedReason300 = emoji + "r".repeat(299);
const mixedReason301 = emoji + "r".repeat(300);
const results = [];
{
  const r = await call({ skills: [] });
  results.push([r.problems.length, r.root, r.userRoot, r.skillsTruncated, r.problemsTruncated, r.candidatesTruncated]);
}
{
  const nonArray = await call({ skills: [], problems: "bad" });
  const noisy = await call({ skills: [], problems: [
    null, 42, {}, problem("", "missing"), problem("blank-id", ""),
    { id: 7, reason: "missing" }, { id: "typed", reason: 7 },
    problem("ok", "缺少 SKILL.md"),
  ]});
  results.push([nonArray.problems.length, noisy.problems]);
}
{
  const r = await call({ skills: [], problems: [
    problem("a".repeat(200), "r".repeat(300)),
    problem("a".repeat(201), "ok"),
    problem("ok", "r".repeat(301)),
  ]});
  results.push(r.problems.map(p => [p.id.length, p.reason.length]));
}
{
  const r = await call({ skills: [], problems: [
    problem(emoji200, "ok"),
    problem(emoji201, "ok"),
  ]});
  results.push([r.problems.length, r.problems[0]?.id === emoji200]);
}
{
  const r = await call({ skills: [], problems: [
    problem(mixed200, "ok"),
    problem(mixed201, "ok"),
  ]});
  results.push([r.problems.length, r.problems[0]?.id === mixed200]);
}
{
  const r = await call({ skills: [], problems: [
    problem("ok", emoji.repeat(300)),
    problem("bad", emoji.repeat(301)),
  ]});
  results.push([r.problems.length, r.problems[0]?.reason === emoji.repeat(300)]);
}
{
  const r = await call({ skills: [], problems: [
    problem("ok", mixedReason300),
    problem("bad", mixedReason301),
  ]});
  results.push([r.problems.length, r.problems[0]?.reason === mixedReason300]);
}
{
  const on = await call({ skills: [], problems: [], skillsTruncated: true, problemsTruncated: true, candidatesTruncated: true });
  const off = await call({ skills: [], problems: [], skillsTruncated: "yes", problemsTruncated: 1, candidatesTruncated: 0 });
  results.push([
    [on.skillsTruncated, on.problemsTruncated, on.candidatesTruncated],
    [off.skillsTruncated, off.problemsTruncated, off.candidatesTruncated],
  ]);
}
{
  const name = emoji + "n".repeat(199);
  const description = emoji + "d".repeat(1999);
  const r = await call({ skills: [{ ...skill(), name, description }] });
  results.push([r.skills.length, [...r.skills[0].name].length, [...r.skills[0].description].length,
    r.skills[0].name === name, r.skills[0].description === description]);
}
process.stdout.write(JSON.stringify(results));
"""

BASE = {"id": "skill-1", "name": "技能", "description": "说明", "digest": "d1", "bytes": 100}
WORKSPACE = {**BASE, "source": "workspace"}
TRUNCATED = {**WORKSPACE, "nameTruncated": True, "descriptionTruncated": True}
UNTRUNCATED = WORKSPACE
USER = {**BASE, "source": "user", "user": True}
BUILTIN = {**BASE, "source": "builtin", "builtin": True}
EXPECTED_DESCRIPTORS = (
    None, None, None,
    WORKSPACE, None, None, None, None, None, None, None, None, None,
    TRUNCATED, UNTRUNCATED, None, None, WORKSPACE,
    USER, UNTRUNCATED, None,
    BUILTIN, UNTRUNCATED, None,
)
EXPECTED_UNIQUE = (True, True, False, False)
READ_BASE = {**WORKSPACE, "content": "正文", "limitBytes": 4096}
EXPECTED_READS = (
    READ_BASE,
    None, None, None, None, None, None, None,
    {**READ_BASE, "root": ".boss-cli/skills"},
    READ_BASE, READ_BASE, None, READ_BASE,
)
EMOJI = "😀"
MIXED_200 = EMOJI + "a" * 199
MIXED_201 = EMOJI + "a" * 200
MIXED_DESCRIPTION_2000 = EMOJI + "a" * 1999
MIXED_DESCRIPTION_2001 = EMOJI + "a" * 2000
EXPECTED_BOUNDARIES = (
    {**WORKSPACE, "id": "i" * 200},
    None,
    {**WORKSPACE, "id": EMOJI * 200},
    None,
    {**WORKSPACE, "id": MIXED_200},
    None,
    {**WORKSPACE, "name": "n" * 200},
    None,
    {**WORKSPACE, "name": EMOJI * 200},
    None,
    {**WORKSPACE, "name": MIXED_200},
    None,
    {**WORKSPACE, "description": "d" * 2000},
    None,
    {**WORKSPACE, "description": EMOJI * 2000},
    None,
    {**WORKSPACE, "description": MIXED_DESCRIPTION_2000},
    None,
    {**WORKSPACE, "digest": "d" * 128},
    None,
    None,
)
EXPECTED_READ_BOUNDARIES = (
    {**READ_BASE, "name": EMOJI * 200},
    None,
    {**READ_BASE, "name": MIXED_200},
    None,
    None,
    {**READ_BASE, "description": EMOJI * 2000},
    None,
    {**READ_BASE, "id": EMOJI * 200},
    None,
    None,
)
EXPECTED_SOURCES = (
    WORKSPACE,
    USER,
    BUILTIN,
    USER,
    BUILTIN,
    None,
    None,
    None,
    None,
    None,
    USER,
    None,
    None,
    USER,
    BUILTIN,
    None,
    None,
    BUILTIN,
    WORKSPACE,
    USER,
    BUILTIN,
)
EXPECTED_OVERRIDES = (
    {**WORKSPACE, "overrides": ["user"]},
    {**WORKSPACE, "overrides": ["builtin"]},
    {**WORKSPACE, "overrides": ["user", "builtin"]},
    WORKSPACE,
    USER,
    {**USER, "overrides": ["builtin"]},
    None,
    None,
    BUILTIN,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    None,
    {**USER, "overrides": ["builtin"]},
    ["user"],
)
EXPECTED_SOURCES_OF = (
    "workspace", "workspace", "workspace", "workspace", "user", "builtin",
    "user", "user", "builtin", "builtin", "workspace",
)
EXPECTED_LABELS = (
    "工作区", "用户", "内置",
    "", "", "覆盖用户级", "覆盖内置", "覆盖用户级、内置", "覆盖用户级、内置",
)
EXPECTED_SUMMARIES = (
    "工作区",
    "工作区 · 覆盖用户级",
    "工作区 · 覆盖内置",
    "工作区 · 覆盖用户级、内置",
    "用户",
    "用户 · 覆盖内置",
    "内置",
    "工作区",
    "用户",
    "内置",
)
EXPECTED_PROBLEM_CASES = (
    [0, None, None, False, False, False],
    [0, [{"id": "ok", "reason": "缺少 SKILL.md"}]],
    [[200, 300]],
    [1, True],
    [1, True],
    [1, True],
    [1, True],
    [[True, True, True], [False, False, False]],
    [1, 200, 2000, True, True],
)


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect(fragments: tuple[str, ...], text: str, label: str) -> int:
    missing = [fragment for fragment in fragments if fragment not in text]
    if missing:
        raise ValueError(f"{label} 缺少：" + "、".join(missing))
    return len(fragments)


def _node_matrix() -> dict:
    target = _read(TARGET)
    shared_import = 'from "@boss-harness/shared"'
    if shared_import not in target:
        raise ValueError(f"{TARGET} 缺少共享工具导入：{shared_import}")
    target = target.replace(shared_import, 'from "./shared.ts"')
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "shared.ts").write_text(_read(SHARED), encoding="utf-8")
        (folder / "skillCatalog.ts").write_text(target, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 技能目录试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 技能目录试算失败，请核对 Node.js 24+ 与 skillCatalog.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的技能目录结果") from None
    for key in (
        "descriptors", "unique", "reads", "boundaries", "readBoundaries",
        "sources", "overrides", "sourcesOf", "labels", "summaries",
    ):
        if not isinstance(payload.get(key), list):
            raise ValueError(f"Node 未返回 {key} 列表")
    return payload


def _compare(actual: list, expected: tuple, label: str) -> int:
    if len(actual) != len(expected):
        raise ValueError(f"技能目录{label}用例数量变化：期望 {len(expected)}，实际 {len(actual)}")
    for index, (got, want) in enumerate(zip(actual, expected)):
        if got != want:
            raise ValueError(f"技能目录{label}第 {index + 1} 个用例不符：期望 {want!r}，实际 {got!r}")
    return len(expected)


def _problem_matrix() -> list:
    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        protocol_uri = (ROOT / PROTOCOL).as_uri()
        shared_uri = (ROOT / SHARED).as_uri()
        for path in (ROOT / DATA_DIR).glob("*.ts"):
            text = path.read_text(encoding="utf-8")
            text = re.sub(r'"\./([A-Za-z0-9_]+)"', r'"./\1.ts"', text)
            text = text.replace('"@boss-harness/protocol"', json.dumps(protocol_uri))
            text = text.replace('"@boss-harness/shared"', json.dumps(shared_uri))
            (folder / path.name).write_text(text, encoding="utf-8")
        harness = folder / "harness.ts"
        harness.write_text(PROBLEM_NODE_SCRIPT, encoding="utf-8")
        try:
            result = subprocess.run(
                ["node", "--no-warnings", str(harness)],
                cwd=folder, capture_output=True, text=True, check=True, timeout=60,
            )
        except FileNotFoundError:
            raise ValueError("无法运行 node，请安装 Node.js 24+") from None
        except subprocess.TimeoutExpired:
            raise ValueError("Node 技能问题清单试算超时") from None
        except (OSError, subprocess.CalledProcessError) as error:
            detail = getattr(getattr(error, "stderr", None), "strip", lambda: "")()
            raise ValueError(
                "Node 技能问题清单试算失败，请核对 Node.js 24+ 与 harnessBridge.ts"
                + (f"：{detail[:200]}" if detail else "")
            ) from None
    try:
        payload = json.loads(result.stdout)
    except ValueError:
        raise ValueError("Node 未返回有效的技能问题清单结果") from None
    if not isinstance(payload, list):
        raise ValueError("Node 未返回技能问题清单矩阵")
    return payload


def _check_behaviors() -> int:
    payload = _node_matrix()
    checked = 0
    checked += _compare(payload["descriptors"], EXPECTED_DESCRIPTORS, "条目")
    checked += _compare(payload["unique"], EXPECTED_UNIQUE, "唯一标识")
    checked += _compare(payload["reads"], EXPECTED_READS, "读取回执")
    checked += _compare(payload["boundaries"], EXPECTED_BOUNDARIES, "码点边界")
    checked += _compare(payload["readBoundaries"], EXPECTED_READ_BOUNDARIES, "读取码点边界")
    checked += _compare(payload["sources"], EXPECTED_SOURCES, "来源标记")
    checked += _compare(payload["overrides"], EXPECTED_OVERRIDES, "覆盖来源")
    checked += _compare(payload["sourcesOf"], EXPECTED_SOURCES_OF, "来源推断")
    checked += _compare(payload["labels"], EXPECTED_LABELS, "来源标签")
    checked += _compare(payload["summaries"], EXPECTED_SUMMARIES, "来源摘要")
    checked += _compare(_problem_matrix(), EXPECTED_PROBLEM_CASES, "问题清单")
    return checked


def _check_structure() -> int:
    target = _read(TARGET)
    checked = _expect(FRAGMENTS, target, TARGET)
    for fragment in (
        "raw.id.length >", "raw.name.length", "raw.description.length",
        "codePointLength(raw.digest)",
    ):
        if fragment in target:
            raise ValueError(f"{TARGET} 仍按 UTF-16 校验上限或误用码点校验摘要：{fragment}")
        checked += 1
    if target.count("codePointLength(") != 3:
        raise ValueError(f"{TARGET} 必须只对 id、name 与 description 各调用一次 codePointLength")
    checked += 1
    for fragment in (
        "...(raw.user === true ? { user: true } : {})",
        "...(raw.builtin === true ? { builtin: true } : {})",
    ):
        if fragment in target:
            raise ValueError(f"{TARGET} 仍直接输出未经来源规范化的旧兼容标记：{fragment}")
        checked += 1
    bridge = _read(BRIDGE)
    checked += _expect(BRIDGE_FRAGMENTS, bridge, BRIDGE)
    for fragment in ("item.id.length", "item.reason.length"):
        if fragment in bridge:
            raise ValueError(f"{BRIDGE} 仍按 UTF-16 校验问题清单上限：{fragment}")
        checked += 1
    if bridge.count("codePointLength(item.id)") != 2 or bridge.count("codePointLength(item.reason)") != 2:
        raise ValueError(f"{BRIDGE} 必须对问题 id 与 reason 各按上下界调用两次 codePointLength")
    checked += 1
    checked += _expect(PROTOCOL_FRAGMENTS, _read(PROTOCOL), PROTOCOL)
    workspace_skills = _read(WORKSPACE_SKILLS)
    checked += _expect(WORKSPACE_SKILLS_FRAGMENTS, workspace_skills, WORKSPACE_SKILLS)
    for fragment in (
        "!shownDetail.builtin && !shownDetail.user",
        "(shownDetail ?? selected).user",
        "(shownDetail ?? selected).builtin",
        'skill.user ? " · 用户"',
    ):
        if fragment in workspace_skills:
            raise ValueError(f"{WORKSPACE_SKILLS} 仍按旧来源标记展示或判断可写性：{fragment}")
        checked += 1
    composer = _read(COMPOSER)
    checked += _expect(COMPOSER_FRAGMENTS, composer, COMPOSER)
    for fragment in ('skill.user ? " · 用户"', 'skill.builtin ? " · 内置"'):
        if fragment in composer:
            raise ValueError(f"{COMPOSER} 仍按旧来源标记拼接技能菜单：{fragment}")
        checked += 1
    return checked


def _check_documentation() -> int:
    docs = _read(DOCS)
    if "`check_skill_catalog_receipts.py`" not in docs:
        raise ValueError(f"{DOCS} 缺少 check_skill_catalog_receipts.py")
    if "共 114 项结构、154 项行为" not in docs:
        raise ValueError(f"{DOCS} 需说明 check_skill_catalog_receipts.py 检查 114 项结构、154 项行为")
    return 2


def check_skill_catalog_receipts() -> tuple[int, int]:
    structure = _check_structure()
    behavior = _check_behaviors()
    _check_documentation()
    return structure, behavior


def main() -> int:
    try:
        structure, behavior = check_skill_catalog_receipts()
    except (OSError, ValueError) as error:
        print(f"技能目录规则核对失败，{error}", file=sys.stderr)
        return 2
    print(f"技能目录规则一致：{structure} 项结构、{behavior} 项行为")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
