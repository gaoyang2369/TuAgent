"""Versioned JSON Lines snapshots of complete agent history."""

import json
import os
import time
from collections.abc import Sequence
from dataclasses import asdict
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

from .messages import (
    AssistantMessage,
    Message,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    _validate_history,
)


class SessionError(ValueError):
    """A session snapshot could not be encoded, decoded or stored."""


def _record(message: Message) -> dict[str, Any]:
    if isinstance(message, UserMessage):
        return {"type": "user", "content": message.content}
    if isinstance(message, AssistantMessage):
        return {
            "type": "assistant",
            "content": message.content,
            "tool_calls": [asdict(call) for call in message.tool_calls],
        }
    return {
        "type": "tool_result",
        "tool_call_id": message.tool_call_id,
        "content": message.content,
        "is_error": message.is_error,
        "error_code": message.error_code,
        "details": message.details,
    }


def _message(record: dict[str, Any]) -> Message:
    kind = record["type"]
    if kind == "user":
        return UserMessage(record["content"])
    if kind == "assistant":
        calls = record["tool_calls"]
        if not isinstance(calls, list):
            raise ValueError("tool_calls must be an array")
        return AssistantMessage(
            record["content"], tuple(ToolCall(**call) for call in calls)
        )
    if kind == "tool_result":
        return ToolResultMessage(
            record["tool_call_id"],
            record["content"],
            record["is_error"],
            record["error_code"],
            record["details"],
        )
    raise ValueError(f"Unknown message type {kind!r}")


def _invalid_number(value: str) -> None:
    raise ValueError(f"Invalid JSON number {value}")


class JsonlSessionStore:
    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def save(self, messages: Sequence[Message]) -> None:
        """Replace the previous snapshot only after the complete new one has been written."""
        temporary: Path | None = None
        try:
            snapshot = tuple(messages)
            _validate_history(snapshot)
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                newline="\n",
                delete=False,
                dir=self.path.parent,
                prefix=f".{self.path.name}.",
            ) as stream:
                temporary = Path(stream.name)
                stream.write('{"type":"header","version":1}\n')
                for message in snapshot:
                    stream.write(
                        json.dumps(
                            _record(message), ensure_ascii=False, allow_nan=False
                        )
                        + "\n"
                    )
                stream.flush()
                os.fsync(stream.fileno())
            for attempt in range(4):
                try:
                    os.replace(temporary, self.path)
                    break
                except PermissionError:
                    if attempt == 3:
                        raise
                    time.sleep(0.02 * (attempt + 1))
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            raise SessionError(f"Cannot save {self.path}: {exc}") from exc
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def load(self) -> tuple[Message, ...]:
        """Read one atomic snapshot, reporting the location of malformed records."""
        line_number = 1
        try:
            try:
                stream = self.path.open(encoding="utf-8")
            except FileNotFoundError:
                return ()
            with stream:
                header = json.loads(stream.readline())
                if (
                    not isinstance(header, dict)
                    or header.get("type") != "header"
                    or type(header.get("version")) is not int
                    or header["version"] != 1
                ):
                    raise ValueError("Invalid session header or unsupported version")
                history: list[Message] = []
                for line_number, line in enumerate(stream, start=2):
                    record = json.loads(line, parse_constant=_invalid_number)
                    if not isinstance(record, dict):
                        raise ValueError("Expected a message object")
                    history.append(_message(record))
            _validate_history(history)
            return tuple(history)
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            raise SessionError(
                f"Cannot load {self.path} (line {line_number}): {exc}"
            ) from exc
