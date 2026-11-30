"""Model-facing context transforms for long conversations."""

from dataclasses import replace

from .messages import AssistantMessage
from .model import ContextTransform, ModelMessage, ModelToolResult


def compact_tool_results(
    *, keep_recent_turns: int = 2, max_chars: int = 2000
) -> ContextTransform:
    """Keep the newest tool batches intact. Older long results retain a prefix and length."""
    if type(keep_recent_turns) is not int or keep_recent_turns < 0:
        raise ValueError("keep_recent_turns must be a nonnegative integer")
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")

    def compact(messages: tuple[ModelMessage, ...]) -> tuple[ModelMessage, ...]:
        batches = [
            i
            for i, m in enumerate(messages)
            if isinstance(m, AssistantMessage) and m.tool_calls
        ]
        if len(batches) <= keep_recent_turns:
            return messages
        boundary = batches[-keep_recent_turns] if keep_recent_turns else len(messages)
        result = list(messages)
        for i, msg in enumerate(messages[:boundary]):
            if isinstance(msg, ModelToolResult) and len(msg.content) > max_chars:
                notice = f"\n[compacted from {len(msg.content)} characters]"
                # A tiny prefix budget must still leave the original length legible.
                prefix = msg.content[: max(1, max_chars - len(notice))]
                result[i] = replace(msg, content=prefix + notice)
        return tuple(result)

    return compact
