"""Five-field cron expressions, parsed the way Vixie cron reads them."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Dict, FrozenSet, Optional, Set, Tuple

from .model import ScheduleError

MONTH_NAMES: Dict[str, int] = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}
WEEKDAY_NAMES: Dict[str, int] = {
    "sun": 0,
    "mon": 1,
    "tue": 2,
    "wed": 3,
    "thu": 4,
    "fri": 5,
    "sat": 6,
}

MACROS: Dict[str, str] = {
    "@yearly": "0 0 1 1 *",
    "@annually": "0 0 1 1 *",
    "@monthly": "0 0 1 * *",
    "@weekly": "0 0 * * 0",
    "@daily": "0 0 * * *",
    "@midnight": "0 0 * * *",
    "@hourly": "0 * * * *",
}

_SAFE_INT = re.compile(r"^[0-9]+$")


@dataclass(frozen=True)
class CronExpr:
    """A parsed five-field expression plus the timezone it runs in."""

    raw: str
    minutes: Tuple[int, ...]
    hours: Tuple[int, ...]
    days: FrozenSet[int]
    months: FrozenSet[int]
    weekdays: FrozenSet[int]
    dom_restricted: bool
    dow_restricted: bool
    tz: Optional[str] = None
    canonical: str = ""
    dialect: str = "cron"

    def day_matches(self, day: date) -> bool:
        """Cron's day rule: both restricted means OR, otherwise the other field decides."""

        if day.month not in self.months:
            return False
        dom_ok = day.day in self.days
        dow_ok = ((day.weekday() + 1) % 7) in self.weekdays
        if not self.dom_restricted and not self.dow_restricted:
            return True
        if not self.dom_restricted:
            return dow_ok
        if not self.dow_restricted:
            return dom_ok
        return dom_ok or dow_ok

    def times(self) -> Tuple[Tuple[int, int], ...]:
        return tuple((hour, minute) for hour in self.hours for minute in self.minutes)

    @property
    def normalized(self) -> str:
        return self.canonical or self.raw


def _int(text: str, label: str) -> int:
    if not _SAFE_INT.match(text):
        raise ScheduleError("{}: {!r} is not a number".format(label, text))
    return int(text)


def _value(text: str, label: str, names: Optional[Dict[str, int]], upper: int) -> int:
    low = text.strip().lower()
    if names and low in names:
        return names[low]
    return _int(low, label)


def _expand(
    text: str,
    low: int,
    high: int,
    label: str,
    names: Optional[Dict[str, int]] = None,
    sunday_alias: bool = False,
) -> FrozenSet[int]:
    """Expand one cron field: ``*``, lists, ranges, steps and names."""

    field_text = text.strip()
    if not field_text:
        raise ScheduleError("{}: empty field".format(label))
    span_high = 7 if sunday_alias else high
    values: Set[int] = set()

    for item in field_text.split(","):
        item = item.strip()
        if not item:
            raise ScheduleError("{}: empty list element in {!r}".format(label, text))

        step: Optional[int] = None
        if "/" in item:
            item, step_text = item.split("/", 1)
            if "/" in step_text:
                raise ScheduleError("{}: {!r} has more than one step".format(label, text))
            step = _int(step_text.strip(), label)
            if step <= 0:
                raise ScheduleError("{}: step must be positive".format(label))

        if item == "*":
            start, end = low, span_high
        elif "-" in item:
            start_text, end_text = item.split("-", 1)
            start = _value(start_text, label, names, span_high)
            end = _value(end_text, label, names, span_high)
            if start > end:
                raise ScheduleError(
                    "{}: range {!r} is inverted; cron ranges must ascend".format(label, item)
                )
        else:
            start = _value(item, label, names, span_high)
            end = span_high if step is not None else start

        if start < low or end > span_high:
            raise ScheduleError("{}: {!r} is outside {}-{}".format(label, item, low, span_high))

        values.update(range(start, end + 1, step or 1))

    if sunday_alias and 7 in values:
        values.discard(7)
        values.add(0)
    return frozenset(values)


def parse(expression: str, tz: Optional[str] = None) -> CronExpr:
    """Parse a five-field cron expression or a supported ``@macro``."""

    text = " ".join(expression.split())
    if not text:
        raise ScheduleError("empty cron expression")

    if text.startswith("@"):
        macro = text.lower()
        if macro == "@reboot":
            raise ScheduleError("@reboot has no wall-clock schedule; it runs at daemon start")
        if macro not in MACROS:
            raise ScheduleError("unknown cron special string {!r}".format(text))
        text = MACROS[macro]

    parts = text.split(" ")
    if len(parts) != 5:
        raise ScheduleError(
            "expected 5 time fields, found {} in {!r}".format(len(parts), expression)
        )

    minute_text, hour_text, dom_text, month_text, dow_text = parts
    minutes = _expand(minute_text, 0, 59, "minute")
    hours = _expand(hour_text, 0, 23, "hour")
    days = _expand(dom_text, 1, 31, "day of month")
    months = _expand(month_text, 1, 12, "month", MONTH_NAMES)
    weekdays = _expand(dow_text, 0, 6, "day of week", WEEKDAY_NAMES, sunday_alias=True)

    return CronExpr(
        raw=expression.strip(),
        minutes=tuple(sorted(minutes)),
        hours=tuple(sorted(hours)),
        days=days,
        months=months,
        weekdays=weekdays,
        dom_restricted=dom_text != "*",
        dow_restricted=dow_text != "*",
        tz=tz,
        canonical=text,
    )


__all__ = ["CronExpr", "MACROS", "parse"]
