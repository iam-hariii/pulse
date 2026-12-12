"""Structured operational signals. Keep account details in the local audit trail."""

import json
import logging
import os
import sys
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from time import perf_counter


def logger():
    log = logging.getLogger("pulse.operations")
    if not log.handlers:
        log.propagate = False
        log.setLevel(logging.INFO)
        if not os.getenv("PULSE_LOG_FILE"):
            log.addHandler(logging.NullHandler())
        if path := os.getenv("PULSE_LOG_FILE"):
            log.addHandler(
                RotatingFileHandler(path, maxBytes=10485760, backupCount=4, encoding="utf8")
            )
    return log


def emit(event, severity="INFO", **values):
    payload = json.dumps(
        {
            "time": datetime.now(UTC).isoformat(),
            "service": "pulse",
            "event": event,
            "severity": severity,
            "environment": os.getenv("PULSE_ENVIRONMENT", "local"),
            **values,
        }
    )
    try:
        print(payload, file=sys.stderr, flush=True)
    except OSError:
        pass
    try:
        logger().info(payload)
    except OSError:
        pass


def instrument(app):
    def monitored(env, start):
        started = perf_counter()
        status = 500

        def capture(line, headers):
            nonlocal status
            result = start(line, headers)
            status = int(line[:3])
            return result

        try:
            return app(env, capture)
        finally:
            route = env.get("PATH_INFO")
            if route not in {
                "/",
                "/health",
                "/api/session",
                "/api/reviews",
                "/api/events",
                "/api/windows",
            }:
                route = "other"
            emit(
                "request",
                "ERROR" if status >= 500 else "INFO",
                route=route,
                status=status,
                duration_ms=round((perf_counter() - started) * 1000, 3),
            )

    return monitored
