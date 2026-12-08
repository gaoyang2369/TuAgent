import io
import re
import sqlite3
import subprocess
import sys
from contextlib import closing

import httpx
import pytest
from pydantic import ValidationError
from sqlalchemy.engine import make_url

from alembic import command
from app.core.config import BACKEND_DIR, DatabaseSettings, Settings
from app.main import create_app
from app.models.tables import Base

TABLES = {
    "users",
    "user_quotas",
    "user_device_assignments",
    "refresh_tokens",
    "sessions",
    "messages",
    "run_traces",
    "diagnosis_records",
    "manuals",
    "manual_jobs",
}


def test_migration_round_trip(db_url, migration_config):
    command.upgrade(migration_config, "head")
    path = make_url(db_url).database
    with closing(sqlite3.connect(path)) as db:

        def tables():
            return {
                name
                for (name,) in db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                )
            }

        assert tables() == TABLES | {"alembic_version"}
        for table in Base.metadata.sorted_tables:
            columns = db.execute(f"PRAGMA table_info('{table.name}')").fetchall()
            assert [c[1] for c in columns] == list(table.columns.keys())
            indexes = db.execute(f"PRAGMA index_list('{table.name}')").fetchall()
            assert {row[1] for row in indexes if row[3] == "c"} == {
                index.name for index in table.indexes
            }
            foreign_keys = db.execute(
                f"PRAGMA foreign_key_list('{table.name}')"
            ).fetchall()
            assert {(row[3], row[2], row[4], row[6]) for row in foreign_keys} == {
                (fk.parent.name, fk.column.table.name, fk.column.name, fk.ondelete)
                for fk in table.foreign_keys
            }
        keys = db.execute("PRAGMA index_xinfo('idx_sessions_user_active')").fetchall()
        assert [(row[2], row[3]) for row in keys if row[5]] == [
            ("user_id", 0),
            ("is_archived", 0),
            ("updated_at", 1),
        ]
        assert db.execute("SELECT version_num FROM alembic_version").fetchone() == (
            "0005",
        )
        command.downgrade(migration_config, "base")
        assert tables() == {"alembic_version"}
        assert not db.execute("SELECT version_num FROM alembic_version").fetchall()
        command.upgrade(migration_config, "head")
        assert tables() == TABLES | {"alembic_version"}


def test_mysql_offline_ddl(monkeypatch, migration_config):
    monkeypatch.setenv("APP_DATABASE_URL", "mysql+aiomysql://localhost/tuagent_app")
    migration_config.output_buffer = io.StringIO()
    command.upgrade(migration_config, "head", sql=True)
    sql = migration_config.output_buffer.getvalue()
    for table in TABLES:
        assert f"CREATE TABLE {table} (" in sql
    assert re.search(r"\bid BIGINT UNSIGNED NOT NULL[^\n]* AUTO_INCREMENT\b", sql)
    for clause in (
        "updated_at DESC",
        "utf8mb4_unicode_ci",
        "DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3)",
        "MEDIUMTEXT",
        "ENUM('engineer','admin')",
        "ENUM('guest','engineer','admin')",
        "ON DELETE SET NULL",
        "ON DELETE CASCADE",
    ):
        assert clause in sql
    command.downgrade(migration_config, "head:base", sql=True)
    sql = migration_config.output_buffer.getvalue()
    assert all(f"DROP TABLE {name};" in sql for name in TABLES)


@pytest.mark.parametrize(
    "url",
    [
        "mysql+aiomysql://localhost/DcMa",
        "mysql+aiomysql://localhost/industrial",
        "mysql+aiomysql://localhost/tuagent_app?db=dcma",
    ],
)
def test_reject_telemetry_as_business_database(url, monkeypatch):
    monkeypatch.setenv("APP_DATABASE_URL", url)
    monkeypatch.setenv("TELEMETRY_MYSQL_DATABASE", "industrial")
    with pytest.raises(ValidationError):
        DatabaseSettings(_env_file=None)


async def test_health_when_database_is_unavailable(db_url):
    settings = Settings(_env_file=None, app_database_url=db_url + "/missing/db")
    app = create_app(settings)
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as client,
    ):
        response = await client.get("/api/v1/health")
    assert response.status_code == 503
    assert response.json()["error"] == {
        "code": "DATABASE_UNAVAILABLE",
        "message": "业务数据库不可用",
        "request_id": response.headers["X-Request-Id"],
    }


def test_seed_admin_cli_idempotency(db_url, migration_config):
    command.upgrade(migration_config, "head")
    args = [
        sys.executable,
        "-m",
        "app.cli",
        "seed-admin",
        "--username",
        "root",
        "--email",
        "root@example.com",
        "--password",
    ]
    for password in ("initial-test-password", "second-test-password"):
        result = subprocess.run(
            [*args, password], cwd=BACKEND_DIR, capture_output=True, check=False
        )
        assert result.returncode == 0, result.stderr
        with closing(sqlite3.connect(make_url(db_url).database)) as db:
            rows = db.execute("SELECT role, password_hash FROM users").fetchall()
            assert len(rows) == 1 and rows[0][0] == "admin"
            if password.startswith("initial"):
                original_hash = rows[0][1]
            else:
                assert rows[0][1] == original_hash


async def test_cors_preflight(client):
    for origin, expected in [
        ("http://localhost:5173", 200),
        ("https://unknown.example", 400),
    ]:
        result = await client.options(
            "users/me",
            headers={"Origin": origin, "Access-Control-Request-Method": "GET"},
        )
        assert result.status_code == expected
        if expected == 200:
            assert result.headers["Access-Control-Allow-Origin"] == origin
        else:
            assert result.json()["error"]["code"] == "VALIDATION_ERROR"
            assert (
                result.json()["error"]["request_id"] == result.headers["X-Request-Id"]
            )
