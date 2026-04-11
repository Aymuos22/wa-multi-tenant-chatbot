"""
Webhook endpoints for WhatsApp providers.

Supported providers
-------------------
WAHA  – POST /api/v1/webhooks/waha/messages
        POST /api/v1/webhooks/waha/{company_id}/messages  (dedicated WAHA Core)
Twilio – POST /api/v1/webhooks/twilio/messages

Design rules (apply to both providers)
--------------------------------------
1. **Always return 200** – non-200 causes the provider to retry indefinitely.
   All internal errors are caught and logged; only an acknowledgement is
   returned.

2. **Idempotency** – the external message ID (WAHA ``id`` / Twilio
   ``MessageSid``) is stored in ``Message.waha_message_id`` so duplicate
   deliveries are silently ignored.

3. **Conversation mode** – if ``current_mode == "agent"`` the message is
   stored but RAG does NOT run and no auto-reply is sent.

4. **Human-request detection** – if the message contains a recognised
   human-request phrase, a Handoff is created and an acknowledgement is sent;
   RAG is NOT run.

5. **Low-confidence escalation** – if RAG returns a score below the configured
   threshold AND ``handoff_on_low_confidence`` is enabled, a Handoff is
   created instead of the fallback message.

6. **Non-message events** – WAHA ``session.status``, ``qr``, etc. are
   acknowledged and ignored.  Twilio ``NumMedia > 0`` messages are currently
   acknowledged but not replied to (text-only support).
"""
import logging
from typing import Any, Awaitable, Callable, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, Form, Header, Request
from fastapi.responses import Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_db
from app.core.response import APIResponse
from app.integrations.embeddings.client import get_embedding_client
from app.integrations.llm.client import LLMClientProtocol, get_llm_client
from app.integrations.s3.client import get_storage_client
from app.integrations.twilio.client import TwilioClient
from app.integrations.twilio.signature import is_valid_twilio_request
from app.integrations.waha.client import WAHAClient, get_waha_client
from app.integrations.weaviate.client import WeaviateClient, get_weaviate_client
from app.repositories.company_config_repository import CompanyConfigRepository
from app.repositories.conversation_repository import ConversationRepository
from app.repositories.handoff_repository import HandoffRepository
from app.repositories.message_repository import MessageRepository
from app.repositories.whatsapp_session_repository import WhatsAppSessionRepository
from app.schemas.webhook import WAHAWebhookEvent, WebhookAckResponse
from app.services.conversation_service import ConversationService
from app.services.fallback_service import FallbackService
from app.services.handoff_service import HandoffService
from app.services.language_service import (
    detect_language,
    normalize_query,
    resolve_reply_language,
)
from app.services.rag_service import RAGService
from app.utils.bot_detection import block_conversation, is_bot_flood
from app.utils.handoff_keywords import get_handoff_acknowledgement, is_human_request

logger = logging.getLogger(__name__)

router = APIRouter(tags=["webhooks"])

# TwiML empty response — tells Twilio we handled the message (no reply via TwiML).
_TWIML_ACK = '<?xml version="1.0" encoding="UTF-8"?><Response></Response>'


# ------------------------------------------------------------------ #
# Service builder helpers
# ------------------------------------------------------------------ #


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


def _build_conv_service(db: AsyncSession) -> ConversationService:
    return ConversationService(
        conversation_repo=ConversationRepository(db),
        message_repo=MessageRepository(db),
    )


def _build_handoff_service(db: AsyncSession) -> HandoffService:
    return HandoffService(
        handoff_repo=HandoffRepository(db),
        conversation_repo=ConversationRepository(db),
        message_repo=MessageRepository(db),
    )


# ------------------------------------------------------------------ #
# Shared inbound filter helpers
# ------------------------------------------------------------------ #


def _extract_phone(wa_id: str) -> str:
    """
    Normalise a WhatsApp ID to E.164-like format.

    Input:  ``911234567890@c.us`` or ``+911234567890@s.whatsapp.net``
    Output: ``+911234567890``
    """
    phone = wa_id.split("@")[0].lstrip("+")
    return f"+{phone}"


def _should_ignore_inbound(payload) -> tuple[bool, str]:
    """
    Decide whether this inbound WAHA payload should be ignored (no RAG, no reply).

    We only want to reply to real 1:1 customer messages. We ignore:
    - Messages sent by "me" (fromMe)
    - Group chats (chatId/@g.us)
    - Broadcast / status traffic (status@broadcast, isBroadcast)
    - Channels / newsletters (isNewsletter, @newsletter)
    - Non-text / empty bodies
    """
    if payload is None:
        return True, "no_payload"

    body = (payload.body or "").strip()
    if not body:
        return True, "empty_body"

    if payload.from_me is True:
        return True, "from_me"

    chat_id = (payload.chat_id or payload.from_ or "").lower()
    from_ = (payload.from_ or "").lower()

    if from_ == "status@broadcast" or chat_id == "status@broadcast":
        return True, "status_broadcast"

    if chat_id.endswith("@g.us") or from_.endswith("@g.us") or payload.is_group is True:
        return True, "group_chat"

    if payload.is_broadcast is True:
        return True, "broadcast"

    if payload.is_newsletter is True or chat_id.endswith("@newsletter"):
        return True, "newsletter"

    return False, "ok"


def _is_low_confidence(top_score, threshold: float) -> bool:
    """Return True when top_score is None or below the threshold."""
    return top_score is None or float(top_score) < threshold


# ------------------------------------------------------------------ #
# WAHA-specific helpers (agent activity detection)
# ------------------------------------------------------------------ #


async def _handle_agent_activity_message(
    *,
    db: AsyncSession,
    company_id,
    session_name: str,
    payload,
) -> None:
    """
    When the business owner/admin is actively chatting from the connected number
    ("fromMe" messages), pause the bot for that specific customer conversation.
    """
    body = (payload.body or "").strip()
    if not body:
        return

    chat_id = payload.chat_id
    if not chat_id:
        return

    chat_lower = chat_id.lower()
    if (
        chat_lower == "status@broadcast"
        or chat_lower.endswith("@g.us")
        or chat_lower.endswith("@newsletter")
    ):
        return

    conv_svc = _build_conv_service(db)
    customer_phone = _extract_phone(chat_id)
    conv = await conv_svc.create_or_get_conversation(company_id, customer_phone)

    await conv_svc.append_message(
        conversation_id=conv.id,
        company_id=company_id,
        sender_type="agent",
        message_text=body,
        response_type="manual",
        waha_message_id=payload.id,
    )

    conv_repo = ConversationRepository(db)
    await conv_repo.update(conv, {"current_mode": "agent"})
    conv.current_mode = "agent"

    logger.info(
        "Agent activity detected; bot paused for conversation",
        extra={
            "conversation_id": str(conv.id),
            "company_id": str(company_id),
            "session": session_name,
            "customer_phone": customer_phone,
        },
    )


async def _maybe_resume_bot_mode_if_inactive(
    *,
    db: AsyncSession,
    conversation,
) -> bool:
    """
    If conversation is in agent mode but the human hasn't sent any messages
    recently, switch back to bot mode.
    """
    if getattr(conversation, "current_mode", None) != "agent":
        return False

    s = get_settings()
    inactivity_minutes = int(s.whatsapp_agent_inactivity_minutes or 15)
    try:
        config_repo = CompanyConfigRepository(db)
        cfg = await config_repo.get_by_company(conversation.company_id)
        if cfg and getattr(cfg, "whatsapp_agent_inactivity_minutes", None) is not None:
            inactivity_minutes = int(cfg.whatsapp_agent_inactivity_minutes)
    except Exception:
        pass

    msg_repo = MessageRepository(db)
    recent = await msg_repo.list_recent_for_conversation(conversation.id, limit=30)
    last_agent_ts = None
    for m in reversed(recent or []):
        if getattr(m, "sender_type", None) == "agent":
            last_agent_ts = getattr(m, "created_at", None)
            break

    if last_agent_ts is None:
        conv_repo = ConversationRepository(db)
        await conv_repo.update(conversation, {"current_mode": "bot"})
        conversation.current_mode = "bot"
        return True

    from datetime import datetime, timezone

    now = datetime.now(timezone.utc)
    elapsed = (now - last_agent_ts).total_seconds() / 60.0
    if elapsed >= inactivity_minutes:
        conv_repo = ConversationRepository(db)
        await conv_repo.update(conversation, {"current_mode": "bot"})
        conversation.current_mode = "bot"
        logger.info(
            "Agent inactive; bot resumed",
            extra={
                "conversation_id": str(conversation.id),
                "inactive_minutes": round(elapsed, 2),
                "threshold_minutes": inactivity_minutes,
            },
        )
        return True

    return False


# ------------------------------------------------------------------ #
# Shared message-processing core
# ------------------------------------------------------------------ #


async def _process_inbound_message(
    *,
    company_id,
    customer_phone: str,
    message_text: str,
    external_message_id: Optional[str],
    db: AsyncSession,
    weaviate_client: WeaviateClient,
    llm_client: LLMClientProtocol,
    send_reply: Callable[[str], Awaitable[None]],
) -> None:
    """
    Shared processing core for inbound WhatsApp messages.

    Handles conversation management, deduplication, language detection,
    RAG retrieval, handoff creation, and reply delivery.  Both the WAHA
    and Twilio webhook handlers call this function, supplying their own
    ``send_reply`` callable so the transport layer stays out of this logic.

    Args:
        company_id:          UUID of the tenant.
        customer_phone:      Customer's phone in E.164 format (+XXXXXXXXXXX).
        message_text:        Raw message body.
        external_message_id: Provider-specific message ID for deduplication
                             (WAHA ``id`` or Twilio ``MessageSid``).
        db:                  Async database session.
        weaviate_client:     Weaviate client for RAG retrieval.
        llm_client:          LLM client for answer generation.
        send_reply:          Async callable ``(text: str) -> None`` that sends
                             the reply back to the customer via the appropriate
                             provider.
    """
    # ── Conversation ──────────────────────────────────────────────────
    conv_svc = _build_conv_service(db)
    conv = await conv_svc.create_or_get_conversation(company_id, customer_phone)
    sticky_reply_lang = conv.detected_language

    # ── Bot / spam: reject already-blocked senders immediately ────────
    if getattr(conv, "is_blocked", False):
        logger.info(
            "Inbound message from blocked sender ignored",
            extra={
                "conversation_id": str(conv.id),
                "company_id": str(company_id),
                "customer_phone": customer_phone,
                "block_reason": getattr(conv, "block_reason", None),
            },
        )
        return

    # ── Deduplication ─────────────────────────────────────────────────
    if external_message_id:
        msg_repo = MessageRepository(db)
        existing = await msg_repo.get_by_waha_id(external_message_id)
        if existing is not None:
            logger.debug(
                "Duplicate message ignored",
                extra={"external_message_id": external_message_id},
            )
            return

    # ── Language detection ────────────────────────────────────────────
    lang = detect_language(message_text)

    # ── Store customer message ────────────────────────────────────────
    customer_msg = await conv_svc.append_message(
        conversation_id=conv.id,
        company_id=company_id,
        sender_type="customer",
        message_text=message_text,
        normalized_text=normalize_query(message_text, lang),
        language=lang,
        waha_message_id=external_message_id,
    )

    # ── Bot / spam: run detection on accumulated history ──────────────
    s = get_settings()
    if s.bot_protection_enabled:
        _msg_repo_bot = MessageRepository(db)
        recent_customer_msgs = await _msg_repo_bot.list_recent_customer_messages(
            conv.id, limit=20
        )
        block_reason = is_bot_flood(
            recent_customer_msgs,
            window_seconds=s.bot_rate_window_seconds,
            max_messages=s.bot_max_messages_per_window,
            max_identical=s.bot_max_identical_messages,
            burst_count=s.bot_burst_count,
            burst_interval_seconds=s.bot_burst_interval_seconds,
        )
        if block_reason:
            await block_conversation(conv, block_reason, db)
            return

    config_repo = CompanyConfigRepository(db)
    config = await config_repo.get_by_company(company_id)
    supported = list((config.supported_languages or ["english"]) if config else ["english"])
    default_lang = (config.default_language or "english") if config else "english"
    reply_lang = resolve_reply_language(
        message_text,
        sticky_reply_lang,
        supported,
        default_lang,
    )
    await conv_svc.refresh_reply_language_after_customer_message(conv, message_text)

    # ── Agent mode: store only, no auto-reply ─────────────────────────
    if conv.current_mode == "agent":
        await _maybe_resume_bot_mode_if_inactive(db=db, conversation=conv)
    if conv.current_mode == "agent":
        logger.info(
            "Conversation in agent mode; skipping RAG",
            extra={"conversation_id": str(conv.id)},
        )
        return

    # ── Phase 3: Human-request keyword detection ──────────────────────
    handoff_config = (config.handoff_config_json or {}) if config else {}
    custom_keywords = handoff_config.get("human_request_keywords", [])

    if is_human_request(message_text, custom_keywords=custom_keywords):
        await _handle_handoff_and_reply(
            reason="keyword_detected",
            message_text=message_text,
            conv=conv,
            company_id=company_id,
            lang=reply_lang,
            handoff_config=handoff_config,
            db=db,
            send_reply=send_reply,
        )
        return

    # ── Run RAG ───────────────────────────────────────────────────────
    s = get_settings()
    msg_repo_for_hist = MessageRepository(db)
    prior_limit = max(10, s.rag_conversation_turns + 4)
    prior_msgs = await msg_repo_for_hist.list_recent_for_conversation(
        conv.id, limit=prior_limit
    )
    if prior_msgs and prior_msgs[-1].id == customer_msg.id:
        prior_msgs = prior_msgs[:-1]

    rag_svc = _build_rag_service(db, weaviate_client, llm_client)
    rag_result = await rag_svc.process_query(
        company_id=company_id,
        query=message_text,
        conversation_id=conv.id,
        message_id=customer_msg.id,
        conversation_messages=prior_msgs,
        conversation_reply_language=sticky_reply_lang,
    )

    answer = rag_result["answer"]
    response_type = rag_result["response_type"]
    top_score = rag_result.get("top_score")

    # ── Phase 3: Low-confidence escalation ───────────────────────────
    if rag_result.get("fallback_triggered"):
        handoff_on_low_conf = handoff_config.get("handoff_on_low_confidence", False)
        low_conf_threshold = handoff_config.get("low_confidence_handoff_threshold", 0.2)
        if handoff_on_low_conf and _is_low_confidence(top_score, low_conf_threshold):
            await _handle_handoff_and_reply(
                reason=f"low_confidence (score={top_score})",
                message_text=message_text,
                conv=conv,
                company_id=company_id,
                lang=reply_lang,
                handoff_config=handoff_config,
                db=db,
                send_reply=send_reply,
            )
            return

    # ── Store bot response ────────────────────────────────────────────
    await conv_svc.append_message(
        conversation_id=conv.id,
        company_id=company_id,
        sender_type="bot",
        message_text=answer,
        language=rag_result.get("language"),
        response_type=response_type,
    )

    # ── Deliver reply ─────────────────────────────────────────────────
    try:
        await send_reply(answer)
    except Exception as exc:
        logger.error(
            "Failed to send reply",
            extra={"company_id": str(company_id), "error": str(exc)},
        )


async def _handle_handoff_and_reply(
    *,
    reason: str,
    message_text: str,
    conv,
    company_id,
    lang: str,
    handoff_config: dict,
    db: AsyncSession,
    send_reply: Callable[[str], Awaitable[None]],
) -> None:
    """Create a handoff and send an acknowledgement via the provider's send_reply."""
    handoff_svc = _build_handoff_service(db)
    try:
        await handoff_svc.request_handoff(
            company_id=company_id,
            conversation=conv,
            reason=reason,
            requested_by="customer",
        )
    except Exception as exc:
        logger.error("Failed to create handoff", extra={"error": str(exc)})

    ack_text = get_handoff_acknowledgement(handoff_config, lang)
    try:
        await send_reply(ack_text)
    except Exception as exc:
        logger.error(
            "Failed to send handoff acknowledgement",
            extra={"error": str(exc)},
        )


# ------------------------------------------------------------------ #
# WAHA webhook endpoints
# ------------------------------------------------------------------ #


@router.post(
    "/waha/messages",
    response_model=APIResponse[WebhookAckResponse],
    summary="Receive WAHA webhook events",
)
async def receive_waha_webhook(
    event: WAHAWebhookEvent,
    db: AsyncSession = Depends(get_db),
    waha_client: WAHAClient = Depends(get_waha_client),
    weaviate_client: WeaviateClient = Depends(get_weaviate_client),
    llm_client: LLMClientProtocol = Depends(get_llm_client),
) -> Any:
    """
    Handle all incoming WAHA webhook events.

    Always returns 200 so WAHA does not retry.
    """
    try:
        await _handle_waha_event(event, db, waha_client, weaviate_client, llm_client)
    except Exception as exc:
        logger.error(
            "Webhook processing error (suppressed to avoid WAHA retry)",
            extra={
                "event_type": event.event,
                "session": event.session,
                "error": str(exc),
            },
        )

    return APIResponse(
        success=True,
        data=WebhookAckResponse(acknowledged=True, message="Event processed."),
    )


@router.post(
    "/waha/{company_id}/messages",
    response_model=APIResponse[WebhookAckResponse],
    summary="Receive WAHA webhook events (company-specific, WAHA Core)",
)
async def receive_waha_webhook_for_company(
    company_id: UUID,
    event: WAHAWebhookEvent,
    db: AsyncSession = Depends(get_db),
    weaviate_client: WeaviateClient = Depends(get_weaviate_client),
    llm_client: LLMClientProtocol = Depends(get_llm_client),
) -> Any:
    """
    Option B: One WAHA Core instance per company.

    WAHA Core supports only a single session named ``default``. Because the
    session name can no longer route the tenant, the WAHA instance must be
    configured to call this company-specific webhook URL.
    """
    try:
        config_repo = CompanyConfigRepository(db)
        cfg = await config_repo.get_by_company(company_id)
        if not cfg:
            return APIResponse(
                success=True,
                data=WebhookAckResponse(acknowledged=True, message="Unknown company."),
            )
        base_url = getattr(cfg, "waha_base_url_override", None)
        api_key = getattr(cfg, "waha_api_key_override", None)
        waha_client = WAHAClient(
            base_url=base_url or get_settings().waha_base_url,
            api_key=api_key or get_settings().waha_api_key,
            timeout=get_settings().waha_timeout_seconds,
        )
        await _handle_waha_event_for_company(
            company_id=company_id,
            event=event,
            db=db,
            waha_client=waha_client,
            weaviate_client=weaviate_client,
            llm_client=llm_client,
        )
    except Exception as exc:
        logger.error(
            "Company webhook processing error (suppressed to avoid WAHA retry)",
            extra={
                "event_type": event.event,
                "company_id": str(company_id),
                "session": event.session,
                "error": str(exc),
            },
        )

    return APIResponse(
        success=True,
        data=WebhookAckResponse(acknowledged=True, message="Event processed."),
    )


async def _handle_waha_event(
    event: WAHAWebhookEvent,
    db: AsyncSession,
    waha_client: WAHAClient,
    weaviate_client: WeaviateClient,
    llm_client: LLMClientProtocol,
) -> None:
    """Route event by type. Only ``message`` events with a body trigger processing."""
    if event.event != "message":
        logger.debug("Non-message webhook event ignored: %s", event.event)
        return

    payload = event.payload
    if payload is not None and payload.from_me is True:
        session_repo = WhatsAppSessionRepository(db)
        wa_session = await session_repo.get_by_session_name(event.session)
        if wa_session is None:
            return
        await _handle_agent_activity_message(
            db=db,
            company_id=wa_session.company_id,
            session_name=event.session,
            payload=payload,
        )
        return

    ignore, reason = _should_ignore_inbound(payload)
    if ignore:
        logger.info(
            "Webhook inbound ignored",
            extra={
                "reason": reason,
                "event_type": event.event,
                "session": event.session,
                "from": getattr(payload, "from_", None) if payload else None,
                "chatId": getattr(payload, "chat_id", None) if payload else None,
            },
        )
        return

    session_name = event.session
    from_ = payload.from_
    if not from_:
        return

    session_repo = WhatsAppSessionRepository(db)
    wa_session = await session_repo.get_by_session_name(session_name)
    if wa_session is None:
        logger.warning("Unknown WAHA session", extra={"session": session_name})
        return

    company_id = wa_session.company_id
    await _handle_waha_event_for_company(
        company_id=company_id,
        event=event,
        db=db,
        waha_client=waha_client,
        weaviate_client=weaviate_client,
        llm_client=llm_client,
        forced_session_name=session_name,
    )


async def _handle_waha_event_for_company(
    *,
    company_id,
    event: WAHAWebhookEvent,
    db: AsyncSession,
    waha_client: WAHAClient,
    weaviate_client: WeaviateClient,
    llm_client: LLMClientProtocol,
    forced_session_name: Optional[str] = None,
) -> None:
    """
    Shared WAHA processing logic once company_id is known.

    forced_session_name:
      - When using session-name routing (WAHA PLUS), pass event.session.
      - For WAHA Core dedicated instances, use "default".
    """
    payload = event.payload
    ignore, reason = _should_ignore_inbound(payload)
    if ignore and not (payload is not None and payload.from_me is True):
        logger.info(
            "Webhook inbound ignored",
            extra={
                "reason": reason,
                "event_type": event.event,
                "company_id": str(company_id),
                "from": getattr(payload, "from_", None) if payload else None,
                "chatId": getattr(payload, "chat_id", None) if payload else None,
            },
        )
        return

    if payload is not None and payload.from_me is True:
        await _handle_agent_activity_message(
            db=db,
            company_id=company_id,
            session_name=forced_session_name or "default",
            payload=payload,
        )
        return

    if payload is None or not payload.body or not payload.from_:
        return

    if forced_session_name:
        session_name = forced_session_name
    else:
        config_repo = CompanyConfigRepository(db)
        cfg = await config_repo.get_by_company(company_id)
        session_name = (
            "default"
            if (cfg and getattr(cfg, "waha_dedicated_instance", False) is True)
            else event.session
        )

    from_ = payload.from_
    customer_phone = _extract_phone(from_)
    message_text = payload.body
    waha_msg_id = payload.id

    # Build a WAHA-specific send_reply capturing session + recipient JID.
    chat_id = from_ if "@" in from_ else f"{from_.lstrip('+')}@c.us"

    async def _waha_send_reply(text: str) -> None:
        await waha_client.send_text(
            session_name=session_name,
            chat_id=chat_id,
            text=text,
        )

    await _process_inbound_message(
        company_id=company_id,
        customer_phone=customer_phone,
        message_text=message_text,
        external_message_id=waha_msg_id,
        db=db,
        weaviate_client=weaviate_client,
        llm_client=llm_client,
        send_reply=_waha_send_reply,
    )


# ------------------------------------------------------------------ #
# Twilio webhook endpoint
# ------------------------------------------------------------------ #


@router.post(
    "/twilio/messages",
    summary="Receive Twilio WhatsApp webhook events",
)
async def receive_twilio_webhook(
    request: Request,
    MessageSid: str = Form(...),
    From: str = Form(...),
    To: str = Form(...),
    Body: str = Form(default=""),
    NumMedia: int = Form(default=0),
    x_twilio_signature: str | None = Header(
        default=None, alias="X-Twilio-Signature"
    ),
    db: AsyncSession = Depends(get_db),
    weaviate_client: WeaviateClient = Depends(get_weaviate_client),
    llm_client: LLMClientProtocol = Depends(get_llm_client),
) -> Response:
    """
    Handle inbound WhatsApp messages delivered by Twilio.

    Twilio posts ``application/x-www-form-urlencoded`` to this URL when a
    customer sends a WhatsApp message to your Twilio number.

    Response is an empty TwiML ``<Response/>`` (HTTP 200) so Twilio does not
    retry.  The actual reply is sent asynchronously via the Twilio Messages API
    by ``TwilioClient.send_text``.

    Routing:
        ``To`` (Twilio sender number) → ``CompanyConfig.twilio_whatsapp_number``
        → company_id.

    Media messages (NumMedia > 0) are acknowledged but not replied to
    (text-only bot support).
    """
    try:
        s = get_settings()
        if s.twilio_validate_signature:
            # Resolve company by To, then validate signature using the correct Auth Token.
            to_wa = To if To.startswith("whatsapp:") else f"whatsapp:{To}"
            config_repo = CompanyConfigRepository(db)
            cfg = await config_repo.get_by_twilio_number(to_wa)
            token = cfg.twilio_auth_token if cfg else None
            if not token:
                raise RuntimeError(
                    f"No per-company Twilio auth token configured for {to_wa!r}; "
                    "save credentials via the portal before enabling signature validation."
                )

            form = await request.form()
            params = {str(k): str(v) for k, v in form.items()}

            # Build best-effort public URL. Prefer forwarded headers in reverse-proxy setups.
            proto = request.headers.get("x-forwarded-proto") or request.url.scheme
            host = request.headers.get("x-forwarded-host") or request.headers.get("host") or request.url.netloc
            url = f"{proto}://{host}{request.url.path}"
            if request.url.query:
                url = f"{url}?{request.url.query}"

            if not is_valid_twilio_request(
                url=url,
                params=params,
                auth_token=token,
                provided_signature=x_twilio_signature,
            ):
                logger.warning(
                    "Invalid Twilio signature; webhook ignored",
                    extra={"to": to_wa},
                )
                return Response(content=_TWIML_ACK, media_type="application/xml")

        await _handle_twilio_event(
            message_sid=MessageSid,
            from_number=From,
            to_number=To,
            body=Body,
            num_media=NumMedia,
            db=db,
            weaviate_client=weaviate_client,
            llm_client=llm_client,
        )
    except Exception as exc:
        logger.error(
            "Twilio webhook processing error (suppressed)",
            extra={
                "MessageSid": MessageSid,
                "From": From,
                "To": To,
                "error": str(exc),
            },
        )

    return Response(content=_TWIML_ACK, media_type="application/xml")


async def _handle_twilio_event(
    *,
    message_sid: str,
    from_number: str,
    to_number: str,
    body: str,
    num_media: int,
    db: AsyncSession,
    weaviate_client: WeaviateClient,
    llm_client: LLMClientProtocol,
) -> None:
    """Core handler for a Twilio inbound message."""
    # Media-only messages (images, audio, etc.) — acknowledge but do not reply.
    if num_media > 0 and not body.strip():
        logger.info(
            "Twilio media-only message ignored",
            extra={"MessageSid": message_sid, "NumMedia": num_media},
        )
        return

    # Normalise customer phone to E.164 (+XXXXXXXXXXX).
    customer_phone = _twilio_number_to_e164(from_number)

    # Normalise the To number to whatsapp:+<E.164> for the DB lookup.
    to_wa = to_number if to_number.startswith("whatsapp:") else f"whatsapp:{to_number}"

    # ── Resolve company by Twilio number ──────────────────────────────
    config_repo = CompanyConfigRepository(db)
    cfg = await config_repo.get_by_twilio_number(to_wa)
    if cfg is None:
        logger.warning(
            "No company found for Twilio number",
            extra={"to": to_wa},
        )
        return

    company_id = cfg.company_id

    # ── Build a per-company TwilioClient ──────────────────────────────
    s = get_settings()
    account_sid = cfg.twilio_account_sid
    auth_token = cfg.twilio_auth_token
    if not account_sid or not auth_token:
        raise RuntimeError(
            f"Twilio credentials not configured for company {company_id}. "
            "Set Account SID and Auth Token via the portal."
        )

    from_wa = cfg.twilio_whatsapp_number
    if not from_wa:
        raise RuntimeError(
            f"No Twilio WhatsApp sender number configured for company {company_id}."
        )

    twilio_client = TwilioClient(
        account_sid=account_sid,
        auth_token=auth_token,
        from_number=from_wa,
        timeout=s.twilio_timeout_seconds,
    )

    async def _twilio_send_reply(text: str) -> None:
        await twilio_client.send_text(to_number=customer_phone, text=text)

    await _process_inbound_message(
        company_id=company_id,
        customer_phone=customer_phone,
        message_text=body,
        external_message_id=message_sid,
        db=db,
        weaviate_client=weaviate_client,
        llm_client=llm_client,
        send_reply=_twilio_send_reply,
    )


def _twilio_number_to_e164(number: str) -> str:
    """
    Convert a Twilio-formatted WhatsApp number to E.164.

    ``whatsapp:+911234567890`` → ``+911234567890``
    ``+911234567890``          → ``+911234567890``
    ``911234567890``           → ``+911234567890``
    """
    if number.startswith("whatsapp:"):
        number = number[len("whatsapp:"):]
    if not number.startswith("+"):
        number = f"+{number}"
    return number
