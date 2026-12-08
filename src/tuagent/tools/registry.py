from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace
from typing import Any, Generic, TypeVar

from pydantic import BaseModel

from .._limits import positive_seconds


@dataclass(frozen=True, slots=True)
class ToolContext:
    tool_call_id: str
    context: Any = None


@dataclass(frozen=True, slots=True)
class ToolOutput:
    content: str
    details: Any = None
    is_error: bool = False
    error_code: str | None = None


@dataclass(frozen=True, slots=True)
class ToolDeclaration:
    name: str
    description: str
    parameters: dict[str, Any]


Args = TypeVar("Args", bound=BaseModel)
ToolHandler = Callable[[Args, ToolContext], Awaitable[ToolOutput]]


@dataclass(frozen=True, slots=True)
class _RegisteredTool(Generic[Args]):
    declaration: ToolDeclaration
    args_model: type[Args]
    handler: ToolHandler[Args]
    read_only: bool
    timeout_seconds: float | None


class ToolRegistry:
    """Register async handlers and their Pydantic argument models."""

    def __init__(self) -> None:
        self._tools: dict[str, _RegisteredTool[Any]] = {}

    def register(
        self,
        name: str,
        description: str,
        args_model: type[Args],
        handler: ToolHandler[Args],
        *,
        read_only: bool = False,
        timeout_seconds: float | None = None,
    ) -> None:
        if name in self._tools:
            raise ValueError(f"Tool {name!r} is already registered")

        declaration = ToolDeclaration(name, description, args_model.model_json_schema())
        self._tools[name] = _RegisteredTool(
            declaration,
            args_model,
            handler,
            read_only,
            positive_seconds("timeout_seconds", timeout_seconds),
        )

    def wrap_handler(
        self,
        name: str,
        args_model: type[Args],
        wrap: Callable[[ToolHandler[Args]], ToolHandler[Args]],
    ) -> None:
        """Decorate a registered handler while preserving its tool declaration."""
        tool = self._tools[name]
        if tool.args_model is not args_model:
            raise ValueError(f"Argument model does not match tool {name!r}")
        self._tools[name] = replace(tool, handler=wrap(tool.handler))

    def _snapshot(self) -> dict[str, _RegisteredTool[Any]]:
        return self._tools.copy()
