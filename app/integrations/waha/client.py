"""
WAHA (WhatsApp HTTP API) integration client.

Wraps all WAHA REST calls with:
  - Consistent error handling (maps HTTP errors → ExternalServiceError)
  - Optional API key authentication
  - Configurable timeout
  - Structured return types (dicts) for easy mocking in tests

All methods are async and use httpx.AsyncClient under the hood.

FastAPI dependency ``get_waha_client`` returns the singleton client
configured from application settings.  Override it in tests via
``app.dependency_overrides``.
"""
import logging
from typing import Any, Dict, Optional

import httpx

from app.core.config import settings
from app.core.exceptions import ExternalServiceError

logger = logging.getLogger(__name__)


class WAHAClient:
    """
    Async HTTP client for the WAHA WhatsApp gateway.

    Designed to be mockable: every method returns a plain ``dict``
    so tests can easily substitute AsyncMock instances without
    matching complex object hierarchies.

    Args:
        base_url: Base URL of the WAHA instance (no trailing slash).
        api_key:  Optional API key sent as ``X-Api-Key`` header.
        timeout:  HTTP request timeout in seconds.
    """

    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        timeout: int = 30,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.timeout = timeout

    def _headers(self) -> Dict[str, str]:
        """Build request headers, including API key if configured."""
        headers: Dict[str, str] = {"Content-Type": "application/json"}
        if self.api_key:
            headers["X-Api-Key"] = self.api_key
        return headers

    def _raise_for_status(self, response: httpx.Response, operation: str) -> None:
        """Map non-2xx responses to ExternalServiceError."""
        if response.is_error:
            try:
                detail = response.json()
            except Exception:
                detail = response.text
            raise ExternalServiceError(
                service="WAHA",
                message=f"{operation} failed (HTTP {response.status_code}): {detail}",
            )

    async def create_session(self, session_name: str) -> Dict[str, Any]:
        """
        Create a new WAHA session.

        POST /api/sessions

        Args:
            session_name: Unique WAHA session identifier.

        Returns:
            Session dict with at minimum ``name`` and ``status`` keys.

        Raises:
            ExternalServiceError: On any non-2xx HTTP response.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/sessions",
                json={"name": session_name},
                headers=self._headers(),
            )
        self._raise_for_status(response, "create_session")
        logger.info("WAHA session created", extra={"session": session_name})
        # WAHA Core may return a 201 with an empty body; fall back to a minimal dict.
        if not response.content:
            return {"name": session_name, "status": "STARTING"}
        return response.json()

    async def start_session(self, session_name: str) -> Dict[str, Any]:
        """
        Start an existing (or new) WAHA session.

        POST /api/sessions/{session_name}/start

        On WAHA Core, this creates and starts the session in one atomic step
        even if the session record does not exist yet, unlike POST /api/sessions
        which only registers the session without starting it.

        Returns:
            Session dict with ``name`` and ``status`` keys.

        Raises:
            ExternalServiceError: On HTTP error.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/sessions/{session_name}/start",
                headers=self._headers(),
            )
        self._raise_for_status(response, "start_session")
        logger.info("WAHA session started", extra={"session": session_name})
        if not response.content:
            return {"name": session_name, "status": "STARTING"}
        return response.json()

    async def get_session_status(self, session_name: str) -> Dict[str, Any]:
        """
        Retrieve the current status of a WAHA session.

        GET /api/sessions/{session_name}

        Returns:
            Status dict with at minimum ``name`` and ``status`` keys.

        Raises:
            ExternalServiceError: If the session is not found or server errors.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/sessions/{session_name}",
                headers=self._headers(),
            )
        self._raise_for_status(response, "get_session_status")
        return response.json()

    async def get_qr(self, session_name: str) -> Dict[str, Any]:
        """
        Fetch the QR code for a session awaiting phone scan.

        GET /api/{session_name}/auth/qr?format=json

        Requesting ``format=json`` ensures WAHA returns a JSON body with a
        base64 data URI instead of a raw PNG binary (default for older builds).

        Returns:
            Dict with ``value`` (base64 data URI) and ``mime`` keys.

        Raises:
            ExternalServiceError: On HTTP error.
        """
        import base64

        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.get(
                f"{self.base_url}/api/{session_name}/auth/qr",
                params={"format": "json"},
                headers=self._headers(),
            )
        self._raise_for_status(response, "get_qr")
        logger.info("WAHA QR fetched", extra={"session": session_name})

        content_type = response.headers.get("content-type", "")
        if "json" in content_type:
            return response.json()

        # Fallback: WAHA returned a raw image (Core builds without ?format=json)
        mime = content_type.split(";")[0].strip() or "image/png"
        b64 = base64.b64encode(response.content).decode()
        return {"value": f"data:{mime};base64,{b64}", "mime": mime}

    async def restart_session(self, session_name: str) -> bool:
        """
        Restart a WAHA session.

        POST /api/sessions/{session_name}/restart

        Returns:
            True on success.

        Raises:
            ExternalServiceError: On HTTP error.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/sessions/{session_name}/restart",
                headers=self._headers(),
            )
        self._raise_for_status(response, "restart_session")
        logger.info("WAHA session restarted", extra={"session": session_name})
        return True

    async def delete_session(self, session_name: str) -> bool:
        """
        Delete a WAHA session.

        DELETE /api/sessions/{session_name}

        Returns:
            True on success.

        Raises:
            ExternalServiceError: On HTTP error.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.delete(
                f"{self.base_url}/api/sessions/{session_name}",
                headers=self._headers(),
            )
        self._raise_for_status(response, "delete_session")
        logger.info("WAHA session deleted", extra={"session": session_name})
        return True

    # ------------------------------------------------------------------ #
    # Phase 2 – send message
    # ------------------------------------------------------------------ #

    async def send_text(
        self,
        session_name: str,
        chat_id: str,
        text: str,
    ) -> Dict[str, Any]:
        """
        Send a text message via WAHA.

        POST /api/sendText

        Args:
            session_name: The active WAHA session to send from.
            chat_id:      WhatsApp recipient in ``{phone}@c.us`` format.
            text:         Message body.

        Returns:
            WAHA response dict with at minimum ``id`` key.

        Raises:
            ExternalServiceError: On HTTP error.
        """
        async with httpx.AsyncClient(timeout=self.timeout) as client:
            response = await client.post(
                f"{self.base_url}/api/sendText",
                json={
                    "session": session_name,
                    "chatId": chat_id,
                    "text": text,
                },
                headers=self._headers(),
            )
        self._raise_for_status(response, "send_text")
        logger.info(
            "WAHA message sent",
            extra={"session": session_name, "chat_id": chat_id},
        )
        return response.json()


# ------------------------------------------------------------------ #
# FastAPI dependency
# ------------------------------------------------------------------ #


def get_waha_client() -> WAHAClient:
    """
    FastAPI dependency that returns the configured WAHA client.

    Override via ``app.dependency_overrides[get_waha_client]`` in tests.
    """
    return WAHAClient(
        base_url=settings.waha_base_url,
        api_key=settings.waha_api_key,
        timeout=settings.waha_timeout_seconds,
    )
