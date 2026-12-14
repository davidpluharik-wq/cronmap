# Changelog

## 0.1.0 - 2026-12-14

First release.

- Read cron tables from `etc/crontab`, `etc/cron.d/*`, and both user spool layouts.
- Read systemd `*.timer` units and model `OnCalendar=` expressions, including keywords,
  weekday selectors, lists, ranges and repetitions.
- Resolve occurrences through IANA timezones; report skipped and repeated wall times.
- Detect start-time collisions with a configurable threshold.
- `scan`, `timeline`, `collisions` and `explain` commands with `--json` output.
- `--fail-on` exit codes for CI.
- Explicitly list entries that cannot be placed on a timeline instead of dropping them.
