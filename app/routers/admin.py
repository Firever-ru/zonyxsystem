"""
Служебные админ-эндпоинты для панели на сайте + рассылки.

ВАЖНО про авторизацию: сейчас это простая проверка is_admin по user_id,
переданному явным параметром — временная схема для MVP. На сайте это
прикрывается серверной сессией (см. site/), сюда user_id попадает уже "из
доверенного источника" (самого сайта), а не напрямую от браузера — но
полноценную защиту (например, требовать подписанный service-token между
сайтом и Core API, если они окажутся на разных серверах) стоит добавить
до боевого релиза.
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import String, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import (
    AdminAuditLog,
    BillingAccount,
    BroadcastLog,
    Device,
    DeviceStatus,
    Order,
    OrderStatus,
    Server,
    User,
    BalanceTransaction,
)
from app.schemas import BroadcastLogCreate, BroadcastTargetsOut
from app.services.device_provisioning import account, reconcile
from app.services.billing import credit_balance, grant_referral_reward, create_notification

router = APIRouter(prefix="/admin", tags=["admin"])


async def _require_admin(user_id: str, db: AsyncSession) -> User:
    user = await db.get(User, user_id)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Требуются права администратора")
    return user


@router.get("/broadcast-targets", response_model=BroadcastTargetsOut)
async def broadcast_targets(admin_user_id: str, db: AsyncSession = Depends(get_db)):
    await _require_admin(admin_user_id, db)

    result = await db.execute(select(User.telegram_id).where(User.telegram_id.is_not(None)))
    telegram_ids = [tid for tid in result.scalars().all()]
    return {"telegram_ids": telegram_ids}


@router.post("/broadcast-log")
async def log_broadcast(payload: BroadcastLogCreate, db: AsyncSession = Depends(get_db)):
    await _require_admin(payload.admin_user_id, db)

    log = BroadcastLog(text=payload.text, sent_count=payload.sent_count, failed_count=payload.failed_count)
    db.add(log)
    await db.commit()
    return {"ok": True}


@router.get("/stats")
async def get_stats(admin_user_id: str, db: AsyncSession = Depends(get_db)):
    await _require_admin(admin_user_id, db)

    users_count = (await db.execute(select(func.count(User.id)))) .scalar_one()
    active_devices_count = (
        await db.execute(select(func.count(Device.id)).where(Device.status == DeviceStatus.ACTIVE))
    ).scalar_one()
    servers_count = (await db.execute(select(func.count(Server.id)).where(Server.is_active.is_(True)))).scalar_one()

    month_ago = datetime.utcnow() - timedelta(days=30)
    revenue_30d = (
        await db.execute(
            select(func.coalesce(func.sum(Order.amount), 0)).where(
                Order.status == OrderStatus.PAID, Order.paid_at >= month_ago
            )
        )
    ).scalar_one()

    return {
        "users_count": users_count,
        "active_devices_count": active_devices_count,
        "servers_count": servers_count,
        "revenue_30d": int(revenue_30d),
    }


class AdminUserOut(BaseModel):
    id: str
    telegram_id: int | None
    is_admin: bool
    created_at: datetime
    active_devices_count: int
    monthly_price: int
    billing_status: str | None
    balance_rub: int


@router.get("/users", response_model=list[AdminUserOut])
async def list_users(
    admin_user_id: str,
    search: str | None = None,
    limit: int = 50,
    offset: int = 0,
    db: AsyncSession = Depends(get_db),
):
    """
    Список пользователей для админки. search ищет по telegram_id (частичное
    совпадение как со строкой) — простая реализация, для реального поиска
    по username понадобится хранить username в БД (сейчас не сохраняем,
    Telegram Login Widget его присылает, но мы его игнорируем — можно
    добавить отдельным полем при необходимости).
    """
    await _require_admin(admin_user_id, db)

    query = select(User, BillingAccount).outerjoin(BillingAccount, BillingAccount.user_id == User.id)
    if search:
        query = query.where(func.cast(User.telegram_id, String).like(f"%{search}%"))
    result = await db.execute(query.order_by(User.created_at.desc()).limit(min(100,max(1,limit))).offset(max(0,offset)))
    out = []
    for user, billing in result:
        out.append(
            AdminUserOut(
                id=user.id,
                telegram_id=user.telegram_id,
                is_admin=user.is_admin,
                created_at=user.created_at,
                active_devices_count=billing.active_devices_count if billing else 0,
                monthly_price=billing.monthly_price if billing else 0,
                billing_status=billing.status.value if billing else None,
                balance_rub=billing.balance_rub if billing else 0,
            )
        )
    return out


class ToggleAccessRequest(BaseModel):
    admin_user_id: str
    enable: bool
    reason: str | None = None


@router.post("/users/{user_id}/toggle-access")
async def toggle_user_access(user_id: str, payload: ToggleAccessRequest, db: AsyncSession = Depends(get_db)):
    """
    Ручное включение/выключение доступа пользователя (все его устройства,
    на всех серверах) — например, если нужно выдать бесплатный доступ,
    временно заблокировать нарушителя и т.п., в обход обычного биллинг-цикла.
    """
    admin = await _require_admin(payload.admin_user_id, db)

    target_user = await db.get(User, user_id)
    if target_user is None:
        raise HTTPException(404, "Пользователь не найден")

    billing = await account(db, user_id)
    if not billing:
        raise HTTPException(404)
    billing.admin_blocked = not payload.enable
    await reconcile(db, billing, datetime.utcnow())

    db.add(
        AdminAuditLog(
            admin_user_id=admin.id,
            action="enable_access" if payload.enable else "disable_access",
            target_user_id=user_id,
            details=payload.reason,
        )
    )
    await db.commit()
    return {"ok": True}


class ManualPayment(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra='forbid')
    admin_user_id: str
    amount: int = Field(ge=1, le=100000)
    note: str = Field(min_length=3, max_length=300)
    operation_id: str = Field(pattern=r'^[a-f0-9]{32}$')


@router.post('/users/{user_id}/manual-payment')
async def manual_payment(user_id: str, payload: ManualPayment, db: AsyncSession = Depends(get_db)):
    """Record money actually received by the owner; never called by public checkout."""
    await _require_admin(payload.admin_user_id, db)
    billing = await account(db, user_id)
    if not billing:
        raise HTTPException(404, 'Лицевой счёт не найден')
    key = 'manual-payment:' + payload.operation_id
    existing = await db.scalar(select(BalanceTransaction).where(BalanceTransaction.external_key == key))
    if existing:
        if existing.user_id != user_id or existing.amount != payload.amount or existing.description != payload.note:
            raise HTTPException(409, 'Номер операции уже использован с другими данными')
        return {'ok': True, 'already_processed': True, 'balance_rub': billing.balance_rub}
    order = Order(user_id=user_id, amount=payload.amount, provider='manual', purpose='top_up',
                  status=OrderStatus.PAID, paid_at=datetime.utcnow(), provider_order_id=key)
    db.add(order)
    await db.flush()
    await credit_balance(db, billing=billing, amount=payload.amount, external_key=key,
                         kind='manual_payment', description=payload.note)
    await grant_referral_reward(db, order.id)
    db.add(AdminAuditLog(admin_user_id=payload.admin_user_id, target_user_id=user_id,
                         action='manual_payment', details=f'{key}; {payload.amount} RUB; order={order.id}'))
    await create_notification(db, user_id=user_id, kind='manual_payment', title='Баланс пополнен',
                              message=f'Администратор подтвердил оплату на {payload.amount} ₽.', dedupe_key=key)
    await db.commit()
    return {'ok': True, 'already_processed': False, 'balance_rub': billing.balance_rub}
