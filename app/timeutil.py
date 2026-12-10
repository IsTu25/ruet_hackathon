"""Frozen contract: timestamp parsing and Dhaka-clock helpers (fully implemented)."""

import re
from datetime import date, datetime, timedelta, timezone

DHAKA = timezone(timedelta(hours=6))
_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}[+-]\d{2}:\d{2}$")
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def parse_ts(value: object) -> datetime | None:
    """Parse `YYYY-MM-DDTHH:MM:SS+06:00`; None if not a valid timestamp string."""
    if type(value) is not str or not _TS_RE.match(value):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_date(value: object) -> date | None:
    """Parse `YYYY-MM-DD`; None if invalid."""
    if type(value) is not str or not _DATE_RE.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def to_dhaka(ts: datetime) -> datetime:
    return ts.astimezone(DHAKA)


def dhaka_hour(ts: datetime) -> int:
    """Hour 0-23 a clock in Dhaka showed (txn.hour)."""
    return to_dhaka(ts).hour


def dhaka_hour_key(ts: datetime) -> tuple[date, int]:
    """Bucket for analyst hold capacity: one per Dhaka clock hour."""
    local = to_dhaka(ts)
    return local.date(), local.hour


def whole_minutes(earlier: datetime, later: datetime) -> int:
    """Whole minutes from `earlier` to `later`, rounded down."""
    return int((later - earlier).total_seconds() // 60)


def dhaka_days_between(first: date, ts: datetime) -> int:
    """Calendar days in Dhaka from `first` to the day of `ts`."""
    return (to_dhaka(ts).date() - first).days


def in_window(past: datetime, now: datetime, minutes: int) -> bool:
    """`past` lies in [now - minutes, now], both ends included."""
    return now - timedelta(minutes=minutes) <= past <= now
