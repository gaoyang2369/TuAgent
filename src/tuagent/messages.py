from collections import deque
from collections.abc import Sequence
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

if TYPE_CHECKING:
    from .model import ModelUsage


@dataclass(frozen=True, slots=True)
class UserMessage:
    content: str


@dataclass(frozen=True, slots=True)
class ToolCall:
    """A model's tool call with its original JSON arguments."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True, slots=True)
class AssistantMessage:
    content: str = ""
    tool_calls: tuple[ToolCall, ...] = ()

    def __post_init__(self) -> None:
        object.__setattr__(self, "tool_calls", tuple(self.tool_calls))


@dataclass(frozen=True, slots=True)
class ToolResultMessage:
    tool_call_id: str
    content: str
    is_error: bool = False
    error_code: str | None = None
    details: Any = None


Message: TypeAlias = UserMessage | AssistantMessage | ToolResultMessage


def _tool_call_error(calls: tuple[ToolCall, ...]) -> str | None:
    call_ids: set[str] = set()
    for call in calls:
        if not isinstance(call, ToolCall):
            return "invalid_tool_call"
        if not isinstance(call.id, str) or not call.id.strip() or call.id in call_ids:
            return "invalid_tool_call_id"
        if not isinstance(call.name, str):
            return "invalid_tool_call_name"
        if not isinstance(call.arguments, str):
            return "invalid_tool_call_arguments"
        call_ids.add(call.id)
    return None


def _validate_history(messages: Sequence[Message]) -> None:
    """Require well-formed messages and one ordered result per call in each batch."""
    pending: deque[str] = deque()
    for message in messages:
        if not isinstance(message, (AssistantMessage, UserMessage, ToolResultMessage)):
            raise ValueError("Unknown history message type")
        if not isinstance(message.content, str):
            raise ValueError("Message content must be text")
        if isinstance(message, ToolResultMessage):
            if not pending or message.tool_call_id != pending.popleft():
                raise ValueError("Unexpected or out-of-order tool result")
            if type(message.is_error) is not bool or not isinstance(
                message.error_code, (str, type(None))
            ):
                raise ValueError("Invalid tool result error fields")
        elif pending:
            raise ValueError("Missing tool result before the next message")
        elif isinstance(message, AssistantMessage):
            error = _tool_call_error(message.tool_calls)
            if error:
                raise ValueError(error)
            pending.extend(call.id for call in message.tool_calls)
    if pending:
        raise ValueError("History ends with missing tool results")


RunStatus: TypeAlias = Literal[
    "completed", "failed", "turn_limit", "cancelled", "incomplete"
]


@dataclass(frozen=True, slots=True)
class RunResult:
    status: RunStatus
    messages: tuple[Message, ...]
    turns: int
    text: str | None = None
    error_code: str | None = None
    usage: "ModelUsage | None" = None
