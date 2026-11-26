"""Shared run-loop and internal /health endpoint for the ingestion services.

Each ingestion script can run two ways:

* one-shot (default) — fetch once and exit; suits cron (`0 * * * * docker run --rm ...`).
* `--loop` — long-running container that fetches every N seconds and serves a
  small internal GET /health (Day 2). This is how the VM runs them, with
  `--restart unless-stopped`, so they come back after a reboot (ADR-005).
"""

from __future__ import annotations

import argparse
import json
import logging
import threading
import time
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Callable

from airbreda.core.log_utils import log_event


@dataclass
class IngestionState:
    """In-memory counters for one source (process lifetime)."""

    source: str
    last_successful_fetch: str | None = None
    bad_data_count: int = 0

    def as_health(self) -> dict:
        return {
            "last_successful_fetch": self.last_successful_fetch,
            "bad_data_count": self.bad_data_count,
            "source": self.source,
        }


def start_health_server(state: IngestionState, port: int, logger: logging.Logger) -> None:
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802 (stdlib naming)
            if self.path.rstrip("/") != "/health":
                self.send_error(404)
                return
            body = json.dumps(state.as_health()).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args) -> None:  # silence default stderr access log
            return

    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log_event(logger, logging.INFO, "health_server_started", port=port)


def parse_args(default_interval: int, default_port: int) -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--loop", action="store_true", help="run forever instead of once")
    parser.add_argument("--interval", type=int, default=default_interval, help="seconds between runs")
    parser.add_argument("--health-port", type=int, default=default_port)
    return parser.parse_args()


def run(
    run_once: Callable[[], bool],
    state: IngestionState,
    logger: logging.Logger,
    default_interval: int,
    default_port: int,
) -> int:
    """Run once (exit code 0/1) or loop forever with a health endpoint."""
    args = parse_args(default_interval, default_port)
    if not args.loop:
        return 0 if run_once() else 1

    start_health_server(state, args.health_port, logger)
    while True:
        started = time.monotonic()
        try:
            run_once()
        except Exception:  # never let one bad run kill the long-running service
            logger.exception(json.dumps({"event": "run_crashed", "source": state.source}))
        elapsed = time.monotonic() - started
        time.sleep(max(5.0, args.interval - elapsed))
