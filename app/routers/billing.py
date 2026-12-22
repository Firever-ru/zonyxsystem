from fastapi import APIRouter, Depends, HTTPException
from datetime import datetime
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.device_provisioning import account
from app.models import Order, BalanceTransaction
from app.database import get_db
from app.models import BillingAccount, User, UserNotification
from app.schemas import BillingAccountOut, BillingSettingsUpdate, TopUpRequest, UserNotificationOut
from app.services.billing import create_notification, renew_from_balance
from app.services.rollypay_client import RollyPayClient
from app.services.payments import require_checkout
from app.config import settings

router = APIRouter(prefix="/billing", tags=["billing"])


@router.get("/user/{user_id}", response_model=BillingAccountOut)
async def get_billing_account(user_id: str, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    result = await db.execute(select(BillingAccount).where(BillingAccount.user_id == user_id))
    billing = result.scalar_one_or_none()
    if billing is None:
        raise HTTPException(404, "Лицевой счёт не найден")
    pending = await db.scalar(select(Order.id).where(
        Order.user_id == user_id, Order.activation_pending.is_(True)
    ).limit(1))
    return BillingAccountOut.model_validate(billing).model_copy(
        update={"referral_code": user.referral_code, "activation_pending": pending is not None,
                "online_payments_available": settings.rollypay_enabled or settings.demo_payments}
    )


@router.post("/top-up", response_model=dict)
async def create_top_up(payload: TopUpRequest, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    require_checkout(user)
    billing_result = await db.execute(
        select(BillingAccount).where(BillingAccount.user_id == user.id)
    )
    billing = billing_result.scalar_one_or_none()
    if billing is None:
        raise HTTPException(404, "Лицевой счёт не найден")

    from app.models import Order, OrderStatus

    order = Order(
        user_id=user.id,
        amount=payload.amount,
        purpose="top_up",
        status=OrderStatus.PENDING,
        provider_test=bool(settings.rollypay_enabled and settings.rollypay_test_mode),
    )
    db.add(order)
    await db.flush()

    from app.services.demo import simulate
    if await simulate(db, order, user):
        return {"order_id":order.id,"amount":order.amount,"payment_url":order.payment_url}
    rollypay = RollyPayClient()
    try:
        payment = await rollypay.create_payment(
            order_id=order.id,
            amount_rub=order.amount,
            description=f"Пополнение баланса zonyxvpn на {order.amount} ₽",
            success_redirect_url=payload.success_redirect_url,
            fail_redirect_url=payload.fail_redirect_url,
        )
    except Exception:
        await db.rollback()
        raise
    finally:
        await rollypay.close()

    order.provider_order_id = payment["provider_order_id"]
    order.payment_url = payment["payment_url"]
    await db.commit()
    return {"order_id": order.id, "amount": order.amount, "payment_url": order.payment_url}


@router.post("/settings", response_model=BillingAccountOut)
async def update_billing_settings(payload: BillingSettingsUpdate, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    result = await db.execute(select(BillingAccount).where(BillingAccount.user_id == user.id))
    billing = result.scalar_one_or_none()
    if billing is None:
        raise HTTPException(404, "Лицевой счёт не найден")
    billing.auto_renew = payload.auto_renew
    await db.commit()
    await db.refresh(billing)
    return BillingAccountOut.model_validate(billing).model_copy(
        update={"referral_code": user.referral_code}
    )


@router.post("/renew", response_model=BillingAccountOut)
async def renew_subscription(payload: BillingSettingsUpdate, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    billing = await account(db, user.id)
    if billing is None:
        raise HTTPException(404, "Лицевой счёт не найден")
    if await db.scalar(select(Order.id).where(Order.user_id==user.id, Order.activation_pending.is_(True))):
        raise HTTPException(409, 'Payment processing')
    if billing.balance_rub < billing.monthly_price:
        raise HTTPException(400, "Insufficient balance")
    if not await renew_from_balance(db, billing):
        raise HTTPException(503, 'Activation unavailable')
    await db.commit()
    await db.refresh(billing)
    return BillingAccountOut.model_validate(billing).model_copy(
        update={"referral_code": user.referral_code}
    )


@router.get("/user/{user_id}/notifications", response_model=list[UserNotificationOut])
async def list_notifications(user_id: str, db: AsyncSession = Depends(get_db)):
    if await db.get(User, user_id) is None:
        raise HTTPException(404, "Пользователь не найден")
    result = await db.execute(
        select(UserNotification)
        .where(UserNotification.user_id == user_id)
        .order_by(UserNotification.created_at.desc())
        .limit(20)
    )
    return result.scalars().all()


@router.post("/notifications/{notification_id}/read")
async def mark_notification_read(notification_id: str, user_id: str, db: AsyncSession = Depends(get_db)):
    notification = await db.get(UserNotification, notification_id)
    if notification is None or notification.user_id != user_id:
        raise HTTPException(404, "Уведомление не найдено")
    notification.read_at = datetime.utcnow()
    await db.commit()
    return {"ok": True}


@router.get('/user/{user_id}/history')
async def history(user_id: str, db: AsyncSession = Depends(get_db)):
    rows = await db.scalars(select(BalanceTransaction).where(BalanceTransaction.user_id==user_id)
                            .order_by(BalanceTransaction.created_at.desc()).limit(20))
    orders = await db.scalars(select(Order).where(Order.user_id==user_id).order_by(Order.created_at.desc()).limit(20))
    return {'balance': [{'date': r.created_at, 'label': r.description, 'amount': r.amount} for r in rows],
            'orders': [{'date': o.created_at, 'amount': o.amount, 'purpose': o.purpose,
                        'status': 'processing' if o.activation_pending else o.status.value} for o in orders]}
