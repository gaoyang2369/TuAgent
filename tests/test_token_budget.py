import json
import unittest
from copy import deepcopy

from fakes import ScriptedModel
from pydantic import BaseModel
from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ModelRequest,
    ModelToolResult,
    ModelUsage,
    TokenBudgetCompactor,
    ToolCall,
    ToolDeclaration,
    ToolOutput,
    ToolRegistry,
    ToolResultMessage,
    TraceRecorder,
    UserMessage,
    estimate_tokens,
)
from tuagent.context import ContextWindowExceeded
from tuagent.diagnosis.record import register_diagnosis_record_tool
from tuagent.diagnosis.report import tool_receipts


class NoArgs(BaseModel):
    pass


def batch(*names):
    return AssistantMessage(
        tool_calls=tuple(ToolCall(str(i), name, "{}") for i, name in enumerate(names))
    )


def receipt(content, i=0, *, error=False):
    return ModelToolResult(str(i), content, error)


def compactor(limit, **kwargs):
    return TokenBudgetCompactor(
        max_context_tokens=limit + 100,
        reserve_output_tokens=100,
        token_counter=len,
        **kwargs,
    )


def window_sample():
    data = {"status": "ok", "table_name": "motor", "data": "x" * 500}
    return ModelRequest(
        "", (UserMessage("排查"), batch("query_telemetry"), receipt(json.dumps(data))), ()
    )


def repeated_skill(count):
    pair = (batch("load_skill"), receipt("规" * 300))
    return ModelRequest("", (UserMessage("排查"), *pair * count), ())


def corrected_history():
    return ModelRequest(
        "",
        (
            UserMessage("仅用 2025 版手册，先查设备 A 昨日过压。"),
            batch("read", "load_skill"),
            receipt('{"table_name":"A","code":"F30002"}'),
            receipt("规程", 1),
            AssistantMessage("假设过压" * 500),
            UserMessage("补充" * 60 + "撤回过压假设，设备改为 B，改查今日 08–09 时。"),
            UserMessage("核对事件"),
            UserMessage("继续"),
            UserMessage("复查"),
            UserMessage("核对来源"),
            UserMessage("给出结论"),
        ),
        (),
    )


class ProjectionTests(unittest.TestCase):
    def test_boundary_samples_leave_the_input_unchanged(self):
        for sample, limit in (
            (window_sample(), 230),
            (window_sample(), 60),
            (repeated_skill(3), 1000),
            (repeated_skill(4), 1000),
            (corrected_history(), 650),
        ):
            with self.subTest(limit=limit, length=len(sample.messages)):
                snapshot = deepcopy(sample)
                try:
                    compactor(limit).prepare(sample)
                except ContextWindowExceeded:
                    pass
                self.assertEqual(sample, snapshot)

    def test_estimator_counts_cjk_ascii_and_json(self):
        self.assertEqual(
            [estimate_tokens(s) for s in ("", "电机A", "ASCII01234", '{}[]" ')],
            [0, 3, 3, 3],
        )
        self.assertEqual(estimate_tokens("数" * 10), 13)

    def test_prompt_schema_arguments_and_frames_count_even_at_level_zero(self):
        schema = ToolDeclaration("read", "read events", {"type": "object"})
        message = AssistantMessage(tool_calls=(ToolCall("a", "read", '{"x":42}'),))
        request = ModelRequest("system", (message, receipt("done")), (schema,))
        budget = compactor(1000)
        projected, raw = budget.prepare(request)
        self.assertIs(projected, request)
        schema_text = json.dumps(
            [
                {
                    "type": "function",
                    "function": {
                        "name": "read",
                        "description": "read events",
                        "parameters": {"type": "object"},
                    },
                }
            ],
            separators=(",", ":"),
        )
        self.assertEqual(
            raw, 4 * 4 + len("systemaread" + '{"x":42}' + "0done" + schema_text)
        )

    def test_level_one_selects_metadata_and_protects_skill_plan_and_recent_batches(
        self,
    ):
        content = json.dumps(
            {
                "status": "ok",
                "source": {"table_name": "motor"},
                "requested_range": [20, 30],
                "counts": {"events": 1},
                "events": [{"code": "F12345", "raw": "x" * 5000}],
                "hits": [{"reference": {"pdf_page": 34}}],
            }
        )
        request = ModelRequest(
            "",
            (
                UserMessage("start"),
                batch("load_skill"),
                receipt("skill" * 80),
                batch("update_plan"),
                receipt("old plan " * 150),
                batch("scan"),
                receipt(content),
                batch("update_plan"),
                receipt("current plan" * 50),
                batch("update_plan"),
                receipt("failed", error=True),
                batch("scan"),
                receipt(content),
            ),
            (),
        )
        budget = compactor(7200, keep_recent_turns=1)
        view, _ = budget.prepare(request)
        self.assertIn(
            "[compacted: original 1350 chars (~1350 tokens)]", view.messages[4].content
        )
        self.assertEqual(
            json.loads(view.messages[6].content),
            {
                "compacted": True,
                "status": "ok",
                "table_name": "motor",
                "requested_range": [20, 30],
                "counts": {"events": 1},
                "codes": ["F12345"],
                "pages": [34],
            },
        )
        for index in (2, 8, 10, 12):
            self.assertIs(view.messages[index], request.messages[index])
        self.assertEqual(request.messages[6].content, content)

    def test_folded_prefix_keeps_ordered_protected_pairs_and_two_latest_questions(self):
        recent = (
            UserMessage("second"),
            AssistantMessage("response"),
            UserMessage("third"),
        )
        request = ModelRequest(
            "",
            (
                UserMessage("old topic"),
                batch("load_skill", "read", "update_plan"),
                receipt("skill"),
                receipt("details", 1),
                receipt("plan", 2),
                AssistantMessage("history " * 500),
                *recent,
            ),
            (),
        )
        view, size = compactor(650).prepare(request)
        self.assertLess(size, 650)
        self.assertIn("old topic", view.messages[0].content)
        self.assertIn("重新调用对应只读工具核实", view.messages[0].content)
        self.assertEqual([call.id for call in view.messages[1].tool_calls], ["0", "2"])
        self.assertEqual(
            view.messages[2:], (receipt("skill"), receipt("plan", 2), *recent)
        )

    def test_hard_limit_clips_oldest_receipt_and_accounts_for_fixed_inputs(self):
        messages = (
            UserMessage("q"),
            batch("read", "read"),
            receipt("x" * 500),
            receipt("y" * 80, 1),
        )
        request = ModelRequest(
            "p" * 80, messages, (ToolDeclaration("read", "z" * 100, {}),)
        )
        budget = compactor(520)
        view, size = budget.prepare(request)
        self.assertEqual(size, 520)
        self.assertEqual(view.messages[-1], messages[-1])
        self.assertTrue(
            view.messages[-2].content.endswith("[compacted: re-query for details]")
        )
        self.assertEqual(budget.prepare(view)[1], 520)

    def test_calibration_converges_and_ignores_missing_counts(self):
        budget = compactor(500)
        for _ in range(5):
            budget.calibrate(100, 150)
        self.assertLess(abs(budget.ratio * 100 - 150), 15)
        ratio = budget.ratio
        budget.calibrate(100, 0)
        self.assertEqual(budget.ratio, ratio)
        for actual, bound in ((5000, 1.8), (1, 0.7)):
            for _ in range(40):
                budget.calibrate(100, actual)
            self.assertAlmostEqual(budget.ratio, bound)


class RunBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_usage_calibrates_the_sent_projection_for_the_next_request(self):
        history = (UserMessage("q"), batch("read"), ToolResultMessage("0", "x" * 5000))
        budget = compactor(500)
        model = ScriptedModel(
            ModelReply(AssistantMessage("ok"), usage=ModelUsage(750, 2, 752)),
            ModelReply(AssistantMessage("ok")),
        )
        agent = Agent(model, transform_context=budget, history=history)
        await agent.continue_run()
        self.assertEqual(budget.ratio, 1.25)
        agent.replace_history(history)
        await agent.continue_run()
        first, second = model.requests
        self.assertEqual(
            len(first.messages[-1].content) - len(second.messages[-1].content), 100
        )
        self.assertEqual(agent.history[:-1], history)

    async def test_impossible_fixed_prompt_stops_before_provider(self):
        model = ScriptedModel()
        agent = Agent(model, system_prompt="p" * 200, transform_context=compactor(100))
        result = await agent.run("q")
        self.assertEqual(result.error_code, "context_window_exceeded")
        self.assertEqual(model.requests, [])
        self.assertEqual(agent.history, (UserMessage("q"),))

    async def test_cumulative_cap_settles_batch_checkpoints_usage_and_resets_on_continue(
        self,
    ):
        tools = ToolRegistry()
        executed = []

        async def read(args, context):
            executed.append(context.tool_call_id)
            return ToolOutput("data")

        tools.register("read", "read", NoArgs, read)
        usage = ModelUsage(7, 3, 10)
        model = ScriptedModel(
            ModelReply(batch("read"), "tool_calls", usage),
            ModelReply(batch("read", "read"), "tool_calls", usage),
            ModelReply(AssistantMessage("done"), usage=usage),
        )
        agent = Agent(model, tools=tools, max_total_tokens=20)
        points = []

        async def checkpoint(point):
            points.append(point)

        trace = TraceRecorder()
        result = await agent.run("q", on_event=trace, on_checkpoint=checkpoint)
        self.assertEqual(
            (result.status, result.error_code), ("failed", "token_budget_exceeded")
        )
        self.assertEqual((result.turns, result.usage), (2, usage + usage))
        self.assertEqual(len(model.requests), 2)
        self.assertEqual(executed, ["0"])
        self.assertEqual(points[-1].cumulative_usage, result.usage)
        self.assertEqual(points[-1].committed_messages, agent.history[-3:])
        self.assertEqual(
            [(m.tool_call_id, m.error_code) for m in agent.history[-2:]],
            [("0", result.error_code), ("1", result.error_code)],
        )
        run = trace.runs()[0]
        self.assertEqual(run["error_code"], run["turns"][-1]["error_code"])
        self.assertEqual(run["error_code"], result.error_code)
        self.assertEqual(run["usage"]["total_tokens"], 20)
        self.assertEqual((await agent.continue_run()).status, "completed")

    async def test_cap_on_final_response_keeps_raw_text(self):
        model = ScriptedModel(
            ModelReply(AssistantMessage("final"), usage=ModelUsage(5, 3, 8))
        )
        result = await Agent(model, max_total_tokens=7).run("q")
        self.assertEqual(
            (result.error_code, result.text), ("token_budget_exceeded", "final")
        )
        for invalid in (0, -1, True, 0.5):
            with self.assertRaises(ValueError):
                Agent(model, max_total_tokens=invalid)

    async def test_compressed_projection_verifies_original_event_and_checkpoints(self):
        tools = ToolRegistry()
        event = {"ref": "raw-ref", "code": "F30002"}
        page = {
            "status": "ok",
            "source": {"table_name": "motor", "profile_version": "v1"},
            "events": [event],
            "code_field": "fault_code",
            "new_trigger_count": 1,
            "detail": "x" * 20_000,
        }
        raw = json.dumps(page)

        async def scan(args, context):
            return ToolOutput(raw, details=page)

        tools.register("find_code_events", "scan", NoArgs, scan)
        register_diagnosis_record_tool(tools, lambda: tool_receipts(agent.history))
        record = {
            "subject_type": "fault",
            "title": "test",
            "summary": "test",
            "table_name": "motor",
            "profile_version": "v1",
            "requested_range_beijing": "range",
            "coverage_summary": "ok",
            "events": [
                {
                    "event_ref": "raw-ref",
                    "code": "F30002",
                    "code_field": "fault_code",
                    "note": "ok",
                }
            ],
        }
        submit = AssistantMessage(
            tool_calls=(ToolCall("s", "submit_diagnosis_record", json.dumps(record)),)
        )
        model = ScriptedModel(
            ModelReply(batch("find_code_events"), "tool_calls", ModelUsage(1, 2, 3)),
            ModelReply(submit, "tool_calls"),
            ModelReply(AssistantMessage("ok")),
        )
        budget = compactor(12_000, keep_recent_turns=0)
        agent = Agent(model, tools=tools, transform_context=budget)
        committed = []

        async def checkpoint(point):
            committed.extend(point.committed_messages)

        result = await agent.run("q", on_checkpoint=checkpoint)
        self.assertEqual(result.status, "completed")
        self.assertAlmostEqual(budget.ratio, 0.85)
        self.assertNotIn("raw-ref", model.requests[1].messages[-1].content)
        self.assertEqual(
            json.loads(model.requests[1].messages[-1].content)["codes"], ["F30002"]
        )
        self.assertEqual(agent.history[2].content, raw)
        self.assertEqual(agent.history[2].details, page)
        self.assertEqual(agent.history[4].details["status"], "accepted")
        self.assertEqual(tuple(committed), agent.history)
