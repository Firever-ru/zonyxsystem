"""Хранение уведомлений и доставка копии в Telegram."""

from datetime import datetime

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import User, UserNotification


async def send_telegram_message(telegram_id: int, text: str) -> bool:
    """Отправляет сообщение напрямую через Bot API.

    Бот может быть запущен отдельным процессом, поэтому уведомления не зависят
    от того, находится ли пользователь сейчас в диалоге с aiogram.
    """
    if not settings.telegram_bot_token:
        return False

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=15.0) as client:
            response = await client.post(
                url,
                json={"chat_id": telegram_id, "text": text, "parse_mode": "HTML"},
            )
            return response.is_success
    except httpx.HTTPError:
        return False


async def deliver_notification(
    db: AsyncSession, notification: UserNotification, user: User | None = None
) -> bool:
    """Пробует отправить уведомление в Telegram и отмечает успешную доставку."""
    if user is None:
        user = await db.get(User, notification.user_id)
    if user is None or user.telegram_id is None:
        return False

    sent = await send_telegram_message(
        user.telegram_id,
        f"<b>{notification.title}</b>\n{notification.message}",
    )
    if sent:
        notification.telegram_sent_at = datetime.utcnow()
        await db.commit()
    return sent