import asyncio
import hashlib
import inspect
import logging
from dataclasses import dataclass, replace
from time import monotonic
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, NamedTuple
from uuid import uuid4

from .context import (
    ContextWindowExceeded,
    ProjectionStats,
    TokenBudgetCompactor,
    _validate_projection,
)
from .events import EventHandler, RunEvent, RunEventKind
from .messages import (
    AssistantMessage,
    Message,
    RunResult,
    RunStatus,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    _tool_call_error,
    _validate_history,
)
from .model import (
    ContextTransform,
    ModelExchange,
    ModelExchangeHook,
    ModelMessage,
    ModelProvider,
    ModelReply,
    ModelRequest,
    ModelTextDelta,
    ModelUsage,
    _project_message,
)
from .redaction import redact_message, redact_text
from .tools.executor import ToolExecutor, _tool_error

_logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class TurnCheckpoint:
    run_id: str
    turn: int
    committed_messages: tuple[Message, ...]
    total_history_len: int
    turn_usage: ModelUsage | None
    cumulative_usage: ModelUsage | None
    tool_calls_in_turn: int


TurnCheckpointHook = Callable[[TurnCheckpoint], Awaitable[None]]


class _CheckpointError(Exception):
    pass


class _Outcome(NamedTuple):
    status: RunStatus
    text: str | None = None
    error_code: str | None = None


class _RunLoop:
    def __init__(
        self,
        provider: ModelProvider,
        history: list[Message],
        *,
        system_prompt: str,
        executor: ToolExecutor,
        max_turns: int,
        transform_context: ContextTransform | TokenBudgetCompactor | None,
        max_parallel_tools: int,
        on_event: EventHandler | None,
        on_model_exchange: ModelExchangeHook | None = None,
        on_checkpoint: TurnCheckpointHook | None = None,
        max_run_seconds: float | None = None,
        max_tool_calls: int | None = None,
        max_total_tokens: int | None = None,
        max_consecutive_tool_errors: int | None = None,
    ) -> None:
        self._provider = provider
        self._history = history
        self._system_prompt = system_prompt
        self._executor = executor
        self._max_turns = max_turns
        self._transform_context = transform_context
        self._max_parallel_tools = max_parallel_tools
        self._on_event = on_event
        self._on_model_exchange = on_model_exchange
        self._on_checkpoint = on_checkpoint
        self._checkpoint_offset = len(history)
        self._max_run_seconds = max_run_seconds
        self._deadline: float | None = None
        self._timer: asyncio.Timeout | None = None
        self._max_tool_calls = max_tool_calls
        self._max_total_tokens = max_total_tokens
        self._tool_calls = 0
        self._max_errors = max_consecutive_tool_errors
        self._errors: dict[str, tuple[str, int]] = {}
        self._usage: ModelUsage | None = None
        self._turn_usage: ModelUsage | None = None
        self._turn_model: str | None = None
        self._tool_intervals: dict[str, tuple[float, float]] = {}
        self._run_id = uuid4().hex
        self._sequence = 0
        self._turns = 0
        self._caller = asyncio.current_task()
        self._caller_cancels = (
            self._caller.cancelling() if self._caller is not None else 0
        )
        self._task: asyncio.Task[Any] | None = None
        self._abort_requested = False
        self._interrupt: asyncio.Handle | None = None

    def abort(self) -> None:
        if self._abort_requested:
            return
        self._abort_requested = True
        if self._task is not None and not self._task.done():
            # A synchronous observer can request abort while the worker is running.
            self._interrupt = self._task.get_loop().call_soon(self._task.cancel)

    def _check_abort(self) -> None:
        # The worker may resume before the caller can relay its cancellation.
        if (
            self._caller is not None
            and self._caller.cancelling() > self._caller_cancels
        ):
            self._abort_requested = True
        if self._abort_requested:
            if self._interrupt is not None:
                self._interrupt.cancel()
            raise asyncio.CancelledError
        # Synchronous providers and observers may run past the deadline without
        # yielding to asyncio's timer. Use the same batch cleanup in both cases.
        if self._timed_out():
            raise asyncio.CancelledError

    def _timed_out(self) -> bool:
        return (
            not self._abort_requested
            and self._deadline is not None
            and (
                (self._timer is not None and self._timer.expired())
                or asyncio.get_running_loop().time() >= self._deadline
            )
        )

    def _interrupted(self) -> _Outcome:
        if self._timed_out():
            return _Outcome("failed", error_code="run_timeout")
        return _Outcome("cancelled", error_code="cancelled")

    async def execute(self, user_message: UserMessage | None) -> RunResult:
        self._task = asyncio.current_task()
        start = len(self._history)
        outcome = _Outcome("failed", error_code="internal_error")
        if self._max_run_seconds is not None:
            self._deadline = asyncio.get_running_loop().time() + self._max_run_seconds
        self._emit("run_start")
        try:
            if user_message is not None:
                self._commit(user_message)
            async with asyncio.timeout_at(self._deadline) as self._timer:
                outcome = await self._advance()
        except (TimeoutError, asyncio.CancelledError):
            outcome = self._interrupted()
        finally:
            self._emit(
                "run_end",
                status=outcome.status,
                error_code=outcome.error_code,
                usage=self._usage,
            )
            if self._interrupt is not None:
                self._interrupt.cancel()
            self._task = None

        return RunResult(
            status=outcome.status,
            messages=tuple(self._history[start:]),
            turns=self._turns,
            text=outcome.text,
            error_code=outcome.error_code,
            usage=self._usage,
        )

    async def _advance(self) -> _Outcome:
        for turn in range(1, self._max_turns + 1):
            self._check_abort()
            self._turn_usage = None
            self._projection: ProjectionStats | None = None
            self._turn_model = None
            self._ttft_ms = None
            self._model_duration_ms = None
            self._stream_chunks = 0
            outcome = None
            self._emit("turn_start", turn=turn)
            try:
                self._check_abort()
                self._turns = turn
                outcome = await self._run_turn(turn)
                self._check_abort()
            except _CheckpointError:
                outcome = _Outcome("failed", error_code="checkpoint_error")
            except asyncio.CancelledError:
                outcome = self._interrupted()
                raise
            finally:
                self._emit(
                    "turn_end",
                    turn=turn,
                    usage=self._turn_usage,
                    status=outcome.status if outcome else "completed",
                    error_code=outcome.error_code if outcome else None,
                )
            if outcome is not None:
                return outcome
            self._check_abort()
        return _Outcome("turn_limit", error_code="turn_limit")

    async def _prepare_request(self) -> tuple[ModelRequest, int]:
        messages = tuple(_project_message(message) for message in self._history)
        request = ModelRequest(
            self._system_prompt, messages, self._executor.declarations()
        )
        transform = self._transform_context
        if transform is None:
            return request, 0
        if isinstance(transform, TokenBudgetCompactor):
            # Legacy overrides own both the projection and its calibration estimate.
            if type(transform).prepare is not TokenBudgetCompactor.prepare:
                view, estimate = transform.prepare(request)
                _validate_projection(view.messages)
                return view, estimate
            view, self._projection = transform.prepare_with_stats(request)
            return view, self._projection.raw_after
        transformed = transform(messages)
        if inspect.isawaitable(transformed):
            transformed = await transformed
        if not isinstance(transformed, Sequence) or isinstance(
            transformed, (str, bytes, bytearray)
        ):
            raise ValueError(
                "Context transform must return a sequence of model messages"
            )
        messages = tuple(transformed)
        _validate_projection(messages)
        return replace(request, messages=messages), 0

    async def _run_turn(self, turn: int) -> _Outcome | None:
        try:
            request, estimate = await self._prepare_request()
        except ContextWindowExceeded as exc:
            self._projection = exc.stats
            self._check_abort()
            return _Outcome("failed", error_code="context_window_exceeded")
        except Exception:
            self._check_abort()
            _logger.exception(
                "Context transform failed on turn %d of run %s", turn, self._run_id
            )
            return _Outcome("failed", error_code="context_transform_error")
        self._check_abort()
        try:
            reply = await self._read_reply(request, turn)
        except Exception as exc:
            self._check_abort()
            _logger.error(
                "Model call failed on turn %d of run %s (%s)", turn, self._run_id, type(exc).__name__
            )
            return _Outcome("failed", error_code="model_error")

        self._check_abort()
        if reply is None:
            return _Outcome("failed", error_code="model_stream_incomplete")
        if (
            isinstance(self._transform_context, TokenBudgetCompactor)
            and reply.usage is not None
        ):
            actual = reply.usage.prompt_tokens
            if self._projection is not None and actual > 0:
                self._projection = replace(
                    self._projection,
                    actual_input_tokens=actual,
                    estimate_error_tokens=self._projection.estimated_input_tokens - actual,
                )
            self._transform_context.calibrate(estimate, actual)
        error = _reply_error(reply)
        if error is not None:
            return _Outcome("failed", error_code=error)
        stop_reason = reply.stop_reason
        message = reply.message
        calls = message.tool_calls
        self._commit(message, turn=turn)
        outcome = None
        if (
            self._max_total_tokens is not None
            and self._usage is not None
            and self._usage.total_tokens >= self._max_total_tokens
        ):
            code = "token_budget_exceeded"
            outcome = _Outcome("failed", message.content, code)
            for call in calls:
                self._record_tool_result(
                    _tool_error(call, code, "Run token budget exhausted."), turn
                )
        elif stop_reason == "length":
            if not calls:
                outcome = _Outcome("incomplete", message.content, "truncated")
            for call in calls:
                self._record_tool_result(
                    _tool_error(
                        call,
                        "truncated",
                        "Tool skipped because the model reply was truncated.",
                    ),
                    turn,
                )
        elif calls:
            try:
                await self._execute_tools(calls, turn)
            except asyncio.CancelledError:
                # _execute_tools has committed one ordered result per call.
                await self._checkpoint(turn, len(calls))
                raise
        else:
            outcome = _Outcome("completed", message.content)
        await self._checkpoint(turn, len(calls))
        return outcome

    async def _checkpoint(self, turn: int, call_count: int) -> None:
        if self._on_checkpoint is None:
            return
        end = len(self._history)
        checkpoint = TurnCheckpoint(
            self._run_id,
            turn,
            tuple(self._history[self._checkpoint_offset : end]),
            end,
            self._turn_usage,
            self._usage,
            call_count,
        )
        try:
            # A disconnect or deadline can arrive while a storage transaction commits.
            # Drain the hook before returning control to settlement or the next turn.
            pending = asyncio.ensure_future(self._on_checkpoint(checkpoint))
            interrupted = False
            while not pending.done():
                try:
                    await asyncio.shield(pending)
                except asyncio.CancelledError:
                    interrupted = True
            if pending.cancelled():
                raise _CheckpointError("Checkpoint hook was cancelled")
            pending.result()
        except Exception as exc:
            _logger.error(
                "Checkpoint failed on turn %d of run %s (%s)",
                turn,
                self._run_id,
                type(exc).__name__,
            )
            raise _CheckpointError from exc
        self._checkpoint_offset = end
        if interrupted:
            raise asyncio.CancelledError

    async def _read_reply(self, request: ModelRequest, turn: int) -> ModelReply | None:
        reply = None
        started = monotonic()
        error = None
        try:
            stream = self._provider.stream(request)
            try:
                async for event in stream:
                    if isinstance(event, (ModelTextDelta, ModelReply)):
                        if self._ttft_ms is None:
                            self._ttft_ms = (monotonic() - started) * 1000
                        self._stream_chunks += 1
                    self._check_abort()
                    if reply is not None:
                        raise ValueError("A model event followed the terminal reply")
                    if isinstance(event, ModelTextDelta):
                        self._emit("text_delta", turn=turn, delta=event.text)
                        self._check_abort()
                    elif isinstance(event, ModelReply):
                        reply = event
                        self._turn_model = event.model_name
                        if event.usage is not None:
                            self._turn_usage = event.usage
                            self._usage = (
                                self._usage + event.usage
                                if self._usage
                                else event.usage
                            )
                    else:
                        raise ValueError("Unexpected model event")
            finally:
                close = getattr(stream, "aclose", None)
                if close is not None:
                    await close()
        except (Exception, asyncio.CancelledError) as exc:
            if self._on_model_exchange is not None:
                error = f"{type(exc).__name__}: {exc}"
            raise
        finally:
            self._model_duration_ms = (monotonic() - started) * 1000
            if self._on_model_exchange is not None:
                await self._observe_exchange(request, turn, reply, error)
        return reply

    async def _observe_exchange(
        self,
        request: ModelRequest,
        turn: int,
        reply: ModelReply | None,
        error: str | None,
    ) -> None:
        try:
            protocol_error = _reply_error(reply) if reply else "model_stream_incomplete"
            message = (
                redact_message(reply.message) if reply and not protocol_error else None
            )
            observed = self._on_model_exchange(
                ModelExchange(
                    run_id=self._run_id,
                    turn=turn,
                    system_prompt_sha256=hashlib.sha256(
                        request.system_prompt.encode()
                    ).hexdigest(),
                    request_messages=tuple(
                        redact_message(msg) for msg in request.messages
                    ),
                    tools_count=len(request.tools),
                    reply_text=message.content if message else None,
                    tool_calls=message.tool_calls if message else (),
                    finish_reason=redact_text(reply.stop_reason)
                    if reply and isinstance(reply.stop_reason, str)
                    else None,
                    usage=self._turn_usage,
                    ttft_ms=self._ttft_ms,
                    model_duration_ms=self._model_duration_ms,
                    stream_chunks=self._stream_chunks,
                    error_detail=redact_text(error) if error else protocol_error,
                )
            )
            if inspect.isawaitable(observed):
                await observed
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
            _logger.warning("Model exchange observer cancelled")
        except Exception:
            _logger.warning("Model exchange observer failed")

    def _reserve_call(self, call: ToolCall) -> ToolResultMessage | None:
        if (
            self._max_tool_calls is not None
            and self._tool_calls >= self._max_tool_calls
        ):
            return _tool_error(
                call,
                "tool_call_limit",
                "Tool call budget exhausted. Answer using existing information.",
            )
        previous = self._errors.get(call.name)
        if (
            previous
            and self._max_errors is not None
            and previous[1] >= self._max_errors
        ):
            return _tool_error(
                call,
                "repeated_tool_error",
                f"Repeated {previous[0]}. Stop repeating this call, correct the arguments "
                "or explain the limitation.",
            )
        self._tool_calls += 1
        return None

    def _track_tool_result(self, name: str, result: ToolResultMessage) -> None:
        if result.is_error and result.error_code:
            code, count = self._errors.get(name, ("", 0))
            self._errors[name] = (
                result.error_code,
                count + 1 if code == result.error_code else 1,
            )
        else:
            self._errors.pop(name, None)

    async def _execute_tools(self, calls: tuple[ToolCall, ...], turn: int) -> None:
        settled = 0
        started: set[str] = set()
        results: dict[str, ToolResultMessage] = {}

        async def execute(call: ToolCall) -> None:
            self._check_abort()
            started.add(call.id)
            start = monotonic()
            try:
                results[call.id] = await self._executor.execute(call)
            finally:
                self._tool_intervals[call.id] = start, monotonic()

        try:
            while settled < len(calls):
                end = settled + 1
                if self._max_parallel_tools > 1 and self._executor.is_read_only(
                    calls[settled].name
                ):
                    names = {calls[settled].name}
                    while end < len(calls) and self._executor.is_read_only(
                        calls[end].name
                    ):
                        # A later call to the same tool must observe its predecessor's result.
                        if self._max_errors is not None and calls[end].name in names:
                            break
                        names.add(calls[end].name)
                        end += 1
                dispatch: list[ToolCall] = []
                for call in calls[settled:end]:
                    self._check_abort()
                    skipped = self._reserve_call(call)
                    if skipped is not None:
                        results[call.id] = skipped
                    else:
                        self._emit("tool_start", turn=turn, tool_call_id=call.id)
                        dispatch.append(call)
                if len(dispatch) == 1:
                    await execute(dispatch[0])
                elif dispatch:
                    self._check_abort()
                    await self._execute_parallel(dispatch, execute)
                for call in calls[settled:end]:
                    result = results.pop(call.id)
                    if self._max_errors is not None and call.id in started:
                        self._track_tool_result(call.name, result)
                    self._record_tool_result(result, turn)
                    settled += 1
        except asyncio.CancelledError:
            for call in calls[settled:]:
                result = results.get(call.id)
                if result is None:
                    if self._timed_out():
                        result = _tool_error(
                            call,
                            "run_timeout",
                            "Run deadline reached. Tool outcome unknown."
                            if call.id in started
                            else "Tool did not start before the run deadline.",
                        )
                    elif call.id in started:
                        result = _tool_error(
                            call,
                            "outcome_unknown",
                            "Tool was interrupted and its outcome is unknown.",
                        )
                    else:
                        result = _tool_error(
                            call,
                            "not_started",
                            "Tool did not start because the run was cancelled.",
                        )
                self._record_tool_result(result, turn)
            raise

    async def _execute_parallel(
        self,
        calls: list[ToolCall],
        execute: Callable[[ToolCall], Awaitable[None]],
    ) -> None:
        slots = asyncio.Semaphore(self._max_parallel_tools)

        async def limited(call: ToolCall) -> None:
            async with slots:
                await execute(call)

        pending: set[asyncio.Task[None]] = set()
        try:
            for call in calls:
                pending.add(asyncio.create_task(limited(call)))
            while pending:
                # wait() leaves children untouched if the worker is cancelled.
                done, pending = await asyncio.wait(
                    pending, return_when=asyncio.FIRST_COMPLETED
                )
                for task in done:
                    task.result()
        except asyncio.CancelledError:
            for task in pending:
                task.cancel()
            drained = asyncio.gather(*pending, return_exceptions=True)
            while not drained.done():
                try:
                    await asyncio.shield(drained)
                except asyncio.CancelledError:
                    continue
            raise

    def _record_tool_result(self, result: ToolResultMessage, turn: int) -> None:
        self._commit(result, turn=turn)
        self._emit(
            "tool_end",
            turn=turn,
            tool_call_id=result.tool_call_id,
            error_code=result.error_code,
            tool_interval=self._tool_intervals.pop(result.tool_call_id, None),
        )

    def _commit(self, message: Message, *, turn: int | None = None) -> None:
        self._history.append(message)
        tool_call_id = (
            message.tool_call_id if isinstance(message, ToolResultMessage) else None
        )
        self._emit(
            "message",
            turn=turn,
            tool_call_id=tool_call_id,
            message=_project_message(message),
        )

    def _emit(
        self,
        kind: RunEventKind,
        *,
        turn: int | None = None,
        tool_call_id: str | None = None,
        message: ModelMessage | None = None,
        delta: str | None = None,
        status: RunStatus | None = None,
        error_code: str | None = None,
        usage: ModelUsage | None = None,
        tool_interval: tuple[float, float] | None = None,
    ) -> None:
        if self._on_event is None:
            return
        self._sequence += 1
        event = RunEvent(
            kind,
            self._run_id,
            self._sequence,
            turn,
            tool_call_id,
            message,
            delta,
            status,
            error_code,
            usage,
            tool_interval=tool_interval,
            model_name=self._turn_model if kind == "turn_end" else None,
            ttft_ms=self._ttft_ms if kind == "turn_end" else None,
            model_duration_ms=self._model_duration_ms if kind == "turn_end" else None,
            stream_chunks=self._stream_chunks if kind == "turn_end" else 0,
            projection=self._projection if kind == "turn_end" else None,
        )
        try:
            self._on_event(event)
        except (Exception, asyncio.CancelledError):
            _logger.exception("Run event observer failed for %s", kind)


def _reply_error(reply: ModelReply) -> str | None:
    if reply.stop_reason not in ("stop", "tool_calls", "length"):
        return "invalid_stop_reason"
    message = reply.message
    if not isinstance(message, AssistantMessage) or not isinstance(message.content, str):
        return "invalid_assistant_message"
    if reply.stop_reason == "tool_calls" and not message.tool_calls:
        return "invalid_stop_reason"
    return _tool_call_error(message.tool_calls)


def _can_continue(history: Sequence[Message]) -> bool:
    if not history or not isinstance(history[-1], (UserMessage, ToolResultMessage)):
        return False
    try:
        _validate_history(history)
    except ValueError:
        return False
    return True
