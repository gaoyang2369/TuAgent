import asyncio

from alembic import context
from app.core.config import DatabaseSettings
from app.core.database import business_engine
from app.models.tables import Base


def configure(connection=None):
    options = {"target_metadata": Base.metadata}
    if connection is None:
        options.update(url=DatabaseSettings().business_url, literal_binds=True)
    else:
        options.update(connection=connection)
    context.configure(**options)
    with context.begin_transaction():
        context.run_migrations()


async def migrate():
    engine = business_engine(DatabaseSettings().business_url)
    try:
        async with engine.connect() as connection:
            if connection.dialect.name == "sqlite":
                # Rebuilding users with inbound CASCADE keys requires an isolated
                # migration connection with FK actions suspended for this transaction.
                await connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
                await connection.exec_driver_sql("BEGIN IMMEDIATE")
                await connection.run_sync(configure)
                if (
                    await connection.exec_driver_sql("PRAGMA foreign_key_check")
                ).first():
                    raise RuntimeError("SQLite migration violated a foreign key")
                await connection.commit()
            else:
                await connection.run_sync(configure)
    finally:
        await engine.dispose()


if context.is_offline_mode():
    configure()
else:
    asyncio.run(migrate())
