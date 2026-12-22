import enum
import uuid
from datetime import datetime

from sqlalchemy import BigInteger, Boolean, DateTime, Enum, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def _uuid() -> str:
    return str(uuid.uuid4())


class DeviceStatus(str, enum.Enum):
    ACTIVE = "active"
    EXPIRED = "expired"
    BLOCKED = "blocked"


class BillingStatus(str, enum.Enum):
    ACTIVE = "active"
    OVERDUE = "overdue"
    FROZEN = "frozen"


class OrderStatus(str, enum.Enum):
    PENDING = "pending"
    PAID = "paid"
    FAILED = "failed"
    EXPIRED = "expired"
    REFUNDED = "refunded"
    CHARGEBACK = "chargeback"


class LegalDocType(str, enum.Enum):
    PRIVACY_POLICY = "privacy_policy"
    TERMS_OF_SERVICE = "terms_of_service"


class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    telegram_id: Mapped[int | None] = mapped_column(BigInteger, unique=True, nullable=True, index=True)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    phone: Mapped[str | None] = mapped_column(String(32), unique=True, nullable=True)
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)

    # Согласие с политикой / офертой
    terms_accepted_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    terms_version: Mapped[int] = mapped_column(Integer, default=0)

    # Реферальная программа. Поле nullable для совместимости со старыми БД:
    # init_db() заполнит коды уже существующим пользователям.
    referral_code: Mapped[str | None] = mapped_column(String(16), unique=True, nullable=True, index=True)
    referred_by_user_id: Mapped[str | None] = mapped_column(
        ForeignKey("users.id"), nullable=True, index=True
    )

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    devices: Mapped[list["Device"]] = relationship(back_populates="user")
    billing_account: Mapped["BillingAccount"] = relationship(back_populates="user", uselist=False)
    orders: Mapped[list["Order"]] = relationship(back_populates="user")
    notifications: Mapped[list["UserNotification"]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )


class Server(Base):
    """
    Нода 3x-ui. Изначально одна, дальше будешь добавлять ещё — каждая новая
    active (is_active=True) запись участвует в подписках. Для уже заведённых
    устройств новый сервер подключается отдельной идемпотентной provisioning
    командой, которая создаёт недостающие DeviceServerAccess.
    """

    __tablename__ = "servers"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    name: Mapped[str] = mapped_column(String(100))  # например "Германия", "Нидерланды" — покажем в боте/на сайте
    api_base_url: Mapped[str] = mapped_column(String(255))
    username: Mapped[str] = mapped_column(String(100))
    password_encrypted: Mapped[str] = mapped_column(String(255))
    inbound_id: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    server_accesses: Mapped[list["DeviceServerAccess"]] = relationship(back_populates="server")


class Device(Base):
    """
    "Устройство" = слот подписки пользователя (например "iPhone Ани"), НЕ
    привязан к конкретному серверу напрямую. Один Device даёт доступ сразу
    ко ВСЕМ активным серверам через связанные DeviceServerAccess — это и
    есть система "подписка = доступ к N серверам" из требования.
    Тариф считается по количеству Device, а не по количеству серверов —
    сколько бы серверов ни было, цена не меняется.
    """

    __tablename__ = "devices"
    deleting: Mapped[bool] = mapped_column(Boolean, default=False)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)

    label: Mapped[str] = mapped_column(String(100))  # например "iPhone Ани"
    status: Mapped[DeviceStatus] = mapped_column(Enum(DeviceStatus), default=DeviceStatus.ACTIVE)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    user: Mapped["User"] = relationship(back_populates="devices")
    server_accesses: Mapped[list["DeviceServerAccess"]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )


class DeviceServerAccess(Base):
    """
    Конкретный VPN-клиент на конкретном сервере для конкретного Device.
    При создании Device мы создаём по одной такой записи на каждый активный
    Server (см. devices.py). Продление/блокировка проходят по всем записям
    данного Device сразу — пользователь либо имеет доступ ко всем серверам
    подписки, либо ни к одному (просрочка блокирует всё разом).
    """

    __tablename__ = "device_server_access"
    __table_args__ = (UniqueConstraint("device_id", "server_id", name="uq_device_server_access"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    device_id: Mapped[str] = mapped_column(ForeignKey("devices.id"), index=True)
    server_id: Mapped[str] = mapped_column(ForeignKey("servers.id"), index=True)

    xui_client_uuid: Mapped[str] = mapped_column(String(36))  # uuid клиента внутри 3x-ui
    xui_client_email: Mapped[str] = mapped_column(String(64))  # используется в URL update/del у 3x-ui!
    xui_raw_client: Mapped[str] = mapped_column(Text)  # полный JSON клиента — нужен для update (see xui_client.py)
    vpn_link: Mapped[str] = mapped_column(Text)  # готовая ссылка vless://... для подключения к ЭТОМУ серверу

    status: Mapped[DeviceStatus] = mapped_column(Enum(DeviceStatus), default=DeviceStatus.ACTIVE)

    device: Mapped["Device"] = relationship(back_populates="server_accesses")
    server: Mapped["Server"] = relationship(back_populates="server_accesses")


class BillingAccount(Base):
    """
    Один лицевой счёт на пользователя. Цена пересчитывается от количества
    активных устройств: 1-е устройство — price_first_device,
    каждое следующее — price_extra_device.
    """

    __tablename__ = "billing_accounts"
    limit_blocked: Mapped[bool] = mapped_column(Boolean, default=False)
    admin_blocked: Mapped[bool] = mapped_column(Boolean, default=False)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), unique=True)

    active_devices_count: Mapped[int] = mapped_column(Integer, default=0)
    monthly_price: Mapped[int] = mapped_column(Integer, default=0)  # в рублях, пересчитывается перед списанием
    balance_rub: Mapped[int] = mapped_column(Integer, default=0)  # внутренний баланс пользователя
    auto_renew: Mapped[bool] = mapped_column(Boolean, default=False)
    next_billing_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    status: Mapped[BillingStatus] = mapped_column(Enum(BillingStatus), default=BillingStatus.ACTIVE)

    user: Mapped["User"] = relationship(back_populates="billing_account")


class Order(Base):
    __tablename__ = "orders"
    activation_pending: Mapped[bool] = mapped_column(Boolean, default=False)
    provider_test: Mapped[bool] = mapped_column(Boolean, default=False)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)

    amount: Mapped[int] = mapped_column(Integer)  # в рублях
    provider: Mapped[str] = mapped_column(String(50), default="rollypay")
    purpose: Mapped[str] = mapped_column(String(32), default="subscription")
    provider_order_id: Mapped[str | None] = mapped_column(String(100), unique=True, nullable=True, index=True)
    payment_url: Mapped[str | None] = mapped_column(Text, nullable=True)

    status: Mapped[OrderStatus] = mapped_column(Enum(OrderStatus), default=OrderStatus.PENDING)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="orders")


class BalanceTransaction(Base):
    """Аудит движения внутреннего баланса в рублях.

    amount положительный для зачисления и отрицательный для списания.
    external_key делает обработку вебхуков и повторных запусков шедулера
    идемпотентной.
    """

    __tablename__ = "balance_transactions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    amount: Mapped[int] = mapped_column(Integer)
    kind: Mapped[str] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(String(255))
    external_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LegalDocument(Base):
    """Политика конфиденциальности / пользовательское соглашение с версионированием."""

    __tablename__ = "legal_documents"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    type: Mapped[LegalDocType] = mapped_column(Enum(LegalDocType))
    version: Mapped[int] = mapped_column(Integer)
    content_markdown: Mapped[str] = mapped_column(Text)
    published_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)


class AdminAuditLog(Base):
    """Лог ручных действий администратора (продлил/заблокировал/поменял тариф и т.д.)."""

    __tablename__ = "admin_audit_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    admin_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"))
    action: Mapped[str] = mapped_column(String(255))
    target_user_id: Mapped[str | None] = mapped_column(ForeignKey("users.id"), nullable=True)
    details: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class NewsPost(Base):
    """Новости/акции для сайта (и опционально дублируются рассылкой в бота)."""

    __tablename__ = "news_posts"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    title: Mapped[str] = mapped_column(String(255))
    content_markdown: Mapped[str] = mapped_column(Text)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class BroadcastLog(Base):
    """История рассылок в Telegram — что, когда и с каким результатом отправили."""

    __tablename__ = "broadcast_log"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    text: Mapped[str] = mapped_column(Text)
    sent_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class SharedProfile(Base):
    __tablename__ = 'shared_profiles'
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), primary_key=True)
    token: Mapped[str] = mapped_column(String(40), unique=True)


class Binding(Base):
    __tablename__ = 'happ_bindings'
    __table_args__ = (UniqueConstraint('user_id', 'fingerprint'),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    fingerprint: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(100))
    slot: Mapped[str | None] = mapped_column(ForeignKey('devices.id'), unique=True, nullable=True)
    removed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class Ticket(Base):
    __tablename__ = 'support_tickets'
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[str] = mapped_column(ForeignKey('users.id'), index=True)
    source: Mapped[str] = mapped_column(String(12))
    message: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(16), default='new', index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class LoginToken(Base):
    """Одноразовый токен входа на сайт через бота (deep link ?start=login_<token>)."""
    __tablename__ = "login_tokens"

    token: Mapped[str] = mapped_column(String(64), primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    expires_at: Mapped[datetime] = mapped_column(DateTime)
    claimed_user_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    consumed: Mapped[bool] = mapped_column(Boolean, default=False)


class ReferralReward(Base):
    """Одноразовое вознаграждение за первую успешную оплату приглашённого."""

    __tablename__ = "referral_rewards"
    __table_args__ = (UniqueConstraint("referred_user_id", name="uq_referral_rewards_referred_user"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    referrer_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    referred_user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    source_order_id: Mapped[str | None] = mapped_column(ForeignKey("orders.id"), nullable=True)
    referrer_amount: Mapped[int] = mapped_column(Integer, default=100)
    referred_amount: Mapped[int] = mapped_column(Integer, default=50)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserNotification(Base):
    """Уведомление в кабинете; Telegram доставка помечается отдельно."""

    __tablename__ = "user_notifications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(64))
    title: Mapped[str] = mapped_column(String(255))
    message: Mapped[str] = mapped_column(Text)
    dedupe_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    read_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    telegram_sent_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)

    user: Mapped["User"] = relationship(back_populates="notifications")
