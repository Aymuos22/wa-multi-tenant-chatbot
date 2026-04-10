"""
WAHA session management API endpoints.

POST   /api/v1/companies/{company_id}/waha/session/create
GET    /api/v1/companies/{company_id}/waha/session/qr
GET    /api/v1/companies/{company_id}/waha/session/status
POST   /api/v1/companies/{company_id}/waha/session/restart
DELETE /api/v1/companies/{company_id}/waha/session
"""
import logging
from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.response import APIResponse
from app.integrations.waha.client import WAHAClient, get_waha_client
from app.repositories.company_config_repository import CompanyConfigRepository
from app.repositories.onboarding_status_repository import OnboardingStatusRepository
from app.repositories.whatsapp_session_repository import WhatsAppSessionRepository
from app.schemas.whatsapp_session import WAHAQRResponse
from app.services.waha_session_service import WAHASessionService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/companies", tags=["WAHA Sessions"])


def _get_waha_service(
    db: AsyncSession = Depends(get_db),
    waha_client: WAHAClient = Depends(get_waha_client),
) -> WAHASessionService:
    return WAHASessionService(
        config_repo=CompanyConfigRepository(db),
        session_repo=WhatsAppSessionRepository(db),
        onboarding_repo=OnboardingStatusRepository(db),
        waha_client=waha_client,
    )


@router.post(
    "/{company_id}/waha/session/create",
    response_model=APIResponse[dict],
    summary="Create WAHA session for a company",
)
async def create_waha_session(
    company_id: UUID,
    service: WAHASessionService = Depends(_get_waha_service),
) -> APIResponse[dict]:
    """
    Create or recreate a WAHA WhatsApp session for the company.

    Idempotent: safe to call multiple times if the session already
    exists in WAHA (WAHA will return the existing session).
    """
    result = await service.create_session(company_id)
    return APIResponse(
        success=True,
        message="WAHA session created.",
        data=result,
    )


@router.get(
    "/{company_id}/waha/session/qr",
    response_model=APIResponse[WAHAQRResponse],
    summary="Get WhatsApp QR code for scanning",
)
async def get_waha_qr(
    company_id: UUID,
    service: WAHASessionService = Depends(_get_waha_service),
) -> APIResponse[WAHAQRResponse]:
    """
    Return the QR code the admin must scan to link their WhatsApp number.

    After a successful scan, WAHA status moves to WORKING and
    ``onboarding_status.waha_connected`` is set to True on the next
    status poll.
    """
    result = await service.get_qr(company_id)
    config_repo = service.config_repo
    config = await config_repo.get_by_company(company_id)
    session_name = config.waha_session_name if config else "unknown"

    qr = WAHAQRResponse(
        session_name=session_name,
        qr_value=result.get("value"),
        mime=result.get("mime"),
        message="Scan this QR code with WhatsApp to connect.",
    )
    return APIResponse(success=True, data=qr)


@router.get(
    "/{company_id}/waha/session/status",
    response_model=APIResponse[dict],
    summary="Get live WAHA session status",
)
async def get_waha_session_status(
    company_id: UUID,
    service: WAHASessionService = Depends(_get_waha_service),
) -> APIResponse[dict]:
    """
    Return the current WAHA session status for a company.

    Also syncs ``onboarding_status.waha_connected`` if the status
    is WORKING, enabling polling-based activation readiness.
    """
    result = await service.get_session_status(company_id)
    return APIResponse(success=True, data=result)


@router.post(
    "/{company_id}/waha/session/restart",
    response_model=APIResponse[dict],
    summary="Restart the WAHA session",
)
async def restart_waha_session(
    company_id: UUID,
    service: WAHASessionService = Depends(_get_waha_service),
) -> APIResponse[dict]:
    """Restart the WhatsApp session, e.g. after a connection drop."""
    await service.restart_session(company_id)
    return APIResponse(
        success=True,
        message="WAHA session restart initiated.",
        data={"restarted": True},
    )


@router.delete(
    "/{company_id}/waha/session",
    response_model=APIResponse[dict],
    summary="Delete the WAHA session",
)
async def delete_waha_session(
    company_id: UUID,
    service: WAHASessionService = Depends(_get_waha_service),
) -> APIResponse[dict]:
    """
    Permanently delete the company's WAHA session.

    After deletion, the company must re-onboard (create session + scan QR)
    before it can send/receive messages again.
    """
    await service.delete_session(company_id)
    return APIResponse(
        success=True,
        message="WAHA session deleted.",
        data={"deleted": True},
    )
