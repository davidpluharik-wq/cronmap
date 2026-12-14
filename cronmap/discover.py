"""Find cron tables and systemd timers under a filesystem root."""

from __future__ import annotations

import fnmatch
import os
import stat
from pathlib import Path
from typing import List, Optional, Tuple

from . import calendar as systemd_calendar
from . import cron
from .model import Job, ScanResult, ScheduleError

CRON_TABLE = "etc/crontab"
CRON_D = "etc/cron.d"
CRON_SPOOL_DEBIAN = "var/spool/cron/crontabs"
CRON_SPOOL_REDHAT = "var/spool/cron"
TIMER_DIRS = (
    "etc/systemd/system",
    "run/systemd/system",
    "usr/lib/systemd/system",
    "lib/systemd/system",
)
PERIODIC_DIRS = (
    "etc/cron.hourly",
    "etc/cron.daily",
    "etc/cron.weekly",
    "etc/cron.monthly",
)

_ENV_LINE = ("CRON_TZ",)


def _inside(root: Path, relative: str) -> Path:
    return root / relative


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8", errors="replace")


def _cron_file(path: Path, user_field: bool, notes: List[str]) -> List[Job]:
    try:
        text = _read(path)
    except OSError as error:
        notes.append("{}: could not read ({})".format(path, error.strerror or error))
        return []
    jobs, file_notes = parse_cron_table(text, str(path), user_field=user_field)
    notes.extend(file_notes)
    return jobs


def _strip_quotes(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _looks_like_env(line: str) -> Optional[Tuple[str, str]]:
    """Return (name, value) for ``NAME = value`` lines, else None.

    Cron treats everything after the first ``%`` as stdin, and ``#`` is only a
    comment at the start of a line, so this check stays deliberately strict.
    """

    if "=" not in line:
        return None
    head, value = line.split("=", 1)
    name = head.strip()
    if not name or any(ch.isspace() for ch in name):
        return None
    if not (name[0].isalpha() or name[0] == "_"):
        return None
    if not all(ch.isalnum() or ch == "_" for ch in name):
        return None
    return name.upper(), _strip_quotes(value.strip())


def _split_command(rest: str) -> Tuple[Optional[str], str]:
    parts = rest.split(None, 1)
    if len(parts) == 1:
        return parts[0], ""
    return parts[0], parts[1]


def parse_cron_table(text: str, source: str, user_field: bool) -> Tuple[List[Job], List[str]]:
    """Parse one crontab-style file.

    ``user_field`` is True for ``/etc/crontab`` and ``/etc/cron.d/*``, which
    carry a user name between the schedule and the command.
    """

    jobs: List[Job] = []
    notes: List[str] = []
    tz: Optional[str] = None
    label = Path(source).name

    for lineno, raw_line in enumerate(text.splitlines(), 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        env = _looks_like_env(line)
        if env is not None and not line[0].isdigit() and not line.startswith("*"):
            name, value = env
            if name in _ENV_LINE:
                tz = value or None
            continue

        schedule_text = ""
        user: Optional[str] = None
        command = ""

        name = "{}:{}".format(label, lineno)

        if line.startswith("@"):
            head, rest = _split_command(line)
            schedule_text = head
            if user_field:
                user, command = _split_command(rest)
            else:
                command = rest
        else:
            limit = 6 if user_field else 5
            parts = line.split(None, limit)
            if len(parts) < limit + 1:
                note = "incomplete entry: expected 5 time fields"
                notes.append("{}:{}: {}".format(source, lineno, note))
                jobs.append(
                    Job(
                        name=name,
                        source=source,
                        line=lineno,
                        schedule_text=" ".join(parts[:5]),
                        schedules=(),
                        user=parts[5] if user_field and len(parts) > 5 else None,
                        command=" ".join(parts[limit:]),
                        kind="cron",
                        note=note,
                    )
                )
                continue
            schedule_text = " ".join(parts[:5])
            if user_field:
                user = parts[5]
                command = parts[6]
            else:
                command = parts[5]

        try:
            schedule = cron.parse(schedule_text, tz=tz)
        except ScheduleError as error:
            jobs.append(
                Job(
                    name=name,
                    source=source,
                    line=lineno,
                    schedule_text=schedule_text,
                    schedules=(),
                    user=user,
                    command=command,
                    kind="cron",
                    note=str(error),
                )
            )
            continue

        jobs.append(
            Job(
                name=name,
                source=source,
                line=lineno,
                schedule_text=schedule_text,
                schedules=(schedule,),
                user=user,
                command=command,
                kind="cron",
            )
        )

    return jobs, notes


def _parse_unit_entries(text: str) -> List[Tuple[Optional[str], str, str]]:
    entries: List[Tuple[Optional[str], str, str]] = []
    section: Optional[str] = None
    pending = ""
    for raw_line in text.splitlines():
        line = raw_line.rstrip()
        if pending:
            line = pending + line.lstrip()
            pending = ""
        if line.endswith("\\"):
            pending = line[:-1]
            continue
        stripped = line.strip()
        if not stripped or stripped[0] in "#;":
            continue
        if stripped.startswith("[") and stripped.endswith("]"):
            section = stripped[1:-1]
            continue
        if "=" in stripped:
            key, value = stripped.split("=", 1)
            entries.append((section, key.strip(), value.strip()))
    return entries


def parse_timer(text: str, source: str) -> Tuple[List[Job], List[str]]:
    """Parse one ``*.timer`` unit into a single job (possibly unmodeled)."""

    notes: List[str] = []
    entries = _parse_unit_entries(text)

    calendars: List[str] = []
    unit_name: Optional[str] = None
    persistent = False
    monotonic: List[str] = []
    randomized = False
    accuracy = False

    for section, key, value in entries:
        if section != "Timer":
            continue
        if key == "OnCalendar":
            if value == "":
                calendars = []
            else:
                calendars.append(value)
        elif key == "Unit":
            unit_name = value or None
        elif key == "Persistent":
            persistent = value.lower() in ("1", "yes", "true", "on")
        elif key in ("OnBootSec", "OnStartupSec", "OnUnitActiveSec", "OnUnitInactiveSec"):
            monotonic.append((key, value))
        elif key == "RandomizedDelaySec" and value not in ("0", "0s", ""):
            randomized = True
        elif key == "AccuracySec":
            accuracy = True

    stem = Path(source).name
    if stem.endswith(".timer"):
        stem = stem[: -len(".timer")]
    name = unit_name or "{}.service".format(stem)
    template = stem.endswith("@") or "@." in Path(source).name

    note_parts: List[str] = []
    if persistent:
        note_parts.append("Persistent=true: missed runs are not modeled")
    if randomized:
        note_parts.append("RandomizedDelaySec shifts start times; not modeled")
    if accuracy:
        note_parts.append("AccuracySec coalescing is not modeled")

    dropins = _dropin_dir(source)
    if dropins is not None and any(dropins.glob("*.conf")):
        note_parts.append("drop-in .conf files may override OnCalendar; not merged")
        notes.append("{}: drop-ins under {} are not merged".format(source, dropins))

    if template:
        note_parts.append("template unit; only instances run, none are enumerated")

    schedules = []
    for expression in calendars:
        try:
            schedules.append(systemd_calendar.parse(expression))
        except ScheduleError as error:
            notes.append("{}: {!r}: {}".format(source, expression, error))
            note_parts.append("{}: {}".format(expression, error))

    if not schedules:
        if monotonic:
            note_parts.append(
                "monotonic timer ({}) has no wall-clock schedule".format(
                    ", ".join("{}={}".format(key, value) for key, value in monotonic)
                )
            )
        elif not calendars:
            note_parts.append("no OnCalendar= found")

    if template:
        schedules = []

    job = Job(
        name=name,
        source=source,
        line=None,
        schedule_text="; ".join(calendars) if calendars else "",
        schedules=tuple(schedules),
        kind="systemd",
        note="; ".join(note_parts) if note_parts else None,
    )
    return [job], notes


def _dropin_dir(source: str) -> Optional[Path]:
    path = Path(source)
    candidate = path.with_name(path.name + ".d")
    return candidate if candidate.is_dir() else None


def _sorted_files(directory: Path, notes: Optional[List[str]] = None) -> List[Path]:
    if not directory.is_dir():
        return []
    try:
        entries = sorted(directory.iterdir(), key=lambda item: item.name)
    except OSError as error:
        if notes is not None:
            notes.append(
                "{}: could not list directory ({})".format(directory, error.strerror or error)
            )
        return []
    files = []
    for entry in entries:
        try:
            mode = entry.stat().st_mode
        except OSError:
            continue
        if stat.S_ISREG(mode) or entry.is_symlink():
            files.append(entry)
    return files


def discover(root: str = "/") -> ScanResult:
    """Scan a host root (or a staged image root) for schedules."""

    root_path = Path(root).resolve()
    display_root = os.path.normpath(root)
    jobs: List[Job] = []
    notes: List[str] = []
    seen_files = set()

    def first_time(path: Path) -> bool:
        """Skip a file reachable twice through symlinked directories."""

        try:
            real = os.path.realpath(path)
        except OSError:
            real = str(path)
        if real in seen_files:
            return False
        seen_files.add(real)
        return True

    table = _inside(root_path, CRON_TABLE)
    if table.is_file():
        jobs.extend(_cron_file(table, True, notes))

    for entry in _sorted_files(_inside(root_path, CRON_D), notes):
        if entry.name.startswith(".") or not entry.is_file():
            continue
        if not first_time(entry):
            continue
        jobs.extend(_cron_file(entry, True, notes))

    for spool in (CRON_SPOOL_DEBIAN, CRON_SPOOL_REDHAT):
        for entry in _sorted_files(_inside(root_path, spool), notes):
            if entry.is_dir() or entry.name.startswith("."):
                continue
            if fnmatch.fnmatch(entry.name, "*.tmp"):
                notes.append("{}: skipped temporary file".format(entry))
                continue
            if not first_time(entry):
                continue
            jobs.extend(_cron_file(entry, False, notes))

    for periodic in PERIODIC_DIRS:
        directory = _inside(root_path, periodic)
        scripts = _sorted_files(directory, notes)
        if scripts:
            notes.append(
                "{}: {} run-parts script(s) present; their schedule lives in a crontab "
                "entry, so they are not placed on the timeline".format(directory, len(scripts))
            )

    for timer_dir in TIMER_DIRS:
        for entry in _sorted_files(_inside(root_path, timer_dir), notes):
            if not entry.name.endswith(".timer") or not entry.is_file():
                continue
            if not first_time(entry):
                continue
            try:
                text = _read(entry)
            except OSError as error:
                notes.append("{}: could not read ({})".format(entry, error.strerror or error))
                continue
            parsed, timer_notes = parse_timer(text, str(entry))
            jobs.extend(parsed)
            notes.extend(timer_notes)

    jobs.sort(key=lambda job: (job.source, job.name))
    return ScanResult(root=display_root, abs_root=str(root_path), jobs=jobs, notes=notes)


__all__ = ["discover", "parse_cron_table", "parse_timer"]
