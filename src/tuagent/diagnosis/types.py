"""Shapes shared by diagnosis and its model-visible tool receipts."""

from typing import Any, NotRequired, TypedDict

Payload = dict[str, Any]
SampleKey = tuple[int, int]


class Receipt(TypedDict):
    turn: int | None
    id: str
    tool: str
    arguments: str
    is_error: bool
    result: Any  # Decoded business tool JSON, or the original tool error text.
    origin: NotRequired[str]
