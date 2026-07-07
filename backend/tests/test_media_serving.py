import os

from fastapi.testclient import TestClient

from app.core.config import settings


def test_media_route_serves_files(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / "x.jpg").write_bytes(b"hello")

    from app.main import create_app

    client = TestClient(create_app())
    resp = client.get("/media/idealista/x.jpg")
    assert resp.status_code == 200
    assert resp.content == b"hello"
