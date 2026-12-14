import unittest
from datetime import date

from cronmap import cron
from cronmap.model import ScheduleError


class ParseTests(unittest.TestCase):
    def test_five_fields(self):
        expr = cron.parse("0 3 * * *")
        self.assertEqual(expr.minutes, (0,))
        self.assertEqual(expr.hours, (3,))
        self.assertEqual(expr.days, frozenset(range(1, 32)))
        self.assertEqual(expr.months, frozenset(range(1, 13)))
        self.assertFalse(expr.dom_restricted)
        self.assertFalse(expr.dow_restricted)

    def test_macros(self):
        self.assertEqual(cron.parse("@daily").normalized, "0 0 * * *")
        self.assertEqual(cron.parse("@hourly").minutes, (0,))
        self.assertEqual(len(cron.parse("@hourly").hours), 24)
        self.assertEqual(cron.parse("@weekly").weekdays, frozenset([0]))
        self.assertEqual(cron.parse("@yearly").months, frozenset([1]))

    def test_reboot_is_not_a_calendar_schedule(self):
        with self.assertRaises(ScheduleError):
            cron.parse("@reboot")

    def test_unknown_macro(self):
        with self.assertRaises(ScheduleError):
            cron.parse("@fortnightly")

    def test_steps(self):
        expr = cron.parse("*/15 * * * *")
        self.assertEqual(expr.minutes, (0, 15, 30, 45))

    def test_value_with_step_starts_at_value(self):
        self.assertEqual(cron.parse("5/15 * * * *").minutes, (5, 20, 35, 50))

    def test_range_with_step(self):
        self.assertEqual(cron.parse("0-10/5 * * * *").minutes, (0, 5, 10))

    def test_lists_and_ranges(self):
        expr = cron.parse("0 1,3-5 * * *")
        self.assertEqual(expr.hours, (1, 3, 4, 5))

    def test_names_are_case_insensitive(self):
        expr = cron.parse("0 0 * jan-mar mon")
        self.assertEqual(expr.months, frozenset([1, 2, 3]))
        self.assertEqual(expr.weekdays, frozenset([1]))

    def test_sunday_can_be_zero_or_seven(self):
        self.assertEqual(cron.parse("0 0 * * 7").weekdays, frozenset([0]))
        self.assertEqual(cron.parse("0 0 * * 0").weekdays, frozenset([0]))
        self.assertEqual(cron.parse("0 0 * * 5-7").weekdays, frozenset([0, 5, 6]))

    def test_whitespace_is_normalised(self):
        self.assertEqual(cron.parse("  0   4   *  *  * ").normalized, "0 4 * * *")

    def test_invalid_field_count(self):
        with self.assertRaises(ScheduleError):
            cron.parse("0 4 * *")

    def test_out_of_range(self):
        with self.assertRaises(ScheduleError):
            cron.parse("60 * * * *")
        with self.assertRaises(ScheduleError):
            cron.parse("0 24 * * *")
        with self.assertRaises(ScheduleError):
            cron.parse("0 0 0 * *")

    def test_inverted_range(self):
        with self.assertRaises(ScheduleError):
            cron.parse("10-5 * * * *")

    def test_zero_step(self):
        with self.assertRaises(ScheduleError):
            cron.parse("*/0 * * * *")

    def test_empty_expression(self):
        with self.assertRaises(ScheduleError):
            cron.parse("   ")


class DayMatchTests(unittest.TestCase):
    def test_both_wildcards_match_every_day(self):
        expr = cron.parse("0 0 * * *")
        self.assertTrue(expr.day_matches(date(2026, 2, 28)))
        self.assertTrue(expr.day_matches(date(2026, 2, 28)))

    def test_month_filter(self):
        expr = cron.parse("0 0 * 2 *")
        self.assertTrue(expr.day_matches(date(2026, 2, 3)))
        self.assertFalse(expr.day_matches(date(2026, 3, 3)))

    def test_restricted_dom_only(self):
        expr = cron.parse("0 0 13 * *")
        self.assertTrue(expr.day_matches(date(2026, 3, 13)))
        self.assertFalse(expr.day_matches(date(2026, 3, 14)))

    def test_restricted_dow_only(self):
        expr = cron.parse("0 0 * * 5")
        self.assertTrue(expr.day_matches(date(2026, 12, 18)))  # Friday
        self.assertFalse(expr.day_matches(date(2026, 12, 19)))

    def test_both_restricted_uses_or(self):
        expr = cron.parse("0 0 13 * 5")
        self.assertTrue(expr.day_matches(date(2026, 3, 13)))  # Friday the 13th
        self.assertTrue(expr.day_matches(date(2026, 3, 20)))  # a Friday
        self.assertTrue(expr.day_matches(date(2026, 4, 13)))  # a 13th
        self.assertFalse(expr.day_matches(date(2026, 4, 14)))

    def test_leap_day_only_in_leap_years(self):
        expr = cron.parse("0 0 29 2 *")
        self.assertTrue(expr.day_matches(date(2028, 2, 29)))
        self.assertFalse(expr.day_matches(date(2026, 2, 28)))

    def test_star_step_still_restricts_day_rule(self):
        expr = cron.parse("0 0 */2 * 5")
        self.assertTrue(expr.dom_restricted)
        self.assertTrue(expr.day_matches(date(2026, 3, 20)))


if __name__ == "__main__":
    unittest.main()
