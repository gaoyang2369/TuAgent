"""Single-replica startup: wait for the business DB, migrate, then exec ASGI."""

import asyncio
import os
import subprocess
import sys
import time

from sqlalchemy import text

from app.core.config import Settings
from app.core.database import business_engine


async def wait_for_database():
    settings = Settings()
    engine = business_engine(settings.business_url)
    deadline = time.monotonic() + 90
    try:
        while True:
            try:
                async with asyncio.timeout(5), engine.connect() as connection:
                    await connection.execute(text("SELECT 1"))
                return
            except Exception:
                if time.monotonic() >= deadline:
                    raise SystemExit(
                        "Business database unavailable after 90s"
                    ) from None
                print("Waiting for business database...", flush=True)
                await asyncio.sleep(2)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(wait_for_database())
    # Migration failure prevents serving traffic. Never run multiple replicas.
    subprocess.run(["alembic", "upgrade", "head"], check=True)
    os.execvp(sys.argv[1], sys.argv[1:])
