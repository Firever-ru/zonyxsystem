"""Availability of external acquiring, independent of subscription billing."""
from fastapi import HTTPException

from app.config import settings


def checkout_available(user=None) -> bool:
    telegram_id = user.get('telegram_id') if isinstance(user, dict) else getattr(user, 'telegram_id', None)
    if settings.demo_payments:
        return telegram_id is not None and str(telegram_id) in {
            value.strip() for value in settings.demo_telegram_ids.split(',') if value.strip()
        }
    if not settings.rollypay_enabled:
        return False
    if not settings.rollypay_test_mode:
        return True
    allowed = {value.strip() for value in settings.rollypay_test_telegram_ids.split(',') if value.strip()}
    return telegram_id is not None and str(telegram_id) in allowed


def require_checkout(user=None) -> None:
    if settings.demo_payments and checkout_available(user):
        return
    if settings.rollypay_enabled and settings.rollypay_test_mode and not checkout_available(user):
        raise HTTPException(403, 'Тестовая оплата доступна только тестовым Telegram-аккаунтам')
    if not checkout_available(user):
        raise HTTPException(503, 'Онлайн-оплата пока отключена. Обратись в поддержку для пополнения баланса.')