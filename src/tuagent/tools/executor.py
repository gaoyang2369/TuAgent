import asyncio
import logging
from copy import deepcopy
from typing import Any

from pydantic import ValidationError

from .._limits import positive_seconds
from ..messages import ToolCall, ToolResultMessage
from .registry import ToolContext, ToolDeclaration, ToolOutput, ToolRegistry

_logger = logging.getLogger(__name__)


class ToolExecutor:
    """Execute calls against a snapshot of a tool registry."""

    def __init__(
        self,
        registry: ToolRegistry,
        *,
        context: Any = None,
        default_timeout: float | None = None,
    ) -> None:
        self._default_timeout = positive_seconds("default_timeout", default_timeout)
        self._tools = registry._snapshot()
        self._context = context

    def declarations(self) -> tuple[ToolDeclaration, ...]:
        return tuple(deepcopy(tool.declaration) for tool in self._tools.values())

    def is_read_only(self, name: str) -> bool:
        tool = self._tools.get(name)
        return tool is not None and tool.read_only

    async def execute(self, call: ToolCall) -> ToolResultMessage:
        tool = self._tools.get(call.name)
        if tool is None:
            return _tool_error(call, "unknown_tool", f"Unknown tool {call.name!r}.")

        try:
            args = tool.args_model.model_validate_json(call.arguments)
        except ValidationError as error:
            issues = error.errors(
                include_url=False, include_context=False, include_input=False
            )
            if issues[0]["type"] in {"json_invalid", "json_type"}:
                return _tool_error(
                    call, "invalid_json", "Tool arguments must be valid JSON."
                )

            messages = []
            for issue in issues:
                field = ".".join(map(str, issue["loc"])) or "arguments"
                messages.append(f"{field}: {issue['msg']}")
            return _tool_error(call, "invalid_arguments", "\n".join(messages))
        except Exception:
            return _tool_error(
                call, "tool_validation_error", "Tool argument validation failed."
            )

        try:
            timeout = tool.timeout_seconds or self._default_timeout
            pending = tool.handler(args, ToolContext(call.id, self._context))
            if timeout is None:
                output = await pending
            else:
                try:
                    output = await asyncio.wait_for(pending, timeout)
                except TimeoutError:
                    _logger.warning("Tool %s timed out on call %s", call.name, call.id)
                    return _tool_error(
                        call, "tool_timeout", f"Tool {call.name!r} timed out."
                    )
        except Exception:
            _logger.exception("Tool %s failed for call %s", call.name, call.id)
            return _tool_error(
                call, "tool_exception", f"Tool {call.name!r} raised an exception."
            )

        if not isinstance(output, ToolOutput) or not isinstance(output.content, str):
            return _tool_error(
                call,
                "invalid_tool_output",
                "Tool must return ToolOutput with text content.",
            )

        return ToolResultMessage(
            tool_call_id=call.id,
            content=output.content,
            is_error=output.is_error,
            error_code=(output.error_code or "tool_reported_error") if output.is_error else None,
            details=output.details,
        )


def _tool_error(call: ToolCall, code: str, content: str) -> ToolResultMessage:
    return ToolResultMessage(call.id, content, is_error=True, error_code=code)
