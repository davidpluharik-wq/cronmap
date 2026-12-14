#!/usr/bin/env bash
# Publish cronmap 0.1.0 to github.com/davidpluharik-wq/cronmap.
#
# Run this once, from your own terminal, where you are authenticated to GitHub
# with an account that can write to davidpluharik-wq:
#
#     cd ~/Desktop/GitHub-Factory/projects/cronmap
#     ./publish.sh
#
# It is safe to run twice: each step checks whether it already happened. It
# never force-pushes and never touches any other repository.

set -euo pipefail

cd "$(dirname "$0")"

REPO="davidpluharik-wq/cronmap"
DESCRIPTION="Audit cron and systemd timer schedules: start-time collisions, next runs, and DST gaps."
TOPICS='{"names":["cron","systemd","scheduler","dst","sysadmin","cli","linux","devops"]}'
TAG="v0.1.0"

say() { printf '\n\033[1m%s\033[0m\n' "$*"; }
ok()  { printf '  ok  %s\n' "$*"; }
skip() { printf '  --  %s\n' "$*"; }

say "Checking local repository"
if [ "$(git branch --show-current)" != "main" ] || [ -n "$(git status --porcelain)" ]; then
  echo "  Publish requires main with all changes committed." >&2
  exit 1
fi
EXPECTED_REMOTE="https://github.com/$REPO.git"
if [ "$(git remote get-url --push origin)" != "$EXPECTED_REMOTE" ]; then
  echo "  Expected origin push URL: $EXPECTED_REMOTE" >&2
  exit 1
fi
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  if [ "$(git rev-parse "$TAG^{commit}")" != "$(git rev-parse HEAD)" ]; then
    echo "  $TAG points to a different commit; review the release version before publishing." >&2
    exit 1
  fi
fi

say "Checking authentication"
LOGIN=$(gh api user --jq .login)
if [ "$LOGIN" != "davidpluharik-wq" ]; then
  echo "  Logged in as $LOGIN, expected davidpluharik-wq." >&2
  echo "  Run: gh auth login -h github.com" >&2
  exit 1
fi
ok "authenticated as $LOGIN"

say "Pushing main"
git push -u origin main
ok "main pushed"

say "Setting repository metadata"
gh api -X PATCH "repos/$REPO" -f description="$DESCRIPTION" >/dev/null
ok "description set"
gh api -X PUT "repos/$REPO/topics" --input - <<<"$TOPICS" >/dev/null
ok "8 topics set"

say "Tagging $TAG"
if git rev-parse -q --verify "refs/tags/$TAG" >/dev/null; then
  skip "tag $TAG already exists locally"
else
  git tag -a "$TAG" -m "cronmap 0.1.0"
  ok "tagged $TAG"
fi
git push origin "$TAG"
ok "tag pushed"

say "Creating the release"
if gh release view "$TAG" -R "$REPO" >/dev/null 2>&1; then
  skip "release $TAG already exists"
else
  gh release create "$TAG" --verify-tag -R "$REPO" --title "cronmap 0.1.0" --notes-file - <<'NOTES'
First release. Zero-dependency CLI that audits every scheduled job on a Linux host or
staged image root: when jobs fire, where start times collide, and where DST skips or
repeats a run.

### What is modeled

- Cron tables from `etc/crontab`, `etc/cron.d/*` and both user spool layouts, including
  `CRON_TZ`, macros, names, lists, ranges, steps and the day-of-month OR day-of-week rule.
- systemd `OnCalendar=` keywords, weekday selectors, ranges and repetitions, accepting
  and rejecting exactly what systemd accepts and rejects.
- DST per scheduler: a repeated wall time runs twice under cron, and once under a
  systemd timer. Verified against `systemd-analyze calendar` over 87 expression/base
  pairs spanning both 2026 EU transitions.
- Collision clustering by minute, `--fail-on` exit codes and stable `--json` output.

Entries that cannot be placed on a timeline (`@reboot`, monotonic timers, template units,
unsupported calendar forms) are listed with a reason instead of being dropped.

### Install

```console
git clone https://github.com/davidpluharik-wq/cronmap.git
cd cronmap
python -m pip install .
cronmap --root examples/demo-root --timezone Europe/Prague --start 2026-12-14
```

Python 3.9+. No third-party runtime dependencies. 110 tests, MIT licensed.
NOTES
  ok "release published"
fi

say "Done"
printf '  repo     https://github.com/%s\n' "$REPO"
printf '  release  https://github.com/%s/releases/tag/%s\n' "$REPO" "$TAG"
printf '  actions  https://github.com/%s/actions\n' "$REPO"
cat <<'NEXT'

Next: wait for CI to finish on Python 3.9, 3.11, 3.13 and 3.14. Once it is green,
add this line under the first heading in README.md and commit:

  [![CI](https://github.com/davidpluharik-wq/cronmap/actions/workflows/ci.yml/badge.svg)](https://github.com/davidpluharik-wq/cronmap/actions/workflows/ci.yml)

Only add the badge if the run passed; a red badge is worse than no badge.
NEXT
