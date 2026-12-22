"""
Расчёт стоимости и продление биллинг-цикла.

Модель: один лицевой счёт на пользователя, единая дата следующего списания.
Цена = price_first_device + price_extra_device * (N - 1), где N — число
активных устройств на момент расчёта. Устройство, добавленное в середине
цикла, активируется сразу, а в стоимость попадает со следующего полного цикла.
"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import (
    BalanceTransaction,
    BillingAccount,
    BillingStatus,
    Device,
    DeviceStatus,
    ReferralReward,
    User,
    UserNotification,
)
from app.services.device_provisioning import sync_device


def calculate_monthly_price(active_devices_count: int) -> int:
    if active_devices_count <= 0:
        return 0
    if active_devices_count == 1:
        return settings.price_first_device
    return settings.price_first_device + settings.price_extra_device * (active_devices_count - 1)


def next_billing_date(from_date: datetime | None = None) -> datetime:
    base = from_date or datetime.utcnow()
    return base + timedelta(days=30)


async def extend(db, billing):
    """Caller holds the account lock; use one UTC deadline on all nodes."""
    if billing.admin_blocked or billing.limit_blocked:
        return False
    devices = (await db.scalars(select(Device).where(Device.user_id == billing.user_id,
                                                     Device.deleting.is_(False)))).all()
    now = datetime.utcnow()
    until = next_billing_date(max(now, billing.next_billing_date or now))
    delivered = False
    for device in devices:
        if await sync_device(db, device, until):
            delivered = True
    if delivered:
        billing.status = BillingStatus.ACTIVE
        billing.next_billing_date = until
    return delivered


async def renew_from_balance(db: AsyncSession, billing: BillingAccount) -> bool:
    if billing.monthly_price <= 0 or billing.balance_rub < billing.monthly_price:
        return False
    if not await extend(db, billing):
        return False

    amount = billing.monthly_price
    billing.balance_rub -= amount
    billing.status = BillingStatus.ACTIVE
    db.add(
        BalanceTransaction(
            user_id=billing.user_id,
            amount=-amount,
            kind="subscription_renewal",
            description=f"Продление подписки на {amount} ₽",
            external_key=f"renewal:{billing.id}:{billing.next_billing_date.isoformat()}",
        )
    )
    return True


async def credit_balance(
    db: AsyncSession,
    *,
    billing: BillingAccount,
    amount: int,
    external_key: str,
    kind: str,
    description: str,
) -> bool:
    """Зачисляет деньги один раз; False означает уже обработанный ключ."""
    existing = await db.execute(
        select(BalanceTransaction).where(BalanceTransaction.external_key == external_key)
    )
    if existing.scalar_one_or_none() is not None:
        return False
    billing.balance_rub += amount
    db.add(
        BalanceTransaction(
            user_id=billing.user_id,
            amount=amount,
            kind=kind,
            description=description,
            external_key=external_key,
        )
    )
    await db.flush()
    return True


async def create_notification(
    db: AsyncSession,
    *,
    user_id: str,
    kind: str,
    title: str,
    message: str,
    dedupe_key: str,
) -> UserNotification | None:
    """Создаёт уведомление один раз по ключу дедупликации."""
    existing = await db.execute(
        select(UserNotification).where(UserNotification.dedupe_key == dedupe_key)
    )
    if existing.scalar_one_or_none() is not None:
        return None

    notification = UserNotification(
        user_id=user_id,
        kind=kind,
        title=title,
        message=message,
        dedupe_key=dedupe_key,
    )
    db.add(notification)
    await db.flush()
    return notification


async def grant_referral_reward(db: AsyncSession, order_id: str) -> ReferralReward | None:
    """Начисляет бонусы за первую успешную оплату приглашённого пользователя."""
    from app.models import Order

    order = await db.get(Order, order_id)
    if order is None or order.status.value != "paid":
        return None
    referred = await db.get(User, order.user_id)
    if referred is None or not referred.referred_by_user_id:
        return None

    existing = await db.execute(
        select(ReferralReward).where(ReferralReward.referred_user_id == referred.id)
    )
    if existing.scalar_one_or_none() is not None:
        return None

    referrer = await db.get(User, referred.referred_by_user_id)
    if referrer is None or referrer.id == referred.id:
        return None

    referrer_ba_result = await db.execute(
        select(BillingAccount).where(BillingAccount.user_id == referrer.id).with_for_update()
    )
    referrer_billing = referrer_ba_result.scalar_one_or_none()
    referred_ba_result = await db.execute(
        select(BillingAccount).where(BillingAccount.user_id == referred.id)
    )
    referred_billing = referred_ba_result.scalar_one_or_none()
    if referrer_billing is None or referred_billing is None:
        return None

    reward = ReferralReward(
        referrer_user_id=referrer.id,
        referred_user_id=referred.id,
        source_order_id=order.id,
        referrer_amount=100,
        referred_amount=50,
    )
    db.add(reward)
    await credit_balance(
        db,
        billing=referrer_billing,
        amount=reward.referrer_amount,
        external_key=f"referral:{order.id}:referrer",
        kind="referral_reward",
        description="Реферальный бонус за приглашённого пользователя",
    )
    await credit_balance(
        db,
        billing=referred_billing,
        amount=reward.referred_amount,
        external_key=f"referral:{order.id}:referred",
        kind="referral_bonus",
        description="Бонус за регистрацию по реферальной ссылке",
    )
    await db.flush()

    await create_notification(
        db,
        user_id=referrer.id,
        kind="referral_reward",
        title="Начислен реферальный бонус",
        message="Тебе начислено 100 ₽ за приглашённого пользователя.",
        dedupe_key=f"referral-referrer:{order.id}",
    )
    await create_notification(
        db,
        user_id=referred.id,
        kind="referral_reward",
        title="Бонус за регистрацию",
        message="Тебе начислено 50 ₽ на баланс по реферальной программе.",
        dedupe_key=f"referral-referred:{order.id}",
    )
    return reward
