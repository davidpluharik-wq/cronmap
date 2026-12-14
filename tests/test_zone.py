import unittest
from datetime import datetime

from cronmap.zone import ZoneError, classify_wall, load_zone


class WallClockTests(unittest.TestCase):
    def setUp(self):
        self.prague = load_zone("Europe/Prague")

    def test_normal_time_exists_once(self):
        instants, status = classify_wall(datetime(2026, 6, 1, 12, 0), self.prague)
        self.assertEqual(status, "exists")
        self.assertEqual(len(instants), 1)
        self.assertEqual(instants[0].utcoffset().total_seconds(), 7200)

    def test_spring_forward_gap(self):
        instants, status = classify_wall(datetime(2026, 3, 29, 2, 30), self.prague)
        self.assertEqual(status, "gap")
        self.assertEqual(instants, [])

    def test_fall_back_is_ambiguous(self):
        instants, status = classify_wall(datetime(2026, 10, 25, 2, 30), self.prague)
        self.assertEqual(status, "ambiguous")
        self.assertEqual(len(instants), 2)
        offsets = sorted(instant.utcoffset().total_seconds() for instant in instants)
        self.assertEqual(offsets, [3600, 7200])

    def test_utc_has_no_transitions(self):
        utc = load_zone("UTC")
        instants, status = classify_wall(datetime(2026, 3, 29, 2, 30), utc)
        self.assertEqual(status, "exists")
        self.assertEqual(len(instants), 1)

    def test_unknown_zone(self):
        with self.assertRaises(ZoneError):
            load_zone("Mars/Olympus")

    def test_default_is_utc(self):
        self.assertEqual(load_zone(None).key, "UTC")


if __name__ == "__main__":
    unittest.main()
