"""
Pydantic schemas for CompanyConfig.
"""
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, field_validator

from app.schemas.common import SUPPORTED_LANGUAGES


class CompanyConfigBase(BaseModel):
    """Fields shared between create and update config schemas."""

    default_language: str = Field(
        default="english",
        description="Default conversation language",
    )
    supported_languages: List[str] = Field(
        default_factory=lambda: ["english"],
        description="Languages the bot can respond in",
    )
    system_prompt: Optional[str] = Field(
        default=None,
        description="System-level instruction injected into every AI request",
    )
    rag_config_json: Optional[Dict[str, Any]] = Field(
        default=None,
        description="RAG retrieval parameters (top_k, score_threshold, etc.)",
    )
    fallback_config_json: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Behaviour when the RAG pipeline cannot answer",
    )
    handoff_config_json: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Human handoff / escalation configuration",
    )
    business_hours_json: Optional[Dict[str, Any]] = Field(
        default=None,
        description="Operating hours per timezone",
    )
    whatsapp_agent_inactivity_minutes: Optional[int] = Field(
        default=None,
        ge=0,
        le=24 * 60,
        description=(
            "When you manually message customers from the connected WhatsApp number, "
            "the bot pauses (agent mode). After this many minutes without any further "
            "agent messages, the bot automatically resumes. Null uses server default."
        ),
    )
    waha_dedicated_instance: Optional[bool] = Field(
        default=None,
        description=(
            "If true, the company uses a dedicated WAHA Core instance (single 'default' session). "
            "If false, use the shared WAHA instance (multi-session requires WAHA PLUS)."
        ),
    )
    waha_base_url_override: Optional[str] = Field(
        default=None,
        description="Override WAHA base URL for this company (dedicated instance).",
        examples=["http://localhost:3000"],
    )
    waha_api_key_override: Optional[str] = Field(
        default=None,
        description="Override WAHA API key for this company (dedicated instance).",
    )

    @field_validator("supported_languages")
    @classmethod
    def validate_supported_languages(cls, v: List[str]) -> List[str]:
        invalid = [lang for lang in v if lang not in SUPPORTED_LANGUAGES]
        if invalid:
            raise ValueError(
                f"Unsupported languages: {invalid}. "
                f"Must be one of {SUPPORTED_LANGUAGES}"
            )
        if not v:
            raise ValueError("At least one language must be specified.")
        return v

    @field_validator("default_language")
    @classmethod
    def validate_default_language(cls, v: str) -> str:
        if v not in SUPPORTED_LANGUAGES:
            raise ValueError(
                f"default_language must be one of {SUPPORTED_LANGUAGES}"
            )
        return v


class CompanyConfigCreate(CompanyConfigBase):
    """Internal schema used during onboarding (collection/session auto-generated)."""
    pass


class CompanyConfigUpdate(CompanyConfigBase):
    """Request body for PUT /companies/{id}/config – all fields optional."""
    default_language: Optional[str] = None  # type: ignore[assignment]
    supported_languages: Optional[List[str]] = None  # type: ignore[assignment]
    is_active: Optional[bool] = Field(
        default=None,
        description="Enable or disable this company's config (pauses the bot when False)",
    )
    whatsapp_agent_inactivity_minutes: Optional[int] = Field(  # type: ignore[assignment]
        default=None,
        ge=0,
        le=24 * 60,
        description=(
            "Auto-resume timeout (minutes) after manual (agent) messaging. "
            "Null uses server default."
        ),
    )
    waha_dedicated_instance: Optional[bool] = None  # type: ignore[assignment]
    waha_base_url_override: Optional[str] = None  # type: ignore[assignment]
    waha_api_key_override: Optional[str] = None  # type: ignore[assignment]


class CompanyConfigRead(CompanyConfigBase):
    """Full config representation returned by read endpoints."""
    id: uuid.UUID
    company_id: uuid.UUID
    weaviate_collection: str
    waha_session_name: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}
