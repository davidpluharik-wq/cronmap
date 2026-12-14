"""Turn schedules into occurrences, then look for collisions and DST damage."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from .model import Anomaly, Collision, Job, Occurrence
from .zone import ZoneError, classify_wall, load_zone

try:  # Python 3.9+
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover
    ZoneInfo = None  # type: ignore[assignment,misc]


@dataclass(frozen=True)
class Window:
    start: datetime
    end: datetime
    zone: "ZoneInfo"

    @property
    def hours(self) -> float:
        return (self.end - self.start).total_seconds() / 3600.0


def make_window(
    days: float,
    zone: "ZoneInfo",
    start: Optional[datetime] = None,
    now: Optional[datetime] = None,
) -> Window:
    """Build the reporting window, defaulting to midnight-to-midnight local."""

    if days <= 0:
        raise ValueError("--days must be greater than zero")

    if start is None:
        current = (now or datetime.now(timezone.utc)).astimezone(zone)
        calendar_day = current.date()
        start = midnight(calendar_day, zone)
    elif start.tzinfo is None:
        instants, status = classify_wall(start, zone)
        start = instants[0] if instants else start.replace(tzinfo=zone)
    else:
        start = start.astimezone(zone)

    end = start + timedelta(days=days)
    return Window(start=start, end=end, zone=zone)


def midnight(day: date, zone: "ZoneInfo") -> datetime:
    """First real instant of a local calendar day."""

    candidate = datetime.combine(day, time(0, 0))
    instants, status = classify_wall(candidate, zone)
    if instants and status != "ambiguous":
        return instants[0]
    for minutes in range(1, 181):
        shifted = candidate + timedelta(minutes=minutes)
        instants, status = classify_wall(shifted, zone)
        if instants and status != "ambiguous":
            return instants[0]
    return candidate.replace(tzinfo=zone)


def schedule_zone(schedule: object, default: "ZoneInfo") -> "ZoneInfo":
    name = getattr(schedule, "tz", None)
    if not name:
        return default
    try:
        return load_zone(name)
    except ZoneError:
        return default


def _times_for(schedule: object) -> Tuple[Tuple[int, int, int], ...]:
    if hasattr(schedule, "times"):
        result = schedule.times()  # type: ignore[attr-defined]
        if result and len(result[0]) == 2:
            return tuple((hour, minute, 0) for hour, minute in result)
        return tuple(result)
    return ()


def _day_matches(schedule: object, day: date) -> bool:
    return bool(schedule.day_matches(day))


def _dialect(schedule: object) -> str:
    return getattr(schedule, "dialect", "cron")


def dialect_repeats(schedule: object) -> bool:
    """Whether a repeated wall time fires twice under this dialect.

    Vixie cron runs every wall-clock match, so a repeated hour runs twice.
    ``systemd-analyze calendar`` returns only the first pass of a repeated
    hour, so a timer fires once. Both were checked against the real tools.
    """

    return _dialect(schedule) != "systemd"


def _dates(start: datetime, end: datetime, zone: "ZoneInfo") -> List[date]:
    first = start.astimezone(zone).date() - timedelta(days=1)
    last = end.astimezone(zone).date() + timedelta(days=1)
    count = (last - first).days + 1
    return [first + timedelta(days=offset) for offset in range(count)]


def job_occurrences(job: Job, window: Window) -> Tuple[List[Occurrence], List[Anomaly]]:
    """All occurrences of one job inside the window, plus DST anomalies.

    Model: a wall-clock time that DST removed does not run; a wall-clock time
    that DST repeated runs twice (as Vixie cron does).
    """

    occurrences: List[Occurrence] = []
    anomalies: List[Anomaly] = []
    seen_utc = set()
    seen_anomaly = set()

    for schedule in job.schedules:
        zone = schedule_zone(schedule, window.zone)
        times = _times_for(schedule)
        twice = dialect_repeats(schedule)
        dialect = _dialect(schedule)
        for day in _dates(window.start, window.end, zone):
            if not _day_matches(schedule, day):
                continue
            for hour, minute, second in times:
                naive = datetime.combine(day, time(hour, minute, second))
                instants, status = classify_wall(naive, zone)
                wall_text = naive.isoformat(sep=" ")
                source_zone = getattr(zone, "key", zone)

                if status == "gap":
                    key = (wall_text, status)
                    if key not in seen_anomaly:
                        seen_anomaly.add(key)
                        anomalies.append(
                            Anomaly(
                                job=job,
                                wall=wall_text,
                                kind="skipped",
                                detail="{} does not exist in {}".format(wall_text, source_zone),
                                dialect=dialect,
                            )
                        )
                    continue

                if status == "ambiguous":
                    if twice:
                        instants = instants[:2]
                        detail = "{} occurs twice in {}; runs twice".format(wall_text, source_zone)
                    else:
                        instants = instants[:1]
                        detail = "{} occurs twice in {}; {} runs the first pass only".format(
                            wall_text, source_zone, dialect
                        )
                    key = (wall_text, "repeated", dialect)
                    if key not in seen_anomaly:
                        seen_anomaly.add(key)
                        anomalies.append(
                            Anomaly(
                                job=job,
                                wall=wall_text,
                                kind="repeated",
                                detail=detail,
                                dialect=dialect,
                            )
                        )

                for index, instant in enumerate(instants):
                    instant_utc = instant.astimezone(timezone.utc)
                    if not (
                        window.start.astimezone(timezone.utc)
                        <= instant_utc
                        < window.end.astimezone(timezone.utc)
                    ):
                        continue
                    if instant_utc in seen_utc:
                        continue
                    seen_utc.add(instant_utc)
                    occurrences.append(
                        Occurrence(
                            job=job,
                            utc=instant_utc,
                            local=instant_utc.astimezone(window.zone),
                            repeated=(status == "ambiguous" and index == 1 and twice),
                        )
                    )

    occurrences.sort(key=lambda item: item.utc)
    return occurrences, anomalies


def collect(
    jobs: Sequence[Job], window: Window
) -> Tuple[List[Occurrence], List[Anomaly], Dict[str, List[Occurrence]]]:
    all_occurrences: List[Occurrence] = []
    all_anomalies: List[Anomaly] = []
    per_job: Dict[str, List[Occurrence]] = defaultdict(list)

    for job in jobs:
        if not job.modeled:
            continue
        occurrences, anomalies = job_occurrences(job, window)
        all_occurrences.extend(occurrences)
        all_anomalies.extend(anomalies)
        per_job[job.key] = occurrences

    all_occurrences.sort(key=lambda item: item.utc)
    return all_occurrences, all_anomalies, dict(per_job)


def _minute(value: datetime) -> datetime:
    return value.replace(second=0, microsecond=0)


def minute_counts(occurrences: Iterable[Occurrence]) -> Counter:
    counts: Counter = Counter()
    for occurrence in occurrences:
        counts[_minute(occurrence.utc)] += 1
    return counts


def find_collisions(occurrences: Sequence[Occurrence], threshold: int = 3) -> List[Collision]:
    """Group consecutive minutes that each start at least ``threshold`` jobs."""

    if threshold < 1:
        raise ValueError("threshold must be at least 1")

    by_minute: Dict[datetime, List[Occurrence]] = defaultdict(list)
    for occurrence in occurrences:
        by_minute[_minute(occurrence.utc)].append(occurrence)

    clusters: List[Collision] = []
    run: List[datetime] = []
    ordered = sorted(by_minute)

    def flush() -> None:
        if not run:
            return
        peak_minute = max(run, key=lambda moment: len(by_minute[moment]))
        names = sorted({occ.job.name for moment in run for occ in by_minute[moment]})
        clusters.append(
            Collision(
                start=run[0],
                end=run[-1],
                peak=len(by_minute[peak_minute]),
                peak_local=peak_minute,
                jobs=tuple(names),
            )
        )

    for moment in ordered:
        if len(by_minute[moment]) < threshold:
            flush()
            run = []
            continue
        if run and moment - run[-1] > timedelta(minutes=1):
            flush()
            run = []
        run.append(moment)
    flush()
    return clusters


def localize_collisions(clusters: Sequence[Collision], zone: "ZoneInfo") -> List[Collision]:
    localized = []
    for cluster in clusters:
        localized.append(
            Collision(
                start=cluster.start.astimezone(zone),
                end=cluster.end.astimezone(zone),
                peak=cluster.peak,
                peak_local=cluster.peak_local.astimezone(zone),
                jobs=cluster.jobs,
            )
        )
    return localized


def next_runs(
    schedules: Sequence[object],
    zone: "ZoneInfo",
    after: datetime,
    count: int = 5,
    horizon_days: int = 366 * 40,
) -> Tuple[List[Tuple[datetime, bool]], List[Tuple[str, str]]]:
    """Upcoming runs for an expression, plus DST notes for the searched range.

    Returns ``(runs, notes)``. ``runs`` holds local datetimes with a flag for
    the second pass of a repeated wall time (cron only). ``notes`` holds
    ``(wall_time_text, "skipped" | "repeated")`` entries seen while searching.
    """

    runs: List[Tuple[datetime, bool]] = []
    notes: List[Tuple[str, str]] = []
    seen = set()
    noted = set()

    start_day = after.astimezone(zone).date()
    if schedules:
        start_day = after.astimezone(schedule_zone(schedules[0], zone)).date()

    for offset in range(horizon_days + 1):
        day = start_day + timedelta(days=offset)
        for schedule in schedules:
            search_zone = schedule_zone(schedule, zone)
            twice = dialect_repeats(schedule)
            if not _day_matches(schedule, day):
                continue
            for hour, minute, second in _times_for(schedule):
                naive = datetime.combine(day, time(hour, minute, second))
                wall_text = naive.isoformat(sep=" ")
                instants, status = classify_wall(naive, search_zone)

                if status == "gap":
                    if wall_text not in noted:
                        noted.add(wall_text)
                        notes.append((wall_text, "skipped"))
                    continue
                if status == "ambiguous":
                    if wall_text not in noted:
                        noted.add(wall_text)
                        notes.append((wall_text, "repeated"))
                    if not twice:
                        instants = instants[:1]

                for index, instant in enumerate(instants):
                    instant_utc = instant.astimezone(timezone.utc)
                    if instant_utc <= after.astimezone(timezone.utc):
                        continue
                    if instant_utc in seen:
                        continue
                    seen.add(instant_utc)
                    runs.append(
                        (
                            instant.astimezone(zone),
                            status == "ambiguous" and index == 1 and twice,
                        )
                    )
        runs.sort(key=lambda item: item[0])
        if len(runs) >= count:
            break

    return runs[:count], notes


__all__ = [
    "Window",
    "collect",
    "find_collisions",
    "job_occurrences",
    "localize_collisions",
    "make_window",
    "midnight",
    "minute_counts",
    "next_runs",
]
