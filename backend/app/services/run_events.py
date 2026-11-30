import asyncio
import json
import time
from dataclasses import asdict

from tuagent.messages import AssistantMessage
from tuagent.model import ModelToolResult


def token_usage(usage):
    return {
        "input_tokens": usage.prompt_tokens if usage else 0,
        "output_tokens": usage.completion_tokens if usage else 0,
        "total_tokens": usage.total_tokens if usage else 0,
    }


def frame(kind, data):
    return f"event: {kind}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


class RunEvents:
    def __init__(self, run_id):
        self.run_id = run_id
        self.queue = asyncio.Queue()
        self.sequence = 0
        self.names = {}
        self.results = {}
        self.started = {}
        self.received_delta = False

    def send(self, kind, **fields):
        self.sequence += 1
        self.queue.put_nowait(
            frame(kind, dict(run_id=self.run_id, sequence=self.sequence, **fields))
        )

    def observe(self, event):
        if event.kind in ("run_start", "run_end"):
            return
        if event.kind == "turn_start":
            self.received_delta = False
        if event.kind == "message":
            message = event.message
            if (
                isinstance(message, AssistantMessage)
                and message.content
                and not self.received_delta
            ):
                self.send("text_delta", turn=event.turn, delta=message.content)
            if isinstance(message, AssistantMessage) and message.tool_calls:
                self.names = {c.id: c.name for c in message.tool_calls}
                self.send(
                    "assistant_tool_calls",
                    turn=event.turn,
                    tool_calls=[asdict(c) for c in message.tool_calls],
                )
            elif isinstance(message, ModelToolResult):
                self.results[message.tool_call_id] = message
        elif event.kind == "tool_start":
            self.started[event.tool_call_id] = time.monotonic()
            self.send(
                "tool_start",
                turn=event.turn,
                tool_call_id=event.tool_call_id,
                tool_name=self.names[event.tool_call_id],
            )
        elif event.kind == "tool_end":
            key = event.tool_call_id
            result = self.results.pop(key, None)
            now = time.monotonic()
            start, end = event.tool_interval or (self.started.get(key, now), now)
            self.send(
                "tool_end",
                turn=event.turn,
                tool_call_id=key,
                tool_name=self.names[key],
                duration_ms=(end - start) * 1000,
                is_error=result.is_error if result else bool(event.error_code),
                error_code=event.error_code,
                summary=result.content[:240] if result else "",
            )
        elif event.kind == "text_delta":
            self.received_delta = True
            self.send("text_delta", turn=event.turn, delta=event.delta)
        elif event.kind == "turn_end":
            self.send("turn_end", turn=event.turn, usage=token_usage(event.usage))
        else:
            self.send(event.kind, turn=event.turn)

    async def stream(self, ping_seconds):
        while True:
            try:
                chunk = await asyncio.wait_for(self.queue.get(), ping_seconds)
            except TimeoutError:
                yield frame("ping", {"ts": time.time()})
                continue
            if chunk is None:
                return
            yield chunk
