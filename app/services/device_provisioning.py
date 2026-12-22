"""Reconcile desired access with the last confirmed state on each node."""
import json
import logging
import httpx
from sqlalchemy import select
from app.models import DeviceServerAccess, DeviceStatus, Server, BillingStatus, BillingAccount, Device
from app.services.xui_client import XUIClient, XUIError, to_expiry_ms


async def account(db, user_id):
    return await db.scalar(select(BillingAccount).where(BillingAccount.user_id == user_id)
                           .with_for_update().execution_options(populate_existing=True))


async def sync_device(db, device, until=None):
    rows = await db.scalars(select(DeviceServerAccess).where(DeviceServerAccess.device_id == device.id))
    accesses = {a.server_id: a for a in rows}
    expiry = to_expiry_ms(until) if until else None
    working = 0
    for server in await db.scalars(select(Server).order_by(Server.id)):
        access = accesses.get(server.id)
        enabled = bool(expiry and server.is_active and not device.deleting)
        if not enabled and not access:
            continue
        client = None
        try:
            if access and not device.deleting:
                raw = json.loads(access.xui_raw_client)
                if enabled and raw.get('expiryTime') == expiry and raw.get('enable') is True:
                    access.status = DeviceStatus.ACTIVE
                    working += 1
                    continue
                if not enabled and raw.get('enable') is False:
                    access.status = DeviceStatus.BLOCKED
                    continue
            client = XUIClient(server.api_base_url, server.username, server.password_encrypted, server.inbound_id)
            if device.deleting:
                await client.delete_client(access.xui_client_email)
                await db.delete(access)
                accesses.pop(server.id)
                continue
            if not access:
                result = await client.create_client(label=device.label, expiry_time_ms=expiry,
                                                    display_name=server.name)
                access = DeviceServerAccess(device_id=device.id, server_id=server.id,
                    xui_client_uuid=result.client_uuid, xui_client_email=result.email,
                    vpn_link=result.vpn_link, xui_raw_client=json.dumps(dict(result.raw_client, enable=True, expiryTime=expiry)))
                db.add(access)
            else:
                raw['enable'] = enabled
                if enabled:
                    raw['expiryTime'] = expiry
                await client.update_client(raw)
                access.xui_raw_client = json.dumps(raw)
            access.status = DeviceStatus.ACTIVE if enabled else DeviceStatus.BLOCKED
            working += int(enabled)
        except (XUIError, httpx.HTTPError, ValueError, KeyError, TypeError, IndexError):
            logging.warning('Node sync pending: %s', server.id)
        finally:
            if client:
                await client.close()
    if device.deleting and not accesses:
        await db.delete(device)
    elif not until and device.status != DeviceStatus.EXPIRED:
        device.status = DeviceStatus.BLOCKED
    elif working:
        device.status = DeviceStatus.ACTIVE
    return working


async def reconcile(db, billing, now):
    until = billing.next_billing_date
    if billing.limit_blocked or billing.admin_blocked or billing.status != BillingStatus.ACTIVE or not until or until <= now:
        until = None
    devices = await db.scalars(select(Device).where(Device.user_id == billing.user_id))
    for device in devices:
        await sync_device(db, device, until)
