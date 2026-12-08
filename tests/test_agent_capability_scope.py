import json
import unittest
from pathlib import Path

from tuagent.diagnosis.runner import build_diagnosis_agent
from tuagent.messages import ToolCall


class CapabilityScopeTests(unittest.IsolatedAsyncioTestCase):
    async def test_skill_catalog_and_executor_share_allowlist(self):
        for allowed in ((), ("telemetry-analysis",)):
            agent = build_diagnosis_agent(
                None, Path("."), allowed_skills=allowed, enable_diagnosis_record=False
            )
            tools = agent.tool_executor()
            self.assertNotIn(
                "submit_diagnosis_record", {t.name for t in tools.declarations()}
            )
            for name in (
                "telemetry-analysis",
                "operational-report",
                "fault-diagnosis",
                "diagnostic-report",
            ):
                result = await tools.execute(
                    ToolCall("call", "load_skill", json.dumps({"name": name}))
                )
                self.assertEqual(result.is_error, name not in allowed)
                if result.is_error:
                    self.assertEqual(
                        json.loads(result.content)["available_skills"], list(allowed)
                    )

    def test_default_tools_remain_available(self):
        agent = build_diagnosis_agent(None, Path("."))
        self.assertIn(
            "submit_diagnosis_record",
            {t.name for t in agent.tool_executor().declarations()},
        )
