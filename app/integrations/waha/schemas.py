"""
Pydantic schemas for WAHA API request/response payloads.

These types model the WAHA HTTP API surface and are used internally
by WAHAClient.  They are not exposed to the public API directly.
"""
from typing import Any, Dict, Optional

from pydantic import BaseModel


class WAHASessionConfig(BaseModel):
    """Optional WAHA session configuration block."""
    webhooks: Optional[list] = None
    metadata: Optional[Dict[str, Any]] = None


class WAHACreateSessionRequest(BaseModel):
    """Payload sent to POST /api/sessions."""
    name: str
    config: Optional[WAHASessionConfig] = None


class WAHASessionResponse(BaseModel):
    """Parsed response from WAHA session endpoints."""
    name: str
    status: str
    config: Optional[Dict[str, Any]] = None


class WAHAQRCodeResponse(BaseModel):
    """Parsed response from WAHA QR endpoint."""
    value: Optional[str] = None
    mime: Optional[str] = None
