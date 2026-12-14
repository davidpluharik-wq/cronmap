import contextlib
import io
import json
import os
import unittest

from cronmap.cli import main

DEMO_ROOT = os.path.join(os.path.dirname(__file__), "..", "examples", "demo-root")


def run(*args):
    out = io.StringIO()
    err = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = main(list(args))
    return code, out.getvalue(), err.getvalue()


class ScanTests(unittest.TestCase):
    def test_scan_exits_zero(self):
        code, out, _err = run(
            "scan",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--no-color",
        )
        self.assertEqual(code, 0)
        self.assertIn("schedule audit", out)
        self.assertIn("backup:3", out)

    def test_scan_json_shape(self):
        code, out, _err = run(
            "scan",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--json",
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["tool"], "cronmap")
        self.assertEqual(payload["command"], "scan")
        self.assertEqual(payload["timezone"], "Europe/Prague")
        self.assertTrue(payload["jobs"])
        self.assertTrue(payload["collisions"])

    def test_fail_on_collisions(self):
        code, _out, _err = run(
            "scan",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--fail-on",
            "collisions",
            "--json",
        )
        self.assertEqual(code, 1)

    def test_fail_on_dst(self):
        code, _out, _err = run(
            "scan",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-03-29",
            "--fail-on",
            "dst",
            "--json",
        )
        self.assertEqual(code, 1)

    def test_fail_on_stays_zero_when_clean(self):
        code, _out, _err = run(
            "scan",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "UTC",
            "--start",
            "2026-12-14",
            "--fail-on",
            "dst",
            "--json",
        )
        self.assertEqual(code, 0)

    def test_missing_root_is_usage_error(self):
        code, _out, err = run("scan", "--root", "/definitely/not/here")
        self.assertEqual(code, 2)
        self.assertIn("does not exist", err)

    def test_bad_timezone(self):
        code, _out, err = run("scan", "--root", DEMO_ROOT, "--timezone", "Nowhere/Land")
        self.assertEqual(code, 2)
        self.assertIn("unknown timezone", err)

    def test_default_command_is_scan(self):
        code, out, _err = run(
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--no-color",
        )
        self.assertEqual(code, 0)
        self.assertIn("schedule audit", out)


class OtherCommandTests(unittest.TestCase):
    def test_timeline(self):
        code, out, _err = run(
            "timeline",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--no-color",
        )
        self.assertEqual(code, 0)
        self.assertIn("2026-12-14 (Mon)", out)
        self.assertIn("hr ", out)

    def test_timeline_json(self):
        code, out, _err = run(
            "timeline",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--json",
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["bucket_minutes"], 5)
        self.assertTrue(payload["buckets"])

    def test_collisions(self):
        code, out, _err = run(
            "collisions",
            "--root",
            DEMO_ROOT,
            "--timezone",
            "Europe/Prague",
            "--start",
            "2026-12-14",
            "--threshold",
            "4",
            "--no-color",
        )
        self.assertEqual(code, 0)
        self.assertIn("peak 4", out)

    def test_explain_cron(self):
        code, out, _err = run(
            "explain",
            "0 2 * * *",
            "--timezone",
            "Europe/Prague",
            "--at",
            "2026-12-14T12:00",
            "--no-color",
        )
        self.assertEqual(code, 0)
        self.assertIn("next 5 runs", out)
        self.assertIn("02:00:00", out)

    def test_explain_systemd(self):
        code, out, _err = run(
            "explain",
            "Mon..Fri 09:00",
            "--timezone",
            "Europe/Prague",
            "--at",
            "2026-12-14T08:00",
            "--json",
        )
        self.assertEqual(code, 0)
        payload = json.loads(out)
        self.assertEqual(payload["format"], "systemd")
        self.assertEqual(len(payload["next"]), 5)

    def test_explain_bad_expression(self):
        code, _out, err = run("explain", "99 2 * * *")
        self.assertEqual(code, 2)
        self.assertIn("could not parse", err)

    def test_explain_rejects_zero_runs(self):
        code, _out, err = run("explain", "0 2 * * *", "--next", "0")
        self.assertEqual(code, 2)
        self.assertIn("--next", err)


if __name__ == "__main__":
    unittest.main()
