"""Explicit recruitment composition over the existing boss-cli allowlist."""
from __future__ import annotations

from typing import Any

from boss_harness.tool_bundle import ToolBundle, ToolDefinition
from boss_harness.tools.boss_cli import (
    TOOLS, approval_required_tools, should_pause, tool_handlers, validate_arguments,
)
from boss_harness.tools.commands import offline_reply
from boss_harness.tools.recruitment import compose_system_prompt


def _describe_bridge(bridge: Any) -> dict[str, Any]:
    return {"available": bridge.available(), "binary": bridge.binary, "binarySource": bridge.source}


#: 状态整理与工具发现类工具不计入重复调用提醒的连续计数；业务查询、业务读取
#: 与审批工具保持默认 `count` 策略。该映射是内部策略，不进入 schema 或协议。
IGNORE_LOOP_TOOLS = frozenset({"boss_list_tools", "boss_status", "boss_stats"})


def create_boss_bundle(*, prompt_preamble: str | None = None) -> ToolBundle:
    """Snapshot the sole recruitment table without executing its tools."""
    handlers = tool_handlers()
    approval_required = approval_required_tools()
    definitions = tuple(
        ToolDefinition(
            name=spec["name"], description=spec["description"], input_schema=spec["input_schema"],
            title=spec["title"], annotations=spec["annotations"],
            handler=handlers[spec["name"]], requires_approval=spec["name"] in approval_required,
            approval_risk=spec.get("approval_risk"),
            validate_arguments=lambda arguments, name=spec["name"]: validate_arguments(name, arguments),
            loop_policy="ignore" if spec["name"] in IGNORE_LOOP_TOOLS else "count",
        )
        for spec in TOOLS
    )
    return ToolBundle(id="boss", tools=definitions, system_prompt=compose_system_prompt(prompt_preamble),
                      pause_on_result=should_pause, describe_bridge=_describe_bridge,
                      offline_reply=offline_reply)
