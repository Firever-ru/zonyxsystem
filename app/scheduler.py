"""Фоновые задачи биллинга и уведомлений.

Запуск отдельным процессом: ``python -m app.scheduler``.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timedelta

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from sqlalchemy import select

from app.config import settings
from app.database import async_session_maker
from app.models import BillingAccount, BillingStatus, Device, DeviceStatus, UserNotification
from app.services.billing import create_notification, renew_from_balance, extend
from app.models import Order, OrderStatus
from math import ceil
from app.services.device_provisioning import account, reconcile
from app.services.notifications import deliver_notification

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("billing_scheduler")

NOTICE_BEFORE_DAYS = 2


async def check_low_balances() -> None:
    """Создаёт уведомление за два дня до продления при нехватке денег."""
    now = datetime.utcnow()
    deadline = now + timedelta(days=NOTICE_BEFORE_DAYS)
    async with async_session_maker() as db:
        result = await db.execute(
            select(BillingAccount).where(
                BillingAccount.status == BillingStatus.ACTIVE,
                BillingAccount.admin_blocked.is_(False),
                BillingAccount.next_billing_date.is_not(None),
                BillingAccount.next_billing_date > now,
                BillingAccount.next_billing_date <= deadline,
                BillingAccount.monthly_price > BillingAccount.balance_rub,
            )
        )
        notifications: list[UserNotification] = []
        for billing in result.scalars().all():
            days_left = max(1, ceil((billing.next_billing_date - now).total_seconds()/86400))
            notification = await create_notification(
                db,
                user_id=billing.user_id,
                kind="low_balance",
                title="Недостаточно средств для продления",
                message=(
                    f"До продления осталось около {days_left} дн. Нужно "
                    f"{billing.monthly_price} ₽, на балансе {billing.balance_rub} ₽. "
                    f"Пополнить баланс: {settings.site_base_url}/dashboard"
                ),
                dedupe_key=f"low-balance:{billing.id}:{billing.next_billing_date.isoformat()}",
            )
            if notification:
                notifications.append(notification)
        await db.commit()


async def process(db, uid, now, sync_only=False):
    b = await account(db, uid)
    if not b:
        return
    if not sync_only and not b.admin_blocked and not b.limit_blocked:
        pending = (await db.scalars(select(Order).where(Order.user_id==uid, Order.status==OrderStatus.PAID,
            Order.activation_pending.is_(True)).order_by(Order.paid_at))).all()
        for order in pending:
            if order.amount != b.monthly_price or not b.monthly_price:
                from app.services.billing import credit_balance
                await credit_balance(db, billing=b, amount=order.amount, external_key=f'payment:{order.id}',
                    kind='top_up', description='zonyxvpn: payment credited after tariff change')
                order.activation_pending = False
                continue
            if not await extend(db, b):
                break
            order.activation_pending = False
        if b.next_billing_date and b.next_billing_date <= now:
            if not pending and b.auto_renew and await renew_from_balance(db, b):
                return
            b.status = BillingStatus.OVERDUE
    await reconcile(db, b, now)


async def sync_accounts(sync_only=False):
    async with async_session_maker() as db:
        ids = (await db.scalars(select(BillingAccount.user_id))).all()
    errors = 0
    for uid in ids:
        try:
            async with async_session_maker.begin() as db:
                await process(db, uid, datetime.utcnow(), sync_only)
        except Exception as exc:
            errors += 1
            logger.error('Account sync failed: %s', type(exc).__name__)
    return errors


async def deliver_pending():
    async with async_session_maker() as db:
        rows = await db.scalars(select(UserNotification).where(UserNotification.telegram_sent_at.is_(None),
            UserNotification.created_at > datetime.utcnow()-timedelta(hours=48))
            .order_by(UserNotification.created_at.desc()).limit(500))
        for row in rows.all():
            if row.kind == 'low_balance':
                b = await db.scalar(select(BillingAccount).where(BillingAccount.user_id == row.user_id))
                if (not b or not b.next_billing_date or b.next_billing_date <= datetime.utcnow()
                    or b.balance_rub >= b.monthly_price or not row.dedupe_key.endswith(b.next_billing_date.isoformat())):
                    continue
            await deliver_notification(db, row)
            await asyncio.sleep(.06)


async def run_all_jobs():
    await sync_accounts()
    await check_low_balances()


def start_scheduler() -> AsyncIOScheduler:
    scheduler = AsyncIOScheduler()
    scheduler.add_job(run_all_jobs, "interval", minutes=2, next_run_time=datetime.now(), id="billing_jobs", max_instances=1)
    scheduler.add_job(deliver_pending, 'interval', minutes=2, next_run_time=datetime.now(),
                      id='notification_delivery', max_instances=1)
    scheduler.start()
    return scheduler


if __name__ == "__main__":
    event_loop = asyncio.new_event_loop()
    asyncio.set_event_loop(event_loop)
    start_scheduler()
    logger.info("Billing scheduler запущен")
    try:
        event_loop.run_forever()
    except (KeyboardInterrupt, SystemExit):
        pass