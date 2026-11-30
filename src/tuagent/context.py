"""Model-facing context transforms for long conversations."""

from collections.abc import Collection
from dataclasses import replace

from .messages import AssistantMessage
from .model import ContextTransform, ModelMessage, ModelToolResult


def compact_tool_results(
    *,
    keep_recent_turns: int = 2,
    max_chars: int = 2000,
    trigger_chars: int | None = None,
    preserve_tools: Collection[str] = (),
) -> ContextTransform:
    """Shorten old tool results once message content and call arguments exceed trigger_chars."""
    if type(keep_recent_turns) is not int or keep_recent_turns < 0:
        raise ValueError("keep_recent_turns must be a nonnegative integer")
    if type(max_chars) is not int or max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if trigger_chars is not None and (type(trigger_chars) is not int or trigger_chars < 1):
        raise ValueError("trigger_chars must be a positive integer")

    preserved = frozenset(preserve_tools)

    def compact(messages: tuple[ModelMessage, ...]) -> tuple[ModelMessage, ...]:
        if trigger_chars is not None:
            size = sum(len(message.content) for message in messages)
            size += sum(
                len(call.arguments)
                for message in messages if isinstance(message, AssistantMessage)
                for call in message.tool_calls
            )
            if size <= trigger_chars:
                return messages
        batches = [
            i
            for i, m in enumerate(messages)
            if isinstance(m, AssistantMessage) and m.tool_calls
        ]
        if len(batches) <= keep_recent_turns:
            return messages
        boundary = batches[-keep_recent_turns] if keep_recent_turns else len(messages)
        result = list(messages)
        preserve_ids: set[str] = set()
        for i, msg in enumerate(messages[:boundary]):
            if isinstance(msg, AssistantMessage):
                preserve_ids = {
                    call.id for call in msg.tool_calls if call.name in preserved
                }
            if isinstance(msg, ModelToolResult) and msg.tool_call_id in preserve_ids:
                continue
            if isinstance(msg, ModelToolResult) and len(msg.content) > max_chars:
                notice = f"\n[compacted from {len(msg.content)} characters]"
                # A tiny prefix budget must still leave the original length legible.
                prefix = msg.content[: max(1, max_chars - len(notice))]
                result[i] = replace(msg, content=prefix + notice)
        return tuple(result)

    return compact
