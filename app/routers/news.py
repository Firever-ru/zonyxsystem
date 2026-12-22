"""
Новости/акции для сайта. Публикация — только для админа (пока простая
проверка is_admin по user_id в теле запроса; полноценная сессионная админ-
авторизация — отдельная задача при постройке сайта, см. TODO в README).
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import NewsPost, User
from app.schemas import NewsPostCreate, NewsPostOut

router = APIRouter(prefix="/news", tags=["news"])


async def _require_admin(user_id: str, db: AsyncSession) -> User:
    user = await db.get(User, user_id)
    if user is None or not user.is_admin:
        raise HTTPException(403, "Требуются права администратора")
    return user


@router.get("", response_model=list[NewsPostOut])
async def list_news(db: AsyncSession = Depends(get_db)):
    """Публичный список — только опубликованные новости, свежие сверху."""
    result = await db.execute(
        select(NewsPost).where(NewsPost.is_published.is_(True)).order_by(NewsPost.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{news_id}", response_model=NewsPostOut)
async def get_news(news_id: str, db: AsyncSession = Depends(get_db)):
    news = await db.get(NewsPost, news_id)
    if news is None or not news.is_published:
        raise HTTPException(404, "Новость не найдена")
    return news


@router.post("", response_model=NewsPostOut)
async def create_news(payload: NewsPostCreate, db: AsyncSession = Depends(get_db)):
    await _require_admin(payload.admin_user_id, db)

    news = NewsPost(
        title=payload.title,
        content_markdown=payload.content_markdown,
        is_published=payload.is_published,
    )
    db.add(news)
    await db.commit()
    await db.refresh(news)
    return news


@router.delete("/{news_id}")
async def delete_news(news_id: str, admin_user_id: str, db: AsyncSession = Depends(get_db)):
    await _require_admin(admin_user_id, db)

    news = await db.get(NewsPost, news_id)
    if news is None:
        raise HTTPException(404, "Новость не найдена")
    await db.delete(news)
    await db.commit()
    return {"ok": True}
