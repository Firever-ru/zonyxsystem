"""Печатает список серверов из БД с их id — нужно перед provision_new_server.py."""

import asyncio

from sqlalchemy import select

from app.database import async_session_maker
from app.models import Server


async def main() -> None:
    async with async_session_maker() as db:
        result = await db.execute(select(Server))
        servers = result.scalars().all()
        if not servers:
            print("Серверов пока нет.")
            return
        for s in servers:
            print(f"{s.id}  |  {s.name}  |  active={s.is_active}  |  {s.api_base_url}")


if __name__ == "__main__":
    asyncio.run(main())
