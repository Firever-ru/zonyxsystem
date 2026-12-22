"""
Тонкая обёртка над Core API для сайта — та же роль, что у bot/api_client.py.
Сайт не содержит бизнес-логики: только рендерит то, что вернул Core API,
и форвардит туда действия пользователя.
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
            "user_id": user_id, "message": message, "source": "web"}))

    async def tickets(self, user_id, admin, page):
        return await self._handle(await self._http.get("/support", params={
            "user_id": user_id, "admin": admin, "page": page}))

    async def history(self, user_id):
        return await self._handle(await self._http.get(f'/billing/user/{user_id}/history'))

    async def renew(self, user_id):
        return await self._handle(await self._http.post('/billing/renew', json={'user_id': user_id, 'auto_renew': False}))

    async def read_notice(self, user_id, notice):
        return await self._handle(await self._http.post(f'/billing/notifications/{notice}/read', params={'user_id': user_id}))

    async def change_ticket(self, admin_id, number, status):
        return await self._handle(await self._http.post(f"/support/{number}", params={
            "admin_user_id": admin_id, "status": status}))

    async def close(self) -> None:
        await self._http.aclose()

    async def _handle(self, resp: httpx.Response):
        if resp.status_code >= 400:
            try:
                detail = resp.json().get("detail", resp.text)
            except ValueError:
                detail = resp.text
            raise CoreAPIError(resp.status_code, detail)
        if resp.headers.get("content-type", "").startswith("text/plain"):
            return resp.text
        return resp.json()

    # ---------------------------------------------------------------- auth
    async def create_login_token(self) -> str:
        resp = await self._http.post("/auth/login-tokens")
        return (await self._handle(resp))["token"]

    async def login_token_status(self, token: str) -> dict:
        resp = await self._http.get(f"/auth/login-tokens/{token}")
        return await self._handle(resp)

    async def get_user(self, user_id: str) -> dict:
        resp = await self._http.get(f"/users/{user_id}")
        return await self._handle(resp)

    async def terms_status(self, user_id: str) -> dict:
        resp = await self._http.get(f"/users/{user_id}/terms-status")
        return await self._handle(resp)

    async def accept_terms(self, user_id: str, version: int) -> dict:
        resp = await self._http.post("/users/accept-terms", json={"user_id": user_id, "version": version})
        return await self._handle(resp)

    # ------------------------------------------------------------- devices
    async def shared(self, uid):
        return await self._handle(await self._http.get(f'/shared/{uid}'))

    async def set_plan(self, uid, limit):
        resp = await self._http.post(f'/shared/{uid}/plan', json={'limit':limit}, timeout=110)
        return await self._handle(resp)

    async def unlink(self, uid, key):
        return await self._handle(await self._http.post(f'/shared/{uid}/remove/{key}'))

    async def reset_profile(self, uid):
        return await self._handle(await self._http.post(f'/shared/{uid}/reset'))

    async def get_device_subscription(self, token, hwid, model='Happ'):
        resp = await self._http.post('/shared/import', json={'token':token,'hwid':hwid,'model':model}, timeout=110)
        body = await self._handle(resp)
        return body, {k:v for k,v in resp.headers.items() if k.lower() in
                      ('profile-title','profile-update-interval','subscription-userinfo')}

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

    async def apply_referral(self, user_id: str, code: str) -> dict:
        resp = await self._http.post(f"/users/{user_id}/referral", json={"code": code})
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

    async def record_manual_payment(self, admin_user_id: str, user_id: str, amount: int,
                                    note: str, operation_id: str) -> dict:
        resp = await self._http.post(
            f"/admin/users/{user_id}/manual-payment",
            json={"admin_user_id": admin_user_id, "amount": amount,
                  "note": note, "operation_id": operation_id},
        )
        return await self._handle(resp)

    # ---------------------------------------------------------------- legal
    async def get_current_legal_docs(self) -> list[dict]:
        resp = await self._http.get("/legal/current")
        return await self._handle(resp)

    async def publish_legal_doc(self, admin_user_id: str, doc_type: str, content_markdown: str) -> dict:
        resp = await self._http.post(
            "/legal", json={"admin_user_id": admin_user_id, "type": doc_type, "content_markdown": content_markdown}
        )
        return await self._handle(resp)

    # ----------------------------------------------------------------- news
    async def list_news(self) -> list[dict]:
        resp = await self._http.get("/news")
        return await self._handle(resp)

    async def get_news(self, news_id: str) -> dict:
        resp = await self._http.get(f"/news/{news_id}")
        return await self._handle(resp)

    async def create_news(self, admin_user_id: str, title: str, content_markdown: str, is_published: bool) -> dict:
        resp = await self._http.post(
            "/news",
            json={
                "admin_user_id": admin_user_id,
                "title": title,
                "content_markdown": content_markdown,
                "is_published": is_published,
            },
        )
        return await self._handle(resp)

    async def delete_news(self, news_id: str, admin_user_id: str) -> None:
        resp = await self._http.delete(f"/news/{news_id}", params={"admin_user_id": admin_user_id})
        await self._handle(resp)

    # ---------------------------------------------------------------- admin
    async def get_admin_stats(self, admin_user_id: str) -> dict:
        resp = await self._http.get("/admin/stats", params={"admin_user_id": admin_user_id})
        return await self._handle(resp)

    async def list_admin_users(self, admin_user_id: str, search: str | None = None) -> list[dict]:
        params = {"admin_user_id": admin_user_id}
        if search:
            params["search"] = search
        resp = await self._http.get("/admin/users", params=params)
        return await self._handle(resp)

    async def toggle_user_access(self, admin_user_id: str, target_user_id: str, enable: bool) -> None:
        resp = await self._http.post(
            f"/admin/users/{target_user_id}/toggle-access",
            json={"admin_user_id": admin_user_id, "enable": enable},
        )
        await self._handle(resp)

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
