"""Pydantic v2 request and response schemas for Kopibara (Shop, Store, Analytics)."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


PaymentMethod = Literal["SALDO_KOPIBARA", "QRIS_KOPIBARA", "VA_KOPIBARA"]
OrderStatus = Literal["PAID", "PACKED", "SHIPPED", "DELIVERED"]
ShippingStatus = Literal["PICKUP", "IN_TRANSIT", "DELIVERED"]
CourierCode = Literal["JNE", "SICEPAT", "ANTERAJA"]
SenderRole = Literal["buyer", "seller"]
NotificationCategory = Literal["stock", "approval", "chat", "error", "order"]
NotificationSeverity = Literal["info", "warning", "error"]


class ProductCreateRequest(BaseModel):
    """Payload for store staff adding a new product with polymorphic JSONB specs."""

    seller_id: str | None = Field(default=None, min_length=2, max_length=64)
    sku: str | None = Field(default=None, max_length=40)
    category: str | None = Field(default=None, max_length=80)
    is_core: bool = False
    name: str = Field(..., min_length=2, max_length=180)
    description: str = Field(..., min_length=5, max_length=2000)
    price: int = Field(..., gt=0)
    original_price: int | None = Field(default=None, gt=0)
    stock: int = Field(..., ge=0, le=100000)
    image_url: str = Field(default="", max_length=4000)
    tags: list[str] = Field(default_factory=list)
    specs: dict[str, Any] = Field(default_factory=dict)

    @field_validator("seller_id", "sku", "category", "name", "description", "image_url", mode="before")
    @classmethod
    def strip_text(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class ProductUpdateRequest(BaseModel):
    """Payload for updating product price, stock, category, specs, or active status."""

    name: str | None = Field(default=None, min_length=2, max_length=180)
    description: str | None = Field(default=None, min_length=5, max_length=2000)
    category: str | None = Field(default=None, max_length=80)
    is_core: bool | None = None
    price: int | None = Field(default=None, gt=0)
    original_price: int | None = Field(default=None, gt=0)
    stock: int | None = Field(default=None, ge=0, le=100000)
    is_active: bool | None = None
    image_url: str | None = Field(default=None, max_length=4000)
    tags: list[str] | None = None
    specs: dict[str, Any] | None = None

    @field_validator("name", "description", "category", "image_url", mode="before")
    @classmethod
    def strip_text(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class CartCheckoutItem(BaseModel):
    """Single item selected for checkout."""

    product_id: str = Field(..., min_length=2, max_length=64)
    qty: int = Field(..., gt=0, le=5000)


class CartCheckoutRequest(BaseModel):
    """Single-branch checkout payload requiring buyer WhatsApp phone for WAHA delivery."""

    buyer_session_id: str = Field(..., min_length=2, max_length=100)
    buyer_name: str = Field(..., min_length=2, max_length=100)
    buyer_phone: str = Field(..., min_length=8, max_length=25)
    buyer_city: str = Field(default="Jakarta", min_length=2, max_length=80)
    buyer_address: str = Field(default="Jl. Kemang Kopi No. 88", max_length=300)
    payment_method: PaymentMethod = "SALDO_KOPIBARA"
    items: list[CartCheckoutItem] = Field(..., min_length=1)

    @field_validator("buyer_session_id", "buyer_name", "buyer_phone", "buyer_city", "buyer_address", mode="before")
    @classmethod
    def strip_strings(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class OrderStatusUpdateRequest(BaseModel):
    """Branch order fulfillment status update (/api/v1/store/orders/{id}/status)."""

    seller_id: str | None = Field(default=None, min_length=2, max_length=64)
    order_status: OrderStatus
    courier_code: CourierCode | None = Field(default=None)

    @field_validator("courier_code", mode="before")
    @classmethod
    def normalize_courier_code(cls, val: Any) -> Any:
        if val is None or (isinstance(val, str) and not val.strip()):
            return None
        return val.strip().upper() if isinstance(val, str) else val


class LogisticsWebhookRequest(BaseModel):
    """External 3PL shipment checkpoint callback (/api/v1/logistics/webhook)."""

    order_id: str = Field(..., min_length=2, max_length=80)
    tracking_number: str = Field(..., min_length=4, max_length=80)
    courier_code: str = Field(default="JNE", min_length=2, max_length=30)
    courier_name: str = Field(default="JNE Regular", min_length=2, max_length=80)
    status: ShippingStatus
    location: str = Field(default="", max_length=200)
    note: str = Field(default="", max_length=500)
    occurred_at: datetime | None = None

    @field_validator(
        "order_id",
        "tracking_number",
        "courier_code",
        "courier_name",
        "location",
        "note",
        mode="before",
    )
    @classmethod
    def clean_text_fields(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val

    @field_validator("courier_code", mode="after")
    @classmethod
    def uppercase_courier_code(cls, val: str) -> str:
        return val.upper() or "JNE"


class ChatThreadStartRequest(BaseModel):
    """Start or fetch a Buyer <-> Branch chat thread."""

    buyer_session_id: str = Field(..., min_length=2, max_length=100)
    buyer_name: str = Field(default="Pelanggan Kopibara", min_length=1, max_length=100)
    buyer_phone: str | None = Field(default=None, max_length=25)
    seller_id: str = Field(..., min_length=2, max_length=64)
    product_id: str | None = Field(default=None, max_length=64)
    initial_message: str | None = Field(default=None, max_length=1000)

    @field_validator("buyer_session_id", "buyer_name", "seller_id", mode="before")
    @classmethod
    def strip_strings(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class BuyerChatMessagesQuery(BaseModel):
    """Query schema enforcing buyer_session_id ownership on thread message reads."""

    buyer_session_id: str = Field(..., min_length=2, max_length=100)
    reader_role: Literal["buyer"] = "buyer"

    @field_validator("buyer_session_id", mode="before")
    @classmethod
    def strip_session(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class BuyerChatMessageCreateRequest(BaseModel):
    """Buyer chat message payload (excludes sender_role so buyers cannot impersonate sellers)."""

    buyer_session_id: str = Field(..., min_length=2, max_length=100)
    sender_name: str = Field(..., min_length=1, max_length=100)
    text: str = Field(..., min_length=1, max_length=2000)

    @field_validator("buyer_session_id", "sender_name", "text", mode="before")
    @classmethod
    def strip_fields(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val


class ChatAttachmentPayload(BaseModel):
    """Structured attachment item for chat messages (product cards or media metadata)."""

    type: Literal["product", "image", "document"]
    product_id: str | None = Field(default=None, max_length=80)
    seller_id: str | None = Field(default=None, max_length=80)
    seller_name: str | None = Field(default=None, max_length=120)
    name: str | None = Field(default=None, max_length=200)
    category: str | None = Field(default=None, max_length=100)
    price: int | None = Field(default=None, ge=0)
    stock: int | None = Field(default=None, ge=0)
    image_url: str | None = Field(default=None, max_length=500)
    url: str | None = Field(default=None, max_length=1000)
    mime_type: str | None = Field(default=None, max_length=120)
    size_bytes: int | None = Field(default=None, ge=0)


class StoreChatMessageCreateRequest(BaseModel):
    """Branch staff reply message payload for /api/v1/store/chat/*."""

    sender_name: str = Field(..., min_length=1, max_length=100)
    text: str = Field(default="", max_length=2000)
    attachments: list[ChatAttachmentPayload] = Field(default_factory=list, max_length=5)

    @field_validator("sender_name", "text", mode="before")
    @classmethod
    def strip_fields(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val

    @model_validator(mode="after")
    def require_text_or_attachment(self) -> "StoreChatMessageCreateRequest":
        if not self.text and not self.attachments:
            raise ValueError("Pesan teks atau lampiran wajib diisi.")
        return self


class ChatMessageCreateRequest(BaseModel):
    """Internal/generic chat message representation."""

    sender_role: SenderRole
    sender_name: str = Field(..., min_length=1, max_length=100)
    text: str = Field(..., min_length=1, max_length=2000)


class AiAssistantRequest(BaseModel):
    """Question sent to Kopibara Tanya Kafi AI Assistant."""

    buyer_session_id: str = Field(default="anon-shop", min_length=2, max_length=100)
    question: str = Field(..., min_length=2, max_length=1000)
    active_branch: str | None = Field(default=None, max_length=60)

    @field_validator("buyer_session_id", "question", mode="before")
    @classmethod
    def strip_ai_fields(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val

    @field_validator("active_branch", mode="before")
    @classmethod
    def normalize_active_branch(cls, val: Any) -> str | None:
        if not isinstance(val, str):
            return None
        cleaned = val.strip()
        if not cleaned or cleaned.upper() == "ALL":
            return None
        return cleaned


class ShopEventRequest(BaseModel):
    """Clickstream / interaction event logged into app.shop_events."""

    event_type: Literal["view", "search", "add_to_cart", "checkout"]
    buyer_session_id: str = Field(..., min_length=2, max_length=100)
    product_id: str | None = None
    seller_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime | None = None


class AnalyticsChatRequest(BaseModel):
    """Business analytics question forwarded to n8n wf_tanya_data."""

    pertanyaan: str = Field(..., min_length=2, max_length=2000)
    session_id: str | None = Field(default=None, max_length=120)
    mode: Literal["text", "voice"] = "text"
    include_audio: bool = False

    @field_validator("pertanyaan", mode="before")
    @classmethod
    def strip_pertanyaan(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val

    @field_validator("session_id", mode="before")
    @classmethod
    def strip_session_id(cls, val: Any) -> Any:
        if isinstance(val, str):
            cleaned = val.strip()
            return cleaned or None
        return val


class AnalyticsChatResponse(BaseModel):
    """Normalized response returned from /api/v1/analytics/chat."""

    status: str
    jawaban: str
    periode: str | None = None
    chart_url: str | None = None
    query_dipakai: Any = None
    audio_mime: str | None = None
    audio_base64: str | None = None
    session_id: str | None = None
    session_title: str | None = None


class AnalyticsVoiceTranscribeResponse(BaseModel):
    """Normalized transcription returned from /api/v1/analytics/voice/transcribe."""

    text: str


class AnalyticsVoiceResponse(BaseModel):
    """Normalized response returned from /api/v1/analytics/voice."""

    pertanyaan_terbaca: str | None = None
    status: str
    jawaban: str
    periode: str | None = None
    chart_url: str | None = None
    query_dipakai: Any = None
    audio_mime: str | None = None
    audio_base64: str | None = None
    session_id: str | None = None
    session_title: str | None = None


class AnalyticsSessionCreateRequest(BaseModel):
    """Optional title payload when explicitly creating a new chat session."""

    title: str | None = Field(default=None, max_length=120)


class AnalyticsSessionUpdateRequest(BaseModel):
    """Patch payload to pin or unpin an analytics chat session."""

    is_pinned: bool


class AnalyticsSessionMessage(BaseModel):
    """Single user or assistant turn inside an analytics chat session."""

    id: str
    role: Literal["user", "assistant"]
    mode: Literal["text", "voice"] = "text"
    content: str
    status: str | None = None
    periode: str | None = None
    chart_url: str | None = None
    query_dipakai: Any = None
    created_at: str


class AnalyticsSessionSummary(BaseModel):
    """Compact summary entry for the dashboard session sidebar."""

    id: str
    title: str
    kanal: str
    message_count: int
    is_pinned: bool = False
    last_message_preview: str = ""
    created_at: datetime
    updated_at: datetime


class AnalyticsSessionListResponse(BaseModel):
    """List wrapper for a user's analytics chat sessions."""

    items: list[AnalyticsSessionSummary]
    total: int


class AnalyticsSessionDetail(BaseModel):
    """Full analytics chat session including chronological JSONB messages."""

    id: str
    title: str
    kanal: str
    message_count: int
    is_pinned: bool = False
    messages: list[AnalyticsSessionMessage]
    created_at: datetime
    updated_at: datetime


class AuditQueryItem(BaseModel):
    """Single row from app.audit_query."""

    id: int
    waktu: datetime
    kanal: str
    pertanyaan: str
    status: str
    jawaban: str | None = None
    query_dipakai: Any = None
    chart_url: str | None = None
    user_role: str | None = None
    used_rag: bool = False


class NotificationItem(BaseModel):
    """Operational notification rendered in the Beesa Control Center header bell."""

    id: int
    event_type: str
    category: NotificationCategory
    severity: NotificationSeverity
    title: str
    message: str
    branch_id: str = "ALL"
    target_page: str = "dashboard"
    is_read: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Notification feed + role/branch-scoped unread badge count."""

    items: list[NotificationItem]
    unread_count: int
    total: int


class NotificationWebhookRequest(BaseModel):
    """Internal webhook payload sent by n8n workflows to persist operational alerts."""

    model_config = ConfigDict(extra="allow")

    event: str = Field(..., min_length=1, max_length=100)

    @field_validator("event", mode="before")
    @classmethod
    def strip_event(cls, val: Any) -> Any:
        return val.strip() if isinstance(val, str) else val
