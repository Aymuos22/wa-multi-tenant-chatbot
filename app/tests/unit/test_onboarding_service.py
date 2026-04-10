"""
Unit tests for OnboardingService.

All external dependencies (repos, WAHA client, Weaviate client) are
replaced with AsyncMocks for pure service-layer logic testing.
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.core.exceptions import ConflictError, PreconditionFailedError

_NOW = datetime.now(timezone.utc)


def _company(name="acme", status="draft"):
    c = MagicMock()
    c.id = uuid.uuid4()
    c.name = name
    c.display_name = "Acme Corp"
    c.status = status
    c.created_at = _NOW
    c.updated_at = _NOW
    return c


def _config(company_id=None):
    cfg = MagicMock()
    cfg.id = uuid.uuid4()
    cfg.company_id = company_id or uuid.uuid4()
    cfg.weaviate_collection = "CoABC123"
    cfg.waha_session_name = "sess-abc123"
    cfg.waha_dedicated_instance = False
    cfg.waha_base_url_override = None
    cfg.waha_api_key_override = None
    cfg.default_language = "english"
    cfg.supported_languages = ["english"]
    cfg.system_prompt = None
    cfg.rag_config_json = None
    cfg.fallback_config_json = None
    cfg.handoff_config_json = None
    cfg.business_hours_json = None
    cfg.is_active = True
    cfg.created_at = _NOW
    cfg.updated_at = _NOW
    return cfg


def _channel():
    ch = MagicMock()
    ch.id = uuid.uuid4()
    ch.company_id = uuid.uuid4()
    ch.channel_type = "whatsapp"
    ch.phone_number = "+911234567890"
    ch.session_name = "sess-abc123"
    ch.is_primary = True
    ch.status = "pending"
    ch.created_at = _NOW
    return ch


def _onboarding(company_id=None, **kwargs):
    o = MagicMock()
    o.id = uuid.uuid4()
    o.company_id = company_id or uuid.uuid4()
    o.config_saved = kwargs.get("config_saved", False)
    o.weaviate_ready = kwargs.get("weaviate_ready", False)
    o.waha_session_created = kwargs.get("waha_session_created", False)
    o.waha_connected = kwargs.get("waha_connected", False)
    o.activated = kwargs.get("activated", False)
    o.last_error = None
    o.updated_at = _NOW
    o.is_ready_to_activate = (
        o.config_saved
        and o.weaviate_ready
        and o.waha_session_created
        and o.waha_connected
    )
    return o


@pytest.fixture
def repos():
    return {
        "company_repo": AsyncMock(),
        "config_repo": AsyncMock(),
        "channel_repo": AsyncMock(),
        "session_repo": AsyncMock(),
        "onboarding_repo": AsyncMock(),
    }


@pytest.fixture
def waha_client():
    m = AsyncMock()
    m.create_session.return_value = {"name": "sess-abc", "status": "STARTING"}
    return m


@pytest.fixture
def weaviate_client():
    m = AsyncMock()
    m.create_collection.return_value = True
    return m


@pytest.fixture
def service(repos, waha_client, weaviate_client):
    from app.services.onboarding_service import OnboardingService

    return OnboardingService(
        company_repo=repos["company_repo"],
        config_repo=repos["config_repo"],
        channel_repo=repos["channel_repo"],
        session_repo=repos["session_repo"],
        onboarding_repo=repos["onboarding_repo"],
        waha_client=waha_client,
        weaviate_client=weaviate_client,
    )


@pytest.mark.unit
class TestOnboardingServiceFullOnboard:
    async def test_calls_company_create(self, service, repos):
        from app.schemas.onboarding import FullOnboardingRequest

        company = _company()
        repos["company_repo"].get_by_name.return_value = None
        repos["channel_repo"].get_by_phone_number.return_value = None
        repos["company_repo"].create.return_value = company
        repos["config_repo"].create.return_value = _config(company.id)
        repos["channel_repo"].get_primary_by_company.return_value = None
        repos["channel_repo"].create.return_value = _channel()
        repos["onboarding_repo"].get_by_company.return_value = None
        repos["onboarding_repo"].create.return_value = _onboarding(company.id)
        repos["onboarding_repo"].update.return_value = _onboarding(
            company.id, config_saved=True, waha_session_created=True, weaviate_ready=True
        )
        repos["session_repo"].create.return_value = MagicMock()

        payload = FullOnboardingRequest(
            company_name="acme",
            display_name="Acme Corp",
            phone_number="+911234567890",
        )
        await service.full_onboard(payload)
        repos["company_repo"].create.assert_called_once()

    async def test_raises_conflict_for_duplicate_name(self, service, repos):
        from app.schemas.onboarding import FullOnboardingRequest

        repos["company_repo"].get_by_name.return_value = _company()
        payload = FullOnboardingRequest(
            company_name="acme",
            display_name="Acme Corp",
            phone_number="+911234567890",
        )
        with pytest.raises(ConflictError):
            await service.full_onboard(payload)

    async def test_waha_failure_sets_flag_false(self, service, repos, waha_client):
        from app.schemas.onboarding import FullOnboardingRequest

        company = _company()
        repos["company_repo"].get_by_name.return_value = None
        repos["channel_repo"].get_by_phone_number.return_value = None
        repos["company_repo"].create.return_value = company
        repos["config_repo"].create.return_value = _config(company.id)
        repos["channel_repo"].get_primary_by_company.return_value = None
        repos["channel_repo"].create.return_value = _channel()
        repos["session_repo"].create.return_value = MagicMock()
        onb = _onboarding(company.id)
        repos["onboarding_repo"].get_by_company.return_value = None
        repos["onboarding_repo"].create.return_value = onb
        repos["onboarding_repo"].update.return_value = _onboarding(
            company.id, config_saved=True, weaviate_ready=True, waha_session_created=False
        )

        waha_client.create_session.side_effect = Exception("WAHA down")

        payload = FullOnboardingRequest(
            company_name="acme2",
            display_name="Acme Corp",
            phone_number="+911234567890",
        )
        summary = await service.full_onboard(payload)
        assert summary.onboarding_status.waha_session_created is False

    async def test_weaviate_failure_sets_flag_false(self, service, repos, weaviate_client):
        from app.schemas.onboarding import FullOnboardingRequest

        company = _company()
        repos["company_repo"].get_by_name.return_value = None
        repos["channel_repo"].get_by_phone_number.return_value = None
        repos["company_repo"].create.return_value = company
        repos["config_repo"].create.return_value = _config(company.id)
        repos["channel_repo"].get_primary_by_company.return_value = None
        repos["channel_repo"].create.return_value = _channel()
        repos["session_repo"].create.return_value = MagicMock()
        repos["onboarding_repo"].get_by_company.return_value = None
        repos["onboarding_repo"].create.return_value = _onboarding(company.id)
        repos["onboarding_repo"].update.return_value = _onboarding(
            company.id, config_saved=True, weaviate_ready=False, waha_session_created=True
        )

        weaviate_client.create_collection.side_effect = Exception("Weaviate down")

        payload = FullOnboardingRequest(
            company_name="acme3",
            display_name="Acme Corp",
            phone_number="+911234567890",
        )
        summary = await service.full_onboard(payload)
        assert summary.onboarding_status.weaviate_ready is False


@pytest.mark.unit
class TestOnboardingServiceActivate:
    async def test_raises_precondition_when_not_ready(self, service, repos):
        company = _company()
        repos["company_repo"].get.return_value = company
        repos["onboarding_repo"].get_by_company.return_value = _onboarding(
            company.id, config_saved=True, weaviate_ready=True,
            waha_session_created=True, waha_connected=False
        )
        with pytest.raises(PreconditionFailedError):
            await service.activate_company(company.id)

    async def test_activates_when_all_gates_pass(self, service, repos):
        company = _company()
        repos["company_repo"].get.return_value = company
        onb = _onboarding(
            company.id,
            config_saved=True, weaviate_ready=True,
            waha_session_created=True, waha_connected=True
        )
        onb.is_ready_to_activate = True
        repos["onboarding_repo"].get_by_company.return_value = onb
        repos["company_repo"].update.return_value = company
        repos["onboarding_repo"].update.return_value = MagicMock()

        result = await service.activate_company(company.id)
        assert result.activated is True
