from fastapi import APIRouter, Request
from fastapi.responses import PlainTextResponse

from web.api_client import CoreAPIError, core_api
from web.deps import get_logged_in_user
from web.templating import templates

router = APIRouter()


@router.get("/")
async def landing(request: Request):
    user = await get_logged_in_user(request)
    news = await core_api.list_news()
    return templates.TemplateResponse("landing.html", {"request": request, "user": user, "news": news[:3]})


@router.get("/news")
async def news_list(request: Request):
    user = await get_logged_in_user(request)
    news = await core_api.list_news()
    return templates.TemplateResponse("news_list.html", {"request": request, "user": user, "news": news})


@router.get("/news/{news_id}")
async def news_detail(request: Request, news_id: str):
    user = await get_logged_in_user(request)
    try:
        item = await core_api.get_news(news_id)
    except CoreAPIError:
        return templates.TemplateResponse("404.html", {"request": request, "user": user}, status_code=404)
    return templates.TemplateResponse("news_detail.html", {"request": request, "user": user, "item": item})


@router.get("/privacy")
async def privacy(request: Request):
    user = await get_logged_in_user(request)
    docs = await core_api.get_current_legal_docs()
    doc = next((d for d in docs if d["type"] == "privacy_policy"), None)
    return templates.TemplateResponse("legal.html", {"request": request, "user": user, "doc": doc, "title": "Политика конфиденциальности"})


@router.get("/terms")
async def terms(request: Request):
    user = await get_logged_in_user(request)
    docs = await core_api.get_current_legal_docs()
    doc = next((d for d in docs if d["type"] == "terms_of_service"), None)
    return templates.TemplateResponse("legal.html", {"request": request, "user": user, "doc": doc, "title": "Пользовательское соглашение"})


@router.get('/sub/{token}')
async def subscription(token: str, request: Request):
    hwid = request.headers.get('x-hwid', '').strip()
    if not hwid or len(hwid)>256:
        return PlainTextResponse('Happ: X-HWID required', status_code=400)
    model = request.headers.get('x-device-model') or request.headers.get('x-device-os') or 'Happ'
    try:
        body, headers = await core_api.get_device_subscription(token, hwid, model[:100])
    except CoreAPIError as exc:
        if exc.status_code == 403:
            return PlainTextResponse('Device removed or device limit exceeded. Check dashboard.', status_code=403)
        if exc.status_code == 503:
            return PlainTextResponse('Retry later', status_code=503)
        return PlainTextResponse('Not found', status_code=404)
    return PlainTextResponse(body, headers=headers)
