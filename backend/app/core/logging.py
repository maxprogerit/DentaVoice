"""Structured JSON logging to stdout, with PHI redaction.

Rules:
1. Code never logs request/response bodies of tool calls or webhooks, transcripts, names or phones.
   The test tests/test_phi_logging.py pushes sentinel PHI through every flow and asserts it never
   reaches log output.
2. As a second line of defense, every record passes through RedactionFilter, which scrubs phone
   numbers, emails, PHI-named `extra` fields, and the parts of database errors that echo row values
   (SQLAlchemy "[parameters: ...]", Postgres "DETAIL: Key (...)=(...)").
"""

import json
import logging
import re
import sys
import traceback
from datetime import UTC, datetime
from typing import Any

# Attributes every LogRecord has; anything else was passed via `extra=` and is emitted as a field.
# "color_message" is uvicorn's ANSI-colored duplicate of msg.
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message"}

PHI_FIELDS = {
    "patient_name",
    "caller_name",
    "name",
    "phone",
    "caller_phone",
    "callback_phone",
    "email",
    "transcript",
    "summary",
    "text",
    "utterance",
    "body",
    "payload",
    "arguments",
    "args_json",
    "result",
}
REDACTED = "[REDACTED]"

_PATTERNS = [
    re.compile(r"\[parameters: .*?\](?=\s|$)", re.DOTALL),  # SQLAlchemy bound parameters
    re.compile(
        r"DETAIL:\s+Key \(.*?\)=\(.*?\).*", re.IGNORECASE
    ),  # Postgres unique/exclusion details
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),  # emails
    re.compile(
        r"(?<![\w.-])\+?\d[\d\s().-]{6,}\d(?![\w.-])"
    ),  # phone-like digit runs; not inside UUIDs
]


def scrub(text: str) -> str:
    for pattern in _PATTERNS:
        text = pattern.sub(REDACTED, text)
    return text


class RedactionFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        record.msg = scrub(record.getMessage())
        record.args = None
        for key in list(record.__dict__):
            if key in _STANDARD_ATTRS or key.startswith("_"):
                continue
            if key in PHI_FIELDS:
                setattr(record, key, REDACTED)
            elif isinstance(record.__dict__[key], str):
                setattr(record, key, scrub(record.__dict__[key]))
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
        }
        for key, value in record.__dict__.items():
            if key not in _STANDARD_ATTRS and not key.startswith("_"):
                payload[key] = value
        if record.exc_info:
            # Exception messages can echo data (e.g. a DB error with row values): scrub them too.
            payload["exc"] = scrub("".join(traceback.format_exception(*record.exc_info)))
        return json.dumps(payload, default=str)


def build_handler(stream: Any = None) -> logging.Handler:
    handler = logging.StreamHandler(stream or sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())
    return handler


def configure_logging(level: str = "INFO") -> None:
    """Idempotent: replaces only the handler it installed earlier, leaving other handlers alone."""
    root = logging.getLogger()
    for h in [h for h in root.handlers if getattr(h, "_dentavoice", False)]:
        root.removeHandler(h)
    handler = build_handler()
    handler._dentavoice = True  # type: ignore[attr-defined]
    root.addHandler(handler)
    root.setLevel(level.upper())

    # Route uvicorn's loggers through the same handler; drop its access log
    # (URLs could carry identifiers, and the app emits its own request logs).
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
    # The Anthropic/httpx clients log request URLs at INFO; keep them at WARNING.
    for noisy in ("httpx", "httpcore", "anthropic"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
