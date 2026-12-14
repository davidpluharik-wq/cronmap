"""Command line interface."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

from . import __version__, cron
from . import calendar as systemd_calendar
from .analyze import (
    Window,
    collect,
    find_collisions,
    localize_collisions,
    make_window,
    minute_counts,
    next_runs,
)
from .discover import discover
from .model import Anomaly, Collision, Occurrence, ScanResult, ScheduleError
from .render import (
    Palette,
    collisions_report,
    explain_report,
    scan_report,
    timeline_report,
)
from .zone import ZoneError, load_zone, utc_now

WEEKDAY_LABELS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]
MONTH_LABELS = [
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
]


class UsageError(ValueError):
    pass


def _short(values: Sequence[int], limit: int = 5) -> str:
    shown = [str(value) for value in values[:limit]]
    if len(values) > limit:
        shown.append("...")
    return ",".join(shown)


def describe_cron(expr: cron.CronExpr) -> str:
    """A short factual summary, not a natural-language guess."""

    minutes = list(expr.minutes)
    hours = list(expr.hours)
    parts: List[str] = []

    if len(hours) == 24 and len(minutes) == 60:
        parts.append("every minute")
    elif len(hours) == 1 and len(minutes) == 1:
        parts.append("at {:02d}:{:02d}".format(hours[0], minutes[0]))
    elif len(hours) == 1:
        parts.append("at minute {} of hour {:02d}".format(_short(minutes, 8), hours[0]))
    elif len(minutes) == 1:
        parts.append("at minute {} of hours {}".format(minutes[0], _short(hours, 8)))
    else:
        parts.append("at {} minute(s) x {} hour(s)".format(len(minutes), len(hours)))

    days = sorted(expr.days)
    weekdays = sorted(expr.weekdays)
    if expr.dom_restricted and expr.dow_restricted:
        parts.append(
            "on day-of-month {} or weekday {} (cron OR rule)".format(
                _short(days, 8),
                ",".join(WEEKDAY_LABELS[value] for value in weekdays),
            )
        )
    elif expr.dom_restricted:
        parts.append("on day-of-month {}".format(_short(days, 8)))
    elif expr.dow_restricted:
        parts.append("on {}".format(",".join(WEEKDAY_LABELS[value] for value in weekdays)))

    months = sorted(expr.months)
    if len(months) < 12:
        parts.append("in {}".format(",".join(MONTH_LABELS[value - 1] for value in months)))

    return "Runs " + ", ".join(parts)


def _parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--root", default="/", help="filesystem root to audit (default: /)")
    common.add_argument(
        "--timezone",
        default=None,
        help="IANA timezone for display and DST rules (default: system local)",
    )
    common.add_argument(
        "--start",
        default=None,
        help="window start, ISO date or date-time; default is local midnight today",
    )
    common.add_argument(
        "--days", type=float, default=1.0, help="window length in days (default: 1)"
    )
    common.add_argument(
        "--threshold",
        type=int,
        default=3,
        help="starts in one minute that count as a collision (default: 3)",
    )
    common.add_argument("--json", action="store_true", help="machine-readable output")
    common.add_argument("--no-color", action="store_true", help="disable ANSI color")
    common.add_argument(
        "--fail-on",
        choices=["none", "collisions", "dst", "warnings"],
        default="none",
        help="exit 1 when the named condition is present (default: none)",
    )
    common.add_argument("--version", action="version", version="cronmap " + __version__)

    parser = argparse.ArgumentParser(
        prog="cronmap",
        description="Audit cron and systemd timer schedules for a host or image root.",
        epilog=(
            "Examples:\n"
            "  cronmap --root /path/to/image --days 2\n"
            "  cronmap timeline --days 1\n"
            "  cronmap collisions --threshold 4\n"
            "  cronmap explain '30 2 * * *'\n"
            "Docs: https://github.com/davidpluharik-wq/cronmap"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version="cronmap " + __version__)

    subparsers = parser.add_subparsers(dest="command", metavar="COMMAND")

    scan = subparsers.add_parser(
        "scan", parents=[common], help="summarize every schedule (default)"
    )
    scan.add_argument("--busiest", type=int, default=5, help="how many peak minutes to list")

    timeline = subparsers.add_parser(
        "timeline", parents=[common], help="draw a 5-minute density grid"
    )
    timeline.set_defaults(command="timeline")

    collisions = subparsers.add_parser(
        "collisions", parents=[common], help="list minutes that start too many jobs"
    )
    collisions.set_defaults(command="collisions")

    explain = subparsers.add_parser(
        "explain", parents=[common], help="explain an expression and its next runs"
    )
    explain.add_argument("expression", help="cron expression or OnCalendar value")
    explain.add_argument(
        "--format",
        choices=["auto", "cron", "systemd"],
        default="auto",
        help="expression dialect (default: auto)",
    )
    explain.add_argument("--next", type=int, default=5, help="how many upcoming runs to show")
    explain.add_argument("--at", default=None, help="anchor instant for the search (default: now)")

    return parser


def _parse_instant(text: Optional[str]) -> Optional[datetime]:
    if text is None:
        return None
    value = text.strip()
    if value.endswith("Z"):
        value = value[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise UsageError(
            "--start must be an ISO date or date-time, got {!r}".format(text)
        ) from None
    return parsed


def _dst_payload(anomalies: Sequence[Anomaly]) -> List[dict]:
    grouped: Dict[Tuple[str, str, str], List[str]] = {}
    for anomaly in anomalies:
        grouped.setdefault((anomaly.job.name, anomaly.kind, anomaly.dialect), []).append(
            anomaly.wall
        )
    payload = []
    for (name, kind, dialect), walls in sorted(grouped.items(), key=lambda item: item[1][0]):
        walls.sort()
        payload.append(
            {
                "job": name,
                "kind": kind,
                "dialect": dialect,
                "behavior": "skipped"
                if kind == "skipped"
                else ("first pass only" if dialect == "systemd" else "runs twice"),
                "first_wall": walls[0],
                "last_wall": walls[-1],
                "count": len(walls),
            }
        )
    return payload


def _json_payload_scan(
    scan: ScanResult,
    window: Window,
    per_job: Dict[str, List[Occurrence]],
    anomalies: Sequence[Anomaly],
    clusters: Sequence[Collision],
    counts: Counter,
    threshold: int,
    busiest: int,
) -> dict:
    jobs = []
    for job in scan.jobs:
        occurrences = per_job.get(job.key, [])
        jobs.append(
            {
                "name": job.name,
                "schedule": job.schedule_text,
                "source": job.source,
                "line": job.line,
                "user": job.user,
                "kind": job.kind,
                "modeled": job.modeled,
                "next_run": occurrences[0].local.isoformat() if occurrences else None,
                "runs": len(occurrences) if job.modeled else None,
                "note": job.note,
            }
        )

    by_minute: Dict[datetime, List[str]] = {}
    for occurrence in scan_all(per_job):
        minute = occurrence.utc.replace(second=0, microsecond=0)
        by_minute.setdefault(minute, []).append(occurrence.job.name)

    peak_minutes = []
    for minute, _count in counts.most_common(busiest):
        names = sorted(set(by_minute.get(minute, [])))
        peak_minutes.append(
            {
                "at": minute.astimezone(window.zone).isoformat(),
                "count": len(names),
                "jobs": names,
            }
        )

    return {
        "tool": "cronmap",
        "version": __version__,
        "command": "scan",
        "root": scan.root,
        "timezone": getattr(window.zone, "key", str(window.zone)),
        "window": {
            "start": window.start.isoformat(),
            "end": window.end.isoformat(),
            "hours": round(window.hours, 3),
        },
        "threshold": threshold,
        "jobs": jobs,
        "peak_minutes": peak_minutes,
        "collisions": [
            {
                "start": cluster.start.astimezone(window.zone).isoformat(),
                "end": cluster.end.astimezone(window.zone).isoformat(),
                "peak": cluster.peak,
                "jobs": list(cluster.jobs),
            }
            for cluster in clusters
        ],
        "dst": _dst_payload(anomalies),
        "notes": list(scan.notes),
    }


def scan_all(per_job: Dict[str, List[Occurrence]]) -> List[Occurrence]:
    combined: List[Occurrence] = []
    for occurrences in per_job.values():
        combined.extend(occurrences)
    return combined


def _load_context(
    args: argparse.Namespace,
) -> Tuple[
    ScanResult,
    Window,
    List[Occurrence],
    Dict[str, List[Occurrence]],
    List[Anomaly],
    List[Collision],
    Counter,
]:
    zone = load_zone(args.timezone)
    if args.days <= 0:
        raise UsageError("--days must be greater than zero")
    if args.threshold < 1:
        raise UsageError("--threshold must be at least 1")

    root = Path(args.root)
    if not root.exists():
        raise UsageError("root does not exist: {}".format(root))
    if not root.is_dir():
        raise UsageError("root is not a directory: {}".format(root))

    scan = discover(args.root)
    window = make_window(args.days, zone, start=_parse_instant(args.start))
    occurrences, anomalies, per_job = collect(scan.jobs, window)
    counts = minute_counts(occurrences)
    clusters = localize_collisions(find_collisions(occurrences, args.threshold), zone)
    return scan, window, occurrences, per_job, anomalies, clusters, counts


def _exit_for(
    fail_on: str,
    clusters: Sequence[Collision],
    anomalies: Sequence[Anomaly],
    scan: ScanResult,
) -> int:
    if fail_on == "collisions" and clusters:
        return 1
    if fail_on == "dst" and anomalies:
        return 1
    if fail_on == "warnings" and (scan.notes or any(not job.modeled for job in scan.jobs)):
        return 1
    return 0


def _run_scan(args: argparse.Namespace, palette: Palette) -> int:
    scan, window, _occurrences, per_job, anomalies, clusters, counts = _load_context(args)

    if args.json:
        payload = _json_payload_scan(
            scan, window, per_job, anomalies, clusters, counts, args.threshold, args.busiest
        )
        print(json.dumps(payload, indent=2))
    else:
        if not scan.jobs:
            print(
                "cronmap: no cron tables or systemd timers found under {}".format(scan.root),
                file=sys.stderr,
            )
            print(
                "cronmap: pass --root pointing at a host root or a staged image",
                file=sys.stderr,
            )
            return 0
        print(
            scan_report(
                scan,
                window,
                per_job,
                anomalies,
                clusters,
                counts,
                palette,
                args.threshold,
                busiest=args.busiest,
            ),
            end="",
        )
    return _exit_for(args.fail_on, clusters, anomalies, scan)


def _run_timeline(args: argparse.Namespace, palette: Palette) -> int:
    _scan, window, occurrences, _per_job, anomalies, clusters, _counts = _load_context(args)

    if args.json:
        buckets: Dict[str, int] = {}
        for occurrence in occurrences:
            local = occurrence.local
            key = local.replace(minute=(local.minute // 5) * 5, second=0, microsecond=0).isoformat()
            buckets[key] = buckets.get(key, 0) + 1
        payload = {
            "tool": "cronmap",
            "version": __version__,
            "command": "timeline",
            "timezone": getattr(window.zone, "key", str(window.zone)),
            "window": {
                "start": window.start.isoformat(),
                "end": window.end.isoformat(),
                "hours": round(window.hours, 3),
            },
            "bucket_minutes": 5,
            "buckets": [{"at": key, "count": buckets[key]} for key in sorted(buckets)],
            "collisions": [
                {
                    "start": cluster.start.astimezone(window.zone).isoformat(),
                    "peak": cluster.peak,
                }
                for cluster in clusters
            ],
            "dst": _dst_payload(anomalies),
        }
        print(json.dumps(payload, indent=2))
    else:
        print(timeline_report(window, occurrences, palette, args.threshold), end="")
    return _exit_for(args.fail_on, clusters, anomalies, ScanResult(root=""))


def _run_collisions(args: argparse.Namespace, palette: Palette) -> int:
    scan, window, _occurrences, _per_job, anomalies, clusters, _counts = _load_context(args)

    if args.json:
        payload = {
            "tool": "cronmap",
            "version": __version__,
            "command": "collisions",
            "timezone": getattr(window.zone, "key", str(window.zone)),
            "threshold": args.threshold,
            "collisions": [
                {
                    "start": cluster.start.astimezone(window.zone).isoformat(),
                    "end": cluster.end.astimezone(window.zone).isoformat(),
                    "peak": cluster.peak,
                    "jobs": list(cluster.jobs),
                }
                for cluster in clusters
            ],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(collisions_report(clusters, window, palette, args.threshold), end="")
    return _exit_for(args.fail_on, clusters, anomalies, scan)


def _run_explain(args: argparse.Namespace, palette: Palette) -> int:
    zone = load_zone(args.timezone)
    if args.next < 1:
        raise UsageError("--next must be at least 1")

    expression = args.expression
    schedules: Sequence[object] = ()
    normalized = expression
    dialect = args.format
    description = ""

    if dialect in ("auto", "cron"):
        try:
            expr = cron.parse(expression)
            schedules = (expr,)
            normalized = expr.normalized
            dialect = "cron"
            description = describe_cron(expr)
        except ScheduleError as error:
            if dialect == "cron":
                raise UsageError(str(error)) from None

    if not schedules and dialect in ("auto", "systemd"):
        try:
            cal = systemd_calendar.parse(expression)
            schedules = (cal,)
            normalized = cal.normalized
            dialect = "systemd"
            description = "systemd calendar event {}".format(cal.normalized)
        except ScheduleError as error:
            if dialect == "systemd":
                raise UsageError(str(error)) from None

    if not schedules:
        raise UsageError("could not parse {!r} as cron or OnCalendar".format(expression))

    anchor = _parse_instant(args.at) or utc_now()
    if anchor.tzinfo is None:
        anchor = anchor.replace(tzinfo=zone)
    anchor = anchor.astimezone(timezone.utc)

    runs, notes = next_runs(schedules, zone, anchor, count=args.next)
    zone_name = getattr(zone, "key", str(zone))

    if args.json:
        payload = {
            "tool": "cronmap",
            "version": __version__,
            "command": "explain",
            "expression": expression,
            "format": dialect,
            "normalized": normalized,
            "description": description,
            "timezone": zone_name,
            "next": [
                {
                    "at": local.isoformat(),
                    "offset": local.strftime("%z"),
                    "repeated": repeated,
                }
                for local, repeated in runs
            ],
            "dst": [{"wall": wall, "kind": kind} for wall, kind in notes],
        }
        print(json.dumps(payload, indent=2))
    else:
        print(
            explain_report(
                expression,
                normalized,
                description,
                zone_name,
                runs,
                notes,
                palette,
                dialect=dialect,
            ),
            end="",
        )
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    raw = list(sys.argv[1:] if argv is None else argv)
    if not raw:
        raw = ["scan"]
    elif raw[0] not in ("-h", "--help", "--version") and raw[0].startswith("-"):
        raw.insert(0, "scan")

    parser = _parser()
    args = parser.parse_args(raw)
    if not getattr(args, "command", None):
        args = parser.parse_args(["scan"] + raw)

    palette = Palette(
        enabled=not getattr(args, "no_color", False)
        and sys.stdout.isatty()
        and not getattr(args, "json", False)
    )

    try:
        if args.command == "explain":
            return _run_explain(args, palette)
        if args.command == "timeline":
            return _run_timeline(args, palette)
        if args.command == "collisions":
            return _run_collisions(args, palette)
        return _run_scan(args, palette)
    except (UsageError, ZoneError) as error:
        print("cronmap: {}".format(error), file=sys.stderr)
        return 2
    except BrokenPipeError:
        return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
