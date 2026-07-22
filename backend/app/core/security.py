"""
Central auth chokepoint for the whole API.

Two levels:
  - require_admin: Bearer token == SECRET_KEY, for /admin/* (already live).
  - require_user: gate for all public routes (/listings, /contrade, /media),
    driven by the AUTH_ENABLED env var. With AUTH_ENABLED=false (default)
    it's a no-op, preserving today's public behavior.

The login itself is out of scope for now: it will be SSO against an
existing external app. Everything converges here so that wiring it in later
means implementing is_authorized() only, then flipping AUTH_ENABLED=true —
no route needs to change.
"""

import secrets

from fastapi import Depends, HTTPException, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings

_bearer = HTTPBearer()


def require_admin(
    creds: HTTPAuthorizationCredentials = Depends(_bearer),
) -> None:
    """Admin auth: static Bearer token compared in constant time."""
    if not secrets.compare_digest(creds.credentials, settings.secret_key):
        raise HTTPException(status_code=401, detail="Unauthorized")


def is_authorized(request: Request) -> bool:
    """
    TODO(SSO): validate the session issued after the external-app SSO login.

    Must accept credentials from BOTH places:
      - the Authorization header (fetch() calls from the SPA);
      - a cookie (needed for /media <img> requests, which never carry an
        Authorization header).

    Until implemented, nobody is authorized: turning AUTH_ENABLED on locks
    every gated route down (fail-closed), which is the intended behavior.
    """
    return False


async def require_user(request: Request) -> None:
    """Router-level dependency for all user-facing routes."""
    if not settings.auth_enabled:
        return
    if not is_authorized(request):
        raise HTTPException(
            status_code=401,
            detail="Autenticazione richiesta",
            headers={"WWW-Authenticate": "Bearer"},
        )
