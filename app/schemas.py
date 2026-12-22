from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import BillingStatus, DeviceStatus, LegalDocType, OrderStatus


# ---------- Users ----------
class UserCreate(BaseModel):
    telegram_id: int | None = None
    email: str | None = None
    phone: str | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    telegram_id: int | None
    email: str | None
    phone: str | None
    is_admin: bool
    terms_accepted_at: datetime | None
    terms_version: int
    referral_code: str | None
    created_at: datetime


class AcceptTermsRequest(BaseModel):
    user_id: str
    version: int


# ---------- Devices ----------
class DeviceCreate(BaseModel):
    user_id: str
    label: str


class ServerAccessOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    server_id: str
    vpn_link: str
    status: DeviceStatus


class DeviceOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    label: str
    status: DeviceStatus
    created_at: datetime
    server_accesses: list[ServerAccessOut] = []


# ---------- Servers ----------
class ServerOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    is_active: bool


# ---------- News ----------
class NewsPostCreate(BaseModel):
    admin_user_id: str
    title: str
    content_markdown: str
    is_published: bool = True


class NewsPostOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    content_markdown: str
    is_published: bool
    created_at: datetime


# ---------- Broadcast ----------
class BroadcastTargetsOut(BaseModel):
    telegram_ids: list[int]


class BroadcastLogCreate(BaseModel):
    admin_user_id: str
    text: str
    sent_count: int
    failed_count: int


# ---------- Billing ----------
class BillingAccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    active_devices_count: int
    monthly_price: int
    next_billing_date: datetime | None
    status: BillingStatus
    balance_rub: int
    auto_renew: bool
    limit_blocked: bool
    admin_blocked: bool
    activation_pending: bool = False
    online_payments_available: bool = False
    referral_code: str | None = None


class TopUpRequest(BaseModel):
    user_id: str
    amount: int = Field(ge=50, le=100_000)
    success_redirect_url: str
    fail_redirect_url: str


class BillingSettingsUpdate(BaseModel):
    user_id: str
    auto_renew: bool


class ReferralApplyRequest(BaseModel):
    code: str = Field(min_length=4, max_length=16)


class UserNotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    kind: str
    title: str
    message: str
    created_at: datetime
    read_at: datetime | None


# ---------- Orders ----------
class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    user_id: str
    amount: int
    provider: str
    purpose: str
    payment_url: str | None
    status: OrderStatus
    created_at: datetime
    paid_at: datetime | None


# ---------- Legal documents ----------
class LegalDocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: LegalDocType
    version: int
    content_markdown: str
    published_at: datetime
    is_current: bool


class LegalDocumentCreate(BaseModel):
    admin_user_id: str
    type: LegalDocType
    content_markdown: str
