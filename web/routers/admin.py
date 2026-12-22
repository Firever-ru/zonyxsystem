from fastapi import APIRouter, Form, Request
from fastapi.responses import RedirectResponse
from uuid import uuid4

from web.api_client import CoreAPIError, core_api
from web.deps import get_logged_in_user
from web.telegram_sender import send_broadcast
from web.templating import templates

router = APIRouter()


async def _require_admin(request: Request):
    """Возвращает (user, None) либо (None, redirect) — роут сам решает, что делать."""
    user = await get_logged_in_user(request)
    if user is None:
        return None, RedirectResponse("/login", status_code=302)
    if not user.get("is_admin"):
        return None, RedirectResponse("/dashboard", status_code=302)
    return user, None


@router.get("/admin")
async def admin_home(request: Request):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    stats = await core_api.get_admin_stats(user["id"])
    return templates.TemplateResponse("admin/stats.html", {"request": request, "user": user, "stats": stats})


@router.get("/admin/users")
async def admin_users(request: Request, search: str | None = None):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    users = await core_api.list_admin_users(user["id"], search=search)
    return templates.TemplateResponse(
        "admin/users.html", {"request": request, "user": user, "users": users,
                              "search": search or "", "operation_ids": {u['id']: uuid4().hex for u in users}}
    )


@router.post("/admin/users/{target_user_id}/manual-payment")
async def admin_manual_payment(request: Request, target_user_id: str,
                               amount: int = Form(..., ge=1, le=100000),
                               note: str = Form(..., min_length=3, max_length=300),
                               operation_id: str = Form(..., min_length=32, max_length=32)):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect
    try:
        await core_api.record_manual_payment(user['id'], target_user_id, amount,
                                             note.strip(), operation_id)
    except CoreAPIError:
        return RedirectResponse('/admin/users?error=Не+удалось+зачислить+оплату', 303)
    return RedirectResponse('/admin/users?credited=1', 303)


@router.post("/admin/users/{target_user_id}/toggle-access")
async def admin_toggle_access(request: Request, target_user_id: str, enable: str = Form(...)):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    await core_api.toggle_user_access(user["id"], target_user_id, enable=(enable == "1"))
    return RedirectResponse("/admin/users", status_code=302)


@router.get("/admin/news")
async def admin_news(request: Request):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    news = await core_api.list_news()
    return templates.TemplateResponse("admin/news.html", {"request": request, "user": user, "news": news})


@router.post("/admin/news")
async def admin_create_news(
    request: Request, title: str = Form(...), content_markdown: str = Form(...), is_published: str = Form("1")
):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    await core_api.create_news(user["id"], title.strip(), content_markdown, is_published == "1")
    return RedirectResponse("/admin/news", status_code=302)


@router.post("/admin/news/{news_id}/delete")
async def admin_delete_news(request: Request, news_id: str):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    await core_api.delete_news(news_id, user["id"])
    return RedirectResponse("/admin/news", status_code=302)


@router.get("/admin/legal")
async def admin_legal_page(request: Request):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    docs = await core_api.get_current_legal_docs()
    privacy = next((d for d in docs if d["type"] == "privacy_policy"), None)
    terms = next((d for d in docs if d["type"] == "terms_of_service"), None)
    return templates.TemplateResponse(
        "admin/legal.html", {"request": request, "user": user, "privacy": privacy, "terms": terms}
    )


@router.post("/admin/legal")
async def admin_publish_legal(request: Request, doc_type: str = Form(...), content_markdown: str = Form(...)):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    await core_api.publish_legal_doc(user["id"], doc_type, content_markdown)
    return RedirectResponse("/admin/legal", status_code=302)


@router.get("/admin/broadcast")
async def admin_broadcast_page(request: Request):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    return templates.TemplateResponse("admin/broadcast.html", {"request": request, "user": user, "result": None})


@router.post("/admin/broadcast")
async def admin_send_broadcast(request: Request, text: str = Form(...)):
    user, redirect = await _require_admin(request)
    if redirect:
        return redirect

    targets = await core_api.get_broadcast_targets(user["id"])
    sent, failed = await send_broadcast(targets, text)
    await core_api.log_broadcast(user["id"], text, sent, failed)

    return templates.TemplateResponse(
        "admin/broadcast.html",
        {"request": request, "user": user, "result": {"sent": sent, "failed": failed, "total": len(targets)}},
    )
