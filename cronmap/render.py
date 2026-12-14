"""Terminal output. ASCII only, no decoration that does not carry meaning."""

from __future__ import annotations

import shutil
import sys
from collections import Counter
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Sequence, Tuple

from . import __version__
from .analyze import Window
from .model import Anomaly, Collision, Occurrence, ScanResult

ANSI = {
    "reset": "\x1b[0m",
    "bold": "\x1b[1m",
    "dim": "\x1b[2m",
    "red": "\x1b[31m",
    "green": "\x1b[32m",
    "yellow": "\x1b[33m",
    "blue": "\x1b[34m",
    "cyan": "\x1b[36m",
}


class Palette:
    def __init__(self, enabled: bool) -> None:
        self.enabled = enabled

    def paint(self, text: str, *styles: str) -> str:
        if not self.enabled or not styles:
            return text
        prefix = "".join(ANSI[style] for style in styles)
        return "{}{}{}".format(prefix, text, ANSI["reset"])


def terminal_width(default: int = 100) -> int:
    return shutil.get_terminal_size((default, 24)).columns


def _clip(text: str, width: int, keep_tail: bool = True) -> str:
    if width <= 1 or len(text) <= width:
        return text
    if width <= 3:
        return text[:width]
    if keep_tail:
        return "..." + text[-(width - 3) :]
    return text[: width - 3] + "..."


def render_table(
    headers: Sequence[str],
    rows: Sequence[Sequence[str]],
    max_width: Optional[int] = None,
    align_right: Sequence[int] = (),
    head_clip: Sequence[int] = (),
) -> str:
    if not rows:
        return "  (none)\n"

    widths = [len(header) for header in headers]
    for row in rows:
        for index, cell in enumerate(row):
            widths[index] = max(widths[index], len(cell))

    if max_width is not None:
        while sum(widths) + 2 * (len(widths) - 1) > max_width:
            widest = max(range(len(widths)), key=lambda index: widths[index])
            if widths[widest] <= 8:
                break
            widths[widest] -= 1

    def line(cells: Sequence[str]) -> str:
        padded = []
        for index, cell in enumerate(cells):
            text = _clip(cell, widths[index], keep_tail=index not in head_clip)
            if index in align_right:
                padded.append(text.rjust(widths[index]))
            else:
                padded.append(text.ljust(widths[index]))
        return "  ".join(padded).rstrip()

    output = [line(headers), "  ".join("-" * width for width in widths)]
    for row in rows:
        output.append(line(row))
    return "\n".join(output) + "\n"


def _short_source(source: str, root: str) -> str:
    if root and root != "/" and source.startswith(root.rstrip("/") + "/"):
        return "." + source[len(root.rstrip("/")) :]
    return source


def _dst_word(kind: str, dialect: str) -> str:
    """What actually happens at this wall time, per scheduler."""

    if kind == "skipped":
        return "skipped"
    return "first pass" if dialect == "systemd" else "runs twice"


def _stamp(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M")


def _stamp_seconds(value: datetime) -> str:
    return value.strftime("%Y-%m-%d %H:%M:%S")


def header(scan: ScanResult, window: Window, palette: Palette) -> str:
    modeled = len(scan.modeled_jobs())
    lines = [
        palette.paint("cronmap {}".format(__version__), "bold") + "  schedule audit",
        "root    {}".format(scan.root),
        "zone    {}".format(getattr(window.zone, "key", window.zone)),
        "window  {} -> {}  ({:.1f} h)".format(
            _stamp(window.start), _stamp(window.end), window.hours
        ),
        "",
        "{} jobs found, {} on the timeline, {} not modeled".format(
            len(scan.jobs), modeled, len(scan.jobs) - modeled
        ),
    ]
    return "\n".join(lines)


def scan_report(
    scan: ScanResult,
    window: Window,
    per_job: Dict[str, List[Occurrence]],
    anomalies: Sequence[Anomaly],
    clusters: Sequence[Collision],
    counts: Counter,
    palette: Palette,
    threshold: int,
    busiest: int = 5,
) -> str:
    lines = [header(scan, window, palette), ""]

    any_user = any(job.user for job in scan.jobs)
    headers = ["NAME", "SCHEDULE", "NEXT RUN", "RUNS"]
    if any_user:
        headers.append("USER")
    headers.append("SOURCE")

    rows = []
    for job in scan.jobs:
        occurrences = per_job.get(job.key, [])
        next_run = _stamp(occurrences[0].local) if occurrences else "-"
        schedule = job.schedule_text or "-"
        row = [
            job.name,
            schedule,
            next_run if job.modeled else "not modeled",
            str(len(occurrences)) if job.modeled else "-",
        ]
        if any_user:
            row.append(job.user or "-")
        row.append(_short_source(job.source, scan.abs_root))
        rows.append(row)

    width = terminal_width() if sys.stdout.isatty() else None
    lines.append(render_table(headers, rows, width, align_right=(3,), head_clip=(0,)).rstrip("\n"))
    lines.append("")

    top = counts.most_common(busiest) if counts else []
    if top:
        lines.append(palette.paint("BUSIEST START MINUTES", "bold"))
        by_minute: Dict[datetime, List[str]] = {}
        for occurrence in scan_all_occurrences(per_job):
            minute = occurrence.utc.replace(second=0, microsecond=0)
            by_minute.setdefault(minute, []).append(occurrence.job.name)
        for minute, _count in top:
            names = sorted(set(by_minute.get(minute, [])))
            lines.append(
                "  {}  {:>2} starts  {}".format(
                    _stamp(minute.astimezone(window.zone)),
                    len(names),
                    ", ".join(names[:6]) + (" ..." if len(names) > 6 else ""),
                )
            )
        lines.append("")

    if anomalies:
        lines.append(palette.paint("DST AT RISK", "bold"))
        grouped: Dict[Tuple[str, str, str], List[str]] = {}
        for anomaly in anomalies:
            grouped.setdefault((anomaly.job.name, anomaly.kind, anomaly.dialect), []).append(
                anomaly.wall
            )
        for (name, kind, dialect), walls in sorted(grouped.items(), key=lambda item: item[1][0]):
            walls.sort()
            first, last = walls[0], walls[-1]
            if first[:10] == last[:10]:
                where = "{} -> {}".format(first[:16], last[11:16])
            else:
                where = "{} -> {}".format(first[:16], last[:16])
            word = _dst_word(kind, dialect)
            label = word if len(walls) == 1 else "{} x{}".format(word, len(walls))
            style = "red" if kind == "skipped" else "yellow"
            lines.append("  {:<32} {:>15}  {}".format(where, palette.paint(label, style), name))
        lines.append("")

    if clusters:
        lines.append(
            palette.paint("COLLISIONS (at least {} starts in one minute)".format(threshold), "bold")
        )
        for cluster in clusters:
            span = _stamp(cluster.start.astimezone(window.zone))
            end = cluster.end.astimezone(window.zone)
            if end != cluster.start.astimezone(window.zone):
                span = "{} -> {}".format(span, end.strftime("%H:%M"))
            lines.append(
                "  {}  peak {}  {}".format(span, cluster.peak, ", ".join(cluster.jobs[:8]))
            )
        lines.append("")

    unmodeled = [job for job in scan.jobs if not job.modeled]
    if unmodeled:
        lines.append(palette.paint("NOT ON THE TIMELINE", "bold"))
        for job in unmodeled:
            lines.append("  {}  {}".format(job.name, job.note or "no schedule"))
        lines.append("")

    if scan.notes:
        lines.append(palette.paint("NOTES", "bold"))
        for note in scan.notes:
            lines.append("  - {}".format(note))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def scan_all_occurrences(per_job: Dict[str, List[Occurrence]]) -> List[Occurrence]:
    combined: List[Occurrence] = []
    for occurrences in per_job.values():
        combined.extend(occurrences)
    return combined


def timeline_report(
    window: Window,
    occurrences: Sequence[Occurrence],
    palette: Palette,
    threshold: int,
) -> str:
    zone = window.zone
    zone_name = getattr(zone, "key", str(zone))
    counts: Dict[Tuple[str, int, int], int] = {}
    totals: Dict[str, int] = {}
    for occurrence in occurrences:
        local = occurrence.local
        bucket = (local.minute // 5) * 5
        key = (local.strftime("%Y-%m-%d"), local.hour, bucket)
        counts[key] = counts.get(key, 0) + 1
        totals[local.strftime("%Y-%m-%d")] = totals.get(local.strftime("%Y-%m-%d"), 0) + 1

    day = window.start.astimezone(zone).date()
    last = (window.end - timedelta(seconds=1)).astimezone(zone).date()

    lines = [
        palette.paint("cronmap {}".format(__version__), "bold") + "  timeline",
        "zone {}   {} starts in window".format(zone_name, len(occurrences)),
        "",
    ]

    header_cells = ["{:>2}".format(minute) for minute in range(0, 60, 5)]
    while day <= last:
        stamp = day.strftime("%Y-%m-%d")
        lines.append("{} ({})   {} starts".format(stamp, day.strftime("%a"), totals.get(stamp, 0)))
        lines.append("hr " + " ".join(header_cells))
        for hour in range(24):
            cells = []
            for minute in range(0, 60, 5):
                value = counts.get((stamp, hour, minute), 0)
                if value == 0:
                    char = "."
                elif value < 10:
                    char = str(value)
                else:
                    char = "#"
                if value == 0:
                    cells.append(palette.paint("{:>2}".format(char), "dim"))
                elif value >= threshold:
                    cells.append(palette.paint("{:>2}".format(char), "yellow"))
                else:
                    cells.append("{:>2}".format(char))
            lines.append("{:02d} ".format(hour) + " ".join(cells))
        lines.append("")
        day = day + timedelta(days=1)

    lines.append("cells: job starts per 5-minute bucket, '.' none, '#' 10 or more")
    lines.append("colored cells are at or above the collision threshold ({})".format(threshold))
    return "\n".join(lines) + "\n"


def collisions_report(
    clusters: Sequence[Collision],
    window: Window,
    palette: Palette,
    threshold: int,
) -> str:
    lines = [
        palette.paint("cronmap {}".format(__version__), "bold") + "  collisions",
        "zone {}   threshold {} starts per minute".format(
            getattr(window.zone, "key", window.zone), threshold
        ),
        "",
    ]
    if not clusters:
        lines.append("no collisions at or above the threshold in this window")
        return "\n".join(lines) + "\n"

    for cluster in clusters:
        start = cluster.start.astimezone(window.zone)
        end = cluster.end.astimezone(window.zone)
        span = _stamp(start)
        if end != start:
            span = "{} -> {}".format(span, end.strftime("%H:%M"))
        lines.append("{}  peak {} jobs".format(palette.paint(span, "cyan"), cluster.peak))
        for name in cluster.jobs:
            lines.append("  - {}".format(name))
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def explain_report(
    expression: str,
    normalized: str,
    description: str,
    zone_name: str,
    runs: Sequence[Tuple[datetime, bool]],
    notes: Sequence[Tuple[str, str]],
    palette: Palette,
    dialect: str = "cron",
) -> str:
    lines = [
        palette.paint("cronmap {}".format(__version__), "bold") + "  explain",
        "expression  {}".format(expression),
        "normalized  {}".format(normalized),
        "meaning     {}".format(description),
        "zone        {}".format(zone_name),
        "",
        "next {} runs".format(len(runs)),
    ]
    if not runs:
        lines.append("  no runs found in the search horizon")
    for local, repeated in runs:
        offset = local.strftime("%z")
        label = "{}  {:%Z}  ({})".format(_stamp_seconds(local), local, offset)
        if repeated:
            label += palette.paint("  second pass of a repeated hour", "yellow")
        lines.append("  " + label)

    if notes:
        lines.append("")
        lines.append(palette.paint("DST", "bold"))
        for wall, kind in notes:
            style = "red" if kind == "skipped" else "yellow"
            label = "first pass only" if dialect == "systemd" else "runs twice"
            text = "skipped" if kind == "skipped" else label
            lines.append("  {}  {}".format(wall, palette.paint(text, style)))

    lines.append("")
    if dialect == "systemd":
        lines.append(
            "model: a wall time DST skipped does not run; of a wall time that occurs "
            "twice, only the first pass runs (checked against systemd-analyze calendar)"
        )
    else:
        lines.append(
            "model: a wall time DST skipped does not run; a wall time that occurs twice runs twice"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "Palette",
    "collisions_report",
    "explain_report",
    "render_table",
    "scan_report",
    "timeline_report",
]
