"""
Рассылка сообщений всем пользователям бота. Доступно только тем, у кого
core_user["is_admin"] == True (флаг проставляется вручную в БД — см. README,
полноценная админ-панель появится вместе с сайтом).
"""

import asyncio

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup, Message

from bot.api_client import core_api

router = Router()


class BroadcastStates(StatesGroup):
    waiting_for_text = State()
    waiting_for_confirm = State()


def _confirm_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="✅ Отправить всем", callback_data="broadcast_confirm")],
            [InlineKeyboardButton(text="❌ Отмена", callback_data="broadcast_cancel")],
        ]
    )


@router.message(Command("broadcast"))
async def cmd_broadcast(message: Message, state: FSMContext, core_user: dict):
    if not core_user.get("is_admin"):
        return  # тихо игнорируем — не палим существование команды не-админам

    await message.answer(
        "Пришли текст рассылки одним сообщением (поддерживается HTML-разметка Telegram)."
    )
    await state.set_state(BroadcastStates.waiting_for_text)


@router.message(BroadcastStates.waiting_for_text)
async def process_broadcast_text(message: Message, state: FSMContext):
    await state.update_data(broadcast_text=message.html_text)
    await state.set_state(BroadcastStates.waiting_for_confirm)

    await message.answer(
        f"Предпросмотр:\n\n{message.html_text}\n\nОтправить это сообщение всем пользователям бота?",
        reply_markup=_confirm_keyboard(),
    )


@router.callback_query(F.data == "broadcast_cancel")
async def cb_broadcast_cancel(callback: CallbackQuery, state: FSMContext):
    await state.clear()
    await callback.answer("Рассылка отменена")
    await callback.message.answer("Отменил.")


@router.callback_query(F.data == "broadcast_confirm")
async def cb_broadcast_confirm(callback: CallbackQuery, state: FSMContext, core_user: dict):
    await callback.answer()
    data = await state.get_data()
    text = data.get("broadcast_text")
    await state.clear()

    if not text:
        await callback.message.answer("Текст рассылки потерялся, начни заново: /broadcast")
        return

    targets = await core_api.get_broadcast_targets(admin_user_id=core_user["id"])
    await callback.message.answer(f"Начинаю рассылку на {len(targets)} пользователей...")

    bot = callback.message.bot
    sent, failed = 0, 0
    for telegram_id in targets:
        try:
            await bot.send_message(telegram_id, text)
            sent += 1
        except Exception:
            failed += 1
        # Telegram лимитирует ~30 сообщений/сек в разные чаты — держим темп безопаснее,
        # чтобы не словить flood-wait на большой базе пользователей.
        await asyncio.sleep(0.05)

    await core_api.log_broadcast(admin_user_id=core_user["id"], text=text, sent_count=sent, failed_count=failed)
    await callback.message.answer(f"Готово. Успешно: {sent}, не доставлено: {failed}.")
