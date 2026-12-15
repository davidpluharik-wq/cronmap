# cronmap

[![CI](https://github.com/davidpluharik-wq/cronmap/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/davidpluharik-wq/cronmap/actions/workflows/ci.yml)

Audit every scheduled job on a Linux host or image: when it fires, which jobs start
together, and where daylight saving time quietly skips or repeats a run.

cronmap reads cron tables and systemd timer units directly from disk — or from a staged
image root — and builds a real timeline. There is no daemon to talk to, no network access,
and no dependency outside the Python standard library. It runs unprivileged whenever the
schedule files are readable.

```console
$ cronmap --root examples/demo-root --timezone Europe/Prague --start 2026-12-14
cronmap 0.1.0  schedule audit
root    examples/demo-root
zone    Europe/Prague
window  2026-12-14 00:00 -> 2026-12-15 00:00  (24.0 h)

15 jobs found, 13 on the timeline, 2 not modeled
...
```

## The problem

`crontab -l` shows one user's file. `systemctl list-timers` shows what the running
daemon knows. Neither answers the question that matters during an incident:

- What starts at 03:00, and how many things is that?
- Is this hourly job losing a run when the clocks move?
- Do the schedules inside this container image make sense, without booting it?

cronmap answers those from files. That makes it usable against a live host, a chroot, a
container image, or a configuration repository before anything is deployed.

## What it finds

- **Start-time collisions.** Consecutive minutes where at least N jobs begin, with the
  names involved. Catches the classic "three cron jobs at 03:00, one disk".
- **DST damage.** The window is resolved through a real IANA timezone. A wall time that
  does not exist is reported as skipped. A wall time that happens twice is reported the
  way the owning scheduler handles it: cron runs both passes, a systemd timer runs the
  first one. That is the difference between "my nightly job runs every day" and "my
  nightly job has a hole every March".
- **Entries that are not on a timeline.** `@reboot`, monotonic timers
  (`OnBootSec=`, `OnUnitActiveSec=`), unparseable lines and unsupported calendar forms
  are listed with the reason instead of being silently dropped.
- **Per-job next run and occurrence count** for the chosen window.
- **JSON and exit codes** for CI, so a schedule change that introduces a collision fails
  the pull request.

## Install

```console
git clone https://github.com/davidpluharik-wq/cronmap.git
cd cronmap
python -m pip install .
cronmap --version
```

Or install the command straight from the repository with pipx:

```console
pipx install "git+https://github.com/davidpluharik-wq/cronmap.git"
```

For development, install in editable mode and run the suite:

```console
$ cronmap --root examples/demo-root --timezone Europe/Prague --start 2026-12-14
cronmap 0.1.0  schedule audit
root    examples/demo-root
zone    Europe/Prague
window  2026-12-14 00:00 -> 2026-12-15 00:00  (24.0 h)

15 jobs found, 13 on the timeline, 2 not modeled

NAME             SCHEDULE        NEXT RUN          RUNS  USER  SOURCE
---------------  --------------  ----------------  ----  ----  ----------------------------------
backup:3         0 3 * * *       2026-12-14 03:00     1  root  ./etc/cron.d/backup
backup:4         30 2 * * *      2026-12-14 02:30     1  root  ./etc/cron.d/backup
index:2          0 3 * * *       2026-12-14 03:00     1  root  ./etc/cron.d/index
index:3          5 3 * * 0       -                    0  root  ./etc/cron.d/index
legacy:3         15 22 * * *     2026-12-14 23:15     1  root  ./etc/cron.d/legacy
crontab:3        17 * * * *      2026-12-14 00:17    24  root  ./etc/crontab
crontab:4        25 6 * * *      2026-12-14 06:25     1  root  ./etc/crontab
boot.service     -               not modeled          -  -     ./etc/systemd/system/boot.timer
cleanup.service  daily           2026-12-14 00:00     1  -     ./etc/systemd/system/cleanup.timer
pulse.service    *:0/15          2026-12-14 00:00    96  -     ./etc/systemd/system/pulse.timer
report.service   Mon..Fri 09:00  2026-12-14 09:00     1  -     ./etc/systemd/system/report.timer
sync.service     *-*-* 02:30:00  2026-12-14 02:30     1  -     ./etc/systemd/system/sync.timer
deploy:2         */10 * * * *    2026-12-14 00:00   144  -     ./var/spool/cron/crontabs/deploy
deploy:3         @reboot         not modeled          -  -     ./var/spool/cron/crontabs/deploy
deploy:4         0 4 1 * *       -                    0  -     ./var/spool/cron/crontabs/deploy

BUSIEST START MINUTES
  2026-12-14 02:30   4 starts  backup:4, deploy:2, pulse.service, sync.service
  2026-12-14 03:00   4 starts  backup:3, deploy:2, index:2, pulse.service
  2026-12-14 00:00   3 starts  cleanup.service, deploy:2, pulse.service
  2026-12-14 09:00   3 starts  deploy:2, pulse.service, report.service
  2026-12-14 00:30   2 starts  deploy:2, pulse.service

COLLISIONS (at least 3 starts in one minute)
  2026-12-14 00:00  peak 3  cleanup.service, deploy:2, pulse.service
  2026-12-14 02:30  peak 4  backup:4, deploy:2, pulse.service, sync.service
  2026-12-14 03:00  peak 4  backup:3, deploy:2, index:2, pulse.service
  2026-12-14 09:00  peak 3  deploy:2, pulse.service, report.service

NOT ON THE TIMELINE
  boot.service  monotonic timer (OnBootSec=5min) has no wall-clock schedule
  deploy:3  @reboot has no wall-clock schedule; it runs at daemon start
```

Requires Python 3.9 or newer. There are no third-party runtime dependencies.

## Quick start

The repository ships a synthetic host root in `examples/demo-root/` — a crontab, three
`cron.d` files, a user spool file and five timer units — so you can reproduce the
example below.

```console
$ cronmap timeline --root examples/demo-root --timezone Europe/Prague --start 2026-12-14
2026-12-14 (Mon)   272 starts
hr  0  5 10 15 20 25 30 35 40 45 50 55
00  3  .  1  2  1  .  2  .  1  1  1  .
01  2  .  1  2  1  .  2  .  1  1  1  .
02  2  .  1  2  1  .  4  .  1  1  1  .
03  4  .  1  2  1  .  2  .  1  1  1  .
04  2  .  1  2  1  .  2  .  1  1  1  .
05  2  .  1  2  1  .  2  .  1  1  1  .
06  2  .  1  2  1  1  2  .  1  1  1  .
07  2  .  1  2  1  .  2  .  1  1  1  .
08  2  .  1  2  1  .  2  .  1  1  1  .
09  3  .  1  2  1  .  2  .  1  1  1  .
10  2  .  1  2  1  .  2  .  1  1  1  .
11  2  .  1  2  1  .  2  .  1  1  1  .
12  2  .  1  2  1  .  2  .  1  1  1  .
13  2  .  1  2  1  .  2  .  1  1  1  .
14  2  .  1  2  1  .  2  .  1  1  1  .
15  2  .  1  2  1  .  2  .  1  1  1  .
16  2  .  1  2  1  .  2  .  1  1  1  .
17  2  .  1  2  1  .  2  .  1  1  1  .
18  2  .  1  2  1  .  2  .  1  1  1  .
19  2  .  1  2  1  .  2  .  1  1  1  .
20  2  .  1  2  1  .  2  .  1  1  1  .
21  2  .  1  2  1  .  2  .  1  1  1  .
22  2  .  1  2  1  .  2  .  1  1  1  .
23  2  .  1  3  1  .  2  .  1  1  1  .

cells: job starts per 5-minute bucket, '.' none, '#' 10 or more
colored cells are at or above the collision threshold (3)
```

`legacy:3` is declared with `CRON_TZ=UTC` and correctly shows 23:15 local. `index:3`
only runs on Sundays, so its next run is outside a one-day window.

## Commands

| Command | Purpose |
| --- | --- |
| `cronmap [scan]` | Job table, busiest minutes, collisions, DST notes (default) |
| `cronmap timeline` | 24-hour grid, one cell per 5-minute bucket |
| `cronmap collisions` | Only the collision clusters |
| `cronmap explain "<expr>"` | Explain one cron or `OnCalendar` expression and its next runs |

Common flags: `--root DIR`, `--timezone IANA/Name`, `--start ISO`, `--days N`,
`--threshold N`, `--json`, `--no-color`, `--fail-on {collisions,dst,warnings}`.

### Timeline

```console
$ cronmap explain '30 2 * * *' --timezone Europe/Prague --at 2026-03-28T21:00 --next 3
cronmap 0.1.0  explain
expression  30 2 * * *
normalized  30 2 * * *
meaning     Runs at 02:30
zone        Europe/Prague

next 3 runs
  2026-03-30 02:30:00  CEST  (+0200)
  2026-03-31 02:30:00  CEST  (+0200)
  2026-04-01 02:30:00  CEST  (+0200)

DST
  2026-03-29 02:30:00  skipped

model: a wall time DST skipped does not run; a wall time that occurs twice runs twice
```

### DST, concretely

Europe/Prague skips 02:00–03:00 on 2026-03-29 and repeats 02:00–03:00 on 2026-10-25.
Those are not edge cases for a scheduler; they are two nights a year.

On the night the clocks move forward, `backup:4` and `sync.service` are both scheduled
for 02:30 — and neither runs, because 02:30 never happens:

```console
$ cronmap scan --root examples/demo-root --timezone Europe/Prague --start 2026-03-29 \
    | sed -n '/DST AT RISK/,+5p'
DST AT RISK
  2026-03-29 02:00 -> 02:45             skipped x4  pulse.service
  2026-03-29 02:00 -> 02:50             skipped x6  deploy:2
  2026-03-29 02:17 -> 02:17                skipped  crontab:3
  2026-03-29 02:30 -> 02:30                skipped  backup:4
  2026-03-29 02:30 -> 02:30                skipped  sync.service
```

On the night they move back, the same two entries meet 02:30 twice. The cron entry runs
on both passes, so `backup:4` takes the incremental backup twice inside one hour. The
timer runs once, which is what a daily 02:30 timer does on any other night — the extra
pass is cron's, not systemd's:

```console
$ cronmap scan --root examples/demo-root --timezone Europe/Prague --start 2026-10-25 \
    | sed -n '/DST AT RISK/,+5p'
DST AT RISK
  2026-10-25 02:00 -> 02:45          first pass x4  pulse.service
  2026-10-25 02:00 -> 02:50          runs twice x6  deploy:2
  2026-10-25 02:17 -> 02:17             runs twice  crontab:3
  2026-10-25 02:30 -> 02:30             runs twice  backup:4
  2026-10-25 02:30 -> 02:30             first pass  sync.service
```

## What it reads

| Path | Format |
| --- | --- |
| `etc/crontab` | system crontab, with the user field |
| `etc/cron.d/*` | same as above |
| `var/spool/cron/crontabs/*`, `var/spool/cron/*` | user crontabs, no user field |
| `etc/systemd/system/*.timer`, `usr/lib/systemd/system/*.timer`, `lib/systemd/system/*.timer`, `run/systemd/system/*.timer` | `OnCalendar=` |

`etc/cron.{hourly,daily,weekly,monthly}/*` are reported as run-parts scripts but not
placed on the timeline, because their schedule lives in a crontab entry elsewhere. That
is deliberate: guessing a time for them would be invention.

## DST model

Spring forward and fall back are not edge cases for a scheduler; they are two nights a
year. cronmap resolves each wall-clock match to real instants and then applies the rule
of the scheduler that owns the entry, because the two disagree:

| Entry | Wall time that does not exist | Wall time that occurs twice |
| --- | --- | --- |
| cron | does not run | runs twice |
| systemd timer | does not run | first pass only |

The systemd column is not an assumption. `systemd-analyze calendar` returns
`02:30 CEST` on 2026-10-25 and then the next day — it never returns `02:30 CET` as well,
while `hourly` jumps from `02:00 CEST` to `03:00 CET`. `scripts/compare_systemd.py`
checks that behaviour directly: 29 expressions at three base times, both 2026 EU
transitions, requiring identical elapse instants and identical accept/reject decisions.

The cron column is the observable Vixie behaviour — each matching wall-clock minute
fires — and is labelled as a model rather than a re-implementation. `Persistent=true`
catch-up, `RandomizedDelaySec` and `AccuracySec` are reported on the entry, not
simulated, so cronmap never claims a run it cannot place.

## JSON and CI

```console
cronmap --root . --json > schedule.json
cronmap --root . --fail-on collisions   # exit 1 if any minute starts >= threshold jobs
cronmap --root . --fail-on dst          # exit 1 if the window contains a DST skip/repeat
```

Exit codes: `0` clean, `1` the selected `--fail-on` condition is present, `2` usage or
parse error. JSON output has a stable top level: `tool`, `version`, `command`, `root`,
`timezone`, `window`, `threshold`, `jobs`, `peak_minutes`, `collisions`, `dst`, `notes`.

Each `dst` entry carries `dialect` (`cron` or `systemd`) and `behavior` (`runs twice`,
`first pass only`, or `skipped`), so a report can tell a doubled backup apart from a
timer that behaves normally.

## Limits

- Minute granularity. Expressions that fire more than once per minute are rejected with
  an error rather than approximated.
- The accepted systemd grammar is systemd's, not a superset: weekday ranges must ascend
  (`Sat..Sun`, not `Fri..Mon`) and a repetition needs a start value (`0/6`, not `*/6`).
  systemd refuses those forms, so a timer written that way never loads and cronmap
  refuses them too instead of reporting runs that cannot happen.
- systemd calendar support covers `*`, lists, `..` ranges and `/` repetitions, weekday
  names, and the documented keywords. `~` (last day of month) and fractional seconds are
  rejected explicitly.
- `*.timer.d/*.conf` drop-ins are reported, not merged.
- `RandomizedDelaySec`, `AccuracySec` and `Persistent=true` are noted, not simulated.
- Cron `%` stdin splitting is not applied to the command text; only the schedule is
  analyzed.
- The tool reads files. It does not talk to a running cron daemon or systemd, so it
  cannot see entries created by other means.

## Architecture

```
cronmap/
  cron.py       five-field parser: macros, names, lists, ranges, steps,
                Vixie's day-of-month OR day-of-week rule
  calendar.py   OnCalendar parser -> value sets (months, days, hours, ...)
  discover.py   filesystem scan -> Job records (including unmodeled ones)
  zone.py       wall-clock -> instant classification (exists / gap / ambiguous)
  analyze.py    occurrences, collision clusters, next runs
  render.py     tables and the 5-minute grid
  cli.py        argument parsing, JSON payloads, exit codes
```

The dependency direction is one-way: `discover` and `analyze` never format text, and
`render` never parses a schedule.

## Development

```console
python -m pip install -e .
python -m unittest discover -s tests -t . -v
ruff check . && ruff format --check .
python scripts/check_readme.py           # every documented example must match real output
python scripts/compare_systemd.py        # differential check against the host's systemd
```

Both scripts are development aids, not part of CI: `check_readme.py` guards the README
against drift, and `compare_systemd.py` needs the systemd you actually deploy, whose
accepted grammar varies between releases.

Tests are standard-library `unittest`; no fixtures require root, a network, or a running
daemon. Timezone tests pin both EU transitions and verify the offset pairs.

## License

MIT. See [LICENSE](LICENSE).
