"""
Клиент RollyPay — по официальной документации https://docs.rollypay.io/

Base URL: https://rollypay.io, все эндпоинты под /api/v1.
Аутентификация: заголовки X-API-Key (ключ кассы) и X-Nonce (уникальный uuid
на каждый запрос — защита от повторного использования).
Подпись вебхука: HMAC-SHA256 от строки `{timestamp}.{raw_body}` на
signing_secret, сверяется с заголовком X-Signature (плюс X-Timestamp).
"""

from __future__ import annotations

import hashlib
import hmac
import time
import uuid

import httpx

from app.config import settings

class RollyPayError(Exception):
    pass


class RollyPayClient:
    def __init__(self):
        if not settings.rollypay_enabled:
            raise RollyPayError('RollyPay is disabled')
        self._http = httpx.AsyncClient(
            base_url=settings.rollypay_base_url.rstrip("/"),
            timeout=20.0,
            headers={"X-API-Key": settings.rollypay_api_key, "Content-Type": "application/json"},
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def create_payment(
        self,
        order_id: str,
        amount_rub: int,
        description: str,
        success_redirect_url: str,
        fail_redirect_url: str,
    ) -> dict:
        """
        POST /api/v1/payments — создаёт платёж, возвращает pay_url для редиректа клиента.
        amount передаётся строкой с двумя знаками после запятой, как требует API.
        """
        payload = {
            "amount": f"{amount_rub:.2f}",
            "payment_currency": "RUB",
            "payment_method": "sbp",
            "order_id": order_id,
            "description": description,
            "success_redirect_url": success_redirect_url,
            "fail_redirect_url": fail_redirect_url,
        }
        if settings.rollypay_test_mode:
            payload['test'] = True
        if settings.rollypay_callback_url:
            payload["callback_url"] = settings.rollypay_callback_url
        resp = await self._http.post(
            "/api/v1/payments",
            json=payload,
            headers={"X-Nonce": str(uuid.uuid4())},
        )
        try:
            data = resp.json()
        except ValueError as exc:
            raise RollyPayError(
                f"RollyPay вернул не-JSON ответ ({resp.status_code}): {resp.text[:300]}"
            ) from exc
        if resp.status_code >= 400:
            raise RollyPayError(f"Ошибка создания платежа RollyPay: {data}")

        return {
            "payment_url": data["pay_url"],
            "provider_order_id": data["payment_id"],
        }

    async def get_payment(self, payment_id: str) -> dict:
        """GET /api/v1/payments/{paymentID} — для сверки статуса вручную, если понадобится."""
        resp = await self._http.get(f"/api/v1/payments/{payment_id}", headers={"X-Nonce": str(uuid.uuid4())})
        try:
            data = resp.json()
        except ValueError as exc:
            raise RollyPayError(
                f"RollyPay вернул не-JSON ответ ({resp.status_code}): {resp.text[:300]}"
            ) from exc
        if resp.status_code >= 400:
            raise RollyPayError(f"Ошибка получения платежа RollyPay: {data}")
        return data

    @staticmethod
    def verify_webhook_signature(raw_body: bytes, timestamp: str, signature: str) -> bool:
        """
        Подпись = HMAC-SHA256(signing_secret, f"{timestamp}.{raw_body}"), сверяется
        с заголовком X-Signature. Обязательна проверка перед обработкой колбэка.
        """
        try:
            timestamp_value = int(timestamp)
        except (TypeError, ValueError):
            return False

        # Защищает от повторной отправки старого, пусть даже корректно
        # подписанного, вебхука. В тестах можно выставить 0, чтобы отключить
        # ограничение времени.
        tolerance = settings.rollypay_webhook_tolerance_seconds
        if tolerance > 0 and abs(int(time.time()) - timestamp_value) > tolerance:
            return False

        if settings.rollypay_webhook_secret in ('', 'change_me'):
            return False
        message = timestamp.encode() + b"." + raw_body
        expected = hmac.new(settings.rollypay_webhook_secret.encode(), message, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected, signature)
