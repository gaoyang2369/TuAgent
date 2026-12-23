from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from sqlalchemy.ext.asyncio import async_sessionmaker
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
from app.services.permission_service import (
    AccessPolicy,
    manual_scope_for,
    require_source_access,
)
from app.services.session_service import session_window
from app.services.tool_guard import configure_tool_guard
from app.services.tool_sanitizer import configure_tool_sanitizer


@dataclass(frozen=True)
class RunOptions:
    model_name: str
    source: TableName | None
    window: Window
    index_dir: Path
    extra_index_dirs: tuple[Path, ...] = ()
    history_search: HistorySearch | None = None
    policy: AccessPolicy = field(kw_only=True)
    sessions: async_sessionmaker | None = field(default=None, kw_only=True)

    @classmethod
    def resolve(cls, session, request, settings, *, policy, sessions=None):
        scope = manual_scope_for(
            policy, request and request.manual_scope, session.manual_scope
        )
        source = (request and request.override_source) or session.default_source
        if source:
            require_source_access(policy, source)
        history_search = (
            HistorySearch(policy.user_id, sessions, policy.allowed_sources)
            if sessions is not None and "diagnosis:read_own" in policy.capabilities
            else None
        )
        primary, *extra = index_dirs(settings, policy.user_id, scope)
        return cls(
            session.model_name or settings.llm_default_model,
            source,
            (request and request.override_window) or session_window(session),
            primary,
            tuple(extra),
            history_search,
            policy=policy,
            sessions=sessions,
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
    if "agent:diagnose" not in options.policy.capabilities:
        prompt += "\n当前为游客只读权限，仅回答设备数据查询、统计分析和手册故障码解释。遇到深度诊断、根因归档或六章节运行报告请求时，提示联系管理员升级为工程师账号，禁止模拟正式诊断或运行报告。"
    elif not aliases:
        prompt += "\n尚未分配负责设备，请联系管理员。仅可解答纯手册故障码问题。"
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
        policy = options.policy
        diagnose = "agent:diagnose" in policy.capabilities
        aliases = {
            key: label
            for key, label in device_aliases().items()
            if key in policy.allowed_sources
        }
        agent = build_diagnosis_agent(
            ResilientModelProvider(provider, model_name=options.model_name),
            options.index_dir,
            source=self.source,
            default_source=options.source,
            window=window,
            history=history,
            device_aliases=aliases,
            allowed_sources=policy.allowed_sources,
            allowed_skills=None if diagnose else ("telemetry-analysis",),
            enable_diagnosis_record=diagnose,
            extra_system_prompt=context_prompt(options, aliases),
            max_run_seconds=self.settings.agent_max_run_seconds,
        )
        configure_manual_tools(
            agent,
            (options.index_dir, *options.extra_index_dirs),
            self.settings,
            sessions=options.sessions,
            user_id=policy.user_id,
        )
        configure_tool_sanitizer(agent.tools, aliases)
        configure_tool_guard(
            agent.tools, policy.allowed_sources, diagnosis_record=diagnose
        )
        if diagnose and options.history_search is not None:
            options.history_search.register(agent.tools)
        return agent

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None
