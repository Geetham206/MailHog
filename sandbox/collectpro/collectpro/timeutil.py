"""Time helpers. The business timezone is IST (Asia/Kolkata)."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


def as_utc(dt: datetime) -> datetime:
    """Treat naive datetimes (SQLite) as UTC."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def ist_day(dt: datetime) -> date:
    return as_utc(dt).astimezone(IST).date()


def ist_day_bounds_utc(day: date) -> tuple[datetime, datetime]:
    start = datetime.combine(day, time.min, tzinfo=IST).astimezone(UTC)
    return start, start + timedelta(days=1)


def today_ist() -> date:
    return datetime.now(IST).date()
