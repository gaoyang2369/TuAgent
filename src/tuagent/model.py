from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from dataclasses import dataclass
from typing import Literal, Protocol, TypeAlias

from .messages import AssistantMessage, Message, ToolResultMessage, UserMessage
from .tools.registry import ToolDeclaration


@dataclass(frozen=True, slots=True)
class ModelToolResult:
    """The tool result fields visible to a model provider."""

    tool_call_id: str
    content: str
    is_error: bool


ModelMessage: TypeAlias = UserMessage | AssistantMessage | ModelToolResult
ContextTransform: TypeAlias = Callable[
    [tuple[ModelMessage, ...]], Sequence[ModelMessage] | Awaitable[Sequence[ModelMessage]]
]


@dataclass(frozen=True, slots=True)
class ModelRequest:
    system_prompt: str
    messages: tuple[ModelMessage, ...]
    tools: tuple[ToolDeclaration, ...]


@dataclass(frozen=True, slots=True)
class ModelUsage:
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int

    def __add__(self, other: "ModelUsage") -> "ModelUsage":
        return ModelUsage(
            self.prompt_tokens + other.prompt_tokens,
            self.completion_tokens + other.completion_tokens,
            self.total_tokens + other.total_tokens,
        )


@dataclass(frozen=True, slots=True)
class ModelReply:
    """The terminal event containing one complete assistant message."""

    message: AssistantMessage
    stop_reason: Literal["stop", "tool_calls", "length"] = "stop"
    usage: ModelUsage | None = None
    model_name: str | None = None


@dataclass(frozen=True, slots=True)
class ModelTextDelta:
    """A text fragment emitted before the complete reply."""

    text: str


ModelEvent: TypeAlias = ModelReply | ModelTextDelta


class ModelProvider(Protocol):
    def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
        """Yield optional text fragments, then one terminal reply, and finish."""
        ...


def _project_message(message: Message) -> ModelMessage:
    if isinstance(message, ToolResultMessage):
        return ModelToolResult(message.tool_call_id, message.content, message.is_error)
    return message
