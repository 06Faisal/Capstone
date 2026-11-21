"""Who may use the app, and how often.

Two kinds of sign-in:
- the office, with the password (APP_PASSWORD): everything;
- a driver, with their truck's number and the code the office made for them: only that truck's route, and only the
  changes a driver makes to it (loading, deliveries, readings, problems). Every other screen is refused.
Signing in sets a signed cookie that names who signed in. The browser sends it with every request; it cannot be read
by scripts on the page and is never sent from another website. A new code for a truck signs its old phone out.
Request limits are counted in the database, so they hold across every copy of the server.
"""
import base64
import hashlib
import hmac
import json
import logging
import re
import secrets
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response

from . import config
from .models import DriverAccess
from .store import Store

COOKIE = "__Host-coldchain" if config.IS_PRODUCTION else "coldchain"  # __Host-: only this exact site, only over HTTPS
OPEN_PATHS = ("/health", "/auth/login", "/auth/driver-login", "/auth/logout", "/auth/session")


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


@dataclass(frozen=True)
class Who:
    """Who a request comes from."""
    role: str  # "office" or "driver"
    truck: str = ""  # a driver's truck: the only one they may see
    version: str = ""  # which of that truck's codes they signed in with

    @property
    def scope(self) -> str:
        """Kept apart per sign-in, e.g. a repeated change's saved answer."""
        return "office" if self.role == "office" else f"driver:{self.truck}"


OFFICE = Who("office")


def new_token(who: Who = OFFICE) -> str:
    claims = {"exp": int(time.time() + config.SESSION_HOURS * 3600), "n": secrets.token_hex(8), "r": who.role}
    if who.role == "driver":
        claims |= {"t": who.truck, "v": who.version}
    body = base64.urlsafe_b64encode(json.dumps(claims, separators=(",", ":")).encode()).decode().rstrip("=")
    return f"{body}.{_sign(body)}"


def read_token(token: Optional[str]) -> Optional[Who]:
    """Who a cookie names, if it was signed here and has not run out. Says nothing yet about a driver's code being current."""
    if not token or not config.APP_PASSWORD or token.count(".") != 1 or len(token) > 1000:
        return None
    body, signature = token.split(".")
    if not hmac.compare_digest(signature, _sign(body)):
        return None
    try:
        claims = json.loads(base64.urlsafe_b64decode(body + "=" * (-len(body) % 4)))
    except ValueError:
        return None
    if not isinstance(claims, dict) or not isinstance(claims.get("exp"), int) or claims["exp"] <= time.time():
        return None
    if claims.get("r") == "office":
        return OFFICE
    if claims.get("r") == "driver" and isinstance(claims.get("t"), str) and isinstance(claims.get("v"), str):
        return Who("driver", claims["t"], claims["v"])
    return None


def valid_token(token: Optional[str]) -> bool:
    return read_token(token) is not None


def password_matches(given: str) -> bool:
    if not config.APP_PASSWORD:
        return False
    # Compared as fixed-length digests in constant time, so the answer's timing says nothing about the password.
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(config.APP_PASSWORD.encode()).digest())


def who(request: Request, store: Store) -> Optional[Who]:
    """Who is signed in on this request: None when nobody is, or a driver's code has been replaced since.
    On a developer's own computer with no password, everyone is the office."""
    if not required():
        return OFFICE
    found = read_token(request.cookies.get(COOKIE))
    if found and found.role == "driver":
        access = store.get("driver_access", found.truck, DriverAccess)
        if not access or not hmac.compare_digest(access.version, found.version):
            return None
    return found


def signed_in(request: Request, store: Store) -> bool:
    return who(request, store) is not None


def set_cookie(response: Response, signed: Who = OFFICE) -> None:
    response.set_cookie(COOKIE, new_token(signed), max_age=int(config.SESSION_HOURS * 3600), httponly=True, secure=config.IS_PRODUCTION, samesite="strict", path="/")


def clear_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE, httponly=True, secure=config.IS_PRODUCTION, samesite="strict", path="/")


# ---- drivers' codes
# Eight characters without look-alikes (no 0/O, 1/I/L): about 40 bits, so with five tries per address every 15 minutes
# guessing one is hopeless, while it is still easy to read out over the phone. Shown as two groups: K7MP-3QXA.
CODE_LETTERS = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"


def new_driver_code() -> str:
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
    return f"{code[:4]}-{code[4:]}"


def plain_code(code: str) -> str:
    """As typed on a phone: any case, with or without the dash or spaces."""
    return re.sub(r"[\s-]", "", code).upper()


def hash_code(code: str, salt: str) -> str:
    """Slow on purpose (scrypt), so a copy of the database does not give the codes away."""
    return hashlib.scrypt(plain_code(code).encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32).hex()


def driver_may(signed: Who, method: str, path: str) -> bool:
    """A driver reaches their own truck's /driver/... and the reference data the driver app shows; nothing else."""
    if method in ("GET", "HEAD") and path == "/meta":
        return True
    parts = path.split("/")
    return len(parts) >= 4 and parts[1] == "driver" and parts[2] == signed.truck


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
            if not read_token(request.cookies.get(COOKIE)):
                raise HTTPException(401, "Please sign in.")  # refused before any database work, so floods cost nothing
        signed = who(request, store)
        if signed is None:
            raise HTTPException(401, "Please sign in. This phone was signed out because the office made a new code for the truck.")
        if signed.role == "driver" and not driver_may(signed, request.method, path):
            raise HTTPException(403, f"A driver's phone shows only truck {signed.truck}. Ask the office for anything else.")
        request.state.who = signed
        limit(store, request, "plan" if path == "/plan/rebuild" else "write" if changes else "read")

    return check
