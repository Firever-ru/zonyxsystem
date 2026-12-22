from aiogram import F, Router
from aiogram.filters import CommandObject, CommandStart
from aiogram.types import CallbackQuery, Message

from bot.api_client import CoreAPIError, core_api
from bot.keyboards import back_to_menu_keyboard, main_menu_keyboard, terms_keyboard

router = Router()

WELCOME_TEXT = (
    "Привет! 👋 Это бот zonyxvpn.\n\n"
    "Здесь можно добавлять устройства, смотреть статус и оплачивать подписку."
)


@router.message(CommandStart())
async def cmd_start(message: Message, command: CommandObject):
    user = await core_api.get_or_create_user(message.from_user.id)

    payload = (command.args or "").strip()
    if payload.startswith("login_"):
        try:
            await core_api.claim_login_token(payload[len("login_"):], message.from_user.id)
            await message.answer("Готово! Возвращайся на сайт — вход выполнен ✅")
        except Exception:
            await message.answer("Ссылка входа устарела. Вернись на сайт и нажми «Войти» ещё раз.")
            return
    elif payload.startswith("ref_"):
        try:
            await core_api.apply_referral(user["id"], payload[4:])
            await message.answer("Реферальный код применён. После первой оплаты тебе начислится бонус 50 ₽ 🎁")
        except CoreAPIError as exc:
            # Повторный /start по той же ссылке не должен ломать вход в бот.
            if exc.status_code not in (400, 404, 409):
                await message.answer("Не удалось применить реферальный код, но аккаунт готов к работе.")
    status = await core_api.terms_status(user["id"])

    if status["needs_acceptance"]:
        await message.answer(
            "Прежде чем продолжить, ознакомься и прими политику конфиденциальности "
            "и пользовательское соглашение 👇",
            reply_markup=terms_keyboard(),
        )
        return

    await message.answer(WELCOME_TEXT, reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "accept_terms")
async def cb_accept_terms(callback: CallbackQuery):
    user = await core_api.get_or_create_user(callback.from_user.id)
    status = await core_api.terms_status(user["id"])

    await core_api.accept_terms(user["id"], status["current_version"])
    await callback.answer("Спасибо! Документы приняты ✅")
    await callback.message.answer(WELCOME_TEXT, reply_markup=main_menu_keyboard())


@router.callback_query(F.data == "menu")
async def cb_menu(callback: CallbackQuery):
    await callback.answer()
    await callback.message.answer("Главное меню:", reply_markup=main_menu_keyboard())


@router.message()
async def fallback(message: Message):
    await message.answer("Не понял команду 🙂 Открой меню:", reply_markup=back_to_menu_keyboard())
