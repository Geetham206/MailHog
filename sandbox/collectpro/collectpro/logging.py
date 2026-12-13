"""JSONL application log: ${COLLECTPRO_LOG_DIR}/app.jsonl

Each line: {"ts","level","service","event","request_id","msg", ...fields}
"""

from __future__ import annotations

import json
import os
import threading
import uuid
from contextvars import ContextVar
from datetime import UTC, datetime
from pathlib import Path

request_id_var: ContextVar[str | None] = ContextVar("request_id", default=None)
_lock = threading.Lock()


def log_dir() -> Path:
    return Path(os.environ.get("COLLECTPRO_LOG_DIR", "./logs"))


def log_path() -> Path:
    return log_dir() / "app.jsonl"


def new_request_id() -> str:
    return "req-" + uuid.uuid4().hex[:12]


def format_record(*, ts: datetime, level: str, service: str, event: str, msg: str,
                  request_id: str | None = None, **fields) -> str:
    rec = {
        "ts": ts.astimezone(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z"),
        "level": level,
        "service": service,
        "event": event,
        "request_id": request_id,
        "msg": msg,
    }
    rec.update(fields)
    return json.dumps(rec, default=str, ensure_ascii=False)


def log(level: str, service: str, event: str, msg: str, **fields) -> None:
    # An explicit request_id (e.g. from the access-log middleware, after the context var was reset)
    # wins over the context var; passing both used to raise TypeError and turn every request into a 500.
    request_id = fields.pop("request_id", None) or request_id_var.get()
    line = format_record(ts=datetime.now(UTC), level=level, service=service, event=event, msg=msg,
                         request_id=request_id, **fields)
    path = log_path()
    with _lock:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(line + "\n")


def info(service: str, event: str, msg: str, **fields) -> None:
    log("INFO", service, event, msg, **fields)


def warning(service: str, event: str, msg: str, **fields) -> None:
    log("WARNING", service, event, msg, **fields)


def error(service: str, event: str, msg: str, **fields) -> None:
    log("ERROR", service, event, msg, **fields)
