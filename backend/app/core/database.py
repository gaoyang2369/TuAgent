from sqlalchemy import event
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


def business_engine(url: URL) -> AsyncEngine:
    options = {}
    if url.drivername == "mysql+aiomysql":
        options = {"charset": "utf8mb4", "init_command": "SET time_zone = '+00:00'"}
    engine = create_async_engine(url, pool_pre_ping=True, hide_parameters=True, connect_args=options)
    if url.drivername == "sqlite+aiosqlite":

        @event.listens_for(engine.sync_engine, "connect")
        def enable_foreign_keys(connection, _):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()

    return engine
