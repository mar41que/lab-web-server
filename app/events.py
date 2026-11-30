import ipaddress
import json
import logging
import os
import re
import socket
from datetime import UTC, datetime
from logging.handlers import WatchedFileHandler
from pathlib import Path
from uuid import uuid4

TRACE = re.compile(r"[a-f0-9]{32}\Z")
RUN = re.compile(r"[A-Za-z0-9_-]{1,64}\Z")


def valid_ip(value):
    try:
        return str(ipaddress.ip_address(value))
    except (ValueError, TypeError):
        return None


def context(request):
    peer = request.client.host if request.client else None
    trusted = peer in {"127.0.0.1", "::1"}
    source = (
        valid_ip(request.headers.get("x-real-ip")) if trusted else None
    ) or valid_ip(peer)
    trace = request.headers.get("x-request-id", "") if trusted else ""
    run = request.headers.get("x-lab-run-id", "") if trusted else ""
    return (
        source,
        trace if TRACE.fullmatch(trace) else uuid4().hex,
        run if RUN.fullmatch(run) else None,
    )


def make_logger(path):
    if not isinstance(path, (str, os.PathLike)):
        raise TypeError(
            f"APP_LOG_PATH must be str or PathLike, got {type(path).__name__}: {path!r}"
        )

    log_file = Path(path)
    log_file.parent.mkdir(parents=True, exist_ok=True)

    # WatchedFileHandler используется на Linux,
    # обычный FileHandler — на Windows.
    if os.name == "nt":
        handler = logging.FileHandler(str(log_file), encoding="utf-8")
    else:
        handler = WatchedFileHandler(str(log_file), encoding="utf-8")

    log = logging.Logger("lab-app-events", level=logging.INFO)
    handler.setFormatter(logging.Formatter("%(message)s"))
    log.addHandler(handler)

    return log


def emit(log, request, action, outcome, status, username=None, reason=None):
    source, trace, run = request.state.lab_context
    event = {
        "@timestamp": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        "event": {
            "id": str(uuid4()),
            "action": action,
            "outcome": outcome,
            "category": ["authentication"]
            if request.url.path in {"/auth/login", "/logout"}
            else ["web"],
        },
        "host": {"name": socket.gethostname()},
        "service": {"name": "lab-web-app"},
        "http": {
            "request": {"method": request.method},
            "response": {"status_code": status},
        },
        "url": {"path": request.url.path},
        "trace": {"id": trace},
    }
    if source:
        event["source"] = {"ip": source}
    if username is not None:
        event["user"] = {"name": username[:64]}
    if reason:
        event["event"]["reason"] = reason
    if run:
        event["lab"] = {"run_id": run}
    log.info(json.dumps(event, ensure_ascii=False, separators=(",", ":")))
