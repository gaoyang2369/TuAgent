from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

from openai import AsyncOpenAI
from tuagent.diagnosis.runner import build_diagnosis_agent
from tuagent.providers.chat_completions import ChatCompletionsProvider
from tuagent.telemetry.contracts import TableName, WindowArgs
from tuagent.telemetry.mysql import MySQLConfig, MySQLTelemetrySource

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.conversations import Window
from app.services.device_registry import device_aliases
from app.services.manual_runtime import configure_manual_tools, index_dirs
from app.services.session_service import session_window


@dataclass(frozen=True)
class RunOptions:
    model_name: str
    source: TableName | None
    window: Window
    index_dir: Path
    extra_index_dirs: tuple[Path, ...] = ()

    @classmethod
    def resolve(cls, session, request, settings):
        scope = (request and request.manual_scope) or session.manual_scope
        primary, *extra = index_dirs(settings, session.user_id, scope)
        return cls(
            session.model_name or settings.llm_default_model,
            (request and request.override_source) or session.default_source,
            (request and request.override_window) or session_window(session),
            primary,
            tuple(extra),
        )


def context_prompt(options, aliases):
    now = datetime.now(ZoneInfo("Asia/Shanghai")).isoformat(timespec="seconds")
    prompt = (
        f"当前北京时间（Asia/Shanghai）：{now}。无需额外查询当前时间。\n"
        "设备显示名来自系统设备台账；面向用户使用显示名，底层表名仅供工具选源，不能据此猜测故障。\n"
        "用户明确设备和时间窗优先；没有指定时间且会话无显式默认窗时，日常查询/故障排查"
        "默认最近 1 小时（last_seconds=3600），运行报告默认最近 24 小时"
        "（last_seconds=86400），回答注明统计时段。\n"
        "未明确目标且无默认设备时，简短询问目标设备或是否巡检全部，不得盲扫四张表；"
        "纯手册知识问题无需选择现场设备。\n"
        "工具调用轮次禁止过程旁白和校验重试自语，多步任务先 update_plan 并更新进度。"
    )
    if options.source is not None:
        prompt += (
            f"\n当前目标设备：{aliases[options.source]}"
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
            provider,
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
        return agent

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None
