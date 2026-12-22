# Один домен (DuckDNS), без покупки второго домена

Этот вариант — если у тебя уже есть `zonyxvpn.duckdns.org` (или любой
другой домен) для 3x-ui, и ты не хочешь заводить отдельный домен под сайт.
Разворачиваем сайт **на том же домене, на отдельном порту** — итоговая
subscription-ссылка будет выглядеть как в твоём примере:
```
https://zonyxvpn.duckdns.org:2096/sub/c28x2ptcogf2tt5d
```

Это делается **вместо** раздела 9 ("Nginx + SSL") в `DEPLOYMENT.md` — там
был вариант с двумя отдельными доменами, здесь — вариант с одним доменом
и портами. Остальные разделы `DEPLOYMENT.md` (1–8, 10–15) выполняются как
есть, без изменений.

Занятые порты на сервере на этот момент: `2053` — панель 3x-ui, `443` —
VLESS-инбаунд. Возьмём `2096` под сайт (dashboard + `/sub/`) и `2097` —
условно для webhook Core API (или, что проще и надёжнее — объединим их на
одном порту `2096` через пути, как показано ниже; так у тебя будет всего
**один** дополнительный порт наружу вместо двух).

---

## 1. Получаем SSL-сертификат для домена

DuckDNS-домен — обычный домен, Let's Encrypt прекрасно с ним работает.
Порт 80 на этот момент должен быть свободен (3x-ui его не занимает —
панель на 2053, инбаунд на 443):

```bash
sudo systemctl stop nginx 2>/dev/null   # если уже стоит и слушает 80 — временно останавливаем
sudo certbot certonly --standalone -d zonyxvpn.duckdns.org
```

Сертификат появится в `/etc/letsencrypt/live/zonyxvpn.duckdns.org/`.
Автопродление уже настроено пакетом certbot (`systemctl status certbot.timer`),
но так как порт 80 будет постоянно занят nginx (см. ниже), certbot нужно
будет либо продлевать через nginx-плагин (`certbot --nginx`, см. вариант
ниже), либо временно останавливать nginx раз в 3 месяца. Проще сразу
поставить certbot с nginx-плагином:

```bash
sudo apt install -y python3-certbot-nginx
```
(дальше используем `certbot --nginx`, он сам продлевает без остановки nginx)

## 2. Устанавливаем и настраиваем nginx

```bash
sudo apt install -y nginx
```

Создаём конфиг:
```bash
sudo nano /etc/nginx/sites-available/zonyxvpn
```

```nginx
server {
    listen 2096 ssl;
    server_name zonyxvpn.duckdns.org;

    ssl_certificate     /etc/letsencrypt/live/zonyxvpn.duckdns.org/fullchain.pem;
    ssl_certificate_key /etc/letsencrypt/live/zonyxvpn.duckdns.org/privkey.pem;

    # Вебхук RollyPay идёт напрямую в Core API — отдельный путь на том же порту,
    # чтобы не открывать наружу ещё один порт
    location /webhooks/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

    # Всё остальное (сайт, /sub/, /login, /dashboard, /admin) — на сайт
    location / {
        proxy_pass http://127.0.0.1:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
    }
}
```

Включаем:
```bash
sudo ln -s /etc/nginx/sites-available/zonyxvpn /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl restart nginx
```

Если на шаге 1 останавливал nginx для `certonly --standalone` — теперь он
уже слушает 2096, а не 80, так что конфликта с certbot по 80 порту при
следующем продлении не будет (плагин `--nginx` умеет продлевать "на лету"
через уже работающий nginx, временно добавляя challenge-location).

## 3. Открываем порт в firewall

```bash
sudo ufw allow 2096/tcp
```
Порт 80 наружу открывать **не обязательно** постоянно — он нужен только в
момент первого выпуска сертификата. Если хочешь, чтобы автопродление
работало без твоего участия, оставь его тоже открытым:
```bash
sudo ufw allow 80/tcp
```

## 4. Правим `.env`

```bash
SITE_BASE_URL=https://zonyxvpn.duckdns.org:2096
CORE_API_BASE_URL=http://127.0.0.1:8000   # внутренний адрес — не меняется, бот и сайт стучатся напрямую по локалхосту
```

Перезапускаем сайт и бота, чтобы подхватили новый `SITE_BASE_URL`:
```bash
sudo systemctl restart vpn-web vpn-bot
```

## 5. Вход через бота

`/setdomain` не нужен: порт сайта на вход не влияет. Достаточно `TELEGRAM_BOT_USERNAME` в `.env`.

## 6. RollyPay — URL вебхука

В личном кабинете RollyPay укажи:
```
https://zonyxvpn.duckdns.org:2096/webhooks/rollypay
```

## 7. Проверка

```bash
curl -s https://zonyxvpn.duckdns.org:2096/health
```
Это должно **не сработать** (у сайта `web/main.py` нет `/health`, он есть
только в Core API) — а вот через путь `/webhooks/` можно проверить, что
проксирование до Core API работает:
```bash
curl -s -o /dev/null -w "%{http_code}\n" https://zonyxvpn.duckdns.org:2096/webhooks/rollypay -X POST
# ожидаем 400 (нет заголовков подписи) — значит запрос ДОШЁЛ до Core API, это и есть цель проверки
```

Открой в браузере `https://zonyxvpn.duckdns.org:2096/` — должен открыться
лендинг сайта.

## 8. Как это выглядит для пользователя в итоге

1. Заходит на `https://zonyxvpn.duckdns.org:2096`, жмёт "Войти через Telegram".
2. В кабинете жмёт "Добавить устройство".
3. Получает ссылку вида `https://zonyxvpn.duckdns.org:2096/sub/c28x2ptcogf2tt5d`.
4. Вставляет её в v2rayNG/Hiddify/NekoBox как **подписку** (не как отдельный
   сервер) — приложение само подтянет из неё конфиги со всех активных
   серверов (сейчас 1, после добавления второго — станет 2, и оба появятся
   в этой же ссылке без каких-либо действий пользователя).
5. Внутри приложения пользователь видит список серверов (обычно по имени
   инбаунда/тегу) и переключается между ними как обычно — это стандартная
   функция самих VPN-клиентов, отдельно её реализовывать не нужно.

Если хочешь, чтобы сервера в приложении подписывались понятными именами
("Германия", "Нидерланды") вместо технических тегов — это настраивается
через поле `remark` инбаунда в самой 3x-ui на каждом сервере (см.
`3XUI-SETUP.md`, раздел 1.4) — можешь задать его при создании инбаунда.
