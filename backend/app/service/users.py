"""Office accounts and the activity log. Part of Service (see __init__.py).

Each person in the office has their own username and password, made by an admin. The site's own account (`owner`,
signed in with APP_PASSWORD) is always an admin and is never stored. Every office change, every sign-in and every refused
sign-in is written to the activity log with who did it, so the office can always see who changed what and when.
"""
import datetime as dt
import secrets
import uuid
from typing import Optional

from .. import auth, config, live
from ..models import AuditEntry, NewUser, OwnerAccess, PasswordChange, SignInAlert, User, UserChange, UserRecord

from .core import Conflict, NotFound

_DUMMY_SALT = "00" * 16


def _now() -> dt.datetime:
    return dt.datetime.now(live.IST)


def _stamp() -> str:
    return _now().isoformat(timespec="seconds")


def _view(rec: UserRecord) -> User:
    return User(username=rec.username, name=rec.name, access=rec.access, disabled=rec.disabled, created_at=rec.created_at,
                created_by=rec.created_by, last_sign_in=rec.last_sign_in)


class UsersMixin:
    # ---------------- Accounts
    def users(self) -> list[User]:
        owner = User(username=config.OWNER_USERNAME, name="Owner", access="admin", disabled=False, created_at="", created_by="", last_sign_in=None, owner=True)
        return [owner] + sorted((_view(r) for r in self.store.all("users", UserRecord)), key=lambda u: u.username)

    def add_user(self, new: NewUser, by: auth.Who) -> User:
        if new.username == config.OWNER_USERNAME:
            raise Conflict(f"“{config.OWNER_USERNAME}” is the site's own account. Choose another username.")
        if self.store.get("users", new.username, UserRecord):
            raise Conflict(f"There is already an account called {new.username}.")
        if self.store.count("users") >= config.MAX_USERS:
            raise Conflict(f"There are already {config.MAX_USERS} accounts. Remove the ones no longer used first.")
        salt = secrets.token_hex(16)
        rec = UserRecord(username=new.username, name=new.name, access=new.access, salt=salt, hash=auth.hash_password(new.password, salt),
                         version=secrets.token_hex(8), created_at=_stamp(), created_by=by.user)
        if not self.store.replace_if("users", rec.username, rec, None):  # two admins adding the same name at once
            raise Conflict(f"There is already an account called {new.username}.")
        return _view(rec)

    def _user(self, username: str) -> UserRecord:
        if username.lower() == config.OWNER_USERNAME:
            raise Conflict("The owner's account is set by APP_PASSWORD in the server settings and cannot be changed here.")
        rec = self.store.get("users", username.lower(), UserRecord)
        if not rec:
            raise NotFound(f"No account {username}")
        return rec

    def _update(self, username: str, change) -> UserRecord:
        """Saves `change(record)` only if nobody changed the account in between (another copy of the server may be
        switching it off at that moment), reading it again and retrying if they did, so no change is ever undone unseen."""
        for _ in range(3):
            raw = self.store.get_raw("users", username)
            if raw is None:
                raise NotFound(f"No account {username}")
            rec = change(UserRecord.model_validate_json(raw))
            if self.store.replace_if("users", username, rec, raw):
                return rec
        raise Conflict("This account was changed from another screen at the same moment. Please try again.")

    def change_user(self, username: str, change: UserChange, by: auth.Who) -> User:
        rec = self._user(username)
        if rec.username == by.user and (change.disabled or change.access != "admin"):
            raise Conflict("You cannot switch off your own account or take away your own admin access. Ask another admin.")
        # A new access counts from the next request; switching off also gives a new version, so no saved sign-in holds.
        rec = self._update(rec.username, lambda r: r.model_copy(update={"name": change.name, "access": change.access, "disabled": change.disabled,
                                                                        "version": secrets.token_hex(8) if change.disabled and not r.disabled else r.version}))
        return _view(rec)

    def reset_password(self, username: str, password: str) -> None:
        """An admin sets a new password, for example when someone forgot theirs. Every device of theirs is signed out."""
        rec = self._user(username)
        salt = secrets.token_hex(16)
        hashed = auth.hash_password(password, salt)
        self._update(rec.username, lambda r: r.model_copy(update={"salt": salt, "hash": hashed, "version": secrets.token_hex(8)}))

    def remove_user(self, username: str, by: auth.Who) -> None:
        rec = self._user(username)
        if rec.username == by.user:
            raise Conflict("You cannot remove your own account. Ask another admin.")
        self.store.delete("users", rec.username)

    # ---------------- Signing in
    def office_sign_in(self, username: str, password: str) -> Optional[auth.Who]:
        """The account if the password is right; None otherwise. The same work is done either way, so the answer's timing
        does not tell which usernames exist."""
        name = username.strip().lower()
        if name in ("", config.OWNER_USERNAME):
            if not auth.password_matches(password):
                return None
            return auth.Who("office", version=auth.owner_version(self.store), user=config.OWNER_USERNAME, name="Owner", access="admin")
        rec = self.store.get("users", name, UserRecord)
        given = auth.hash_password(password, rec.salt if rec else _DUMMY_SALT)
        if not rec or rec.disabled or not secrets.compare_digest(given, rec.hash):
            return None
        rec = self._update(rec.username, lambda r: r.model_copy(update={"last_sign_in": _stamp()}))
        if rec.disabled:  # switched off at this very moment
            return None
        return auth.Who("office", version=rec.version, user=rec.username, name=rec.name, access=rec.access)

    def change_password(self, who: auth.Who, change: PasswordChange) -> auth.Who:
        """A person changes their own password. Their other devices are signed out; this one gets a new sign-in."""
        if who.user == config.OWNER_USERNAME:
            raise Conflict("The owner's password is APP_PASSWORD in the server settings. Change it there.")
        rec = self._user(who.user)
        if not secrets.compare_digest(auth.hash_password(change.current, rec.salt), rec.hash):
            raise Conflict("Your current password is not right.")
        if change.new == change.current:
            raise Conflict("Choose a new password that is different from the current one.")
        salt = secrets.token_hex(16)
        hashed = auth.hash_password(change.new, salt)
        rec = self._update(rec.username, lambda r: r.model_copy(update={"salt": salt, "hash": hashed, "version": secrets.token_hex(8)}))
        return auth.Who("office", version=rec.version, user=rec.username, name=rec.name, access=rec.access)

    def sign_out_everywhere(self, who: auth.Who) -> None:
        """Every device signed in to this account is signed out, this one too (a lost laptop or phone)."""
        if who.user == config.OWNER_USERNAME:
            self.store.put("settings", "owner", OwnerAccess(version=secrets.token_hex(8)))
            return
        self._update(self._user(who.user).username, lambda r: r.model_copy(update={"version": secrets.token_hex(8)}))

    # ---------------- Activity log
    def audit(self, who: Optional[auth.Who], action: str, detail: str = "", address: str = "", actor: str = "") -> None:
        """Writes one line to the activity log. Never stops the change it records: a failure here is only logged."""
        now = _now()
        name = (who.name or who.user) if who and who.role == "office" else f"Driver of {who.truck}" if who else actor
        entry = AuditEntry(time=now.isoformat(timespec="seconds"), actor=who.actor if who else actor, actor_name=name or "unknown",
                           action=action, detail=detail[:500], address=address)
        key = f"{now:%Y-%m-%dT%H:%M:%S}-{uuid.uuid4().hex[:6]}"  # starts with the date, so old lines can be cleared by date
        try:
            self.store.put("audit", key, entry)
            if config.AUDIT_KEEP_DAYS > 0 and secrets.randbelow(100) == 0:  # now and then, clear lines past the keeping time
                self.store.delete_before("audit", (now - dt.timedelta(days=config.AUDIT_KEEP_DAYS)).strftime("%Y-%m-%d"))
        except Exception:  # noqa: BLE001  # the change itself was made; losing its log line must not undo it
            import logging
            logging.getLogger("coldchain.audit").exception("Could not write the activity log")

    def audit_log(self, limit: int = 500) -> list[AuditEntry]:
        return self.store.latest("audit", AuditEntry, limit)

    def sign_in_alert(self) -> SignInAlert:
        """Refused sign-ins (office and drivers) in the last 24 hours, from the newest lines of the activity log."""
        since = (_now() - dt.timedelta(hours=24)).isoformat(timespec="seconds")
        refused = [e for e in self.store.latest("audit", AuditEntry, 1000) if e.time >= since and e.action.startswith("Refused")]
        return SignInAlert(refused=len(refused), alert=len(refused) >= config.REFUSED_SIGN_IN_ALERT, latest=refused[0].time if refused else None)
