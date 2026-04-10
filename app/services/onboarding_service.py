"""
OnboardingService – one-click company onboarding and activation.

Orchestrates the full onboarding flow:
  1. Create Company row
  2. Generate deterministic Weaviate collection + WAHA session names
  3. Create CompanyConfig row
  4. Create CompanyChannel row
  5. Create OnboardingStatus row (all flags False)
  6. Call WAHA to create session (non-fatal failure)
  7. Call Weaviate to create collection (non-fatal failure)
  8. Update OnboardingStatus flags
  9. Return OnboardingSummary with next_steps

Activation gate (all must be True):
  - config_saved
  - weaviate_ready
  - waha_session_created
  - waha_connected  ← QR scan required

See OnboardingStatus.is_ready_to_activate for the canonical rule.
"""
import logging
from datetime import datetime, timezone
from typing import List
from uuid import UUID

from app.core.exceptions import ConflictError, NotFoundError, PreconditionFailedError
from app.integrations.waha.client import WAHAClient
from app.integrations.weaviate.client import WeaviateClient
from app.repositories.company_channel_repository import CompanyChannelRepository
from app.repositories.company_config_repository import CompanyConfigRepository
from app.repositories.company_repository import CompanyRepository
from app.repositories.onboarding_status_repository import OnboardingStatusRepository
from app.repositories.whatsapp_session_repository import WhatsAppSessionRepository
from app.schemas.company import CompanyRead
from app.schemas.company_channel import CompanyChannelRead
from app.schemas.company_config import CompanyConfigRead
from app.schemas.onboarding import (
    ActivationResponse,
    FullOnboardingRequest,
    OnboardingStatusRead,
    OnboardingSummary,
    ReadinessResponse,
)
from app.utils.naming import (
    generate_waha_session_name,
    generate_weaviate_collection_name,
)

logger = logging.getLogger(__name__)


class OnboardingService:
    """
    Orchestrates the multi-step company onboarding and activation flow.
    """

    def __init__(
        self,
        company_repo: CompanyRepository,
        config_repo: CompanyConfigRepository,
        channel_repo: CompanyChannelRepository,
        session_repo: WhatsAppSessionRepository,
        onboarding_repo: OnboardingStatusRepository,
        waha_client: WAHAClient,
        weaviate_client: WeaviateClient,
    ) -> None:
        self.company_repo = company_repo
        self.config_repo = config_repo
        self.channel_repo = channel_repo
        self.session_repo = session_repo
        self.onboarding_repo = onboarding_repo
        self.waha_client = waha_client
        self.weaviate_client = weaviate_client

    # ------------------------------------------------------------------ #
    # Full onboarding
    # ------------------------------------------------------------------ #

    async def full_onboard(self, payload: FullOnboardingRequest) -> OnboardingSummary:
        """
        Execute the full one-click onboarding flow.

        Returns an OnboardingSummary regardless of whether WAHA / Weaviate
        calls succeeded.  Failures in external services are non-fatal and
        reflected in the onboarding_status flags.

        Raises:
            ConflictError: If the company name is already taken.
        """
        # 1. Guard: unique company name
        existing = await self.company_repo.get_by_name(payload.company_name)
        if existing:
            raise ConflictError(
                f"A company with name '{payload.company_name}' already exists."
            )

        # 1b. Guard: phone number cannot be reused across companies
        # This enforces "one WhatsApp number per company" globally.
        existing_channel = await self.channel_repo.get_by_phone_number(payload.phone_number)
        if existing_channel:
            raise ConflictError(
                f"WhatsApp phone number '{payload.phone_number}' is already registered "
                f"to another company."
            )

        # 2. Create company (draft)
        company = await self.company_repo.create(
            {
                "name": payload.company_name,
                "display_name": payload.display_name,
                "status": "draft",
            }
        )
        company_id = company.id
        logger.info("Company row created", extra={"company_id": str(company_id)})

        # 3. Generate deterministic integration identifiers
        collection_name = generate_weaviate_collection_name(company_id)
        session_name = generate_waha_session_name(company_id)

        # 4. Create company config
        config = await self.config_repo.create(
            {
                "company_id": company_id,
                "weaviate_collection": collection_name,
                "waha_session_name": session_name,
                "default_language": payload.default_language,
                "supported_languages": payload.supported_languages,
                "system_prompt": payload.system_prompt,
                "rag_config_json": payload.rag_config_json,
                "fallback_config_json": payload.fallback_config_json,
                "handoff_config_json": payload.handoff_config_json,
                "business_hours_json": payload.business_hours_json,
                "is_active": True,
            }
        )
        logger.info("Config row created", extra={"company_id": str(company_id)})

        # 5. Create channel (enforce one primary per company)
        existing_primary = await self.channel_repo.get_primary_by_company(
            company_id, "whatsapp"
        )
        if existing_primary:
            raise ConflictError(
                f"Company already has a primary WhatsApp channel."
            )
        channel = await self.channel_repo.create(
            {
                "company_id": company_id,
                "channel_type": "whatsapp",
                "phone_number": payload.phone_number,
                "session_name": session_name,
                "is_primary": True,
                "status": "pending",
            }
        )

        # 6. Create WhatsApp session record
        await self.session_repo.create(
            {
                "company_id": company_id,
                "session_name": session_name,
                "status": "STARTING",
            }
        )

        # 7. Create initial onboarding status (all flags False)
        onboarding = await self.onboarding_repo.create(
            {
                "company_id": company_id,
                "config_saved": True,  # we just saved it
                "weaviate_ready": False,
                "waha_session_created": False,
                "waha_connected": False,
                "activated": False,
            }
        )

        # 8. Call WAHA (non-fatal)
        waha_ok = False
        waha_error: str | None = None
        try:
            await self.waha_client.create_session(session_name)
            waha_ok = True
            logger.info("WAHA session created", extra={"session": session_name})
        except Exception as exc:
            waha_error = str(exc)
            logger.warning(
                "WAHA session creation failed (non-fatal)",
                extra={"session": session_name, "error": waha_error},
            )

        # 9. Call Weaviate (non-fatal)
        weaviate_ok = False
        weaviate_error: str | None = None
        try:
            await self.weaviate_client.create_collection(collection_name)
            weaviate_ok = True
            logger.info(
                "Weaviate collection created",
                extra={"collection": collection_name},
            )
        except Exception as exc:
            weaviate_error = str(exc)
            logger.warning(
                "Weaviate collection creation failed (non-fatal)",
                extra={"collection": collection_name, "error": weaviate_error},
            )

        # 10. Update onboarding status with integration results
        last_error = waha_error or weaviate_error
        onboarding = await self.onboarding_repo.update(
            onboarding,
            {
                "waha_session_created": waha_ok,
                "weaviate_ready": weaviate_ok,
                "last_error": last_error,
            },
        )

        # 11. Build and return summary
        next_steps = self._build_next_steps(
            waha_ok=waha_ok,
            weaviate_ok=weaviate_ok,
        )

        return OnboardingSummary(
            company=CompanyRead.model_validate(company),
            config=CompanyConfigRead.model_validate(config),
            channel=CompanyChannelRead.model_validate(channel),
            onboarding_status=self._to_status_read(onboarding),
            next_steps=next_steps,
        )

    # ------------------------------------------------------------------ #
    # Readiness check
    # ------------------------------------------------------------------ #

    async def get_readiness(self, company_id: UUID) -> ReadinessResponse:
        """
        Return the current onboarding readiness for a company.

        Raises:
            NotFoundError: If the company does not exist.
        """
        company = await self.company_repo.get(company_id)
        if not company:
            raise NotFoundError("Company", str(company_id))

        onboarding = await self.onboarding_repo.get_by_company(company_id)
        if not onboarding:
            raise NotFoundError("OnboardingStatus", str(company_id))

        blocking = self._get_blocking_reasons(onboarding)

        return ReadinessResponse(
            company_id=company_id,
            company_name=company.name,
            onboarding_status=self._to_status_read(onboarding),
            is_ready_to_activate=onboarding.is_ready_to_activate,
            blocking_reasons=blocking,
        )

    # ------------------------------------------------------------------ #
    # Activation
    # ------------------------------------------------------------------ #

    async def activate_company(self, company_id: UUID) -> ActivationResponse:
        """
        Activate a company after verifying all readiness gates.

        Activation gate policy:
          All four flags must be True:
          - config_saved
          - weaviate_ready
          - waha_session_created
          - waha_connected  (QR scan is mandatory)

        Returns:
            ActivationResponse with activated=True on success.

        Raises:
            NotFoundError: If the company or onboarding record is missing.
            PreconditionFailedError: If any gate is not met.
        """
        company = await self.company_repo.get(company_id)
        if not company:
            raise NotFoundError("Company", str(company_id))

        onboarding = await self.onboarding_repo.get_by_company(company_id)
        if not onboarding:
            raise NotFoundError("OnboardingStatus", str(company_id))

        if not onboarding.is_ready_to_activate:
            reasons = self._get_blocking_reasons(onboarding)
            raise PreconditionFailedError(
                f"Company is not ready to activate. Blocking: {'; '.join(reasons)}"
            )

        # Activate
        await self.company_repo.update(company, {"status": "active"})
        await self.onboarding_repo.update(onboarding, {"activated": True})

        logger.info("Company activated", extra={"company_id": str(company_id)})
        return ActivationResponse(
            company_id=company_id,
            activated=True,
            message="Company activated successfully.",
        )

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _to_status_read(onboarding) -> OnboardingStatusRead:
        """Convert an ORM OnboardingStatus to the read schema."""
        return OnboardingStatusRead(
            id=onboarding.id,
            company_id=onboarding.company_id,
            config_saved=onboarding.config_saved,
            weaviate_ready=onboarding.weaviate_ready,
            waha_session_created=onboarding.waha_session_created,
            waha_connected=onboarding.waha_connected,
            activated=onboarding.activated,
            last_error=onboarding.last_error,
            updated_at=onboarding.updated_at,
            is_ready_to_activate=onboarding.is_ready_to_activate,
        )

    @staticmethod
    def _get_blocking_reasons(onboarding) -> List[str]:
        """Return a list of human-readable reasons blocking activation."""
        reasons: List[str] = []
        if not onboarding.config_saved:
            reasons.append("Company config has not been saved yet.")
        if not onboarding.weaviate_ready:
            reasons.append("Weaviate collection has not been created.")
        if not onboarding.waha_session_created:
            reasons.append("WAHA session has not been created.")
        if not onboarding.waha_connected:
            reasons.append(
                "WhatsApp is not connected. Scan the QR code to link your number."
            )
        return reasons

    @staticmethod
    def _build_next_steps(waha_ok: bool, weaviate_ok: bool) -> List[str]:
        """Build ordered human-readable next-step instructions."""
        steps: List[str] = []
        if not waha_ok:
            steps.append(
                "WAHA session creation failed. Retry via "
                "POST /api/v1/companies/{id}/waha/session/create."
            )
        if not weaviate_ok:
            steps.append(
                "Weaviate collection creation failed. Check Weaviate connectivity."
            )
        steps.append(
            "Scan the QR code to connect WhatsApp: "
            "GET /api/v1/companies/{id}/waha/session/qr"
        )
        steps.append(
            "Once WhatsApp is connected, activate the company: "
            "POST /api/v1/companies/{id}/activate"
        )
        return steps
