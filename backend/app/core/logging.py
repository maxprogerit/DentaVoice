"""Structured JSON logging to stdout.

Rules (see Phase 5 for the full PHI hardening):
- Never log request/response bodies of tool calls or webhooks.
- Every record passes through RedactionFilter before it is formatted.
"""

import json
import logging
import sys
from datetime import UTC, datetime
from typing import Any

# Attributes every LogRecord has; anything else was passed via `extra=` and is emitted as a field.
# "color_message" is uvicorn's ANSI-colored duplicate of msg.
_STANDARD_ATTRS = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime", "color_message"}


class RedactionFilter(logging.Filter):
    """Placeholder: scrubs PHI from log records. Real patterns land in Phase 5,
    together with a test that seeds PHI strings and asserts they never reach the output."""

    def filter(self, record: logging.LogRecord) -> bool:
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
            payload["exc"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(JsonFormatter())
    handler.addFilter(RedactionFilter())

    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level.upper())

    # Route uvicorn's loggers through the same handler; drop its access log
    # (URLs could carry identifiers, and we emit our own request logs later).
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True
    logging.getLogger("uvicorn.access").disabled = True
