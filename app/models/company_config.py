"""
CompanyConfig ORM model.

Stores all runtime-configurable settings for a company.
Changes here take effect immediately without redeployment.

JSON columns (fallback_config_json, handoff_config_json, etc.) are
stored as TEXT on SQLite and JSONB-compatible on PostgreSQL.

Future S3 readiness: document metadata rows will reference
``s3_bucket`` / ``s3_key`` columns in a separate ``documents`` table.
"""
import uuid
from typing import TYPE_CHECKING, Any, Dict, List, Optional

from sqlalchemy import Boolean, ForeignKey, Integer, JSON, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, new_uuid
from app.core.secret_crypto import decrypt_secret, encrypt_secret

if TYPE_CHECKING:
    from app.models.company import Company


class CompanyConfig(Base, TimestampMixin):
    """
    Holds all per-company runtime configuration.

    One-to-one with Company.  All fields that control AI behaviour,
    RAG retrieval, language handling, or integrations live here so
    onboarding a new company never requires code changes or redeployment.
    """

    __tablename__ = "company_configs"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_uuid,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
        index=True,
    )

    # ------------------------------------------------------------------ #
    # Integration identifiers (deterministically generated from company_id)
    # ------------------------------------------------------------------ #
    weaviate_collection: Mapped[str] = mapped_column(
        String(300),
        nullable=False,
        comment="Deterministic Weaviate collection name for this company",
    )
    waha_session_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Deterministic WAHA session name for this company",
    )

    # ------------------------------------------------------------------ #
    # WhatsApp provider selection
    # ------------------------------------------------------------------ #
    whatsapp_provider: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="waha",
        comment="Active WhatsApp transport provider: waha | twilio",
    )

    # ------------------------------------------------------------------ #
    # Twilio integration
    # ------------------------------------------------------------------ #
    twilio_whatsapp_number: Mapped[Optional[str]] = mapped_column(
        String(50),
        nullable=True,
        comment=(
            "Per-company Twilio WhatsApp sender in whatsapp:+<E.164> format. "
            "Must be set per-company; no global fallback. "
            "Also used for inbound routing: maps the webhook 'To' field to this company."
        ),
    )

    twilio_account_sid: Mapped[Optional[str]] = mapped_column(
        String(80),
        nullable=True,
        comment=(
            "Optional per-company Twilio Account SID (ACxxxxxxxx…). "
            "When set, outbound sending and signature validation should use this "
            "No global fallback — must be configured via the portal."
        ),
    )

    _twilio_auth_token_encrypted: Mapped[Optional[str]] = mapped_column(
        "twilio_auth_token_encrypted",
        Text,
        nullable=True,
        comment=(
            "Encrypted per-company Twilio Auth Token (Fernet). "
            "Plaintext is not stored."
        ),
    )

    @property
    def twilio_auth_token(self) -> Optional[str]:
        return decrypt_secret(self._twilio_auth_token_encrypted)

    @twilio_auth_token.setter
    def twilio_auth_token(self, value: Optional[str]) -> None:
        self._twilio_auth_token_encrypted = encrypt_secret(value)

    # ------------------------------------------------------------------ #
    # WAHA integration (Option B: one WAHA Core instance per company)
    # ------------------------------------------------------------------ #
    waha_dedicated_instance: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        comment=(
            "If true, this company uses its own WAHA Core instance (default session only). "
            "If false, the shared WAHA instance is used (multi-session requires WAHA PLUS)."
        ),
    )
    waha_base_url_override: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        comment="Optional: override WAHA_BASE_URL for this company (dedicated instance).",
    )
    waha_api_key_override: Mapped[Optional[str]] = mapped_column(
        String(500),
        nullable=True,
        comment="Optional: override WAHA_API_KEY for this company (dedicated instance).",
    )

    # ------------------------------------------------------------------ #
    # Language settings
    # ------------------------------------------------------------------ #
    default_language: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="english",
        comment="english | hindi | hinglish",
    )
    supported_languages: Mapped[List[str]] = mapped_column(
        JSON,
        nullable=False,
        default=lambda: ["english"],
        comment="Subset of [english, hindi, hinglish]",
    )

    # ------------------------------------------------------------------ #
    # AI / RAG settings
    # ------------------------------------------------------------------ #
    system_prompt: Mapped[Optional[str]] = mapped_column(
        Text,
        nullable=True,
        comment="System-level instruction for the AI agent",
    )
    rag_config_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="RAG retrieval tuning parameters (top_k, score_threshold, etc.)",
    )

    # ------------------------------------------------------------------ #
    # Operational settings (all JSON for schema flexibility)
    # ------------------------------------------------------------------ #
    fallback_config_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Behaviour when the RAG pipeline cannot answer",
    )
    handoff_config_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Human handoff / escalation configuration",
    )
    business_hours_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Operating hours per timezone for out-of-hours handling",
    )

    # ------------------------------------------------------------------ #
    # WhatsApp behaviour
    # ------------------------------------------------------------------ #
    whatsapp_agent_inactivity_minutes: Mapped[Optional[int]] = mapped_column(
        Integer,
        nullable=True,
        comment=(
            "When the business owner is chatting manually (agent mode), the bot "
            "auto-resumes after this many minutes of no agent messages. Null = use server default."
        ),
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
    )

    # ------------------------------------------------------------------ #
    # Relationship
    # ------------------------------------------------------------------ #
    company: Mapped["Company"] = relationship(
        "Company",
        back_populates="config",
        lazy="noload",
    )

    def __repr__(self) -> str:
        return (
            f"<CompanyConfig id={self.id} company_id={self.company_id} "
            f"collection={self.weaviate_collection!r}>"
        )
