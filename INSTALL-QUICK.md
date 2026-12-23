# Краткая инструкция запуска zonyxvpn

Для готового приватного GitHub-репозитория и нового Ubuntu 24.04 VPS. Здесь сайт, PostgreSQL, API, бот и планировщик запускаются на одном сервере. Ноды 3x-ui остаются отдельно. RollyPay изначально выключен.

## 1. Домен

В DNS у регистратора добавь `A @ → IPv4-адрес VPS`. Подожди обновления записи. На Windows проверь:

```powershell
Resolve-DnsName твой-домен.ru -Type A
```

## 2. Подготовить Ubuntu

Подключись к VPS по SSH под пользователем с sudo:

```bash
sudo apt update
sudo apt upgrade -y
sudo apt install -y git python3 python3-venv python3-dev build-essential libpq-dev postgresql postgresql-client nginx certbot python3-certbot-nginx
sudo systemctl enable --now postgresql nginx
```

## 3. Скачать репозиторий и установить Python-зависимости

Для приватного GitHub-репозитория добавь публичный SSH-ключ VPS в `Settings → Deploy keys` репозитория. В команде замени владельца и имя репозитория:

```bash
sudo useradd --system --create-home --home-dir /var/lib/zonyx --shell /usr/sbin/nologin zonyx
sudo install -d -o "$(id -un)" -g zonyx -m 2750 /opt/zonyx
cd /opt/zonyx
git clone git@github.com:OWNER/REPOSITORY.git app
sudo chown -R "$(id -un)":zonyx /opt/zonyx/app
cd /opt/zonyx/app
python3 -m venv /opt/zonyx/venv
/opt/zonyx/venv/bin/python -m pip install --upgrade pip
/opt/zonyx/venv/bin/python -m pip install -r requirements.txt
```

## 4. Создать PostgreSQL базу

```bash
sudo -u postgres createuser --no-superuser --no-createdb --no-createrole zonyx
sudo -u postgres createdb --owner=zonyx zonyx
sudo -u zonyx psql -h /var/run/postgresql -d zonyx -c 'select current_user, current_database();'
```

Последняя команда должна вывести роль и базу `zonyx`.

## 5. Заполнить настройки `.env`

Конфигурационный файл разместим вне Git:

```bash
sudo install -d -o root -g zonyx -m 750 /etc/zonyx
sudo install -o root -g zonyx -m 640 /dev/null /etc/zonyx/service.env
sudo sh -c 'printf "SECRET_KEY=%s\nCORE_API_SERVICE_KEY=%s\n" "$(openssl rand -hex 48)" "$(openssl rand -hex 48)" > /etc/zonyx/service.env'
sudo ln -s /etc/zonyx/service.env /opt/zonyx/app/.env
sudo nano /etc/zonyx/service.env
```

Оставь две созданные строки ключей, затем добавь параметры ниже. Замени домен, адрес/учётные данные 3x-ui и Telegram-бота:

```dotenv
ENVIRONMENT=production
DATABASE_URL=postgresql+asyncpg://zonyx@/zonyx?host=/var/run/postgresql
SITE_BASE_URL=https://твой-домен.ru
CORS_ALLOWED_ORIGINS=https://твой-домен.ru
CORE_API_BASE_URL=http://127.0.0.1:8000
TELEGRAM_BOT_TOKEN=токен-из-BotFather
TELEGRAM_BOT_USERNAME=имя_бота_без_@
XUI_BASE_URL=https://адрес-панели:2053/секретный-путь
XUI_USERNAME=логин-панели
XUI_PASSWORD=пароль-панели
XUI_INBOUND_ID=1
PRICE_FIRST_DEVICE=100
PRICE_EXTRA_DEVICE=80
ROLLYPAY_ENABLED=false
ROLLYPAY_TEST_MODE=false
ROLLYPAY_TEST_TELEGRAM_IDS=
ROLLYPAY_API_KEY=
ROLLYPAY_WEBHOOK_SECRET=
ROLLYPAY_BASE_URL=https://rollypay.io
ROLLYPAY_CALLBACK_URL=https://твой-домен.ru/webhooks/rollypay
ROLLYPAY_WEBHOOK_TOLERANCE_SECONDS=300
DEMO_PAYMENTS=false
DEMO_TELEGRAM_IDS=
SUBSCRIPTION_BASE_URL=
```

Если у панели включён secure path, укажи его частью `XUI_BASE_URL`. Сохрани nano: `Ctrl+O`, `Enter`, выйти `Ctrl+X`.

## 6. Подготовить БД и добавить 3x-ui сервер

Выполнять один раз для новой базы:

```bash
cd /opt/zonyx/app
sudo -u zonyx /opt/zonyx/venv/bin/python -B -c 'import asyncio; from app.database import init_db; asyncio.run(init_db())'
sudo -u zonyx /opt/zonyx/venv/bin/python -B -m scripts.seed_server --name 'Основной сервер'
```

## 7. Создать службы API, сайта, бота и планировщика

Создай systemd-службы из-под пользователя с sudo. В цикле `done` обязателен:

```bash
for part in api web bot scheduler; do
  case "$part" in
    api) module='uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log' ;;
    web) module='uvicorn web.main:app --host 127.0.0.1 --port 8001 --no-access-log --proxy-headers --forwarded-allow-ips=127.0.0.1' ;;
    bot) module='bot.main' ;;
    scheduler) module='app.scheduler' ;;
  esac
  sudo tee "/etc/systemd/system/zonyx-$part.service" >/dev/null <<EOF
[Unit]
Description=zonyxvpn $part
After=network-online.target postgresql.service
Wants=network-online.target

[Service]
User=zonyx
Group=zonyx
WorkingDirectory=/opt/zonyx/app
ExecStart=/opt/zonyx/venv/bin/python -B -u -m $module
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
done
sudo systemctl daemon-reload
sudo systemctl enable --now zonyx-api zonyx-web zonyx-bot zonyx-scheduler
```

Проверь:

```bash
curl http://127.0.0.1:8000/health
curl -I http://127.0.0.1:8001/
sudo systemctl status zonyx-api zonyx-web zonyx-bot zonyx-scheduler --no-pager
```

Ожидается ответ API `{"status":"ok"}` и HTTP 200 от локального сайта.

## 8. Настроить nginx и HTTPS

Создай HTTP-конфигурацию nginx, заменив домен:

```bash
sudo tee /etc/nginx/sites-available/zonyx >/dev/null <<'NGINX'
server {
    listen 80;
    server_name твой-домен.ru;

    location = /webhooks/rollypay {
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_pass http://127.0.0.1:8000;
    }

    location ^~ /webhooks/ { return 404; }

    location / {
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_pass http://127.0.0.1:8001;
    }
}
NGINX
sudo ln -s /etc/nginx/sites-available/zonyx /etc/nginx/sites-enabled/zonyx
sudo nginx -t
sudo systemctl reload nginx
sudo certbot --nginx --redirect -d твой-домен.ru
```

Проверь HTTPS и автоматическое обновление сертификата:

```bash
sudo systemctl enable --now certbot.timer
sudo certbot renew --dry-run
curl -I https://твой-домен.ru
```

## 9. Первый вход

Отправь своему Telegram-боту `/start` и прими документы. Открой `https://твой-домен.ru/login`, перейди в этого же бота, нажми «Старт» и вернись на сайт. Для доступа к админке аккаунту нужно назначить администратора; команда есть в [START-ZONYXVPN.md](START-ZONYXVPN.md). До публикации не забудь заполнить `legal_content/privacy_policy.md` и `legal_content/terms_of_service.md` данными оператора, затем выполни `zpy -m scripts.publish_legal_docs`.

RollyPay оставлен выключенным. Пользователи и подписки работают в PostgreSQL; полученный вручную перевод можно записать в `/admin/users`, после чего пользователь продлевает подписку с баланса. Позднее включение RollyPay — через `ROLLYPAY_ENABLED=true` и заполнение ключей; перенос базы не нужен.