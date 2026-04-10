"""
WAHASessionService – WAHA session lifecycle management.

Bridges the WAHA HTTP client with the company's database records:
  - Looks up the session_name from company config
  - Delegates actual HTTP calls to WAHAClient
  - Updates WhatsAppSession status in DB after every operation
  - Updates OnboardingStatus.waha_connected on status polls
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict
from uuid import UUID

from app.core.exceptions import NotFoundError
from app.integrations.waha.client import WAHAClient
from app.repositories.company_config_repository import CompanyConfigRepository
from app.repositories.onboarding_status_repository import OnboardingStatusRepository
from app.repositories.whatsapp_session_repository import WhatsAppSessionRepository

logger = logging.getLogger(__name__)

# WAHA status that indicates a live WhatsApp connection
_CONNECTED_STATUSES = {"WORKING"}


class WAHASessionService:
    """
    Manages WAHA session operations for a given company.
    """

    def __init__(
        self,
        config_repo: CompanyConfigRepository,
        session_repo: WhatsAppSessionRepository,
        onboarding_repo: OnboardingStatusRepository,
        waha_client: WAHAClient,
    ) -> None:
        self.config_repo = config_repo
        self.session_repo = session_repo
        self.onboarding_repo = onboarding_repo
        self.waha_client = waha_client

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    async def _get_session_name(self, company_id: UUID) -> str:
        """
        Retrieve the WAHA session name for a company.

        Raises:
            NotFoundError: If no config is found for the company.
        """
        config = await self.config_repo.get_by_company(company_id)
        if not config:
            raise NotFoundError("CompanyConfig", str(company_id))
        return config.waha_session_name

    async def _get_client_and_session_name(self, company_id: UUID) -> tuple[WAHAClient, str]:
        """
        Return the WAHA client + effective session name for this company.

        Option B support:
        - If ``waha_dedicated_instance`` is enabled, WAHA Core only supports the
          single session named ``default``.
        - For a dedicated instance, allow per-company WAHA base URL / API key.
        """
        config = await self.config_repo.get_by_company(company_id)
        if not config:
            raise NotFoundError("CompanyConfig", str(company_id))

        if getattr(config, "waha_dedicated_instance", False) is True:
            base_url = getattr(config, "waha_base_url_override", None) or self.waha_client.base_url
            api_key = getattr(config, "waha_api_key_override", None) or self.waha_client.api_key
            return WAHAClient(base_url=base_url, api_key=api_key, timeout=self.waha_client.timeout), "default"

        return self.waha_client, config.waha_session_name

    # ------------------------------------------------------------------ #
    # Public methods
    # ------------------------------------------------------------------ #

    async def create_session(self, company_id: UUID) -> Dict[str, Any]:
        """
        Create a WAHA session for the company.

        Updates the ``whatsapp_sessions`` row status on success.
        """
        client, session_name = await self._get_client_and_session_name(company_id)
        # For WAHA Core dedicated instances the session is always "default".
        # Use POST /api/sessions/{name}/start which creates+starts the session
        # atomically — even if the session record does not exist yet.
        if session_name == "default":
            try:
                result = await client.start_session(session_name)
            except Exception:
                # Fallback: session may already be running; just get its status.
                try:
                    result = await client.get_session_status(session_name)
                except Exception:
                    result = {"name": "default", "status": "STARTING"}
        else:
            result = await client.create_session(session_name)

        session = await self.session_repo.get_by_company(company_id)
        if session:
            await self.session_repo.update(
                session,
                {"status": result.get("status", "STARTING")},
            )

        # Update onboarding flag
        onboarding = await self.onboarding_repo.get_by_company(company_id)
        if onboarding:
            await self.onboarding_repo.update(
                onboarding, {"waha_session_created": True}
            )

        logger.info(
            "WAHA session created via service",
            extra={"company_id": str(company_id), "session": session_name},
        )
        return result

    async def get_session_status(self, company_id: UUID) -> Dict[str, Any]:
        """
        Fetch live WAHA session status and sync DB if connected.

        When WAHA reports WORKING, sets ``onboarding_status.waha_connected``
        to True so the company can be activated.
        """
        client, session_name = await self._get_client_and_session_name(company_id)
        result = await client.get_session_status(session_name)
        waha_status = result.get("status", "UNKNOWN")

        # Sync DB session status
        session = await self.session_repo.get_by_company(company_id)
        if session:
            await self.session_repo.update(session, {"status": waha_status})

        # Sync onboarding connected flag
        if waha_status in _CONNECTED_STATUSES:
            onboarding = await self.onboarding_repo.get_by_company(company_id)
            if onboarding and not onboarding.waha_connected:
                await self.onboarding_repo.update(
                    onboarding, {"waha_connected": True}
                )
                logger.info(
                    "WhatsApp connected – onboarding flag updated",
                    extra={"company_id": str(company_id)},
                )

        return result

    async def get_qr(self, company_id: UUID) -> Dict[str, Any]:
        """
        Fetch the QR code for the company's WhatsApp session.

        Updates ``qr_last_fetched_at`` on the session row.
        """
        client, session_name = await self._get_client_and_session_name(company_id)
        result = await client.get_qr(session_name)

        session = await self.session_repo.get_by_company(company_id)
        if session:
            await self.session_repo.update(
                session,
                {"qr_last_fetched_at": datetime.now(timezone.utc)},
            )

        return result

    async def restart_session(self, company_id: UUID) -> bool:
        """
        Restart the company's WAHA session.

        Resets the DB session status to STARTING.
        """
        client, session_name = await self._get_client_and_session_name(company_id)
        result = await client.restart_session(session_name)

        session = await self.session_repo.get_by_company(company_id)
        if session:
            await self.session_repo.update(session, {"status": "STARTING"})

        return result

    async def delete_session(self, company_id: UUID) -> bool:
        """
        Delete the company's WAHA session.

        Sets the DB session status to STOPPED.
        """
        client, session_name = await self._get_client_and_session_name(company_id)
        # WAHA Core dedicated instance: treat delete as a restart (cannot delete default).
        if session_name == "default":
            result = await client.restart_session(session_name)
        else:
            result = await client.delete_session(session_name)

        session = await self.session_repo.get_by_company(company_id)
        if session:
            await self.session_repo.update(session, {"status": "STOPPED"})

        return result
