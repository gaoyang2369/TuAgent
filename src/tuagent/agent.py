import asyncio
from collections.abc import Sequence
from copy import deepcopy
from typing import Any

from ._limits import positive_count, positive_seconds
from .context import TokenBudgetCompactor
from .events import EventHandler
from .loop import TurnCheckpointHook, _RunLoop, _can_continue
from .messages import Message, RunResult, UserMessage, _validate_history
from .model import ContextTransform, ModelExchangeHook, ModelProvider
from .tools import ToolExecutor, ToolRegistry


class Agent:
    """Run asynchronous conversations with one in-memory history per agent."""

    def __init__(
        self,
        provider: ModelProvider,
        *,
        system_prompt: str = "",
        tools: ToolRegistry | None = None,
        context: Any = None,
        max_turns: int = 16,
        transform_context: ContextTransform | TokenBudgetCompactor | None = None,
        max_parallel_tools: int = 4,
        history: Sequence[Message] | None = None,
        tool_timeout: float | None = None,
        max_run_seconds: float | None = None,
        max_tool_calls: int | None = None,
        max_total_tokens: int | None = None,
        max_consecutive_tool_errors: int | None = None,
    ) -> None:
        if type(max_turns) is not int or max_turns < 1:
            raise ValueError("max_turns must be a positive integer")
        if type(max_parallel_tools) is not int or max_parallel_tools < 1:
            raise ValueError("max_parallel_tools must be a positive integer")

        self.tools = tools if tools is not None else ToolRegistry()
        self._provider = provider
        self._system_prompt = system_prompt
        self._context = context
        self._max_turns = max_turns
        self._transform_context = transform_context
        self._max_parallel_tools = max_parallel_tools
        self._tool_timeout = positive_seconds("tool_timeout", tool_timeout)
        self._max_run_seconds = positive_seconds("max_run_seconds", max_run_seconds)
        self._max_tool_calls = positive_count("max_tool_calls", max_tool_calls)
        self._max_total_tokens = positive_count("max_total_tokens", max_total_tokens)
        self._max_consecutive_tool_errors = positive_count(
            "max_consecutive_tool_errors", max_consecutive_tool_errors
        )
        self._active_run: _RunLoop | None = None
        self._history: list[Message] = []
        if history is not None:
            self.replace_history(history)

    @property
    def history(self) -> tuple[Message, ...]:
        return tuple(self._history)

    def replace_history(self, history: Sequence[Message]) -> None:
        """Restore or reset an idle agent's conversation."""
        if self._active_run is not None:
            raise RuntimeError("Cannot replace history during a run")
        messages = list(history)
        _validate_history(messages)
        self._history = deepcopy(messages)

    def tool_executor(self) -> ToolExecutor:
        """Snapshot this agent's tools with its application context."""
        return ToolExecutor(
            self.tools, context=self._context, default_timeout=self._tool_timeout
        )

    async def run(
        self,
        text: str,
        *,
        on_event: EventHandler | None = None,
        on_checkpoint: TurnCheckpointHook | None = None,
        on_model_exchange: ModelExchangeHook | None = None,
    ) -> RunResult:
        """Append a user message and run, optionally notifying a synchronous observer."""
        return await self._run(UserMessage(text), on_event, on_checkpoint, on_model_exchange)

    def abort(self) -> None:
        """Request cancellation of the active run from the agent's event loop."""
        if self._active_run is not None:
            self._active_run.abort()

    async def continue_run(
        self,
        *,
        on_event: EventHandler | None = None,
        on_checkpoint: TurnCheckpointHook | None = None,
        on_model_exchange: ModelExchangeHook | None = None,
    ) -> RunResult:
        """Resume after a user message or a settled batch of tool results."""
        return await self._run(None, on_event, on_checkpoint, on_model_exchange)

    async def _run(
        self,
        user_message: UserMessage | None,
        on_event: EventHandler | None,
        on_checkpoint: TurnCheckpointHook | None,
        on_model_exchange: ModelExchangeHook | None,
    ) -> RunResult:
        if self._active_run is not None:
            raise RuntimeError("This agent already has a run in progress")
        if user_message is None and not _can_continue(self._history):
            raise RuntimeError(
                "Continuation requires a user message or settled tool results"
            )

        run = _RunLoop(
            self._provider,
            self._history,
            system_prompt=self._system_prompt,
            executor=self.tool_executor(),
            max_turns=self._max_turns,
            transform_context=self._transform_context,
            max_parallel_tools=self._max_parallel_tools,
            on_event=on_event,
            on_checkpoint=on_checkpoint,
            on_model_exchange=on_model_exchange,
            max_run_seconds=self._max_run_seconds,
            max_tool_calls=self._max_tool_calls,
            max_total_tokens=self._max_total_tokens,
            max_consecutive_tool_errors=self._max_consecutive_tool_errors,
        )
        self._active_run = run
        try:
            worker = asyncio.create_task(run.execute(user_message))
            try:
                return await asyncio.shield(worker)
            except asyncio.CancelledError:
                run.abort()
                # Repeated cancels of the caller must still allow the worker to settle the batch.
                while not worker.done():
                    try:
                        await asyncio.shield(worker)
                    except asyncio.CancelledError:
                        continue
                raise
        finally:
            self._active_run = None
