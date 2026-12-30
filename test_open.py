import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import actions


class SiteResolveTests(unittest.TestCase):
    def test_known(self):
        self.assertEqual(actions._site_url("youtube"), "https://www.youtube.com")

    def test_extra_word(self):
        self.assertEqual(actions._site_url("youtube fastt"), "https://www.youtube.com")

    def test_typo(self):
        self.assertEqual(actions._known_site("yotube"), "https://www.youtube.com")

    def test_nickname(self):
        self.assertEqual(actions._known_site("insta"), "https://www.instagram.com")

    def test_google_with_extra_not_grabbed(self):
        # "google docs" should not just open google.com
        self.assertIsNone(actions._site_url("google docs"))


class OpenCommandTests(unittest.TestCase):
    """Nothing really opens here: commands are recorded instead of run."""

    def setUp(self):
        self.ran = []
        nowhere = Path(tempfile.gettempdir()) / "hika-tests-have-no-settings" / "settings.json"
        for name, value in (("_run", lambda command, problem: self.ran.append(command) or ""),
                            ("SETTINGS", nowhere)):
            patch = mock.patch.object(actions, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def has(self, text, fragment):
        done = actions.understand(text)
        self.assertIsNotNone(done, text)
        self.assertTrue(any(fragment in part for command in self.ran for part in command), self.ran)
        self.assertIn(fragment, json.dumps(done), f"{text!r} -> {done}")

    def test_plain(self):
        self.has("open youtube", "youtube.com")

    def test_fast(self):
        self.has("open youtube fast", "youtube.com")

    def test_typo_and_extra(self):
        self.has("open youtube fastt", "youtube.com")

    def test_quickly(self):
        self.has("open instagram quickly", "instagram.com")

    def test_now_please(self):
        self.has("open github now please", "github.com")

    def test_site_typo(self):
        self.has("open yotube", "youtube.com")


if __name__ == "__main__":
    unittest.main()
