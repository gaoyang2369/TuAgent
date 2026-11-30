import inspect
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from check_overvoltage_report import verify
from fakes import ScriptedModel
from test_telemetry import MemorySource, OVERHEAT, OVERVOLTAGE
from tuagent import (
    Agent,
    AssistantMessage,
    ModelReply,
    ToolCall,
    ToolExecutor,
    ToolOutput,
    ToolRegistry,
    ToolResultMessage,
)
from tuagent.diagnosis import (
    diagnosis_agent,
    event_question,
    event_scan,
    run_diagnosis,
    save_diagnosis,
    stop_report,
    text_sha256,
    tool_receipts,
)
from tuagent.diagnosis.report import thermal_history
from tuagent.diagnosis.runner import _finish_voltage
from tuagent.diagnosis.voltage import voltage_read
from tuagent.telemetry import register_telemetry_tools
from tuagent.telemetry.contracts import QueryArgs, WindowArgs
from tuagent.telemetry.data import beijing

START, SPLIT, END = 1795363200000, 1795395600000, 1795427400000
T = 1795426809000
SCOPE = WindowArgs(table_name=OVERVOLTAGE, start_ms=START, end_ms=END)
ARCHIVE = Path(__file__).resolve().parents[1] / "docs/diagnosis"


def event_call(**bounds):
    return ToolCall(
        "events", "find_code_events", json.dumps({"table_name": OVERVOLTAGE, **bounds})
    )


def reply(text="", *calls):
    return ModelReply(AssistantMessage(text, calls), "tool_calls" if calls else "stop")


def summary_call(scope, fields, bucket_seconds, metrics):
    return ToolCall(
        "summary",
        "summarize_telemetry",
        json.dumps(
            {
                **scope.model_dump(exclude_none=True),
                "fields": fields,
                "bucket_seconds": bucket_seconds,
                "metrics": metrics,
            }
        ),
    )


class DiagnosisTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        source = MemorySource()
        self.source = source
        source.data[OVERVOLTAGE] = [
            {
                "timestamp": str(ms),
                "id": 432642 + (ms - T) // 3000,
                "fault_code": "F30002" if (ms - START) % 1800000 == 609000 else "0",
                "dc_voltage": 800.0,
            }
            for ms in range(START, END, 3000)
        ]

    def register(self, registry, **kwargs):
        register_telemetry_tools(
            registry, source=self.source, clock_ms=lambda: END, **kwargs
        )

    async def test_latest_is_independent_of_both_list_limits_and_split_order(self):
        registry = ToolRegistry()
        self.register(registry)
        executor = ToolExecutor(registry)

        async def read(lo, hi):
            call = event_call(start_ms=lo, end_ms=hi)
            result = await executor.execute(call)
            return tool_receipts((AssistantMessage(tool_calls=(call,)), result))[0]

        whole = await read(START, END)
        page = whole["result"]
        self.assertEqual(page["new_trigger_count"], 36)
        self.assertTrue(page["content_truncated"])
        generated = "本次可见 20 条事件。"
        scan = event_scan([whole], SCOPE)
        markdown = stop_report([whole], SCOPE, scan, generated)
        self.assertEqual(len(page["events"]), 19)
        self.assertIn("可见 19 条", markdown)
        self.assertNotIn("可见 20 条", markdown)
        self.assertLess(page["events"][-1]["trigger"]["timestamp_ms"], T)
        self.assertEqual(
            event_scan([whole], SCOPE).latest["trigger"]["timestamp_ms"], T
        )
        with patch("tuagent.telemetry.events._EVENT_LIMIT", 1):
            capped = (await read(START, END))["result"]
            self.assertTrue(capped["events_truncated"])
            self.assertEqual(len(capped["events"]), 1)
            self.assertEqual(
                capped["latest_confirmed_trigger"], page["latest_confirmed_trigger"]
            )

        first, second = await read(START, SPLIT), await read(SPLIT, END)
        for part in (first, second):
            self.assertEqual(part["result"]["new_trigger_count"], 18)
            self.assertFalse(part["result"]["content_truncated"])
            del part["result"][
                "latest_confirmed_trigger"
            ]  # Earlier, complete receipts.
        self.assertIsNone(event_scan([second], SCOPE))
        self.assertEqual(
            event_scan([second, first], SCOPE).latest["trigger"]["timestamp_ms"], T
        )

    async def test_business_entry_reviews_stop_but_counts_without_review(self):
        relative = WindowArgs(
            table_name=OVERVOLTAGE, last_seconds=(END - START) // 1000
        )
        call = event_call(last_seconds=relative.last_seconds)
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            stopped = await run_diagnosis(
                ScriptedModel(reply("", call), reply("初稿"), reply("复核原文")),
                relative,
                Path("."),
                "最近一次停机怎么回事",
            )
            counted = await run_diagnosis(
                ScriptedModel(reply("", call), reply("模型计数原文")),
                relative,
                Path("."),
                "跳闸了几次",
            )
        self.assertEqual(stopped["resolved_range"], [START, END])
        self.assertIn(str(T), stopped["review_prompt"])
        self.assertEqual(stopped["report"], "复核原文")
        self.assertIsNone(counted["review_prompt"])
        self.assertEqual(counted["report"], "模型计数原文")
        self.assertIn("36 次", counted["markdown"])
        self.assertIn("21400 点", counted["markdown"])
        self.assertNotIn("17:40:09", counted["markdown"])

    async def test_zero_and_continued_latch_do_not_review(self):
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            for carried in (False, True):
                with self.subTest(carried=carried):
                    self.source.data[OVERVOLTAGE] = [
                        {
                            "timestamp": str(ms),
                            "id": i,
                            "fault_code": "F30002" if carried else "0",
                        }
                        for i, ms in enumerate(range(START - 3000, START + 6000, 3000))
                    ]
                    scope = WindowArgs(
                        table_name=OVERVOLTAGE, start_ms=START, end_ms=START + 6000
                    )
                    model = ScriptedModel(
                        reply("", event_call(start_ms=START, end_ms=scope.end_ms)),
                        reply("初稿"),
                    )
                    record = await run_diagnosis(
                        model, scope, Path("."), "最近一次停机怎么回事"
                    )
                    self.assertEqual(len(model.requests), 2)
                    self.assertIn("0 次", record["markdown"])
                    self.assertEqual("从窗前延续的锁存" in record["markdown"], carried)

    async def test_specified_code_survives_initial_split_and_retry(self):
        start = 1795424400000
        scope = WindowArgs(table_name=OVERVOLTAGE, start_ms=start, end_ms=END)
        question = "最近一次 F07900 停机是什么原因？"
        whole = event_call(start_ms=start, end_ms=END, target_code="F07900")
        wrong = event_call(start_ms=start, end_ms=END, target_code="F30002")
        left = event_call(start_ms=start, end_ms=T)
        right = event_call(start_ms=T, end_ms=END, target_code="F07900")
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            for steps in ((whole,), (left, right), (wrong,)):
                with self.subTest(steps=steps):
                    model_steps = [reply("", call) for call in steps] + [reply("初稿")]
                    if steps == (wrong,):
                        model_steps.extend((reply("", whole), reply("补查")))
                    record = await run_diagnosis(
                        ScriptedModel(*model_steps), scope, Path("."), question
                    )
                    self.assertIn(
                        "F07900 在请求窗内可确认的新触发为 0 次", record["markdown"]
                    )
                    self.assertNotIn("最近一次 F30002", record["markdown"])
                    self.assertIsNone(record["review_prompt"])
                    if steps == (wrong,):
                        rejected = record["receipts"][0]
                        self.assertTrue(rejected["is_error"])
                        self.assertEqual(
                            rejected["result"]["status"], "target_code_conflict"
                        )
                        self.assertEqual(rejected["result"]["target_code"], "F07900")
                    self.assertTrue(
                        all(
                            r["result"]["target_code"] == "F07900"
                            for r in record["receipts"]
                            if not r["is_error"]
                        )
                    )
            self.source.data[OVERVOLTAGE][-2]["fault_code"] = "F07900"
            record = await run_diagnosis(
                ScriptedModel(
                    reply("", left), reply("", right), reply("初稿"), reply("复核原文")
                ),
                scope,
                Path("."),
                question,
            )
            self.assertIn(question, record["review_prompt"])
            self.assertIn("/F07900/", record["review_prompt"])
            self.assertIn("1 次", record["markdown"])

    async def test_alarm_count_and_running_alarm_explanation(self):
        start = T - 900_000
        scope = WindowArgs(table_name=OVERHEAT, start_ms=start, end_ms=T)
        self.source.data[OVERHEAT] = [
            {
                "timestamp": str(ms),
                "id": 427339 + i,
                "status": "RUNNING",
                "fault_code": "0",
                "alarm_code": "A07910" if i == 96 else "0",
            }
            for i, ms in enumerate(range(start, T, 3000))
        ]
        call = event_call(
            table_name=OVERHEAT, start_ms=start, end_ms=T, code_field="alarm_code"
        )
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            for question in ("这段时间报警触发了几次", "这段时间报警了几次"):
                with self.subTest(question=question):
                    record = await run_diagnosis(
                        ScriptedModel(reply("", call), reply("初稿")),
                        scope,
                        Path("."),
                        question,
                    )
                    self.assertEqual(record["status"], "completed")
                    self.assertIsNone(record["review_prompt"])
                    self.assertIn(
                        "报警在请求窗内可确认的新触发为 1 次", record["markdown"]
                    )
                    self.assertIn("实有 300 点，预期 300 点", record["markdown"])
            record = await run_diagnosis(
                ScriptedModel(reply("", call), reply("初稿"), reply('{"cause":""}')),
                scope,
                Path("."),
                "请解释这次 A07910 报警",
            )
        title, body = record["markdown"].split("\n", 1)
        self.assertIn("报警", title)
        self.assertIn("报警 A07910", body)
        self.assertIn("行 ID 427435", body)
        self.assertNotIn("停机", record["markdown"])
        self.assertEqual(
            event_question("最近一次报警后跳闸是什么原因").field, "fault_code"
        )

    async def test_window_voltage_minimum_survives_delivery(self):
        stats_scope = WindowArgs(table_name=OVERVOLTAGE, start_ms=T - 30000, end_ms=T)
        for row in self.source.data[OVERVOLTAGE]:
            if row["timestamp"] == str(T - 30000):
                row["dc_voltage"] = 556.405
                break

        def answer(request):
            stats = json.loads(request.messages[-1].content)["buckets"][0]["signals"][
                "dc_voltage"
            ]
            low = stats["min"]
            return reply(
                f"{stats['valid_points']} 个有效点，最低 {low['value']} V，行 {low['id']}。"
            )

        question = "最后一次跳闸前 30 秒母线电压最低是多少"
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            record = await run_diagnosis(
                ScriptedModel(
                    reply("", event_call(start_ms=START, end_ms=END)),
                    reply("", summary_call(stats_scope, ["dc_voltage"], 30, ["min"])),
                    answer,
                ),
                SCOPE,
                Path("."),
                question,
            )
        self.assertEqual(
            record["markdown"], "10 个有效点，最低 556.405 V，行 432632。\n"
        )
        self.assertIsNone(record["review_prompt"])
        self.assertEqual(
            [r["tool"] for r in record["receipts"]],
            ["find_code_events", "summarize_telemetry"],
        )
        for suffix in (
            "触发后 30 秒母线电压是多少",
            "触发时母线电压的均值",
            "跳闸时母线电压变化率",
        ):
            self.assertIsNone(event_question("最后一次" + suffix))

    async def test_thermal_bucket_means_are_independent_of_query_order(self):
        width = 1800000
        start = T - 6 * width
        scope = WindowArgs(table_name=OVERHEAT, start_ms=start, end_ms=T + width)
        self.source.definitions["motor_load_rate"]["canonical_unit"] = "%"
        self.source.definitions["motor_temp"]["canonical_unit"] = "°C"
        self.source.data[OVERHEAT] = [
            {
                "timestamp": str(start + i * width),
                "id": i,
                "motor_load_rate": 119.19 + i,
                "motor_temp": 116.51 + i if i != 6 else None,
            }
            for i in range(7)
        ]
        registry = ToolRegistry()
        self.register(registry)
        executor = ToolExecutor(registry)

        async def read(fields):
            call = summary_call(scope, fields, 1800, ["mean"])
            result = await executor.execute(call)
            self.assertFalse(result.is_error, result.content)
            return tool_receipts((AssistantMessage(tool_calls=(call,)), result))[0]

        load = await read(["motor_load_rate"])
        temp = await read(["motor_temp"])
        both = await read(["motor_temp", "motor_load_rate"])
        both["result"]["buckets"].reverse()
        expected = [
            f"- [{beijing(start + i * width)}, {beijing(start + (i + 1) * width)}) 均值："
            f"motor_load_rate {119.19 + i:.2f} %"
            + (f"，motor_temp {116.51 + i:.2f} °C" if i != 6 else "")
            for i in range(7)
        ]
        for receipts in ([both], [load, temp], [temp, load]):
            lines, alarm = thermal_history(receipts, scope, T)
            self.assertEqual(lines.splitlines(), expected)
            self.assertIsNone(alarm)

    def test_manual_pairs_code_and_document_and_uses_reported_scope(self):
        record = json.loads((ARCHIVE / "F30002.record.json").read_text("utf8"))
        receipts = record["receipts"]
        scope = WindowArgs.model_validate(record["window"])
        scan = event_scan(receipts, scope)
        heading = next(
            r["result"] for r in receipts if r["tool"] == "lookup_drive_code"
        )
        search, hit = next(
            (r["result"], h)
            for r in receipts
            if r["tool"] == "search_manual"
            for h in r["result"]["hits"]
            if h["kind"] == "cause" and h["code"] == "F30002"
        )
        heading["reference"]["pdf_page"] = 10
        hit["reference"]["pdf_page"] = 11
        other = {
            **hit,
            "reference": {**hit["reference"], "sha256": "b" * 64},
            "excerpt": "Wrong document.",
        }
        first = {**hit, "excerpt": "First cause from the matching manual."}
        second = {**hit, "excerpt": "Another cause. Excess regenerative energy."}
        search["hits"] = [
            other,
            {**first, "code": "F07900", "excerpt": "Wrong code."},
            first,
            second,
        ]
        for status in ("matches_supplied_scope", "document_scope_only"):
            hit["applicability"]["status"] = status
            for preferred, expected in (
                ("Excess regenerative energy.", "Excess regenerative energy."),
                ("Wrong document.", first["excerpt"]),
                ("", first["excerpt"]),
            ):
                with self.subTest(status=status, preferred=preferred):
                    md = stop_report(
                        receipts, scope, scan, json.dumps({"cause": preferred})
                    )
                    self.assertIn("见 PDF 第 10 页", md)
                    self.assertIn(f"见 PDF 第 11 页：“{expected}”（{status}）", md)
                    self.assertEqual("触发前测到负轴功率" in md, expected == preferred)

    async def test_telemetry_registry_is_reusable_and_diagnosis_normalizes_target(self):
        self.assertNotIn(
            "event_target_code", inspect.signature(register_telemetry_tools).parameters
        )
        registry = ToolRegistry()
        self.register(registry)
        executor = ToolExecutor(registry)
        bounds = {"start_ms": T - 3000, "end_ms": T + 1}
        for target, count in (("F07900", 0), ("F30002", 1), (None, 1)):
            receipt = await executor.execute(event_call(**bounds, target_code=target))
            self.assertEqual(receipt.details["new_trigger_count"], count)
            self.assertEqual(receipt.details["target_code"], target)
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            agent = diagnosis_agent(
                ScriptedModel(), SCOPE, Path("."), event_target_code="f30002"
            )
        scoped = agent.tool_executor()
        self.assertEqual(scoped.declarations()[:4], executor.declarations())
        receipt = await scoped.execute(event_call(**bounds, target_code="f30002"))
        self.assertEqual(receipt.details["new_trigger_count"], 1)
        self.assertEqual(receipt.details["target_code"], "F30002")
        self.source.data[OVERVOLTAGE] = [
            {"timestamp": str(T - 3000), "id": 1, "alarm_code": "0"},
            {"timestamp": str(T), "id": 2, "alarm_code": "A07910"},
        ]
        warning = await scoped.execute(
            event_call(**bounds, code_field="alarm_code", target_code="A07910")
        )
        self.assertEqual(warning.details["new_trigger_count"], 1)
        self.assertEqual(warning.details["target_code"], "A07910")

    async def test_supplementary_voltage_query_keeps_agent_context(self):
        context = object()
        seen = []
        agent = Agent(ScriptedModel(), context=context)

        async def query(args, ctx):
            seen.append(ctx.context)
            return ToolOutput('{"page":{"next_cursor":null}}')

        agent.tools.register("query_telemetry", "Check context", QueryArgs, query)
        receipts = []
        await _finish_voltage(
            agent, receipts, SCOPE, {"trigger": {"timestamp_ms": T}}, True
        )
        self.assertEqual(seen, [context])
        self.assertFalse(receipts[0]["is_error"])

    async def test_count_and_trigger_voltage_use_the_same_event_row(self):
        rows = self.source.data[OVERVOLTAGE]
        for row in rows:
            row["dc_voltage"] = 800.0
        point = next(row for row in rows if row["timestamp"] == str(T))
        rows.append({**point, "id": rows[-1]["id"] + 1, "dc_voltage": 930.0})
        question = "跳闸了几次，最后一次触发时母线电压是多少"
        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            record = await run_diagnosis(
                ScriptedModel(
                    reply("", event_call(start_ms=START, end_ms=END)),
                    reply("初稿"),
                    reply("复核"),
                ),
                SCOPE,
                Path("."),
                question,
            )
        self.assertIn("36 次", record["markdown"])
        self.assertIn("触发点母线电压 | 800.0 V", record["markdown"])
        self.assertNotIn("930.0", record["markdown"])
        self.assertIn(question, record["review_prompt"])
        self.assertIsNone(event_question("今天减速时母线过压，手册列了哪些原因"))
        self.assertIsNone(event_question("跳闸了几次，电流多大"))

    async def test_paged_duplicate_peak_and_incomplete_observations(self):
        archive = json.loads((ARCHIVE / "F30002.record.json").read_text("utf8"))
        original = archive["receipts"][-1]["result"]["data"]
        rows = [{"id": p["id"], **p["values"]} for p in original]
        rows.append({**rows[-1], "id": rows[-1]["id"] + 1, "dc_voltage": 930.0})
        self.source.data[OVERVOLTAGE] = rows
        start, end = T - 30000, T + 30001
        scope = WindowArgs(table_name=OVERVOLTAGE, start_ms=start, end_ms=end)
        wrong = "本次母线电压的采样峰值为 1800.0 V，事件列表可见 20 条。"
        query = ToolCall(
            "volts",
            "query_telemetry",
            json.dumps(
                {
                    "table_name": OVERVOLTAGE,
                    "mode": "window",
                    "fields": ["dc_voltage"],
                    "start_ms": start,
                    "end_ms": end,
                    "limit": 21,
                }
            ),
        )

        async def diagnose():
            model = ScriptedModel(
                reply("", event_call(start_ms=start, end_ms=end)),
                reply("初稿"),
                reply("", query),
                reply(wrong),
            )
            return await run_diagnosis(
                model, scope, Path("."), "请结合手册解释最近一次停机"
            )

        with patch("tuagent.diagnosis.runner.register_telemetry_tools", self.register):
            record = await diagnose()
            receipts = record["receipts"]
            self.assertIn("复核原请求", record["review_prompt"])
            self.assertEqual(record["report"], wrong)
            self.assertNotIn("1800.0", record["markdown"])
            self.assertNotIn("20 条", record["markdown"])
            self.assertIn("触发点母线电压 | 800.0 V", record["markdown"])
            self.assertIn("全窗采样峰值首次出现 | 930.0 V", record["markdown"])
            self.assertIn("22 行、21 个时刻", record["markdown"])
            cursor = receipts[-2]["result"]["page"]["next_cursor"]
            self.assertTrue(cursor)
            self.assertEqual(json.loads(receipts[-1]["arguments"])["cursor"], cursor)
            self.assertFalse(voltage_read(receipts[:-1], scope, start, end).complete)
            # Keep the original manual and multi-field reads, replace just the
            # archival voltage read with the actual first page of this 22-row window.
            archived_scan = WindowArgs.model_validate(archive["window"])
            archive["receipts"] = archive["receipts"][:-1] + [receipts[-2]]
            with self.assertRaisesRegex(ValueError, "分页终点"):
                verify(archive, archive["markdown"], Path("unused.pdf"))
            archive["receipts"].append(receipts[-1])
            complete = stop_report(
                archive["receipts"],
                archived_scan,
                event_scan(archive["receipts"], archived_scan),
                archive["report"],
            )
            self.assertIn("全窗采样峰值首次出现 | 930.0 V", complete)
            rows.pop(3)
            partial = await diagnose()
            self.assertIn("partial_coverage", partial["markdown"])
            self.assertIn("全窗峰值待核实", partial["markdown"])
            self.assertIn("已读有效行的最高观测值 | 930.0 V", partial["markdown"])

    def test_body_cannot_contradict_receipts_even_if_record_matches_file(self):
        record = json.loads((ARCHIVE / "F30002.record.json").read_text("utf8"))
        scope = WindowArgs.model_validate(record["window"])
        receipts = record["receipts"]
        wrong = "本次母线电压的采样峰值为 1800.0 V。事件列表可见 20 条。"
        record["report"] = wrong
        record["provenance"]["report_sha256"] = text_sha256(wrong)
        clean = stop_report(receipts, scope, event_scan(receipts, scope), wrong)
        self.assertEqual(clean.count("800.0 V"), 1)
        self.assertNotIn("1800.0 V", clean)
        changed = wrong + "\n\n" + clean + "\n"
        record["markdown"] = changed
        record["provenance"]["markdown_sha256"] = text_sha256(changed)
        with self.assertRaisesRegex(ValueError, "正文与工具记录不一致"):
            verify(record, changed, Path("unused.pdf"))

    def test_archived_markdown_renders_byte_for_byte(self):
        record = json.loads((ARCHIVE / "F30002.record.json").read_bytes())
        scope = WindowArgs.model_validate(record["window"])
        scan = event_scan(record["receipts"], scope)
        markdown = stop_report(record["receipts"], scope, scan, record["report"]) + "\n"
        self.assertEqual(markdown.encode("utf8"), (ARCHIVE / "F30002.md").read_bytes())

    def test_reused_call_id_preserves_both_receipts(self):
        a = ToolCall("same", "lookup_drive_code", '{"code":"F30002"}')
        b = ToolCall("same", "search_manual", '{"query":"原因"}')
        rows = tool_receipts(
            (
                AssistantMessage(tool_calls=(a,)),
                ToolResultMessage("same", '"标题"'),
                AssistantMessage(tool_calls=(b,)),
                ToolResultMessage("same", '"原因原句"'),
            )
        )
        self.assertEqual(
            [(r["turn"], r["tool"], r["arguments"], r["result"]) for r in rows],
            [(1, a.name, a.arguments, "标题"), (2, b.name, b.arguments, "原因原句")],
        )

    def test_repeated_save_keeps_each_success_and_failure_separate(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "stop.md"
            report, evidence = save_diagnosis(
                {"status": "completed", "markdown": "第一次"}, target
            )
            failed_report, failure = save_diagnosis({"status": "failed"}, target)
            next_report, next_record = save_diagnosis(
                {"status": "completed", "markdown": "第二次"}, target
            )
            self.assertIsNone(failed_report)
            self.assertEqual(json.loads(failure.read_text("utf8"))["status"], "failed")
            self.assertNotEqual(report, next_report)
            for md, record, expected in (
                (report, evidence, "第一次"),
                (next_report, next_record, "第二次"),
            ):
                self.assertEqual(md.read_text("utf8"), expected)
                self.assertEqual(
                    json.loads(record.read_text("utf8"))["markdown"], expected
                )

    def test_checks_delivered_values_together_even_with_updated_digest(self):
        md = (ARCHIVE / "F30002.md").read_text("utf8")
        record = json.loads((ARCHIVE / "F30002.record.json").read_text("utf8"))
        for old, wrong in (
            ("800.0", "1800.0"),
            ("800.0 V", "800.0 kV"),
            ("17:40:09", "17:40:06"),
            ("行 ID 432642", "行 ID 432641"),
            ("motor regenerates too much energy.", "line supply voltage too high."),
            ("PDF 第 905 页", "PDF 第 904 页"),
        ):
            with self.subTest(old=old):
                changed = md.replace(old, wrong)
                record["provenance"]["markdown_sha256"] = text_sha256(changed)
                with self.assertRaisesRegex(ValueError, "工具记录不一致"):
                    verify(record, changed, Path("unused.pdf"))
        record["report"] = record["report"].replace("800.0", "1800.0")
        with self.assertRaisesRegex(ValueError, "生成原文"):
            verify(record, md, Path("unused.pdf"))
