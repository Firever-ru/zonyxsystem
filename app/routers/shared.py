import hashlib
import hmac
import secrets
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.models import Binding, BillingStatus, Device, DeviceStatus, SharedProfile, User
from app.routers.devices import _ensure_terms_accepted, _get_active_servers, get_device_subscription, recalculate
from app.services.billing import create_notification
from app.services.demo import require_tester
from app.services.device_provisioning import account, reconcile

router = APIRouter(prefix='/shared')


class ImportRequest(BaseModel):
    token: str = Field(pattern=r'^[A-Za-z0-9_-]{32}$')
    hwid: str = Field(min_length=1, max_length=256)
    model: str = Field(default='Happ', max_length=100)


class Plan(BaseModel):
    limit: int = Field(ge=1, le=20)


async def bindings(db, uid):
    return list(await db.scalars(select(Binding).where(Binding.user_id == uid, Binding.removed.is_(False))
                                 .order_by(Binding.created_at, Binding.id)))


async def slots(db, uid):
    return list(await db.scalars(select(Device).where(Device.user_id == uid, Device.deleting.is_(False))
                                 .order_by(Device.created_at, Device.id)))


def active(b):
    return (not b.admin_blocked and b.status == BillingStatus.ACTIVE and b.next_billing_date
            and b.next_billing_date > datetime.utcnow())


async def lock(db, uid):
    b = await account(db, uid)
    if not b:
        raise HTTPException(404)
    user = await db.get(User, uid)
    require_tester(user)
    await _ensure_terms_accepted(user, db)
    return b


async def ensure_profile(db, b):
    profile = await db.get(SharedProfile, b.user_id)
    if not profile:
        profile = SharedProfile(user_id=b.user_id, token=secrets.token_urlsafe(24))
        db.add(profile)
        await db.flush()
    return profile


async def refresh(db, b, entries):
    was_blocked = b.limit_blocked
    b.limit_blocked = len(entries) > b.active_devices_count
    if b.limit_blocked and not was_blocked:
        await create_notification(db, user_id=b.user_id, kind='device_limit', title='Превышен лимит устройств',
            message=f'Подключено {len(entries)} из {b.active_devices_count}. VPN остановлен для всех. '
                    f'Отвяжи лишнее устройство: {settings.site_base_url}/dashboard',
            dedupe_key='limit:' + secrets.token_hex(16))
    if not b.limit_blocked:
        occupied = {item.slot for item in entries if item.slot}
        free = iter(d.id for d in await slots(db, b.user_id) if d.id not in occupied)
        for item in entries:
            if not item.slot:
                item.slot = next(free)
    await db.flush()
    await reconcile(db, b, datetime.utcnow())
    await db.commit()


@router.get('/{uid}')
async def overview(uid: str, db: AsyncSession = Depends(get_db)):
    b = await lock(db, uid)
    entries = await bindings(db, uid)
    profile = await ensure_profile(db, b)
    base = (settings.subscription_base_url or settings.site_base_url).rstrip('/')
    url = f'{base}/sub/{profile.token}' if active(b) and b.active_devices_count and not b.limit_blocked else None
    await db.commit()
    return dict(url=url, limit=b.active_devices_count, blocked=b.limit_blocked, demo=settings.demo_payments,
                devices=[dict(id=e.id, model=e.model, since=e.created_at, waiting=e.slot is None) for e in entries])


@router.post('/{uid}/plan')
async def change_plan(uid: str, plan: Plan, db: AsyncSession = Depends(get_db)):
    b = await lock(db, uid)
    await _get_active_servers(db)
    if b.admin_blocked:
        raise HTTPException(403)
    await ensure_profile(db, b)
    existing = await slots(db, uid)
    entries = await bindings(db, uid)
    used = {e.slot for e in entries}
    existing.sort(key=lambda d: d.id not in used)
    for d in existing[plan.limit:]:
        d.deleting = True
        for e in entries:
            if e.slot == d.id:
                e.slot = None
    for _ in range(plan.limit - len(existing)):
        db.add(Device(user_id=uid, label='Happ', status=DeviceStatus.EXPIRED))
    await recalculate(db, b)
    await refresh(db, b, entries)
    return {'ok': True}


@router.post('/{uid}/remove/{key}')
async def remove(uid: str, key: str, db: AsyncSession = Depends(get_db)):
    b = await lock(db, uid)
    item = await db.get(Binding, key)
    if not item or item.user_id != uid or item.removed:
        raise HTTPException(404)
    item.removed = True
    if item.slot:
        old = await db.get(Device, item.slot)
        old.deleting = True
        item.slot = None
        db.add(Device(user_id=uid, label='Happ', status=DeviceStatus.EXPIRED))
    await refresh(db, b, await bindings(db, uid))
    return {'ok': True}


@router.post('/{uid}/reset')
async def reset(uid: str, db: AsyncSession = Depends(get_db)):
    b = await lock(db, uid)
    profile = await ensure_profile(db, b)
    profile.token = secrets.token_urlsafe(24)
    for item in await db.scalars(select(Binding).where(Binding.user_id == uid)):
        await db.delete(item)
    for old in await slots(db, uid):
        old.deleting = True
        db.add(Device(user_id=uid, label='Happ', status=DeviceStatus.EXPIRED))
    await refresh(db, b, [])
    return {'ok': True}


@router.post('/import')
async def import_profile(payload: ImportRequest, db: AsyncSession = Depends(get_db)):
    uid = await db.scalar(select(SharedProfile.user_id).where(SharedProfile.token == payload.token))
    if not uid:
        raise HTTPException(404)
    b = await account(db, uid)
    require_tester(await db.get(User, uid))
    profile = await db.get(SharedProfile, uid)
    if not b or profile.token != payload.token or not active(b) or not b.active_devices_count:
        raise HTTPException(404)
    hwid = payload.hwid.strip()
    if not hwid or not hwid.isprintable():
        raise HTTPException(400)
    fingerprint = hmac.new(profile.token.encode(), hwid.encode(), hashlib.sha256).hexdigest()
    item = await db.scalar(select(Binding).where(Binding.user_id == uid, Binding.fingerprint == fingerprint))
    if b.limit_blocked or (item and item.removed):
        raise HTTPException(403)
    if not item:
        entries = await bindings(db, uid)
        item = Binding(user_id=uid, fingerprint=fingerprint, model=payload.model.strip() or 'Happ')
        db.add(item)
        await refresh(db, b, entries + [item])
        if b.limit_blocked:
            raise HTTPException(403)
    if not item.slot:
        raise HTTPException(503)
    response = await get_device_subscription(item.slot, db)
    response.headers['subscription-userinfo'] = f'expire={int((b.next_billing_date - datetime(1970,1,1)).total_seconds())}'
    return response