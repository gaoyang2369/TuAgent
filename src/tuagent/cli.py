"""Interactive diagnosis chat with streaming output and optional session persistence."""

import argparse
import asyncio
import json
import logging
import os
import signal
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from threading import current_thread, main_thread
from types import FrameType
from typing import TextIO

from .agent import Agent
from .diagnosis import build_diagnosis_agent
from .events import RunEvent
from .messages import AssistantMessage, UserMessage
from .providers import ChatCompletionsProvider
from .session import JsonlSessionStore
from .telemetry.contracts import WindowArgs
from .telemetry.mysql import TABLES
from .trace import TraceRecorder, compose_event_handlers


class _Terminal:
    def __init__(self, stdout: TextIO, stderr: TextIO, quiet: bool) -> None:
        self.stdout = stdout
        self.stderr = stderr
        self.quiet = quiet
        self.streamed = False
        self.tools: dict[str, str] = {}

    def __call__(self, event: RunEvent) -> None:
        if event.kind == "turn_start":
            self.streamed = False
            self.tools.clear()
        elif event.kind == "text_delta" and event.delta:
            self.streamed = True
            print(event.delta, end="", file=self.stdout, flush=True)
        elif event.kind == "message" and isinstance(event.message, AssistantMessage):
            self.tools.update((call.id, call.name) for call in event.message.tool_calls)
            if event.message.content and not self.streamed:
                print(event.message.content, end="", file=self.stdout, flush=True)
                self.streamed = True
        elif event.kind == "turn_end" and self.streamed:
            print(file=self.stdout, flush=True)
        elif not self.quiet and event.tool_call_id is not None:
            call_id = event.tool_call_id
            if event.kind == "tool_start":
                print(f"[{self.tools[call_id]}] started", file=self.stderr, flush=True)
            elif event.kind == "tool_end":
                start, end = event.tool_interval or (0.0, 0.0)
                ms = (end - start) * 1000
                status = event.error_code or "completed"
                print(
                    f"[{self.tools[call_id]}] {status} ({ms:.1f} ms)",
                    file=self.stderr,
                    flush=True,
                )


@contextmanager
def _abort_on_interrupt(agent: Agent) -> Iterator[None]:
    if current_thread() is not main_thread():
        yield
        return
    loop = asyncio.get_running_loop()

    def interrupt(signum: int, frame: FrameType | None) -> None:
        loop.call_soon_threadsafe(agent.abort)

    previous = signal.signal(signal.SIGINT, interrupt)
    try:
        yield
    finally:
        signal.signal(signal.SIGINT, previous)


async def run_chat_session(
    agent: Agent,
    *,
    stdin: TextIO | None = None,
    stdout: TextIO | None = None,
    stderr: TextIO | None = None,
    once: str | None = None,
    quiet: bool = False,
    session: Path | None = None,
    trace: Path | None = None,
) -> int:
    """Drive one question or a REPL. Return a process exit code."""
    stdin = sys.stdin if stdin is None else stdin
    stdout = sys.stdout if stdout is None else stdout
    stderr = sys.stderr if stderr is None else stderr
    if (
        session is not None
        and trace is not None
        and session.resolve() == trace.resolve()
    ):
        raise ValueError("Session and trace require separate files")
    store = JsonlSessionStore(session) if session is not None else None
    if store is not None and store.path.exists():
        agent.replace_history(store.load())
    recorder = TraceRecorder(trace)
    terminal = _Terminal(stdout, stderr, quiet)
    while True:
        if once is None:
            if stdin.isatty():
                print("tuagent> ", file=stderr, end="", flush=True)
            line = stdin.readline()
            if not line:
                return 0
            question = line.strip()
            if not question:
                continue
            if question in ("/exit", "/quit"):
                return 0
            if question == "/history":
                history = agent.history
                turns = sum(isinstance(message, UserMessage) for message in history)
                print(f"{turns} user turns, {len(history)} messages", file=stdout)
                continue
            if question == "/trace":
                print(json.dumps(recorder.summary(), ensure_ascii=False), file=stdout)
                continue
            if question == "/reset":
                if store is not None:
                    store.save(())
                agent.replace_history(())
                recorder = TraceRecorder(trace)
                print("Session reset.", file=stdout)
                continue
        else:
            question = once
        with _abort_on_interrupt(agent):
            try:
                result = await agent.run(
                    question, on_event=compose_event_handlers(terminal, recorder)
                )
            except KeyboardInterrupt:
                agent.abort()
                if once is not None:
                    return 130
                continue
        if store is not None:
            store.save(agent.history)
        if result.status != "completed":
            print(f"{result.status} ({result.error_code})", file=stderr)
        if once is not None:
            if result.status == "cancelled":
                return 130
            return int(result.status != "completed")


def _api_key(path: Path) -> str:
    key = os.environ.get("TUAGENT_API_KEY", "").strip()
    if not key and path.is_file():
        for line in path.read_text(encoding="utf-8-sig").splitlines():
            name, sep, value = line.partition("=")
            if sep and name.strip() == "TUAGENT_API_KEY":
                key = value.strip().strip("\"'")
                break
    if not key:
        raise ValueError(
            "Set TUAGENT_API_KEY in the environment or the selected env file"
        )
    return key


async def _run(args: argparse.Namespace, window: WindowArgs | None) -> int:
    try:
        from openai import AsyncOpenAI
    except ImportError:
        raise ValueError(
            "Install tuagent[chat-completions] to use tuagent-chat"
        ) from None
    key = _api_key(args.env_file)

    class RedactKey(logging.Formatter):
        def format(self, record: logging.LogRecord) -> str:
            return super().format(record).replace(key, "[redacted]")

    handler = logging.StreamHandler()
    handler.setFormatter(RedactKey())
    logging.basicConfig(handlers=[handler], force=True)
    async with AsyncOpenAI(api_key=key, base_url=args.base_url) as client:
        agent = build_diagnosis_agent(
            ChatCompletionsProvider(
                args.model,
                client=client,
                include_usage=True,
                extra_body={"thinking": {"type": "disabled"}}
                if args.model == "deepseek-flash"
                else None,
            ),
            args.index_dir,
            window=window,
            default_source=args.source,
            env_file=args.env_file,
            manual_pilot=args.manual_pilot,
        )
        return await run_chat_session(
            agent,
            once=args.once,
            quiet=args.quiet,
            session=args.session,
            trace=args.trace,
        )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default="deepseek-flash")
    parser.add_argument("--base-url", default="https://api.deepseek.com")
    parser.add_argument("--env-file", type=Path, default=Path(".env.local"))
    parser.add_argument("--index-dir", type=Path, default=Path(".manual/index"))
    parser.add_argument("--manual-pilot", action="store_true")
    parser.add_argument("--source", choices=TABLES)
    parser.add_argument("--start-ms", type=int)
    parser.add_argument("--end-ms", type=int)
    parser.add_argument("--last-seconds", type=int)
    parser.add_argument("--session", type=Path)
    parser.add_argument("--trace", type=Path)
    parser.add_argument("--once", metavar="QUESTION")
    parser.add_argument("--quiet", action="store_true")
    args = parser.parse_args()
    window = None
    try:
        if any(
            value is not None
            for value in (args.start_ms, args.end_ms, args.last_seconds)
        ):
            if args.source is None:
                parser.error("A default time window requires --source")
            window = WindowArgs(
                table_name=args.source,
                start_ms=args.start_ms,
                end_ms=args.end_ms,
                last_seconds=args.last_seconds,
            )
        return asyncio.run(_run(args, window))
    except (OSError, ValueError) as exc:
        parser.exit(2, f"{parser.prog}: {exc}\n")
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
