"""Model-facing context transforms for long conversations."""

import json
import math
from collections.abc import Callable, Collection, Iterator
from dataclasses import dataclass, replace
from time import perf_counter

from .messages import (
    AssistantMessage,
    ToolResultMessage,
    UserMessage,
    _validate_history,
)
from .model import ContextTransform, ModelMessage, ModelRequest, ModelToolResult


def estimate_tokens(text: str) -> int:
    """Estimate in tenths of a token, rounding up only once per field."""
    # Count wide characters conservatively. ASCII words usually tokenize more
    # densely than the punctuation and whitespace around serialized JSON.
    weight = 0
    for char in text:
        if not char.isascii() and not char.isspace():
            weight += 13
        elif char.isalnum():
            weight += 3
        else:
            weight += 5
    return (weight + 9) // 10


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


_RECHECK = (
    "[历史轮次已压缩。以用户最新纠正为准，撤回的假设和其他设备、时段的结果不得作为当前证据。"
    "引用已折叠的数值或原文前，请重新调用对应只读工具核实。]"
)


def _metadata_fields(data: object) -> Iterator[tuple[str, object]]:
    """Walk tool-specific nested layouts without copying telemetry arrays into the summary."""
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, list):
            stack.extend(reversed(item))
        elif isinstance(item, dict):
            for key, value in item.items():
                yield key, value
                if isinstance(value, (list, dict)):
                    stack.append(value)
                if key == "references" and isinstance(value, list):
                    for reference in value:
                        yield "reference", reference
                if key == "passage_pages" and isinstance(value, dict):
                    for numbers in value.values():
                        yield "pages", numbers


def _validate_projection(messages: tuple[ModelMessage, ...]) -> None:
    """Apply the same ordered batch contract to projected and restored messages."""
    history = []
    for message in messages:
        if isinstance(message, ModelToolResult):
            history.append(
                ToolResultMessage(
                    message.tool_call_id, message.content, message.is_error
                )
            )
        elif isinstance(message, (AssistantMessage, UserMessage)):
            history.append(message)
        else:
            raise ValueError("Invalid model message in transformed context")
    _validate_history(history)


def _receipt_options(content: str) -> Iterator[str]:
    """Yield complete JSON candidates from detailed to minimal. Plain text yields none."""
    try:
        data = json.loads(content)
    except (ValueError, RecursionError):
        if not content.lstrip().startswith(("{", "[")):
            return
        # Even a malformed or excessively nested payload must never become a prefix.
        data = None
    minimum: dict[str, object] = {
        "compacted": True,
        "recheck": "引用数值或原文前须重新调用只读工具核实",
    }
    fields = data if isinstance(data, dict) else {}
    if "status" in fields:
        minimum["status"] = fields["status"]
    coverage = fields.get("coverage")
    if isinstance(coverage, dict) and "status" in coverage:
        minimum["coverage_status"] = coverage["status"]
    elif "coverage_status" in fields:
        minimum["coverage_status"] = fields["coverage_status"]
    scope = minimum.copy()
    source = fields.get("source")
    if isinstance(source, str):
        scope["source"] = source
    for obj in (fields, source):
        if isinstance(obj, dict):
            for key in ("table_name", "device_id", "device_name", "profile_version"):
                if key in obj:
                    scope[key] = obj[key]
    for key in ("requested_range", "code_field", "target_code", "content_truncated"):
        if key in fields:
            scope[key] = fields[key]

    summary = scope.copy()

    # Actual telemetry events and manual hits carry codes/pages inside arrays
    # and citation objects. Never copy excerpts, samples or detail arrays.
    codes: dict[str, None] = {}
    pages: dict[int, None] = {}
    references = []
    for key, value in _metadata_fields(data):
        if key == "reference" and isinstance(value, dict) and len(references) < 8:
            locator = {
                k: value[k]
                for k in ("document_number", "edition", "language", "pdf_page")
                if k in value
            }
            if locator and locator not in references:
                references.append(locator)
        if key in ("code", "codes"):
            for hit in value if isinstance(value, list) else (value,):
                if isinstance(hit, str) and len(codes) < 32:
                    codes[hit] = None
        elif key in ("page", "pdf_page", "pages"):
            for hit in value if isinstance(value, list) else (value,):
                if type(hit) is int and len(pages) < 32:
                    pages[hit] = None
    if codes:
        summary["codes"] = list(codes)
    if pages:
        summary["pages"] = list(pages)
    if references:
        summary["references"] = references
    details = summary.copy()
    for key in ("counts", "event_count", "new_trigger_count", "notice"):
        if key in fields:
            details[key] = fields[key]
    # Keep the same priority order across receipts, even when a group is empty.
    previous = details
    encoded = _json(details)
    yield encoded
    for candidate in (summary, scope, minimum):
        if candidate != previous:
            encoded = _json(candidate)
            previous = candidate
        yield encoded


def _receipt_summary(content: str, tokens: int) -> str:
    notice = f"[compacted: original {len(content)} chars (~{tokens} tokens)]"
    return next(_receipt_options(content), content[:256] + "\n" + notice)


def _successful_control(result: ModelToolResult, *, skill: bool) -> bool:
    """Respect both tool errors and explicit payload failures in restored history."""
    if result.is_error or not result.content.strip():
        return False
    try:
        data = json.loads(result.content)
    except (ValueError, RecursionError):
        # Legacy tools can return plain text instructions or progress.
        return not result.content.lstrip().startswith(("{", "["))
    return (
        isinstance(data, dict)
        and data.get("status", "ok") == "ok"
        and not data.get("compacted")
        and not (skill and data.get("truncated"))
    )


def _control_results(messages: tuple[ModelMessage, ...]) -> tuple[set[int], set[int]]:
    """Index by batch position only, after validating the ordered call/result pairs."""
    protected: set[int] = set()
    duplicates: set[int] = set()
    skills: dict[tuple[str, str], int] = {}
    latest_plan = None
    for i, message in enumerate(messages):
        if isinstance(message, UserMessage):
            # A new user turn may change the device, window or instruction scope.
            skills.clear()
        if not isinstance(message, AssistantMessage):
            continue
        for j, call in enumerate(message.tool_calls, i + 1):
            if call.name not in ("load_skill", "update_plan"):
                continue
            result = messages[j]
            assert isinstance(result, ModelToolResult)
            if call.name == "load_skill" and not result.is_error:
                protected.add(j)
            if not _successful_control(result, skill=call.name == "load_skill"):
                continue
            if call.name == "update_plan":
                latest_plan = j
            else:
                # Exact arguments and output include any explicit version and
                # scope. For unversioned built-ins the full body identifies it.
                key = (call.arguments, result.content)
                if key in skills:
                    duplicates.add(skills[key])
                skills[key] = j
    if latest_plan is not None:
        protected.add(latest_plan)
    return protected - duplicates, duplicates


def _select_pairs(
    messages: tuple[ModelMessage, ...],
    keep: Callable[[int], bool],
    *,
    fold: bool = False,
) -> tuple[ModelMessage, ...]:
    """Remove calls and their results together, preserving chronological order."""
    selected: list[ModelMessage] = []
    warned = False
    for i, message in enumerate(messages):
        if isinstance(message, UserMessage):
            # Never guess which words constrain future work. Keep corrections
            # after the old plan they supersede, even deep in the folded prefix.
            if fold and not warned:
                message = replace(message, content=message.content + "\n" + _RECHECK)
                warned = True
            selected.append(message)
        elif isinstance(message, AssistantMessage):
            calls = tuple(
                call for j, call in enumerate(message.tool_calls, i + 1) if keep(j)
            )
            if fold:
                if calls:
                    selected.append(AssistantMessage(tool_calls=calls))
            elif calls or message.content or not message.tool_calls:
                selected.append(replace(message, tool_calls=calls))
        elif keep(i):
            selected.append(message)
    return tuple(selected)


@dataclass(frozen=True, slots=True)
class ProjectionStats:
    """Content-free estimates for one request, including rejected projections."""

    input_limit: int
    reserve_output_tokens: int
    system_tokens: int
    tool_schema_tokens: int
    raw_before: int
    raw_after: int
    calibration_ratio: float
    estimated_input_tokens: int
    duplicate_skills: int
    summarized_receipts: int
    folded_user_turns: int
    hard_limit_reductions: int
    duration_ms: float
    actual_input_tokens: int | None = None
    estimate_error_tokens: int | None = None


class ContextWindowExceeded(ValueError):
    """The fixed prompt, conversation or protected receipts cannot fit."""

    def __init__(self, message: str, stats: ProjectionStats | None = None) -> None:
        super().__init__(message)
        self.stats = stats


class TokenBudgetCompactor:
    """Budget complete model requests. Calibration uses the sent projection's raw estimate."""

    def __init__(
        self,
        *,
        max_context_tokens: int = 64_000,
        reserve_output_tokens: int = 4096,
        trigger_ratio: float = 0.72,
        target_ratio: float = 0.55,
        keep_recent_turns: int = 4,
        keep_recent_user_turns: int = 2,
        token_counter: Callable[[str], int] | None = None,
    ) -> None:
        if (
            type(max_context_tokens) is not int
            or type(reserve_output_tokens) is not int
            or not (0 <= reserve_output_tokens < max_context_tokens)
        ):
            raise ValueError("Output reserve must leave a positive input window")
        if not 0 < target_ratio <= trigger_ratio <= 1:
            raise ValueError("Expected 0 < target_ratio <= trigger_ratio <= 1")
        if type(keep_recent_turns) is not int or keep_recent_turns < 0:
            raise ValueError("keep_recent_turns must be a nonnegative integer")
        if type(keep_recent_user_turns) is not int or keep_recent_user_turns < 1:
            raise ValueError("keep_recent_user_turns must be a positive integer")
        self.reserve_output_tokens = reserve_output_tokens
        self.input_limit = max_context_tokens - reserve_output_tokens
        self.trigger = self.input_limit * trigger_ratio
        self.target = self.input_limit * target_ratio
        self.keep_recent_turns = keep_recent_turns
        self.keep_recent_user_turns = keep_recent_user_turns
        self.count = estimate_tokens if token_counter is None else token_counter
        self.ratio = 1.0

    def calibrate(self, raw_estimate: int, prompt_tokens: int) -> None:
        if raw_estimate > 0 and prompt_tokens > 0:
            observed = min(1.8, max(0.7, prompt_tokens / raw_estimate))
            self.ratio = (self.ratio + observed) / 2

    def _message_size(self, message: ModelMessage) -> int:
        size = 4 + self.count(message.content)
        if isinstance(message, AssistantMessage):
            for call in message.tool_calls:
                size += (
                    4
                    + self.count(call.name)
                    + self.count(call.id)
                    + self.count(call.arguments)
                )
        elif isinstance(message, ModelToolResult):
            size += self.count(message.tool_call_id)
            if message.is_error:
                size += self.count("Tool error: ")
        return size

    def _clip_text(self, content: str, allowance: int) -> str:
        marker = "[compacted: re-query for details]"
        if self.count(marker) >= self.count(content):
            return content
        if self.count(marker) > allowance:
            return marker
        low, high = 0, len(content)
        while low < high:
            mid = (low + high + 1) // 2
            if self.count(content[:mid] + marker) <= allowance:
                low = mid
            else:
                high = mid - 1
        return content[:low] + marker

    def _reduce_receipts(
        self,
        messages: tuple[ModelMessage, ...],
        protected: set[int],
        deficit: int,
    ) -> tuple[tuple[ModelMessage, ...], int, int]:
        """Try summaries across batches before dropping source, time or locators."""
        projected = list(messages)
        saved = 0
        reduced: set[int] = set()
        pending: dict[int, tuple[str, ...]] = {
            i: ()
            for i, message in enumerate(messages)
            if isinstance(message, ModelToolResult) and i not in protected
        }
        # Each pass removes one group of fields, oldest first. Cache only
        # serialized alternatives between passes, never decoded telemetry arrays.
        while pending and saved < deficit:
            following = {}
            for i, options in pending.items():
                current = projected[i]
                assert isinstance(current, ModelToolResult)
                if not options:
                    options = tuple(_receipt_options(current.content))
                if len(options) > 1:
                    following[i] = options[1:]
                if options and options[0] == current.content:
                    continue
                before = self.count(current.content)
                candidate = (
                    options[0]
                    if options
                    else self._clip_text(current.content, before - (deficit - saved))
                )
                delta = before - self.count(candidate)
                if delta > 0:
                    projected[i] = replace(current, content=candidate)
                    saved += delta
                    reduced.add(i)
                    if saved >= deficit:
                        break
            pending = following
        return tuple(projected), saved, len(reduced)

    def prepare(self, request: ModelRequest) -> tuple[ModelRequest, int]:
        """Return the model projection and its uncalibrated estimate for usage feedback."""
        view, stats = self.prepare_with_stats(request)
        return view, stats.raw_after

    def prepare_with_stats(
        self, request: ModelRequest
    ) -> tuple[ModelRequest, ProjectionStats]:
        """Measure compaction separately from model latency and actual usage."""
        started = perf_counter()
        system = 4 + self.count(request.system_prompt) if request.system_prompt else 0
        schema = 0
        if request.tools:
            schema = self.count(
                _json(
                    [
                        {
                            "type": "function",
                            "function": {
                                "name": t.name,
                                "description": t.description,
                                "parameters": t.parameters,
                            },
                        }
                        for t in request.tools
                    ]
                )
            )
        fixed = system + schema
        messages = request.messages
        _validate_projection(messages)
        initial = size = fixed + sum(map(self._message_size, messages))
        removed = summarized = folded_turns = reduced = 0

        def stats() -> ProjectionStats:
            return ProjectionStats(
                input_limit=self.input_limit,
                reserve_output_tokens=self.reserve_output_tokens,
                system_tokens=system,
                tool_schema_tokens=schema,
                raw_before=initial,
                raw_after=size,
                calibration_ratio=self.ratio,
                estimated_input_tokens=math.ceil(size * self.ratio),
                duplicate_skills=removed,
                summarized_receipts=summarized,
                folded_user_turns=folded_turns,
                hard_limit_reductions=reduced,
                duration_ms=(perf_counter() - started) * 1000,
            )

        if size * self.ratio <= self.trigger:
            return request, stats()

        protected, duplicates = _control_results(messages)
        if duplicates:
            removed = len(duplicates)
            messages = _select_pairs(messages, lambda i: i not in duplicates)
            size = fixed + sum(map(self._message_size, messages))
            if size * self.ratio <= self.target:
                _validate_projection(messages)
                return replace(request, messages=messages), stats()
            protected, _ = _control_results(messages)

        batches = [
            i
            for i, m in enumerate(messages)
            if isinstance(m, AssistantMessage) and m.tool_calls
        ]
        boundary = len(messages)
        if self.keep_recent_turns and batches:
            boundary = batches[-min(self.keep_recent_turns, len(batches))]
        projected = list(messages)
        for i, message in enumerate(messages[:boundary]):
            if isinstance(message, ModelToolResult) and i not in protected:
                before = self.count(message.content)
                summary = _receipt_summary(message.content, before)
                after = self.count(summary)
                if after < before:
                    projected[i] = replace(message, content=summary)
                    size -= before - after
                    summarized += 1
                if size * self.ratio <= self.target:
                    break

        messages = tuple(projected)
        users = [i for i, m in enumerate(messages) if isinstance(m, UserMessage)]
        if size * self.ratio > self.target and len(users) > self.keep_recent_user_turns:
            end = users[-self.keep_recent_user_turns]
            folded = (
                *_select_pairs(messages[:end], protected.__contains__, fold=True),
                *messages[end:],
            )
            folded_size = fixed + sum(map(self._message_size, folded))
            if folded_size < size:
                folded_turns = len(users) - self.keep_recent_user_turns
                messages, size = folded, folded_size
                protected, _ = _control_results(messages)

        hard_limit = math.floor(self.input_limit / self.ratio)
        if size > hard_limit:
            messages, saved, reduced = self._reduce_receipts(
                messages, protected, size - hard_limit
            )
            size -= saved
            if size > hard_limit:
                raise ContextWindowExceeded(
                    "Protected request content exceeds the input window", stats()
                )
        _validate_projection(messages)
        return replace(request, messages=messages), stats()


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
    if trigger_chars is not None and (
        type(trigger_chars) is not int or trigger_chars < 1
    ):
        raise ValueError("trigger_chars must be a positive integer")

    preserved = frozenset(preserve_tools)

    def compact(messages: tuple[ModelMessage, ...]) -> tuple[ModelMessage, ...]:
        if trigger_chars is not None:
            size = sum(len(message.content) for message in messages)
            size += sum(
                len(call.arguments)
                for message in messages
                if isinstance(message, AssistantMessage)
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
                options = tuple(_receipt_options(msg.content))
                if options:
                    candidate = next((s for s in options if len(s) <= max_chars), None)
                    if candidate is None:
                        raise ContextWindowExceeded("JSON summary exceeds max_chars")
                    result[i] = replace(msg, content=candidate)
                    continue
                notice = f"\n[compacted from {len(msg.content)} characters]"
                # A tiny prefix budget must still leave the original length legible.
                prefix = msg.content[: max(1, max_chars - len(notice))]
                result[i] = replace(msg, content=prefix + notice)
        return tuple(result)

    return compact
