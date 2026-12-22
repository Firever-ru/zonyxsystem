from html import escape

from aiogram import F, Router
from aiogram.types import CallbackQuery, InlineKeyboardButton, InlineKeyboardMarkup

from app.config import settings
from app.subscription_view import subscription_state
from bot.api_client import core_api, CoreAPIError

router = Router()


def profile_text(profile: dict, billing: dict) -> str:
    state, _ = subscription_state(billing)
    lines = ['<b>zonyxvpn · Happ</b>', state,
             f"Устройств: {len(profile['devices'])} из {profile['limit']}",
             f"Цена за 30 дней: {billing['monthly_price']} ₽"]
    if profile['demo']:
        lines.append('Тестовый режим, без реальных платежей.')
    if profile['blocked']:
        lines.append('VPN остановлен для всех. Отвяжи лишнее устройство в кабинете и обнови подписку в Happ.')
    elif profile['url']:
        lines.extend(['Добавь одну и ту же ссылку на каждом устройстве. Выбери страну в Happ. Обновление — раз в 12 часов.',
                      f"<code>{escape(profile['url'])}</code>"])
    elif not profile['limit']:
        lines.append('Выбери лимит в личном кабинете и оплати подписку.')
    lines.append('При превышении лимита отключаются все устройства. Удаление профиля в Happ не снимает привязку в кабинете.')
    return '\n\n'.join(lines)


@router.callback_query(F.data.in_({'my_devices', 'add_device'}) | F.data.startswith('delete_device:'))
async def cb_my_devices(callback: CallbackQuery, core_user: dict):
    if callback.message.chat.type != 'private':
        return await callback.answer('Открой бота в личном чате.', show_alert=True)
    await callback.answer()
    try:
        profile = await core_api.shared(core_user['id'])
        billing = await core_api.get_billing_account(core_user['id'])
    except CoreAPIError:
        return await callback.message.answer('Подписка временно недоступна. Попробуй позже.')
    keyboard = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text='Управление устройствами', url=settings.site_base_url.rstrip('/')+'/dashboard')],
        [InlineKeyboardButton(text='Баланс и оплата', callback_data='billing')],
        [InlineKeyboardButton(text='В меню', callback_data='menu')],
    ])
    await callback.message.answer(profile_text(profile, billing), reply_markup=keyboard,
                                  parse_mode='HTML', disable_web_page_preview=True)