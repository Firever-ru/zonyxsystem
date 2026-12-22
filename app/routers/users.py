from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import BillingAccount, LegalDocument, LegalDocType, Order, OrderStatus, User
from app.schemas import AcceptTermsRequest, ReferralApplyRequest, UserCreate, UserOut

router = APIRouter(prefix="/users", tags=["users"])


async def _current_terms_version(db: AsyncSession) -> int:
    """Максимальная версия среди опубликованных документов = версия, которую нужно принять."""
    result = await db.execute(select(LegalDocument.version).where(LegalDocument.is_current.is_(True)))
    versions = result.scalars().all()
    return max(versions) if versions else 0


async def get_or_create_user_by_telegram_id(db: AsyncSession, telegram_id: int) -> User:
    """Единая точка создания пользователя (бот, сайт-вход через бота, виджет)."""
    result = await db.execute(select(User).where(User.telegram_id == telegram_id))
    user = result.scalar_one_or_none()
    if user is None:
        user = User(telegram_id=telegram_id, referral_code=_new_referral_code())
        db.add(user)
        await db.flush()
        db.add(BillingAccount(user_id=user.id, active_devices_count=0, monthly_price=0))
        await db.commit()
        await db.refresh(user)
    else:
        changed = False
        if not user.referral_code:
            user.referral_code = _new_referral_code()
            changed = True
        billing = await db.execute(select(BillingAccount).where(BillingAccount.user_id == user.id))
        if billing.scalar_one_or_none() is None:
            db.add(BillingAccount(user_id=user.id, active_devices_count=0, monthly_price=0))
            changed = True
        if changed:
            await db.commit()
            await db.refresh(user)
    return user


def _new_referral_code() -> str:
    import secrets
    import string

    alphabet = string.ascii_uppercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(10))


@router.post("", response_model=UserOut)
async def get_or_create_user(payload: UserCreate, db: AsyncSession = Depends(get_db)):
    """Идемпотентно создаёт пользователя по telegram_id (или возвращает существующего)."""
    if payload.telegram_id is None:
        user = User(email=payload.email, phone=payload.phone, referral_code=_new_referral_code())
        db.add(user)
        await db.flush()
        db.add(BillingAccount(user_id=user.id, active_devices_count=0, monthly_price=0))
        await db.commit()
        await db.refresh(user)
        return user
    return await get_or_create_user_by_telegram_id(db, payload.telegram_id)


@router.post("/{user_id}/referral")
async def apply_referral(user_id: str, payload: ReferralApplyRequest, db: AsyncSession = Depends(get_db)):
    """Привязывает приглашение до первой успешной оплаты пользователя."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    if user.referred_by_user_id:
        return {"ok": True, "already_applied": True}

    paid_result = await db.execute(
        select(Order.id).where(Order.user_id == user.id, Order.status == OrderStatus.PAID).limit(1)
    )
    if paid_result.scalar_one_or_none() is not None:
        raise HTTPException(409, "Реферальный код можно применить только до первой оплаты")

    code = payload.code.strip().upper()
    referrer_result = await db.execute(select(User).where(User.referral_code == code))
    referrer = referrer_result.scalar_one_or_none()
    if referrer is None:
        raise HTTPException(404, "Реферальный код не найден")
    if referrer.id == user.id:
        raise HTTPException(400, "Нельзя применить собственный реферальный код")

    user.referred_by_user_id = referrer.id
    await db.commit()
    return {"ok": True, "referrer_user_id": referrer.id}


@router.get("/{user_id}", response_model=UserOut)
async def get_user(user_id: str, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")
    return user


@router.get("/{user_id}/terms-status")
async def terms_status(user_id: str, db: AsyncSession = Depends(get_db)):
    """Бот/сайт вызывают это перед любым действием, чтобы понять — нужно ли показать согласие."""
    user = await db.get(User, user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")

    current_version = await _current_terms_version(db)
    needs_acceptance = user.terms_version < current_version

    return {
        "needs_acceptance": needs_acceptance,
        "current_version": current_version,
        "accepted_version": user.terms_version,
    }


@router.post("/accept-terms", response_model=UserOut)
async def accept_terms(payload: AcceptTermsRequest, db: AsyncSession = Depends(get_db)):
    user = await db.get(User, payload.user_id)
    if user is None:
        raise HTTPException(404, "Пользователь не найден")

    current_version = await _current_terms_version(db)
    if payload.version != current_version:
        raise HTTPException(409, "Версия документов устарела, запросите актуальную заново")

    user.terms_accepted_at = datetime.utcnow()
    user.terms_version = current_version
    await db.commit()
    await db.refresh(user)
    return user
