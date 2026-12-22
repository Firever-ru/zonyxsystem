"""
Точка входа бота. Запуск: python -m bot.main

ВАЖНО про порядок подключения роутеров: у devices.router есть хендлер
на конкретное FSM-состояние (AddDeviceStates.waiting_for_label), а у
start.router — catch-all @router.message() без фильтра ("не понял команду").
aiogram проверяет роутеры в порядке подключения и берёт первый подошедший
хендлер — поэтому catch-all должен идти ПОСЛЕДНИМ, иначе он перехватит
сообщение с названием устройства раньше, чем FSM-хендлер успеет сработать.
"""

import asyncio
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode

from app.config import settings
from bot.handlers import admin, billing, devices, start, support
from bot.middleware import TermsCheckMiddleware

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("bot")


async def main() -> None:
    if not settings.telegram_bot_token:
        raise RuntimeError("TELEGRAM_BOT_TOKEN не задан в .env")

    bot = Bot(token=settings.telegram_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML))
    dp = Dispatcher()

    dp.message.middleware(TermsCheckMiddleware())
    dp.callback_query.middleware(TermsCheckMiddleware())

    # Порядок важен — см. docstring выше. devices/billing/admin (с конкретными
    # фильтрами и состояниями) идут раньше start (там catch-all).
    dp.include_router(support.router)
    dp.include_router(devices.router)
    dp.include_router(billing.router)
    dp.include_router(admin.router)
    dp.include_router(start.router)

    logger.info("Бот запускается...")
    await bot.delete_webhook(drop_pending_updates=True)
    await dp.start_polling(bot)


if __name__ == "__main__":
    asyncio.run(main())
