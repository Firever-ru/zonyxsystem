# Развёртывание на VPS

Инструкция рассчитана на чистый Ubuntu 22.04/24.04 VPS. Поднимаем три
процесса (Core API, бот, сайт) через systemd + nginx как reverse proxy +
Let's Encrypt SSL. Замени везде `example.com`, `1.2.3.4`, пароли и токены на
свои реальные значения.

> **Сначала выбери вариант домена — от этого зависит только раздел 9,
> остальное (1–8, 10–15) одинаково в любом случае:**
> - **Есть отдельный купленный домен** (`zonyxvpn.com`, `zonyxvpn.ru` и т.п.),
>   не связанный с 3x-ui → пропусти раздел 9 ниже, используй
>   **`OWN-DOMAIN-SETUP.md`** — это основной рекомендуемый вариант.
> - **Домена своего нет, используешь тот же duckdns, что и для 3x-ui**,
>   просто на другом порту → используй **`SINGLE-DOMAIN-SETUP.md`** вместо
>   раздела 9.
> - Раздел 9 ниже (два поддомена) оставлен для справки, но пользоваться
>   стоит одним из файлов выше — так проще.

Для примера в разделе 9 используем схему доменов:
- `zonyxvpn.example.com` — сайт (публичный, для людей)
- `api.zonyxvpn.example.com` — Core API (нужен наружу только ради вебхука RollyPay, всё остальное можно закрыть)

Если у тебя уже есть 3x-ui на этом же сервере — она использует свой порт
(в твоём случае 2053), конфликтов с этой инструкцией не будет.

---

## 1. Подготовка сервера

Заходим по SSH под root (или sudo-пользователем) и первым делом обновляемся:

```bash
apt update && apt upgrade -y
```

Создаём отдельного пользователя для приложения (не работаем от root):

```bash
adduser vpnservice
usermod -aG sudo vpnservice
su - vpnservice
```

Дальше все команды — от имени `vpnservice`, если не сказано иное.

### Firewall (ufw)

```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
sudo ufw status
```

Порты 8000 (Core API) и 8001 (сайт) **не открываем наружу** — они будут
слушать только на `127.0.0.1`, наружу их покажет nginx через reverse proxy.
Порт 2053 (3x-ui) у тебя уже открыт отдельно — этой инструкции не касается.

---

## 2. Системные зависимости

```bash
sudo apt install -y python3.12 python3.12-venv python3-pip \
    postgresql postgresql-contrib \
    nginx certbot python3-certbot-nginx \
    git unzip
```

Если в репозиториях нет python3.12 (зависит от версии Ubuntu) — используй
`python3` (проверь версию `python3 --version`, нужен 3.11+).

---

## 3. PostgreSQL

Заходим под пользователя postgres и создаём базу и роль:

```bash
sudo -u postgres psql
```

Внутри psql:

```sql
CREATE DATABASE vpn_service;
CREATE USER vpn_user WITH PASSWORD 'придумай-длинный-случайный-пароль';
GRANT ALL PRIVILEGES ON DATABASE vpn_service TO vpn_user;
\q
```

Проверить подключение:

```bash
psql -h localhost -U vpn_user -d vpn_service
```
(спросит пароль — если зашло, всё ок; `\q` для выхода)

---

## 4. Загрузка проекта на сервер

Проще всего — залить архив по SCP с твоего компьютера (Windows: используй
WinSCP или `scp` из PowerShell/WSL):

```bash
# на своём компьютере (не на сервере!)
scp vpn-service.zip vpnservice@1.2.3.4:/home/vpnservice/
```

На сервере:

```bash
cd /home/vpnservice
unzip vpn-service.zip
cd vpn-service
```

(Альтернатива, если положишь проект в git-репозиторий — тогда просто
`git clone` и дальше `git pull` при обновлениях, это удобнее для будущих
правок, но необязательно для первого запуска.)

---

## 5. Виртуальное окружение и зависимости

```bash
cd /home/vpnservice/vpn-service
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r requirements.txt
```

---

## 6. Настройка `.env`

```bash
cp .env.example .env
nano .env
```

Заполни все значения. Вот что означает каждое и где взять:

```bash
# --- База данных ---
DATABASE_URL=postgresql+asyncpg://vpn_user:пароль-из-шага-3@localhost:5432/vpn_service

# --- 3x-ui (первый сервер) ---
# ВАЖНО: если в панели включён secure path (случайная строка после порта),
# она обязательно часть base_url
XUI_BASE_URL=https://zonyxvpn.duckdns.org:2053/твой-secure-path
XUI_USERNAME=oleg
XUI_PASSWORD=реальный-пароль-от-панели
XUI_INBOUND_ID=1

# --- Тарифы ---
PRICE_FIRST_DEVICE=100
PRICE_EXTRA_DEVICE=80

# --- RollyPay --- (из личного кабинета RollyPay)
ROLLYPAY_API_KEY=реальный-ключ
ROLLYPAY_SECRET=реальный-секрет
ROLLYPAY_WEBHOOK_SECRET=реальный-webhook-секрет

# --- Telegram ---
TELEGRAM_BOT_TOKEN=токен-от-BotFather
TELEGRAM_BOT_USERNAME=имя_бота_без_собаки
CORE_API_BASE_URL=http://127.0.0.1:8000

# --- Сайт ---
SITE_BASE_URL=https://zonyxvpn.example.com

# --- Прочее ---
SECRET_KEY=сгенерируй: python3 -c "import secrets; print(secrets.token_hex(32))"
ENVIRONMENT=production
```

**Права на файл** (там реальные пароли — закрой от чужих глаз):
```bash
chmod 600 .env
```

---

## 7. Инициализация БД и добавление сервера

Таблицы создаются автоматически при первом старте Core API (`create_all` в
`lifespan`), но проще создать их явно и сразу завести первый сервер:

```bash
source .venv/bin/activate
python -c "import asyncio; from app.database import init_db; asyncio.run(init_db())"

python -m scripts.seed_server --name "Основной сервер"
```
(данные для сервера возьмутся из `XUI_*` переменных `.env` — см. `scripts/seed_server.py --help` для второго и последующих серверов)

Проверь, что сервер добавился:
```bash
python -m scripts.list_servers
```

---

## 8. systemd-юниты (Core API, бот, сайт, шедулер биллинга)

Создаём 4 файла в `/etc/systemd/system/`. Везде используем venv-python
проекта, `WorkingDirectory` — корень проекта, окружение подтягивается сам
из `.env` через `python-dotenv`/`pydantic-settings`.

### Core API
```bash
sudo nano /etc/systemd/system/vpn-core-api.service
```
```ini
[Unit]
Description=zonyxvpn Core API
After=network.target postgresql.service

[Service]
Type=simple
User=vpnservice
WorkingDirectory=/home/vpnservice/vpn-service
Environment=PATH=/home/vpnservice/vpn-service/.venv/bin
ExecStart=/home/vpnservice/vpn-service/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### Сайт
```bash
sudo nano /etc/systemd/system/vpn-web.service
```
```ini
[Unit]
Description=zonyxvpn Website
After=network.target vpn-core-api.service

[Service]
Type=simple
User=vpnservice
WorkingDirectory=/home/vpnservice/vpn-service
Environment=PATH=/home/vpnservice/vpn-service/.venv/bin
ExecStart=/home/vpnservice/vpn-service/.venv/bin/uvicorn web.main:app --host 127.0.0.1 --port 8001
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### Бот
```bash
sudo nano /etc/systemd/system/vpn-bot.service
```
```ini
[Unit]
Description=zonyxvpn Telegram Bot
After=network.target vpn-core-api.service

[Service]
Type=simple
User=vpnservice
WorkingDirectory=/home/vpnservice/vpn-service
Environment=PATH=/home/vpnservice/vpn-service/.venv/bin
ExecStart=/home/vpnservice/vpn-service/.venv/bin/python -m bot.main
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### Биллинг-шедулер
```bash
sudo nano /etc/systemd/system/vpn-scheduler.service
```
```ini
[Unit]
Description=zonyxvpn Billing Scheduler
After=network.target vpn-core-api.service

[Service]
Type=simple
User=vpnservice
WorkingDirectory=/home/vpnservice/vpn-service
Environment=PATH=/home/vpnservice/vpn-service/.venv/bin
ExecStart=/home/vpnservice/vpn-service/.venv/bin/python -m app.scheduler
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### Запуск всех четырёх

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now vpn-core-api vpn-web vpn-bot vpn-scheduler
sudo systemctl status vpn-core-api vpn-web vpn-bot vpn-scheduler
```

Все четыре должны быть `active (running)`. Если что-то упало — смотри логи:
```bash
sudo journalctl -u vpn-core-api -n 50 --no-pager
sudo journalctl -u vpn-bot -n 50 --no-pager
# и т.д.
```

---

## 9. Nginx + SSL

### Сайт (публичный, для людей)
```bash
sudo nano /etc/nginx/sites-available/zonyxvpn-site
```
```nginx
server {
    listen 80;
    server_name zonyxvpn.example.com;

    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

### Core API (нужен наружу только для вебхука RollyPay)
```bash
sudo nano /etc/nginx/sites-available/zonyxvpn-api
```
```nginx
server {
    listen 80;
    server_name api.zonyxvpn.example.com;

    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Включаем оба сайта и проверяем конфиг:
```bash
sudo ln -s /etc/nginx/sites-available/zonyxvpn-site /etc/nginx/sites-enabled/
sudo ln -s /etc/nginx/sites-available/zonyxvpn-api /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

**До этого шага у обоих доменов уже должны быть A-записи**, указывающие на
IP сервера (настраивается у твоего регистратора домена/DNS-провайдера).
Проверить: `dig zonyxvpn.example.com +short` должен вернуть IP сервера.

### SSL через certbot

```bash
sudo certbot --nginx -d zonyxvpn.example.com -d api.zonyxvpn.example.com
```
Certbot сам допишет `listen 443 ssl` и настроит редирект с 80 на 443.
Отвечай на вопросы (email для уведомлений об истечении сертификата, согласие
с условиями). Автопродление уже настроено пакетом `certbot` через systemd
timer — проверить: `sudo systemctl status certbot.timer`.

После этого обнови в `.env`:
```bash
SITE_BASE_URL=https://zonyxvpn.example.com
CORE_API_BASE_URL=http://127.0.0.1:8000   # это ВНУТРЕННИЙ адрес, оставляем как есть — бот и сайт стучатся напрямую по локалхосту, не через nginx
```
и перезапусти сайт/бота: `sudo systemctl restart vpn-web vpn-bot`.

---

## 10. Настройка Telegram-бота (@BotFather)

1. `/setdomain` больше **не нужен** — вход идёт через deep link на бота,
   виджет не используется. Важно только заполнить `TELEGRAM_BOT_USERNAME`
   (без @) в `.env`.
2. Проверь, что бот отвечает: напиши ему `/start` в Telegram.

---

## 11. Настройка вебхука RollyPay

В личном кабинете RollyPay укажи URL вебхука:
```
https://api.zonyxvpn.example.com/webhooks/rollypay
```
Убедись, что `ROLLYPAY_WEBHOOK_SECRET` в `.env` совпадает с тем, что
показывает RollyPay в настройках вебхука (обычно там же, где создаётся
сам вебхук).

---

## 12. Проверка, что всё живое

```bash
curl -s https://api.zonyxvpn.example.com/health
# {"status":"ok"}

curl -s -o /dev/null -w "%{http_code}\n" https://zonyxvpn.example.com/
# 200
```

Дальше — открой `https://zonyxvpn.example.com` в браузере, попробуй войти
через Telegram, добавить устройство, получить subscription-ссылку.

---

## 13. Бэкапы БД

Простой ежедневный бэкап PostgreSQL через cron:

```bash
sudo -u vpnservice crontab -e
```
Добавь строку (бэкап каждую ночь в 3:00, хранит 14 дней):
```cron
0 3 * * * pg_dump -h localhost -U vpn_user vpn_service | gzip > /home/vpnservice/backups/db-$(date +\%Y\%m\%d).sql.gz && find /home/vpnservice/backups -mtime +14 -delete
```
Не забудь создать директорию: `mkdir -p /home/vpnservice/backups` и один
раз ввести пароль БД в `~/.pgpass`, чтобы cron не спрашивал его каждый раз:
```bash
echo "localhost:5432:vpn_service:vpn_user:пароль-из-шага-3" > ~/.pgpass
chmod 600 ~/.pgpass
```

---

## 14. Обновление после правок в коде

```bash
cd /home/vpnservice/vpn-service
# залил новый архив / сделал git pull
source .venv/bin/activate
pip install -r requirements.txt   # если менялись зависимости
sudo systemctl restart vpn-core-api vpn-web vpn-bot vpn-scheduler
```

---

## 15. Если что-то не работает — куда смотреть

| Проблема | Куда смотреть |
|---|---|
| Сайт не открывается | `sudo systemctl status vpn-web`, `sudo journalctl -u vpn-web -n 50` |
| Бот не отвечает | `sudo systemctl status vpn-bot`, `sudo journalctl -u vpn-bot -n 50` |
| Ошибка 502 на сайте | Core API/сайт-процесс упал — смотри `journalctl`, скорее всего не запущен или упал сам процесс за nginx |
| Кнопка входа ведёт не в того бота / вход не срабатывает | Проверь `TELEGRAM_BOT_USERNAME` в `.env` (без @), что бот запущен и что Core API доступен боту |
| RollyPay webhook не приходит | Проверь URL в кабинете RollyPay, `sudo journalctl -u vpn-core-api \| grep rollypay`, доступность `api.zonyxvpn.example.com` снаружи |
| VPN-клиент не создаётся | `sudo journalctl -u vpn-core-api -n 100` — там будет ошибка от 3x-ui (неверный пароль/путь/сервер недоступен) |

---

## Напоминание по безопасности

- Пароль от 3x-ui-панели, который ты присылал мне в чате раньше — смени его
  в самой панели, раз он засветился в переписке.
- `.env` никогда не должен попасть в публичный git-репозиторий (если решишь
  завести git — сразу добавь `.env` в `.gitignore`).
- Регулярно проверяй `sudo journalctl -u vpn-core-api` на подозрительные
  массовые запросы к /auth/login-tokens — это
  сигнал, что кто-то пытается подделать вход.
