"""Structured JSON logging shared by every AirBreda service.

Every log line is a single JSON object on stdout, so `docker logs`,
CloudWatch Logs Insights or any log shipper can filter on fields such as
`event`, `source` or `level` instead of grepping free text.
"""

from __future__ import annotations

import json
import logging
import sys
from datetime import datetime, timezone
from typing import Any


class JsonFormatter(logging.Formatter):
    """Merge the JSON payload of a log message with standard metadata."""

    def __init__(self, service: str) -> None:
        super().__init__()
        self.service = service

    def format(self, record: logging.LogRecord) -> str:
        message = record.getMessage()
        try:
            payload = json.loads(message)
            if not isinstance(payload, dict):
                payload = {"message": payload}
        except (json.JSONDecodeError, TypeError):
            payload = {"message": message}
        entry = {
            "ts": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "level": record.levelname,
            "service": self.service,
            **payload,
        }
        if record.exc_info:
            entry["exception"] = self.formatException(record.exc_info)
        return json.dumps(entry, default=str)


def setup_logging(service: str, level: int = logging.INFO) -> logging.Logger:
    """Configure the root logger once to emit JSON to stdout."""
    root = logging.getLogger()
    if not any(getattr(h, "_airbreda", False) for h in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter(service))
        handler._airbreda = True  # type: ignore[attr-defined]
        root.handlers = [handler]
    root.setLevel(level)
    # Keep third-party chatter (boto, urllib3) out of the structured stream.
    for noisy in ("botocore", "boto3", "urllib3", "s3transfer"):
        logging.getLogger(noisy).setLevel(logging.WARNING)
    return logging.getLogger(service)


def log_event(logger: logging.Logger, level: int, event: str, **fields: Any) -> None:
    """Log one structured event, e.g. log_event(log, logging.INFO, "fetch_success", ...)."""
    logger.log(level, json.dumps({"event": event, **fields}, default=str))
