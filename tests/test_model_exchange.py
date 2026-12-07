import hashlib
import json
import unittest
from unittest.mock import patch

from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ModelTextDelta,
    ModelUsage,
    ToolCall,
    TraceRecorder,
    UserMessage,
)


class ModelExchangeTests(unittest.IsolatedAsyncioTestCase):
    async def test_compressed_request_and_stream_clock(self):
        now = [0.0]
        requests, exchanges = [], []
        usage = ModelUsage(7, 2, 9)

        def transform(messages):
            now[0] += 10
            return (UserMessage("compressed"),)

        class Provider:
            async def stream(self, request):
                requests.append(request)
                now[0] += 0.125
                yield ModelTextDelta("ok")
                now[0] += 0.375
                yield ModelReply(AssistantMessage("ok"), usage=usage)

        trace = TraceRecorder()
        agent = Agent(
            Provider(), system_prompt="instructions", transform_context=transform
        )
        with patch("tuagent.loop.monotonic", side_effect=lambda: now[0]):
            result = await agent.run(
                "original", on_model_exchange=exchanges.append, on_event=trace
            )
        self.assertEqual(result.status, "completed")
        [exchange] = exchanges
        [turn] = trace.runs()[0]["turns"]
        self.assertEqual(exchange.request_messages, requests[0].messages)
        self.assertEqual(exchange.request_messages[0].content, "compressed")
        self.assertEqual(agent.history[0].content, "original")
        self.assertEqual(
            exchange.system_prompt_sha256, hashlib.sha256(b"instructions").hexdigest()
        )
        self.assertEqual(
            (exchange.reply_text, exchange.usage, exchange.finish_reason),
            ("ok", usage, "stop"),
        )
        for key, value in (
            ("ttft_ms", 125),
            ("model_duration_ms", 500),
            ("stream_chunks", 2),
        ):
            self.assertEqual(getattr(exchange, key), value)
            self.assertEqual(turn[key], value)

    async def test_reply_only_incomplete_and_provider_failure(self):
        for mode in ("reply", "empty", "failure"):
            with self.subTest(mode=mode):

                class Provider:
                    async def stream(self, request):
                        if mode == "failure":
                            raise RuntimeError("api_key=sample-private-key")
                        if mode == "reply":
                            yield ModelReply(AssistantMessage("reply"))

                exchanges = []
                agent = Agent(Provider(), history=(UserMessage("old"),))
                await agent.continue_run(on_model_exchange=exchanges.append)
                [exchange] = exchanges
                self.assertEqual(exchange.stream_chunks, int(mode == "reply"))
                self.assertEqual(exchange.ttft_ms is None, mode != "reply")
                self.assertEqual(
                    exchange.error_detail,
                    {
                        "reply": None,
                        "empty": "model_stream_incomplete",
                        "failure": "RuntimeError: api_key=[REDACTED]",
                    }[mode],
                )

    async def test_disabled_hook_skips_exchange_construction(self):
        class Provider:
            async def stream(self, request):
                yield ModelReply(AssistantMessage("ok"))

        with (
            patch("tuagent.loop.hashlib.sha256") as digest,
            patch("tuagent.loop.redact_message") as redact,
        ):
            self.assertEqual((await Agent(Provider()).run("test")).status, "completed")
        digest.assert_not_called()
        redact.assert_not_called()

    async def test_observer_redacts_nested_tool_arguments_and_preserves_history(self):
        arguments = '{"options": {"api_key": "fixture-call-key"}}'
        call = ToolCall("call-1", "lookup", arguments)
        prompt = '前文 {"password": ["fixture-input", {"nested": "another-secret"}]} 保留后文'

        class Provider:
            async def stream(self, request):
                if len(request.messages) > 1:
                    yield ModelReply(AssistantMessage("done"))
                    return
                yield ModelReply(
                    AssistantMessage("Authorization: Bearer reply-token", (call,)),
                    "length",
                )

        exchanges = []
        agent = Agent(Provider())
        await agent.run(
            prompt,
            on_model_exchange=exchanges.append,
        )
        exchange, second = exchanges
        self.assertEqual(second.request_messages[1].tool_calls, exchange.tool_calls)
        self.assertNotIn("fixture-input", exchange.request_messages[0].content)
        self.assertNotIn("another-secret", exchange.request_messages[0].content)
        self.assertIn("保留后文", exchange.request_messages[0].content)
        self.assertNotIn("reply-token", exchange.reply_text)
        self.assertEqual(
            json.loads(exchange.tool_calls[0].arguments)["options"]["api_key"],
            "[REDACTED]",
        )
        self.assertEqual(agent.history[1].tool_calls[0].arguments, arguments)
