from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse

from app.config import settings
from app.subscription_view import subscription_state
from web.api_client import CoreAPIError, core_api
from web.deps import get_logged_in_user
from web.templating import templates

router = APIRouter()


@router.get("/dashboard")
async def dashboard(request: Request):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)

    terms = await core_api.terms_status(user["id"])
    if terms["needs_acceptance"]:
        docs = await core_api.get_current_legal_docs()
        return templates.TemplateResponse(
            "terms_gate.html",
            {"request": request, "user": user, "docs": docs, "current_version": terms["current_version"]},
        )

    profile = await core_api.shared(user['id'])
    billing = await core_api.get_billing_account(user['id'])
    notifications = await core_api.list_notifications(user["id"])

    return templates.TemplateResponse(
        "dashboard.html",
        {
            "request": request,
            "user": user,
            "profile": profile,
            "billing": billing,
            "state_label": subscription_state(billing)[0],
            "history": await core_api.history(user['id']),
            "notifications": notifications,
            "error": request.query_params.get("error"),
        },
    )


@router.post("/dashboard/accept-terms")
async def accept_terms(request: Request, version: int = Form(...)):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)
    await core_api.accept_terms(user["id"], version)
    return RedirectResponse("/dashboard", status_code=302)


@router.post('/dashboard/plan')
async def change_plan(request: Request, limit: int = Form(...,ge=1,le=20)):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse('/login',303)
    try:
        await core_api.set_plan(user['id'], limit)
    except CoreAPIError:
        return RedirectResponse('/dashboard?error=Server+unavailable',303)
    return RedirectResponse('/dashboard',303)


@router.post('/dashboard/unlink/{key}')
async def unlink(request: Request, key: str):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse('/login',303)
    await core_api.unlink(user['id'],key)
    return RedirectResponse('/dashboard',303)


@router.post('/dashboard/reset-profile')
async def reset_profile(request: Request):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse('/login',303)
    await core_api.reset_profile(user['id'])
    return RedirectResponse('/dashboard',303)


@router.post('/dashboard/read/{notice}')
async def mark_read(request: Request, notice: str):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse('/login', 303)
    await core_api.read_notice(user['id'], notice)
    return RedirectResponse('/dashboard', 303)


@router.post('/dashboard/renew')
async def renew(request: Request):
    user = await get_logged_in_user(request)
    if not user:
        return RedirectResponse('/login', 303)
    try:
        await core_api.renew(user['id'])
    except CoreAPIError:
        return RedirectResponse('/dashboard?error=Продление+не+выполнено.+Проверь+баланс+и+заказы.', 303)
    return RedirectResponse('/dashboard', 303)


@router.post("/dashboard/pay")
async def pay(request: Request):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)

    try:
        order = await core_api.create_order(
            user["id"],
            success_redirect_url=f"{settings.site_base_url}/dashboard?paid=1",
            fail_redirect_url=f"{settings.site_base_url}/dashboard?paid=0",
        )
    except CoreAPIError as e:
        return RedirectResponse(f"/dashboard?error={e.detail}", status_code=302)

    return RedirectResponse(order["payment_url"], status_code=302)


@router.post("/dashboard/balance")
async def top_up(
    request: Request,
    amount: int = Form(..., ge=50, le=100000),
):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)
    try:
        order = await core_api.create_top_up(
            user["id"],
            amount,
            success_redirect_url=f"{settings.site_base_url}/dashboard?top_up=1",
            fail_redirect_url=f"{settings.site_base_url}/dashboard?top_up=0",
        )
    except CoreAPIError as exc:
        return RedirectResponse(f"/dashboard?error={exc.detail}", status_code=302)
    return RedirectResponse(order["payment_url"], status_code=302)


@router.post("/dashboard/auto-renew")
async def update_auto_renew(request: Request, enabled: str = Form("0")):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)
    try:
        await core_api.update_auto_renew(user["id"], enabled == "1")
    except CoreAPIError as exc:
        return RedirectResponse(f"/dashboard?error={exc.detail}", status_code=302)
    return RedirectResponse("/dashboard", status_code=302)


@router.post("/dashboard/referral")
async def apply_referral(request: Request, code: str = Form(...)):
    user = await get_logged_in_user(request)
    if user is None:
        return RedirectResponse("/login", status_code=302)
    try:
        await core_api.apply_referral(user["id"], code.strip())
    except CoreAPIError as exc:
        return RedirectResponse(f"/dashboard?error={exc.detail}", status_code=302)
    return RedirectResponse("/dashboard", status_code=302)
