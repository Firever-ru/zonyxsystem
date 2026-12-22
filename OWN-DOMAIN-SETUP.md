# Отдельный домен (zonyxvpn.com / .ru) — стандартный вариант, без портов

Этот вариант — если покупаешь отдельный нормальный домен под сайт
(`zonyxvpn.com`, `zonyxvpn.ru` или любой другой), никак не связанный с
доменом 3x-ui (у тебя 3x-ui остаётся на `zonyxvpn.duckdns.org` как есть,
это отдельная инфраструктура — сайт и Core API вообще не обязаны стоять
на одном сервере с 3x-ui).

Люди заходят просто на `https://zonyxvpn.com` — без портов, стандартный
HTTPS (443). Это заменяет **и** раздел 9 в `DEPLOYMENT.md`, **и** весь
`SINGLE-DOMAIN-SETUP.md` — используй именно эту инструкцию, если домен
отдельный. Остальные разделы `DEPLOYMENT.md` (1–8, 10–15) выполняются как
есть, без изменений — они не зависят от того, какой у тебя домен.

---

## 1. Покупка домена

Не имеет значения, где покупать — `.com` обычно через Namecheap/Reg.ru/
Cloudflare Registrar, `.ru` — через Reg.ru или другого аккредитованного
регистратора Ru-Center. Требований к регистратору для этого проекта нет,
только не забудь потом привязать DNS.

## 2. DNS — направляем домен на сервер

У регистратора (или в панели DNS-провайдера, если DNS у Cloudflare) создай
**A-запись**:

```
Тип: A
Имя: @  (или пусто — означает "корень домена", т.е. сам zonyxvpn.com)
Значение: IP-адрес твоего VPS (того, где будут Core API/бот/сайт)
TTL: можно оставить по умолчанию
```

Если хочешь, чтобы работал ещё и `www.zonyxvpn.com` — добавь вторую запись:
```
Тип: CNAME
Имя: www
Значение: zonyxvpn.com
```

DNS распространяется не мгновенно (от нескольких минут до нескольких
часов). Проверить, что запись уже видна:
```bash
dig zonyxvpn.com +short
```
Должен вернуться IP твоего сервера.

## 3. Firewall

```bash
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
```
(это уже должно быть сделано по разделу 1 `DEPLOYMENT.md` — просто
убедись, что порты открыты именно на **этом** сервере, если он отдельный
от 3x-ui-ноды)

## 4. Nginx — один конфиг, путевой роутинг на Core API

```bash
sudo nano /etc/nginx/sites-available/zonyxvpn
```

```nginx
server {
    listen 80;
    server_name zonyxvpn.com www.zonyxvpn.com;

    # Вебхук RollyPay идёт напрямую в Core API — отдельный путь на том же домене,
    # чтобы не заводить отдельный поддомен ради одного эндпоинта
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

```bash
sudo ln -s /etc/nginx/sites-available/zonyxvpn /etc/nginx/sites-enabled/
sudo nginx -t
sudo systemctl reload nginx
```

## 5. SSL — стандартный certbot + nginx-плагин

Раз DNS уже указывает на сервер (проверил на шаге 2) и nginx уже слушает
80 порт с правильным `server_name` — certbot всё сделает сам, включая
редирект с http на https и автопродление:

```bash
sudo certbot --nginx -d zonyxvpn.com -d www.zonyxvpn.com
```
Ответь на вопросы (email, согласие с условиями, "redirect HTTP to HTTPS" —
выбери **да**). Certbot сам допишет `listen 443 ssl` в конфиг.

Проверить автопродление:
```bash
sudo certbot renew --dry-run
```

## 6. `.env`

```bash
SITE_BASE_URL=https://zonyxvpn.com
CORE_API_BASE_URL=http://127.0.0.1:8000   # внутренний адрес, не меняется
```

```bash
sudo systemctl restart vpn-web vpn-bot
```

## 7. Вход через бота

`/setdomain` у @BotFather **не нужен**: сайт ведёт на `t.me/<бот>?start=login_...`.
Убедись, что в `.env` задан `TELEGRAM_BOT_USERNAME` (без @) и бот запущен.

## 8. RollyPay — URL вебхука

```
https://zonyxvpn.com/webhooks/rollypay
```

## 9. Проверка

```bash
curl -s -o /dev/null -w "%{http_code}\n" https://zonyxvpn.com/
# 200

curl -s -o /dev/null -w "%{http_code}\n" https://zonyxvpn.com/webhooks/rollypay -X POST
# 400 — это ожидаемо (нет заголовков подписи), значит запрос дошёл до Core API
```

Открой `https://zonyxvpn.com` в браузере — должен открыться лендинг,
"Войти через Telegram" должен показывать сам виджет (не ошибку).

## 10. Итоговая ссылка для пользователей

```
https://zonyxvpn.com/sub/c28x2ptcogf2tt5d
```
Без портов, без технических деталей — именно так, как ты и хотел.

---

## Что не меняется

- 3x-ui как была на `zonyxvpn.duckdns.org:2053`, так и остаётся — этот
  документ её не касается вообще, домен сайта и домен 3x-ui никак не
  связаны и не обязаны совпадать.
- Всё остальное поведение (мультисервер, subscription-ссылка со всеми
  серверами сразу, бот, админка) — без изменений, см. `README.md`.
