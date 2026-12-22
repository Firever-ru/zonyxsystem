# zonyxvpn

## Upgrade notes (read before starting the worker)

1. Back up PostgreSQL. Stop the previous API, web, bot and scheduler. Use a staging copy first.
2. Configure separate random SECRET_KEY and CORE_API_SERVICE_KEY (32+ characters each),
   ENVIRONMENT=production, HTTPS SITE_BASE_URL without a trailing slash, and ROLLYPAY_CALLBACK_URL.
   Set TELEGRAM_BOT_USERNAME without @. Rotate any previously exposed secrets.
3. Run `python -m unittest discover -s tests -v` in a separate process.
   Apply the incremental schema once with `python -c "import asyncio; from app.database import init_db; asyncio.run(init_db())"`.
   Review legacy next_billing_date values against payments and manual blocks before starting sync.
   Old ACTIVE accounts with BLOCKED devices are held for administrator review.
4. Run the API on loopback, web behind HTTPS, `python -m bot.main` and exactly one
   `python -m app.scheduler`. The worker starts immediately and checks every two minutes.
   It is required for direct payment activation, account expiry, node retries, deletion and notices.
   There is no extra 48-hour access period. One successful node is sufficient to activate a cycle;
   remaining nodes are retried. If the tariff changed before activation, the payment goes to balance.
5. Open /support or send /support in a private bot chat. Administrators use /admin/support.
   Tickets contain account and Telegram IDs, channel, UTC time, text and status. Restrict admin access.
   Update the privacy policy before collecting support messages. Existing published documents are
   not overwritten. Re-publish edited copies in /admin/legal and change the bot name in BotFather.
6. Test real provider payloads in Sandbox and use staging 3x-ui nodes before accepting payments.
   Refunds and chargebacks require manual reconciliation. Do not treat this build as production-certified.

## Как устроена синхронизация бот ↔ сайт

Единственный идентификатор пользователя — `telegram_id`. Бот получает его
из `message.from_user.id` при `/start`. Сайт получает его через бота:
пользователь нажимает «Открыть бота», жмёт «Старт», бот подтверждает
одноразовый токен входа. Оба пути ведут в один и тот же эндпоинт создания/поиска
пользователя по `telegram_id` — так что отдельной регистрации на сайте
(с email/паролем) не будет: сайт **обязательно** требует подключить
Telegram при первом входе, ссылки, устройства и баланс сразу совпадают.

## Что нужно доделать перед продакшеном

1. Шифрование пароля сервера 3x-ui в БД (сейчас поле называется
   `password_encrypted`, но по факту хранится как есть — пометил `TODO` в
   коде, нужно подключить Fernet/KMS).
2. Alembic-миграции вместо `create_all` (последний ок для старта, но не
   для продакшена после первого релиза).
3. Реальные `api_key`/`signing_secret` от RollyPay (сейчас в `.env` заглушки).
4. Реальный домен сайта и callback URL в `.env` (`SITE_BASE_URL`,
   `ROLLYPAY_CALLBACK_URL`, `CORS_ALLOWED_ORIGINS`).
5. Тексты политики конфиденциальности и оферты — когда пришлёшь, добавлю
   через `POST /legal`.
6. Задать одинаковый длинный случайный `CORE_API_SERVICE_KEY` для Core API,
   сайта и бота. Core API теперь требует этот ключ на всех маршрутах, кроме
   `/health` и подписанного webhook RollyPay. Ограничить порт Core API firewall-ом
   так, чтобы к нему могли обращаться только сайт и бот; ключ не заменяет firewall.
7. В production задать уникальный `SECRET_KEY`, `ENVIRONMENT=production`,
   точные `CORS_ALLOWED_ORIGINS` и HTTPS для сайта. `.env` не добавлять в архив
   или репозиторий.

## Запуск бота

```bash
cd vpn-service
source .venv/bin/activate  # то же окружение, что и для Core API
python -m bot.main
```

Бот стучится в Core API по адресу из `CORE_API_BASE_URL` (по умолчанию
`http://localhost:8000`) — значит Core API (`uvicorn app.main:app`) должен
быть запущен и доступен, прежде чем стартовать бота.

## Happ / shared profiles

See [HAPP.md](HAPP.md). One personal URL per account, one slot per registered HWID,
all available active nodes, profile-update-interval: 12. Old device URLs are retired.

## Новости и рассылки

- `GET /news` — публичный список опубликованных новостей (для сайта).
- `POST /news` / `DELETE /news/{id}` — только для админов (проверка
  `is_admin` по `user_id` в теле запроса — это временная схема, до
  появления полноценной сессионной авторизации админки на сайте).
- Рассылка в Telegram: `GET /admin/broadcast-targets` отдаёт список
  `telegram_id` всех пользователей (только админу), а саму отправку делает
  **бот** через `/broadcast` (aiogram, с рейт-лимитом ~20 сообщений/сек,
  чтобы не словить flood-wait от Telegram на большой базе). После отправки
  результат логируется через `POST /admin/broadcast-log`.
- Чтобы сделать пользователя админом сейчас (до готовности админки):
  зайти в БД руками и проставить `is_admin = true` по его `id`, либо через
  `python -c` со скриптом аналогично `scripts/seed_server.py`.

## Сайт

FastAPI + Jinja2 + Tailwind (через CDN, без Node/сборки) — тот же подход,
что и у бота: сайт (`web/`) не содержит бизнес-логики, только рендерит то,
что вернул Core API, и форвардит туда действия пользователя.

- **Вход только через бота**: `/login` показывает кнопку «Открыть бота»
  (`t.me/bot?start=login_<token>`), после «Старт» страница сама входит
  (поллинг `/login/poll/<token>` → сессия в подписанной cookie).
- `/dashboard`: shared Happ subscription, device limit, billing and bindings.
- **Публичные страницы**: лендинг с тарифами, `/news`, `/privacy`, `/terms`.
- **Админка** (`/admin`, только для `is_admin`): статистика, список
  пользователей с ручным включением/выключением доступа, управление
  новостями, рассылка в Telegram (шлёт напрямую через Bot API, независимо
  от того, запущен ли процесс бота).

Дизайн: тёмная тема, акценты teal/coral, фирменный элемент — анимированная
"цепочка серверов" на хиро лендинга, буквально отражающая функцию
мультисервера. Отзывчиво от мобильных до десктопа.

Полностью протестировано (в одном процессе через ASGI, с моком XUI-клиента
и RollyPay): логин → сессия → добавление устройства → subscription-ссылка
→ оплата → удаление устройства → доступ в админку → список пользователей
→ создание новости → рассылка. Все сценарии прошли.

### Запуск сайта
```bash
python -m uvicorn web.main:app --host 127.0.0.1 --port 8001 --reload
```
Сайту нужен доступный Core API (`CORE_API_BASE_URL`, по умолчанию
`http://localhost:8000`) — для полноценной работы должно быть поднято три
процесса: Core API (порт 8000), сайт (порт 8001), бот (polling).

**Вход через бота:** `/setdomain` не нужен, достаточно `TELEGRAM_BOT_USERNAME`
в `.env`. `SITE_BASE_URL` в `.env` должен быть реальным публичным
https-адресом (не localhost) в проде.

## Быстрый запуск (локально, на sqlite, без реального 3x-ui/RollyPay)

```bash
cd vpn-service
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# в .env раскомментируй sqlite-строку DATABASE_URL и закомментируй postgres

uvicorn app.main:app --reload
# документация: http://127.0.0.1:8000/docs
```

## Запуск с реальным 3x-ui и Postgres

1. Заполни `.env`: `DATABASE_URL` на постгрес, `XUI_*` — данные твоей
   панели, `ROLLYPAY_*` — данные мерчанта.
2. Подними Postgres (docker или локально), примени схему (`create_all`
   сработает сам при первом старте) или настрой Alembic.
3. Добавь свой сервер в таблицу `servers`:
   ```bash
   python -m scripts.seed_server
   ```
4. Запусти API: `uvicorn app.main:app --host 127.0.0.1 --port 8000`
5. Запусти фоновый биллинг-джоб отдельным процессом:
   ```bash
   python -m app.scheduler
   ```

## Структура проекта

```
app/                    # Core API — единая точка правды
  main.py, config.py, database.py, models.py, schemas.py, scheduler.py
  services/
    xui_client.py, rollypay_client.py, billing.py, device_provisioning.py
  routers/
    users.py, devices.py, billing.py, orders.py, webhooks.py,
    legal.py, news.py, admin.py
bot/                     # Telegram-бот (aiogram) — клиент Core API
  main.py, api_client.py, middleware.py, keyboards.py
  handlers/
    start.py, devices.py, billing.py, admin.py (рассылка)
web/                     # Сайт (FastAPI + Jinja2) — тоже клиент Core API
  main.py, api_client.py, deps.py, templating.py, telegram_sender.py
  routers/
    public.py, auth.py, dashboard.py, admin.py
  templates/, static/
scripts/
  seed_server.py           # добавить сервер 3x-ui в БД
  list_servers.py          # посмотреть id серверов
  provision_new_server.py  # раздать доступ к новому серверу существующим устройствам
  test_xui_connection.py   # диагностика подключения к реальной панели
```
