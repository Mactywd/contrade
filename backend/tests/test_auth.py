"""The AUTH_ENABLED gate: off = today's public behavior, on = fail-closed 401
everywhere user-facing, while /health stays up and /admin keeps its own auth."""

from fastapi.testclient import TestClient

from app.core.config import settings


def _client(tmp_path, monkeypatch, auth_enabled: bool) -> TestClient:
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    monkeypatch.setattr(settings, "auth_enabled", auth_enabled)

    from app.main import create_app

    return TestClient(create_app(), raise_server_exceptions=False)


def test_auth_disabled_keeps_routes_public(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, auth_enabled=False)
    assert client.get("/api/v1/health").status_code == 200
    # No DB in unit tests: a 500 from the handler proves the gate let it through.
    assert client.get("/api/v1/contrade").status_code != 401


def test_auth_enabled_locks_user_routes(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, auth_enabled=True)
    assert client.get("/api/v1/listings").status_code == 401
    assert client.get("/api/v1/listings/some-id").status_code == 401
    assert client.get("/api/v1/contrade").status_code == 401


def test_auth_enabled_locks_media(tmp_path, monkeypatch):
    (tmp_path / "idealista").mkdir()
    (tmp_path / "idealista" / "x.jpg").write_bytes(b"hello")
    client = _client(tmp_path, monkeypatch, auth_enabled=True)
    assert client.get("/media/idealista/x.jpg").status_code == 401


def test_auth_enabled_keeps_health_public(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, auth_enabled=True)
    assert client.get("/api/v1/health").status_code == 200


def test_admin_requires_bearer_token(tmp_path, monkeypatch):
    client = _client(tmp_path, monkeypatch, auth_enabled=False)
    # Missing and wrong credentials must both be rejected.
    assert client.post("/api/v1/admin/scraping/trigger", json={"source": "all"}).status_code in (401, 403)
    wrong = {"Authorization": "Bearer not-the-key"}
    assert client.post("/api/v1/admin/scraping/trigger", json={"source": "all"}, headers=wrong).status_code == 401
