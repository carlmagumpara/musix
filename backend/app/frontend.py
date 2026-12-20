"""Serve the built React SPA from FastAPI for single-container deployments.

Local Docker Compose serves the SPA with Nginx. Render.com attaches a persistent
disk to one service only, so the root Dockerfile runs the API and worker together
and reuses FastAPI as the single public HTTP server.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import FastAPI, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

logger = logging.getLogger("musix.frontend")


def mount_frontend(app: FastAPI, static_dir: Path) -> None:
    root = static_dir.resolve()
    index_file = root / "index.html"
    if not index_file.is_file():
        logger.warning("MUSIX_STATIC_DIR=%s has no index.html; skipping SPA hosting", static_dir)
        return

    assets_dir = root / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="frontend-assets")

    @app.get("/favicon.svg", include_in_schema=False)
    def favicon() -> Response:
        favicon_file = root / "favicon.svg"
        if not favicon_file.is_file():
            raise StarletteHTTPException(status_code=404)
        return FileResponse(
            favicon_file,
            media_type="image/svg+xml",
            headers={"Cache-Control": "public, max-age=86400"},
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str) -> Response:
        if full_path == "api" or full_path.startswith("api/"):
            raise StarletteHTTPException(status_code=404)
        if full_path:
            candidate = (root / full_path).resolve()
            try:
                candidate.relative_to(root)
            except ValueError as exc:
                raise StarletteHTTPException(status_code=404) from exc
            if candidate.is_file():
                return FileResponse(candidate, headers={"Cache-Control": "no-cache"})
        return FileResponse(index_file, media_type="text/html", headers={"Cache-Control": "no-cache"})
