import unittest
from datetime import datetime, timezone

from cronmap import calendar as systemd
from cronmap import cron
from cronmap.analyze import (
    collect,
    find_collisions,
    job_occurrences,
    make_window,
    minute_counts,
    next_runs,
)
from cronmap.model import Job
from cronmap.zone import load_zone


def make_job(expression, name="job", source="/etc/crontab"):
    expr = cron.parse(expression)
    return Job(
        name=name,
        source=source,
        line=1,
        schedule_text=expression,
        schedules=(expr,),
    )


class OccurrenceTests(unittest.TestCase):
    def setUp(self):
        self.prague = load_zone("Europe/Prague")

    def window(self, day=14, month=12, year=2026, days=1):
        start = datetime(year, month, day, tzinfo=self.prague)
        return make_window(days, self.prague, start=start)

    def test_daily_job_runs_once_per_day(self):
        job = make_job("0 3 * * *")
        occurrences, anomalies = job_occurrences(job, self.window(days=2))
        self.assertEqual(len(occurrences), 2)
        self.assertEqual(anomalies, [])
        self.assertEqual(occurrences[0].local.hour, 3)

    def test_hourly_job_runs_24_times(self):
        job = make_job("17 * * * *")
        occurrences, _ = job_occurrences(job, self.window())
        self.assertEqual(len(occurrences), 24)

    def test_or_rule_produces_extra_days(self):
        job = make_job("0 0 13 * 5")
        occurrences, _ = job_occurrences(job, self.window(month=3, day=1, days=31))
        days = {occurrence.local.day for occurrence in occurrences}
        # Union of the 13th and every Friday in March 2026.
        self.assertEqual(days, {6, 13, 20, 27})

    def test_spring_forward_skips_wall_time(self):
        job = make_job("30 2 * * *")
        occurrences, anomalies = job_occurrences(job, self.window(year=2026, month=3, day=29))
        self.assertEqual(occurrences, [])
        self.assertEqual(len(anomalies), 1)
        self.assertEqual(anomalies[0].kind, "skipped")

    def test_fall_back_repeats_wall_time(self):
        job = make_job("30 2 * * *")
        occurrences, anomalies = job_occurrences(job, self.window(year=2026, month=10, day=25))
        self.assertEqual(len(occurrences), 2)
        self.assertTrue(occurrences[1].repeated)
        self.assertEqual(anomalies[0].kind, "repeated")

    def test_window_boundaries_are_half_open(self):
        job = make_job("0 0 * * *")
        occurrences, _ = job_occurrences(job, self.window(days=1))
        self.assertEqual(len(occurrences), 1)
        self.assertEqual(occurrences[0].local.hour, 0)

    def test_job_outside_window_has_no_occurrences(self):
        job = make_job("5 3 * * 0")
        occurrences, _ = job_occurrences(job, self.window(day=14, days=1))
        self.assertEqual(occurrences, [])


class DialectTests(unittest.TestCase):
    """Repeated wall times: cron runs both passes, systemd runs the first."""

    def setUp(self):
        self.prague = load_zone("Europe/Prague")
        self.window = make_window(1, self.prague, start=datetime(2026, 10, 25, tzinfo=self.prague))

    def cron_job(self, expression):
        return Job(
            name="cron-job",
            source="/etc/crontab",
            line=1,
            schedule_text=expression,
            schedules=(cron.parse(expression),),
        )

    def timer_job(self, expression):
        return Job(
            name="timer.service",
            source="/etc/systemd/system/x.timer",
            line=None,
            schedule_text=expression,
            schedules=(systemd.parse(expression),),
            kind="systemd",
        )

    def test_cron_runs_both_passes(self):
        occurrences, anomalies = job_occurrences(self.cron_job("30 2 * * *"), self.window)
        self.assertEqual(len(occurrences), 2)
        self.assertEqual(anomalies[0].dialect, "cron")
        self.assertIn("runs twice", anomalies[0].detail)

    def test_systemd_runs_first_pass_only(self):
        occurrences, anomalies = job_occurrences(self.timer_job("*-*-* 02:30:00"), self.window)
        self.assertEqual(len(occurrences), 1)
        self.assertEqual(occurrences[0].local.utcoffset().total_seconds(), 7200)
        self.assertEqual(anomalies[0].dialect, "systemd")
        self.assertIn("first pass only", anomalies[0].detail)

    def test_systemd_next_runs_match_single_pass(self):
        runs, notes = next_runs(
            (systemd.parse("*-*-* 02:30:00"),),
            self.prague,
            datetime(2026, 10, 24, 20, 0, tzinfo=timezone.utc),
            count=2,
        )
        self.assertEqual(runs[0][0].day, 25)
        self.assertFalse(any(repeated for _local, repeated in runs))
        self.assertIn(("2026-10-25 02:30:00", "repeated"), notes)

    def test_cron_next_runs_flag_second_pass(self):
        runs, _notes = next_runs(
            (cron.parse("30 2 * * *"),),
            self.prague,
            datetime(2026, 10, 24, 20, 0, tzinfo=timezone.utc),
            count=2,
        )
        self.assertFalse(runs[0][1])  # first pass of 02:30 CEST
        self.assertTrue(runs[1][1])  # second pass of 02:30 CET
        self.assertEqual(runs[0][0].hour, 2)
        self.assertEqual(runs[1][0].hour, 2)
        self.assertNotEqual(runs[0][0].utcoffset(), runs[1][0].utcoffset())


class HorizonTests(unittest.TestCase):
    def test_sparse_schedule_still_returns_requested_count(self):
        prague = load_zone("Europe/Prague")
        runs, _notes = next_runs(
            (systemd.parse("yearly"),),
            prague,
            datetime(2026, 12, 14, tzinfo=timezone.utc),
            count=6,
        )
        self.assertEqual(len(runs), 6)
        self.assertEqual([local.year for local, _r in runs], [2027, 2028, 2029, 2030, 2031, 2032])

    def test_leap_day_schedule_finds_every_leap_year(self):
        prague = load_zone("Europe/Prague")
        runs, _notes = next_runs(
            (cron.parse("0 0 29 2 *"),),
            prague,
            datetime(2026, 12, 14, tzinfo=timezone.utc),
            count=3,
        )
        self.assertEqual([local.year for local, _r in runs], [2028, 2032, 2036])


class CollisionTests(unittest.TestCase):
    def setUp(self):
        self.prague = load_zone("Europe/Prague")

    def test_three_jobs_at_one_minute(self):
        window = make_window(1, self.prague, start=datetime(2026, 12, 14, tzinfo=self.prague))
        jobs = [
            make_job("0 3 * * *", name="a"),
            make_job("0 3 * * *", name="b"),
            make_job("0 3 * * *", name="c"),
            make_job("0 5 * * *", name="d"),
        ]
        _occurrences, _anomalies, per_job = collect(jobs, window)
        occurrences = [item for values in per_job.values() for item in values]
        clusters = find_collisions(occurrences, threshold=3)
        self.assertEqual(len(clusters), 1)
        self.assertEqual(clusters[0].peak, 3)
        self.assertEqual(set(clusters[0].jobs), {"a", "b", "c"})

    def test_threshold_not_met(self):
        window = make_window(1, self.prague, start=datetime(2026, 12, 14, tzinfo=self.prague))
        jobs = [make_job("0 3 * * *", name="a"), make_job("0 3 * * *", name="b")]
        _occurrences, _anomalies, per_job = collect(jobs, window)
        occurrences = [item for values in per_job.values() for item in values]
        self.assertEqual(find_collisions(occurrences, threshold=3), [])

    def test_minute_counts(self):
        window = make_window(1, self.prague, start=datetime(2026, 12, 14, tzinfo=self.prague))
        job = make_job("*/10 * * * *")
        occurrences, _ = job_occurrences(job, window)
        counts = minute_counts(occurrences)
        self.assertEqual(sum(counts.values()), 144)
        self.assertEqual(sorted(counts.values())[0], 1)


class NextRunTests(unittest.TestCase):
    def setUp(self):
        self.prague = load_zone("Europe/Prague")

    def test_next_daily_runs(self):
        expr = cron.parse("30 2 * * *")
        after = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        runs, notes = next_runs((expr,), self.prague, after, count=3)
        self.assertEqual(len(runs), 3)
        self.assertEqual(runs[0][0].day, 15)
        self.assertEqual(notes, [])

    def test_gap_is_skipped_and_noted(self):
        expr = cron.parse("30 2 * * *")
        after = datetime(2026, 3, 28, 12, 0, tzinfo=timezone.utc)
        runs, notes = next_runs((expr,), self.prague, after, count=2)
        self.assertEqual(runs[0][0].day, 30)
        self.assertIn(("2026-03-29 02:30:00", "skipped"), notes)

    def test_ambiguous_run_is_reported_twice(self):
        expr = cron.parse("30 2 * * *")
        after = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)
        runs, notes = next_runs((expr,), self.prague, after, count=3)
        self.assertEqual(runs[0][0].day, 25)
        self.assertEqual(runs[0][0].hour, 2)
        self.assertFalse(runs[0][1])  # first pass of the repeated hour
        self.assertTrue(runs[1][1])  # second pass
        self.assertIn(("2026-10-25 02:30:00", "repeated"), notes)

    def test_make_window_rejects_zero_days(self):
        with self.assertRaises(ValueError):
            make_window(0, self.prague)


if __name__ == "__main__":
    unittest.main()
