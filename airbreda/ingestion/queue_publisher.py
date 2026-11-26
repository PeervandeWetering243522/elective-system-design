"""Optional Day 2 message-queue path (Redis list `readings`).

Disabled unless REDIS_HOST is set. On Day 3 the deployment moved to a single
VM with direct DB/bucket writes and no second consumer, so the broker was
dropped (ADR-004). The code path is kept so the Day 2 event-driven design can
be re-enabled with one environment variable once a second consumer exists
(ADR-002).
"""

from __future__ import annotations

import json
import logging

from airbreda.core import config
from airbreda.core.log_utils import log_event

logger = logging.getLogger("queue_publisher")
_client = None


def publish(rows: list[dict], queue: str = "readings") -> int:
    """RPUSH each row as JSON. No-op when Redis is not configured. Never raises."""
    global _client
    if not config.REDIS_HOST or not rows:
        return 0
    try:
        if _client is None:
            import redis  # only needed when the queue is enabled

            _client = redis.Redis(host=config.REDIS_HOST, port=6379, socket_timeout=3)
        _client.rpush(queue, *(json.dumps(r, default=str) for r in rows))
        return len(rows)
    except Exception as exc:  # broker down must not stop ingestion: DB write already happened
        log_event(logger, logging.WARNING, "queue_publish_failed", error=str(exc), rows=len(rows))
        return 0
