import os
import tempfile
import unittest
from pathlib import Path

from cronmap.discover import discover, parse_cron_table, parse_timer

DEMO_ROOT = os.path.join(os.path.dirname(__file__), "..", "examples", "demo-root")


class CronTableTests(unittest.TestCase):
    def test_system_table_has_user_field(self):
        text = "0 3 * * *  root  /usr/local/bin/backup\n"
        jobs, notes = parse_cron_table(text, "/etc/cron.d/backup", user_field=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].user, "root")
        self.assertEqual(jobs[0].command, "/usr/local/bin/backup")
        self.assertEqual(jobs[0].line, 1)
        self.assertEqual(notes, [])

    def test_spool_table_has_no_user_field(self):
        text = "*/10 * * * *  /usr/local/bin/healthcheck\n"
        jobs, _notes = parse_cron_table(text, "/var/spool/cron/crontabs/deploy", user_field=False)
        self.assertIsNone(jobs[0].user)
        self.assertEqual(jobs[0].command, "/usr/local/bin/healthcheck")

    def test_environment_lines_are_skipped(self):
        text = 'SHELL=/bin/sh\nMAILTO = "ops@example.com"\n0 1 * * *  root  true\n'
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].line, 3)

    def test_cron_tz_applies_to_later_lines(self):
        text = "CRON_TZ=UTC\n15 22 * * *  root  report\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(jobs[0].schedules[0].tz, "UTC")

    def test_hash_mid_line_is_part_of_the_command(self):
        text = "0 1 * * *  root  echo value#1\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(jobs[0].command, "echo value#1")

    def test_comments_and_blank_lines_do_not_create_jobs(self):
        text = "# comment\n\n   \n0 1 * * *  root  true\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].line, 4)

    def test_macro_entry(self):
        text = "@hourly  root  /usr/local/bin/poll\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(jobs[0].schedule_text, "@hourly")
        self.assertEqual(jobs[0].schedules[0].hours, tuple(range(24)))

    def test_reboot_is_listed_but_not_modeled(self):
        text = "@reboot  root  /usr/local/bin/warm\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertFalse(jobs[0].modeled)
        self.assertIn("@reboot", jobs[0].note)

    def test_malformed_line_is_reported_not_dropped(self):
        text = "0 1 * *  root  true\n"
        jobs, notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(len(jobs), 1)
        self.assertNotEqual(notes, [])

    def test_invalid_schedule_keeps_the_entry_visible(self):
        text = "61 1 * * *  root  true\n"
        jobs, _notes = parse_cron_table(text, "/etc/crontab", user_field=True)
        self.assertEqual(len(jobs), 1)
        self.assertFalse(jobs[0].modeled)
        self.assertIn("minute", jobs[0].note)


class TimerTests(unittest.TestCase):
    def test_calendar_and_unit(self):
        text = (
            "[Unit]\nDescription=Report\n\n[Timer]\n"
            "OnCalendar=Mon..Fri 09:00\nUnit=report.service\n"
        )
        jobs, notes = parse_timer(text, "/etc/systemd/system/report.timer")
        self.assertEqual(len(jobs), 1)
        self.assertEqual(jobs[0].name, "report.service")
        self.assertTrue(jobs[0].modeled)
        self.assertEqual(notes, [])

    def test_multiple_calendar_lines(self):
        text = "[Timer]\nOnCalendar=daily\nOnCalendar=Mon 12:00\n"
        jobs, _notes = parse_timer(text, "/x/dual.timer")
        self.assertEqual(len(jobs[0].schedules), 2)

    def test_empty_on_calendar_resets(self):
        text = "[Timer]\nOnCalendar=daily\nOnCalendar=\nOnCalendar=weekly\n"
        jobs, _notes = parse_timer(text, "/x/reset.timer")
        self.assertEqual(len(jobs[0].schedules), 1)
        self.assertEqual(jobs[0].schedules[0].weekdays, frozenset([0]))

    def test_monotonic_timer_is_not_modeled(self):
        text = "[Timer]\nOnBootSec=5min\nOnUnitActiveSec=1h\n"
        jobs, _notes = parse_timer(text, "/x/boot.timer")
        self.assertFalse(jobs[0].modeled)
        self.assertIn("OnBootSec", jobs[0].note)

    def test_persistent_is_noted(self):
        text = "[Timer]\nOnCalendar=daily\nPersistent=true\n"
        jobs, _notes = parse_timer(text, "/x/cleanup.timer")
        self.assertIn("Persistent", jobs[0].note)

    def test_template_timer_is_not_modeled(self):
        text = "[Timer]\nOnCalendar=daily\n"
        jobs, _notes = parse_timer(text, "/etc/systemd/system/worker@.timer")
        self.assertFalse(jobs[0].modeled)
        self.assertIn("template", jobs[0].note)

    def test_invalid_calendar_keeps_the_job(self):
        text = "[Timer]\nOnCalendar=*-02~03\n"
        jobs, notes = parse_timer(text, "/x/odd.timer")
        self.assertFalse(jobs[0].modeled)
        self.assertTrue(notes)


class DiscoverTests(unittest.TestCase):
    def test_demo_root(self):
        scan = discover(DEMO_ROOT)
        names = {job.name for job in scan.jobs}
        self.assertIn("backup:3", names)
        self.assertIn("report.service", names)
        self.assertTrue(scan.modeled_jobs())

    def test_missing_root_returns_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            scan = discover(os.path.join(tmp, "nope"))
            self.assertEqual(list(scan.jobs), [])

    def test_reads_both_spool_layouts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "var/spool/cron/crontabs").mkdir(parents=True)
            (root / "var/spool/cron").mkdir(parents=True, exist_ok=True)
            (root / "var/spool/cron/crontabs/deploy").write_text("0 1 * * * true\n")
            (root / "var/spool/cron/root").write_text("0 2 * * * true\n")
            scan = discover(tmp)
            names = {job.name for job in scan.jobs}
            self.assertEqual(names, {"deploy:1", "root:1"})

    @unittest.skipIf(os.geteuid() == 0, "root bypasses directory permissions")
    def test_unreadable_directory_is_reported_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            spool = root / "var/spool/cron/crontabs"
            spool.mkdir(parents=True)
            (spool / "deploy").write_text("0 1 * * * true\n")
            spool.chmod(0o000)
            try:
                scan = discover(tmp)
            finally:
                spool.chmod(0o700)
            self.assertTrue(any("could not list" in note for note in scan.notes))

    def test_symlinked_timer_directory_is_not_double_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "usr/lib/systemd/system").mkdir(parents=True)
            (root / "usr/lib/systemd/system/x.timer").write_text("[Timer]\nOnCalendar=daily\n")
            (root / "lib").symlink_to(Path("usr/lib"))
            scan = discover(tmp)
            matched = [job for job in scan.jobs if job.name == "x.service"]
            self.assertEqual(len(matched), 1)

    def test_periodic_scripts_are_noted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "etc/cron.daily").mkdir(parents=True)
            (root / "etc/cron.daily/logrotate").write_text("#!/bin/sh\n")
            scan = discover(tmp)
            self.assertTrue(any("run-parts" in note for note in scan.notes))


if __name__ == "__main__":
    unittest.main()
