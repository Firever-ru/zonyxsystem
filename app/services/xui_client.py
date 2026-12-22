"""
Обёртка над (неофициальным) REST API панели 3x-ui — под конкретную,
переписанную на React/AntD версию 3x-ui (видно по бандлам login-*.js,
vendor-antd-*.js в HTML логина). У классической 3x-ui другие пути (например
/panel/api/inbounds/addClient) — если у тебя старая версия, это не подойдёт.

Всё ниже сверено реальными вызовами против рабочей панели (см.
scripts/test_xui_connection.py и историю переписки, где эндпоинты
подтверждались через DevTools → Copy as cURL):

- GET  "panel/api/inbounds/get/{id}"        — конфиг инбаунда
- POST "panel/api/clients/add"              — тело {"client": {...}, "inboundIds": [id]}
- POST "panel/api/clients/update/{email}"   — тело ПЛОСКИЙ объект клиента (без обёртки),
                                                идентификатор в URL — EMAIL, не uuid!
- POST "panel/api/clients/del/{email}"      — тело пустое, идентификатор — EMAIL, не uuid!

Важно: раз update требует прислать ВСЕ поля клиента (subId/password/auth/flow/
security/group/comment), а не только то, что меняется, мы не полагаемся на
get_inbound для их восстановления (неизвестно, отдаёт ли он их в удобном виде) —
вместо этого create_client возвращает полный dict клиента, и вызывающий код
обязан сохранить его (например в БД, отдельным полем), чтобы потом передать
обратно в update_client_expiry/set_client_enabled.

Логика авторизации:
1. GET на базовый путь панели — сервер отдаёт HTML страницы логина, ставит
   сессионную cookie и вшивает csrf-токен прямо в HTML.
2. Достаём токен из HTML, POST /login с cookie + токеном в заголовке
   x-csrf-token + X-Requested-With: XMLHttpRequest + полем twoFactorCode.
3. Дальше все POST-запросы идут с той же cookie-сессией и тем же csrf-токеном.
"""

from __future__ import annotations

import json
import re
import secrets
import string
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from urllib.parse import quote

import httpx


def _random_token(length: int = 16) -> str:
    """Панель генерирует такие строки для subId/password/auth полей клиента."""
    alphabet = string.ascii_lowercase + string.digits
    return "".join(secrets.choice(alphabet) for _ in range(length))


class XUIError(Exception):
    """Любая ошибка при общении с панелью 3x-ui."""


@dataclass
class NewClientResult:
    client_uuid: str
    email: str  # используется как идентификатор клиента в URL update/del (НЕ uuid!)
    vpn_link: str
    raw_client: dict = field(default_factory=dict)  # сохранить как есть — понадобится для update


# Возможные места, где 3x-ui прячет csrf-токен внутри HTML страницы логина.
_CSRF_PATTERNS = [
    r'name="csrf-token"\s+content="([^"]+)"',
    r'csrfToken["\']?\s*[:=]\s*["\']([^"\']+)["\']',
    r'window\.csrfToken\s*=\s*["\']([^"\']+)["\']',
    r'"csrfToken":"([^"]+)"',
]


def _extract_csrf_token(html: str) -> str | None:
    for pattern in _CSRF_PATTERNS:
        match = re.search(pattern, html)
        if match:
            return match.group(1)
    return None


class XUIClient:
    def __init__(self, base_url: str, username: str, password: str, inbound_id: int):
        # ВАЖНО: у 3x-ui часто включён кастомный "secure path" (например
        # https://host:port/СЛУЧАЙНАЯ_СТРОКА/) — это часть base_url, а не
        # что-то отдельное. Чтобы httpx не затирал этот префикс при подстановке
        # относительных путей, base_url должен заканчиваться на "/", а все
        # внутренние пути — быть БЕЗ ведущего слэша (см. методы ниже).
        self.base_url = base_url.rstrip("/") + "/"
        self.username = username
        self.password = password
        self.inbound_id = inbound_id
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
            "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Accept": "application/json, text/plain, */*",
            "Origin": self.base_url.split("/", 3)[0] + "//" + self.base_url.split("/", 3)[2],
            "Referer": self.base_url,
            "X-Requested-With": "XMLHttpRequest",
        }
        self._http = httpx.AsyncClient(base_url=self.base_url, timeout=20.0, verify=True, headers=headers)
        self._logged_in = False
        self._csrf_token: str | None = None

    async def close(self) -> None:
        await self._http.aclose()

    # ---------------------------------------------------------------- auth
    async def login(self) -> None:
        # Шаг 1: GET страницы логина — получаем сессионную cookie и csrf-токен из HTML
        page_resp = await self._http.get("")
        csrf_token = _extract_csrf_token(page_resp.text)
        if not csrf_token:
            raise XUIError(
                "Не удалось извлечь csrf-токен из страницы логина 3x-ui. "
                "Возможно, панель поменяла разметку — свериться через DevTools."
            )
        self._csrf_token = csrf_token

        # Шаг 2: POST логина с токеном
        resp = await self._http.post(
            "login",
            data={"username": self.username, "password": self.password, "twoFactorCode": ""},
            headers={
                "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
                "x-csrf-token": csrf_token,
            },
        )
        if resp.status_code != 200:
            raise XUIError(f"Логин в 3x-ui вернул статус {resp.status_code}: {resp.text[:300]}")

        data = resp.json()
        if not data.get("success"):
            raise XUIError(f"Не удалось залогиниться в 3x-ui: {data}")
        self._logged_in = True

    async def _ensure_login(self) -> None:
        if not self._logged_in:
            await self.login()

    async def _request(self, method: str, path: str, **kwargs) -> dict:
        await self._ensure_login()

        # csrf-токен нужен на всех state-changing запросах (POST), не только на логине
        if method.upper() == "POST" and self._csrf_token:
            kwargs.setdefault("headers", {})
            kwargs["headers"] = {**kwargs["headers"], "x-csrf-token": self._csrf_token}

        resp = await self._http.request(method, path, **kwargs)

        # Если сессия протухла — панель обычно отдаёт success=False или редирект на /login
        if resp.status_code in (401, 403):
            self._logged_in = False
            await self.login()
            if method.upper() == "POST" and self._csrf_token:
                kwargs["headers"] = {**kwargs.get("headers", {}), "x-csrf-token": self._csrf_token}
            resp = await self._http.request(method, path, **kwargs)

        try:
            data = resp.json()
        except ValueError as exc:
            raise XUIError(f"Панель вернула не-JSON ответ ({resp.status_code}): {resp.text[:300]}") from exc

        if not resp.is_success or not data.get("success", False):
            raise XUIError(f"3x-ui вернул ошибку на {path}: {data}")

        return data

    # ------------------------------------------------------------ inbound
    async def get_inbound(self) -> dict:
        """Возвращает полную конфигурацию inbound-а (нужна для сборки ссылки-конфига)."""
        data = await self._request("GET", f"panel/api/inbounds/get/{self.inbound_id}")
        return data["obj"]

    # ------------------------------------------------------------ clients
    async def create_client(
        self,
        label: str,
        expiry_time_ms: int,
        traffic_limit_bytes: int = 0,
        display_name: str | None = None,
    ) -> NewClientResult:
        """
        Создаёт нового клиента.

        Подтверждено реальным вызовом (см. scripts/test_xui_connection.py):
        POST panel/api/clients/add, тело — {"client": {...}, "inboundIds": [id]}.
        Поля password/auth/subId панель генерирует сама как случайные строки —
        для VLESS они не используются по прямому назначению (это универсальная
        форма клиента на все протоколы), но панель их всё равно ожидает в запросе.

        expiry_time_ms — unix timestamp в миллисекундах, когда доступ истекает.
        traffic_limit_bytes — лимit трафика в байтах, 0 = без лимита.
        display_name — что покажется пользователю в списке серверов внутри
        VPN-приложения (фрагмент ссылки после #), например "iPhone (Германия)".
        Если не задано — используется email (менее читаемо, но работает).
        """
        client_uuid = str(uuid.uuid4())
        client_email = client_uuid.replace('-', '')
        sub_id = _random_token(16)

        client = {
            "email": client_email,
            "subId": sub_id,
            "id": client_uuid,
            "password": _random_token(16),
            "auth": _random_token(16),
            "flow": "xtls-rprx-vision",
            "security": "auto",
            "totalGB": traffic_limit_bytes,
            "expiryTime": expiry_time_ms,
            "reset": 0,
            "limitIp": 0,
            "tgId": 0,
            "group": "",
            "comment": "",
            "enable": True,
        }
        payload = {"client": client, "inboundIds": [self.inbound_id]}

        vpn_link = await self._build_client_link(client_uuid, display_name or client_email)
        await self._request("POST", "panel/api/clients/add", json=payload)
        return NewClientResult(client_uuid=client_uuid, email=client_email, vpn_link=vpn_link, raw_client=client)

    async def update_client(self, raw_client: dict) -> None:
        """
        Универсальный метод обновления клиента: принимает ПОЛНЫЙ dict клиента
        (тот самый, что вернул create_client в .raw_client, с изменёнными
        нужными полями — expiryTime и/или enable) и отправляет его как есть.

        Подтверждено реальным вызовом: POST panel/api/clients/update/{email},
        тело — плоский объект клиента (email в URL — это ТЕКУЩИЙ email клиента).
        """
        email = raw_client["email"]
        await self._request("POST", f"panel/api/clients/update/{email}", json=raw_client)

    async def update_client_expiry(self, raw_client: dict, new_expiry_time_ms: int) -> dict:
        """Продлевает (или досрочно завершает) доступ клиента. Возвращает обновлённый raw_client."""
        updated = dict(raw_client)
        updated["expiryTime"] = new_expiry_time_ms
        await self.update_client(updated)
        return updated

    async def set_client_enabled(self, raw_client: dict, enabled: bool) -> dict:
        """Включает/выключает клиента (используем для блокировки при просрочке оплаты)."""
        updated = dict(raw_client)
        updated["enable"] = enabled
        await self.update_client(updated)
        return updated

    async def delete_client(self, email: str) -> None:
        """
        Подтверждено реальным вызовом: POST panel/api/clients/del/{email}, тело пустое.
        ВАЖНО: идентификатор в URL — email клиента, не uuid.
        """
        await self._request("POST", f"panel/api/clients/del/{email}")

    async def get_client_traffic(self, client_email: str) -> dict:
        """Расход трафика конкретного клиента по email."""
        data = await self._request("GET", f"panel/api/inbounds/getClientTraffics/{client_email}")
        return data["obj"]

    # ------------------------------------------------------------ helpers
    async def _build_client_link(self, client_uuid: str, display_label: str, flow: str = "xtls-rprx-vision") -> str:
        """
        Собирает готовую ссылку-конфиг (vless://...) из данных inbound-а.

        Подтверждено реальным экспортом ссылок из панели — формат:
        vless://{uuid}@{host}:{port}?type=tcp&encryption=none&security=reality
                &pbk={pbk}&fp={fp}&sni={sni}&sid={sid}&spx=%2F&flow=xtls-rprx-vision

        ВАЖНО: в этой версии API inbound["settings"] и inbound["streamSettings"]
        приходят уже как готовые JSON-объекты (dict), а НЕ как строки — в отличие
        от классической 3x-ui, где их нужно было бы json.loads(...). Если вдруг
        встретишь TypeError на этой строке — значит панель всё-таки отдаёт строку,
        и нужно будет обернуть в json.loads() обратно.

        Панель также добавляет в реальный spiderX случайный суффикс на каждый
        экспорт (например spx=%2F434f6d1abb39751) — судя по всему, это
        косметика самого Reality-протокола (описывает путь для маскировки
        под легитимный сайт) и не проверяется сервером как секрет, поэтому
        здесь используем обычный spiderX из настроек инбаунда (обычно "/"),
        без попытки повторить генерацию случайного суффикса.
        """
        inbound = await self.get_inbound()
        stream_settings = inbound["streamSettings"]
        reality = stream_settings.get("realitySettings", {})
        reality_inner = reality.get("settings", {})
        server_names = reality.get("serverNames", [])
        short_ids = reality.get("shortIds", [""])

        public_key = reality_inner.get("publicKey", "")
        fingerprint = reality_inner.get("fingerprint", "chrome")
        spider_x = reality_inner.get("spiderX", "/")
        sni = server_names[0] if server_names else ""

        host = self.base_url.split("//")[-1].split(":")[0].split("/")[0]
        port = inbound.get("port")

        params = (
            "type=tcp&encryption=none&security=reality"
            f"&pbk={public_key}&fp={fingerprint}&sni={sni}&sid={short_ids[0]}"
            f"&spx={quote(spider_x, safe='')}&flow={flow}"
        )
        link = f"vless://{client_uuid}@{host}:{port}?{params}#{quote(display_label, safe='')}"
        return link


def to_expiry_ms(expiry_dt: datetime) -> int:
    """Утилита: переводит datetime в миллисекунды unix-времени, как ждёт 3x-ui."""
    if expiry_dt.tzinfo is None:
        expiry_dt = expiry_dt.replace(tzinfo=timezone.utc)
    return int(expiry_dt.timestamp() * 1000)
