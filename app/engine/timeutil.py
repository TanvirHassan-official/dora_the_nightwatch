"""P3a: parse_ts, dhaka_hour, hour_key (ts[:13]), mins_between (floor), day_diff."""
from datetime import date, datetime, timedelta


def parse_ts(s: str) -> datetime:
    """Parse an ISO-8601 +06:00 timestamp string."""
    return datetime.fromisoformat(s)


def dhaka_hour(ts: str) -> int:
    """Hour of day (0-23) in Dhaka (+06:00) from timestamp string."""
    return int(ts[11:13])


def hour_key(ts: str) -> str:
    """Dhaka date+hour bucket key YYYY-MM-DDTHH."""
    return ts[:13]


def mins_between(t_prev: str, t_now: str) -> int:
    """Whole minutes rounded down between two ISO timestamps."""
    return (parse_ts(t_now) - parse_ts(t_prev)) // timedelta(minutes=1)


def day_diff(first_seen: str, ts: str) -> int:
    """Calendar day difference in Dhaka between YYYY-MM-DD first_seen and event ts."""
    return (date.fromisoformat(ts[:10]) - date.fromisoformat(first_seen)).days
