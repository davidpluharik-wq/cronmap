"""Timezone helpers.

cronmap works with wall-clock schedules (what the file says) and instants
(what actually happens). DST makes those two disagree twice a year: a
wall time can be missing (spring forward) or occur twice (fall back).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import List, Optional, Tuple
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


class ZoneError(ValueError):
    """Raised when a timezone name cannot be resolved."""


def load_zone(name: Optional[str], fallback: str = "UTC") -> ZoneInfo:
    """Resolve a timezone name, falling back to ``fallback`` when name is None."""

    target = name or fallback
    try:
        return ZoneInfo(target)
    except (ZoneInfoNotFoundError, ValueError):
        raise ZoneError(
            "unknown timezone {!r}; use an IANA name such as Europe/Prague".format(target)
        ) from None


def classify_wall(naive: datetime, zone: ZoneInfo) -> Tuple[List[datetime], str]:
    """Map a naive wall-clock time onto real instants in ``zone``.

    Returns ``(instants, status)`` where status is one of:

    * ``"exists"``    - exactly one instant
    * ``"ambiguous"`` - two instants (fold 0 then fold 1), i.e. fall-back
    * ``"gap"``       - no instant, the clock skipped this wall time
    """

    first = naive.replace(tzinfo=zone, fold=0)
    second = naive.replace(tzinfo=zone, fold=1)

    def is_real(candidate: datetime) -> bool:
        round_trip = candidate.astimezone(timezone.utc).astimezone(zone)
        return round_trip.replace(tzinfo=None) == naive

    first_real = is_real(first)
    second_real = is_real(second)

    if first_real and second_real and first.utcoffset() != second.utcoffset():
        return [first, second], "ambiguous"
    if first_real:
        return [first], "exists"
    if second_real:
        return [second], "exists"
    return [], "gap"


def utc_now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)
