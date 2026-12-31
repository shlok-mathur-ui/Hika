"""Tests for the polish batch: stopwatch, anime mood reactions, image presets."""
import tempfile
import unittest
from pathlib import Path

import actions
import anime
import pictures
import stopwatch


class StopwatchStoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        stopwatch.SAVED = Path(self.dir.name) / "sw.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_start_run_elapsed_stop(self):
        stopwatch.start(now=1000.0)
        self.assertTrue(stopwatch.running())
        self.assertEqual(round(stopwatch.elapsed(now=1075.0)), 75)
        self.assertEqual(round(stopwatch.stop(now=1075.0)), 75)
        self.assertFalse(stopwatch.running())

    def test_elapsed_without_start_is_zero(self):
        self.assertEqual(stopwatch.elapsed(), 0.0)

    def test_phrase_reads_nicely(self):
        self.assertEqual(stopwatch.phrase(0), "less than a second")
        self.assertEqual(stopwatch.phrase(1), "1 second")
        self.assertEqual(stopwatch.phrase(75), "1 minute 15 seconds")
        self.assertEqual(stopwatch.phrase(3661), "1 hour 1 minute 1 second")


class StopwatchRuleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        stopwatch.SAVED = Path(self.dir.name) / "sw.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_start_and_check_and_stop(self):
        self.assertIn("started", actions.understand("start a stopwatch")["say"].lower())
        self.assertTrue(stopwatch.running())
        self.assertIn("so far", actions.understand("stopwatch")["say"])
        self.assertIn("that was", actions.understand("stop the stopwatch")["say"].lower())
        self.assertFalse(stopwatch.running())

    def test_check_when_not_running(self):
        self.assertIn("isn't running", actions.understand("how long has it been")["say"])


class MoodTest(unittest.TestCase):
    def test_greeting_reacts(self):
        self.assertIsNotNone(anime.mood("hey"))

    def test_thanks_reacts(self):
        self.assertIsNotNone(anime.mood("thanks!"))

    def test_ordinary_request_is_quiet(self):
        self.assertIsNone(anime.mood("write me a python function to sort a list"))

    def test_long_message_is_quiet(self):
        self.assertIsNone(anime.mood("hey " + "x" * 80))

    def test_non_string_is_safe(self):
        self.assertIsNone(anime.mood(None))


class PresetTest(unittest.TestCase):
    def test_wallpaper_is_wide(self):
        self.assertEqual(pictures.hint("a wallpaper of mountains"), ("", "wide"))

    def test_phone_is_tall(self):
        style, shape = pictures.hint("a phone background of a city")
        self.assertEqual(shape, "tall")

    def test_anime_style(self):
        self.assertEqual(pictures.hint("an anime drawing of a cat")[0], "anime")

    def test_pixel_and_logo(self):
        self.assertEqual(pictures.hint("pixel art of a ship")[0], "pixel")
        self.assertEqual(pictures.hint("a logo for my cafe")[0], "logo")

    def test_plain_has_no_preset(self):
        self.assertEqual(pictures.hint("a cat on a sofa"), ("", "square"))

    def test_draw_rule_carries_style_and_shape(self):
        done = actions.understand("draw me a pixel art wallpaper of a city")
        self.assertEqual(done.get("style"), "pixel")
        self.assertEqual(done.get("shape"), "wide")


if __name__ == "__main__":
    unittest.main()
