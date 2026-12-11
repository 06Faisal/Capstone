"""Who may use the app, and how often.

Two kinds of sign-in:
- office staff, each with their own username and password (made by an admin on the Users screen), or the site's own
  account `owner` with APP_PASSWORD. What an account may do depends on its access: admin (everything, including accounts
  and the activity log), dispatcher (the day's work) or viewer (may only look);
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
from dataclasses import dataclass, replace
from functools import lru_cache
from typing import Optional
from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response

from . import config
from .models import DriverAccess, OwnerAccess, Revoked, UserRecord
from .store import Store

COOKIE = "__Host-coldchain" if config.IS_PRODUCTION else "coldchain"  # __Host-: only this exact site, only over HTTPS
OPEN_PATHS = ("/health", "/auth/login", "/auth/driver-login", "/auth/logout", "/auth/session", "/auth/driver-request")
OPEN_PREFIXES = ("/auth/driver-request/",)  # a phone asking to be let in collects the office's answer here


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
    version: str = ""  # which of that truck's codes, or of the account's passwords, they signed in with
    user: str = ""  # an office account's username
    name: str = ""  # how the activity log names them
    access: str = ""  # an office account's access: admin, dispatcher or viewer
    nonce: str = ""  # this sign-in's own id, so signing out can end it on the server
    expires: int = 0  # when this sign-in runs out (seconds since 1970)

    @property
    def scope(self) -> str:
        """Kept apart per sign-in, e.g. a repeated change's saved answer."""
        return f"office:{self.user}" if self.role == "office" else f"driver:{self.truck}"

    @property
    def actor(self) -> str:
        """Who did something, for the activity log."""
        return self.user if self.role == "office" else f"driver:{self.truck}"


OFFICE = Who("office", user=config.OWNER_USERNAME, name="Owner", access="admin")


def session_hours(who: Who) -> float:
    """A driver's phone stays signed in a week (it must work without signal); an office sign-in lasts one working day."""
    return config.SESSION_HOURS if who.role == "driver" else config.OFFICE_SESSION_HOURS


def new_token(who: Who = OFFICE) -> str:
    claims = {"exp": int(time.time() + session_hours(who) * 3600), "n": secrets.token_hex(8), "r": who.role, "v": who.version}
    if who.role == "driver":
        claims |= {"t": who.truck}
    else:
        claims |= {"u": who.user or config.OWNER_USERNAME}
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
    version, nonce = claims.get("v", ""), claims.get("n", "")
    if not isinstance(version, str) or not isinstance(nonce, str):
        return None
    if claims.get("r") == "office":
        user = claims.get("u") or config.OWNER_USERNAME  # cookies from before accounts existed belong to the owner
        return Who("office", version=version, user=user, nonce=nonce, expires=claims["exp"]) if isinstance(user, str) else None
    if claims.get("r") == "driver" and isinstance(claims.get("t"), str):
        return Who("driver", claims["t"], version, nonce=nonce, expires=claims["exp"])
    return None


def _revoked_key(found: Who) -> str:
    """Starts with the day the sign-in runs out, so ended sign-ins can be cleared once they would have run out anyway."""
    return f"{time.strftime('%Y-%m-%d', time.gmtime(found.expires))}:{found.nonce}"


def revoke(found: Optional[Who], store: Store) -> None:
    """Ends a sign-in on the server: its cookie is refused from now on, even a copy of it."""
    if found is None or not found.nonce:
        return
    store.put("revoked", _revoked_key(found), Revoked(at=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())))
    store.delete_before("revoked", time.strftime("%Y-%m-%d", time.gmtime()))  # those that have run out by now


def valid_token(token: Optional[str]) -> bool:
    return read_token(token) is not None


def password_matches(given: str) -> bool:
    if not config.APP_PASSWORD:
        return False
    # Compared as fixed-length digests in constant time, so the answer's timing says nothing about the password.
    return hmac.compare_digest(hashlib.sha256(given.encode()).digest(), hashlib.sha256(config.APP_PASSWORD.encode()).digest())


def owner_version(store: Store) -> str:
    saved = store.get("settings", "owner", OwnerAccess)
    return saved.version if saved else ""


def who(request: Request, store: Store) -> Optional[Who]:
    """Who is signed in on this request: None when nobody is, a driver's code has been replaced since, or an account was
    switched off, removed or signed out everywhere since. On a developer's own computer with no password, everyone is the owner."""
    if not required():
        return OFFICE
    return current(read_token(request.cookies.get(COOKIE)), store)


def current(found: Optional[Who], store: Store) -> Optional[Who]:
    """`found` (read from a cookie) as it stands now, with the account's current access; None if it no longer holds."""
    if found is None:
        return None
    if found.nonce and store.get_raw("revoked", _revoked_key(found)) is not None:  # signed out on the server
        return None
    if found.role == "driver":
        access = store.get("driver_access", found.truck, DriverAccess)
        return found if access and hmac.compare_digest(access.version, found.version) else None
    if found.user == config.OWNER_USERNAME:
        ok = hmac.compare_digest(owner_version(store), found.version) and (config.APP_PASSWORD or not required())
        return replace(OFFICE, version=found.version, nonce=found.nonce, expires=found.expires) if ok else None
    rec = store.get("users", found.user, UserRecord)
    if not rec or rec.disabled or not hmac.compare_digest(rec.version, found.version):
        return None
    return Who("office", version=rec.version, user=rec.username, name=rec.name, access=rec.access, nonce=found.nonce, expires=found.expires)


def signed_in(request: Request, store: Store) -> bool:
    return who(request, store) is not None


def set_cookie(response: Response, signed: Who = OFFICE) -> None:
    response.set_cookie(COOKIE, new_token(signed), max_age=int(session_hours(signed) * 3600), httponly=True, secure=config.IS_PRODUCTION, samesite="strict", path="/")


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


def hash_password(password: str, salt: str) -> str:
    """An account's password, as kept: salted and slow on purpose (scrypt), exactly as typed."""
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**14, r=8, p=1, dklen=32).hex()


# What only an admin may reach, and what anyone signed in to the office may change about their own sign-in.
ADMIN_PATHS = ("/users", "/audit")
OWN_ACCOUNT = ("/auth/password", "/auth/logout-everywhere")


def office_may(signed: Who, method: str, path: str) -> bool:
    """admin: everything; dispatcher: everything but accounts and the activity log; viewer: only to look."""
    if signed.access == "admin":
        return True
    if any(path == p or path.startswith(p + "/") for p in ADMIN_PATHS):
        return False
    return signed.access == "dispatcher" or method in ("GET", "HEAD") or path in OWN_ACCOUNT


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


def limit(store: Store, request: Request, name: str, per_address: bool = True, signed: Optional[Who] = None) -> None:
    """Counts this request against a limit from config.RATE_LIMITS and refuses it once the limit is passed.
    Signed-in requests count per account (or per truck), so a whole office behind one internet address, or drivers on
    one mobile network, never share a limit. Sign-in attempts count per address."""
    allowed_hits, window = config.RATE_LIMITS[name]
    key = f"{name}:{signed.scope}" if signed is not None else f"{name}:{client_address(request)}" if per_address else name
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
        if request.method == "OPTIONS" or path in OPEN_PATHS or path.startswith(OPEN_PREFIXES):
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
            found = read_token(request.cookies.get(COOKIE))
            raise HTTPException(401, "Please sign in. This phone was signed out because the office made a new code for the truck." if found and found.role == "driver"
                                else "Please sign in again. This account was signed out, changed or switched off.")
        if signed.role == "driver" and not driver_may(signed, request.method, path):
            raise HTTPException(403, f"A driver's phone shows only truck {signed.truck}. Ask the office for anything else.")
        if signed.role == "office" and not office_may(signed, request.method, path):
            raise HTTPException(403, "Only an admin can do this." if signed.access == "dispatcher" or request.method in ("GET", "HEAD")
                                else "Your account can only view. Ask an admin to change your access.")
        request.state.who = signed
        limit(store, request, "plan" if path in ("/plan/rebuild", "/plan/preview") else "write" if changes else "read", signed=signed)

    return check
