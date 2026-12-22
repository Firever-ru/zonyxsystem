from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.config import settings

# TODO: заменить на реальные ссылки, когда будут готовы тексты документов
# (можно отдавать статические страницы сайта /privacy и /terms, либо
# генерировать ссылку на веб-страницу, которая рендерит content_markdown
# из /legal/current).
PRIVACY_POLICY_URL = f"{settings.site_base_url}/privacy"
TERMS_OF_SERVICE_URL = f"{settings.site_base_url}/terms"


def terms_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📄 Политика конфиденциальности", url=PRIVACY_POLICY_URL)],
            [InlineKeyboardButton(text="📄 Пользовательское соглашение", url=TERMS_OF_SERVICE_URL)],
            [InlineKeyboardButton(text="✅ Согласен", callback_data="accept_terms")],
        ]
    )


def main_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="📱 Подписка Happ и устройства", callback_data="my_devices")],
            [InlineKeyboardButton(text="💰 Баланс и оплата", callback_data="billing")],
            [InlineKeyboardButton(text="🎁 Пригласить друга", callback_data="referral")],
            [InlineKeyboardButton(text="Сообщить об ошибке", callback_data="support")],
        ]
    )


def back_to_menu_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")]])


def device_actions_keyboard(device_id: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [InlineKeyboardButton(text="🗑 Удалить это устройство", callback_data=f"delete_device:{device_id}")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
        ]
    )


def top_up_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(text="100 ₽", callback_data="top_up:100"),
                InlineKeyboardButton(text="300 ₽", callback_data="top_up:300"),
                InlineKeyboardButton(text="500 ₽", callback_data="top_up:500"),
            ],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
        ]
    )


def auto_renew_keyboard(enabled: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=("⏸ Выключить автопродление" if enabled else "▶️ Включить автопродление"),
                    callback_data=f"auto_renew:{'0' if enabled else '1'}",
                )
            ],
            [InlineKeyboardButton(text="💰 Пополнить баланс", callback_data="billing")],
            [InlineKeyboardButton(text="⬅️ В меню", callback_data="menu")],
        ]
    )
