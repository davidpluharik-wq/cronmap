"""systemd ``OnCalendar=`` expressions (the documented subset cronmap models)."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, FrozenSet, List, Optional, Set, Tuple

from .model import ScheduleError

WEEKDAYS: Dict[str, int] = {
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
}

KEYWORDS: Dict[str, str] = {
    "minutely": "*-*-* *:*:00",
    "hourly": "*-*-* *:00:00",
    "daily": "*-*-* 00:00:00",
    "monthly": "*-*-01 00:00:00",
    "weekly": "Mon *-*-* 00:00:00",
    "yearly": "*-01-01 00:00:00",
    "annually": "*-01-01 00:00:00",
    "quarterly": "*-01,04,07,10-01 00:00:00",
    "semiannually": "*-01,07-01 00:00:00",
}

_MAX_TIMES_PER_DAY = 1440


@dataclass(frozen=True)
class SystemdCalendar:
    """A calendar event, expanded into value sets.

    ``years`` and ``weekdays`` are ``None`` when unrestricted.
    """

    raw: str
    normalized: str
    months: FrozenSet[int]
    days: FrozenSet[int]
    hours: FrozenSet[int]
    minutes: FrozenSet[int]
    seconds: FrozenSet[int]
    years: Optional[FrozenSet[int]] = None
    weekdays: Optional[FrozenSet[int]] = None
    tz: Optional[str] = None
    dialect: str = "systemd"

    def day_matches(self, day: date) -> bool:
        if self.years is not None and day.year not in self.years:
            return False
        if day.month not in self.months:
            return False
        if day.day not in self.days:
            return False
        if self.weekdays is not None and day.weekday() not in self.weekdays:
            return False
        return True

    def times(self) -> Tuple[Tuple[int, int, int], ...]:
        return tuple(
            (hour, minute, second)
            for hour in sorted(self.hours)
            for minute in sorted(self.minutes)
            for second in sorted(self.seconds)
        )

    def matches(self, naive: datetime) -> bool:
        """Whether a naive datetime falls on this calendar event."""
        if self.years is not None and naive.year not in self.years:
            return False
        if naive.month not in self.months:
            return False
        if naive.day not in self.days:
            return False
        if self.weekdays is not None and naive.weekday() not in self.weekdays:
            return False
        return (
            naive.hour in self.hours
            and naive.minute in self.minutes
            and naive.second in self.seconds
        )


def _expand_component(text: str, low: int, high: int, label: str) -> FrozenSet[int]:
    """Expand ``*``, lists, ``..`` ranges and ``/`` repetitions for one component."""

    token = text.strip()
    if not token:
        raise ScheduleError("{}: empty component".format(label))
    if "~" in token:
        raise ScheduleError("{}: the '~' (last day) form is not modeled by cronmap".format(label))

    values: Set[int] = set()
    for item in token.split(","):
        item = item.strip()
        if not item:
            raise ScheduleError("{}: empty list element in {!r}".format(label, text))

        step: Optional[int] = None
        if "/" in item:
            item, step_text = item.split("/", 1)
            if not step_text.isdigit():
                raise ScheduleError("{}: bad repetition {!r}".format(label, step_text))
            step = int(step_text)
            if step <= 0:
                raise ScheduleError("{}: repetition must be positive".format(label))
            if not item.strip() or item.strip() == "*":
                raise ScheduleError(
                    "{}: repetition needs a start value; systemd rejects '*' with '/{}'".format(
                        label, step
                    )
                )

        if item == "*":
            start, end = low, high
        elif ".." in item:
            start_text, end_text = item.split("..", 1)
            start = _number(start_text, label)
            end = _number(end_text, label)
            if start > end:
                raise ScheduleError("{}: range {!r} is inverted".format(label, item))
        else:
            start = _number(item, label)
            end = high if step is not None else start

        if start < low or end > high:
            raise ScheduleError("{}: {!r} is outside {}-{}".format(label, item, low, high))
        values.update(range(start, end + 1, step or 1))
    return frozenset(values)


def _number(text: str, label: str) -> int:
    token = text.strip()
    if not token.isdigit():
        raise ScheduleError("{}: {!r} is not a number".format(label, token))
    return int(token)


def _expand_weekdays(text: str) -> FrozenSet[int]:
    token = text.strip()
    if not token:
        raise ScheduleError("weekday: empty value")
    values: Set[int] = set()
    for item in token.split(","):
        item = item.strip()
        if not item:
            raise ScheduleError("weekday: empty list element")
        if ".." in item:
            start_text, end_text = item.split("..", 1)
            start = _weekday(start_text)
            end = _weekday(end_text)
            if start > end:
                raise ScheduleError(
                    "weekday: range {!r} is inverted; systemd requires ascending "
                    "weekday ranges".format(item)
                )
            values.update(range(start, end + 1))
        else:
            values.add(_weekday(item))
    return frozenset(values)


def _weekday(text: str) -> int:
    token = text.strip().lower()
    if token not in WEEKDAYS:
        raise ScheduleError("weekday: unknown name {!r}".format(text))
    return WEEKDAYS[token]


def _looks_like_timezone(token: str) -> bool:
    if token == "UTC":
        return True
    return bool(re.match(r"^[A-Za-z][A-Za-z0-9_+-]*(/[A-Za-z0-9_+-]+)+$", token))


def _classify(token: str) -> str:
    if ":" in token:
        return "time"
    if "-" in token:
        return "date"
    if re.match(r"^[A-Za-z.,]+$", token):
        return "weekday"
    raise ScheduleError("cannot tell what {!r} means".format(token))


def _parse_time(text: str) -> Tuple[FrozenSet[int], FrozenSet[int], FrozenSet[int]]:
    parts = text.split(":")
    if len(parts) == 2:
        parts.append("0")
    if len(parts) != 3:
        raise ScheduleError("time {!r} must be HH:MM or HH:MM:SS".format(text))
    if any("." in part for part in parts):
        raise ScheduleError("time {!r}: fractional seconds are not modeled".format(text))
    hours = _expand_component(parts[0], 0, 23, "hour")
    minutes = _expand_component(parts[1], 0, 59, "minute")
    seconds = _expand_component(parts[2], 0, 59, "second")
    return hours, minutes, seconds


def _parse_date(
    text: str,
) -> Tuple[Optional[FrozenSet[int]], FrozenSet[int], FrozenSet[int]]:
    parts = text.split("-")
    if len(parts) == 2:
        years: Optional[FrozenSet[int]] = None
        month_text, day_text = parts
    elif len(parts) == 3:
        year_text, month_text, day_text = parts
        years = None if year_text == "*" else _expand_component(year_text, 1970, 2199, "year")
    else:
        raise ScheduleError("date {!r} must be MM-DD or YYYY-MM-DD".format(text))

    months = _expand_component(month_text, 1, 12, "month")
    days = _expand_component(day_text, 1, 31, "day")
    return years, months, days


def parse(expression: str) -> SystemdCalendar:
    """Parse one ``OnCalendar=`` value.

    Anything outside the documented subset raises :class:`ScheduleError`
    instead of being guessed at.
    """

    raw = " ".join(expression.split())
    if not raw:
        raise ScheduleError("empty calendar expression")

    tokens = raw.split(" ")
    tz: Optional[str] = None
    if len(tokens) >= 2 and _looks_like_timezone(tokens[-1]):
        tz = tokens.pop()

    if len(tokens) == 1 and tokens[0].lower() in KEYWORDS:
        canonical = KEYWORDS[tokens[0].lower()]
        if tz:
            canonical = "{} {}".format(canonical, tz)
        return parse(canonical)

    roles: List[str] = []
    for token in tokens:
        if token.lower() in KEYWORDS:
            raise ScheduleError("keyword {!r} cannot be combined with other fields".format(token))
        role = _classify(token)
        if role in roles:
            raise ScheduleError("{} given twice in {!r}".format(role, raw))
        roles.append(role)

    expected_order = ["weekday", "date", "time"]
    indexes = [expected_order.index(role) for role in roles]
    if indexes != sorted(indexes):
        raise ScheduleError("fields out of order in {!r}; expected weekday, date, time".format(raw))

    years: Optional[FrozenSet[int]] = None
    months = frozenset(range(1, 13))
    days = frozenset(range(1, 32))
    weekdays: Optional[FrozenSet[int]] = None
    hours = frozenset([0])
    minutes = frozenset([0])
    seconds = frozenset([0])

    for token, role in zip(tokens, roles):
        if role == "weekday":
            weekdays = _expand_weekdays(token)
        elif role == "date":
            years, months, days = _parse_date(token)
        else:
            hours, minutes, seconds = _parse_time(token)

    if len(seconds) > 1:
        raise ScheduleError(
            "{} fires more than once per minute; occurrences are modeled per minute".format(raw)
        )

    normalized = _normalize(weekdays, years, months, days, hours, minutes, seconds)
    if tz:
        normalized = "{} {}".format(normalized, tz)

    return SystemdCalendar(
        raw=expression.strip(),
        normalized=normalized,
        months=months,
        days=days,
        hours=hours,
        minutes=minutes,
        seconds=seconds,
        years=years,
        weekdays=weekdays,
        tz=tz,
    )


def _format_set(values: FrozenSet[int], width: int, wildcard_low: int, wildcard_high: int) -> str:
    if values == frozenset(range(wildcard_low, wildcard_high + 1)):
        return "*"
    ordered = sorted(values)
    if len(ordered) > 1 and ordered == list(range(ordered[0], ordered[-1] + 1)):
        return "{:0{w}d}..{:0{w}d}".format(ordered[0], ordered[-1], w=width)
    return ",".join("{:0{w}d}".format(value, w=width) for value in ordered)


def _normalize(
    weekdays: Optional[FrozenSet[int]],
    years: Optional[FrozenSet[int]],
    months: FrozenSet[int],
    days: FrozenSet[int],
    hours: FrozenSet[int],
    minutes: FrozenSet[int],
    seconds: FrozenSet[int],
) -> str:
    names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
    prefix = ""
    if weekdays is not None:
        prefix = ",".join(names[value] for value in sorted(weekdays)) + " "

    year_text = "*" if years is None else _format_set(years, 4, 1970, 2199)
    date_text = "{}-{}-{}".format(
        year_text,
        _format_set(months, 2, 1, 12),
        _format_set(days, 2, 1, 31),
    )
    time_text = "{}:{}:{}".format(
        _format_set(hours, 2, 0, 23),
        _format_set(minutes, 2, 0, 59),
        _format_set(seconds, 2, 0, 59),
    )
    return "{}{} {}".format(prefix, date_text, time_text)


__all__ = ["KEYWORDS", "SystemdCalendar", "parse"]
