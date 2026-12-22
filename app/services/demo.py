from datetime import datetime
from fastapi import HTTPException
from app.config import settings
from app.models import OrderStatus
from app.services.billing import credit_balance, grant_referral_reward
from app.services.device_provisioning import account


def require_tester(user):
    if settings.demo_payments and (settings.environment != 'demo' or not user or
            str(user.telegram_id) not in {s.strip() for s in settings.demo_telegram_ids.split(',')}):
        raise HTTPException(403, 'Demo unavailable')


async def simulate(db, order, user):
    if not settings.demo_payments:
        return False
    require_tester(user)
    billing = await account(db, user.id)
    order.provider = 'demo'
    order.provider_order_id = 'demo-' + order.id
    order.payment_url = settings.site_base_url.rstrip('/') + '/dashboard'
    order.status = OrderStatus.PAID
    order.paid_at = datetime.utcnow()
    if order.purpose == 'subscription':
        order.activation_pending = True
    else:
        await credit_balance(db, billing=billing, amount=order.amount, external_key='demo:'+order.id,
                             kind='top_up', description='DEMO')
    await grant_referral_reward(db, order.id)
    await db.commit()
    return True
