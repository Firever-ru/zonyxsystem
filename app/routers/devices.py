import base64
import json
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database import get_db
from app.models import BillingAccount, Device, DeviceServerAccess, DeviceStatus, Server, User
from app.schemas import DeviceCreate, DeviceOut
from app.services.billing import calculate_monthly_price
from app.services.device_provisioning import account, sync_device
from app.models import BillingStatus
from app.services.xui_client import to_expiry_ms

router = APIRouter(prefix="/devices", tags=["devices"])


async def _ensure_terms_accepted(user: User, db: AsyncSession) -> None:
    from app.routers.users import _current_terms_version  # локальный импорт, чтобы избежать циклов

    current_version = await _current_terms_version(db)
    if current_version > 0 and user.terms_version < current_version:
        raise HTTPException(403, "Нужно принять политику конфиденциальности и пользовательское соглашение")


async def _get_active_servers(db: AsyncSession) -> list[Server]:
    result = await db.execute(select(Server).where(Server.is_active.is_(True)))
    servers = result.scalars().all()
    if not servers:
        raise HTTPException(500, "Ни одного активного сервера 3x-ui не настроено (таблица servers пуста)")
    return servers


async def recalculate(db, billing):
    devices = await db.scalars(select(Device.id).where(Device.user_id == billing.user_id,
                                                      Device.deleting.is_(False)))
    billing.active_devices_count = len(devices.all())
    billing.monthly_price = calculate_monthly_price(billing.active_devices_count)



async def get_device_subscription(device_id: str, db: AsyncSession = Depends(get_db)):
    """
    Агрегированная subscription-ссылка: отдаёт base64 от списка vless://
    ссылок со ВСЕХ серверов этого устройства, разделённых переводом строки —
    стандартный формат subscription, который понимают v2rayNG/Hiddify/NekoBox
    и другие клиенты. Именно эту ссылку выдаём пользователю (не отдельные
    vless:// на каждый сервер), чтобы при добавлении нового сервера в неё
    просто попал новый узел, и пользователю не нужно было ничего менять руками.

    Заголовок profile-title — стандартное соглашение (его понимают
    v2rayNG/Hiddify/Happ/v2Box и др.): имя, под которым подписка появится
    в приложении. Задаём его фиксированным ("zonyxvpn"), а не зависящим от
    того, что пользователь вписал в название устройства — так в списке
    подписок в приложении всегда одинаковое узнаваемое имя.
    """
    result = await db.execute(
        select(Device).where(Device.id == device_id).options(selectinload(Device.server_accesses))
    )
    device = result.scalar_one_or_none()
    if device is None:
        raise HTTPException(404, "Устройство не найдено")

    billing_result = await db.execute(
        select(BillingAccount).where(BillingAccount.user_id == device.user_id)
    )
    billing = billing_result.scalar_one_or_none()
    if (
        device.status != DeviceStatus.ACTIVE
        or billing is None
        or device.deleting or billing.limit_blocked or billing.admin_blocked or not billing.next_billing_date
        or billing.status.value != "active"
        or (billing.next_billing_date is not None and billing.next_billing_date <= datetime.utcnow())
    ):
        raise HTTPException(404, "Подписка не найдена или неактивна")

    active_server_result = await db.execute(select(Server.id).where(Server.is_active.is_(True)))
    active_server_ids = set(active_server_result.scalars().all())
    active_links = [
        access.vpn_link
        for access in device.server_accesses
        if access.status == DeviceStatus.ACTIVE and access.server_id in active_server_ids
        and json.loads(access.xui_raw_client).get("expiryTime", 0) >= to_expiry_ms(billing.next_billing_date)
    ]
    if not active_links:
        raise HTTPException(503)
    body = "\n".join(active_links)
    encoded = base64.b64encode(body.encode()).decode()

    title_b64 = base64.b64encode("zonyxvpn".encode()).decode()
    headers = {
        "profile-title": f"base64:{title_b64}",
        "profile-update-interval": "12",
    }
    return Response(content=encoded, media_type="text/plain", headers=headers)



