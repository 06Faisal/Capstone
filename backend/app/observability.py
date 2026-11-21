"""What the server records about itself: one log line per request with an id that ties together everything that request
logged, and (optionally) error reports to Sentry.

Logs never hold request or response bodies, passwords, cookies, signatures or query strings: only the method, the path,
the answer's status and how long it took. Vercel keeps these lines and lets them be searched by request id."""
import contextvars
import json
import logging
import re
import time
import uuid

from . import config

request_id: contextvars.ContextVar[str] = contextvars.ContextVar("request_id", default="-")
_ID = re.compile(r"[A-Za-z0-9-]{8,64}")


def new_request_id(incoming: str | None) -> str:
    """The caller's id when it sent a sensible one (to follow a request through), otherwise a new one."""
    return incoming if incoming and _ID.fullmatch(incoming) else uuid.uuid4().hex[:12]


class JsonLines(logging.Formatter):
    """One JSON object per line, so the hosting's log search can filter by field (request id, level, path)."""

    def format(self, record: logging.LogRecord) -> str:
        line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(record.created)), "level": record.levelname, "logger": record.name,
                "message": record.getMessage(), "requestId": request_id.get()}
        line.update(getattr(record, "fields", {}))
        if record.exc_info:
            line["error"] = self.formatException(record.exc_info)
        return json.dumps(line, ensure_ascii=False)


def setup() -> None:
    """Called once when the server starts."""
    root = logging.getLogger()
    if not any(isinstance(h.formatter, JsonLines) for h in root.handlers):
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLines())
        root.handlers = [handler]
        root.setLevel(logging.INFO)
    for noisy in ("httpx", "uvicorn.access"):  # the request line below replaces their own
        logging.getLogger(noisy).setLevel(logging.WARNING)
    if config.SENTRY_DSN:
        try:
            import sentry_sdk
            sentry_sdk.init(dsn=config.SENTRY_DSN, send_default_pii=False, traces_sample_rate=0.0,
                            environment="production" if config.IS_PRODUCTION else "development")
        except Exception:  # error reports are a help, never a reason not to start
            logging.getLogger("coldchain").exception("Error reports to Sentry could not be switched on")


def log_request(method: str, path: str, status: int, started: float) -> None:
    logging.getLogger("coldchain.request").info(
        "%s %s %s", method, path, status,
        extra={"fields": {"method": method, "path": path, "status": status, "ms": round((time.perf_counter() - started) * 1000)}})
