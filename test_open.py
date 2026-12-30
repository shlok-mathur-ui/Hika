import json
import unittest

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
    def has(self, text, fragment):
        done = actions.understand(text)
        self.assertIsNotNone(done, text)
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
