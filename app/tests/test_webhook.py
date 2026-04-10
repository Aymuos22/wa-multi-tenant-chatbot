"""
API tests for the WAHA Webhook endpoint.

POST /api/v1/webhooks/waha/messages
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest


# ──────────────────────────────────────────────────────────────────────────────
# Fixtures / helpers
# ──────────────────────────────────────────────────────────────────────────────

def _waha_event(session: str = "sess-abc", body: str = "Hello!", from_phone: str = "911234567890@c.us"):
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
# Happy-path tests
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_returns_200_for_valid_message(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_rag_service,
):
    """
    A valid incoming message for a known company should always return 200.
    The webhook handler must NOT return 4xx/5xx to WAHA (or WAHA retries).
    """
    mock_rag_service.process_query.return_value = {
        "response_type": "rag",
        "answer": "Here is your answer.",
        "fallback_triggered": False,
    }
    mock_waha_client.send_text.return_value = {"id": "sent-123"}

    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(session=sample_waha_session_name),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["data"]["acknowledged"] is True


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_unknown_session_still_returns_200(client):
    """
    Even if the session is unknown (company not found), WAHA must get 200.
    We handle this gracefully without crashing.
    """
    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(session="unknown-session-xyz"),
    )
    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_non_message_event_returns_200(client):
    """Non-message events (e.g. session.status) should be acknowledged."""
    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json={
            "event": "session.status",
            "session": "some-session",
            "payload": None,
        },
    )
    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_agent_mode_skips_rag(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_rag_service,
    mock_waha_client,
    db_session,
):
    """
    If conversation.current_mode == 'agent', RAG should NOT run.
    The message is still stored.
    """
    from app.models.conversation import Conversation
    from app.models.base import new_uuid

    conv = Conversation(
        id=new_uuid(),
        company_id=sample_company_id,
        customer_phone="+911234567890",
        current_mode="agent",
        status="active",
    )
    db_session.add(conv)
    await db_session.flush()

    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            from_phone="911234567890@c.us",
            body="Please talk to me",
        ),
    )
    assert response.status_code == 200
    # RAG should not have run
    mock_rag_service.process_query.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_fallback_response_sent(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_rag_service,
):
    """Fallback response should still trigger a WAHA send_text call."""
    mock_rag_service.process_query.return_value = {
        "response_type": "fallback",
        "answer": "Sorry, I couldn't find relevant info.",
        "fallback_triggered": True,
    }
    mock_waha_client.send_text.return_value = {"id": "sent-456"}

    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(session=sample_waha_session_name),
    )
    assert response.status_code == 200
    mock_waha_client.send_text.assert_called_once()


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_waha_send_failure_still_returns_200(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_rag_service,
):
    """If WAHA send_text fails, we still ack 200 to avoid infinite retries."""
    mock_rag_service.process_query.return_value = {
        "response_type": "rag",
        "answer": "An answer.",
        "fallback_triggered": False,
    }
    mock_waha_client.send_text.side_effect = Exception("WAHA down")

    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(session=sample_waha_session_name),
    )
    assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_invalid_json_returns_422(client):
    """Completely malformed body should return 422."""
    response = await client.post(
        "/api/v1/webhooks/waha/messages",
        content=b"not json at all",
        headers={"Content-Type": "application/json"},
    )
    assert response.status_code == 422


@pytest.mark.asyncio
@pytest.mark.api
async def test_webhook_message_stored_in_db(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_rag_service,
    db_session,
):
    """Customer message and bot response should be persisted."""
    from sqlalchemy import select
    from app.models.message import Message

    mock_rag_service.process_query.return_value = {
        "response_type": "rag",
        "answer": "Here is the answer.",
        "fallback_triggered": False,
    }
    mock_waha_client.send_text.return_value = {}

    await client.post(
        "/api/v1/webhooks/waha/messages",
        json=_waha_event(
            session=sample_waha_session_name,
            body="What is your policy?",
        ),
    )

    result = await db_session.execute(
        select(Message).where(Message.company_id == sample_company_id)
    )
    messages = result.scalars().all()
    # At minimum the customer message should be stored
    assert any(m.sender_type == "customer" for m in messages)
