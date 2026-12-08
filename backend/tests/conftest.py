import secrets
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import pytest
from alembic.config import Config

from alembic import command
from app.core.config import BACKEND_DIR, Settings
from app.main import create_app
from app.services.permission_service import ALL_DEVICES, CAPABILITIES, AccessPolicy


def engineer_policy(uid="fixture"):
    return AccessPolicy(uid, "engineer", ALL_DEVICES, CAPABILITIES["engineer"])


@pytest.fixture
def db_url(monkeypatch):
    with TemporaryDirectory(prefix="tuagent-phase1-") as directory:
        url = "sqlite+aiosqlite:///" + (Path(directory) / "business.sqlite3").as_posix()
        monkeypatch.setenv("APP_DATABASE_URL", url)
        monkeypatch.setenv("JWT_SECRET_KEY", secrets.token_urlsafe(48))
        yield url


@pytest.fixture
def migration_config():
    return Config(str(BACKEND_DIR / "alembic.ini"))


@pytest.fixture
def app(db_url, migration_config):
    command.upgrade(migration_config, "head")
    tmp_path = Path(db_url.removeprefix("sqlite+aiosqlite:///")).parent
    return create_app(
        Settings(
            _env_file=None,
            storage_dir=tmp_path / "storage",
            default_manual_index_dir=tmp_path / "baseline",
            ollama_base_url="",
        )
    )


@pytest.fixture
async def client(app):
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(
            transport=transport, base_url="http://test/api/v1/"
        ) as client:
            client.test_sessions = app.state.sessions
            yield client
