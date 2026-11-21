"""Who may use the app, and how often.

One password (APP_PASSWORD) opens the whole site. Signing in sets a signed cookie that the browser sends with
every request; the cookie cannot be read by scripts on the page and is never sent from another website.
Request limits are counted in the database, so they hold across every copy of the server.
"""
import hashlib
import hmac
import logging
import secrets
import time
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response

from . import config
from .store import Store

COOKIE = "__Host-coldchain" if config.IS_PRODUCTION else "coldchain"  # __Host-: only this exact site, only over HTTPS
OPEN_PATHS = ("/health", "/auth/login", "/auth/logout", "/auth/session")


def required() -> bool:
    return bool(config.APP_PASSWORD) or config.IS_PRODUCTION


log = logging.getLogger("coldchain.auth")


@lru_cache(maxsize=4)
def _derived_key(password: str) -> bytes:
    """Slow on purpose (scrypt, about 50 ms once per server copy): testing guesses against a cookie costs as much as this each."""
    if config.IS_PRODUCTION and len(password) < config.MIN_PASSWORD_LENGTH:
        log.warning("APP_PASSWORD is shorter than %s characters; choose a longer one", config.MIN_PASSWORD_LENGTH)
    return hashlib.scrypt(password.encode(), salt=b"coldchain-session-v2", n=2**14, r=8, p=1, dklen=32)


def _key() -> bytes:
    if config.SESSION_SECRET:
        return hashlib.sha256(b"coldchain-session-v2" + config.SESSION_SECRET.encode() + config.APP_PASSWORD.encode()).digest()
    return _derived_key(config.APP_PASSWORD)


def _sign(body: str) -> str:
    return hmac.new(_key(), body.encode(), hashlib.sha256).hexdigest()


def new_token() -> str:
    body = f"{int(time.time() + config.SESSION_HOURS * 3600)}.{secrets.token_hex(8)}"
    return f"{body}.{_sign(body)}"


def valid_token(token: Optional[str]) -> bool:
    if not token or not config.APP_PASSWORD or token.count(".") != 2:
        return False
    body, _, signature = token.rpartition(".")
    if not hmac.compare_digest(signature, _sign(body)):
        return False
    expires = body.split(".")[0]
    return expires.isdigit() and int(expires) > time.time()


def password_matches(given: str) -> bool:
    if not config.APP_PASSWORD:
        return False
    # Compared as fixed-length digests in constant time, so the answer's timing says nothing about the password.
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(config.APP_PASSWORD.encode()).digest())


def signed_in(request: Request) -> bool:
    return valid_token(request.cookies.get(COOKIE))


def set_cookie(response: Response) -> None:
    response.set_cookie(COOKIE, new_token(), max_age=int(config.SESSION_HOURS * 3600), httponly=True, secure=config.IS_PRODUCTION, samesite="strict", path="/")


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, httponly=True, secure=config.IS_PRODUCTION, samesite="strict", path="/")


def client_address(request: Request) -> str:
    """The caller's address. On Vercel the platform sets x-real-ip itself, so a caller cannot fake it."""
    if config.IS_PRODUCTION:
        real = request.headers.get("x-real-ip") or request.headers.get("x-forwarded-for", "").split(",")[0]
        if real.strip():
            return real.strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def limit(store: Store, request: Request, name: str, per_address: bool = True) -> None:
    """Counts this request against a limit from config.RATE_LIMITS and refuses it once the limit is passed."""
    allowed_hits, window = config.RATE_LIMITS[name]
    key = f"{name}:{client_address(request)}" if per_address else name
    ok, wait = store.allow(key, allowed_hits, window)
    if not ok:
        minutes = max(1, round(wait / 60))
        raise HTTPException(429, f"Too many requests. Try again in about {minutes} minute{'s' if minutes > 1 else ''}.", headers={"Retry-After": str(wait)})


def _same_site(request: Request) -> bool:
    """A browser names the page a request came from. Anything that changes data must come from our own pages."""
    origin = request.headers.get("origin")
    if not origin:  # not sent by a browser page (a script or test); the cookie rules already cover browsers
        return True
    if origin in config.CORS_ORIGINS or (config.DRIVER_APP_URL and origin == config.DRIVER_APP_URL):
        return True
    host = request.headers.get("x-forwarded-host") or request.headers.get("host", "")
    return urlsplit(origin).netloc == host


def guard(store: Store):
    """Runs before every request: checks the sign-in, where the request came from, and the request limits."""

    def check(request: Request) -> None:
        # Behind /api on the deployed site, the path arrives with that prefix; the checks below use the path without it.
        path = request.scope.get("path", "").removeprefix(request.scope.get("root_path", "")) or "/"
        if request.method == "OPTIONS" or path in OPEN_PATHS:
            return
        changes = request.method not in ("GET", "HEAD")
        if changes and not _same_site(request):
            raise HTTPException(403, "This request did not come from the app.")
        if config.IS_PRODUCTION and store.kind == "sqlite":
            # A file on the server is temporary there and separate for each copy of it: the day would be lost or split.
            raise HTTPException(503, "No database is connected. Set DATABASE_URL in the server settings.")
        if required():
            if not config.APP_PASSWORD:
                raise HTTPException(503, "The site has no password yet. Set APP_PASSWORD in the server settings.")
            if not signed_in(request):
                raise HTTPException(401, "Please sign in.")  # refused before any database work, so floods cost nothing
        limit(store, request, "plan" if path == "/plan/rebuild" else "write" if changes else "read")

    return check
