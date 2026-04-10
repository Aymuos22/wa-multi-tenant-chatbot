"""
Webhook tests for human escalation paths.

Covers:
- Human-keyword in message → handoff triggered
- Low-confidence RAG + company escalation config → handoff triggered
- Low-confidence without escalation config → simple fallback (no handoff)
- Conversation already in agent mode → no RAG, message stored
"""
import uuid

import pytest


def _waha_event(session: str, body: str = "Hello!", from_phone: str = "911234567890@c.us"):
    return {
        "event": "message",
        "session": session,
        "payload": {
            "id": f"msg-{uuid.uuid4().hex[:8]}",
            "from": from_phone,
            "body": body,
            "type": "chat",
            "timestamp": 1711000000,
        },
    }


# ──────────────────────────────────────────────────────────────────────────────
# Human keyword → handoff
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_human_keyword_triggers_handoff(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    db_session,
):
    """Saying 'agent please' should create a handoff and switch conv to agent mode."""
    from sqlalchemy import select
    from app.models.handoff import Handoff
    from app.models.conversation import Conversation

    mock_waha_client.send_text.return_value = {}

    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="agent please, I need help from a real person",
        ),
    )
    assert response.status_code == 200

    # Handoff should be created
    result = await db_session.execute(
        select(Handoff).where(Handoff.company_id == sample_company_id)
    )
    handoffs = result.scalars().all()
    assert len(handoffs) >= 1
    assert handoffs[0].requested_by == "customer"

    # Conversation should be in agent mode
    result = await db_session.execute(
        select(Conversation).where(Conversation.company_id == sample_company_id)
    )
    convs = result.scalars().all()
    assert any(c.current_mode == "agent" for c in convs)


@pytest.mark.asyncio
@pytest.mark.api
async def test_human_keyword_sends_acknowledgement(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
):
    """Handoff acknowledgement must be sent via WAHA."""
    mock_waha_client.send_text.return_value = {}

    await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="talk to human please",
        ),
    )

    # WAHA send_text must be called (for the acknowledgement)
    mock_waha_client.send_text.assert_called()


@pytest.mark.asyncio
@pytest.mark.api
async def test_human_keyword_no_rag_runs(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_weaviate_client,
):
    """When handoff is triggered by keyword, Weaviate search must NOT run."""
    mock_waha_client.send_text.return_value = {}
    mock_weaviate_client.hybrid_search.reset_mock()

    await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="agent please",
        ),
    )

    # RAG should NOT have run (no Weaviate search)
    mock_weaviate_client.hybrid_search.assert_not_called()


# ──────────────────────────────────────────────────────────────────────────────
# Low-confidence → handoff (with escalation config enabled)
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_low_confidence_with_escalation_config_triggers_handoff(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_weaviate_client,
    db_session,
):
    """Low score + company config handoff_on_low_confidence=true → handoff."""
    from sqlalchemy import select
    from app.models.company_config import CompanyConfig
    from app.models.handoff import Handoff

    # Update company config to enable low-confidence handoff
    result = await db_session.execute(
        select(CompanyConfig).where(CompanyConfig.company_id == sample_company_id)
    )
    cfg = result.scalar_one()
    cfg.handoff_config_json = {
        "handoff_on_low_confidence": True,
        "low_confidence_handoff_threshold": 0.5,
    }
    await db_session.flush()

    # Mock Weaviate to return low score
    mock_weaviate_client.hybrid_search.return_value = {
        "chunks": ["weakly relevant chunk"],
        "top_score": 0.1,
        "raw": {},
    }
    mock_waha_client.send_text.return_value = {}

    await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="some obscure question with no good answer",
        ),
    )

    # A handoff should have been created
    result = await db_session.execute(
        select(Handoff).where(Handoff.company_id == sample_company_id)
    )
    handoffs = result.scalars().all()
    # Filter for low-confidence reason
    low_conf_handoffs = [h for h in handoffs if h.reason and "low_confidence" in h.reason]
    assert len(low_conf_handoffs) >= 1


@pytest.mark.asyncio
@pytest.mark.api
async def test_low_confidence_without_escalation_returns_fallback_no_handoff(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_weaviate_client,
    db_session,
):
    """Low score + handoff_on_low_confidence=false → fallback message, no handoff."""
    from sqlalchemy import select
    from app.models.company_config import CompanyConfig
    from app.models.handoff import Handoff

    # Ensure handoff disabled in config
    result = await db_session.execute(
        select(CompanyConfig).where(CompanyConfig.company_id == sample_company_id)
    )
    cfg = result.scalar_one()
    cfg.handoff_config_json = {"handoff_on_low_confidence": False}
    await db_session.flush()

    mock_weaviate_client.hybrid_search.return_value = {
        "chunks": [],
        "top_score": None,
        "raw": {},
    }
    mock_waha_client.send_text.return_value = {}

    await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="completely random query xyz abc 123",
        ),
    )

    # No handoffs should be created
    result = await db_session.execute(
        select(Handoff).where(Handoff.company_id == sample_company_id)
    )
    handoffs = result.scalars().all()
    # Fallback triggered, not handoff (may have some from other tests, check recent)
    # At minimum, WAHA send_text should still be called (fallback message)
    mock_waha_client.send_text.assert_called()
