# Changelog

## 0.1.0 - 2026-12-14

First release.

- Read cron tables from `etc/crontab`, `etc/cron.d/*`, and both user spool layouts.
- Read systemd `*.timer` units and model `OnCalendar=` expressions, including keywords,
  weekday selectors, lists, ranges and repetitions — accepting and rejecting exactly
  what systemd accepts and rejects.
- Resolve occurrences through IANA timezones; report skipped wall times and repeated
  hours with the behaviour of the scheduler that owns the entry.
- Detect start-time collisions with a configurable threshold.
- `scan`, `timeline`, `collisions` and `explain` commands with `--json` output.
- `--fail-on` exit codes for CI.
- Explicitly list entries that cannot be placed on a timeline instead of dropping them.
- DST resolution follows the owning scheduler: cron runs both passes of a repeated
  hour, systemd timers run the first. Verified against `systemd-analyze calendar`
  by `scripts/compare_systemd.py` (29 expressions, three base times, both 2026 EU
  transitions).
