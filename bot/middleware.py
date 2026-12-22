"""
Проверяет перед каждым апдейтом (кроме самого действия "Согласен"),
принял ли пользователь актуальную версию политики/оферты. Если нет —
показывает документы и блокирует остальные хендлеры.
"""

from collections.abc import Awaitable, Callable
from typing import Any

from aiogram import BaseMiddleware
from aiogram.types import CallbackQuery, Message, TelegramObject

from bot.api_client import core_api
from bot.keyboards import terms_keyboard

ALLOWED_WITHOUT_TERMS = {"accept_terms"}


class TermsCheckMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        telegram_user = data.get("event_from_user")
        if telegram_user is None:
            return await handler(event, data)

        # /start обрабатываем отдельно — там и создаётся пользователь
        if isinstance(event, Message) and (event.text or "").partition(" ")[0].split('@')[0] == '/start':
            await data['state'].clear()
            return await handler(event, data)

        callback_data = event.data if isinstance(event, CallbackQuery) else None
        if callback_data in {'menu', 'my_devices', 'add_device', 'referral', 'billing', 'support'}:
            await data['state'].clear()
        if callback_data in ALLOWED_WITHOUT_TERMS:
            return await handler(event, data)

        user = await core_api.get_or_create_user(telegram_user.id)
        status = await core_api.terms_status(user["id"])

        if status["needs_acceptance"]:
            text = (
                "Прежде чем продолжить, ознакомься и прими политику конфиденциальности "
                "и пользовательское соглашение 👇"
            )
            if isinstance(event, Message):
                await event.answer(text, reply_markup=terms_keyboard())
            elif isinstance(event, CallbackQuery):
                await event.message.answer(text, reply_markup=terms_keyboard())
                await event.answer()
            return None

        data["core_user"] = user
        return await handler(event, data)
