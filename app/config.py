from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Централизованные настройки приложения.
    Значения берутся из .env (см. .env.example) или переменных окружения.
    """

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # База данных
    database_url: str = "sqlite+aiosqlite:///./local.db"

    # 3x-ui (первый / дефолтный сервер; остальные серверы позже переедут в таблицу servers)
    xui_base_url: str = ""
    xui_username: str = ""
    xui_password: str = ""
    xui_inbound_id: int = 1

    # Тарифы
    price_first_device: int = 100
    price_extra_device: int = 80

    subscription_base_url: str = ''
    demo_payments: bool = False
    demo_telegram_ids: str = ''
    demo_database_url: str = 'sqlite+aiosqlite:///./zonyx-demo.db'

    # RollyPay
    rollypay_enabled: bool = False
    rollypay_test_mode: bool = False
    rollypay_test_telegram_ids: str = ''
    rollypay_api_key: str = ""
    rollypay_secret: str = ""
    rollypay_webhook_secret: str = ""
    rollypay_base_url: str = "https://rollypay.io"
    rollypay_callback_url: str = ""  # публичный HTTPS URL, например https://site.example/webhooks/rollypay
    rollypay_webhook_tolerance_seconds: int = 300

    # Telegram
    telegram_bot_token: str = ""
    telegram_bot_username: str = ""  # без @, нужен для deep-link входа и реферальных ссылок
    core_api_base_url: str = "http://localhost:8000"
    core_api_service_key: str = ""

    # Сайт
    site_base_url: str = "https://your-site.example"  # публичный HTTPS-домен сайта

    # Прочее
    secret_key: str = "dev-secret-change-me"
    environment: str = "development"
    cors_allowed_origins: str = "http://localhost:5173"  # через запятую, для нескольких доменов сайта


settings = Settings()
if settings.rollypay_enabled:
    if settings.demo_payments:
        raise RuntimeError('Disable DEMO_PAYMENTS before enabling RollyPay')
    if any(not value.strip() or value.strip() in {'change_me', 'rpk_live_change_me'} for value in (
        settings.rollypay_api_key, settings.rollypay_webhook_secret
    )) or not settings.rollypay_callback_url.startswith('https://'):
        raise RuntimeError('RollyPay requires real API key, webhook secret and HTTPS callback URL')
    if settings.rollypay_test_mode and not settings.rollypay_test_telegram_ids.strip():
        raise RuntimeError('Sandbox mode requires ROLLYPAY_TEST_TELEGRAM_IDS')
if settings.demo_payments:
    if settings.environment != 'demo' or not settings.demo_telegram_ids.strip():
        raise RuntimeError('Demo requires ENVIRONMENT=demo and DEMO_TELEGRAM_IDS')
    if not settings.demo_database_url.endswith('zonyx-demo.db') or settings.database_url == settings.demo_database_url:
        raise RuntimeError('Separate demo database required')
    settings.database_url = settings.demo_database_url
    settings.rollypay_webhook_secret = ''
    settings.rollypay_api_key = ''
elif settings.environment == 'demo' or settings.database_url.endswith('zonyx-demo.db'):
    raise RuntimeError('Do not use the demo database for real payments')
if settings.environment.lower() == 'production':
    if (len(settings.secret_key) < 32 or len(settings.core_api_service_key) < 32
            or settings.secret_key == settings.core_api_service_key
            or settings.core_api_service_key.startswith('generate-a-long-')
            or not settings.site_base_url.startswith('https://') or '.example' in settings.site_base_url):
        raise RuntimeError('Configure HTTPS SITE_BASE_URL and separate random SECRET_KEY and CORE_API_SERVICE_KEY')

if settings.subscription_base_url and not settings.subscription_base_url.startswith('https://'):
    raise RuntimeError('SUBSCRIPTION_BASE_URL must use HTTPS')
