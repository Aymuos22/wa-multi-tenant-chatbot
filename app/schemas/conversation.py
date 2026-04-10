"""
Pydantic schemas for Conversation and Message domains.
"""
import uuid
from datetime import datetime
from typing import List, Optional

from pydantic import BaseModel


class ConversationRead(BaseModel):
    """Full conversation representation."""
    id: uuid.UUID
    company_id: uuid.UUID
    customer_phone: str
    current_mode: str
    status: str
    detected_language: Optional[str]
    assigned_agent_id: Optional[str]
    last_message_at: Optional[datetime]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class MessageRead(BaseModel):
    """Full message representation."""
    id: uuid.UUID
    conversation_id: uuid.UUID
    company_id: uuid.UUID
    sender_type: str
    message_text: str
    normalized_text: Optional[str]
    language: Optional[str]
    response_type: Optional[str]
    waha_message_id: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}
