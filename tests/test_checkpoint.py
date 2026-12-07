import asyncio
import unittest

from pydantic import BaseModel

from fakes import ScriptedModel
from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ModelUsage,
    ToolCall,
    ToolRegistry,
    TurnCheckpoint,
    UserMessage,
)
from tuagent.loop import _can_continue


class Empty(BaseModel):
    pass


class CheckpointTests(unittest.IsolatedAsyncioTestCase):
    async def test_multi_turn_slices_usage_and_order(self):
        points = []
        usage = ModelUsage(2, 1, 3)
        calls = (ToolCall("a", "missing", "{}"), ToolCall("b", "missing", "{}"))

        def final(_request):
            self.assertEqual(len(points), 1)
            return ModelReply(AssistantMessage("done"), usage=usage)

        old = UserMessage("old")
        agent = Agent(
            ScriptedModel(
                ModelReply(AssistantMessage(tool_calls=calls), "tool_calls", usage),
                final,
            ),
            history=[old],
        )

        async def save(point):
            await asyncio.sleep(0)
            points.append(point)

        result = await agent.run("new", on_checkpoint=save)
        self.assertEqual(result.status, "completed")
        first, second = points
        self.assertIsInstance(first, TurnCheckpoint)
        self.assertEqual(first.run_id, second.run_id)
        self.assertEqual(
            (first.turn, first.total_history_len, first.tool_calls_in_turn), (1, 5, 2)
        )
        self.assertEqual(first.committed_messages[0], UserMessage("new"))
        self.assertTrue(_can_continue((old, *first.committed_messages)))
        self.assertEqual(second.committed_messages, (AssistantMessage("done"),))
        self.assertEqual(
            (second.turn, second.total_history_len, second.tool_calls_in_turn),
            (2, 6, 0),
        )
        self.assertEqual(second.turn_usage, usage)
        self.assertEqual(second.cumulative_usage, usage + usage)
        self.assertEqual(
            result.messages, first.committed_messages + second.committed_messages
        )

    async def test_abort_and_deadline_checkpoint_paired_results(self):
        for timeout in (False, True):
            with self.subTest(timeout=timeout):
                entered = asyncio.Event()

                async def wait(args, ctx):
                    entered.set()
                    await asyncio.Event().wait()

                registry = ToolRegistry()
                registry.register("wait", "wait", Empty, wait)
                calls = tuple(ToolCall(i, "wait", "{}") for i in ("1", "2"))
                agent = Agent(
                    ScriptedModel(ModelReply(AssistantMessage(tool_calls=calls))),
                    tools=registry,
                    max_run_seconds=0.1 if timeout else None,
                )
                points = []

                async def save(point):
                    points.append(point)

                task = asyncio.create_task(agent.run("wait", on_checkpoint=save))
                await asyncio.wait_for(entered.wait(), 2)
                if not timeout:
                    agent.abort()
                result = await asyncio.wait_for(task, 2)
                (point,) = points
                self.assertEqual(point.committed_messages, result.messages)
                self.assertEqual(
                    [m.error_code for m in result.messages[-2:]],
                    ["run_timeout"] * 2
                    if timeout
                    else ["outcome_unknown", "not_started"],
                )
                self.assertTrue(_can_continue(point.committed_messages))

    async def test_hook_error_stops_before_next_request_and_allows_continuation(self):
        model = ScriptedModel(
            ModelReply(AssistantMessage(tool_calls=(ToolCall("1", "missing", "{}"),))),
            ModelReply(AssistantMessage("resumed")),
        )
        agent = Agent(model)

        async def fail(_):
            raise OSError("storage unavailable")

        with self.assertLogs("tuagent.loop", "ERROR"):
            result = await agent.run("start", on_checkpoint=fail)
        self.assertEqual(
            (result.status, result.error_code, len(model.requests)),
            ("failed", "checkpoint_error", 1),
        )
        self.assertTrue(_can_continue(agent.history))
        points = []

        async def save(point):
            points.append(point)

        self.assertEqual((await agent.continue_run(on_checkpoint=save)).text, "resumed")
        self.assertEqual(points[0].committed_messages, (AssistantMessage("resumed"),))

    async def test_abort_while_hook_is_committing_waits_for_callback(self):
        entered, release = asyncio.Event(), asyncio.Event()
        agent = Agent(ScriptedModel(ModelReply(AssistantMessage("final"))))

        async def save(_):
            entered.set()
            await release.wait()

        task = asyncio.create_task(agent.run("start", on_checkpoint=save))
        await asyncio.wait_for(entered.wait(), 2)
        agent.abort()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release.set()
        self.assertEqual((await asyncio.wait_for(task, 2)).status, "cancelled")
