import asyncio
import unittest

from pydantic import BaseModel

from fakes import ScriptedModel
from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ToolCall,
    ToolOutput,
    ToolResultMessage,
)


class Args(BaseModel):
    pass


def batch(*names):
    return ModelReply(
        AssistantMessage(
            tool_calls=tuple(
                ToolCall(str(i), name, "{}") for i, name in enumerate(names)
            )
        )
    )


class ParallelToolTests(unittest.IsolatedAsyncioTestCase):
    async def test_overlap_barriers_and_ordered_commit(self):
        reply = batch("read", "read", "write", "read", "missing", "read")
        model = ScriptedModel(reply, ModelReply(AssistantMessage("done")))
        agent = Agent(model)
        events = []
        completed = []
        second = asyncio.Event()

        async def tool(args, ctx):
            if ctx.tool_call_id == "0":
                await second.wait()
            elif ctx.tool_call_id == "1":
                second.set()
            completed.append(ctx.tool_call_id)
            return ToolOutput(ctx.tool_call_id)

        agent.tools.register("read", "read", Args, tool, read_only=True)
        agent.tools.register("write", "write", Args, tool)
        result = await asyncio.wait_for(agent.run("run", on_event=events.append), 3)
        self.assertEqual(result.status, "completed")
        self.assertEqual(completed, ["1", "0", "2", "3", "5"])
        ids = [str(i) for i in range(6)]
        receipts = [msg for msg in agent.history if isinstance(msg, ToolResultMessage)]
        self.assertEqual([msg.tool_call_id for msg in receipts], ids)
        self.assertEqual(receipts[4].error_code, "unknown_tool")
        self.assertEqual(
            [(e.kind, e.tool_call_id) for e in events if e.kind.startswith("tool_")],
            [
                ("tool_start", "0"),
                ("tool_start", "1"),
                ("tool_end", "0"),
                ("tool_end", "1"),
                *((kind, i) for i in ids[2:] for kind in ("tool_start", "tool_end")),
            ],
        )
        self.assertFalse(hasattr(model.requests[0].tools[0], "read_only"))

    async def test_abort_and_repeated_caller_cancel_settle_entire_batch(self):
        for external in (False, True):
            with self.subTest(external=external):
                model = ScriptedModel(
                    batch("read", "read", "read", "read", "write"),
                    ModelReply(AssistantMessage("resumed")),
                )
                agent = Agent(model, max_parallel_tools=2)
                active = asyncio.Event()
                cleaning = asyncio.Event()
                release = asyncio.Event()
                started = []
                cleaned = []
                events = []

                async def tool(args, ctx):
                    started.append(ctx.tool_call_id)
                    if ctx.tool_call_id == "0":
                        return ToolOutput("confirmed")
                    if ctx.tool_call_id == "2":
                        active.set()
                    try:
                        await asyncio.Future()
                    finally:
                        cleaning.set()
                        await release.wait()
                        cleaned.append(ctx.tool_call_id)

                agent.tools.register("read", "read", Args, tool, read_only=True)
                agent.tools.register("write", "write", Args, tool)
                run = asyncio.create_task(agent.run("start", on_event=events.append))
                try:
                    await asyncio.wait_for(active.wait(), 3)
                    if external:
                        run.cancel()
                    else:
                        agent.abort()
                    await asyncio.wait_for(cleaning.wait(), 3)
                    if external:
                        run.cancel()
                finally:
                    release.set()
                if external:
                    with self.assertRaises(asyncio.CancelledError):
                        await asyncio.wait_for(run, 3)
                else:
                    self.assertEqual(
                        (await asyncio.wait_for(run, 3)).status, "cancelled"
                    )
                self.assertCountEqual(cleaned, ["1", "2"])
                self.assertEqual(started, ["0", "1", "2"])
                receipts = agent.history[2:]
                self.assertEqual(receipts[0], ToolResultMessage("0", "confirmed"))
                self.assertEqual(
                    [r.error_code for r in receipts[1:]],
                    [
                        "outcome_unknown",
                        "outcome_unknown",
                        "not_started",
                        "not_started",
                    ],
                )
                self.assertEqual(
                    [e.tool_call_id for e in events if e.kind == "tool_end"],
                    ["0", "1", "2", "3", "4"],
                )
                self.assertEqual((await agent.continue_run()).text, "resumed")
                self.assertEqual(started, ["0", "1", "2"])

    async def test_abort_from_start_observer_prevents_dispatch(self):
        agent = Agent(ScriptedModel(batch("read", "read", "read")))
        started = []

        async def read(args, ctx):
            started.append(ctx.tool_call_id)
            return ToolOutput("read")

        def observe(event):
            if event.kind == "tool_start" and event.tool_call_id == "1":
                agent.abort()

        agent.tools.register("read", "read", Args, read, read_only=True)
        self.assertEqual(
            (await agent.run("read", on_event=observe)).status, "cancelled"
        )
        self.assertEqual(started, [])
        self.assertEqual([r.error_code for r in agent.history[2:]], ["not_started"] * 3)

    async def test_single_slot_keeps_serial_start_and_end(self):
        for invalid in (0, -1, True, 2.5):
            with self.assertRaises(ValueError):
                Agent(ScriptedModel(), max_parallel_tools=invalid)
        agent = Agent(
            ScriptedModel(batch("read", "read"), ModelReply(AssistantMessage("ok"))),
            max_parallel_tools=1,
        )
        events = []

        async def read(args, ctx):
            return ToolOutput("read")

        agent.tools.register("read", "read", Args, read, read_only=True)
        await agent.run("read", on_event=events.append)
        self.assertEqual(
            [e.kind for e in events if e.kind.startswith("tool_")],
            ["tool_start", "tool_end", "tool_start", "tool_end"],
        )
