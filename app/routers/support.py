from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, ConfigDict
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.models import Ticket, User, AdminAuditLog
from app.routers.admin import _require_admin

router = APIRouter(prefix="/support")
Status = Literal["new", "working", "resolved"]


class Report(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    user_id: str
    source: Literal["web", "telegram"]
    message: str = Field(min_length=1, max_length=3000, pattern=r"^[^\x00]+$")


@router.post("", status_code=201)
async def create(payload: Report, db: AsyncSession = Depends(get_db)):
    if not await db.get(User, payload.user_id):
        raise HTTPException(404, "Нет пользователя")
    ticket = Ticket(**payload.model_dump())
    db.add(ticket)
    await db.commit()
    return {"id": ticket.id}


@router.get("")
async def tickets(user_id: str, admin: bool = False, page: int = Query(1, ge=1, le=1000000),
                  db: AsyncSession = Depends(get_db)):
    stmt = select(Ticket.id, Ticket.created_at, Ticket.source, Ticket.message, Ticket.status)
    if admin:
        await _require_admin(user_id, db)
        stmt = stmt.add_columns(User.telegram_id, Ticket.user_id).join(User, User.id == Ticket.user_id)
    else:
        stmt = stmt.where(Ticket.user_id == user_id)
    rows = await db.execute(stmt.order_by(Ticket.id.desc()).offset((page-1)*20).limit(21))
    return [dict(row) for row in rows.mappings()]


@router.post("/{number}")
async def change(number: int, admin_user_id: str, status: Status, db: AsyncSession = Depends(get_db)):
    await _require_admin(admin_user_id, db)
    ticket = await db.get(Ticket, number)
    if not ticket:
        raise HTTPException(404, "Нет обращения")
    ticket.status = status
    db.add(AdminAuditLog(admin_user_id=admin_user_id, target_user_id=ticket.user_id,
                         action=f"ticket:{number}:{status}"))
    await db.commit()
    return {"ok": True}
