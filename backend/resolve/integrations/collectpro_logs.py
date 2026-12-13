"""Logs adapter: reads CollectPro JSONL logs from the shared volume (read-only).

Query syntax: whitespace-separated terms, all must match (AND).
  - `key=value`  → the record's field (top-level or extra field) equals value (case-insensitive);
                   `key=a|b` matches either
  - `key!=value` → field differs
  - `"some phrase"` or `word` → case-insensitive substring of the raw JSON line
"""

from __future__ import annotations

import json
import shlex
from datetime import UTC, datetime
from pathlib import Path

from resolve.core.settings import get_settings
from resolve.integrations.base import LogRecord

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "WARN": 30, "ERROR": 40, "CRITICAL": 50}
TOP = {"ts", "level", "service", "event", "msg"}


def _parse_ts(v: str) -> datetime:
    dt = datetime.fromisoformat(v.replace("Z", "+00:00"))
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class _Term:
    def __init__(self, raw: str):
        self.key = self.values = None
        self.negate = False
        self.text = None
        if "!=" in raw:
            k, v = raw.split("!=", 1)
            self.key, self.values, self.negate = k, [x.lower() for x in v.split("|")], True
        elif "=" in raw and not raw.startswith("="):
            k, v = raw.split("=", 1)
            self.key, self.values = k, [x.lower() for x in v.split("|")]
        else:
            self.text = raw.lower()

    def match(self, rec: dict, line_lower: str) -> bool:
        if self.text is not None:
            return self.text in line_lower
        val = rec.get(self.key)
        hit = val is not None and str(val).lower() in self.values
        return not hit if self.negate else hit


class CollectProLogsAdapter:
    def __init__(self, log_dir: str | None = None):
        self.log_dir = Path(log_dir or get_settings().collectpro_log_dir)

    def _files(self) -> list[Path]:
        if not self.log_dir.exists():
            return []
        return sorted(self.log_dir.glob("*.jsonl"))

    def search(self, query: str, *, service: str | None = None, start: datetime | None = None,
               end: datetime | None = None, level: str | None = None, limit: int = 100) -> list[LogRecord]:
        try:
            terms = [_Term(t) for t in shlex.split(query or "")]
        except ValueError:
            terms = [_Term(t) for t in (query or "").split()]
        start, end = _as_utc(start), _as_utc(end)
        min_level = LEVELS.get((level or "").upper())
        limit = max(1, min(int(limit), 1000))
        out: list[LogRecord] = []
        # Newest first: logs are appended chronologically, so scan files/lines in reverse.
        for path in reversed(self._files()):
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                lines = fh.readlines()
            for line in reversed(lines):
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                    ts = _parse_ts(rec["ts"])
                except (ValueError, KeyError, TypeError):
                    continue
                if end and ts > end:
                    continue
                if start and ts < start:
                    break  # older than the range from here on
                if service and str(rec.get("service", "")).lower() != service.lower():
                    continue
                if min_level and LEVELS.get(str(rec.get("level", "")).upper(), 0) < min_level:
                    continue
                low = line.lower()
                if not all(t.match(rec, low) for t in terms):
                    continue
                out.append(LogRecord(ts=ts, level=str(rec.get("level", "")), service=str(rec.get("service", "")),
                                     event=str(rec.get("event", "")), msg=str(rec.get("msg", "")),
                                     fields={k: v for k, v in rec.items() if k not in TOP}))
                if len(out) >= limit:
                    return out
        return out
