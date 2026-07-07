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


def test_media_serves_webp_as_image(tmp_path, monkeypatch):
    # Reproduce staging's slim runtime image, whose system mimetypes DB lacks
    # webp/avif so StaticFiles serves them with a non-image type and browsers
    # won't decode idealista's webp photos. create_app() must register the
    # types. delitem removes the mapping guess_type actually consults
    # (mimetypes.types_map is _db.types_map after init) and restores it after.
    import mimetypes

    mimetypes.init()
    monkeypatch.setattr(settings, "media_root", str(tmp_path))
    monkeypatch.delitem(mimetypes.types_map, ".webp", raising=False)
    monkeypatch.delitem(mimetypes.types_map, ".avif", raising=False)

    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / "x.webp").write_bytes(b"RIFF\x00\x00\x00\x00WEBP")

    from app.main import create_app

    client = TestClient(create_app())
    resp = client.get("/media/idealista/x.webp")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/webp")
