import httpx
from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.types import CallbackQuery, Message

from bot.api_client import core_api, CoreAPIError
from bot.keyboards import main_menu_keyboard, back_to_menu_keyboard

router = Router()


class Support(StatesGroup):
    writing = State()


@router.callback_query(F.data == 'support')
@router.message(Command('support'))
async def begin(event: Message | CallbackQuery, state: FSMContext):
    message = event
    if isinstance(event, CallbackQuery):
        await event.answer()
        message = event.message
    if message.chat.type != 'private':
        return await message.answer('Напиши боту в личном чате.')
    await state.clear()
    await state.set_state(Support.writing)
    await message.answer('Опиши ошибку одним сообщением до 3000 символов. Укажи устройство и приложение. '
                         'Не отправляй пароли, ссылки подписки и данные карты. Отмена: /cancel',
                         reply_markup=back_to_menu_keyboard())


@router.message(Support.writing, Command('cancel'))
async def cancel(message: Message, state: FSMContext):
    await state.clear()
    await message.answer('Обращение отменено.', reply_markup=main_menu_keyboard())


@router.message(Support.writing, ~F.text.startswith('/'))
async def submit(message: Message, state: FSMContext, core_user: dict):
    text = (message.text or '').strip()
    if not 1 <= len(text) <= 3000:
        return await message.answer('Нужен текст от 1 до 3000 символов.')
    try:
        result = await core_api.report(core_user['id'], text)
    except (httpx.HTTPError, CoreAPIError):
        return await message.answer('Не удалось подтвердить отправку. Проверь раздел «Помощь» на сайте.')
    await state.clear()
    await message.answer(f"Обращение №{result['id']} принято. Статус доступен в разделе «Помощь» на сайте.",
                         reply_markup=main_menu_keyboard())