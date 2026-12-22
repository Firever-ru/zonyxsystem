"""Единое отображение состояния подписки в кабинете и Telegram."""
from datetime import datetime, timezone


def subscription_state(billing: dict, device: dict | None = None) -> tuple[str, bool]:
    if billing.get('limit_blocked'):
        return 'Превышен лимит устройств', False
    if billing.get('admin_blocked') or billing['status'] == 'frozen':
        return 'Заблокировано', False
    if not billing['active_devices_count']:
        return 'Нет устройств', False
    deadline = billing.get('next_billing_date')
    if deadline:
        expires = datetime.fromisoformat(deadline)
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if billing['status'] == 'active' and expires > datetime.now(timezone.utc):
            if device is not None and device['status'] != 'active':
                return 'Ожидается подключение сервера', False
            return 'Активно', True
    if billing.get('activation_pending'):
        return 'Оплачено, идёт активация', False
    return ('Срок истёк' if deadline else 'Ожидает оплаты'), False