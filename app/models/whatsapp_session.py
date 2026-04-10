"""
WhatsAppSession ORM model.

Tracks the state of a WAHA (WhatsApp HTTP API) session for a company.
Session status is kept in sync by polling WAHA and by the activation flow.
"""
import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any, Dict, Optional

from sqlalchemy import DateTime, ForeignKey, JSON, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, new_uuid

if TYPE_CHECKING:
    from app.models.company import Company


class WhatsAppSession(Base, TimestampMixin):
    """
    Tracks a WAHA WhatsApp session for a company.

    Columns
    -------
    id                : UUID primary key
    company_id        : FK → companies.id
    session_name      : Unique WAHA session identifier
    status            : STARTING | SCAN_QR_CODE | WORKING | STOPPED | FAILED
    qr_last_fetched_at: Timestamp of last QR code retrieval attempt
    phone_number      : WhatsApp number once the session is connected
    metadata_json     : Raw WAHA session metadata for debugging
    """

    __tablename__ = "whatsapp_sessions"

    id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        primary_key=True,
        default=new_uuid,
    )
    company_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("companies.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    session_name: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        unique=True,
        index=True,
        comment="Unique WAHA session identifier, deterministic from company_id",
    )
    status: Mapped[str] = mapped_column(
        String(30),
        nullable=False,
        default="STARTING",
        comment="STARTING | SCAN_QR_CODE | WORKING | STOPPED | FAILED",
    )
    qr_last_fetched_at: Mapped[Optional[datetime]] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    phone_number: Mapped[Optional[str]] = mapped_column(
        String(30),
        nullable=True,
        comment="Populated once the WhatsApp account is connected",
    )
    metadata_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(
        JSON,
        nullable=True,
        comment="Raw WAHA session metadata for debugging",
    )

    # ------------------------------------------------------------------ #
    # Relationship
    # ------------------------------------------------------------------ #
    company: Mapped["Company"] = relationship(
        "Company",
        back_populates="whatsapp_sessions",
        lazy="noload",
    )

    def __repr__(self) -> str:
        return (
            f"<WhatsAppSession id={self.id} name={self.session_name!r} "
            f"status={self.status!r}>"
        )
