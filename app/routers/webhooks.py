from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Order, OrderStatus
from app.services.billing import (
    create_notification,
    credit_balance,
    grant_referral_reward,
)
from app.services.device_provisioning import account
from app.services.rollypay_client import RollyPayClient

router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/rollypay")
async def rollypay_webhook(request: Request, db: AsyncSession = Depends(get_db)):
    from app.config import settings
    if settings.demo_payments or not settings.rollypay_enabled:
        raise HTTPException(404)
    raw_body = await request.body()
    signature = request.headers.get("X-Signature", "")
    timestamp = request.headers.get("X-Timestamp", "")

    if not signature or not timestamp:
        raise HTTPException(400, "Отсутствуют заголовки подписи")

    if not RollyPayClient.verify_webhook_signature(raw_body, timestamp, signature):
        raise HTTPException(403, "Неверная подпись вебхука")

    payload = await request.json()
    event_type = payload.get("event_type")
    # order_id — наш Order.id, provider_order_id/payment_id — идентификатор
    # RollyPay. Поддерживаем оба поля, чтобы обработать актуальные колбэки и
    # старые тестовые события.
    our_order_id = str(payload.get("order_id") or "")
    provider_order_id = str(payload.get("provider_order_id") or payload.get("payment_id") or "")
    status = payload.get("status")

    if our_order_id:
        result = await db.execute(select(Order).with_for_update().where(Order.id == our_order_id))
    else:
        result = await db.execute(select(Order).with_for_update().where(Order.provider_order_id == provider_order_id))
    order = result.scalar_one_or_none()
    if order is None:
        raise HTTPException(404, "Заказ не найден")

    webhook_test = payload.get('test') is True or request.headers.get('X-Test-Mode', '').lower() == 'true'
    if webhook_test != order.provider_test:
        raise HTTPException(400, 'Платёжный режим заказа не совпадает с webhook')

    if provider_order_id and order.provider_order_id and provider_order_id != order.provider_order_id:
        raise HTTPException(400, "Идентификатор платежа не совпадает с заказом")

    webhook_amount = payload.get("amount")
    if event_type == 'payment.paid' and (webhook_amount is None or not provider_order_id
            or provider_order_id != order.provider_order_id or payload.get('currency', 'RUB') != 'RUB'):
        raise HTTPException(400, 'Invalid payment details')
    if webhook_amount is not None:
        try:
            # Суммы шлюза могут прийти как "100.00"; Decimal не теряет
            # точность и одновременно проверяет, что сумма целая в рублях.
            from decimal import Decimal, InvalidOperation

            parsed_amount = Decimal(str(webhook_amount))
            if not parsed_amount.is_finite() or parsed_amount != parsed_amount.to_integral_value() or int(parsed_amount) != order.amount:
                raise HTTPException(400, "Сумма вебхука не совпадает с суммой заказа")
        except (ValueError, InvalidOperation) as exc:
            raise HTTPException(400, "Некорректная сумма вебхука") from exc

    if event_type in ('payment.refunded', 'payment.chargeback') or status in ('refunded', 'chargeback'):
        order.status = OrderStatus.REFUNDED if event_type == 'payment.refunded' or status == 'refunded' else OrderStatus.CHARGEBACK
        order.activation_pending = False
        billing = await account(db, order.user_id)
        if billing:
            billing.admin_blocked = True
            notification_kind = 'payment_refunded' if order.status == OrderStatus.REFUNDED else 'payment_chargeback'
            await create_notification(
                db, user_id=order.user_id, kind=notification_kind,
                title='Оплата требует проверки',
                message='Зафиксирован возврат или отзыв платежа. Доступ приостановлен; свяжись с поддержкой.',
                dedupe_key=f'{notification_kind}:{order.id}',
            )
        await db.commit()
        return {'ok': True, 'access_suspended': True}

    # Never ignore a later payment.paid event: RollyPay can report a late
    # successful bank outcome for an order previously marked expired.
    if order.status == OrderStatus.PAID:
        return {"ok": True, "already_processed": True}

    if event_type in ("payment.canceled", "payment.expired") or status in ("canceled", "expired"):
        order.status = OrderStatus.EXPIRED if event_type == 'payment.expired' or status == 'expired' else OrderStatus.FAILED
        await db.commit()
        return {"ok": True}

    if event_type != "payment.paid" or status != "paid":
        # payment.created / прочие промежуточные события — просто подтверждаем получение
        return {"ok": True}

    order.status = OrderStatus.PAID
    order.paid_at = datetime.utcnow()
    if provider_order_id:
        order.provider_order_id = provider_order_id

    billing = await account(db, order.user_id)
    if not billing:
        raise HTTPException(409, 'Missing account')
    if order.purpose == 'subscription':
        order.activation_pending = True
    elif order.purpose == 'top_up':
        await credit_balance(db, billing=billing, amount=order.amount, external_key=f'payment:{order.id}',
                             kind='top_up', description='Пополнение через RollyPay')
        await create_notification(db, user_id=order.user_id, kind='top_up', title='Баланс пополнен',
                                  message=f'Зачислено {order.amount} ₽.', dedupe_key=f'top-up:{order.id}')
    else:
        raise HTTPException(409, 'Unknown order purpose')


    await grant_referral_reward(db, order.id)

    await db.commit()
    # The worker owns activation and Telegram delivery. Never wait for nodes here.
    return {"ok": True}
