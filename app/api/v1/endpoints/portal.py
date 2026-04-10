"""
Portal API — company-scoped RAG chat and admin helpers for first-party clients.

POST /api/v1/portal/chat
    Body: { company_id, message }
    Header: Authorization: Bearer <Supabase or portal token>, and/or
        X-Admin-Key (must match PORTAL_ADMIN_API_KEY when set — same as admin UI),
        OR X-Portal-Company-Key when PORTAL_COMPANY_KEYS_JSON is set without Bearer.

GET /api/v1/portal/companies/{company_id}/config
GET /api/v1/portal/companies/{company_id}/config/overview
GET /api/v1/portal/companies/{company_id}/config/prompt
GET /api/v1/portal/companies/{company_id}/config/rag
GET /api/v1/portal/companies/{company_id}/config/escalation
    Same auth as chat: admin key, Bearer (admin/user), or X-Portal-Company-Key.

POST /api/v1/portal/auth/login — DB-backed portal users.
POST /api/v1/portal/auth/bootstrap-first-admin — first admin (requires PORTAL_BOOTSTRAP_SECRET).

GET /api/v1/portal/admin/companies
GET/POST /api/v1/portal/admin/users
    Header: X-Admin-Key or Bearer (admin), when PORTAL_ADMIN_API_KEY is set.
"""
import secrets
import uuid
from typing import Any, List, Optional

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps.portal_auth import (
    portal_chat_body_with_auth,
    require_portal_company_access,
    verify_portal_admin,
)
from app.core.config import get_settings
from app.core.database import get_db
from app.core.passwords import hash_password, verify_password
from app.core.portal_tokens import create_portal_token
from app.core.exceptions import NotFoundError
from app.core.response import APIResponse
from app.integrations.embeddings.client import get_embedding_client
from app.integrations.llm.client import LLMClientProtocol, get_llm_client
from app.integrations.weaviate.client import WeaviateClient, get_weaviate_client
from app.models.company import Company
from app.models.portal_user import PortalUser
from app.repositories.company_config_repository import CompanyConfigRepository
from app.repositories.company_repository import CompanyRepository
from app.repositories.portal_user_repository import PortalUserRepository
from app.services.language_service import last_decisive_user_language_from_history
from app.schemas.common import LANGUAGE_CATALOG
from app.schemas.company_config import CompanyConfigRead
from app.schemas.portal import (
    PortalAuthLoginRequest,
    PortalAuthLoginResponse,
    PortalBootstrapRequest,
    PortalChatRequest,
    PortalChatResponse,
    PortalCompanySummary,
    PortalConfigOverviewResponse,
    PortalFallbackHandoffResponse,
    PortalIntegrationSummary,
    PortalPromptConfigResponse,
    PortalRagConfigResponse,
    PortalRagDefaultsResponse,
    PortalUserCreateRequest,
    PortalUserPublic,
    RagSourceItem,
    PortalTwilioConfigUpdateRequest,
    PortalTwilioConfigUpdateResponse,
)
from app.services.fallback_service import FallbackService
from app.services.rag_service import RAGService

router = APIRouter(prefix="/portal", tags=["Portal"])


def _portal_rag_defaults() -> PortalRagDefaultsResponse:
    s = get_settings()
    return PortalRagDefaultsResponse(
        score_threshold=s.rag_score_threshold,
        top_k=s.rag_top_k,
        hybrid_alpha=s.rag_hybrid_alpha,
        rag_embeddings_enabled=s.rag_embeddings_enabled,
        rag_conversation_turns=s.rag_conversation_turns,
        rag_augment_search_with_history=s.rag_augment_search_with_history,
    )


async def _get_company_config_or_404(
    db: AsyncSession, company_id: uuid.UUID
):
    company_repo = CompanyRepository(db)
    config_repo = CompanyConfigRepository(db)
    company = await company_repo.get(company_id)
    if not company:
        raise NotFoundError("Company", str(company_id))
    config = await config_repo.get_by_company(company_id)
    if not config:
        raise NotFoundError("CompanyConfig", str(company_id))
    return config


def _portal_user_public(user: PortalUser) -> PortalUserPublic:
    return PortalUserPublic(
        id=user.id,
        username=user.username,
        role=user.role,  # type: ignore[arg-type]
        company_id=user.company_id,
        is_active=user.is_active,
    )


def _build_rag_service(
    db: AsyncSession,
    weaviate: WeaviateClient,
    llm: LLMClientProtocol,
) -> RAGService:
    s = get_settings()
    return RAGService(
        config_repo=CompanyConfigRepository(db),
        weaviate_client=weaviate,
        llm_client=llm,
        fallback_service=FallbackService(),
        default_top_k=s.rag_top_k,
        default_score_threshold=s.rag_score_threshold,
        default_hybrid_alpha=s.rag_hybrid_alpha,
        default_conversation_turns=s.rag_conversation_turns,
        augment_search_with_history=s.rag_augment_search_with_history,
        embedding_client=get_embedding_client(),
    )


# ------------------------------------------------------------------ #
# Company config (read) — same auth as portal chat
# ------------------------------------------------------------------ #


@router.get(
    "/companies/{company_id}/config",
    response_model=APIResponse[CompanyConfigRead],
    summary="Get full company config (portal)",
)
async def portal_get_company_config(
    company_id: uuid.UUID,
    _: uuid.UUID = Depends(require_portal_company_access),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """Return the same payload as ``GET /companies/{id}/config`` with portal auth."""
    config = await _get_company_config_or_404(db, company_id)
    return APIResponse(success=True, data=CompanyConfigRead.model_validate(config))


@router.get(
    "/companies/{company_id}/config/overview",
    response_model=APIResponse[PortalConfigOverviewResponse],
    summary="Get prompt, RAG, escalation, integration summary (portal)",
)
async def portal_get_config_overview(
    company_id: uuid.UUID,
    _: uuid.UUID = Depends(require_portal_company_access),
    db: AsyncSession = Depends(get_db),
) -> Any:
    """One response grouping prompt, RAG JSON, escalation JSON, and integration IDs."""
    config = await _get_company_config_or_404(db, company_id)
    g = _portal_rag_defaults()
    data = PortalConfigOverviewResponse(
        company_id=config.company_id,
        updated_at=config.updated_at,
        prompt=PortalPromptConfigResponse(
            system_prompt=config.system_prompt,
            default_language=config.default_language,
            supported_languages=list(config.supported_languages or ["english"]),
        ),
        rag=PortalRagConfigResponse(
            rag_config_json=config.rag_config_json,
            global_defaults=g,
        ),
        escalation=PortalFallbackHandoffResponse(
            fallback_config_json=config.fallback_config_json,
            handoff_config_json=config.handoff_config_json,
            business_hours_json=config.business_hours_json,
        ),
        integration=PortalIntegrationSummary(
            weaviate_collection=config.weaviate_collection,
            waha_session_name=config.waha_session_name,
            whatsapp_provider=getattr(config, "whatsapp_provider", None),
            twilio_whatsapp_number=getattr(config, "twilio_whatsapp_number", None),
            is_active=config.is_active,
        ),
        language_catalog=list(LANGUAGE_CATALOG),
    )
    return APIResponse(success=True, data=data)


@router.get(
    "/companies/{company_id}/config/prompt",
    response_model=APIResponse[PortalPromptConfigResponse],
    summary="Get system prompt and language settings (portal)",
)
async def portal_get_prompt_config(
    company_id: uuid.UUID,
    _: uuid.UUID = Depends(require_portal_company_access),
    db: AsyncSession = Depends(get_db),
) -> Any:
    config = await _get_company_config_or_404(db, company_id)
    data = PortalPromptConfigResponse(
        system_prompt=config.system_prompt,
        default_language=config.default_language,
        supported_languages=list(config.supported_languages or ["english"]),
    )
    return APIResponse(success=True, data=data)


@router.get(
    "/companies/{company_id}/config/rag",
    response_model=APIResponse[PortalRagConfigResponse],
    summary="Get RAG JSON + server defaults (portal)",
)
async def portal_get_rag_config(
    company_id: uuid.UUID,
    _: uuid.UUID = Depends(require_portal_company_access),
    db: AsyncSession = Depends(get_db),
) -> Any:
    config = await _get_company_config_or_404(db, company_id)
    data = PortalRagConfigResponse(
        rag_config_json=config.rag_config_json,
        global_defaults=_portal_rag_defaults(),
    )
    return APIResponse(success=True, data=data)


@router.get(
    "/companies/{company_id}/config/escalation",
    response_model=APIResponse[PortalFallbackHandoffResponse],
    summary="Get fallback, handoff, business hours JSON (portal)",
)
async def portal_get_escalation_config(
    company_id: uuid.UUID,
    _: uuid.UUID = Depends(require_portal_company_access),
    db: AsyncSession = Depends(get_db),
) -> Any:
    config = await _get_company_config_or_404(db, company_id)
    data = PortalFallbackHandoffResponse(
        fallback_config_json=config.fallback_config_json,
        handoff_config_json=config.handoff_config_json,
        business_hours_json=config.business_hours_json,
    )
    return APIResponse(success=True, data=data)


@router.post(
    "/chat",
    response_model=APIResponse[PortalChatResponse],
    summary="Run RAG for a company (portal)",
)
async def portal_chat(
    body: PortalChatRequest = Depends(portal_chat_body_with_auth),
    db: AsyncSession = Depends(get_db),
    weaviate_client: WeaviateClient = Depends(get_weaviate_client),
    llm_client: LLMClientProtocol = Depends(get_llm_client),
    background_tasks: BackgroundTasks = BackgroundTasks(),
) -> Any:
    """
    GPT-style backend: one question, one answer, against the company's Weaviate
    collection and config.  Does not create a conversation row (stateless).
    """
    rag = _build_rag_service(db, weaviate_client, llm_client)
    transcript: Optional[str] = None
    if body.history:
        lines: List[str] = []
        for turn in body.history:
            label = "User" if turn.role == "user" else "Assistant"
            lines.append(f"{label}: {turn.content}")
        transcript = "\n".join(lines)[:4000]

    sticky = last_decisive_user_language_from_history(body.history)
    raw = await rag.process_query(
        company_id=body.company_id,
        query=body.message,
        conversation_id=None,
        message_id=None,
        background_tasks=background_tasks,  # retrieval log runs after HTTP response is sent
        conversation_transcript=transcript,
        conversation_reply_language=sticky,
    )
    sources = [
        RagSourceItem(
            file_name=s.get("file_name") or "",
            document_id=s.get("document_id"),
            chunk_index=s.get("chunk_index"),
            score=s.get("score"),
        )
        for s in (raw.get("sources") or [])
    ]
    data = PortalChatResponse(
        answer=raw["answer"],
        response_type=raw["response_type"],
        language=raw["language"],
        detected_language=raw["detected_language"],
        top_score=raw.get("top_score"),
        sources=sources or None,
    )
    return APIResponse(success=True, data=data)


@router.post(
    "/auth/login",
    response_model=APIResponse[PortalAuthLoginResponse],
    summary="Portal login (DB user)",
)
async def portal_login(
    body: PortalAuthLoginRequest,
    db: AsyncSession = Depends(get_db),
) -> Any:
    repo = PortalUserRepository(db)
    user = await repo.get_by_username(body.username.strip())
    settings = get_settings()
    if (
        not user
        or not user.is_active
        or not verify_password(body.password, user.password_hash)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password.",
        )
    token = create_portal_token(
        str(user.id),
        user.role,
        str(user.company_id) if user.company_id else None,
    )
    data = PortalAuthLoginResponse(
        access_token=token,
        token_type="bearer",
        expires_in=settings.portal_token_max_age_seconds,
        user=_portal_user_public(user),
    )
    return APIResponse(success=True, data=data)


@router.post(
    "/auth/bootstrap-first-admin",
    response_model=APIResponse[PortalUserPublic],
    status_code=status.HTTP_201_CREATED,
    summary="Create first portal admin (empty portal_users table only)",
)
async def portal_bootstrap_first_admin(
    body: PortalBootstrapRequest,
    db: AsyncSession = Depends(get_db),
) -> Any:
    settings = get_settings()
    if not settings.portal_bootstrap_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Portal bootstrap is disabled (set PORTAL_BOOTSTRAP_SECRET).",
        )
    if not secrets.compare_digest(
        settings.portal_bootstrap_secret, body.bootstrap_secret
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid bootstrap secret.",
        )
    repo = PortalUserRepository(db)
    if await repo.count_all() > 0:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Portal users already exist; bootstrap is no longer allowed.",
        )
    if await repo.get_by_username(body.username.strip()):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists.",
        )
    user = await repo.create(
        {
            "username": body.username.strip(),
            "password_hash": hash_password(body.password),
            "role": "admin",
            "company_id": None,
            "is_active": True,
        }
    )
    return APIResponse(success=True, data=_portal_user_public(user))


@router.get(
    "/admin/users",
    response_model=APIResponse[List[PortalUserPublic]],
    summary="List portal users",
)
async def portal_admin_list_users(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_portal_admin),
) -> Any:
    repo = PortalUserRepository(db)
    rows = await repo.list_all(limit=500)
    return APIResponse(
        success=True, data=[_portal_user_public(u) for u in rows]
    )


@router.post(
    "/admin/users",
    response_model=APIResponse[PortalUserPublic],
    status_code=status.HTTP_201_CREATED,
    summary="Create portal user",
)
async def portal_admin_create_user(
    body: PortalUserCreateRequest,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_portal_admin),
) -> Any:
    if body.role == "user":
        company = await db.get(Company, body.company_id)
        if company is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Company not found.",
            )
    repo = PortalUserRepository(db)
    username = body.username.strip()
    if await repo.get_by_username(username):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Username already exists.",
        )
    user = await repo.create(
        {
            "username": username,
            "password_hash": hash_password(body.password),
            "role": body.role,
            "company_id": body.company_id,
            "is_active": True,
        }
    )
    return APIResponse(success=True, data=_portal_user_public(user))


@router.get(
    "/admin/companies",
    response_model=APIResponse[List[PortalCompanySummary]],
    summary="List companies (portal admin)",
    status_code=status.HTTP_200_OK,
)
async def portal_admin_list_companies(
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_portal_admin),
) -> Any:
    """Minimal company list for admin clients (e.g. onboarding tools)."""
    repo = CompanyRepository(db)
    rows = await repo.get_all(limit=500, offset=0)
    data = [
        PortalCompanySummary(
            id=c.id,
            name=c.name,
            display_name=c.display_name,
            status=c.status,
        )
        for c in rows
    ]
    return APIResponse(success=True, data=data)


@router.post(
    "/admin/companies/{company_id}/twilio",
    response_model=APIResponse[PortalTwilioConfigUpdateResponse],
    summary="Configure Twilio WhatsApp for a company (admin)",
)
async def portal_admin_configure_twilio(
    company_id: uuid.UUID,
    body: PortalTwilioConfigUpdateRequest,
    db: AsyncSession = Depends(get_db),
    _: None = Depends(verify_portal_admin),
) -> Any:
    """
    Store per-company Twilio credentials and WhatsApp number.

    This enables multi-tenant Twilio where each company brings its own Twilio account.
    """
    cfg = await _get_company_config_or_404(db, company_id)

    twilio_number = body.twilio_whatsapp_number.strip()
    if not twilio_number.startswith("whatsapp:"):
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="twilio_whatsapp_number must start with 'whatsapp:'.",
        )

    # Enforce uniqueness at API-level too (DB unique index also exists).
    config_repo = CompanyConfigRepository(db)
    existing = await config_repo.get_by_twilio_number(twilio_number)
    if existing is not None and str(existing.company_id) != str(company_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This Twilio WhatsApp number is already assigned to another company.",
        )

    # Apply updates (token stored encrypted by ORM property setter).
    cfg.twilio_whatsapp_number = twilio_number
    cfg.twilio_account_sid = body.twilio_account_sid.strip()
    cfg.twilio_auth_token = body.twilio_auth_token
    if body.enable_twilio_provider:
        cfg.whatsapp_provider = "twilio"

    await db.commit()
    await db.refresh(cfg)

    data = PortalTwilioConfigUpdateResponse(
        company_id=cfg.company_id,
        whatsapp_provider=cfg.whatsapp_provider,
        twilio_whatsapp_number=cfg.twilio_whatsapp_number,
        twilio_account_sid=cfg.twilio_account_sid,
        has_twilio_auth_token=bool(cfg.twilio_auth_token),
    )
    return APIResponse(success=True, data=data, message="Twilio configuration saved.")
