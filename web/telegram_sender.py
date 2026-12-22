"""
Отправка сообщений напрямую через Telegram Bot API (HTTP), без aiogram и без
необходимости, чтобы процесс бота (bot/main.py) был запущен — рассылка из
админки сайта работает независимо от того, поднят бот или нет.
"""

import asyncio

import httpx

from app.config import settings


async def send_broadcast(telegram_ids: list[int], text: str) -> tuple[int, int]:
    """Возвращает (sent_count, failed_count). Держит паузу между отправками, чтобы не словить flood-wait."""
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не задан")

    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    sent, failed = 0, 0

    async with httpx.AsyncClient(timeout=10.0) as client:
        for chat_id in telegram_ids:
            try:
                resp = await client.post(url, json={"chat_id": chat_id, "text": text, "parse_mode": "HTML"})
                if resp.status_code == 200 and resp.json().get("ok"):
                    sent += 1
                else:
                    failed += 1
            except httpx.HTTPError:
                failed += 1
            await asyncio.sleep(0.05)

    return sent, failed
