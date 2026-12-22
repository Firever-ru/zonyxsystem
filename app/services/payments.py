"""Availability of external acquiring, independent of subscription billing."""
from fastapi import HTTPException

from app.config import settings


def require_checkout(user=None) -> None:
    if not settings.rollypay_enabled and not settings.demo_payments:
        raise HTTPException(503, 'Онлайн-оплата пока отключена. Обратись в поддержку для пополнения баланса.')
    if settings.rollypay_enabled and settings.rollypay_test_mode:
        allowed = {value.strip() for value in settings.rollypay_test_telegram_ids.split(',') if value.strip()}
        if user is None or user.telegram_id is None or str(user.telegram_id) not in allowed:
            raise HTTPException(403, 'Тестовая оплата доступна только тестовым Telegram-аккаунтам')