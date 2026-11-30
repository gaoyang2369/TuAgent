from dataclasses import dataclass, replace
from pathlib import Path

from openai import AsyncOpenAI
from tuagent.diagnosis.runner import build_diagnosis_agent
from tuagent.providers.chat_completions import ChatCompletionsProvider
from tuagent.telemetry.contracts import TableName, WindowArgs
from tuagent.telemetry.mysql import MySQLConfig, MySQLTelemetrySource

from app.core.config import Settings
from app.core.errors import AppError
from app.schemas.conversations import Window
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


@dataclass
class _UnscopedWindowProvider:
    """The SDK's WindowArgs requires a source, but a web session can leave it open."""

    provider: ChatCompletionsProvider
    window: Window

    def stream(self, request):
        hint = self.window.model_dump_json(exclude_none=True)
        return self.provider.stream(
            replace(
                request,
                system_prompt=(
                    f"{request.system_prompt}\n\n会话默认时间窗：{hint}。数据源以用户指定为准，未明确时先询问。"
                ),
            )
        )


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
        if options.window.mode != "none" and options.source is None:
            provider = _UnscopedWindowProvider(provider, options.window)
        elif options.window.mode != "none":
            window = WindowArgs(
                table_name=options.source,
                **options.window.model_dump(exclude={"mode"}),
            )
        agent = build_diagnosis_agent(
            provider,
            options.index_dir,
            source=self.source,
            default_source=options.source,
            window=window,
            history=history,
        )
        configure_manual_tools(
            agent, (options.index_dir, *options.extra_index_dirs), self.settings
        )
        return agent

    async def close(self):
        if self.client is not None:
            await self.client.close()
            self.client = None
