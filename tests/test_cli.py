import asyncio
import json
import os
import signal
import sys
import tempfile
import unittest
from importlib.util import find_spec
from io import StringIO
from pathlib import Path
from unittest.mock import patch

from pydantic import BaseModel

from fakes import ScriptedModel
from tuagent import (
    Agent,
    AssistantMessage,
    JsonlSessionStore,
    ModelReply,
    ModelTextDelta,
    ModelUsage,
    ToolCall,
    ToolContext,
    ToolOutput,
    UserMessage,
)
from tuagent.cli import main, run_chat_session
from tuagent.messages import _validate_history


class Args(BaseModel):
    pass


class ChatTests(unittest.IsolatedAsyncioTestCase):
    async def test_once_repl_restore_and_reset(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "state" / "session.jsonl"
            trace = Path(tmp) / "trace.jsonl"
            stdout, stderr = StringIO(), StringIO()
            model = ScriptedModel(
                (
                    ModelTextDelta("hel"),
                    ModelTextDelta("lo"),
                    ModelReply(AssistantMessage("hello")),
                )
            )
            code = await run_chat_session(
                Agent(model),
                once="first",
                session=session,
                trace=trace,
                stdin=StringIO(),
                stdout=stdout,
                stderr=stderr,
            )
            self.assertEqual(
                (code, stdout.getvalue(), stderr.getvalue()), (0, "hello\n", "")
            )
            saved = JsonlSessionStore(session).load()
            self.assertEqual(saved, (UserMessage("first"), AssistantMessage("hello")))

            use = ModelUsage(10, 5, 15)
            tool = ToolCall("t", "read", "{}")
            model = ScriptedModel(
                ModelReply(AssistantMessage(tool_calls=(tool,))),
                (ModelTextDelta("two"), ModelReply(AssistantMessage("two"), usage=use)),
                ModelReply(AssistantMessage("new")),
            )
            agent = Agent(model)

            async def read(args: Args, ctx: ToolContext) -> ToolOutput:
                return ToolOutput("ok")

            agent.tools.register("read", "read", Args, read)
            stdin = StringIO(
                "/history\nsecond\n/trace\n/reset\n/history\n/trace\nthird\n/exit\nignored\n"
            )
            stdout = StringIO()
            code = await run_chat_session(
                agent,
                session=session,
                trace=trace,
                stdin=stdin,
                stdout=stdout,
                stderr=stderr,
            )
            self.assertEqual(code, 0)
            history, answer, stats, reset, empty, reset_stats, new = (
                stdout.getvalue().splitlines()
            )
            self.assertEqual(
                (history, answer, empty, new),
                ("1 user turns, 2 messages", "two", "0 user turns, 0 messages", "new"),
            )
            self.assertIn("reset", reset)
            summary = json.loads(stats)
            self.assertEqual(summary["usage"]["total_tokens"], 15)
            self.assertEqual(summary["tools"]["read"]["calls"], 1)
            self.assertEqual(json.loads(reset_stats)["runs"], 0)
            self.assertIn("[read] started", stderr.getvalue())
            self.assertIn("[read] completed (", stderr.getvalue())
            self.assertEqual(
                model.requests[0].messages, (*saved, UserMessage("second"))
            )
            self.assertEqual(model.requests[-1].messages, (UserMessage("third"),))
            self.assertEqual(JsonlSessionStore(session).load(), agent.history)
            self.assertEqual(len(trace.read_text(encoding="utf8").splitlines()), 3)

    async def test_ctrl_c_aborts_active_run_and_repl_continues(self) -> None:
        async def interrupt(args: Args, ctx: ToolContext) -> ToolOutput:
            signal.raise_signal(signal.SIGINT)
            await asyncio.Future()
            return ToolOutput("unused")

        agent = Agent(
            ScriptedModel(
                ModelReply(AssistantMessage(tool_calls=(ToolCall("t", "work", "{}"),))),
                ModelReply(AssistantMessage("recovered")),
            )
        )
        agent.tools.register("work", "work", Args, interrupt)
        previous = signal.getsignal(signal.SIGINT)
        stdout, stderr = StringIO(), StringIO()
        code = await asyncio.wait_for(
            run_chat_session(
                agent,
                stdin=StringIO("first\nsecond\n/quit\n"),
                stdout=stdout,
                stderr=stderr,
                quiet=True,
            ),
            3,
        )
        self.assertEqual(code, 0)
        self.assertEqual(stdout.getvalue(), "recovered\n")
        self.assertEqual(stderr.getvalue(), "cancelled (cancelled)\n")
        self.assertIs(signal.getsignal(signal.SIGINT), previous)
        _validate_history(agent.history)


class EntryPointTests(unittest.TestCase):
    @unittest.skipUnless(find_spec("openai"), "chat-completions extra unavailable")
    def test_once_parser_and_diagnosis_configuration(self) -> None:
        model = ScriptedModel(ModelReply(AssistantMessage("done")))
        with tempfile.TemporaryDirectory() as tmp:
            env = Path(tmp) / "test.env"
            env.write_text("TUAGENT_API_KEY='test-only-key'", encoding="utf8")
            stdout, stderr = StringIO(), StringIO()
            with (
                patch.dict(os.environ, {"TUAGENT_API_KEY": ""}),
                patch.object(
                    sys,
                    "argv",
                    [
                        "tuagent-chat",
                        "--once",
                        "question",
                        "--quiet",
                        "--source",
                        "sim_normal",
                        "--last-seconds",
                        "60",
                        "--env-file",
                        str(env),
                    ],
                ),
                patch.object(sys, "stdout", stdout),
                patch.object(sys, "stderr", stderr),
                patch(
                    "tuagent.cli.ChatCompletionsProvider", return_value=model
                ) as provider,
                patch("tuagent.cli.logging.basicConfig"),
            ):
                self.assertEqual(main(), 0)
            self.assertTrue(provider.call_args.kwargs["include_usage"])
            self.assertEqual(provider.call_args.args, ("deepseek-flash",))
            self.assertIn("sim_normal", model.requests[0].system_prompt)
            self.assertIn("60", model.requests[0].system_prompt)
            self.assertEqual(stdout.getvalue(), "done\n")
            self.assertNotIn("test-only-key", stderr.getvalue())
