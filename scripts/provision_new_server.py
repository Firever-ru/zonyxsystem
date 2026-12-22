"""Reconcile active nodes without charging accounts or resetting deadlines."""
import asyncio
import sys
from app.database import async_session_maker, init_db
from app.models import Server
from app.scheduler import sync_accounts


async def main(server_id):
    await init_db()
    async with async_session_maker() as db:
        server = await db.get(Server, server_id)
        if not server or not server.is_active:
            raise SystemExit('Active server not found')
    print('Reconciled all nodes. Account errors:', await sync_accounts(sync_only=True))


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('Specify server_id')
    asyncio.run(main(sys.argv[1]))
