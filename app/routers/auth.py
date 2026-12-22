import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import update

from app.database import get_db
from app.models import LoginToken
from app.routers.users import get_or_create_user_by_telegram_id

router = APIRouter(prefix="/auth", tags=["auth"])

TOKEN_TTL_MINUTES = 10


class ClaimRequest(BaseModel):
    telegram_id: int


@router.post("/login-tokens")
async def create_login_token(db: AsyncSession = Depends(get_db)):
    """Сайт создаёт токен и отправляет пользователя в бота по deep link."""
    token = secrets.token_urlsafe(24)
    db.add(LoginToken(token=token, expires_at=datetime.utcnow() + timedelta(minutes=TOKEN_TTL_MINUTES)))
    await db.commit()
    return {"token": token}


@router.get("/login-tokens/{token}")
async def login_token_status(token: str, db: AsyncSession = Depends(get_db)):
    """
    Поллинг сайта. Когда токен подтверждён ботом — отдаём user_id ОДИН раз
    (повторный запрос вернёт expired), чтобы токен нельзя было переиспользовать.
    """
    lt = await db.get(LoginToken, token)
    if lt is None or lt.consumed or lt.expires_at < datetime.utcnow():
        return {"status": "expired", "user_id": None}
    if lt.claimed_user_id is None:
        return {"status": "pending", "user_id": None}
    changed = await db.execute(update(LoginToken).where(LoginToken.token == token,
        LoginToken.consumed.is_(False), LoginToken.expires_at > datetime.utcnow()).values(consumed=True))
    if not changed.rowcount:
        return {'status': 'expired', 'user_id': None}
    await db.commit()
    return {"status": "claimed", "user_id": lt.claimed_user_id}


@router.post("/login-tokens/{token}/claim")
async def claim_login_token(token: str, payload: ClaimRequest, db: AsyncSession = Depends(get_db)):
    """Вызывает бот: пользователь нажал Start с этим токеном — привязываем его telegram_id."""
    lt = await db.get(LoginToken, token)
    if lt is None or lt.consumed or lt.expires_at < datetime.utcnow():
        raise HTTPException(404, "Ссылка входа устарела — вернись на сайт и нажми «Войти» ещё раз")
    user = await get_or_create_user_by_telegram_id(db, payload.telegram_id)
    changed = await db.execute(update(LoginToken).where(LoginToken.token == token,
        LoginToken.consumed.is_(False), LoginToken.claimed_user_id.is_(None),
        LoginToken.expires_at > datetime.utcnow()).values(claimed_user_id=user.id))
    if not changed.rowcount:
        raise HTTPException(409)
    await db.commit()
    return {"ok": True, "user_id": user.id}
