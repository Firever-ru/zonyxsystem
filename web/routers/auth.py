from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, RedirectResponse

from app.config import settings
from web.api_client import CoreAPIError, core_api
from web.templating import templates

router = APIRouter()


@router.get("/login")
async def login_page(request: Request):
    """Создаём одноразовый токен и показываем кнопку «Открыть бота» (deep link)."""
    if request.session.get("user_id"):
        return RedirectResponse("/dashboard", status_code=302)
    error = request.query_params.get("error")
    token = None
    try:
        token = await core_api.create_login_token()
        request.session['pending_login'] = token
    except CoreAPIError as e:
        error = e.detail
    return templates.TemplateResponse(
        "login.html",
        {
            "request": request,
            "error": error,
            "token": token,
            "deep_link": f"https://t.me/{settings.telegram_bot_username}?start=login_{token}" if token else None,
        },
    )


@router.get("/login/poll/{token}")
async def login_poll(request: Request, token: str):
    if request.session.get('pending_login') != token:
        return JSONResponse({'status': 'expired'})
    try:
        st = await core_api.login_token_status(token)
    except CoreAPIError:
        return JSONResponse({"status": "expired"})
    if st["status"] == "claimed":
        request.session.clear()
        request.session["user_id"] = st["user_id"]
        return JSONResponse({"status": "claimed", "redirect": "/dashboard"})
    return JSONResponse({"status": st["status"]})


@router.get("/logout")
async def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=302)
