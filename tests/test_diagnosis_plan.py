import inspect
import json
import unittest
from pathlib import Path
from typing import get_args

from pydantic import ValidationError

from fakes import ScriptedModel
from tuagent import AssistantMessage, ModelReply, ToolCall, ToolExecutor, ToolRegistry
from tuagent.diagnosis import build_diagnosis_agent, load_builtin_diagnosis_skills
from tuagent.diagnosis.plan import PlanArgs, register_plan_tool
from tuagent.telemetry.contracts import TableName, WindowArgs


class PlanTests(unittest.IsolatedAsyncioTestCase):
    def test_strict_schema_and_limits(self):
        good = {"goal": "检查设备", "steps": [{"id": "1", "title": "读取运行状态", "status": "pending"}]}
        self.assertIsNone(PlanArgs.model_validate(good).steps[0].detail)
        for status in ("pending", "in_progress", "done", "skipped", "failed"):
            PlanArgs.model_validate({**good, "steps": [{**good["steps"][0], "status": status}]})
        invalid = [
            {**good, "extra": True}, {**good, "goal": 12}, {**good, "goal": ""},
            {**good, "goal": "x" * 161}, {**good, "steps": []},
            {**good, "steps": good["steps"] * 9},
        ]
        for key, value in (
            ("id", ""), ("id", "x" * 33), ("id", True), ("id", 1.0), ("title", ""),
            ("title", "x" * 65), ("status", "complete"), ("detail", "x" * 201),
            ("extra", "unexpected"),
        ):
            invalid.append({**good, "steps": [{**good["steps"][0], key: value}]})
        for payload in invalid:
            with self.subTest(payload=payload), self.assertRaises(ValidationError):
                PlanArgs.model_validate(payload)

    def test_nonblank_text_and_unique_normalized_ids(self):
        step = {"id": 1, "title": "  读取状态  ", "status": "pending"}
        plan = PlanArgs(goal="  检查设备  ", steps=[step])
        self.assertEqual((plan.goal, plan.steps[0].id, plan.steps[0].title), ("检查设备", "1", "读取状态"))
        self.assertEqual(PlanArgs(goal="检查", steps=[{**step, "id": "  1  "}]).steps[0].id, "1")
        for args in (
            {"goal": " \t\n", "steps": [step]},
            {"goal": "检查", "steps": [{**step, "title": " \t\n"}]},
            {"goal": "检查", "steps": [{**step, "id": " \t\n"}]},
            {"goal": "检查", "steps": [step, {**step, "id": " 1 "}]},
            {"goal": "检查", "steps": [step, {**step, "id": "1"}]},
            {"goal": "检查", "steps": [step, step]},
        ):
            with self.subTest(args=args), self.assertRaises(ValidationError):
                PlanArgs.model_validate(args)

    async def test_serial_receipt_round_trip(self):
        registry = ToolRegistry()
        register_plan_tool(registry)
        executor = ToolExecutor(registry)
        self.assertFalse(executor.is_read_only("update_plan"))
        declaration = executor.declarations()[0]
        self.assertFalse(declaration.parameters["additionalProperties"])
        self.assertFalse(declaration.parameters["$defs"]["PlanStep"]["additionalProperties"])
        for status in ("in_progress", "done"):
            args = {"goal": "检查 1# 变频电机", "steps": [
                {"id": "1", "title": "读取状态", "status": status, "detail": "已核对覆盖"}
            ]}
            result = await executor.execute(ToolCall(status, "update_plan", json.dumps(args)))
            self.assertFalse(result.is_error)
            self.assertEqual(result.details, {"status": "ok", **args})
            self.assertEqual(json.loads(result.content), result.details)

    async def test_optional_context_registration_and_legacy_call(self):
        model = ScriptedModel(ModelReply(AssistantMessage("请选择设备")))
        aliases = {"sim_normal": "一号泵"}
        agent = build_diagnosis_agent(
            model, Path("."), device_aliases=aliases,
            extra_system_prompt="当前北京时间 2026-12-01T12:00:00+08:00",
        )
        self.assertIn("update_plan", [t.name for t in agent.tool_executor().declarations()])
        await agent.run("运行情况如何")
        prompt = model.requests[0].system_prompt
        for text in ("一号泵", "当前北京时间", "3600", "86400", "简短询问", "禁止输出过程旁白"):
            self.assertIn(text, prompt)
        self.assertEqual(aliases, {"sim_normal": "一号泵"})
        old_model = ScriptedModel(ModelReply(AssistantMessage("完成")))
        legacy = build_diagnosis_agent(
            old_model, Path("."), window=WindowArgs(table_name="sim_normal", last_seconds=60),
            enable_plan_tool=False,
        )
        self.assertEqual(len(legacy.tool_executor().declarations()), 9)
        await legacy.run("查询")
        self.assertIn("60 秒", old_model.requests[0].system_prompt)
        params = inspect.signature(build_diagnosis_agent).parameters
        for name, default in (("device_aliases", None), ("extra_system_prompt", None), ("enable_plan_tool", True)):
            self.assertEqual(params[name].default, default)
            self.assertEqual(params[name].kind, inspect.Parameter.KEYWORD_ONLY)
        self.assertEqual(set(get_args(TableName)), {
            "sim_normal", "sim_f07900_blocked", "sim_f30002_overvoltage", "sim_f07011_overtemp",
        })

    def test_report_and_skills_keep_evidence_and_output_contract(self):
        skills = load_builtin_diagnosis_skills()
        report = skills.get("operational-report").body
        for title in ("一、综合健康结论", "二、运行状态与可用率", "三、故障与报警态势",
                      "四、关键运行参数评估", "五、运维排查与整改建议", "六、统计范围说明"):
            self.assertIn(title, report)
        for term in ("donut", "bar", "line", "严禁编造数据点", "null", "trend_buckets", "event_buckets"):
            self.assertIn(term, report)
        for name in ("operational-report", "fault-diagnosis", "telemetry-analysis", "diagnostic-report"):
            body = skills.get(name).body
            for term in ("模拟", "仿真", "G120_SIM", "字典一致性", "独立核验", "不代表当前瞬时值",
                         "占比分母", "已证实因果", "观测峰值不是配置阈值", "仅文档适用范围"):
                self.assertNotIn(term, body, (name, term))
            self.assertNotIn("## 交互与输出纪律", body)
            self.assertNotIn("逐表查询并分别列示", body)
