from fastapi import APIRouter, Form, Request, Query, HTTPException
from fastapi.responses import RedirectResponse

from web.api_client import core_api
from web.deps import get_logged_in_user
from web.routers.admin import _require_admin
from web.templating import templates

router = APIRouter()


@router.get("/support")
@router.get("/admin/support")
async def inbox(request: Request, page: int = Query(1, ge=1, le=1000000)):
    admin = request.url.path.rstrip("/").endswith("/admin/support")
    if admin:
        user, redirect = await _require_admin(request)
        if redirect:
            return redirect
    else:
        user = await get_logged_in_user(request)
        if not user:
            return RedirectResponse("/login", 303)
    rows = await core_api.tickets(user["id"], admin, page)
    return templates.TemplateResponse(request, "support.html", dict( user=user, admin=admin,
        rows=rows[:20], more=len(rows)>20, page=page,
        statuses={"new":"Новое", "working":"В работе", "resolved":"Решено"}))


@router.post("/support")
async def report(request: Request, message: str = Form(..., max_length=3000)):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse("/login", 303)
    if not message.strip() or chr(0) in message:
        raise HTTPException(422, "Опиши проблему текстом")
    await core_api.report(user["id"], message.strip())
    return RedirectResponse("/support", 303)


@router.post("/admin/support/{number}")
async def change(request: Request, number: int, status: str = Form(...), page: int = Form(1)):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect
    await core_api.change_ticket(user["id"], number, status)
    return RedirectResponse(f"/admin/support?page={page}", 303)
