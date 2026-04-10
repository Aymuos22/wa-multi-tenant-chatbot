"""Schemas for the portal HTTP API."""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Literal, Optional

from pydantic import BaseModel, Field, model_validator

from app.schemas.common import LanguageOptionRead


class PortalChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(..., min_length=1, max_length=6000)


class PortalChatRequest(BaseModel):
    company_id: uuid.UUID
    message: str = Field(..., min_length=1, max_length=8000)
    history: Optional[List[PortalChatTurn]] = Field(
        None,
        max_length=24,
        description="Prior turns for multi-turn portal chat (same session).",
    )


class RagSourceItem(BaseModel):
    file_name: str
    document_id: Optional[str] = None
    chunk_index: Optional[int] = None
    score: Optional[float] = None


class PortalChatResponse(BaseModel):
    answer: str
    response_type: str
    language: str
    detected_language: str
    top_score: Optional[float] = None
    sources: Optional[List[RagSourceItem]] = None


class PortalCompanySummary(BaseModel):
    id: uuid.UUID
    name: str
    display_name: str
    status: str


class PortalPromptConfigResponse(BaseModel):
    """System prompt and language settings (tenant-facing read)."""

    system_prompt: Optional[str] = None
    default_language: str
    supported_languages: List[str]


class PortalRagDefaultsResponse(BaseModel):
    """Server-wide defaults merged into RAG when company JSON omits keys."""

    score_threshold: float
    top_k: int
    hybrid_alpha: float
    rag_embeddings_enabled: bool
    rag_conversation_turns: int
    rag_augment_search_with_history: bool


class PortalRagConfigResponse(BaseModel):
    """Per-company ``rag_config_json`` plus effective global defaults."""

    rag_config_json: Optional[Dict[str, Any]] = None
    global_defaults: PortalRagDefaultsResponse


class PortalFallbackHandoffResponse(BaseModel):
    """Fallback copy and handoff / escalation JSON blobs."""

    fallback_config_json: Optional[Dict[str, Any]] = None
    handoff_config_json: Optional[Dict[str, Any]] = None
    business_hours_json: Optional[Dict[str, Any]] = None


class PortalIntegrationSummary(BaseModel):
    """Non-secret integration identifiers (read-only)."""

    weaviate_collection: str
    waha_session_name: str
    whatsapp_provider: Optional[str] = Field(
        default=None, description="Active WhatsApp provider: waha | twilio"
    )
    twilio_whatsapp_number: Optional[str] = Field(
        default=None,
        description="Per-company Twilio WhatsApp number (whatsapp:+<E.164>) used for routing.",
    )
    is_active: bool


class PortalConfigOverviewResponse(BaseModel):
    """Single payload to inspect prompt, RAG, escalation, and integration."""

    prompt: PortalPromptConfigResponse
    rag: PortalRagConfigResponse
    escalation: PortalFallbackHandoffResponse
    integration: PortalIntegrationSummary
    company_id: uuid.UUID
    updated_at: datetime
    language_catalog: List[LanguageOptionRead] = Field(
        description="All reply languages the backend accepts (for config UI).",
    )


class PortalUserPublic(BaseModel):
    id: uuid.UUID
    username: str
    role: Literal["admin", "user"]
    company_id: Optional[uuid.UUID] = None
    is_active: bool


class PortalAuthLoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=1, max_length=500)


class PortalAuthLoginResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int
    user: PortalUserPublic


class PortalBootstrapRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=8, max_length=500)
    bootstrap_secret: str = Field(..., min_length=1, max_length=500)


class PortalUserCreateRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=150)
    password: str = Field(..., min_length=8, max_length=500)
    role: Literal["admin", "user"]
    company_id: Optional[uuid.UUID] = None

    @model_validator(mode="after")
    def company_matches_role(self) -> "PortalUserCreateRequest":
        if self.role == "user" and self.company_id is None:
            raise ValueError("company_id is required for role user")
        if self.role == "admin" and self.company_id is not None:
            raise ValueError("company_id must be empty for role admin")
        return self


class PortalTwilioConfigUpdateRequest(BaseModel):
    """
    Admin-only: store per-company Twilio credentials and WhatsApp number.

    Note: Auth token is accepted but never returned by any API.
    """

    twilio_whatsapp_number: str = Field(
        ...,
        min_length=6,
        max_length=50,
        description="Twilio WhatsApp number in whatsapp:+<E.164> format.",
        examples=["whatsapp:+14155238886"],
    )
    twilio_account_sid: str = Field(
        ...,
        min_length=10,
        max_length=80,
        description="Twilio Account SID (ACxxxxxxxx…).",
        examples=["ACxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"],
    )
    twilio_auth_token: str = Field(
        ...,
        min_length=8,
        max_length=500,
        description="Twilio Auth Token (stored encrypted).",
    )
    enable_twilio_provider: bool = Field(
        default=True,
        description="If true, sets whatsapp_provider=twilio for this company.",
    )


class PortalTwilioConfigUpdateResponse(BaseModel):
    company_id: uuid.UUID
    whatsapp_provider: str
    twilio_whatsapp_number: Optional[str] = None
    twilio_account_sid: Optional[str] = None
    has_twilio_auth_token: bool = False
    webhook_path: str = Field(
        default="/api/v1/webhooks/twilio/messages",
        description="Configure this path as the Twilio WhatsApp webhook URL (POST).",
    )
