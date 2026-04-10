"""
Unit tests for the WAHA HTTP client wrapper.

Uses ``unittest.mock.patch`` to mock ``httpx.AsyncClient`` so no real
WAHA server is needed.  Tests verify:
  - Correct HTTP method + URL construction
  - Request headers (API key)
  - Successful response parsing
  - Error propagation (4xx / 5xx → ExternalServiceError)
"""
import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.integrations.waha.client import WAHAClient
from app.core.exceptions import ExternalServiceError


BASE_URL = "http://waha-test:3000"
SESSION = "sess-abc123"


@pytest.fixture
def waha_client():
    return WAHAClient(base_url=BASE_URL, api_key="test-key")


def _mock_response(status_code: int, json_data: dict):
    """Build a mock httpx.Response."""
    resp = MagicMock()
    resp.status_code = status_code
    resp.is_error = status_code >= 400
    resp.json.return_value = json_data
    resp.text = str(json_data)
    resp.headers = {"content-type": "application/json"}
    resp.content = b""
    return resp


def _patch_async_client(mock_response):
    """Return a context manager that patches httpx.AsyncClient with a mock."""
    mock_client = AsyncMock()
    mock_client.__aenter__ = AsyncMock(return_value=mock_client)
    mock_client.__aexit__ = AsyncMock(return_value=False)
    mock_client.post = AsyncMock(return_value=mock_response)
    mock_client.get = AsyncMock(return_value=mock_response)
    mock_client.delete = AsyncMock(return_value=mock_response)
    return patch("httpx.AsyncClient", return_value=mock_client), mock_client


@pytest.mark.unit
class TestWAHAClientCreateSession:
    """WAHAClient.create_session"""

    async def test_posts_to_correct_url(self, waha_client):
        resp = _mock_response(200, {"name": SESSION, "status": "STARTING"})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            await waha_client.create_session(SESSION)
        mock_client.post.assert_called_once()
        call_url = mock_client.post.call_args[0][0]
        assert call_url == f"{BASE_URL}/api/sessions"

    async def test_returns_response_dict(self, waha_client):
        resp = _mock_response(200, {"name": SESSION, "status": "STARTING"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            result = await waha_client.create_session(SESSION)
        assert result["name"] == SESSION
        assert result["status"] == "STARTING"

    async def test_sends_api_key_header(self, waha_client):
        resp = _mock_response(200, {"name": SESSION, "status": "STARTING"})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            await waha_client.create_session(SESSION)
        headers = mock_client.post.call_args[1].get("headers", {})
        assert headers.get("X-Api-Key") == "test-key"

    async def test_raises_on_5xx(self, waha_client):
        resp = _mock_response(500, {"error": "server error"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            with pytest.raises(ExternalServiceError):
                await waha_client.create_session(SESSION)


@pytest.mark.unit
class TestWAHAClientGetSessionStatus:
    """WAHAClient.get_session_status"""

    async def test_gets_correct_url(self, waha_client):
        resp = _mock_response(200, {"name": SESSION, "status": "WORKING"})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            await waha_client.get_session_status(SESSION)
        mock_client.get.assert_called_once()
        call_url = mock_client.get.call_args[0][0]
        assert call_url == f"{BASE_URL}/api/sessions/{SESSION}"

    async def test_returns_status_dict(self, waha_client):
        resp = _mock_response(200, {"name": SESSION, "status": "WORKING"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            result = await waha_client.get_session_status(SESSION)
        assert result["status"] == "WORKING"

    async def test_raises_on_404(self, waha_client):
        resp = _mock_response(404, {"error": "not found"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            with pytest.raises(ExternalServiceError):
                await waha_client.get_session_status(SESSION)


@pytest.mark.unit
class TestWAHAClientGetQR:
    """WAHAClient.get_qr"""

    async def test_gets_correct_url(self, waha_client):
        resp = _mock_response(200, {"value": "data:image/png;base64,ABC==", "mime": "image/png"})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            await waha_client.get_qr(SESSION)
        call_url = mock_client.get.call_args[0][0]
        assert call_url == f"{BASE_URL}/api/{SESSION}/auth/qr"

    async def test_returns_qr_dict(self, waha_client):
        resp = _mock_response(200, {"value": "data:image/png;base64,ABC==", "mime": "image/png"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            result = await waha_client.get_qr(SESSION)
        assert "value" in result


@pytest.mark.unit
class TestWAHAClientRestartSession:
    """WAHAClient.restart_session"""

    async def test_posts_to_restart_url(self, waha_client):
        resp = _mock_response(200, {"result": True})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            result = await waha_client.restart_session(SESSION)
        call_url = mock_client.post.call_args[0][0]
        assert call_url == f"{BASE_URL}/api/sessions/{SESSION}/restart"
        assert result is True

    async def test_raises_on_error(self, waha_client):
        resp = _mock_response(503, {"error": "unavailable"})
        ctx, _ = _patch_async_client(resp)
        with ctx:
            with pytest.raises(ExternalServiceError):
                await waha_client.restart_session(SESSION)


@pytest.mark.unit
class TestWAHAClientDeleteSession:
    """WAHAClient.delete_session"""

    async def test_deletes_correct_url(self, waha_client):
        resp = _mock_response(200, {"result": True})
        ctx, mock_client = _patch_async_client(resp)
        with ctx:
            result = await waha_client.delete_session(SESSION)
        call_url = mock_client.delete.call_args[0][0]
        assert call_url == f"{BASE_URL}/api/sessions/{SESSION}"
        assert result is True
