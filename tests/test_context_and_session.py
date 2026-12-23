import asyncio
import json
import os
import unittest
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fakes import ScriptedModel
from test_telemetry import BASE, OVERVOLTAGE, MemorySource, sample
from tuagent.telemetry import register_telemetry_tools
from tuagent import (
    Agent,
    AssistantMessage,
    JsonlSessionStore,
    ModelReply,
    ModelToolResult,
    SessionError,
    ToolCall,
    ToolResultMessage,
    UserMessage,
    compact_tool_results,
)


def history():
    call = ToolCall("测点", "read", '{"字段":"温度"}')
    return (
        UserMessage("检查温度"),
        AssistantMessage("读取", (call,)),
        ToolResultMessage(call.id, "未覆盖", True, "no_data", {"时段": [1, 2]}),
    )


class ContextTests(unittest.IsolatedAsyncioTestCase):
    def test_compaction_watermark_counts_text_arguments_and_tool_results(self) -> None:
        content = "温度" * 100
        arguments = '{"field":"温度"}'
        messages = (
            UserMessage("诊断"),
            AssistantMessage("取证", (
                ToolCall("skill", "load_skill", "{}"),
                ToolCall("old", "query_telemetry", arguments),
            )),
            ModelToolResult("skill", content, False),
            ModelToolResult("old", content, False),
            AssistantMessage(tool_calls=(ToolCall("new", "query_telemetry", "{}"),)),
            ModelToolResult("new", content, False),
        )
        size = len("诊断取证") + len(arguments) + 2 * len("{}") + 3 * len(content)
        options = dict(keep_recent_turns=1, max_chars=80, preserve_tools=("load_skill",))
        for watermark in (size, size + 1):
            with self.subTest(watermark=watermark):
                self.assertIs(compact_tool_results(trigger_chars=watermark, **options)(messages), messages)
        result = compact_tool_results(trigger_chars=size - 1, **options)(messages)
        self.assertEqual(result[:3], messages[:3])
        self.assertEqual(result[4:], messages[4:])
        self.assertIn("compacted from 200 characters", result[3].content)
        self.assertLessEqual(len(result[3].content), 80)

    def test_invalid_compaction_watermark(self) -> None:
        for value in (0, -1, True, False):
            with self.subTest(value=value), self.assertRaises(ValueError):
                compact_tool_results(trigger_chars=value)

    def test_preserve_tools_is_scoped_to_each_assistant_batch(self) -> None:
        content = "说明" * 200
        messages = tuple(
            message
            for name in ("load_skill", "query_telemetry")
            for message in (
                AssistantMessage(tool_calls=(ToolCall("reused", name, "{}"),)),
                ModelToolResult("reused", content, False),
            )
        )
        compact = compact_tool_results(
            keep_recent_turns=0, max_chars=80, preserve_tools=("load_skill",)
        )
        result = compact(messages)
        self.assertEqual(result[:3], messages[:3])
        self.assertIn("compacted", result[-1].content)

    async def test_real_types_in_telemetry_history_are_json_safe(self) -> None:
        source = MemorySource()
        source.data[OVERVOLTAGE] = [
            sample(0, dc_voltage=Decimal("557.25"), create_time=datetime(2026, 1, 2))
        ]
        args = {"table_name": OVERVOLTAGE, "fields": ["dc_voltage", "create_time"]}
        call = ToolCall("r", "query_telemetry", json.dumps(args))
        agent = Agent(
            ScriptedModel(
                ModelReply(AssistantMessage(tool_calls=(call,))),
                ModelReply(AssistantMessage("ok")),
            )
        )
        register_telemetry_tools(agent.tools, source=source, clock_ms=lambda: BASE + 1)
        await agent.run("读取")
        receipt = agent.history[-2]
        assert isinstance(receipt, ToolResultMessage)
        self.assertFalse(receipt.is_error, receipt.content)
        self.assertEqual(
            receipt.details["data"][0]["values"],
            {"dc_voltage": 557.25, "create_time": "2026-01-02T00:00:00.000+08:00"},
        )
        with TemporaryDirectory() as tmp:
            store = JsonlSessionStore(Path(tmp) / "session.jsonl")
            store.save(agent.history)
            self.assertEqual(store.load(), agent.history)

    async def test_sync_async_transforms_only_change_requests(self):
        for asynchronous in (False, True):
            with self.subTest(asynchronous=asynchronous):
                seen = []

                def transform(messages):
                    seen.append(messages)
                    return [UserMessage("转换"), *messages[1:]]

                async def async_transform(messages):
                    await asyncio.sleep(0)
                    return transform(messages)

                answer = ModelReply(AssistantMessage("已读取"))
                model = ScriptedModel(answer, answer)
                initial = history()
                agent = Agent(
                    model,
                    history=initial,
                    transform_context=async_transform if asynchronous else transform,
                )
                self.assertEqual((await agent.continue_run()).status, "completed")
                await agent.run("下一问")
                self.assertEqual(len(seen), 2)
                self.assertEqual(seen[0][-1], ModelToolResult("测点", "未覆盖", True))
                for request in model.requests:
                    self.assertEqual(request.messages[0], UserMessage("转换"))
                self.assertEqual(agent.history[:3], initial)
                self.assertEqual(seen[1][0], UserMessage("检查温度"))

    async def test_bad_transform_is_observable_and_recoverable(self):
        def broken(messages):
            raise RuntimeError("transform failed")

        for hook in (
            broken,
            lambda _: "invalid",
            lambda _: [history()[-1]],
            lambda _: [UserMessage(42)],
            lambda messages: messages[:-1],
            lambda messages: messages[2:],
        ):
            with self.subTest(hook=hook):
                model = ScriptedModel()
                agent = Agent(model, history=history(), transform_context=hook)
                with self.assertLogs("tuagent.loop", level="ERROR") as logs:
                    result = await agent.continue_run()
                self.assertIsNotNone(logs.records[0].exc_info)
                self.assertEqual(
                    (result.status, result.error_code),
                    ("failed", "context_transform_error"),
                )
                self.assertEqual(agent.history, history())
                self.assertFalse(model.requests)

    def test_compaction_counts_batches_and_preserves_pairs(self):
        calls = (ToolCall("1", "read", "{}"), ToolCall("2", "read", "{}"))
        assistant = AssistantMessage(tool_calls=calls)
        old = ModelToolResult("1", "甲" * 200, True)
        brief = ModelToolResult("2", "乙", False)
        recent = ModelToolResult("1", "丙" * 300, False)
        messages = (
            UserMessage("问"),
            assistant,
            old,
            brief,
            AssistantMessage("答"),
            UserMessage("再问"),
            AssistantMessage(tool_calls=calls[:1]),
            recent,
        )
        output = compact_tool_results(keep_recent_turns=1, max_chars=50)(messages)
        self.assertEqual(len(output), len(messages))
        self.assertEqual(output[:2] + output[3:], messages[:2] + messages[3:])
        self.assertTrue(output[2].content.startswith("甲"))
        self.assertIn("200", output[2].content)
        self.assertLessEqual(len(output[2].content), 50)
        self.assertEqual((output[2].tool_call_id, output[2].is_error), ("1", True))
        self.assertEqual(compact_tool_results()(messages), messages)
        self.assertNotEqual(
            compact_tool_results(keep_recent_turns=0, max_chars=50)(messages)[-1],
            recent,
        )


class SessionTests(unittest.IsolatedAsyncioTestCase):
    async def test_atomic_round_trip_and_resume_at_both_boundaries(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "session.jsonl"
            store = JsonlSessionStore(path)
            self.assertEqual(store.load(), ())
            initial = history()
            replace = os.replace

            def busy_once(source, target):
                if not blocked:
                    blocked.append(True)
                    raise PermissionError("sharing violation")
                replace(source, target)

            blocked = []
            with patch("tuagent.session.os.replace", side_effect=busy_once) as retry:
                store.save(initial)
            self.assertEqual(retry.call_count, 2)
            self.assertEqual(store.load(), initial)
            old = path.read_bytes()
            for failure in ("encoding", "replacement"):
                with self.subTest(failure=failure), self.assertRaises(SessionError):
                    if failure == "encoding":
                        store.save(
                            (
                                *initial[:2],
                                ToolResultMessage("测点", "bad", details=object()),
                            )
                        )
                    else:
                        with patch("tuagent.session.os.replace", side_effect=OSError):
                            store.save(())
                self.assertEqual(path.read_bytes(), old)
                self.assertEqual(list(path.parent.iterdir()), [path])
            answer = ModelReply(AssistantMessage("已恢复"))
            model = ScriptedModel(answer, answer)
            loaded = store.load()
            agent = Agent(model, history=loaded)
            loaded[-1].details["时段"].append(3)
            self.assertEqual(agent.history, initial)
            self.assertEqual((await agent.continue_run()).status, "completed")
            self.assertEqual(
                model.requests[0].messages[-1], ModelToolResult("测点", "未覆盖", True)
            )
            await agent.run("追问")
            store.save(agent.history)
            other = Agent(ScriptedModel(answer), history=store.load())
            self.assertEqual(other.history, agent.history)
            self.assertEqual((await other.run("下一轮")).status, "completed")

    def test_corrupt_files_and_invalid_restored_history(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "session"
            header = '{"type":"header","version":1}\n'
            for data in (
                "",
                "{",
                header.replace(":1", ":true"),
                header.replace(":1", ":2"),
                header + "{}",
                header + '{"type":"user"}',
                header
                + json.dumps(
                    {"type": "assistant", "content": "", "tool_calls": ["bad"]}
                ),
                header + '{"type":"other"}',
            ):
                with self.subTest(data=data):
                    path.write_text(data, encoding="utf-8")
                    with self.assertRaises(SessionError):
                        JsonlSessionStore(path).load()
        user, assistant, receipt = history()
        for invalid in (
            (object(),),
            (receipt,),
            (user, assistant),
            (assistant, user, receipt),
            (assistant, ToolResultMessage("wrong", "")),
            (UserMessage(None),),
        ):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                Agent(ScriptedModel(), history=invalid)
