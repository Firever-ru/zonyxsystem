"""
Добавляет сервер 3x-ui в таблицу servers — можно вызывать несколько раз
для каждого нового сервера (первый раз можно без аргументов, тогда возьмёт
данные первого сервера из .env; для второго и далее — передавай аргументы).

Использование:
    # первый сервер, из .env (XUI_BASE_URL/XUI_USERNAME/XUI_PASSWORD/XUI_INBOUND_ID)
    python -m scripts.seed_server --name "Германия"

    # любой следующий сервер — явно всеми параметрами
    python -m scripts.seed_server --name "Нидерланды" \
        --base-url "https://host2.example:2053/secret-path" \
        --username admin --password "..." --inbound-id 1

После добавления НЕ забудь прогнать scripts/provision_new_server.py <server_id>,
чтобы у уже существующих пользователей появился доступ к новому серверу.
"""

import argparse
import asyncio

from app.config import settings
from app.database import async_session_maker, init_db
from app.models import Server


async def main(args: argparse.Namespace) -> None:
    await init_db()
    async with async_session_maker() as db:
        url = args.base_url or settings.xui_base_url
        username = args.username or settings.xui_username
        password = args.password or settings.xui_password
        if not url or not username or not password:
            raise SystemExit("Нужны --base-url/--username/--password либо XUI_* в .env")

        server = Server(
            name=args.name,
            api_base_url=url,
            username=username,
            password_encrypted=password,  # TODO: реальное шифрование перед продом
            inbound_id=args.inbound_id or settings.xui_inbound_id,
            is_active=True,
        )
        db.add(server)
        await db.commit()
        print(f"Сервер «{server.name}» добавлен, id={server.id}")
        if server.is_active:
            print("Включаю сервер в существующие подписки:")
            print(f"python -m scripts.provision_new_server {server.id}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--name", required=True, help="Отображаемое имя сервера, напр. 'Германия'")
    parser.add_argument("--base-url", default=None, help="Если не задан — берётся XUI_BASE_URL из .env")
    parser.add_argument("--username", default=None)
    parser.add_argument("--password", default=None)
    parser.add_argument("--inbound-id", type=int, default=None)
    asyncio.run(main(parser.parse_args()))
