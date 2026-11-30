import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from fakes import ScriptedModel
from tuagent import (
    AssistantMessage,
    ModelReply,
    ModelToolResult,
    Skill,
    SkillLoadError,
    SkillMeta,
    SkillRegistry,
    ToolCall,
    ToolExecutor,
    ToolRegistry,
    register_skill_tools,
)
from tuagent.diagnosis import diagnosis_agent, load_builtin_diagnosis_skills
from tuagent.skills import load_skill
from tuagent.telemetry.contracts import WindowArgs


class SkillTests(unittest.IsolatedAsyncioTestCase):
    def test_frontmatter_and_atomic_discovery(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            path = root / "first" / "SKILL.md"
            path.parent.mkdir()
            good = (
                "---\nname: first\ndescription: >-\n  精确查询\n  及统计\n---\n秘密正文"
            )
            path.write_text(good, encoding="utf-8")
            skills = SkillRegistry()
            skills.load_dir(root)
            skill = skills.get("first")
            self.assertEqual(skill.meta, SkillMeta("first", "精确查询 及统计", path))
            self.assertNotIn(skill.body, skills.catalog_prompt())
            with self.assertRaises(SkillLoadError):
                skills.register(skill)
            with self.assertRaises(KeyError):
                skills.get("other")
            for invalid in (
                good.replace("first", "Bad"),
                good.replace("first", "other"),
                good.replace("description:", "note:"),
                good.split("\n---\n")[0],
                good.replace("秘密正文", ""),
                good.replace("---\n", "", 1),
            ):
                with self.subTest(invalid=invalid):
                    path.write_text(invalid, encoding="utf-8")
                    with self.assertRaises(SkillLoadError):
                        load_skill(path)

    async def test_load_tool_truncation_and_unknown(self):
        skills = SkillRegistry()
        body = "规程" * 20_000
        skills.register(Skill(SkillMeta("read", "查阅", Path("read/SKILL.md")), body))
        registry = ToolRegistry()
        register_skill_tools(registry, skills)
        executor = ToolExecutor(registry)
        self.assertTrue(executor.is_read_only("load_skill"))
        extra = await executor.execute(
            ToolCall("extra", "load_skill", '{"name":"read","path":"elsewhere"}')
        )
        self.assertEqual(extra.error_code, "invalid_arguments")
        for name in ("read", "missing"):
            result = await executor.execute(
                ToolCall(name, "load_skill", json.dumps({"name": name}))
            )
            data = json.loads(result.content)
            if name == "read":
                self.assertFalse(result.is_error)
                self.assertTrue(data["truncated"])
                self.assertLess(len(data["instructions"]), len(body))
                self.assertTrue(body.startswith(data["instructions"]))
            else:
                self.assertTrue(result.is_error)
                self.assertEqual(data["available_skills"], ["read"])

    async def test_builtin_catalog_to_answer(self):
        skills = load_builtin_diagnosis_skills()
        names = [meta.name for meta in skills.list()]
        self.assertEqual(
            names,
            [
                "diagnostic-report",
                "fault-diagnosis",
                "operational-report",
                "telemetry-analysis",
            ],
        )
        scope = WindowArgs(table_name="sim_normal", last_seconds=60)
        default = diagnosis_agent(ScriptedModel(), scope, Path(".")).tool_executor()
        self.assertEqual(len(default.declarations()), 6)
        for tool in default.declarations():
            self.assertTrue(default.is_read_only(tool.name))

        def choose(request):
            self.assertIn(skills.catalog_prompt(), request.system_prompt)
            self.assertIn("sim_normal", request.system_prompt)
            self.assertIn("60 秒", request.system_prompt)
            for name in names:
                self.assertNotIn(skills.get(name).body, request.system_prompt)
            self.assertIn("load_skill", [tool.name for tool in request.tools])
            call = ToolCall("skill-1", "load_skill", '{"name":"telemetry-analysis"}')
            return ModelReply(AssistantMessage(tool_calls=(call,)))

        def answer(request):
            receipt = request.messages[-1]
            self.assertIsInstance(receipt, ModelToolResult)
            data = json.loads(receipt.content)
            self.assertFalse(data["truncated"])
            self.assertEqual(data["instructions"], skills.get(data["name"]).body)
            return ModelReply(
                AssistantMessage(
                    next(
                        line
                        for line in data["instructions"].splitlines()
                        if "new_trigger_count" in line
                    )
                )
            )

        model = ScriptedModel(choose, answer)
        result = await diagnosis_agent(model, scope, Path("."), use_skills=True).run(
            "如何统计触发次数？"
        )
        self.assertEqual(result.status, "completed")
        self.assertIn("new_trigger_count", result.text)
        self.assertEqual(len(model.requests), 2)
