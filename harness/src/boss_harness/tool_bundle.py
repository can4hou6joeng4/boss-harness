"""显式、不可变的进程内工具组合；不扫描或加载扩展目录。

职责参考 Pi commit d5b3de22d0e24a3e9c38a9410d3329b099717283（MIT）的
coding-agent sdk/customTools、extensions/loader 和 agent-session 工具允许清单。
这里独立实现定义快照并拒绝重复名，不复制其扩展运行时或名称覆盖机制。
回调由嵌入方显式提供；此契约冻结路由和声明，不隔离回调的宿主权限。
"""
from __future__ import annotations

import json
import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal

from boss_harness.models.types import (
    DEFAULT_MODEL_TOOL_RESULT_BYTES, MAX_MODEL_TOOL_RESULT_BYTES, MIN_MODEL_TOOL_RESULT_BYTES, ToolSpec,
)
from boss_harness.tool_schema import canonical_schema, validated_arguments
from boss_harness.toolkit import ToolResult


ToolHandler = Callable[[Any, dict[str, Any]], ToolResult]
ArgumentValidator = Callable[[dict[str, Any]], None]
ExecutionMode = Literal["sequential", "parallel"]
ApprovalRisk = Literal["read", "sensitive_view", "write"]
_DEFINITION_ERROR = "工具定义无效"
_BUNDLE_ERROR = "工具组合定义无效"
_ARGUMENT_ERROR = "工具参数不符合已注册的 schema"
#: 逐工具协作期限的取值范围：正秒数（含小数），上限 86400 秒（一天）。
MIN_COOPERATION_DEADLINE_SECONDS = 0.0
MAX_COOPERATION_DEADLINE_SECONDS = 86_400.0
_DEADLINE_ERROR = "工具协作期限无效"
_LOOP_POLICY_ERROR = "循环提醒策略无效"
_ANNOTATION_ERROR = "工具注解无效"
#: MCP Tool annotations 的四个提示位；仅用于展示，绝不参与权限或审批判定。
ANNOTATION_KEYS = ("readOnlyHint", "destructiveHint", "idempotentHint", "openWorldHint")
_DEFAULT_ANNOTATIONS = MappingProxyType({
    "readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True,
})


@dataclass(frozen=True, init=False)
class ToolDefinition:
    name: str
    description: str
    handler: ToolHandler = field(repr=False)
    requires_approval: bool
    approval_risk: ApprovalRisk | None
    execution_mode: ExecutionMode
    max_model_result_bytes: int
    validate_arguments: ArgumentValidator | None = field(default=None, repr=False)
    _schema_json: str = field(default="", repr=False)
    #: 可选的逐工具协作期限（秒）；None 表示无期限、不设全局默认。仅供执行器
    #: 计时与取消传播使用，不进入 ToolSpec / schema，对模型不可见。
    cooperation_deadline_seconds: float | None = field(default=None)
    #: 循环提醒策略：`count` 计入连续重复计数，`ignore` 完全跳过观察。内部
    #: 策略，不从 readOnly / requires_approval / 执行模式推断，不进入 ToolSpec
    #: / schema / describe()，对模型不可见。
    loop_policy: Literal["count", "ignore"] = field(default="count")
    #: MCP Tool 兼容的展示标题；缺省回退工具名。
    title: str = ""
    #: MCP Tool 兼容的四个行为提示；仅作展示提示，不参与权限或审批判定。
    annotations: Mapping[str, bool] = field(default_factory=lambda: _DEFAULT_ANNOTATIONS)

    def __init__(self, name: str, description: str, input_schema: Mapping[str, Any],
                 handler: ToolHandler, requires_approval: bool,
                 validate_arguments: ArgumentValidator | None = None,
                 max_model_result_bytes: int = DEFAULT_MODEL_TOOL_RESULT_BYTES,
                 execution_mode: ExecutionMode = "sequential",
                 cooperation_deadline_seconds: float | None = None,
                 loop_policy: Literal["count", "ignore"] = "count",
                 title: str | None = None,
                 annotations: Mapping[str, bool] | None = None,
                 approval_risk: ApprovalRisk | None = None) -> None:
        if approval_risk is not None and (
                type(approval_risk) is not str
                or approval_risk not in {"read", "sensitive_view", "write"}):
            raise ValueError(_DEFINITION_ERROR)
        if requires_approval:
            if approval_risk is None:
                approval_risk = "write"
        elif approval_risk is not None:
            raise ValueError(_DEFINITION_ERROR)
        if (not isinstance(name, str) or re.fullmatch(r"[A-Za-z0-9_-]{1,64}", name) is None
                or not isinstance(description, str) or not description.strip()
                or not callable(handler) or type(requires_approval) is not bool
                or type(execution_mode) is not str or execution_mode not in {"sequential", "parallel"}
                or (execution_mode == "parallel" and requires_approval)
                or type(max_model_result_bytes) is not int
                or not MIN_MODEL_TOOL_RESULT_BYTES <= max_model_result_bytes <= MAX_MODEL_TOOL_RESULT_BYTES
                or (validate_arguments is not None and not callable(validate_arguments))
                or type(loop_policy) is not str or loop_policy not in {"count", "ignore"}):
            raise ValueError(_DEFINITION_ERROR)
        if cooperation_deadline_seconds is not None:
            if (type(cooperation_deadline_seconds) not in (int, float)
                    or isinstance(cooperation_deadline_seconds, bool)
                    or not MIN_COOPERATION_DEADLINE_SECONDS < cooperation_deadline_seconds
                    <= MAX_COOPERATION_DEADLINE_SECONDS):
                raise ValueError(_DEADLINE_ERROR)
        if title is not None and (not isinstance(title, str) or not title.strip()
                                  or len(title) > 128):
            raise ValueError(_DEFINITION_ERROR)
        if annotations is not None:
            if (not isinstance(annotations, Mapping)
                    or isinstance(annotations, (str, bytes))
                    or set(annotations) != set(ANNOTATION_KEYS)
                    or any(type(annotations[key]) is not bool for key in ANNOTATION_KEYS)):
                raise ValueError(_ANNOTATION_ERROR)
        schema_json = canonical_schema(input_schema)
        resolved_title = name if title is None else title.strip()
        resolved_annotations = _DEFAULT_ANNOTATIONS if annotations is None else MappingProxyType(
            {key: annotations[key] for key in ANNOTATION_KEYS})
        for key, value in (("name", name), ("description", description), ("handler", handler),
                           ("requires_approval", requires_approval),
                           ("approval_risk", approval_risk),
                           ("execution_mode", execution_mode),
                           ("max_model_result_bytes", max_model_result_bytes),
                           ("validate_arguments", validate_arguments),
                           ("_schema_json", schema_json),
                           ("cooperation_deadline_seconds",
                            None if cooperation_deadline_seconds is None
                            else float(cooperation_deadline_seconds)),
                           ("loop_policy", loop_policy),
                           ("title", resolved_title),
                           ("annotations", resolved_annotations)):
            object.__setattr__(self, key, value)

    @property
    def input_schema(self) -> dict[str, Any]:
        return json.loads(self._schema_json)

    def spec(self) -> ToolSpec:
        return ToolSpec(name=self.name, description=self.description, input_schema=self.input_schema,
                        max_model_result_bytes=self.max_model_result_bytes,
                        title=self.title, annotations=dict(self.annotations))

    def validate(self, arguments: dict[str, Any]) -> dict[str, Any]:
        copied = validated_arguments(self._schema_json, arguments)
        if self.validate_arguments is not None:
            try:
                callback_copy = json.loads(json.dumps(copied, ensure_ascii=False))
            except (TypeError, ValueError, RecursionError) as exc:
                raise ValueError("工具参数校验器输入副本无效") from exc
            try:
                result = self.validate_arguments(callback_copy)
            except ValueError:
                raise ValueError(_ARGUMENT_ERROR) from None
            except Exception:
                raise ValueError(_ARGUMENT_ERROR) from None
            if result is not None:
                raise ValueError(_ARGUMENT_ERROR) from None
        return copied


def _definitions(tools: tuple[ToolDefinition, ...]) -> tuple[ToolDefinition, ...]:
    if type(tools) is not tuple or any(not isinstance(tool, ToolDefinition) for tool in tools):
        raise ValueError(_BUNDLE_ERROR)
    if len({tool.name for tool in tools}) != len(tools):
        raise ValueError("工具组合包含重复名称")
    return tools


@dataclass(frozen=True)
class ToolBundle:
    id: str
    tools: tuple[ToolDefinition, ...]
    system_prompt: str
    pause_on_result: Callable[[ToolResult], bool] = field(repr=False)
    describe_bridge: Callable[[Any], dict[str, Any]] = field(repr=False)
    offline_reply: Callable[[Any, str, str], str] | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if (not isinstance(self.id, str) or not self.id or len(self.id) > 128
                or any(char.isspace() for char in self.id) or not isinstance(self.system_prompt, str)
                or not callable(self.pause_on_result) or not callable(self.describe_bridge)
                or (self.offline_reply is not None and not callable(self.offline_reply))):
            raise ValueError(_BUNDLE_ERROR)
        _definitions(self.tools)


@dataclass(frozen=True, init=False)
class ToolRegistry:
    definitions: tuple[ToolDefinition, ...]
    handlers: Mapping[str, ToolHandler] = field(repr=False)
    approval_required: frozenset[str]
    _by_name: Mapping[str, ToolDefinition] = field(repr=False)

    def __init__(self, definitions: tuple[ToolDefinition, ...]) -> None:
        definitions = _definitions(definitions)
        object.__setattr__(self, "definitions", definitions)
        object.__setattr__(self, "_by_name", MappingProxyType({tool.name: tool for tool in definitions}))
        object.__setattr__(self, "handlers", MappingProxyType({tool.name: tool.handler for tool in definitions}))
        object.__setattr__(self, "approval_required", frozenset(tool.name for tool in definitions if tool.requires_approval))

    def allowed_names(self, read_only: bool = False) -> frozenset[str]:
        if type(read_only) is not bool:
            raise ValueError("只读工具投影标记无效")
        return frozenset(tool.name for tool in self.definitions if not read_only or not tool.requires_approval)

    def specs(self, read_only: bool = False) -> tuple[ToolSpec, ...]:
        allowed = self.allowed_names(read_only)
        return tuple(tool.spec() for tool in self.definitions if tool.name in allowed)

    def describe(self, read_only: bool = False) -> list[dict[str, Any]]:
        allowed = self.allowed_names(read_only)
        return [{"name": tool.name, "description": tool.description, "inputSchema": tool.input_schema,
                 "maxModelResultBytes": tool.max_model_result_bytes,
                 "readOnly": not tool.requires_approval, "requiresApproval": tool.requires_approval,
                 "executionMode": tool.execution_mode,
                 "title": tool.title, "annotations": dict(tool.annotations)}
                for tool in self.definitions if tool.name in allowed]

    def execution_modes(self) -> Mapping[str, ExecutionMode]:
        return MappingProxyType({tool.name: tool.execution_mode for tool in self.definitions})

    def approval_risks(self) -> Mapping[str, ApprovalRisk]:
        """审批工具的风险分级；只读调用的映射不包含不需要审批的工具。"""
        return MappingProxyType({tool.name: tool.approval_risk
                                 for tool in self.definitions
                                 if tool.requires_approval and tool.approval_risk is not None})

    def tool_deadlines(self) -> Mapping[str, float]:
        """逐工具协作期限（秒）映射；未声明期限的工具不出现在映射中。

        与 `execution_modes()` 同款的显式注入路径：执行器只按声明计时，未声明
        的工具保持无期限，不引入全局默认。
        """
        return MappingProxyType({tool.name: tool.cooperation_deadline_seconds
                                 for tool in self.definitions
                                 if tool.cooperation_deadline_seconds is not None})

    def loop_policies(self) -> Mapping[str, str]:
        """逐工具循环提醒策略映射；与 `execution_modes()` 同款的显式注入路径。

        内部策略，不进入 `ToolSpec` / `describe()` / 协议；执行器只按声明观察，
        不从 readOnly、requires_approval 或执行模式推断。
        """
        return MappingProxyType({tool.name: tool.loop_policy for tool in self.definitions})

    def validate(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(name, str) or name not in self._by_name:
            raise ValueError("工具不在注册表中")
        return self._by_name[name].validate(arguments)
