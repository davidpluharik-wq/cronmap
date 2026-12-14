import unittest
from datetime import datetime

from cronmap import calendar as systemd
from cronmap.model import ScheduleError


class KeywordTests(unittest.TestCase):
    def test_daily(self):
        parsed = systemd.parse("daily")
        self.assertEqual(parsed.normalized, "*-*-* 00:00:00")
        self.assertTrue(parsed.matches(datetime(2026, 5, 4, 0, 0, 0)))
        self.assertFalse(parsed.matches(datetime(2026, 5, 4, 0, 1, 0)))

    def test_hourly(self):
        parsed = systemd.parse("hourly")
        self.assertEqual(parsed.minutes, frozenset([0]))
        self.assertEqual(len(parsed.hours), 24)

    def test_weekly_is_monday_midnight(self):
        parsed = systemd.parse("weekly")
        self.assertEqual(parsed.weekdays, frozenset([0]))
        self.assertTrue(parsed.matches(datetime(2026, 5, 4, 0, 0, 0)))  # Monday
        self.assertFalse(parsed.matches(datetime(2026, 5, 5, 0, 0, 0)))

    def test_quarterly_months(self):
        parsed = systemd.parse("quarterly")
        self.assertEqual(parsed.months, frozenset([1, 4, 7, 10]))
        self.assertEqual(parsed.days, frozenset([1]))

    def test_keyword_with_timezone(self):
        parsed = systemd.parse("daily UTC")
        self.assertEqual(parsed.tz, "UTC")


class ExpressionTests(unittest.TestCase):
    def test_datetime(self):
        parsed = systemd.parse("*-*-* 02:30:00")
        self.assertEqual(parsed.hours, frozenset([2]))
        self.assertEqual(parsed.minutes, frozenset([30]))
        self.assertEqual(parsed.seconds, frozenset([0]))

    def test_weekday_and_time(self):
        parsed = systemd.parse("Mon..Fri 09:00")
        self.assertEqual(parsed.weekdays, frozenset([0, 1, 2, 3, 4]))
        self.assertTrue(parsed.matches(datetime(2026, 5, 8, 9, 0)))  # Friday
        self.assertFalse(parsed.matches(datetime(2026, 5, 9, 9, 0)))  # Saturday

    def test_ascending_weekday_range(self):
        parsed = systemd.parse("Sat..Sun 01:00")
        self.assertEqual(parsed.weekdays, frozenset([5, 6]))

    def test_wrapping_weekday_range_rejected(self):
        # systemd 262 rejects Fri..Mon; accepting it would model a timer that
        # never loads.
        with self.assertRaises(ScheduleError):
            systemd.parse("Fri..Mon 22:00")

    def test_minute_step(self):
        parsed = systemd.parse("*:0/15")
        self.assertEqual(parsed.minutes, frozenset([0, 15, 30, 45]))
        self.assertEqual(len(parsed.hours), 24)

    def test_step_relative_to_start(self):
        parsed = systemd.parse("*:2/3:00")
        self.assertEqual(parsed.minutes, frozenset(range(2, 60, 3)))

    def test_date_only_means_midnight(self):
        parsed = systemd.parse("03-05")
        self.assertEqual(parsed.months, frozenset([3]))
        self.assertEqual(parsed.days, frozenset([5]))
        self.assertEqual(parsed.hours, frozenset([0]))

    def test_year_is_pinned(self):
        parsed = systemd.parse("2012-10-15 01:02:03")
        self.assertEqual(parsed.years, frozenset([2012]))
        self.assertTrue(parsed.matches(datetime(2012, 10, 15, 1, 2, 3)))
        self.assertFalse(parsed.matches(datetime(2013, 10, 15, 1, 2, 3)))

    def test_plain_time(self):
        parsed = systemd.parse("05:40")
        self.assertTrue(parsed.matches(datetime(2026, 1, 1, 5, 40)))
        self.assertFalse(parsed.matches(datetime(2026, 1, 1, 5, 41)))

    def test_timezone_suffix(self):
        parsed = systemd.parse("Mon 02:00 Europe/Berlin")
        self.assertEqual(parsed.tz, "Europe/Berlin")
        self.assertEqual(parsed.weekdays, frozenset([0]))


class RejectionTests(unittest.TestCase):
    def test_fractional_seconds_rejected(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("05:40:23.5")

    def test_last_day_form_rejected(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("*-02~03")

    def test_sub_minute_rejected(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("*:*:*")

    def test_bad_weekday(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("Funday 09:00")

    def test_bad_range(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("*-*-* 10..02:00")

    def test_repetition_on_wildcard_rejected(self):
        # systemd requires a start value: 0/6 is valid, */6 is not.
        with self.assertRaises(ScheduleError):
            systemd.parse("*-*-* */6:00:00")
        with self.assertRaises(ScheduleError):
            systemd.parse("*:*/15")

    def test_repetition_with_start_value_allowed(self):
        self.assertEqual(systemd.parse("*-*-* 0/6:00:00").hours, frozenset([0, 6, 12, 18]))

    def test_unknown_token(self):
        with self.assertRaises(ScheduleError):
            systemd.parse("nonsense")


if __name__ == "__main__":
    unittest.main()
