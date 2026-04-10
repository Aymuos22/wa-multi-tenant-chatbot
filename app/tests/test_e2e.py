"""
End-to-end style tests.

These tests use the full HTTP client with:
  - Real in-memory SQLite DB
  - Mocked external services (WAHA, Weaviate, S3, LLM)

Scenarios covered:
  a. Full onboarding → upload → index → webhook → bot reply
  b. Low-confidence path → fallback response
  c. Human keyword → handoff triggered
  d. Agent reply flow
  e. Resume-bot flow
"""
import uuid

import pytest


# ──────────────────────────────────────────────────────────────────────────────
# Scenario A: Onboarding → Upload → Index → Webhook → Bot reply
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_e2e_onboard_upload_index_webhook_bot_reply(
    client,
    mock_waha_client,
    mock_weaviate_client,
    mock_storage_client,
    mock_llm_client,
    db_session,
):
    """
    Full happy path from company onboarding to receiving a RAG answer.
    """
    # Step 1: Onboard a company
    onboard_resp = await client.post(
        "/api/v1/onboarding/company/full",
        json={
            "company_name": f"e2e-company-{uuid.uuid4().hex[:8]}",
            "display_name": "E2E Test Company",
            "phone_number": "+911111111111",
            "default_language": "english",
            "supported_languages": ["english"],
        },
    )
    assert onboard_resp.status_code == 201
    company_id = onboard_resp.json()["data"]["company"]["id"]
    session_name = onboard_resp.json()["data"]["channel"]["session_name"]

    # Step 2: Simulate QR scan to mark waha_connected
    from sqlalchemy import select, update
    from app.models.onboarding_status import OnboardingStatus
    result = await db_session.execute(
        select(OnboardingStatus).where(
            OnboardingStatus.company_id == uuid.UUID(company_id)
        )
    )
    onboard_status = result.scalar_one()
    onboard_status.waha_connected = True
    await db_session.flush()

    # Step 3: Upload a document
    mock_storage_client.upload_file.return_value = f"companies/{company_id}/documents/d1/test.txt"
    upload_resp = await client.post(
        f"/api/v1/companies/{company_id}/documents/upload",
        files={"file": ("knowledge.txt", b"Our return policy is 30 days.", "text/plain")},
    )
    assert upload_resp.status_code == 201
    doc_id = upload_resp.json()["data"]["document"]["id"]

    # Step 4: Mock Weaviate to return high-confidence results for webhook
    mock_weaviate_client.hybrid_search.return_value = {
        "chunks": ["Our return policy is 30 days."],
        "top_score": 0.92,
        "raw": {},
    }
    mock_llm_client.generate_answer.return_value = "Our return policy is 30 days."
    mock_waha_client.send_text.return_value = {}

    # Step 5: Send a customer message via webhook
    webhook_resp = await client.post(
        "/api/v1/webhooks/waha/messages",
        json={
            "event": "message",
            "session": session_name,
            "payload": {
                "id": f"msg-e2e-{uuid.uuid4().hex[:8]}",
                "from": "911111111111@c.us",
                "body": "What is your return policy?",
                "type": "chat",
                "timestamp": 1711000000,
            },
        },
    )
    assert webhook_resp.status_code == 200

    # Step 6: Verify bot message sent via WAHA
    mock_waha_client.send_text.assert_called_once()
    sent_args = mock_waha_client.send_text.call_args
    sent_text = sent_args[1].get("text") or sent_args[0][2]
    assert "30 days" in sent_text or "Our return policy" in sent_text

    # Step 7: Verify messages in DB
    from app.models.message import Message
    from sqlalchemy import select
    msgs = (await db_session.execute(
        select(Message).where(Message.company_id == uuid.UUID(company_id))
    )).scalars().all()
    assert any(m.sender_type == "customer" for m in msgs)
    assert any(m.sender_type == "bot" for m in msgs)


# ──────────────────────────────────────────────────────────────────────────────
# Scenario B: Low-confidence → fallback
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_e2e_low_confidence_returns_fallback(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    mock_weaviate_client,
    mock_llm_client,
    db_session,
):
    """Low-confidence search → bot sends fallback, LLM not called."""
    mock_weaviate_client.hybrid_search.return_value = {
        "chunks": [],
        "top_score": None,
        "raw": {},
    }
    mock_llm_client.generate_answer.reset_mock()
    mock_waha_client.send_text.return_value = {}

    resp = await client.post(
        "/api/v1/webhooks/waha/messages",
        json={
            "event": "message",
            "session": sample_waha_session_name,
            "payload": {
                "id": f"msg-fallback-{uuid.uuid4().hex[:8]}",
                "from": "911234567890@c.us",
                "body": "xyzzy random gibberish query",
                "type": "chat",
                "timestamp": 1711000001,
            },
        },
    )
    assert resp.status_code == 200

    # WAHA should have sent a fallback message
    mock_waha_client.send_text.assert_called_once()
    # LLM should NOT have been called
    mock_llm_client.generate_answer.assert_not_called()

    # Bot message should be of type "fallback"
    from app.models.message import Message
    from sqlalchemy import select
    msgs = (await db_session.execute(
        select(Message).where(
            Message.company_id == sample_company_id,
            Message.sender_type == "bot",
        )
    )).scalars().all()
    assert any(m.response_type == "fallback" for m in msgs)


# ──────────────────────────────────────────────────────────────────────────────
# Scenario C: Human keyword → handoff
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_e2e_human_keyword_creates_handoff(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    db_session,
):
    """Sending 'agent please' keyword → handoff created, ack sent."""
    mock_waha_client.send_text.return_value = {}

    resp = await client.post(
        "/api/v1/webhooks/waha/messages",
        json={
            "event": "message",
            "session": sample_waha_session_name,
            "payload": {
                "id": f"msg-handoff-{uuid.uuid4().hex[:8]}",
                "from": "911234567890@c.us",
                "body": "Please connect me to a human agent",
                "type": "chat",
                "timestamp": 1711000002,
            },
        },
    )
    assert resp.status_code == 200

    from app.models.handoff import Handoff
    from sqlalchemy import select
    handoffs = (await db_session.execute(
        select(Handoff).where(Handoff.company_id == sample_company_id)
    )).scalars().all()
    assert len(handoffs) >= 1
    # Ack sent
    mock_waha_client.send_text.assert_called()


# ──────────────────────────────────────────────────────────────────────────────
# Scenario D: Agent reply flow
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_e2e_agent_reply_flow(
    client,
    sample_company_id,
    sample_waha_session_name,
    mock_waha_client,
    db_session,
):
    """
    Trigger handoff → agent sends message → verify stored + sent.
    """
    from app.models.conversation import Conversation
    from app.models.base import new_uuid

    # Create a conversation already in agent mode
    conv = Conversation(
        id=new_uuid(),
        company_id=sample_company_id,
        customer_phone="+919555555555",
        current_mode="agent",
        status="active",
    )
    db_session.add(conv)
    await db_session.flush()

    mock_waha_client.send_text.return_value = {}

    resp = await client.post(
        f"/api/v1/conversations/{conv.id}/messages/agent",
        json={
            "message_text": "Hi, I am your human agent. How can I help you?",
            "agent_id": "agent-007",
        },
    )
    assert resp.status_code == 201

    # Verify message stored
    from app.models.message import Message
    from sqlalchemy import select
    agent_msgs = (await db_session.execute(
        select(Message).where(
            Message.conversation_id == conv.id,
            Message.sender_type == "agent",
        )
    )).scalars().all()
    assert len(agent_msgs) == 1

    # Verify sent via WAHA
    mock_waha_client.send_text.assert_called_once()


# ──────────────────────────────────────────────────────────────────────────────
# Scenario E: Resume bot
# ──────────────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
@pytest.mark.api
async def test_e2e_resume_bot_after_handoff(
    client,
    sample_company_id,
    mock_waha_client,
    mock_weaviate_client,
    mock_llm_client,
    db_session,
):
    """
    After resume-bot, the bot should auto-reply again.
    """
    from app.models.conversation import Conversation
    from app.models.base import new_uuid
    from sqlalchemy import select

    # Conversation in agent mode
    conv = Conversation(
        id=new_uuid(),
        company_id=sample_company_id,
        customer_phone="+919666666666",
        current_mode="agent",
        status="active",
    )
    db_session.add(conv)
    await db_session.flush()

    # Resume bot
    resp = await client.post(f"/api/v1/conversations/{conv.id}/resume-bot")
    assert resp.status_code == 200

    # Verify mode is bot
    result = await db_session.execute(
        select(Conversation).where(Conversation.id == conv.id)
    )
    updated = result.scalar_one()
    assert updated.current_mode == "bot"

    # Now send a message – it should trigger RAG
    from app.models.whatsapp_session import WhatsAppSession
    wa_sess = (await db_session.execute(
        select(WhatsAppSession).where(
            WhatsAppSession.company_id == sample_company_id
        )
    )).scalar_one()

    mock_weaviate_client.hybrid_search.return_value = {
        "chunks": ["Policy answer here"],
        "top_score": 0.88,
        "raw": {},
    }
    mock_llm_client.generate_answer.return_value = "Policy answer here"
    mock_waha_client.send_text.return_value = {}

    webhook_resp = await client.post(
        "/api/v1/webhooks/waha/messages",
        json={
            "event": "message",
            "session": wa_sess.session_name,
            "payload": {
                "id": f"msg-resume-{uuid.uuid4().hex[:8]}",
                "from": "919666666666@c.us",
                "body": "What is the return policy?",
                "type": "chat",
                "timestamp": 1711000010,
            },
        },
    )
    assert webhook_resp.status_code == 200
    # Bot should have replied (RAG ran)
    mock_waha_client.send_text.assert_called()
