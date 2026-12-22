from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import Message
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from app.config import settings
from bot.api_client import CoreAPIError, core_api
from bot.keyboards import auto_renew_keyboard, main_menu_keyboard, top_up_keyboard

router = Router()


def _billing_text(billing: dict) -> str:
    next_date = (billing.get("next_billing_date") or "")[:10]
    next_line = f"\nСледующее продление: {next_date}" if next_date else ""
    return (
        ('Тестовый режим — без реальных платежей.\n' if settings.demo_payments else '') +
        f"💰 <b>Баланс: {billing.get('balance_rub', 0)} ₽</b>\n"
        f"Стоимость продления: {billing.get('monthly_price', 0)} ₽/мес\n"
        f"Автопродление: {'включено' if billing.get('auto_renew') else 'выключено'}"
        f"{next_line}"
    )


@router.callback_query(F.data == "billing")
async def cb_billing(callback: CallbackQuery, core_user: dict):
    await callback.answer()
    billing = await core_api.get_billing_account(core_user["id"])
    if not billing.get('online_payments_available'):
        return await callback.message.answer(
            _billing_text(billing) + '\n\nОнлайн-оплата пока отключена. Для пополнения свяжись с поддержкой.',
            reply_markup=InlineKeyboardMarkup(inline_keyboard=[
                [InlineKeyboardButton(text='Продлить с баланса', callback_data='renew')],
                [InlineKeyboardButton(text='В меню', callback_data='menu')],
            ]), parse_mode='HTML')
    await callback.message.answer(
        _billing_text(billing) + "\n\nВыбери сумму пополнения:",
        reply_markup=InlineKeyboardMarkup(inline_keyboard=[
            *top_up_keyboard().inline_keyboard[:-1],
            [InlineKeyboardButton(text='Другая сумма', callback_data='custom_amount')],
            [InlineKeyboardButton(text='Продлить с баланса', callback_data='renew')],
            *auto_renew_keyboard(billing['auto_renew']).inline_keyboard,
        ]),
        parse_mode="HTML",
    )


@router.callback_query(F.data == 'renew')
async def renew(callback: CallbackQuery, core_user: dict):
    await callback.answer()
    try:
        billing = await core_api.renew(core_user['id'])
    except CoreAPIError:
        return await callback.message.answer('Не удалось продлить. Проверь баланс и ожидающие платежи.', reply_markup=main_menu_keyboard())
    await callback.message.answer(_billing_text(billing), reply_markup=main_menu_keyboard())


@router.callback_query(F.data == 'custom_amount')
async def custom(callback: CallbackQuery, state: FSMContext):
    await callback.answer()
    await state.set_state('custom_amount')
    await callback.message.answer('Введи сумму в рублях от 50 до 100 000.', reply_markup=main_menu_keyboard())


from aiogram.filters import StateFilter


@router.message(StateFilter('custom_amount'))
async def amount_input(message: Message, state: FSMContext):
    value = (message.text or '').strip()
    if not value.isdecimal() or len(value)>6 or not 50 <= int(value) <= 100000:
        return await message.answer('Нужно целое число от 50 до 100 000.')
    await state.clear()
    await message.answer('Подтверди пополнение:', reply_markup=InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text=f'Пополнить на {int(value)} ₽', callback_data=f'top_up:{int(value)}')]]))


@router.callback_query(F.data.startswith("top_up:"))
async def cb_top_up(callback: CallbackQuery, core_user: dict):
    await callback.answer()
    try:
        amount = int(callback.data.split(":", 1)[1])
    except (TypeError, ValueError):
        await callback.message.answer("Некорректная сумма пополнения.")
        return

    try:
        order = await core_api.create_top_up(
            core_user["id"],
            amount,
            success_redirect_url=f"{settings.site_base_url}/dashboard?top_up=1",
            fail_redirect_url=f"{settings.site_base_url}/dashboard?top_up=0",
        )
    except CoreAPIError as exc:
        await callback.message.answer(f"Не получилось создать платёж: {exc.detail}")
        return

    if settings.demo_payments:
        await callback.message.answer(f'Тестовый баланс пополнен на {amount} ₽.', reply_markup=main_menu_keyboard())
        return
    keyboard = InlineKeyboardMarkup(
        inline_keyboard=[[InlineKeyboardButton(text=f"Оплатить {amount} ₽", url=order["payment_url"])]]
    )
    await callback.message.answer(
        f"Счёт на {amount} ₽ создан. После оплаты сумма появится на балансе.",
        reply_markup=keyboard,
    )


@router.callback_query(F.data.startswith("auto_renew:"))
async def cb_auto_renew(callback: CallbackQuery, core_user: dict):
    await callback.answer()
    enabled = callback.data.split(":", 1)[1] == "1"
    try:
        billing = await core_api.update_auto_renew(core_user["id"], enabled)
    except CoreAPIError as exc:
        await callback.message.answer(f"Не получилось изменить настройку: {exc.detail}")
        return
    await callback.message.answer(
        _billing_text(billing),
        reply_markup=auto_renew_keyboard(billing["auto_renew"]),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "referral")
async def cb_referral(callback: CallbackQuery, core_user: dict):
    await callback.answer()
    billing = await core_api.get_billing_account(core_user["id"])
    code = billing.get("referral_code")
    if not code:
        await callback.message.answer("Реферальная ссылка пока недоступна.", reply_markup=main_menu_keyboard())
        return
    bot_username = settings.telegram_bot_username.lstrip("@")
    link = f"https://t.me/{bot_username}?start=ref_{code}"
    await callback.message.answer(
        "🎁 Пригласи друга в zonyxvpn.\n\n"
        "После его первой успешной оплаты тебе начислится 100 ₽, а ему — 50 ₽.\n\n"
        f"Твоя ссылка:\n<code>{link}</code>",
        reply_markup=main_menu_keyboard(),
        parse_mode="HTML",
    )


@router.callback_query(F.data == "pay")
async def cb_pay_legacy(callback: CallbackQuery):
    """Сохраняем старую callback-кнопку совместимой с уже отправленным меню."""
    await callback.answer()
    await callback.message.answer("Открой раздел «Баланс и оплата».", reply_markup=main_menu_keyboard())