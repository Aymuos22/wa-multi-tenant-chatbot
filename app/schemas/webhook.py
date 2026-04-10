"""
Pydantic schemas for webhook payloads.

Covers two WhatsApp transport providers:
  - WAHA: JSON body with ``event`` / ``session`` / ``payload`` envelope.
  - Twilio: form-encoded body sent by Twilio's webhook delivery.

Both are modelled here so they can be imported from a single location.
"""
from typing import Any, Dict, Optional

from pydantic import BaseModel, Field


class WAHAMessagePayload(BaseModel):
    """
    Inner payload of a WAHA message event.

    ``from_`` maps to the JSON key ``from`` (Python reserved word).
    Phone format from WAHA: ``911234567890@c.us``
    """

    id: Optional[str] = None
    from_: Optional[str] = Field(None, alias="from")
    chat_id: Optional[str] = Field(None, alias="chatId")
    from_me: Optional[bool] = Field(None, alias="fromMe")
    is_group: Optional[bool] = Field(None, alias="isGroup")
    is_broadcast: Optional[bool] = Field(None, alias="isBroadcast")
    is_newsletter: Optional[bool] = Field(None, alias="isNewsletter")
    author: Optional[str] = None
    body: Optional[str] = None
    type: Optional[str] = None
    timestamp: Optional[int] = None
    hasMedia: Optional[bool] = False

    # WAHA versions differ in webhook payload shape; we allow extra fields so we
    # can safely accept richer payloads without breaking parsing.
    model_config = {"populate_by_name": True, "extra": "allow"}


class WAHAWebhookEvent(BaseModel):
    """
    Top-level WAHA webhook event envelope.

    ``session`` identifies which company's WhatsApp session sent this event.
    ``event``   is the event type (``message``, ``session.status``, etc.)
    """

    event: str
    session: str
    payload: Optional[WAHAMessagePayload] = None
    me: Optional[Dict[str, Any]] = None
    environment: Optional[Dict[str, Any]] = None


class WebhookAckResponse(BaseModel):
    """Standard acknowledgement returned to webhook callers."""
    acknowledged: bool = True
    message: str = "Event processed."


# ------------------------------------------------------------------ #
# Twilio inbound schema
# ------------------------------------------------------------------ #


class TwilioInboundMessage(BaseModel):
    """
    Twilio webhook payload for an inbound WhatsApp message.

    Twilio sends these fields as ``application/x-www-form-urlencoded``.
    In FastAPI the endpoint uses ``Form(...)`` parameters directly; this
    model is provided for documentation and testing convenience.

    Key fields
    ----------
    MessageSid : Twilio message SID — used for idempotent deduplication
                 (stored in ``Message.waha_message_id``).
    From       : Sender's WhatsApp number, e.g. ``whatsapp:+911234567890``.
    To         : Receiving Twilio number, e.g. ``whatsapp:+14155238886``.
                 Used to route the message to the correct company.
    Body       : Text content of the message.
    NumMedia   : Number of media attachments (0 = text-only message).
    """

    MessageSid: str
    From: str
    To: str
    Body: str = ""
    NumMedia: int = 0

    model_config = {"extra": "allow"}

    @property
    def customer_phone(self) -> str:
        """Customer phone in E.164 format (+911234567890)."""
        raw = self.From
        if raw.startswith("whatsapp:"):
            raw = raw[len("whatsapp:"):]
        if not raw.startswith("+"):
            raw = f"+{raw}"
        return raw

    @property
    def to_number(self) -> str:
        """
        Receiving Twilio number normalised to ``whatsapp:+<E.164>``.

        Used to look up the company in ``CompanyConfig.twilio_whatsapp_number``.
        """
        raw = self.To
        if not raw.startswith("whatsapp:"):
            raw = f"whatsapp:{raw}"
        return raw
