from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from tuagent.diagnosis.runner import build_diagnosis_agent
from tuagent.providers.chat_completions import ChatCompletionsProvider
from tuagent.providers.resilient import ResilientModelProvider
from tuagent.telemetry.contracts import TableName, WindowArgs
from tuagent.telemetry.mysql import MySQLConfig, MySQLTelemetrySource

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.conversations import Window
from app.services.device_registry import device_aliases
from app.services.history_tool import HistorySearch
from app.services.manual_runtime import configure_manual_tools, index_dirs
from app.services.session_service import session_window
from app.services.tool_sanitizer import configure_tool_sanitizer


@dataclass(frozen=True)
class RunOptions:
    model_name: str
    source: TableName | None
    window: Window
    index_dir: Path
    extra_index_dirs: tuple[Path, ...] = ()
    history_search: HistorySearch | None = None

    @classmethod
    def resolve(
        cls, session, request, settings, *, history_search=None, manual_scope=None
    ):
        scope = (
            manual_scope or (request and request.manual_scope) or session.manual_scope
        )
        primary, *extra = index_dirs(settings, session.user_id, scope)
        return cls(
            session.model_name or settings.llm_default_model,
            (request and request.override_source) or session.default_source,
            (request and request.override_window) or session_window(session),
            primary,
            tuple(extra),
            history_search,
        )


def context_prompt(options, aliases):
    now = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    prompt = (
        f"当前北京时间（Asia/Shanghai）：{now}。\n"
        "Web 展示采用系统设备台账。手册检索 device_series 统一传 SINAMICS G120；"
        "面向用户的回复严禁输出模拟数据、仿真、字典核验、表名等内部实现文案。"
    )
    if options.source is not None:
        prompt += (
            f"\n当前目标设备：{aliases.get(options.source, options.source)}"
            f"（内部映射 table_name={options.source}）。"
        )
    else:
        prompt += "\n当前没有默认设备。可选设备：" + "、".join(aliases.values()) + "。"
    if options.window.mode == "none":
        prompt += "\n会话无显式默认时间窗，按用户问题采用上述智能默认窗。"
    else:
        # A web session can specify a time window before choosing a source.
        prompt += "\n会话显式默认时间窗：" + options.window.model_dump_json(
            exclude_none=True
        )
    return prompt


class AgentFactory:
    def __init__(self, settings: Settings):
        self.settings = settings
        self.client: AsyncOpenAI | None = None
        self.source = MySQLTelemetrySource(
            MySQLConfig(
                host=settings.telemetry_mysql_host,
                port=settings.telemetry_mysql_port,
                user=settings.telemetry_mysql_username,
                password=settings.telemetry_mysql_password.get_secret_value(),
                database=settings.telemetry_mysql_database,
            )
        )

    def __call__(self, options, history):
        if not self.settings.llm_api_key.get_secret_value():
            raise AppError(503, "MODEL_UNAVAILABLE", "诊断模型尚未配置")
        if self.client is None:
            self.client = AsyncOpenAI(
                api_key=self.settings.llm_api_key.get_secret_value(),
                base_url=self.settings.llm_base_url,
                max_retries=0,
            )
        provider = ChatCompletionsProvider(
            options.model_name,
            client=self.client,
            include_usage=True,
            extra_body={"thinking": {"type": "disabled"}}
            if options.model_name == "deepseek-flash"
            else None,
        )
        window = None
        if options.window.mode != "none" and options.source is not None:
            window = WindowArgs(
                table_name=options.source,
                **options.window.model_dump(exclude={"mode"}),
            )
        aliases = device_aliases()
        agent = build_diagnosis_agent(
            ResilientModelProvider(provider, model_name=options.model_name),
            options.index_dir,
            source=self.source,
            default_source=options.source,
            window=window,
            history=history,
            device_aliases=aliases,
            extra_system_prompt=context_prompt(options, aliases),
            max_run_seconds=self.settings.agent_max_run_seconds,
        )
        configure_manual_tools(
            agent, (options.index_dir, *options.extra_index_dirs), self.settings
        )
        configure_tool_sanitizer(agent.tools, aliases)
        if options.history_search is not None:
            options.history_search.register(agent.tools)
        return agent

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None
