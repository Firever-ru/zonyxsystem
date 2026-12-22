"""Stop all accounts in the isolated demo database and revoke node clients."""
import asyncio
from sqlalchemy import select, update, func
from app.config import settings
from app.database import async_session_maker, engine
from app.models import BillingAccount, Device, DeviceServerAccess
from app.scheduler import sync_accounts


async def stop():
    if not settings.demo_payments or settings.environment != 'demo' or not settings.database_url.endswith('zonyx-demo.db'):
        raise SystemExit('Demo mode required')
    async with async_session_maker.begin() as db:
        await db.execute(update(BillingAccount).values(admin_blocked=True, auto_renew=False))
        await db.execute(update(Device).values(deleting=True))
    errors = await sync_accounts(sync_only=True)
    async with async_session_maker() as db:
        remaining = await db.scalar(select(func.count(DeviceServerAccess.id)))
    await engine.dispose()
    if errors or remaining:
        raise SystemExit(f'Check demo nodes before switching: {errors} account errors, {remaining} clients pending')
    print('Demo cleanup completed. Verify node state before switching.')


if __name__ == '__main__':
    asyncio.run(stop())
