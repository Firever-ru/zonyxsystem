from collections.abc import AsyncGenerator
import uuid

from sqlalchemy import inspect, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(settings.database_url, echo=(settings.environment == "development"))

async_session_maker = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)


class Base(DeclarativeBase):
    """Базовый класс для всех ORM-моделей."""

    pass


async def get_db() -> AsyncGenerator[AsyncSession, None]:
    """FastAPI-зависимость: выдаёт сессию БД на время запроса."""
    async with async_session_maker() as session:
        yield session


async def init_db() -> None:
    """
    Создаёт таблицы, если их ещё нет.
    Для продакшена лучше использовать Alembic-миграции, но для старта/разработки
    этого достаточно, чтобы сразу поднять проект без лишних шагов.
    """
    from app import models  # register tables for standalone CLI usage
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # create_all() не добавляет новые столбцы в уже существующие таблицы.
        # Этот небольшой idempotent upgrade нужен для перехода с MVP-схемы на
        # баланс/автопродление без ручного удаления рабочей базы.
        await conn.run_sync(_ensure_incremental_schema)


def _ensure_incremental_schema(connection) -> None:
    additions = {
        "users": {
            "referral_code": "VARCHAR(16)",
            "referred_by_user_id": "VARCHAR(36)",
        },
        "devices": {"deleting": "BOOLEAN NOT NULL DEFAULT FALSE"},
        "billing_accounts": {
            "limit_blocked": "BOOLEAN NOT NULL DEFAULT FALSE",
            "admin_blocked": "BOOLEAN NOT NULL DEFAULT FALSE",
            "balance_rub": "INTEGER NOT NULL DEFAULT 0",
            "auto_renew": "BOOLEAN NOT NULL DEFAULT FALSE",
        },
        "orders": {
            "provider_test": "BOOLEAN NOT NULL DEFAULT FALSE",
            "activation_pending": "BOOLEAN NOT NULL DEFAULT FALSE",
            "purpose": "VARCHAR(32) NOT NULL DEFAULT 'subscription'",
        },
    }

    inspector = inspect(connection)
    for table_name, columns in additions.items():
        if table_name not in inspector.get_table_names():
            continue
        existing = {column["name"] for column in inspector.get_columns(table_name)}
        for column_name, definition in columns.items():
            if column_name not in existing:
                connection.execute(
                    text(f'ALTER TABLE "{table_name}" ADD COLUMN "{column_name}" {definition}')
                )

    # Старым пользователям нужен код для реферальной ссылки. Уникальный индекс
    # разрешает несколько NULL, поэтому его можно создать до заполнения строк.
    # Legacy manual blocks did not have their own flag. Keep them for review.
    if ('billing_accounts' in inspector.get_table_names() and 'devices' in inspector.get_table_names()
            and 'admin_blocked' not in {c['name'] for c in inspector.get_columns('billing_accounts')}):
        connection.execute(text("""UPDATE billing_accounts SET admin_blocked = TRUE
            WHERE status='ACTIVE' AND user_id IN (SELECT user_id FROM devices WHERE status='BLOCKED')"""))

    if "users" in inspector.get_table_names():
        connection.execute(
            text(
                'CREATE UNIQUE INDEX IF NOT EXISTS "ix_users_referral_code" '
                'ON "users" ("referral_code")'
            )
        )
        rows = connection.execute(
            text('SELECT "id" FROM "users" WHERE "referral_code" IS NULL OR "referral_code" = \'\'')
        ).fetchall()
        for (user_id,) in rows:
            code = uuid.uuid4().hex[:10].upper()
            connection.execute(
                text('UPDATE "users" SET "referral_code" = :code WHERE "id" = :user_id'),
                {"code": code, "user_id": user_id},
            )

    # Защита от дубликатов provisioning на существующих базах, созданных до
    # появления UniqueConstraint в ORM-модели.
    if "device_server_access" in inspector.get_table_names():
        connection.execute(
            text(
                'CREATE UNIQUE INDEX IF NOT EXISTS "uq_device_server_access" '
                'ON "device_server_access" ("device_id", "server_id")'
            )
        )
