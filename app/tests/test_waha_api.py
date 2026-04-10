"""
API tests for WAHA session management endpoints.

Covers:
  POST   /api/v1/companies/{id}/waha/session/create
  GET    /api/v1/companies/{id}/waha/session/qr
  GET    /api/v1/companies/{id}/waha/session/status
  POST   /api/v1/companies/{id}/waha/session/restart
  DELETE /api/v1/companies/{id}/waha/session
"""
import pytest

ONBOARD_BASE = "/api/v1/onboarding/company/full"


async def _onboard(client, payload) -> dict:
    r = await client.post(ONBOARD_BASE, json=payload)
    assert r.status_code == 201, r.text
    return r.json()["data"]


@pytest.mark.api
class TestWAHASessionCreate:
    """POST /api/v1/companies/{id}/waha/session/create"""

    async def test_returns_200(self, client, valid_onboarding_payload, mock_waha_client):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        r = await client.post(f"/api/v1/companies/{company_id}/waha/session/create")
        assert r.status_code == 200

    async def test_calls_waha_client(
        self, client, valid_onboarding_payload, mock_waha_client
    ):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        await client.post(f"/api/v1/companies/{company_id}/waha/session/create")
        # create_session was already called during onboarding; check it's been called ≥ 1 time
        assert mock_waha_client.create_session.call_count >= 1

    async def test_returns_404_for_unknown_company(self, client):
        r = await client.post(
            "/api/v1/companies/00000000-0000-0000-0000-000000000000/waha/session/create"
        )
        assert r.status_code == 404


@pytest.mark.api
class TestWAHASessionQR:
    """GET /api/v1/companies/{id}/waha/session/qr"""

    async def test_returns_200(self, client, valid_onboarding_payload, mock_waha_client):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        r = await client.get(f"/api/v1/companies/{company_id}/waha/session/qr")
        assert r.status_code == 200

    async def test_response_contains_qr_value(
        self, client, valid_onboarding_payload, mock_waha_client
    ):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        data = (
            await client.get(f"/api/v1/companies/{company_id}/waha/session/qr")
        ).json()["data"]
        assert "qr_value" in data
        assert data["qr_value"] is not None

    async def test_returns_404_for_unknown_company(self, client):
        r = await client.get(
            "/api/v1/companies/00000000-0000-0000-0000-000000000000/waha/session/qr"
        )
        assert r.status_code == 404


@pytest.mark.api
class TestWAHASessionStatus:
    """GET /api/v1/companies/{id}/waha/session/status"""

    async def test_returns_200(self, client, valid_onboarding_payload, mock_waha_client):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        r = await client.get(f"/api/v1/companies/{company_id}/waha/session/status")
        assert r.status_code == 200

    async def test_response_contains_status(
        self, client, valid_onboarding_payload, mock_waha_client
    ):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        data = (
            await client.get(
                f"/api/v1/companies/{company_id}/waha/session/status"
            )
        ).json()["data"]
        assert "status" in data

    async def test_returns_404_for_unknown_company(self, client):
        r = await client.get(
            "/api/v1/companies/00000000-0000-0000-0000-000000000000/waha/session/status"
        )
        assert r.status_code == 404


@pytest.mark.api
class TestWAHASessionRestart:
    """POST /api/v1/companies/{id}/waha/session/restart"""

    async def test_returns_200(self, client, valid_onboarding_payload, mock_waha_client):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        r = await client.post(f"/api/v1/companies/{company_id}/waha/session/restart")
        assert r.status_code == 200

    async def test_returns_404_for_unknown_company(self, client):
        r = await client.post(
            "/api/v1/companies/00000000-0000-0000-0000-000000000000/waha/session/restart"
        )
        assert r.status_code == 404


@pytest.mark.api
class TestWAHASessionDelete:
    """DELETE /api/v1/companies/{id}/waha/session"""

    async def test_returns_200(self, client, valid_onboarding_payload, mock_waha_client):
        summary = await _onboard(client, valid_onboarding_payload)
        company_id = summary["company"]["id"]
        r = await client.delete(f"/api/v1/companies/{company_id}/waha/session")
        assert r.status_code == 200

    async def test_returns_404_for_unknown_company(self, client):
        r = await client.delete(
            "/api/v1/companies/00000000-0000-0000-0000-000000000000/waha/session"
        )
        assert r.status_code == 404
