import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, call, patch

from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ModelRequest,
    ModelTextDelta,
    TraceRecorder,
)
from tuagent.providers import ResilientModelProvider


class HTTPError(Exception):
    def __init__(self, status, retry_after=None):
        self.response = SimpleNamespace(
            status_code=status, headers={"Retry-After": retry_after}
        )


class Provider:
    def __init__(self, *attempts):
        self.attempts = iter(attempts)
        self.requests = []
        self.closed = 0

    async def stream(self, request):
        self.requests.append(request)
        try:
            for event in next(self.attempts):
                if isinstance(event, Exception):
                    raise event
                yield event
        finally:
            self.closed += 1


REPLY = ModelReply(AssistantMessage("完成"))
REQUEST = ModelRequest("system", (), ())


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def test_jitter_retry_after_and_same_request(self):
        primary = Provider([HTTPError(429, "3")], [TimeoutError()], [REPLY])
        wrapped = ResilientModelProvider(primary)
        with (
            patch(
                "tuagent.providers.resilient.random.uniform", side_effect=[0.2, 0.8]
            ) as jitter,
            patch(
                "tuagent.providers.resilient.asyncio.sleep", new_callable=AsyncMock
            ) as sleep,
        ):
            self.assertEqual([e async for e in wrapped.stream(REQUEST)], [REPLY])
        self.assertEqual(jitter.call_args_list, [call(0, 0.5), call(0, 1.0)])
        self.assertEqual(sleep.await_args_list, [call(3.0), call(0.8)])
        self.assertTrue(all(r is REQUEST for r in primary.requests))
        self.assertEqual(primary.closed, 3)

    async def test_fallback_after_exhaustion_records_actual_model(self):
        primary = Provider([HTTPError(500)], [HTTPError(502)], [HTTPError(504)])
        backup = Provider([REPLY])
        trace = TraceRecorder()
        wrapped = ResilientModelProvider(
            primary,
            base_delay=0,
            fallback_provider=backup,
            fallback_model_name="standby",
        )
        result = await Agent(wrapped).run("问题", on_event=trace)
        self.assertEqual(
            (result.status, primary.closed, backup.closed), ("completed", 3, 1)
        )
        self.assertEqual(trace.runs()[0]["turns"][0]["model_name"], "standby")

    async def test_midstream_failure_never_retries_and_can_continue(self):
        primary = Provider([ModelTextDelta("仅一次"), HTTPError(503)], [REPLY])
        backup = Provider()
        agent = Agent(ResilientModelProvider(primary, fallback_provider=backup))
        deltas = []
        result = await agent.run(
            "继续",
            on_event=lambda event: deltas.append(event.delta) if event.delta else None,
        )
        self.assertEqual(
            (deltas, result.error_code), (["仅一次"], "model_stream_incomplete")
        )
        self.assertEqual((primary.closed, backup.closed), (1, 0))
        self.assertEqual((await agent.continue_run()).status, "completed")

    async def test_nontransient_errors_and_failed_fallback_propagate(self):
        for error in (HTTPError(400), HTTPError(401), ValueError("protocol")):
            backup = Provider()
            wrapped = ResilientModelProvider(
                Provider([error]), fallback_provider=backup
            )
            with self.assertRaises(type(error)):
                _ = [e async for e in wrapped.stream(REQUEST)]
            self.assertEqual(backup.closed, 0)
        wrapped = ResilientModelProvider(
            Provider([HTTPError(503)]),
            max_retries=0,
            fallback_provider=Provider([HTTPError(503)]),
        )
        with self.assertRaises(HTTPError):
            _ = [e async for e in wrapped.stream(REQUEST)]

    async def test_run_deadline_and_abort_interrupt_retry_after(self):
        for abort in (False, True):
            primary = Provider([HTTPError(429, "3600")])
            agent = Agent(
                ResilientModelProvider(primary), max_run_seconds=2 if abort else 0.03
            )
            task = asyncio.create_task(agent.run("等待"))
            if abort:
                async with asyncio.timeout(1):
                    while not primary.closed:
                        await asyncio.sleep(0)
                agent.abort()
            result = await asyncio.wait_for(task, 1)
            self.assertEqual(result.error_code, "cancelled" if abort else "run_timeout")
            self.assertEqual(primary.closed, 1)
