from pathlib import Path
from typing import Self

from pydantic import Field, PositiveInt, SecretStr, model_validator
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


class Settings(DatabaseSettings):
    llm_api_key: SecretStr = SecretStr("")
    llm_base_url: str = "https://api.deepseek.com"
    llm_default_model: str = "deepseek-chat"
    default_manual_index_dir: Path = BACKEND_DIR.parent / ".manual" / "index"
    max_manual_upload_bytes: PositiveInt = 100 * 1024 * 1024
    public_api_base_url: str = "http://localhost:8000"
    ollama_base_url: str = ""
    embedding_model: str = "qwen3-embedding:8b"
    sse_ping_seconds: PositiveInt = 15
    agent_max_run_seconds: float = Field(default=180.0, gt=0, allow_inf_nan=False)
    jwt_secret_key: SecretStr = Field(min_length=32)
    jwt_access_minutes: PositiveInt = 30
    jwt_refresh_days: PositiveInt = 7
    cors_origins: list[str] = ["http://localhost:5173"]
    storage_dir: Path = BACKEND_DIR.parent / "storage"

    @model_validator(mode="after")
    def reject_wildcard_cors(self) -> Self:
        if any("*" in origin for origin in self.cors_origins):
            raise ValueError("CORS_ORIGINS must list explicit origins")
        return self
