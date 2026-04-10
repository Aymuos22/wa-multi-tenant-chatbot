"""
Unit tests for WAHASessionService.

All WAHA HTTP calls are mocked; tests focus on the service's
orchestration logic (DB updates, error handling, QR fetch).
"""
import uuid
from datetime import datetime, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.exceptions import ExternalServiceError, NotFoundError


def _config(company_id):
    cfg = MagicMock()
    cfg.id = uuid.uuid4()
    cfg.company_id = company_id
    cfg.waha_session_name = "sess-abc123"
    cfg.waha_dedicated_instance = False
    cfg.waha_base_url_override = None
    cfg.waha_api_key_override = None
    return cfg


def _session(company_id, status="WORKING"):
    s = MagicMock()
    s.id = uuid.uuid4()
    s.company_id = company_id
    s.session_name = "sess-abc123"
    s.status = status
    s.qr_last_fetched_at = None
    return s


@pytest.fixture
def repos():
    return {
        "config_repo": AsyncMock(),
        "session_repo": AsyncMock(),
        "onboarding_repo": AsyncMock(),
    }


@pytest.fixture
def waha_client():
    m = AsyncMock()
    m.get_session_status.return_value = {
        "name": "sess-abc123",
        "status": "WORKING",
    }
    m.get_qr.return_value = {
        "value": "data:image/png;base64,QRDATA==",
        "mime": "image/png",
    }
    m.restart_session.return_value = True
    m.delete_session.return_value = True
    return m


@pytest.fixture
def waha_service(repos, waha_client):
    from app.services.waha_session_service import WAHASessionService

    return WAHASessionService(
        config_repo=repos["config_repo"],
        session_repo=repos["session_repo"],
        onboarding_repo=repos["onboarding_repo"],
        waha_client=waha_client,
    )


@pytest.mark.unit
class TestGetSessionStatus:
    async def test_returns_status(self, waha_service, repos, waha_client):
        company_id = uuid.uuid4()
        repos["config_repo"].get_by_company.return_value = _config(company_id)
        repos["session_repo"].get_by_company.return_value = _session(company_id)

        result = await waha_service.get_session_status(company_id)
        assert result["status"] == "WORKING"
        waha_client.get_session_status.assert_called_once_with("sess-abc123")

    async def test_raises_not_found_when_no_config(self, waha_service, repos):
        repos["config_repo"].get_by_company.return_value = None
        with pytest.raises(NotFoundError):
            await waha_service.get_session_status(uuid.uuid4())


@pytest.mark.unit
class TestGetQR:
    async def test_returns_qr_data(self, waha_service, repos, waha_client):
        company_id = uuid.uuid4()
        repos["config_repo"].get_by_company.return_value = _config(company_id)
        repos["session_repo"].get_by_company.return_value = _session(company_id)
        repos["session_repo"].update.return_value = _session(company_id)

        result = await waha_service.get_qr(company_id)
        assert "value" in result
        waha_client.get_qr.assert_called_once_with("sess-abc123")

    async def test_updates_qr_fetch_timestamp(self, waha_service, repos):
        company_id = uuid.uuid4()
        repos["config_repo"].get_by_company.return_value = _config(company_id)
        session = _session(company_id)
        repos["session_repo"].get_by_company.return_value = session
        repos["session_repo"].update.return_value = session

        await waha_service.get_qr(company_id)
        repos["session_repo"].update.assert_called_once()


@pytest.mark.unit
class TestRestartSession:
    async def test_calls_waha_restart(self, waha_service, repos, waha_client):
        company_id = uuid.uuid4()
        repos["config_repo"].get_by_company.return_value = _config(company_id)
        repos["session_repo"].get_by_company.return_value = _session(company_id)
        repos["session_repo"].update.return_value = _session(company_id)

        result = await waha_service.restart_session(company_id)
        assert result is True
        waha_client.restart_session.assert_called_once_with("sess-abc123")


@pytest.mark.unit
class TestDeleteSession:
    async def test_calls_waha_delete(self, waha_service, repos, waha_client):
        company_id = uuid.uuid4()
        repos["config_repo"].get_by_company.return_value = _config(company_id)
        repos["session_repo"].get_by_company.return_value = _session(company_id)
        repos["session_repo"].update.return_value = _session(company_id)

        result = await waha_service.delete_session(company_id)
        assert result is True
        waha_client.delete_session.assert_called_once_with("sess-abc123")
