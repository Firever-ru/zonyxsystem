# zonyxvpn: Windows → приватный GitHub → Ubuntu 24.04 → HTTPS → Happ → RollyPay

Сценарий: новый отдельный VPS Ubuntu 24.04 LTS x86-64, один домен без www, уже работающие ноды 3x-ui. Для начала хватит 2 vCPU, 2–4 ГБ RAM, 25 ГБ SSD. Сайт, подписки и webhook на одном домене, порт 443. Ноды остаются на своих адресах. Если на VPS уже занят 443 (в том числе Xray), не заменяй его конфигурацию: используй отдельный VPS для сайта. Это инструкция для первого развёртывания, а не переноса существующей рабочей базы.

Сначала закрой утечки: перевыпусти ранее отправленный токен в @BotFather через /revoke, смени пароль панели 3x-ui, отзови её старые сессии и перевыпусти опубликованные подписки/клиентские ключи. Не используй реальные секреты в Git, сообщениях, скриншотах и аргументах команд. Демо имитирует только деньги, но управляет настоящими нодами. Нужны отдельные тестовые ноды или отдельный тестовый inbound.

## 1. Windows PowerShell: собрать чистую папку

Открой PowerShell. Git и SSH должны отвечать на `git --version` и `ssh -V`. Если Git отсутствует, установи Git for Windows с Git Credential Manager, перезапусти терминал. Не выполняй git add из старой папки vpn-service.

```powershell
$src = 'C:\Users\olegl\Desktop\vpn-service'
$dst = 'C:\Users\olegl\Desktop\zonyxvpn-github'
if (Test-Path $dst) { throw 'Папка уже существует. Укажи новый пустой путь.' }
Expand-Archive -LiteralPath "$src\zonyxvpn.zip" -DestinationPath $dst
Copy-Item -LiteralPath "$src\START-ZONYXVPN.md" -Destination $dst
Set-Location $dst
@'
.env
.env.*
!.env.example
*.db*
*.sqlite*
*.sql
*.dump
*.pem
*.key
*.log
*.zip
*.rar
.venv/
__pycache__/
*.py[cod]
.vscode/
scripts/test_xui_connection.py
'@ | Set-Content -Encoding ascii .gitignore
git init -b main
git add -- .gitignore .env.example requirements.txt app bot web scripts tests legal_content README.md HAPP.md START-ZONYXVPN.md
git diff --cached --name-only
git diff --cached --stat
```

Проверь список, `.env.example` должен содержать только примеры. Не публикуй .env, архивы, базы, логи, экспорты и секреты даже в приватном репозитории. Если Git просит имя и почту, выполни `git config user.name (Read-Host 'Имя')` и `git config user.email (Read-Host 'Почта коммитов GitHub')`.

## 2. GitHub и первая отправка

На https://github.com/new создай **Private** репозиторий `zonyxvpn`, без README, gitignore и лицензии. Включи двухфакторную защиту аккаунта. В том же PowerShell:

```powershell
$owner = Read-Host 'GitHub login или организация'
git commit -m 'Initial zonyxvpn release'
git remote add origin "https://github.com/$owner/zonyxvpn.git"
git push -u origin main
git status
```

Подтверди вход в браузере Git Credential Manager. Не вставляй пароль или токен в URL. На сайте GitHub должны появиться папки app, bot, web, scripts, tests. В дальнейшем редактируй именно `C:\Users\olegl\Desktop\zonyxvpn-github` — старая папка и архив не синхронизируются с ней автоматически.

## 3. DNS и Telegram

У регистратора домена добавь A-запись `@` → публичный IPv4 **сайта**, TTL 300. Не указывай https, порт или путь. Удали конфликтующие записи, не добавляй AAAA без рабочего IPv6. Если есть CDN, на этапе настройки выбери DNS only. Не добавляй www и sub, если не будешь настраивать их отдельно. Проверь из PowerShell:

```powershell
$domain = Read-Host 'Домен сайта без https:// и без www'
Resolve-DnsName $domain -Type A
$ip = Read-Host 'IPv4 VPS сайта'
```

В @BotFather создай отдельного тестового бота `/newbot`, запиши его username без @ и новый токен. Для сайта используется кнопка перехода в бот, а не Login Widget: /setdomain не нужен. Узнай свой числовой Telegram ID, например из экспорта данных своего аккаунта Telegram Desktop. Не путай его с ID бота и номером телефона. Останови локальный экземпляр бота с этим токеном: polling должен работать только в одном процессе.

## 4. Войти на сервер

При создании VPS укажи свой публичный SSH-ключ. Если ключа ещё нет, в PowerShell создай отдельный ключ, задай парольную фразу и добавь в кабинет провайдера только содержимое файла .pub:

```powershell
ssh-keygen -t ed25519 -f "$HOME\.ssh\zonyx-vps"
Get-Content "$HOME\.ssh\zonyx-vps.pub"
ssh -i "$HOME\.ssh\zonyx-vps" "ubuntu@$ip"
```

Если провайдер выдал другого пользователя, замени ubuntu. Сверь отпечаток сервера через консоль провайдера. Дальше команды **в Bash на VPS** от обычного пользователя с sudo, не из PowerShell. Если провайдер дал только root, создай `adduser deploy`, `usermod -aG sudo deploy`, добавь публичный ключ в `/home/deploy/.ssh/authorized_keys` (владелец deploy, каталог 700, файл 600), проверь вход deploy и sudo во втором окне до закрытия первого. Не отключай рабочий вход до проверки запасного доступа.

```bash
sudo apt update
sudo apt upgrade -y
sudo apt install -y git nginx certbot python3-certbot-nginx python3-venv python3-dev build-essential libpq-dev postgresql postgresql-client ufw curl openssl
sudo systemctl enable --now nginx postgresql
sudo ss -lntp
```

При необходимости перезагрузи VPS после установки обновлений и войди снова. В облачном firewall оставь TCP 80 и 443 для всех, SSH только для своего стабильного IP/сети управления. Для стандартного SSH на 22 и стабильного адреса текущего подключения:

```bash
echo "$SSH_CONNECTION"
read -rp 'Доверенный IP администратора: ' ADMIN_IP
sudo ufw allow from "$ADMIN_IP" to any port 22 proto tcp
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw status numbered
```

Сверь IP с первым полем SSH_CONNECTION и порт с последним. При другом порте замени 22. Только после проверки правил, доступа к консоли провайдера и отсутствия конфликтов выполни `sudo ufw enable`, затем `sudo ufw status verbose`. Проверь новое подключение во втором окне. Не открывай 5432, 8000, 8001. На узлах 3x-ui разреши порт управления только с адреса VPS сайта и сети администрирования, HTTPS с действительным сертификатом. Пользовательский порт VPN и порт панели — разные вещи.

## 5. Загрузка приватного репозитория на VPS

От обычного пользователя с sudo создай **отдельный** ключ чтения кода. Приватная часть остаётся у этого пользователя, не у приложения.

```bash
mkdir -p ~/.ssh && chmod 700 ~/.ssh
ssh-keygen -t ed25519 -f ~/.ssh/zonyx-github -C zonyx-deploy
cat ~/.ssh/zonyx-github.pub
```

GitHub → репозиторий → Settings → Deploy keys → Add deploy key. Вставь строку .pub, **Allow write access не отмечай**. Затем:

```bash
read -rp 'GitHub login или организация: ' OWNER
sudo useradd --system --create-home --home-dir /var/lib/zonyx --shell /usr/sbin/nologin zonyx
sudo install -d -o "$(id -un)" -g zonyx -m 2750 /opt/zonyx
cd /opt/zonyx
GIT_SSH_COMMAND="ssh -i $HOME/.ssh/zonyx-github -o IdentitiesOnly=yes" git clone "git@github.com:$OWNER/zonyxvpn.git" app
cd /opt/zonyx/app
git config core.sshCommand "ssh -i $HOME/.ssh/zonyx-github -o IdentitiesOnly=yes"
git log -1 --oneline
python3 -m venv /opt/zonyx/venv
/opt/zonyx/venv/bin/python -m pip install --upgrade pip
/opt/zonyx/venv/bin/python -m pip install -r /opt/zonyx/app/requirements.txt
/opt/zonyx/venv/bin/python -m pip check
sudo -u zonyx /opt/zonyx/venv/bin/python -B -m unittest discover -s tests -v
```

При первом соединении сверь отпечаток github.com с https://docs.github.com/en/authentication/keeping-your-account-and-data-secure/githubs-ssh-key-fingerprints . Не продолжай при ошибках установки или тестов. Ожидается 9 тестов, OK. Пользователь zonyx должен иметь чтение файлов и проход по каталогам; при строгом umask проверь `namei -l /opt/zonyx/app/requirements.txt`. Не давай приложению запись в исходники.

## 6. Постоянная база и временно отключённая касса

Выполни один раз. Ниже файл конфигурации вне Git, а приложение читает его по символической ссылке из рабочей папки. НЕ выполняй `source .env`.

```bash
cd /opt/zonyx/app
sudo install -d -o root -g zonyx -m 750 /etc/zonyx
sudo install -d -o zonyx -g zonyx -m 700 /var/lib/zonyx
sudo install -o root -g zonyx -m 640 /dev/null /etc/zonyx/service.env
ln -s /etc/zonyx/service.env /opt/zonyx/app/.env
sudo sh -c 'printf "SECRET_KEY=%s\nCORE_API_SERVICE_KEY=%s\n" "$(openssl rand -hex 48)" "$(openssl rand -hex 48)" > /etc/zonyx/service.env'
sudo nano /etc/zonyx/service.env
```

Оставь две сгенерированные строки. Ниже допиши блок, **заменив** домен `example.org`, ID, данные бота и панели. Пароли с пробелами или # заключай в кавычки. Сохранение в nano: Ctrl+O, Enter, Ctrl+X.

```dotenv
ENVIRONMENT=production
DEMO_PAYMENTS=false
DEMO_TELEGRAM_IDS=
ROLLYPAY_ENABLED=false
ROLLYPAY_TEST_MODE=false
ROLLYPAY_TEST_TELEGRAM_IDS=
DATABASE_URL=postgresql+asyncpg://zonyx@/zonyx?host=/var/run/postgresql
SITE_BASE_URL=https://example.org
SUBSCRIPTION_BASE_URL=
CORS_ALLOWED_ORIGINS=https://example.org
CORE_API_BASE_URL=http://127.0.0.1:8000
TELEGRAM_BOT_USERNAME=your_test_bot
TELEGRAM_BOT_TOKEN=replace_with_new_bot_token
XUI_BASE_URL=https://node.example.org:2053/replace_with_panel_path
XUI_USERNAME=replace_with_panel_user
XUI_PASSWORD=replace_with_panel_password
XUI_INBOUND_ID=1
PRICE_FIRST_DEVICE=100
PRICE_EXTRA_DEVICE=80
ROLLYPAY_BASE_URL=https://rollypay.io
ROLLYPAY_API_KEY=
ROLLYPAY_WEBHOOK_SECRET=
ROLLYPAY_CALLBACK_URL=https://example.org/webhooks/rollypay
ROLLYPAY_WEBHOOK_TOLERANCE_SECONDS=300
```

Пустой SUBSCRIPTION_BASE_URL означает сайт на 443. Сайт и бот не должны иметь разных .env. При ROLLYPAY_ENABLED=false checkout выключен, аккаунты регистрируются обычно и бесплатного доступа нет. Полученную оплату можно внести вручную через защищённую админку. Часы VPS должны синхронизироваться: `timedatectl status`.

В текущей версии адрес VPN-узла для ссылки берётся из hostname панели. Он должен разрешаться на пользовательский адрес ноды. Внутренний hostname, недоступный телефону, не подходит. Панель должна поддерживать используемую проектом схему API и VLESS Reality. Не подставляй ссылку подписки вместо адреса панели.

## 7. Подготовить БД, документы и ноды

Во всех следующих SSH-сеансах перед административными командами определяй функцию заново:

```bash
cd /opt/zonyx/app
zpy() { (cd /opt/zonyx/app && sudo -u zonyx /opt/zonyx/venv/bin/python -B "$@"); }
zpy -c 'from app.config import settings as s; print(s.environment, s.demo_payments, s.site_base_url)'
zpy -c 'import asyncio; from app.database import init_db; asyncio.run(init_db())'
zpy -m scripts.seed_server --name 'Германия'
```

Первый вывод должен быть `production False` и твой домен. Регистрация ноды — один раз на каждую БД, это не проверка подключения. Для второй ноды временно измени **все четыре** XUI_* через `sudo nano /etc/zonyx/service.env`, выполни `zpy -m scripts.seed_server --name 'Нидерланды'`. Не добавляй одну ноду дважды. Данные хранятся в БД; изменение XUI_* не обновляет уже созданную запись. Проверка без вывода адресов панелей:

```bash
zpy - <<'PY'
import asyncio
from sqlalchemy import select
from app.database import async_session_maker
from app.models import Server
async def main():
    async with async_session_maker() as db:
        for row in await db.execute(select(Server.name, Server.inbound_id, Server.is_active)):
            print(*row)
asyncio.run(main())
PY
```

Заполни `legal_content/privacy_policy.md` и `legal_content/terms_of_service.md` данными оператора, сроками хранения, условиями оплаты и поддержки. Укажи обработку Telegram ID, обращений, модели, даты привязки и псевдонимизированного HWID. Проверь юридические требования и правила эквайера. Отредактируй исходники в чистой папке на Windows и доставь через Git (раздел 14), либо опубликуй тексты из админки до приглашения клиентов. Для первой публикации подготовленных файлов:

```bash
zpy -m scripts.publish_legal_docs
```

Не публикуй незаполненные шаблоны. Повторный запуск создаёт новые версии и требует повторного согласия.

## 8. Автозапуск четырёх процессов

Скопируй весь блок в Bash. В первых строках here-document не добавляй пробелов перед EOF. Переменная `$cmd` раскрывается при создании файла.

```bash
for part in api web bot scheduler; do
  case "$part" in
    api) cmd='uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log' ;;
    web) cmd='uvicorn web.main:app --host 127.0.0.1 --port 8001 --no-access-log --proxy-headers --forwarded-allow-ips=127.0.0.1' ;;
    bot) cmd='bot.main' ;;
    scheduler) cmd='app.scheduler' ;;
  esac
  sudo tee "/etc/systemd/system/zonyx-$part.service" >/dev/null <<EOF
[Unit]
Description=zonyxvpn $part
After=network-online.target postgresql.service
Wants=network-online.target
StartLimitIntervalSec=120
StartLimitBurst=6

[Service]
User=zonyx
Group=zonyx
WorkingDirectory=/opt/zonyx/app
ExecStart=/opt/zonyx/venv/bin/python -B -u -m $cmd
Restart=on-failure
RestartSec=10
UMask=0077
NoNewPrivileges=true
PrivateTmp=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths=/var/lib/zonyx

[Install]
WantedBy=multi-user.target
EOF
done
sudo systemctl daemon-reload
sudo systemctl enable --now zonyx-api
curl -fsS --retry 10 --retry-connrefused --retry-delay 2 http://127.0.0.1:8000/health
sudo systemctl enable --now zonyx-web zonyx-bot zonyx-scheduler
sudo systemctl is-active zonyx-{api,web,bot,scheduler}
curl -fsS --retry 10 --retry-connrefused --retry-delay 2 -o /dev/null -w '%{http_code}\n' http://127.0.0.1:8001/
```

Ожидается `{"status":"ok"}`, четыре `active` и `200`. Если нет — раздел 15. Работает только один scheduler и один bot. Health не подтверждает работу кассы или нод.

## 9. Домен, nginx и сертификат

Сначала убедись, что A-запись уже ведёт на этот VPS и TCP 80/443 доступны. Команды рассчитаны на отдельный чистый сервер. Укажи реальный домен, например `example.org`, без протокола, порта и пути. В том же окне:

```bash
read -rp 'Домен сайта: ' DOMAIN
getent ahostsv4 "$DOMAIN"
sudo tee /etc/nginx/sites-available/zonyx >/dev/null <<'NGINX'
server {
    listen 80;
    server_name DOMAIN_HERE;
    client_max_body_size 256k;
    access_log off;
    proxy_cache off;
    proxy_read_timeout 120s;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $remote_addr;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Service-Key "";

    location = /webhooks/rollypay {
        limit_except POST { deny all; }
        proxy_pass http://127.0.0.1:8000;
    }
    location ^~ /webhooks/ { return 404; }
    location = /docs { return 404; }
    location = /redoc { return 404; }
    location = /openapi.json { return 404; }
    location ^~ /sub/ { proxy_pass http://127.0.0.1:8001; }
    location / { proxy_pass http://127.0.0.1:8001; }
}
NGINX
if [[ "$DOMAIN" =~ ^[a-z0-9.-]+\.[a-z]{2,}$ ]]; then
  sudo sed -i "s/DOMAIN_HERE/$DOMAIN/" /etc/nginx/sites-available/zonyx
  sudo ln -s /etc/nginx/sites-available/zonyx /etc/nginx/sites-enabled/zonyx
  sudo nginx -t && sudo systemctl reload nginx
else
  echo 'Проверь домен. Остановись и повтори раздел 9.'
fi
```

Проверь `sudo nginx -t`. Если ошибок нет, выпусти сертификат (укажи почту в диалоге Certbot и прими условия):

```bash
sudo certbot --nginx --redirect -d "$DOMAIN"
sudo nginx -t && sudo systemctl reload nginx
sudo systemctl enable --now certbot.timer
sudo certbot renew --dry-run
curl -sS -o /dev/null -w '%{http_code}\n' "http://$DOMAIN/"
curl -fsS -o /dev/null -w '%{http_code}\n' "https://$DOMAIN/"
```

Ожидаются редирект 301/308 и HTTPS 200. Не входи через IP или http. Nginx передаёт заголовки Happ по умолчанию. Не включай кеширование /sub/, /login, /dashboard и /admin. Не публикуй порт 8000 даже для платёжного шлюза. Отключён access log, но ошибки nginx и HTTP-клиентов всё равно могут включать пути: ограничь доступ к логам и не пересылай их без очистки.

## 10. Первый вход и назначение администратора

Напиши своему боту `/start` в личном чате и прими документы. Открой `https://твой-домен/login`, нажми кнопку перехода, в боте «Старт», вернись в ту же вкладку. Не пересылай ссылку входа. Проверь, что появился кабинет. Для назначения администратора только своему уже созданному аккаунту выполни на VPS (функция zpy из раздела 7):

```bash
read -rp 'Твой проверенный числовой Telegram ID: ' MY_ID
zpy - "$MY_ID" <<'PY'
import asyncio, sys
from sqlalchemy import select
from app.database import async_session_maker
from app.models import User
async def main():
    async with async_session_maker.begin() as db:
        user = await db.scalar(select(User).where(User.telegram_id == int(sys.argv[1])))
        if user is None:
            raise SystemExit('Сначала запусти бота в нужной базе')
        user.is_admin = True
        print('Admin Telegram ID:', user.telegram_id)
asyncio.run(main())
PY
```

Обнови страницу. Проверь `/admin`, `/admin/users`, `/admin/legal`, `/admin/news`, `/admin/support`. Все администраторы видят обращения. Назначение не переносится из demo в production. Включи двухэтапную проверку Telegram. Собственной MFA в админке пока нет.

## 11. Приёмка рабочего сайта без эквайринга

1. На сайте в кабинете выбери 2 места, сохрани. Ожидается 180 ₽. Проверь надпись о тестовом режиме. Если её нет — не нажимай оплату.
1. На сайте в кабинете выбери 2 места и сохрани. Онлайн-оплаты нет, должна отображаться инструкция обратиться в поддержку. В Telegram раздел «Баланс и оплата» показывает то же.
2. В /admin/users найди пользователя и запиши **только подтверждённый перевод**, указав сумму и банковский референс. Проверь баланс, заказ, аудит и уведомление. Повтори форму: дубликат не должен увеличить баланс. Пользователь продлевает подписку с баланса.
3. Проверь срок, клиентов на нодах, Happ на двух устройствах, лимит, блокировку и отвязку по HAPP.md. Заголовок интервала — 12 часов, это пожелание клиенту, а не гарантия фоновой работы ОС.
4. Третье устройство должно вызвать приостановку. Проверь фактическое отключение на обеих нодах. Отвяжи лишнюю запись в кабинете и обнови оставшиеся профили. Проверяется сообщаемый клиентом X-HWID, а не число одновременных сессий. При HTTP 400 проверь поддержку X-HWID своей версией Happ. Обычный браузер без HWID для этого теста не подходит. Если реальный клиент не передаёт HWID, не запускай продажи с обещанием этого ограничения.
5. Отправь два тестовых обращения — через `/support` на сайте и бот. Сверь ID, время UTC, текст и канал в `/admin/support`, измени статус. Проверь новости, историю операций и переключатель автопродления. Не рассылай тестовые сообщения реальным клиентам.
6. Проверь автозапуск после плановой перезагрузки: снова четыре active и HTTPS 200. Подписка — секрет. Не присылай её в поддержку или чаты. Для новой ссылки есть перевыпуск. Старые индивидуальные URL предыдущей версии не поддерживаются.

## 12. Подготовить PostgreSQL и резервную копию

На новом VPS с локальным PostgreSQL Ubuntu используется Unix-сокет и peer: роль БД и системный пользователь называются zonyx. Не открывай PostgreSQL наружу. Выполни один раз, если такой роли и БД ещё нет:

```bash
sudo -u zonyx psql -h /var/run/postgresql -d zonyx -c 'select current_user, current_database();'
sudo -u postgres psql -c 'show listen_addresses;'
```

Ожидается zonyx / zonyx и localhost. Приложение владеет своей БД, поскольку создаёт таблицы при старте. Для другого PostgreSQL нужна другая строка подключения. Проверь соединение самим драйвером, не меняя .env:

```bash
zpy - <<'PY'
import asyncio
from sqlalchemy.ext.asyncio import create_async_engine
async def main():
    engine = create_async_engine('postgresql+asyncpg://zonyx@/zonyx?host=/var/run/postgresql')
    async with engine.connect() as conn:
        print((await conn.exec_driver_sql('select current_user')).scalar())
    await engine.dispose()
asyncio.run(main())
PY
```

Для автоматического локального бэкапа PostgreSQL (не SQLite):

```bash
sudo install -d -m 700 /var/backups/zonyx
sudo tee /usr/local/sbin/zonyx-backup >/dev/null <<'SH'
#!/bin/sh
set -eu
umask 077
out=/var/backups/zonyx/$(date -u +%Y%m%dT%H%M%SZ).dump
runuser -u zonyx -- /usr/bin/pg_dump -Fc -d zonyx > "$out.part"
/usr/bin/pg_restore -l "$out.part" >/dev/null
mv "$out.part" "$out"
SH
sudo chmod 700 /usr/local/sbin/zonyx-backup
sudo /usr/local/sbin/zonyx-backup
echo '15 3 * * * root /usr/local/sbin/zonyx-backup' | sudo tee /etc/cron.d/zonyx-backup
sudo systemctl enable --now cron
```

Установи `sudo apt install cron`, если службы нет. Локальный дамп и проверка списка не заменяют восстановление. Переноси копии за пределы VPS в зашифрованное хранилище, проверяй восстановление на отдельной БД и контролируй место: пример не удаляет старые дампы. Пароли 3x-ui в текущей БД не шифруются приложением, а конфиги чувствительны. Не отдавай дампы третьим лицам.

## 13. Подключить RollyPay позже без переноса пользователей

Здесь используется постоянная PostgreSQL база; тестовая база и имитация платежей не нужны. Сначала проверь договор, ключи и настройки кассы RollyPay:

```bash
sudo systemctl stop zonyx-{web,bot,scheduler,api}
sudo /usr/local/sbin/zonyx-backup
sudo nano /etc/zonyx/service.env
```

До включения RollyPay оплаченные вручную суммы зачисляются на баланс через админку. Checkout выключен, но пользователи, подписки и VPN работают постоянно.

Для чистого рабочего окружения после проверки: `sudo nano /etc/zonyx/service.env`. Сохрани отдельный защищённый бэкап настроек. Замени существующие строки, не дублируй:

```dotenv
ENVIRONMENT=production
DEMO_PAYMENTS=false
DEMO_TELEGRAM_IDS=
DATABASE_URL=postgresql+asyncpg://zonyx@/zonyx?host=/var/run/postgresql
ROLLYPAY_ENABLED=true
ROLLYPAY_API_KEY=реальный_API_key
ROLLYPAY_WEBHOOK_SECRET=реальный_webhook_secret
ROLLYPAY_CALLBACK_URL=https://example.org/webhooks/rollypay
```

Укажи реальный домен вместо example.org. Не меняй DATABASE_URL, Telegram, XUI, SECRET_KEY и CORE_API_SERVICE_KEY. При необходимости настрой тот же callback в кабинете кассы. Проверь точный URL, подпись и payload событий по текущей документации провайдера.

zpy -c 'from app.config import settings as s; print(s.environment, s.rollypay_enabled, s.rollypay_callback_url)'
zpy -c 'import asyncio; from app.database import init_db; asyncio.run(init_db())'
```

Ожидается `production True`, HTTPS callback и четыре active. Все текущие пользователи, балансы, привязки, сроки, документы, ноды и администратор сохраняются. Перенос и повторный seed не требуются. Health не подтверждает работу оплаты: после сверки протокола проведи контрольную оплату согласованным с провайдером способом. Возвраты и chargeback требуют ручной обработки.

Чтобы временно выключить checkout, верни ROLLYPAY_ENABLED=false и перезапусти службы. База и VPN доступ сохраняются; ручные зачисления продолжают работать, webhook выключается. Не включай demo поверх рабочей базы.

```bash
sudo systemctl start zonyx-api
curl -fsS --retry 10 --retry-connrefused --retry-delay 2 http://127.0.0.1:8000/health
sudo systemctl start zonyx-{web,bot,scheduler}
sudo systemctl is-active zonyx-{api,web,bot,scheduler}
```

Повтори вход и назначение администратора (раздел 10), проверь документы и бэкап. Наличие HTTPS и 200 не означает готовность к приёму денег. До открытия продаж отдельно устрани риски хранения паролей панелей, проверь зависимости, авторизацию, нагрузку и обработку возвратов. Смена `.env` не переносит демо-данные. При необходимости вернуться к демо не подключай демо к PostgreSQL.

## 14. Обновления через Git

Windows PowerShell в чистой папке: `git status`, `git diff`, затем добавь конкретные файлы `git add -- путь`, проверь `git diff --cached`, `git commit -m 'Update zonyxvpn'`, `git push`. На VPS от пользователя развёртывания:

```bash
cd /opt/zonyx/app
git status --short
git fetch origin
git log --oneline HEAD..origin/main
git rev-parse HEAD
```

При локальных правках остановись. Сохрани текущий commit и бэкап рабочей БД (`sudo /usr/local/sbin/zonyx-backup` в production), проверь изменения схемы. В окно обслуживания:

```bash
sudo systemctl stop zonyx-{web,bot,scheduler,api}
git pull --ff-only
/opt/zonyx/venv/bin/python -m pip install -r /opt/zonyx/app/requirements.txt
/opt/zonyx/venv/bin/python -m pip check
zpy -m unittest discover -s tests -v
```

Только если всё успешно — инициализация схемы и запуск как в разделе 13. Не повторяй seed_server или публикацию документов без необходимости. При ошибке не запускай старый код на несовместимой новой схеме: восстанови предыдущую версию и совместимую БД из копии на отдельном стенде, проверь их до переключения.

## 15. Если что-то не работает

```bash
sudo systemctl status zonyx-{api,web,bot,scheduler} --no-pager
sudo journalctl -u zonyx-api -u zonyx-web -u zonyx-bot -u zonyx-scheduler --since '15 minutes ago' --no-pager
sudo nginx -t
sudo certbot certificates
df -h
```

Не отправляй вывод целиком: скрывай токены, конфиги, ID, адреса панелей и пути входа.

| Симптом | Проверить |
|---|---|
| 502 | Сначала /health на 8000, затем / на 8001, затем nginx. |
| Сайт есть, вход завис | Один процесс бота, верный username без @, новый токен, та же вкладка браузера, время VPS. |
| 401 между сервисами | Все запущены из /opt/zonyx/app, читают один .env, совпадает CORE_API_SERVICE_KEY. |
| 403 при отправке формы | SITE_BASE_URL должен точно совпасть с Origin, без www, порта и слеша, если сайт на 443. |
| Сбой кабинета в демо | Проверь числовой DEMO_TELEGRAM_IDS и перезапусти все четыре процесса. |
| Нет доступных серверов | Панели зарегистрированы в текущей БД, сертификаты и inbound верны. |
| Оплачено, но активация не завершена | Проверь scheduler, статус заказа, доступ API к панелям, не плати повторно. |
| В Happ нет стран | Убедись, что сайт получает X-HWID, клиент активен на нодах, домен подписки направлен на web, а не на 3x-ui. |
| Не запускается после правки .env | Проверь права файла, значения режима и разные длинные ключи. Перезапусти все службы. |

Отдельный поддомен или порт 2096 для подписок не обязателен. Если он нужен, настрой второй HTTPS listener и сертификат по HAPP.md, оставив основной сайт на 443.
