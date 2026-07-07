import os

from app.scraping import image_cache


def test_media_key_ignores_query_string():
    a = "https://img4.idealista.it/s/v1/ABC?Expires=1&Signature=x"
    b = "https://img4.idealista.it/s/v1/ABC?Expires=2&Signature=y"
    c = "https://img4.idealista.it/s/v1/DEF?Expires=1"
    assert image_cache._media_key(a) == image_cache._media_key(b)
    assert image_cache._media_key(a) != image_cache._media_key(c)


def test_ext_from_content_type():
    assert image_cache._ext_from_content_type("image/jpeg") == ".jpg"
    assert image_cache._ext_from_content_type("image/png; charset=binary") == ".png"
    assert image_cache._ext_from_content_type("image/webp") == ".webp"
    assert image_cache._ext_from_content_type(None) == ".jpg"
    assert image_cache._ext_from_content_type("application/octet-stream") == ".jpg"


def test_find_existing(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))
    key = "abc123"
    assert image_cache._find_existing("idealista", key) is None
    os.makedirs(tmp_path / "idealista")
    (tmp_path / "idealista" / f"{key}.png").write_bytes(b"x")
    assert image_cache._find_existing("idealista", key) == f"/media/idealista/{key}.png"


def test_purge_unreferenced_removes_orphans(tmp_path, monkeypatch):
    monkeypatch.setattr(image_cache.settings, "media_root", str(tmp_path))
    os.makedirs(tmp_path / "idealista")
    keep = tmp_path / "idealista" / "keep.jpg"
    drop = tmp_path / "idealista" / "drop.jpg"
    keep.write_bytes(b"1")
    drop.write_bytes(b"1")
    removed = image_cache.purge_unreferenced({"/media/idealista/keep.jpg"})
    assert removed == 1
    assert keep.exists()
    assert not drop.exists()
