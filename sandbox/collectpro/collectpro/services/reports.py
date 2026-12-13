"""Reports module: pre-generated PDF reports only (no export/download of data)."""

from __future__ import annotations

REPORTS = [
    {"id": "daily-collections-summary", "title": "Daily collections summary", "format": "pdf",
     "schedule": "daily 02:00 IST", "path": "/reports/files/daily-collections-summary.pdf"},
    {"id": "monthly-team-performance", "title": "Monthly team performance", "format": "pdf",
     "schedule": "monthly, 1st 03:00 IST", "path": "/reports/files/monthly-team-performance.pdf"},
    {"id": "regulator-call-hours", "title": "Regulator call-hours report", "format": "pdf",
     "schedule": "weekly, Mon 04:00 IST", "path": "/reports/files/regulator-call-hours.pdf"},
]


def list_reports() -> list[dict]:
    return [dict(r) for r in REPORTS]


def supported_formats() -> set[str]:
    return {r["format"] for r in REPORTS}
