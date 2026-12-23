import json
import unittest
from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory

from fakes import ScriptedModel
from pydantic import BaseModel

from tuagent import (
    Agent,
    AssistantMessage,
    ContextWindowExceeded,
    JsonlSessionStore,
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
    compact_tool_results,
    estimate_tokens,
)
from tuagent.diagnosis import build_diagnosis_agent
from tuagent.diagnosis.record import register_diagnosis_record_tool
from tuagent.diagnosis.report import tool_receipts
from tuagent.diagnosis.runner import diagnosis_agent
from tuagent.telemetry.contracts import WindowArgs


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
        "",
        (UserMessage("排查"), batch("query_telemetry"), receipt(json.dumps(data))),
        (),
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

    def test_json_hard_limit_and_minimum_summary(self):
        request = window_sample()
        view, size = compactor(230).prepare(request)
        summary = json.loads(view.messages[-1].content)
        self.assertLessEqual(size, 230)
        self.assertEqual((summary["status"], summary["table_name"]), ("ok", "motor"))
        self.assertIn("核实", summary["recheck"])
        self.assertNotIn("data", summary)
        with self.assertRaises(ContextWindowExceeded):
            compactor(60).prepare(request)
        for limit in range(38, 231):
            with self.subTest(limit=limit):
                try:
                    view, size = compactor(limit).prepare(request)
                except ContextWindowExceeded:
                    continue
                self.assertLessEqual(size, limit)
                self.assertEqual(json.loads(view.messages[-1].content)["status"], "ok")

    def test_summary_preserves_source_time_coverage_and_citation(self):
        reference = {"document_number": "G120", "edition": "V3", "pdf_page": 18}
        scope = {"table_name": "B", "profile_version": "p1"}
        bounds = {"start_ms": 20, "end_ms": 40}
        data = {
            "status": "partial",
            "source": scope,
            "coverage": {"status": "no_coverage"},
            "requested_range": bounds,
            "hits": [{"reference": reference, "excerpt": "x" * 5000}],
        }
        request = ModelRequest("", (batch("read"), receipt(json.dumps(data))), ())
        for limit in (500, 250):
            view, size = compactor(limit).prepare(request)
            result = json.loads(view.messages[-1].content)
            self.assertLessEqual(size, limit)
            self.assertEqual(result["requested_range"], bounds)
            self.assertEqual(result["coverage_status"], "no_coverage")
            for key, value in scope.items():
                self.assertEqual(result[key], value)
            if limit == 500:
                self.assertEqual(result["references"], [reference])
            self.assertNotIn("excerpt", view.messages[-1].content)

    def test_parallel_results_never_use_an_empty_placeholder(self):
        data = json.dumps([{"detail": "x" * 500}])
        request = ModelRequest(
            "", (batch("read", "read"), receipt(data), receipt(data, 1, error=True)), ()
        )
        view, size = compactor(175).prepare(request)
        self.assertLessEqual(size, 175)
        self.assertEqual(view.messages[0], request.messages[0])
        for i, message in enumerate(view.messages[1:]):
            self.assertEqual(
                (message.tool_call_id, message.is_error), (str(i), bool(i))
            )
            self.assertTrue(json.loads(message.content)["recheck"])
        with self.assertRaises(ContextWindowExceeded):
            compactor(100).prepare(request)

    def test_parallel_receipts_keep_both_scopes_before_minimal_fallback(self):
        def page(table):
            return json.dumps(
                {
                    "status": "ok",
                    "source": {"table_name": table, "profile_version": "1"},
                    "coverage": {"status": "none"},
                    "requested_range": [1, 2],
                    "data": "x" * 500,
                }
            )

        request = ModelRequest(
            "", (batch("read", "read"), receipt(page("A")), receipt(page("B"), 1)), ()
        )
        for keep in (0, 4):
            view, stats = compactor(450, keep_recent_turns=keep).prepare_with_stats(
                request
            )
            self.assertLessEqual(stats.raw_after, 450)
            for table, message in zip(("A", "B"), view.messages[1:], strict=True):
                summary = json.loads(message.content)
                self.assertEqual(summary["table_name"], table)
                self.assertEqual(summary["coverage_status"], "none")
                self.assertEqual(summary["requested_range"], [1, 2])
        view, stats = compactor(235).prepare_with_stats(request)
        self.assertEqual(stats.hard_limit_reductions, 2)
        for message in view.messages[1:]:
            self.assertEqual(json.loads(message.content)["coverage_status"], "none")

    def test_legacy_character_budget_preserves_json(self):
        messages = window_sample().messages
        view = compact_tool_results(keep_recent_turns=0, max_chars=100)(messages)
        self.assertEqual(json.loads(view[-1].content)["status"], "ok")
        with self.assertRaises(ContextWindowExceeded):
            compact_tool_results(keep_recent_turns=0, max_chars=10)(messages)

    def test_reject_incomplete_reordered_or_duplicate_pairs(self):
        for messages in (
            (batch("read"),),
            (receipt("orphan"),),
            (batch("read", "scan"), receipt("second", 1), receipt("first")),
            (batch("read"), UserMessage("break"), receipt("first")),
            (
                AssistantMessage(tool_calls=batch("read").tool_calls * 2),
                receipt("a"),
                receipt("b"),
            ),
        ):
            with self.subTest(messages=messages), self.assertRaises(ValueError):
                compactor(1000).prepare(ModelRequest("", messages, ()))

    def test_repeated_skill_keeps_only_latest_complete_pair_under_pressure(self):
        for count in (3, 4):
            original = repeated_skill(count)
            view, size = compactor(1000).prepare(original)
            self.assertEqual(view, repeated_skill(1))
            self.assertEqual(size, 332)
            self.assertIs(compactor(2000).prepare(original)[0], original)

    def test_skill_dedup_is_scoped_to_turn_arguments_version_body_and_success(self):
        def skill(args, content, error=False):
            return (
                AssistantMessage(tool_calls=(ToolCall("0", "load_skill", args),)),
                receipt(content, error=error),
            )

        body = json.dumps(
            {"name": "read", "version": 1, "instructions": "instructions"}
        )
        other_version = body.replace("1", "2")
        truncated = json.dumps({"truncated": True, "instructions": "prefix"})
        scope = '{"scope":"A"}'
        keep = (
            *skill(scope, body),
            UserMessage("换设备"),
            *skill(scope, body),
            *skill('{"scope":"B"}', body),
            *skill(scope, other_version),
            *skill(scope, body.replace("instructions", "other")),
            *skill(scope, body, True),
            *skill(scope, body, True),
            *skill(scope, truncated),
            *skill(scope, truncated),
        )
        request = ModelRequest("", (UserMessage("查设备"), *keep), ())
        view, _ = compactor(2000, trigger_ratio=0.3, target_ratio=0.2).prepare(request)
        self.assertEqual(view, request)
        with self.assertRaises(ContextWindowExceeded):
            compactor(350).prepare(request)

    def test_mixed_parallel_batch_with_reused_id_keeps_matching_results(self):
        old = batch("load_skill", "read")
        new = batch("update_plan", "load_skill")
        messages = (
            UserMessage("q"),
            old,
            receipt("skill" * 50),
            receipt("event", 1),
            new,
            receipt("plan"),
            receipt("skill" * 50, 1),
        )
        view, size = compactor(500).prepare(ModelRequest("", messages, ()))
        self.assertLessEqual(size, 500)
        self.assertEqual(
            view.messages,
            (
                messages[0],
                AssistantMessage(tool_calls=old.tool_calls[1:]),
                *messages[3:],
            ),
        )

    def test_fold_keeps_old_constraints_and_late_correction_in_order(self):
        request = corrected_history()
        view, size = compactor(650).prepare(request)
        self.assertLessEqual(size, 650)
        self.assertIn(request.messages[0].content, view.messages[0].content)
        self.assertIn("不得作为当前证据", view.messages[0].content)
        self.assertEqual(
            view.messages[1].tool_calls, request.messages[1].tool_calls[1:]
        )
        self.assertEqual(view.messages[2], request.messages[3])
        self.assertEqual(view.messages[3:], request.messages[5:])
        self.assertNotIn("F30002", str(view.messages))
        with self.assertRaises(ContextWindowExceeded):
            compactor(150).prepare(request)

    def test_latest_successful_plan_stays_before_superseding_correction(self):
        plan = receipt(
            '{"status":"ok","goal":"查 A","steps":[{"id":"1","title":"查 A","status":"pending"}]}'
        )
        correction = UserMessage("改查 B，撤回上述假设")
        request = ModelRequest(
            "",
            (
                UserMessage("查 A"),
                batch("update_plan"),
                receipt("old"),
                batch("update_plan"),
                plan,
                correction,
                batch("update_plan"),
                receipt('{"status":"failed"}'),
                batch("update_plan"),
                receipt("failed", error=True),
                AssistantMessage("history" * 500),
                UserMessage("继续"),
                UserMessage("复查"),
            ),
            (),
        )
        view, _ = compactor(450).prepare(request)
        self.assertEqual(
            view.messages[1:],
            (batch("update_plan"), plan, correction, *request.messages[-2:]),
        )

    def test_estimator_counts_cjk_ascii_and_json(self):
        self.assertEqual(
            [estimate_tokens(s) for s in ("", "电机A", "ASCII01234", '{}[]" ')],
            [0, 3, 3, 3],
        )
        self.assertEqual(estimate_tokens("数" * 10), 13)

    def test_prompt_schema_arguments_and_frames_count_even_at_level_zero(self):
        schema = ToolDeclaration("read", "read events", {"type": "object"})
        message = AssistantMessage(tool_calls=(ToolCall("a", "read", '{"x":42}'),))
        request = ModelRequest(
            "system", (message, ModelToolResult("a", "done", False)), (schema,)
        )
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
            raw, 4 * 4 + len("systemaread" + '{"x":42}' + "adone" + schema_text)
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
                "recheck": "引用数值或原文前须重新调用只读工具核实",
                "references": [{"pdf_page": 34}],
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

    def test_projection_statistics_cover_each_stage_and_failed_attempt(self):
        for request, limit, options, key, count in (
            (repeated_skill(4), 1000, {}, "duplicate_skills", 3),
            (corrected_history(), 650, {}, "folded_user_turns", 5),
            (window_sample(), 230, {}, "hard_limit_reductions", 1),
            (window_sample(), 230, {"keep_recent_turns": 0}, "summarized_receipts", 1),
        ):
            with self.subTest(stage=key):
                budget = compactor(limit, **options)
                view, stats = budget.prepare_with_stats(request)
                self.assertEqual(getattr(stats, key), count)
                self.assertGreaterEqual(stats.duration_ms, 0)
                self.assertEqual(stats.input_limit, limit)
                self.assertEqual(stats.reserve_output_tokens, 100)
                self.assertEqual(stats.raw_before, compactor(10000).prepare(request)[1])
                self.assertEqual(stats.raw_after, compactor(10000).prepare(view)[1])
                self.assertLessEqual(stats.estimated_input_tokens, limit)
                self.assertIsNone(stats.actual_input_tokens)
                self.assertIsNone(stats.estimate_error_tokens)
        with self.assertRaises(ContextWindowExceeded) as caught:
            compactor(60).prepare(window_sample())
        stats = caught.exception.stats
        self.assertGreater(stats.estimated_input_tokens, stats.input_limit)
        self.assertEqual(stats.raw_before, 588)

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
    async def test_run_honors_overridden_prepare(self):
        class CustomBudget(TokenBudgetCompactor):
            def prepare(self, request):
                return ModelRequest("custom", request.messages, request.tools), 100

        budget = CustomBudget()
        model = ScriptedModel(
            ModelReply(AssistantMessage("ok"), usage=ModelUsage(150, 2, 152))
        )
        agent = Agent(model, system_prompt="original", transform_context=budget)
        trace = TraceRecorder()
        await agent.run("q", on_event=trace)
        self.assertEqual(model.requests[0].system_prompt, "custom")
        self.assertIsNone(trace.runs()[0]["turns"][0]["projection"])
        self.assertEqual(budget.ratio, 1.25)
        self.assertEqual(agent.history[0], UserMessage("q"))

    async def test_overridden_prepare_cannot_send_an_unpaired_call(self):
        class BrokenBudget(TokenBudgetCompactor):
            def prepare(self, request):
                return ModelRequest("", (batch("read"),), ()), 100

        model = ScriptedModel()
        agent = Agent(model, transform_context=BrokenBudget())
        with self.assertLogs("tuagent.loop", level="ERROR"):
            result = await agent.run("q")
        self.assertEqual(result.error_code, "context_transform_error")
        self.assertFalse(model.requests)
        self.assertEqual(agent.history, (UserMessage("q"),))

    async def test_trace_calibration_error_and_unknown_usage_are_per_turn(self):
        history = (
            UserMessage("private"),
            batch("read"),
            ToolResultMessage("0", "x" * 5000),
        )
        model = ScriptedModel(
            ModelReply(batch("unknown"), "tool_calls", ModelUsage(750, 2, 752)),
            ModelReply(AssistantMessage("ok")),
        )
        trace = TraceRecorder()
        agent = Agent(model, transform_context=compactor(500), history=history)
        await agent.continue_run(on_event=trace)
        first, second = trace.runs()[0]["turns"]
        one, two = first["projection"], second["projection"]
        self.assertEqual(one["raw_after"], 500)
        self.assertEqual(one["estimated_input_tokens"], 500)
        self.assertEqual(one["actual_input_tokens"], 750)
        self.assertEqual(one["estimate_error_tokens"], -250)
        self.assertEqual(two["calibration_ratio"], 1.25)
        self.assertEqual(two["estimated_input_tokens"], 500)
        self.assertIsNone(two["actual_input_tokens"])
        self.assertIsNone(two["estimate_error_tokens"])
        self.assertNotIn("private", json.dumps(trace.runs()))

    async def test_diagnosis_factories_separate_window_reserve_and_run_cap(self):
        window = WindowArgs(table_name="sim_normal", last_seconds=60)
        for factory, args in (
            (build_diagnosis_agent, (Path("."),)),
            (diagnosis_agent, (window, Path("."))),
        ):
            with self.subTest(factory=factory.__name__):
                model = ScriptedModel(
                    ModelReply(AssistantMessage("ok"), usage=ModelUsage(6, 2, 8))
                )
                trace = TraceRecorder()
                agent = factory(
                    model,
                    *args,
                    max_context_tokens=500,
                    reserve_output_tokens=450,
                    token_counter=len,
                )
                result = await agent.run("q", on_event=trace)
                self.assertEqual(result.error_code, "context_window_exceeded")
                self.assertFalse(model.requests)
                stats = trace.runs()[0]["turns"][0]["projection"]
                self.assertEqual(stats["input_limit"], 50)
                self.assertEqual(stats["reserve_output_tokens"], 450)
                self.assertEqual(
                    stats["raw_before"],
                    stats["system_tokens"] + stats["tool_schema_tokens"] + 5,
                )
                self.assertGreater(stats["tool_schema_tokens"], 0)
                self.assertIsNone(stats["actual_input_tokens"])
                agent = factory(model, *args, max_total_tokens=8)
                result = await agent.run("q", on_event=trace)
                self.assertEqual(result.error_code, "token_budget_exceeded")
                stats = trace.runs()[1]["turns"][0]["projection"]
                self.assertEqual(stats["input_limit"], 64000 - 4096)
                self.assertEqual(stats["actual_input_tokens"], 6)
                with self.assertRaises(ValueError):
                    factory(
                        model, *args, max_context_tokens=500, reserve_output_tokens=500
                    )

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

    async def test_tiny_receipt_window_stops_before_provider_and_can_resume(self):
        user, calls, result = window_sample().messages
        history = (user, calls, ToolResultMessage("0", result.content))
        model = ScriptedModel(ModelReply(AssistantMessage("ok")))
        agent = Agent(model, history=history, transform_context=compactor(60))
        self.assertEqual(
            (await agent.continue_run()).error_code, "context_window_exceeded"
        )
        self.assertFalse(model.requests)
        self.assertEqual(agent.history, history)
        resumed = Agent(model, history=agent.history, transform_context=compactor(230))
        self.assertEqual((await resumed.continue_run()).status, "completed")
        self.assertEqual(resumed.history[:-1], history)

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

    async def test_short_session_request_and_history_match_without_transform(self):
        history = (
            UserMessage("排查"),
            batch("read", "read"),
            ToolResultMessage("0", '{"status":"ok"}', details={"nested": [1]}),
            ToolResultMessage("1", "failed", True, "no_data"),
        )
        original = deepcopy(history)
        outputs = []
        for transform in (None, TokenBudgetCompactor()):
            model = ScriptedModel(ModelReply(AssistantMessage("ok")))
            agent = Agent(
                model,
                history=history,
                system_prompt="system",
                transform_context=transform,
            )
            result = await agent.continue_run()
            outputs.append((model.requests, result, agent.history))
        self.assertEqual(outputs[0], outputs[1])
        self.assertEqual(history, original)
        self.assertEqual(outputs[1][-1][:-1], original)

    async def test_archive_matches_across_full_compressed_and_restored_requests(self):
        def scan(table, ref):
            page = {
                "status": "ok",
                "source": {"table_name": table, "profile_version": "v1"},
                "events": [{"ref": ref, "code": "F30002"}],
                "code_field": "fault_code",
                "new_trigger_count": 1,
                "detail": "x" * 40000,
            }
            call = ToolCall("0", "find_code_events", json.dumps({"table_name": table}))
            return (
                AssistantMessage(tool_calls=(call,)),
                ToolResultMessage("0", json.dumps(page), details=page),
            )

        def submit(ref):
            payload = {
                "subject_type": "fault",
                "title": "test",
                "summary": "test",
                "table_name": "B",
                "profile_version": "v1",
                "requested_range_beijing": "range",
                "coverage_summary": "ok",
                "events": [
                    {
                        "event_ref": ref,
                        "code": "F30002",
                        "code_field": "fault_code",
                        "note": "ok",
                    }
                ],
            }
            call = ToolCall("0", "submit_diagnosis_record", json.dumps(payload))
            return ModelReply(AssistantMessage(tool_calls=(call,)), "tool_calls")

        history = (
            UserMessage("查 A"),
            *scan("A", "old-ref"),
            UserMessage("更正，改查 B"),
            *scan("B", "current-ref"),
        )
        original = deepcopy(history)
        outcomes = []
        for limit, restore in ((150000, False), (50000, False), (50000, True)):
            with (
                self.subTest(limit=limit, restore=restore),
                TemporaryDirectory() as tmp,
            ):
                store = JsonlSessionStore(Path(tmp) / "session.jsonl")
                if restore:
                    store.save(history)
                model = ScriptedModel(
                    submit("old-ref"),
                    submit("current-ref"),
                    ModelReply(AssistantMessage("ok")),
                )
                agent = build_diagnosis_agent(
                    model,
                    Path(tmp),
                    history=store.load() if restore else history,
                    token_counter=len,
                    max_context_tokens=limit,
                    reserve_output_tokens=4096,
                )
                committed = []

                async def checkpoint(point, target=committed):
                    target.extend(point.committed_messages)

                result = await agent.continue_run(on_checkpoint=checkpoint)
                self.assertEqual(result.status, "completed")
                self.assertEqual(agent.history[: len(history)], original)
                self.assertEqual(tuple(committed), agent.history[len(history) :])
                self.assertEqual(history, original)
                self.assertEqual(
                    agent.history[-4].details["status"], "evidence_mismatch"
                )
                self.assertEqual(agent.history[-2].details["status"], "accepted")
                for request in model.requests:
                    self.assertEqual(request.messages[3], history[3])
                    self.assertEqual(
                        json.loads(request.messages[2].content).get("compacted", False),
                        limit == 50000,
                    )
                if restore:
                    self.assertEqual(store.load(), original)
                outcomes.append((agent.history, tool_receipts(agent.history)))
        self.assertEqual(outcomes[0], outcomes[1])
        self.assertEqual(outcomes[1], outcomes[2])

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
