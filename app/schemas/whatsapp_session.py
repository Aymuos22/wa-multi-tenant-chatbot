"""
Pydantic schemas for WhatsAppSession.
"""
import uuid
from datetime import datetime
from typing import Any, Dict, Optional

from pydantic import BaseModel

from app.schemas.common import WAHASessionStatus


class WhatsAppSessionRead(BaseModel):
    """Full session representation returned by read endpoints."""
    id: uuid.UUID
    company_id: uuid.UUID
    session_name: str
    status: str
    qr_last_fetched_at: Optional[datetime]
    phone_number: Optional[str]
    metadata_json: Optional[Dict[str, Any]]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class WAHAQRResponse(BaseModel):
    """WAHA QR code response forwarded to the client."""
    session_name: str
    qr_value: Optional[str] = None
    mime: Optional[str] = None
    message: str = "QR code retrieved."
