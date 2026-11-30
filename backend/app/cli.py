import argparse
import asyncio

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.core.config import DatabaseSettings
from app.core.database import business_engine
from app.core.errors import AppError
from app.schemas.users import Register
from app.services.auth_service import create_user


async def seed_admin(data: Register):
    engine = business_engine(DatabaseSettings().business_url)
    try:
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            try:
                await create_user(db, data, role="admin")
            except AppError as exc:
                if exc.code != "DUPLICATE_RESOURCE":
                    raise
                print("用户名或邮箱已存在，已跳过。")
                return
            print("管理员账号已创建。")
    finally:
        await engine.dispose()


def main():
    parser = argparse.ArgumentParser()
    command = parser.add_subparsers(dest="command", required=True).add_parser(
        "seed-admin"
    )
    command.add_argument("--username", required=True)
    command.add_argument("--email", required=True)
    command.add_argument("--password", required=True)
    args = parser.parse_args()
    try:
        data = Register.model_validate(vars(args))
    except ValidationError as exc:
        parser.error(
            "参数无效 " + ", ".join(str(item["loc"][0]) for item in exc.errors())
        )
    asyncio.run(seed_admin(data))


if __name__ == "__main__":
    main()
