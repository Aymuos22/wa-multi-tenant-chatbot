"""
Twilio WhatsApp integration client.

Wraps Twilio's REST Messages API for sending WhatsApp messages:
  - Async httpx with Basic Auth (AccountSid / AuthToken)
  - Consistent error handling → ExternalServiceError
  - Configurable timeout and sender number

Inbound messages arrive as form-encoded POST webhooks; this client
only handles the outbound (send) direction.

Credentials (Account SID, Auth Token, sender number) are stored per-company
in CompanyConfig — there is no global/env fallback.
"""
import logging
from typing import Any, Dict

import httpx

from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)

_TWILIO_MESSAGES_URL = (
    "https://api.twilio.com/2010-04-01/Accounts/{account_sid}/Messages.json"
)


class TwilioClient:
    """
    Async HTTP client for sending WhatsApp messages via Twilio.

    Designed to be mockable: ``send_text`` returns a plain ``dict``
    so tests can substitute AsyncMock instances without complex hierarchies.

    Args:
        account_sid:  Twilio Account SID (ACxxxxxxxx…).
        auth_token:   Twilio Auth Token.
        from_number:  Sender WhatsApp number in ``whatsapp:+<E.164>`` format,
                      e.g. ``whatsapp:+14155238886`` (Sandbox) or a verified
                      business number.
        timeout:      HTTP request timeout in seconds.
    """

    def __init__(
        self,
        account_sid: str,
        auth_token: str,
        from_number: str,
        timeout: int = 30,
    ) -> None:
        self.account_sid = account_sid
        self.auth_token = auth_token
        # Normalise: ensure the number has the whatsapp: prefix.
        if not from_number.startswith("whatsapp:"):
            from_number = f"whatsapp:{from_number}"
        self.from_number = from_number
        self.timeout = timeout
        self._messages_url = _TWILIO_MESSAGES_URL.format(account_sid=account_sid)

    def _raise_for_status(self, response: httpx.Response, operation: str) -> None:
        """Map non-2xx Twilio responses to ExternalServiceError."""
        if response.is_error:
            try:
                detail = response.json()
            except Exception:
                detail = response.text
            raise ExternalServiceError(
                service="Twilio",
                message=f"{operation} failed (HTTP {response.status_code}): {detail}",
            )

    async def send_text(
        self,
        to_number: str,
        text: str,
    ) -> Dict[str, Any]:
        """
        Send a WhatsApp text message via Twilio.

        POST https://api.twilio.com/2010-04-01/Accounts/{AccountSid}/Messages.json

        Args:
            to_number:  Recipient phone number.  Accepted formats:
                          - ``whatsapp:+911234567890``  (already prefixed)
                          - ``+911234567890``           (E.164, prefix added automatically)
                          - ``911234567890@c.us``       (WAHA-style, converted automatically)
            text:       Message body.

        Returns:
            Twilio API response dict (contains ``sid``, ``status``, etc.).

        Raises:
            ExternalServiceError: On any non-2xx HTTP response.
        """
        to_wa = _normalise_to_whatsapp(to_number)

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                self._messages_url,
                auth=(self.account_sid, self.auth_token),
                data={
                    "From": self.from_number,
                    "To": to_wa,
                    "Body": text,
                },
            )

        self._raise_for_status(response, "send_text")
        logger.info(
            "Twilio message sent",
            extra={"to": to_wa, "from": self.from_number},
        )
        return response.json()


# ------------------------------------------------------------------ #
# Helpers
# ------------------------------------------------------------------ #


def _normalise_to_whatsapp(number: str) -> str:
    """
    Convert any WhatsApp number representation to ``whatsapp:+<E.164>``.

    Handles:
      - ``whatsapp:+911234567890``  → unchanged
      - ``+911234567890``           → ``whatsapp:+911234567890``
      - ``911234567890``            → ``whatsapp:+911234567890``
      - ``911234567890@c.us``       → ``whatsapp:+911234567890``  (WAHA-style)
    """
    if number.startswith("whatsapp:"):
        return number
    # Strip WAHA suffix if present
    number = number.split("@")[0]
    # Ensure leading +
    if not number.startswith("+"):
        number = f"+{number}"
    return f"whatsapp:{number}"


