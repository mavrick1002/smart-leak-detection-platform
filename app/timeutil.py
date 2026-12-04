"""All timestamps are stored as canonical UTC strings 'YYYY-MM-DDTHH:MM:SSZ' (sortable)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

FMT = "%Y-%m-%dT%H:%M:%SZ"


def parse_ts(value) -> datetime:
    """Parse ISO-8601 (with Z or offset). Raises ValueError on bad input."""
    if isinstance(value, datetime):
        dt = value
    else:
        s = str(value).strip()
        if not s:
            raise ValueError("empty timestamp")
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        dt = datetime.fromisoformat(s)
    if dt.tzinfo is None:
        raise ValueError("timestamp must carry a timezone (UTC 'Z')")
    return dt.astimezone(timezone.utc)


def fmt(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime(FMT)


def canon(value) -> str:
    return fmt(parse_ts(value))


def now_utc() -> str:
    return fmt(datetime.now(timezone.utc))


def hours_between(a: str, b: str) -> float:
    """b - a in hours."""
    return (parse_ts(b) - parse_ts(a)).total_seconds() / 3600.0


def add_days(ts: str, days: int) -> str:
    return fmt(parse_ts(ts) + timedelta(days=days))


def is_midnight(ts: str) -> bool:
    return ts.endswith("T00:00:00Z")


def day_of(ts: str) -> str:
    return ts[:10]
