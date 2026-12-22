"""
Сессия хранится в подписанной cookie (Starlette SessionMiddleware,
itsdangerous) — без отдельной таблицы сессий в БД. Для MVP этого достаточно:
подделать cookie без секретного ключа нельзя. Если понадобится мгновенный
принудительный revoke (например забанить прямо сейчас) — это отдельная
задача на потом (переход на серверные сессии в Redis).

Роуты сами решают, что делать при отсутствии пользователя (обычно —
редирект на /login), поэтому это простые функции, а не FastAPI-зависимости
с исключениями — так понятнее и легче тестировать.
"""

from fastapi import Request

from web.api_client import core_api


async def get_logged_in_user(request: Request) -> dict | None:
    user_id = request.session.get("user_id")
    if user_id is None:
        return None
    try:
        return await core_api.get_user(user_id)
    except Exception:
        # Пользователь мог быть удалён из БД напрямую — сессия стала невалидной
        request.session.clear()
        return None
