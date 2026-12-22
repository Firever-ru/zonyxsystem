from contextlib import asynccontextmanager
import hmac

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.database import init_db
from app.routers import admin, auth, billing, devices, legal, news, orders, users, webhooks


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="zonyxvpn Core API", lifespan=lifespan)


@app.middleware("http")
async def require_service_auth(request: Request, call_next):
    # Core API is an internal service used by the website and Telegram bot.
    # Payment callbacks have their own HMAC verification.
    if request.url.path not in {"/health", "/webhooks/rollypay"}:
        expected = settings.core_api_service_key
        supplied = request.headers.get("X-Service-Key", "")
        if not expected or not supplied or not hmac.compare_digest(supplied, expected):
            return JSONResponse({"detail": "Unauthorized"}, status_code=401)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Cache-Control"] = "no-store"
    return response

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_allowed_origins.split(",") if origin.strip()],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

from app.routers import support
app.include_router(support.router)
app.include_router(users.router)
app.include_router(auth.router)
from app.routers import shared
app.include_router(shared.router)
app.include_router(devices.router)
app.include_router(billing.router)
app.include_router(orders.router)
app.include_router(webhooks.router)
app.include_router(legal.router)
app.include_router(news.router)
app.include_router(admin.router)


@app.get("/health")
async def health():
    return {"status": "ok"}
