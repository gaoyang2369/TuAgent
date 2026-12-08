from decimal import Decimal
from pathlib import Path
from typing import Literal, Self

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    PositiveInt,
    SecretStr,
    model_validator,
)
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL, make_url

BACKEND_DIR = Path(__file__).resolve().parents[2]


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env", extra="ignore", hide_input_in_errors=True
    )

    app_database_url: SecretStr
    telemetry_mysql_host: str = "127.0.0.1"
    telemetry_mysql_port: int = Field(default=3306, ge=1, le=65535)
    telemetry_mysql_database: str = "dcma"
    telemetry_mysql_username: str = "telemetry_reader"
    telemetry_mysql_password: SecretStr = SecretStr("")

    @property
    def business_url(self) -> URL:
        return make_url(self.app_database_url.get_secret_value())

    @model_validator(mode="after")
    def validate_business_database(self) -> Self:
        url = self.business_url
        if url.drivername == "sqlite+aiosqlite":
            return self
        if {
            "db",
            "database",
            "read_default_file",
            "read_default_group",
        } & url.query.keys():
            raise ValueError("The business database must be selected in the URL path")
        if url.drivername != "mysql+aiomysql" or not url.database:
            raise ValueError(
                "APP_DATABASE_URL must identify an asynchronous business database"
            )
        if url.database.casefold() in {
            "dcma",
            self.telemetry_mysql_database.casefold(),
        }:
            raise ValueError("The business database must be separate from telemetry")
        return self


class ModelPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    input: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)

    def estimate(self, inputs: int, outputs: int) -> Decimal:
        return ((inputs * self.input + outputs * self.output) / 1_000_000).quantize(
            Decimal("0.000001")
        )


class Settings(DatabaseSettings):
    llm_api_key: SecretStr = SecretStr("")
    voice_enabled: bool = True
    voice_tts_enabled: bool = False
    voice_api_key: SecretStr = SecretStr("")
    voice_base_url: str = "https://api.siliconflow.cn/v1"
    voice_asr_provider: Literal["openai", "local_sherpa"] = "openai"
    voice_local_asr_model_dir: str = ""
    voice_local_asr_num_threads: PositiveInt = 2
    voice_local_preload: bool = True
    voice_kws_provider: Literal["off", "local_sherpa"] = "off"
    voice_local_kws_model_dir: str = ""
    voice_local_kws_keywords_file: str = ""
    voice_local_kws_threshold: float = Field(default=0.25, ge=0.1, le=0.9)
    voice_local_kws_score: float = Field(default=1.5, gt=0, allow_inf_nan=False)
    voice_asr_api_key: SecretStr = SecretStr("")
    voice_asr_base_url: str = ""
    voice_asr_model: str = "FunAudioLLM/SenseVoiceSmall"
    voice_asr_max_bytes: PositiveInt = 10 * 1024 * 1024
    voice_asr_timeout_seconds: PositiveInt = 20
    voice_tts_api_key: SecretStr = SecretStr("")
    voice_tts_base_url: str = ""
    voice_tts_model: str = "FunAudioLLM/CosyVoice2-0.5B"
    voice_tts_voice: str = "FunAudioLLM/CosyVoice2-0.5B:alex"
    voice_tts_max_chars: PositiveInt = 600
    voice_tts_timeout_seconds: PositiveInt = 20
    voice_requests_per_minute_per_user: PositiveInt = 30
    llm_base_url: str = "https://api.deepseek.com"
    llm_default_model: str = "deepseek-chat"
    default_manual_index_dir: Path = BACKEND_DIR.parent / ".manual" / "index"
    default_manual_pdf_dir: Path | None = None
    max_manual_upload_bytes: PositiveInt = 100 * 1024 * 1024
    public_api_base_url: str = "http://localhost:8000"
    ollama_base_url: str = ""
    embedding_model: str = "qwen3-embedding:8b"
    sse_ping_seconds: PositiveInt = 15
    sse_queue_maxsize: PositiveInt = 512
    max_concurrent_runs: PositiveInt = 20
    max_user_concurrent_runs: PositiveInt = 2
    runs_per_minute_per_user: PositiveInt = 10
    model_pricing_json: dict[str, ModelPrice] = Field(default_factory=dict)
    default_user_daily_tokens: int = Field(default=500_000, ge=0)
    default_user_daily_cost_usd: Decimal = Field(default=Decimal(0), ge=0)
    agent_max_run_seconds: float = Field(default=180.0, gt=0, allow_inf_nan=False)
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_access_minutes: PositiveInt = 30
    jwt_refresh_days: PositiveInt = 7
    cors_origins: list[str] = ["http://localhost:5173"]
    enable_run_flight_recorder: bool = False
    flight_recorder_retention_days: PositiveInt = 7
    metrics_token: SecretStr = SecretStr("")
    storage_dir: Path = BACKEND_DIR.parent / "storage"

    def observation_secrets(self):
        values = (
            self.app_database_url,
            self.jwt_secret_key,
            self.llm_api_key,
            self.metrics_token,
            self.voice_api_key,
            self.voice_asr_api_key,
            self.voice_tts_api_key,
            self.telemetry_mysql_password,
        )
        secrets = {value.get_secret_value() for value in values}
        if self.business_url.password:
            secrets.add(self.business_url.password)
        return tuple(sorted(filter(None, secrets), key=len, reverse=True))

    @model_validator(mode="after")
    def reject_wildcard_cors(self) -> Self:
        if any("*" in origin for origin in self.cors_origins):
            raise ValueError("CORS_ORIGINS must list explicit origins")
        return self
