import asyncio
import json
import logging
import time
from dataclasses import asdict

from pydantic import ValidationError
from tuagent.diagnosis.plan import PlanArgs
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


def completed_plan(result):
    if result is None or result.is_error:
        return None
    # SDK observer messages deliberately omit details. update_plan's full JSON
    # content mirrors details; never infer progress from the requested arguments.
    try:
        payload = json.loads(result.content)
        if not isinstance(payload, dict) or payload.get("status") != "ok":
            return None
        return PlanArgs.model_validate(
            {key: value for key, value in payload.items() if key != "status"}
        ).model_dump(mode="json")
    except (ValueError, TypeError, ValidationError):
        return None


class EventQueue(asyncio.Queue):
    """On overflow discard lower-priority frames while retaining chronological order."""

    @staticmethod
    def priority(chunk):
        if chunk.startswith("event: run_start\n"):
            return 3
        if chunk.startswith(("event: tool_end\n", "event: plan_update\n")):
            return 2
        return 0 if chunk.startswith("event: text_delta\n") else 1

    def offer(self, chunk):
        if not self.full():
            self.put_nowait(chunk)
            return True
        priority = self.priority(chunk)
        if priority:
            victim = min(self._queue, key=self.priority)
            if self.priority(victim) <= priority:
                self._queue.remove(victim)
                self.task_done()
                self.put_nowait(chunk)
        return False


class RunEvents:
    def __init__(self, run_id, maxsize=512):
        self.run_id = run_id
        self.queue = EventQueue(maxsize=maxsize)
        self.final_events = None
        self.overflow_logged = False
        self.sequence = 0
        self.names = {}
        self.results = {}
        self.started = {}
        self.received_delta = False

    def _frame(self, kind, fields):
        self.sequence += 1
        return frame(kind, dict(run_id=self.run_id, sequence=self.sequence, **fields))

    def send(self, kind, **fields):
        if not self.queue.offer(self._frame(kind, fields)) and not self.overflow_logged:
            self.overflow_logged = True
            logging.getLogger(__name__).warning(
                "SSE buffer full for run %s", self.run_id
            )

    def finish(self, records, end, error=None, *, replay_text=None):
        # Pull terminal frames from the settled archive snapshot as the reader drains.
        # No blocked producer or extra encoded copies, even on disconnect.
        def terminal():
            if replay_text:
                yield self._frame("text_delta", replay_text)
            for rid, record in records:
                yield self._frame(
                    "diagnosis_record", {"record_id": rid, "record": record}
                )
            if error:
                yield self._frame("error", error)
            yield self._frame("run_end", end)

        self.final_events = terminal()
        if self.queue.empty():
            self.queue.put_nowait(None)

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
            if self.names[key] == "update_plan" and not event.error_code:
                plan = completed_plan(result)
                if plan is not None:
                    self.send("plan_update", turn=event.turn, **plan)
        elif event.kind == "text_delta":
            self.received_delta = True
            self.send("text_delta", turn=event.turn, delta=event.delta)
        elif event.kind == "turn_end":
            self.send("turn_end", turn=event.turn, usage=token_usage(event.usage))
        else:
            self.send(event.kind, turn=event.turn)

    async def stream(self, ping_seconds):
        while self.final_events is None or not self.queue.empty():
            try:
                chunk = await asyncio.wait_for(self.queue.get(), ping_seconds)
            except TimeoutError:
                yield frame("ping", {"ts": time.time()})
                continue
            if chunk is None:
                break
            yield chunk
        for chunk in self.final_events:
            yield chunk
