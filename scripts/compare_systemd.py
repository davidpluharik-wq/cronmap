#!/usr/bin/env python3
"""Compare cronmap's systemd calendar model against ``systemd-analyze calendar``.

The point is to catch invented semantics: cronmap must accept the same
expressions systemd accepts, reject the ones systemd rejects, and compute the
same elapse times.

Usage:
    python scripts/compare_systemd.py [--count N]

Exit code 0 means every case matched or was an expected rejection. This is not
part of the test suite because the accepted grammar changes between systemd
releases; run it against the systemd you actually deploy.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
from datetime import datetime, timezone
from typing import List, Optional, Tuple

EXPRESSIONS = [
    "*-*-* 02:30:00",
    "Mon..Fri 09:00",
    "Mon,Fri 18:00",
    "Sat,Sun 03:00",
    "daily",
    "hourly",
    "weekly",
    "monthly",
    "yearly",
    "quarterly",
    "*:0/15",
    "*:2/7",
    "*:0/20:30",
    "*-*-* 00,12:00:00",
    "*-*-01 00:00:00",
    "*-05-01 12:00:00",
    "*-02-29 00:00:00",
    "2027-01-01",
    "12:00",
    "*-*-* 23:59:59",
    "*-1,7-01 00:00:00",
    "Mon *-*-* 06:00:00",
    "*-*-* 06:30:00 UTC",
    "*-*-* 03:00:00 Europe/Prague",
    "Sat..Sun 01:00",
    "*-*-1..7 05:00:00",
    "*-*-* 0/6:0/15:00",
    "*-1..12/2-01 00:00:00",
    "*-*-1..31/7 05:00:00",
]

# systemd rejects all of these; cronmap must reject them too rather than
# inventing a schedule systemd would refuse to load.
REJECTED = [
    "Fri..Mon 22:00",
    "*:*/15",
    "*-*-* */6:00:00",
    "*-*-*/2 00:00:00",
    "nonsense",
]

# cronmap rejects these on purpose: ~ (last day of month) and fractional
# seconds are documented as unmodeled. systemd accepts them.
INTENTIONAL = [
    "*-02~03 00:00:00",
    "05:40:23.5",
]

BASES = [
    "2026-12-14 00:00:00",
    "2026-03-28 20:00:00",  # the night the clocks move forward in the EU
    "2026-10-24 20:00:00",  # ... and back
]

UTC_LINE = re.compile(r"\(in UTC\): \w{3} (\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) UTC")


def systemd_elapses(expression: str, base: str, count: int) -> Tuple[Optional[List[datetime]], str]:
    proc = subprocess.run(
        [
            "systemd-analyze",
            "calendar",
            "--base-time=" + base + " UTC",
            "--iterations={}".format(count),
            expression,
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        lines = proc.stderr.strip().splitlines() or ["rejected"]
        return None, lines[0]
    found = UTC_LINE.findall(proc.stdout)
    return [
        datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)
        for value in found
    ], ""


def cronmap_elapses(expression: str, base: str, count: int) -> Tuple[Optional[List[datetime]], str]:
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "cronmap",
            "explain",
            expression,
            "--json",
            "--next",
            str(count),
            "--at",
            base.replace(" ", "T") + "+00:00",
            "--timezone",
            "Europe/Prague",
        ],
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        return None, proc.stderr.strip()
    payload = json.loads(proc.stdout)
    return [
        datetime.fromisoformat(item["at"]).astimezone(timezone.utc) for item in payload["next"]
    ], ""


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--count", type=int, default=6, help="elapses to compare per case")
    args = parser.parse_args(argv)

    if shutil.which("systemd-analyze") is None:
        print("systemd-analyze not found; nothing to compare", file=sys.stderr)
        return 2

    compared = 0
    failures = 0

    for expression in EXPRESSIONS:
        for base in BASES:
            expected, why = systemd_elapses(expression, base, args.count)
            actual, error = cronmap_elapses(expression, base, args.count)
            if expected is None:
                print("SKIP  {:<32} systemd rejects it: {}".format(expression, why))
                break
            if actual is None:
                print("FAIL  {:<32} cronmap rejects it: {}".format(expression, error))
                failures += 1
                break
            compared += 1
            if expected[: args.count] != actual[: args.count]:
                failures += 1
                print("DIFF  {:<32} base {}".format(expression, base))
                for mine, theirs in zip(expected, actual):
                    mark = "  " if mine == theirs else "->"
                    print(
                        "   {} systemd {}   cronmap {}".format(
                            mark,
                            mine.strftime("%Y-%m-%d %H:%M UTC"),
                            theirs.strftime("%Y-%m-%d %H:%M UTC"),
                        )
                    )
                if len(expected) != len(actual):
                    print(
                        "   length differs: systemd {}, cronmap {}".format(
                            len(expected), len(actual)
                        )
                    )
                break

    for expression in REJECTED:
        expected, _why = systemd_elapses(expression, BASES[0], 1)
        actual, _error = cronmap_elapses(expression, BASES[0], 1)
        if expected is None and actual is None:
            print("ok    {:<32} both reject".format(expression))
        else:
            failures += 1
            print(
                "FAIL  {:<32} systemd={} cronmap={}".format(
                    expression,
                    "reject" if expected is None else "accept",
                    "reject" if actual is None else "accept",
                )
            )

    for expression in INTENTIONAL:
        expected, _why = systemd_elapses(expression, BASES[0], 1)
        actual, _error = cronmap_elapses(expression, BASES[0], 1)
        if expected is not None and actual is None:
            print("n/a   {:<32} accepted by systemd, unmodeled by cronmap".format(expression))
        else:
            failures += 1
            print("FAIL  {:<32} expected an intentional rejection".format(expression))

    print("\n{} expression/base pairs compared, {} mismatched".format(compared, failures))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
