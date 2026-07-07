import mimetypes
import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.api import admin, contrade, listings
from app.core.config import settings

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

    app.include_router(listings.router, prefix="/api/v1")
    app.include_router(contrade.router, prefix="/api/v1")
    app.include_router(admin.router, prefix="/api/v1")

    @app.get("/api/v1/health")
    async def health():
        return {"status": "ok"}

    os.makedirs(settings.media_root, exist_ok=True)
    app.mount(settings.media_url_prefix, StaticFiles(directory=settings.media_root), name="media")

    return app


app = create_app()
