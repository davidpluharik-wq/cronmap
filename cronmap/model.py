from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional, Sequence, Tuple, Union


class ScheduleError(ValueError):
    """Raised when a schedule expression cannot be parsed."""


@dataclass(frozen=True)
class Job:
    """One scheduled entry discovered on disk.

    ``schedules`` is empty for entries that exist but cannot be placed on a
    timeline (``@reboot`` jobs, timers driven only by OnBootSec, and so on).
    """

    name: str
    source: str
    line: Optional[int]
    schedule_text: str
    schedules: Tuple[object, ...] = ()
    user: Optional[str] = None
    command: Optional[str] = None
    kind: str = "cron"
    note: Optional[str] = None

    @property
    def key(self) -> str:
        return "{}:{}".format(self.source, self.name)

    @property
    def modeled(self) -> bool:
        return bool(self.schedules)


@dataclass(frozen=True)
class Occurrence:
    job: Job
    utc: datetime
    local: datetime
    repeated: bool = False


@dataclass(frozen=True)
class Anomaly:
    """A wall-clock time that DST made nonexistent or ambiguous."""

    job: Job
    wall: str
    kind: str
    detail: str
    dialect: str = "cron"


@dataclass(frozen=True)
class Collision:
    start: datetime
    end: datetime
    peak: int
    peak_local: datetime
    jobs: Tuple[str, ...]


@dataclass
class ScanResult:
    root: str
    abs_root: str = ""
    jobs: Sequence[Job] = field(default_factory=list)
    notes: Sequence[str] = field(default_factory=list)

    def modeled_jobs(self) -> Sequence[Job]:
        return [job for job in self.jobs if job.modeled]


Schedule = Union[object, object]

__all__ = [
    "Anomaly",
    "Collision",
    "Job",
    "Occurrence",
    "ScanResult",
    "ScheduleError",
]
