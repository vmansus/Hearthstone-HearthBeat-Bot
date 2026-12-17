"""Daily local-time windows, including ranges crossing midnight."""

from dataclasses import dataclass
from datetime import date, datetime, timedelta
import re


_CLOCK = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d$")


def parse_clock(value):
    if not isinstance(value, str) or not _CLOCK.fullmatch(value):
        raise ValueError("时间必须使用 24 小时制 HH:MM")
    hour, minute = map(int, value.split(":"))
    return hour * 60 + minute


@dataclass(frozen=True)
class DailyWindow:
    start: str
    end: str

    def __post_init__(self):
        parse_clock(self.start)
        parse_clock(self.end)

    def active_key(self, now: datetime) -> date | None:
        start, end = parse_clock(self.start), parse_clock(self.end)
        if start == end:
            # A constant key keeps all-day testing running across midnight.
            return date.min
        minute = now.hour * 60 + now.minute
        if start < end:
            return now.date() if start <= minute < end else None
        if minute >= start:
            return now.date()
        if minute < end:
            return now.date() - timedelta(days=1)
        return None
