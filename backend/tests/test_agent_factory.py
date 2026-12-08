import asyncio
import re
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from conftest import engineer_policy
from pydantic import ValidationError
from tuagent.messages import AssistantMessage, UserMessage
from tuagent.model import ModelReply

from app.core.config import Settings
from app.schemas.conversations import Window
from app.services import agent_factory
from app.services.agent_factory import AgentFactory, RunOptions
from app.services.device_registry import device_aliases


@pytest.mark.parametrize("source", [None, "sim_f30002_overvoltage"])
@pytest.mark.parametrize(
    "bounds",
    [
        {"mode": "none"},
        {"mode": "last_seconds", "last_seconds": 60},
        {"mode": "range", "start_ms": 1000, "end_ms": 4000},
    ],
)
async def test_factory_injects_device_time_and_preserves_explicit_windows(
    db_url, monkeypatch, source, bounds
):
    requests = []

    class Provider:
        async def stream(self, request):
            requests.append(request)
            yield ModelReply(AssistantMessage("完成"))

    monkeypatch.setattr(
        agent_factory, "ChatCompletionsProvider", lambda *a, **k: Provider()
    )
    settings = Settings(_env_file=None, llm_api_key="fixture-key", ollama_base_url="")
    factory = AgentFactory(settings)
    factory.client = object()  # No HTTP client or online model is needed in this test.
    options = RunOptions("test", source, Window(**bounds), Path("unused-index"), policy=engineer_policy())
    history = (UserMessage("旧问题"), AssistantMessage("旧回答"))
    before = datetime.now(ZoneInfo("Asia/Shanghai"))
    agent = factory(options, history)
    assert agent.history == history
    assert agent._max_run_seconds == 180.0
    assert (await agent.run("新问题")).status == "completed"
    prompt = requests[0].system_prompt
    timestamp = re.search(r"Asia/Shanghai）：([^。]+)", prompt).group(1)
    injected = datetime.fromisoformat(timestamp)
    assert injected.utcoffset() == timedelta(hours=8) and injected.microsecond == 0
    assert (
        before - timedelta(seconds=1)
        <= injected
        <= datetime.now(ZoneInfo("Asia/Shanghai"))
    )
    for table, display in device_aliases().items():
        assert table in prompt and display in prompt
    for term in (
        "last_seconds=3600",
        "last_seconds=86400",
        "简短询问",
        "不得盲扫",
        "update_plan",
    ):
        assert term in prompt
    if source:
        assert "当前目标设备：3# 变频电机" in prompt
        assert f"table_name={source}" in prompt
    else:
        assert "当前没有默认设备" in prompt
    if bounds["mode"] == "none":
        assert "会话无显式默认时间窗" in prompt
        assert '会话默认时间窗：{"mode":"none"}' not in prompt
    else:
        assert options.window.model_dump_json(exclude_none=True) in prompt
    assert "update_plan" in {tool.name for tool in requests[0].tools}


async def test_factory_run_timeout_is_effective(db_url, monkeypatch):
    class WaitingProvider:
        async def stream(self, request):
            await asyncio.Event().wait()
            yield ModelReply(AssistantMessage("unreachable"))

    monkeypatch.setattr(
        agent_factory, "ChatCompletionsProvider", lambda *a, **k: WaitingProvider()
    )
    settings = Settings(
        _env_file=None,
        llm_api_key="fixture-key",
        ollama_base_url="",
        agent_max_run_seconds=0.02,
    )
    factory = AgentFactory(settings)
    factory.client = object()
    agent = factory(
        RunOptions("test", None, Window(mode="none"), Path("unused-index"), policy=engineer_policy()), ()
    )
    result = await asyncio.wait_for(agent.run("超时测试"), 2)
    assert result.error_code == "run_timeout"


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf")])
def test_run_timeout_rejects_nonpositive_or_nonfinite_settings(db_url, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, agent_max_run_seconds=value)


def test_run_timeout_environment_override(db_url, monkeypatch):
    monkeypatch.setenv("AGENT_MAX_RUN_SECONDS", "45.5")
    assert Settings(_env_file=None).agent_max_run_seconds == 45.5
