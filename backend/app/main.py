import mimetypes
import os

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api import admin, contrade, listings
from app.core.config import settings
from app.core.security import is_authorized, require_user

# Slim runtime images may lack webp/avif in the system mimetypes DB, so
# StaticFiles would serve cached idealista photos as a non-image type and
# browsers wouldn't decode them. Register the types we store, deterministically.
_IMAGE_MIME_TYPES = (
    (".webp", "image/webp"),
    (".avif", "image/avif"),
    (".jpg", "image/jpeg"),
    (".png", "image/png"),
    (".gif", "image/gif"),
)


def create_app() -> FastAPI:
    for ext, mime in _IMAGE_MIME_TYPES:
        mimetypes.add_type(mime, ext)

    app = FastAPI(
        title="Casa in Contrada API",
        version="0.1.0",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Single auth gate for every user-facing route (see core/security.py):
    # a no-op while AUTH_ENABLED=false, a hard 401 once it's on. /health and
    # /admin/* (own Bearer auth) stay out of it.
    user_gate = [Depends(require_user)]
    app.include_router(listings.router, prefix="/api/v1", dependencies=user_gate)
    app.include_router(contrade.router, prefix="/api/v1", dependencies=user_gate)
    app.include_router(admin.router, prefix="/api/v1")

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok"}

    # StaticFiles mounts can't take dependencies, so /media gets the same
    # gate via middleware (cookie-based: <img> requests carry no headers).
    @app.middleware("http")
    async def media_auth(request: Request, call_next):
        if (
            settings.auth_enabled
            and request.url.path.startswith(f"{settings.media_url_prefix}/")
            and not is_authorized(request)
        ):
            return JSONResponse(status_code=401, content={"detail": "Autenticazione richiesta"})
        return await call_next(request)

    os.makedirs(settings.media_root, exist_ok=True)
    app.mount(settings.media_url_prefix, StaticFiles(directory=settings.media_root), name="media")

    return app


app = create_app()
