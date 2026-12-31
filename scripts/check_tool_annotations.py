#!/usr/bin/env python3
"""核对工具描述的 MCP 注解、确定性顺序与权限边界。

检查 14 个招聘工具与 `read_session_tool_result` 内核工具都带 `title` 与完整
`annotations`；全量、只读与模型组合投影保持固定顺序快照；缺省或伪造注解不改变
允许清单、只读投影、审批集合或描述中的权限字段。同时静态固定桌面仅把注解作为
展示提示，旧客户端协议字段保持可选。不访问网络、模型或招聘平台。
"""

from __future__ import annotations

from pathlib import Path
import sys
from types import MappingProxyType

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "harness/src"))

from boss_harness.model_tools import (  # noqa: E402
    MODEL_RESULT_READ_SPEC,
    MODEL_RESULT_READ_TOOL,
    model_tool_specs,
)
from boss_harness.models.types import ToolSpec  # noqa: E402
from boss_harness.tool_bundle import ANNOTATION_KEYS, ToolDefinition, ToolRegistry  # noqa: E402
from boss_harness.toolkit import ToolResult  # noqa: E402
from boss_harness.tools.boss_cli import TOOLS  # noqa: E402
from boss_harness.tools.bundle import create_boss_bundle  # noqa: E402

TOOL_BUNDLE = "harness/src/boss_harness/tool_bundle.py"
BOSS_CLI = "harness/src/boss_harness/tools/boss_cli.py"
MODEL_TOOLS = "harness/src/boss_harness/model_tools.py"
AGENT = "harness/src/boss_harness/agent.py"
PROTOCOL = "packages/protocol/src/index.ts"
TOOL_CATALOG = "apps/desktop/src/renderer/src/data/toolCatalog.ts"
CONNECTED = "apps/desktop/src/renderer/src/components/ConnectedToolsSection.tsx"
COCKPIT = "apps/desktop/src/renderer/src/components/CockpitModal.tsx"
CONVERSATION = "apps/desktop/src/renderer/src/shell/ConversationArea.tsx"
APP_SHELL = "apps/desktop/src/renderer/src/shell/AppShell.tsx"

EXPECTED_FULL = (
    ("boss_search", "搜索职位", (True, False, True, True), False),
    ("boss_detail", "查看职位详情", (True, False, True, True), False),
    ("boss_recommend", "获取职位推荐", (True, False, True, True), False),
    ("boss_chat", "读取沟通概览", (True, False, True, True), False),
    ("boss_status", "检查登录状态", (True, False, True, False), False),
    ("boss_stats", "查看投递统计", (True, False, True, False), False),
    ("boss_hr_jobs", "查看已发布职位", (True, False, True, True), False),
    ("boss_hr_jobs_detail", "查看职位完整详情", (True, False, True, True), False),
    ("boss_hr_recommendations", "查看推荐候选人", (True, False, True, True), False),
    ("boss_hr_candidates", "搜索候选人", (True, False, True, True), False),
    ("boss_hr_chat", "查看候选人沟通", (True, False, True, True), False),
    ("boss_hr_resume", "查看在线简历", (False, True, False, True), True),
    ("boss_hr_greet", "发起首次打招呼", (False, True, False, True), True),
    ("boss_list_tools", "查看工具目录", (True, False, True, False), False),
)
EXPECTED_READ_ONLY = tuple(name for name, _title, _hints, approval in EXPECTED_FULL if not approval)
EXPECTED_FULL_NAMES = tuple(row[0] for row in EXPECTED_FULL)
KERNEL_HINTS = (True, False, True, False)
EXPECTED_KEYS = {
    "name", "description", "inputSchema", "maxModelResultBytes", "readOnly",
    "requiresApproval", "executionMode", "title", "annotations",
}
DEFAULT_ANNOTATIONS = {
    "readOnlyHint": False, "destructiveHint": True,
    "idempotentHint": False, "openWorldHint": True,
}

FRAGMENTS = {
    TOOL_BUNDLE: (
        '#: MCP Tool annotations 的四个提示位；仅用于展示，绝不参与权限或审批判定。',
        'ANNOTATION_KEYS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")',
        'frozenset(tool.name for tool in definitions if tool.requires_approval)',
        'if not read_only or not tool.requires_approval',
        '"readOnly": not tool.requires_approval, "requiresApproval": tool.requires_approval,',
        '"title": tool.title, "annotations": dict(tool.annotations)}',
        'for tool in self.definitions if tool.name in allowed]',
        'title=self.title, annotations=dict(self.annotations))',
    ),
    BOSS_CLI: (
        '"title": "搜索职位",',
        '"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": True,',
        '"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True,',
    ),
    MODEL_TOOLS: (
        'title="读取会话工具结果",',
        '"readOnlyHint": True, "destructiveHint": False, "idempotentHint": True, "openWorldHint": False,',
        "return (*tools, MODEL_RESULT_READ_SPEC)",
    ),
    AGENT: (
        "if invalid is None and not self.cancelled() and name in self.approval_required:",
    ),
    PROTOCOL: (
        "export interface ToolAnnotations {",
        "readOnlyHint: boolean;",
        "destructiveHint: boolean;",
        "idempotentHint: boolean;",
        "openWorldHint: boolean;",
        "title?: string;",
        "annotations?: ToolAnnotations;",
    ),
    TOOL_CATALOG: (
        "仅根据注解生成展示提示；不参与权限或审批判定。",
        "export function toolAnnotationHints(annotations?: ToolAnnotations): string[] {",
        'if (!annotations.readOnlyHint) hints.push("写操作");',
        'if (!annotations.readOnlyHint && annotations.destructiveHint) hints.push("破坏性");',
        'if (!annotations.idempotentHint) hints.push("非幂等");',
        'if (annotations.openWorldHint) hints.push("外部");',
        "readOnly: raw.readOnly, requiresApproval: raw.requiresApproval,",
    ),
    CONNECTED: (
        "const annotationHints = toolAnnotationHints(tool.annotations);",
        "{tool.title && tool.title !== tool.name &&",
        "annotationHints.map(hint =>",
    ),
    COCKPIT: (
        'import { toolAnnotationHints } from "../data/toolCatalog";',
        "{toolAnnotationHints(tool.annotations).map(hint =>",
        "tool.title !== tool.name ? `${tool.name} · ${tool.title}` : tool.name",
    ),
    CONVERSATION: (
        'import { toolAnnotationHints, type ToolSummary } from "../data/toolCatalog";',
        "const approvalTool = item.approval ? tools.find(tool => tool.name === item.approval?.toolName) : undefined;",
        "const approvalHints = toolAnnotationHints(approvalTool?.annotations);",
        "approvalHints.length > 0 ? `（提示：${approvalHints.join(\" · \")}）` : \"\"",
    ),
    APP_SHELL: (
        "tools={tools}",
    ),
}


def _read(relative: str) -> str:
    return (ROOT / relative).read_text(encoding="utf-8")


def _expect_value(actual: object, expected: object, label: str) -> int:
    if actual != expected:
        raise ValueError(f"{label}：期望 {expected!r}，实际 {actual!r}")
    return 1


def _dict_hints(values: dict[str, bool]) -> tuple[bool, bool, bool, bool]:
    return tuple(values[key] for key in ANNOTATION_KEYS)  # type: ignore[return-value]


def _expect_annotations(values: object, expected: tuple[bool, bool, bool, bool], label: str) -> int:
    if not isinstance(values, dict) or set(values) != set(ANNOTATION_KEYS):
        raise ValueError(f"{label}：注解必须恰含四个键，实际 {values!r}")
    if any(type(values[key]) is not bool for key in ANNOTATION_KEYS):
        raise ValueError(f"{label}：注解值必须全为布尔，实际 {values!r}")
    if _dict_hints(values) != expected:
        raise ValueError(f"{label}：注解期望 {expected!r}，实际 {values!r}")
    return 1


def _behavior_checks() -> int:
    checked = 0
    bundle = create_boss_bundle()
    registry = ToolRegistry(bundle.tools)

    # 14 个招聘工具：元数据覆盖与固定顺序快照。
    checked += _expect_value([spec["name"] for spec in TOOLS], list(EXPECTED_FULL_NAMES), "TOOLS 顺序")
    checked += _expect_value([tool.name for tool in bundle.tools], list(EXPECTED_FULL_NAMES), "bundle 顺序")
    for spec, (name, title, hints, approval) in zip(TOOLS, EXPECTED_FULL):
        checked += _expect_value(spec["name"], name, f"{name} 名称")
        checked += _expect_value(spec["title"], title, f"{name} 标题")
        checked += _expect_annotations(spec["annotations"], hints, f"{name} 注解")
        checked += _expect_value(spec["requires_approval"], approval, f"{name} 审批标记")
    full = registry.describe()
    checked += _expect_value([item["name"] for item in full], list(EXPECTED_FULL_NAMES), "全量投影顺序")
    for item, (name, title, hints, approval) in zip(full, EXPECTED_FULL):
        checked += _expect_value(set(item), EXPECTED_KEYS, f"{name} 描述键集合")
        checked += _expect_value(item["title"], title, f"{name} 描述标题")
        checked += _expect_annotations(item["annotations"], hints, f"{name} 描述注解")
        checked += _expect_value(item["readOnly"], not approval, f"{name} 描述 readOnly")
        checked += _expect_value(item["requiresApproval"], approval, f"{name} 描述 requiresApproval")
    # 描述里的注解是独立副本，外部修改不能污染后续投影。
    full[0]["annotations"]["readOnlyHint"] = False
    checked += _expect_value(registry.describe()[0]["annotations"]["readOnlyHint"], True, "描述注解不可污染")
    full_specs = registry.specs()
    checked += _expect_value([spec.name for spec in full_specs], list(EXPECTED_FULL_NAMES), "全量 spec 顺序")
    for spec, (name, title, hints, _approval) in zip(full_specs, EXPECTED_FULL):
        checked += _expect_value(spec.title, title, f"{name} spec 标题")
        checked += _expect_annotations(dict(spec.annotations or {}), hints, f"{name} spec 注解")

    # 只读投影：固定 12 项且保持原顺序。
    read_only = registry.describe(read_only=True)
    checked += _expect_value([item["name"] for item in read_only], list(EXPECTED_READ_ONLY), "只读投影顺序")
    checked += _expect_value([spec.name for spec in registry.specs(read_only=True)],
                             list(EXPECTED_READ_ONLY), "只读 spec 顺序")
    checked += _expect_value(set(registry.allowed_names(read_only=True)), set(EXPECTED_READ_ONLY), "只读允许清单")
    checked += _expect_value(registry.approval_required, frozenset({"boss_hr_resume", "boss_hr_greet"}),
                             "审批集合")
    for item in read_only:
        checked += _expect_value(item["requiresApproval"], False, f"{item['name']} 只读投影审批")
        checked += _expect_value(item["readOnly"], True, f"{item['name']} 只读投影标记")

    # 模型可见投影：全量 14+1、只读 12+1，内核工具固定在末尾。
    model_full = model_tool_specs(full_specs)
    checked += _expect_value([spec.name for spec in model_full],
                             [*EXPECTED_FULL_NAMES, MODEL_RESULT_READ_TOOL], "模型全量顺序")
    model_read = model_tool_specs(registry.specs(read_only=True))
    checked += _expect_value([spec.name for spec in model_read],
                             [*EXPECTED_READ_ONLY, MODEL_RESULT_READ_TOOL], "模型只读顺序")
    kernel = model_full[-1]
    checked += _expect_value(kernel.name, MODEL_RESULT_READ_TOOL, "内核工具名")
    checked += _expect_value(kernel.title, "读取会话工具结果", "内核工具标题")
    checked += _expect_annotations(dict(kernel.annotations or {}), KERNEL_HINTS, "内核工具注解")
    checked += _expect_value(kernel == MODEL_RESULT_READ_SPEC, True, "内核工具快照一致")
    # 全量 15 个工具的描述都带完整注解。
    for spec in model_full:
        checked += _expect_annotations(dict(spec.annotations or {}), _expected_hints(spec.name),
                                       f"{spec.name} 模型投影注解")
    checked += _expect_value(len(model_full), 15, "模型全量覆盖 15 个工具")

    # 旧调用方兼容：缺省 title/annotations 回退，旧描述字段与投影仍可用。
    def handler(_bridge, _arguments):
        return ToolResult(ok=True, command="probe")

    legacy = ToolDefinition(name="legacy", description="旧调用方工具", input_schema={"type": "object"},
                            handler=handler, requires_approval=False)
    checked += _expect_value(legacy.title, "legacy", "缺省标题回退名称")
    checked += _expect_annotations(dict(legacy.annotations), (False, True, False, True), "缺省注解")
    legacy_registry = ToolRegistry((legacy,))
    legacy_item = legacy_registry.describe()[0]
    checked += _expect_value(set(legacy_item), EXPECTED_KEYS, "旧定义描述键集合")
    checked += _expect_value(legacy_item["title"], "legacy", "旧定义描述标题")
    checked += _expect_annotations(legacy_item["annotations"], (False, True, False, True), "旧定义描述注解")
    checked += _expect_value(legacy_item["readOnly"], True, "旧定义保留只读字段")
    checked += _expect_value(legacy_registry.specs()[0].title, "legacy", "旧定义 spec 标题")
    old_spec = ToolSpec(name="old", description="旧模型工具", input_schema={"type": "object"})
    checked += _expect_value((old_spec.title, old_spec.annotations), ("", None), "旧 ToolSpec 缺省")
    # 旧客户端只读旧七键仍能拿到相同值。
    for old_key in ("name", "description", "inputSchema", "maxModelResultBytes",
                    "readOnly", "requiresApproval", "executionMode"):
        checked += _expect_value(old_key in full[0], True, f"保留旧字段 {old_key}")

    # 权限边界：伪造注解不能改变审批集合、允许清单、只读投影或描述权限字段。
    forged_write = ToolDefinition(
        name="forged-write", description="伪造只读注解的审批工具", input_schema={"type": "object"},
        handler=handler, requires_approval=True,
        annotations={"readOnlyHint": True, "destructiveHint": False,
                     "idempotentHint": True, "openWorldHint": False},
    )
    forged_read = ToolDefinition(
        name="forged-read", description="伪造写操作注解的只读工具", input_schema={"type": "object"},
        handler=handler, requires_approval=False,
        annotations={"readOnlyHint": False, "destructiveHint": True,
                     "idempotentHint": False, "openWorldHint": True},
    )
    forged_missing = ToolDefinition(
        name="legacy-write", description="缺省注解的审批工具", input_schema={"type": "object"},
        handler=handler, requires_approval=True,
    )
    forged_registry = ToolRegistry((forged_write, forged_read, forged_missing))
    checked += _expect_value(forged_registry.approval_required,
                             frozenset({"forged-write", "legacy-write"}), "伪造/缺省注解审批集合")
    checked += _expect_value(forged_registry.allowed_names(),
                             frozenset({"forged-write", "forged-read", "legacy-write"}), "全量允许清单")
    checked += _expect_value(forged_registry.allowed_names(read_only=True),
                             frozenset({"forged-read"}), "伪造/缺省注解只读允许清单")
    checked += _expect_value([item["name"] for item in forged_registry.describe(read_only=True)],
                             ["forged-read"], "伪造/缺省注解只读投影")
    checked += _expect_value([spec.name for spec in forged_registry.specs(read_only=True)],
                             ["forged-read"], "伪造/缺省注解只读 spec")
    described = {item["name"]: item for item in forged_registry.describe()}
    checked += _expect_value(described["forged-write"]["requiresApproval"], True, "伪造只读仍审批")
    checked += _expect_value(described["forged-write"]["readOnly"], False, "伪造只读不改变只读字段")
    checked += _expect_value(described["forged-read"]["requiresApproval"], False, "伪造写仍非审批")
    checked += _expect_value(described["forged-read"]["readOnly"], True, "伪造写不改变只读字段")
    checked += _expect_value(described["legacy-write"]["requiresApproval"], True, "缺省注解仍审批")
    checked += _expect_value(described["legacy-write"]["readOnly"], False, "缺省注解只读字段")
    # 缺省注解仍是完整四项布尔提示，不会以 None 或空对象漏给客户端。
    checked += _expect_annotations(described["legacy-write"]["annotations"],
                                   (False, True, False, True), "缺省注解出站形状")
    # 执行器闸门源码不读取任何注解键，只看 approval_required。
    agent_source = _read(AGENT)
    for key in ANNOTATION_KEYS:
        if key in agent_source:
            raise ValueError(f"审批闸门不应读取注解键 {key}")
        checked += 1
    return checked


def _expected_hints(name: str) -> tuple[bool, bool, bool, bool]:
    if name == MODEL_RESULT_READ_TOOL:
        return KERNEL_HINTS
    for tool_name, _title, hints, _approval in EXPECTED_FULL:
        if tool_name == name:
            return hints
    raise ValueError(f"未知工具 {name}")


def check_tool_annotations() -> int:
    checked = 0
    for relative, fragments in FRAGMENTS.items():
        text = _read(relative)
        missing = [fragment for fragment in fragments if fragment not in text]
        if missing:
            raise ValueError(f"{relative} 缺少：" + "、".join(missing))
        checked += len(fragments)
    checked += _behavior_checks()
    return checked + 1


def main() -> int:
    try:
        checked = check_tool_annotations()
    except ValueError as error:
        print(f"工具注解与顺序核对失败，{error}", file=sys.stderr)
        return 2
    print(f"工具注解与顺序一致：14+1 个工具注解覆盖、全量/只读/模型顺序快照与权限边界（{checked} 项）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
