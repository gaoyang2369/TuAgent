import asyncio
import json
import tempfile
import unittest
from collections.abc import AsyncIterator
from dataclasses import asdict
from importlib.util import find_spec
from pathlib import Path

from pydantic import BaseModel

from fakes import ScriptedModel
from tuagent import (
    Agent,
    AssistantMessage,
    ModelEvent,
    ModelReply,
    ModelRequest,
    ModelUsage,
    RunEvent,
    ToolCall,
    ToolContext,
    ToolOutput,
    ToolResultMessage,
    TraceRecorder,
    compose_event_handlers,
)
from tuagent.messages import _validate_history


class Args(BaseModel):
    pass


def batch(*names: str, usage: ModelUsage | None = None) -> ModelReply:
    return ModelReply(
        AssistantMessage(
            tool_calls=tuple(
                ToolCall(str(i), name, "{}") for i, name in enumerate(names)
            )
        ),
        "tool_calls",
        usage,
    )


def codes(agent: Agent) -> list[str | None]:
    _validate_history(agent.history)
    return [m.error_code for m in agent.history if isinstance(m, ToolResultMessage)]


async def ok(args: Args, ctx: ToolContext) -> ToolOutput:
    return ToolOutput("ok")


class HarnessTests(unittest.IsolatedAsyncioTestCase):
    async def test_usage_and_trace_across_runs_and_reused_call_ids(self) -> None:
        first = ModelUsage(3, 2, 5)
        last = ModelUsage(6, 1, 7)
        total = ModelUsage(9, 3, 12)
        model = ScriptedModel(
            batch("missing", usage=first),
            batch("ok"),
            ModelReply(AssistantMessage("answer"), usage=last),
            ModelReply(AssistantMessage("next")),
        )
        agent = Agent(model)
        agent.tools.register("ok", "ok", Args, ok)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "nested" / "trace.jsonl"
            trace = TraceRecorder(path)
            events: list[RunEvent] = []
            observe = compose_event_handlers(events.append, None, trace)
            result = await agent.run("question", on_event=observe)
            self.assertEqual(result.usage, total)
            self.assertEqual(events[-1].usage, total)
            self.assertEqual(
                [e.usage for e in events if e.kind == "turn_end"], [first, None, last]
            )
            self.assertIsNone((await agent.run("more", on_event=observe)).usage)
            rows = [
                json.loads(line)
                for line in path.read_text(encoding="utf8").splitlines()
            ]
            self.assertEqual(trace.runs(), rows)
            self.assertEqual([r["usage"] for r in rows], [asdict(total), None])
            self.assertEqual(len({r["run_id"] for r in rows}), 2)
            for turn, name in zip(rows[0]["turns"], ("missing", "ok")):
                (tool,) = turn["tools"]
                self.assertEqual(tool["name"], name)
                self.assertEqual(
                    tool["status"], "failed" if name == "missing" else "completed"
                )
                self.assertLessEqual(turn["start"], tool["start"])
                self.assertLessEqual(tool["end"], turn["end"])
                self.assertGreaterEqual(tool["duration_ms"], 0)
            summary = trace.summary()
            self.assertEqual(
                (summary["runs"], summary["turns"], summary["usage"]),
                (2, 4, asdict(total)),
            )
            self.assertEqual(
                summary["tools"]["missing"], {"calls": 1, "failures": 1, "timeouts": 0}
            )
        _validate_history(agent.history)

    @unittest.skipUnless(find_spec("openai"), "chat-completions extra unavailable")
    async def test_usage_on_empty_tail_and_choice_even_if_unsolicited(self) -> None:
        import httpx
        from openai import AsyncOpenAI
        from test_provider import _chunk, _sse
        from tuagent.providers import ChatCompletionsProvider

        usage = ModelUsage(10, 2, 12)
        for include in (True, False):

            def handle(request: httpx.Request) -> httpx.Response:
                body = json.loads(request.content)
                if include:
                    self.assertEqual(body["stream_options"], {"include_usage": True})
                else:
                    self.assertNotIn("stream_options", body)
                choice = {
                    "index": 0,
                    "delta": {"content": "ok"},
                    "finish_reason": "stop",
                }
                payload = {
                    "id": "test",
                    "object": "chat.completion.chunk",
                    "created": 1,
                    "model": "test",
                    "usage": asdict(usage),
                    "choices": [] if include else [choice],
                }
                frame = f"data: {json.dumps(payload)}\n\n".encode()
                return (
                    _sse(_chunk({"content": "ok"}, "stop"), frame)
                    if include
                    else _sse(frame)
                )

            async with AsyncOpenAI(
                api_key="fixture",
                http_client=httpx.AsyncClient(transport=httpx.MockTransport(handle)),
            ) as client:
                with self.assertRaises(ValueError):
                    ChatCompletionsProvider(
                        "m",
                        client=client,
                        include_usage=include,
                        extra_body={"stream_options": {}},
                    )
                agent = Agent(
                    ChatCompletionsProvider("m", client=client, include_usage=include)
                )
                result = await agent.run("test")
                self.assertEqual((result.text, result.usage), ("ok", usage))
                _validate_history(agent.history)

    async def test_timeout_precedence_and_continuation(self) -> None:
        model = ScriptedModel(
            batch("slow", "ok"),
            ModelReply(AssistantMessage("done")),
            ModelReply(AssistantMessage("next")),
        )
        agent = Agent(model, tool_timeout=5)

        async def slow(args: Args, ctx: ToolContext) -> ToolOutput:
            await asyncio.sleep(3)
            return ToolOutput("late")

        agent.tools.register("slow", "slow", Args, slow, timeout_seconds=0.02)
        agent.tools.register("ok", "ok", Args, ok)
        trace = TraceRecorder()
        with self.assertLogs("tuagent.tools.executor", "WARNING"):
            result = await asyncio.wait_for(agent.run("both", on_event=trace), 2)
        self.assertEqual(result.status, "completed")
        self.assertEqual(codes(agent), ["tool_timeout", None])
        self.assertEqual(trace.summary()["tools"]["slow"]["timeouts"], 1)
        self.assertFalse(hasattr(model.requests[0].tools[0], "timeout_seconds"))
        self.assertEqual((await agent.run("again")).text, "next")
        _validate_history(agent.history)

    async def test_external_cancellation_with_timeout_enabled(self) -> None:
        ready = asyncio.Event()

        async def wait(args: Args, ctx: ToolContext) -> ToolOutput:
            ready.set()
            await asyncio.Future()
            return ToolOutput("unused")

        agent = Agent(
            ScriptedModel(batch("wait", "wait")), tool_timeout=5, max_run_seconds=10
        )
        agent.tools.register("wait", "wait", Args, wait)
        task = asyncio.create_task(agent.run("start"))
        await asyncio.wait_for(ready.wait(), 2)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(codes(agent), ["outcome_unknown", "not_started"])

    async def test_default_tool_timeout_only_interrupts_its_handler(self) -> None:
        async def wait(args: Args, ctx: ToolContext) -> ToolOutput:
            await asyncio.Future()
            return ToolOutput("unreachable")

        agent = Agent(
            ScriptedModel(batch("wait", "ok"), ModelReply(AssistantMessage("done"))),
            tool_timeout=0.02,
        )
        agent.tools.register("wait", "wait", Args, wait)
        agent.tools.register("ok", "ok", Args, ok)
        with self.assertLogs("tuagent.tools.executor", "WARNING"):
            self.assertEqual((await asyncio.wait_for(agent.run("go"), 2)).text, "done")
        self.assertEqual(codes(agent), ["tool_timeout", None])

    async def test_run_deadline_in_parallel_batch(self) -> None:
        started: list[str] = []

        async def wait(args: Args, ctx: ToolContext) -> ToolOutput:
            started.append(ctx.tool_call_id)
            await asyncio.Future()
            return ToolOutput("unused")

        agent = Agent(
            ScriptedModel(
                batch("wait", "wait", "wait", "ok"),
                ModelReply(AssistantMessage("next")),
            ),
            tool_timeout=10,
            max_run_seconds=0.05,
            max_parallel_tools=2,
        )
        agent.tools.register("wait", "wait", Args, wait, read_only=True)
        agent.tools.register("ok", "ok", Args, ok)
        result = await asyncio.wait_for(agent.run("start"), 2)
        self.assertEqual((result.status, result.error_code), ("failed", "run_timeout"))
        self.assertEqual(started, ["0", "1"])
        self.assertEqual(codes(agent), ["run_timeout"] * 4)
        self.assertEqual((await agent.continue_run()).text, "next")
        _validate_history(agent.history)

    async def test_deadline_while_reading_model_and_before_dispatch(self) -> None:
        class SlowModel:
            async def stream(self, request: ModelRequest) -> AsyncIterator[ModelEvent]:
                await asyncio.sleep(5)
                yield ModelReply(AssistantMessage("late"))

        agent = Agent(SlowModel(), max_run_seconds=0.02)
        self.assertEqual(
            (await asyncio.wait_for(agent.run("q"), 1)).error_code, "run_timeout"
        )
        _validate_history(agent.history)
        model = ScriptedModel()
        agent = Agent(model, max_run_seconds=1e-12)
        self.assertEqual((await agent.run("q")).error_code, "run_timeout")
        self.assertEqual(model.requests, [])
        _validate_history(agent.history)

    async def test_tool_call_budget_across_batches(self) -> None:
        started: list[str] = []

        async def read(args: Args, ctx: ToolContext) -> ToolOutput:
            started.append(ctx.tool_call_id)
            return ToolOutput("read")

        agent = Agent(
            ScriptedModel(
                batch("read"),
                batch("read", "read", "read"),
                ModelReply(AssistantMessage("done")),
            ),
            max_tool_calls=2,
        )
        agent.tools.register("read", "read", Args, read, read_only=True)
        result = await agent.run("start")
        self.assertEqual(result.text, "done")
        self.assertEqual(started, ["0", "0"])
        self.assertEqual(
            codes(agent), [None, None, "tool_call_limit", "tool_call_limit"]
        )

    async def test_error_streak_reset_and_short_circuit(self) -> None:
        replies = iter([True, False, True, True])

        async def work(args: Args, ctx: ToolContext) -> ToolOutput:
            return ToolOutput("reply", is_error=next(replies))

        agent = Agent(
            ScriptedModel(batch(*["work"] * 5), ModelReply(AssistantMessage("done"))),
            max_consecutive_tool_errors=2,
        )
        agent.tools.register("work", "work", Args, work, read_only=True)
        self.assertEqual((await agent.run("start")).status, "completed")
        self.assertEqual(
            codes(agent),
            [
                "tool_reported_error",
                None,
                "tool_reported_error",
                "tool_reported_error",
                "repeated_tool_error",
            ],
        )

    async def test_other_tools_success_does_not_reset_error_streak(self) -> None:
        attempts = 0

        async def fail(args: Args, ctx: ToolContext) -> ToolOutput:
            nonlocal attempts
            attempts += 1
            return ToolOutput("failed", is_error=True)

        model = ScriptedModel(
            batch("ok", "fail"), batch("ok", "fail"), batch("ok", "fail"),
            ModelReply(AssistantMessage("done")),
        )
        agent = Agent(model, max_consecutive_tool_errors=2)
        agent.tools.register("ok", "ok", Args, ok)
        agent.tools.register("fail", "always fails", Args, fail)
        self.assertEqual((await agent.run("start")).status, "completed")
        self.assertEqual(codes(agent), [
            None, "tool_reported_error", None, "tool_reported_error", None, "repeated_tool_error",
        ])
        self.assertEqual(attempts, 2)

    def test_invalid_limits(self) -> None:
        for name in (
            "tool_timeout",
            "max_run_seconds",
            "max_tool_calls",
            "max_consecutive_tool_errors",
        ):
            for bad in (0, -1, True, float("nan"), float("inf")):
                with self.subTest(name=name, value=bad), self.assertRaises(ValueError):
                    Agent(ScriptedModel(), **{name: bad})
