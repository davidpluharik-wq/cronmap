#!/usr/bin/env python3
"""Verify that every command block in README.md matches real output.

The README's examples are its strongest claim: they are captured output, not sketches.
This script re-runs each documented command and fails if the text drifted. Run it after
any change to rendering or to examples/demo-root.

Usage:
    python scripts/check_readme.py
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import List, Tuple

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"

# (label, exact block text expected, must match verbatim)
# The first block is deliberately abbreviated in the README with a trailing "...".
EXACT_PREFIX = "$ cronmap"


def console_blocks(text: str) -> List[str]:
    parts = text.split("```console\n")
    return [part.split("```")[0] for part in parts[1:]]


def run(*args: str) -> str:
    proc = subprocess.run(
        [sys.executable, "-m", "cronmap", *args, "--no-color"],
        cwd=str(ROOT),
        capture_output=True,
        text=True,
    )
    if proc.returncode != 0:
        raise SystemExit("command failed: cronmap {}\n{}".format(" ".join(args), proc.stderr))
    return proc.stdout


def scan_section(start: str) -> str:
    """Reproduce the documented `... | sed -n '/DST AT RISK/,+5p'` pipeline."""

    output = run(
        "scan", "--root", "examples/demo-root", "--timezone", "Europe/Prague", "--start", start
    )
    lines = output.splitlines()
    index = next(i for i, line in enumerate(lines) if line.startswith("DST AT RISK"))
    return "\n".join(lines[index : index + 6]) + "\n"


def expected_blocks() -> List[Tuple[str, str]]:
    demo = ("--root", "examples/demo-root", "--timezone", "Europe/Prague")

    scan = run("scan", *demo, "--start", "2026-12-14")
    timeline = run("timeline", *demo, "--start", "2026-12-14")
    timeline = timeline[timeline.index("2026-12-14") :]
    explain = run(
        "explain",
        "30 2 * * *",
        "--timezone",
        "Europe/Prague",
        "--at",
        "2026-03-28T21:00",
        "--next",
        "3",
    )

    dst_cmd = (
        "$ cronmap scan --root examples/demo-root --timezone Europe/Prague --start {} \\\n"
        "    | sed -n '/DST AT RISK/,+5p'\n"
    )

    return [
        (
            "scan",
            "$ cronmap --root examples/demo-root --timezone Europe/Prague --start 2026-12-14\n"
            + scan,
        ),
        (
            "timeline",
            "$ cronmap timeline --root examples/demo-root --timezone Europe/Prague "
            "--start 2026-12-14\n" + timeline,
        ),
        (
            "explain",
            "$ cronmap explain '30 2 * * *' --timezone Europe/Prague "
            "--at 2026-03-28T21:00 --next 3\n" + explain,
        ),
        ("dst-spring", dst_cmd.format("2026-03-29") + scan_section("2026-03-29")),
        ("dst-fall", dst_cmd.format("2026-10-25") + scan_section("2026-10-25")),
    ]


def main() -> int:
    documented = console_blocks(README.read_text(encoding="utf-8"))
    expected = expected_blocks()

    failures = 0
    checked = 0
    for label, wanted in expected:
        if wanted not in documented:
            failures += 1
            print("DRIFT  {}".format(label))
            for real, shown in zip(wanted.splitlines(), _closest(documented, wanted).splitlines()):
                if real != shown:
                    print("   real: {}".format(real))
                    print("   README: {}".format(shown))
            continue
        checked += 1

    print("{} of {} documented command blocks match real output".format(checked, len(expected)))
    return 1 if failures else 0


def _closest(blocks: List[str], wanted: str) -> str:
    """The block that shares the most lines with the expected one, for a readable diff."""

    def score(block: str) -> int:
        return len(set(block.splitlines()) & set(wanted.splitlines()))

    return max(blocks, key=score)


if __name__ == "__main__":
    sys.exit(main())
