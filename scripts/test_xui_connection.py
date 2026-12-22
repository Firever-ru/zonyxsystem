"""
Автономный скрипт проверки подключения к 3x-ui. Не зависит от остального
проекта — только httpx. Запусти там, откуда есть сетевой доступ к твоей
панели (например прямо на сервере с 3x-ui, по SSH).

Установка (если ещё нет httpx):
    pip install httpx

Запуск:
    python3 test_xui_connection.py

Скрипт:
  1. Логинится.
  2. Забирает конфиг первого инбаунда и печатает его как есть (JSON) —
     это нужно мне, чтобы свериться с реальной структурой settings/
     streamSettings и поправить сборку ссылки под твой протокол.
  3. Создаёт тестового клиента "claude-test-device" на 5 минут.
  4. Печатает результат создания.
  5. Удаляет тестового клиента, чтобы не мусорить в панели.

Пришли мне весь вывод (можно с паролем в base_url всё равно ничего чужого
не улетит, скрипт только печатает в консоль) — я по нему поправлю
xui_client.py под твою реальную структуру ответов.
"""

import asyncio
import json
import re
import time
import uuid

import httpx

BASE_URL = "https://vppnfire.duckdns.org:2053/7KQKQXOzkEAbqXtz9G/"
USERNAME = "oleg"
PASSWORD = "zxcmlenberdon1"
INBOUND_ID = 1


HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
    "Origin": "https://vppnfire.duckdns.org:2053",
    "Referer": BASE_URL,
    "X-Requested-With": "XMLHttpRequest",
}

# Возможные места, где 3x-ui прячет csrf-токен внутри HTML страницы логина —
# судя по перехваченному запросу из браузера, токен нужен в заголовке x-csrf-token.
CSRF_PATTERNS = [
    r'name="csrf-token"\s+content="([^"]+)"',
    r'csrfToken["\']?\s*[:=]\s*["\']([^"\']+)["\']',
    r'window\.csrfToken\s*=\s*["\']([^"\']+)["\']',
    r'"csrfToken":"([^"]+)"',
]


def extract_csrf_token(html: str) -> str | None:
    for pattern in CSRF_PATTERNS:
        match = re.search(pattern, html)
        if match:
            return match.group(1)
    return None


def dump_response(label: str, resp: httpx.Response) -> None:
    print(f"--- {label}: status={resp.status_code} ---")
    print("headers:", dict(resp.headers))
    print("raw body (first 1000 chars):")
    print(resp.text[:1000])
    print("---")


async def main():
    async with httpx.AsyncClient(base_url=BASE_URL, timeout=20.0, verify=True, headers=HEADERS) as client:
        print("=== 0. GET страницы логина (получаем session cookie + ищем csrf-токен) ===")
        resp = await client.get("")
        dump_response("get login page", resp)

        csrf_token = extract_csrf_token(resp.text)
        if csrf_token:
            print(f"Нашёл csrf-токен в HTML: {csrf_token}")
        else:
            print(
                "Не смог найти csrf-токен известными паттернами. "
                "Пришли мне первые ~2000 символов HTML выше (или весь файл) — поправлю regex."
            )

        print("\n=== 1. Логин ===")
        login_headers = dict(HEADERS)
        login_headers["Content-Type"] = "application/x-www-form-urlencoded; charset=UTF-8"
        if csrf_token:
            login_headers["x-csrf-token"] = csrf_token

        form_data = {"username": USERNAME, "password": PASSWORD, "twoFactorCode": ""}

        resp = await client.post("login", data=form_data, headers=login_headers)
        dump_response("login", resp)
        if resp.status_code != 200:
            print("Не 200 на логине — дальше нет смысла продолжать, разбираемся с этим сначала.")
            return
        login_data = resp.json()
        if not login_data.get("success"):
            print("Логин не удался, дальше нет смысла продолжать.")
            return

        # Для всех последующих state-changing запросов (POST) шлём csrf-токен тоже —
        # логин прошёл, но это не значит, что остальные POST его не потребуют.
        api_post_headers = dict(HEADERS)
        if csrf_token:
            api_post_headers["x-csrf-token"] = csrf_token

        print("\n=== 2. Конфиг инбаунда id=1 ===")
        resp = await client.get(f"panel/api/inbounds/get/{INBOUND_ID}")
        print("status:", resp.status_code)
        inbound_data = resp.json()
        print(json.dumps(inbound_data, ensure_ascii=False, indent=2)[:3000])  # обрезаем на всякий случай

        print("\n=== 3. Создание тестового клиента ===")
        client_uuid = str(uuid.uuid4())
        client_email = f"claude-test-{client_uuid[:8]}"
        expiry_ms = int((time.time() + 300) * 1000)  # +5 минут

        def _rand(n=16):
            import random
            import string as s

            return "".join(random.choice(s.ascii_lowercase + s.digits) for _ in range(n))

        client_obj = {
            "email": client_email,
            "subId": _rand(16),
            "id": client_uuid,
            "password": _rand(16),
            "auth": _rand(16),
            "flow": "xtls-rprx-vision",
            "security": "auto",
            "totalGB": 0,
            "expiryTime": expiry_ms,
            "reset": 0,
            "limitIp": 0,
            "tgId": 0,
            "group": "",
            "comment": "",
            "enable": True,
        }
        payload = {"client": client_obj, "inboundIds": [INBOUND_ID]}

        resp = await client.post("panel/api/clients/add", json=payload, headers=api_post_headers)
        dump_response("addClient (panel/api/clients/add)", resp)

        try:
            add_result = resp.json()
        except ValueError:
            print("Ответ не JSON — см. raw body выше, дальше не продолжаем.")
            return

        if not add_result.get("success"):
            print("Создание клиента не удалось — см. сообщение выше.")
            return

        print(f"\nСоздан клиент: uuid={client_uuid}, email={client_email}")

        print("\n=== 4. Удаление тестового клиента (эндпоинт НЕ подтверждён, пробуем предположение) ===")
        resp = await client.post(f"panel/api/clients/del/{client_uuid}", headers=api_post_headers)
        dump_response("delClient (предположительный путь)", resp)
        if resp.status_code != 200:
            print(
                f"\nНЕ ПОЛУЧИЛОСЬ удалить автоматически. Удали клиента '{client_email}' "
                "вручную через интерфейс панели (Инбаунд 1 → найти по имени → удалить)."
            )


if __name__ == "__main__":
    asyncio.run(main())
