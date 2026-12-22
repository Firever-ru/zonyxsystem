from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import settings
from web.routers import admin, auth, dashboard, public

app = FastAPI(title="zonyxvpn Website")

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    session_cookie="vpn_session",
    max_age=60 * 60 * 24 * 7,
    same_site="lax",
    https_only=settings.site_base_url.startswith("https://"),
)


@app.middleware("http")
async def security_headers(request, call_next):
    if request.method not in {'GET', 'HEAD', 'OPTIONS'} and settings.environment.lower() == 'production':
        if request.headers.get('origin') != settings.site_base_url.rstrip('/'):
            from fastapi.responses import Response
            return Response(status_code=403)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if not request.url.path.startswith("/static/"):
        response.headers["Cache-Control"] = "no-store, private"
    if settings.environment.lower() == "production":
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response
app.mount("/static", StaticFiles(directory="web/static"), name="static")

from web.routers import support
app.include_router(support.router)
app.include_router(public.router)
app.include_router(auth.router)
app.include_router(dashboard.router)
app.include_router(admin.router)
