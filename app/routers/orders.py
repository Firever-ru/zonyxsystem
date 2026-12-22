from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import BillingAccount, Order, OrderStatus, User
from app.schemas import OrderOut
from app.services.rollypay_client import RollyPayClient
from app.services.payments import require_checkout
from app.config import settings

router = APIRouter(prefix="/orders", tags=["orders"])


class CreateOrderRequest(BaseModel):
    user_id: str
    purpose: str = "subscription"
    success_redirect_url: str = "https://your-site.example/payment/success"
    fail_redirect_url: str = "https://your-site.example/payment/fail"


@router.post("", response_model=OrderOut)
async def create_order(payload: CreateOrderRequest, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    require_checkout(user)

    ba_result = await db.execute(select(BillingAccount).where(BillingAccount.user_id == user.id))
    billing = ba_result.scalar_one_or_none()
    if billing and (billing.limit_blocked or billing.admin_blocked):
        raise HTTPException(409, 'Подписка приостановлена')
    if billing is None or billing.monthly_price <= 0:
        raise HTTPException(400, "У пользователя нет активных устройств для оплаты")

    if payload.purpose not in {"subscription"}:
        raise HTTPException(400, "Для пополнения баланса используйте /billing/top-up")

    order = Order(
        user_id=user.id,
        amount=billing.monthly_price,
        purpose=payload.purpose,
        status=OrderStatus.PENDING,
        provider_test=bool(settings.rollypay_enabled and settings.rollypay_test_mode),
    )
    db.add(order)
    await db.flush()

    from app.services.demo import simulate
    if await simulate(db, order, user):
        return order
    rollypay = RollyPayClient()
    try:
        payment = await rollypay.create_payment(
            order_id=order.id,
            amount_rub=order.amount,
            description=f"Оплата VPN, {billing.active_devices_count} устройств",
            success_redirect_url=payload.success_redirect_url,
            fail_redirect_url=payload.fail_redirect_url,
        )
    finally:
        await rollypay.close()

    order.provider_order_id = payment["provider_order_id"]
    order.payment_url = payment["payment_url"]
    await db.commit()
    await db.refresh(order)
    return order
