from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from app.api import create_app


def _make_static_dir(tmp_path: Path) -> Path:
    root = tmp_path / "frontend_dist"
    (root / "assets").mkdir(parents=True)
    (root / "index.html").write_text("<!doctype html><div id=\"root\">musix-index</div>", encoding="utf-8")
    (root / "assets" / "app.js").write_text("console.log('musix-asset');", encoding="utf-8")
    (root / "favicon.svg").write_text("<svg xmlns=\"http://www.w3.org/2000/svg\"></svg>", encoding="utf-8")
    return root


def test_static_frontend_serves_index_assets_and_spa_fallback(make_settings, tmp_path):
    static_dir = _make_static_dir(tmp_path)
    app = create_app(make_settings(static_dir=static_dir))

    with TestClient(app) as client:
        index = client.get("/")
        assert index.status_code == 200
        assert "musix-index" in index.text
        assert index.headers["content-type"].startswith("text/html")
        assert index.headers["cache-control"] == "no-cache"
        assert index.headers["content-security-policy"].startswith("default-src 'self'")
        assert index.headers["x-frame-options"] == "DENY"
        assert index.headers["x-content-type-options"] == "nosniff"
        assert index.headers["referrer-policy"] == "strict-origin-when-cross-origin"

        asset = client.get("/assets/app.js")
        assert asset.status_code == 200
        assert "musix-asset" in asset.text
        assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"

        favicon = client.get("/favicon.svg")
        assert favicon.status_code == 200
        assert favicon.headers["content-type"].startswith("image/svg+xml")
        assert favicon.headers["cache-control"] == "public, max-age=86400"

        spa_route = client.get("/some/client/route")
        assert spa_route.status_code == 200
        assert "musix-index" in spa_route.text

        missing_api = client.get("/api/does-not-exist")
        assert missing_api.status_code == 404
        assert missing_api.headers["content-type"].startswith("application/json")
        assert missing_api.json()["error"]["code"] == "NOT_FOUND"
        assert "musix-index" not in missing_api.text

        health = client.get("/api/health")
        assert health.status_code == 200
        assert health.json() == {"status": "ok"}
        assert health.headers["cache-control"] == "no-store"


def test_static_frontend_disabled_by_default(make_settings):
    app = create_app(make_settings())
    with TestClient(app) as client:
        response = client.get("/")
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "NOT_FOUND"
