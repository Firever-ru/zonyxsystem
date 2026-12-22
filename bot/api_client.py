"""
Тонкая обёртка над Core API для бота. Вся бизнес-логика (тарифы, работа
с 3x-ui, оплата) живёт в Core API — бот только вызывает эндпоинты и
показывает результат пользователю.
"""

import httpx

from app.config import settings


class CoreAPIError(Exception):
    def __init__(self, status_code: int, detail: str):
        self.status_code = status_code
        self.detail = detail
        super().__init__(f"[{status_code}] {detail}")


class CoreAPIClient:
    def __init__(self):
        self._http = httpx.AsyncClient(
            base_url=settings.core_api_base_url,
            timeout=20.0,
            headers={"X-Service-Key": settings.core_api_service_key},
        )

    async def report(self, user_id, message):
        return await self._handle(await self._http.post("/support", json={
            "user_id": user_id, "message": message, "source": "telegram"}))

    async def close(self) -> None:
        await self._http.aclose()

    async def renew(self, user_id):
        return await self._handle(await self._http.post('/billing/renew', json={'user_id': user_id, 'auto_renew': False}))

    async def _handle(self, resp: httpx.Response) -> dict:
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise CoreAPIError(resp.status_code, detail)
        return resp.json()

    # ---------------------------------------------------------------- users
    async def get_or_create_user(self, telegram_id: int) -> dict:
        resp = await self._http.post("/users", json={"telegram_id": telegram_id})
        return await self._handle(resp)

    async def claim_login_token(self, token: str, telegram_id: int) -> dict:
        resp = await self._http.post(f"/auth/login-tokens/{token}/claim", json={"telegram_id": telegram_id})
        return await self._handle(resp)

    async def terms_status(self, user_id: str) -> dict:
        resp = await self._http.get(f"/users/{user_id}/terms-status")
        return await self._handle(resp)

    async def apply_referral(self, user_id: str, code: str) -> dict:
        resp = await self._http.post(f"/users/{user_id}/referral", json={"code": code})
        return await self._handle(resp)

    async def accept_terms(self, user_id: str, version: int) -> dict:
        resp = await self._http.post("/users/accept-terms", json={"user_id": user_id, "version": version})
        return await self._handle(resp)

    # ------------------------------------------------------------- devices
    async def shared(self, uid):
        return await self._handle(await self._http.get(f'/shared/{uid}'))

    # ------------------------------------------------------------- billing
    async def get_billing_account(self, user_id: str) -> dict:
        resp = await self._http.get(f"/billing/user/{user_id}")
        return await self._handle(resp)

    async def create_top_up(
        self, user_id: str, amount: int, success_redirect_url: str, fail_redirect_url: str
    ) -> dict:
        resp = await self._http.post(
            "/billing/top-up",
            json={
                "user_id": user_id,
                "amount": amount,
                "success_redirect_url": success_redirect_url,
                "fail_redirect_url": fail_redirect_url,
            },
        )
        return await self._handle(resp)

    async def update_auto_renew(self, user_id: str, enabled: bool) -> dict:
        resp = await self._http.post(
            "/billing/settings", json={"user_id": user_id, "auto_renew": enabled}
        )
        return await self._handle(resp)

    async def list_notifications(self, user_id: str) -> list[dict]:
        resp = await self._http.get(f"/billing/user/{user_id}/notifications")
        return await self._handle(resp)

    # -------------------------------------------------------------- orders
    async def create_order(self, user_id: str, success_redirect_url: str, fail_redirect_url: str) -> dict:
        resp = await self._http.post(
            "/orders",
            json={
                "user_id": user_id,
                "success_redirect_url": success_redirect_url,
                "fail_redirect_url": fail_redirect_url,
            },
        )
        return await self._handle(resp)

    # ---------------------------------------------------------------- legal
    async def get_current_legal_docs(self) -> list[dict]:
        resp = await self._http.get("/legal/current")
        return await self._handle(resp)

    # ---------------------------------------------------------------- admin
    async def get_broadcast_targets(self, admin_user_id: str) -> list[int]:
        resp = await self._http.get("/admin/broadcast-targets", params={"admin_user_id": admin_user_id})
        data = await self._handle(resp)
        return data["telegram_ids"]

    async def log_broadcast(self, admin_user_id: str, text: str, sent_count: int, failed_count: int) -> None:
        resp = await self._http.post(
            "/admin/broadcast-log",
            json={
                "admin_user_id": admin_user_id,
                "text": text,
                "sent_count": sent_count,
                "failed_count": failed_count,
            },
        )
        await self._handle(resp)


core_api = CoreAPIClient()
