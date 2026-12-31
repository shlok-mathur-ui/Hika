"""Tests for reading pages/files to summarize, and the summarize command.
No real network: urlopen is faked. No AI is called (we test the rule + reader)."""
import contextlib
import io
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

import actions
import digest


class _FakeReply:
    def __init__(self, body: bytes, ctype="text/html"):
        self._body, self._ctype = body, ctype
        self.headers = self

    def get_content_type(self):
        return self._ctype

    def read(self, n=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class ReaderTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()

    def tearDown(self):
        self.dir.cleanup()

    def test_strip_html_keeps_text_drops_tags(self):
        out = digest._strip_html("<html><head><style>x{}</style></head><body><h1>Hi</h1><p>One two.</p></body></html>")
        self.assertIn("Hi", out)
        self.assertIn("One two.", out)
        self.assertNotIn("<", out)
        self.assertNotIn("x{}", out)

    def test_read_text_file(self):
        p = Path(self.dir.name) / "note.txt"
        p.write_text("The meeting is on Monday at nine.")
        self.assertIn("Monday", digest.read_file(str(p)))

    def test_missing_file_is_clear(self):
        with self.assertRaises(digest.DigestError):
            digest.read_file(str(Path(self.dir.name) / "nope.txt"))

    def test_binary_kind_refused(self):
        p = Path(self.dir.name) / "pic.png"
        p.write_bytes(b"\x89PNG")
        with self.assertRaises(digest.DigestError):
            digest.read_file(str(p))

    def test_fetch_page_strips_html(self):
        fake = _FakeReply(b"<html><body><p>Hello world, this is the page body.</p></body></html>")
        with mock.patch.object(urllib.request, "urlopen", return_value=fake):
            text = digest.fetch_page("example.com")
        self.assertIn("Hello world", text)
        self.assertNotIn("<p>", text)

    def test_fetch_failure_is_clear(self):
        with mock.patch.object(urllib.request, "urlopen", side_effect=OSError("boom")):
            with self.assertRaises(digest.DigestError):
                digest.fetch_page("example.com")


class RuleTest(unittest.TestCase):
    def test_summarize_a_url(self):
        done = actions.understand("summarize https://example.com/article")
        self.assertEqual(done["digest"]["kind"], "url")
        self.assertEqual(done["digest"]["source"], "https://example.com/article")

    def test_summarize_a_bare_domain(self):
        done = actions.understand("tldr www.example.com")
        self.assertEqual(done["digest"]["kind"], "url")

    def test_summarize_a_file_path(self):
        done = actions.understand("summarize ~/Documents/report.md")
        self.assertEqual(done["digest"]["kind"], "file")
        self.assertEqual(done["digest"]["label"], "report.md")

    def test_summarize_without_a_target_falls_through(self):
        self.assertIsNone(actions.understand("summarize the meeting"))

    def test_plain_whats_in_the_news_is_not_a_digest(self):
        done = actions.understand("what's in the news")
        self.assertTrue(done is None or "digest" not in done)


if __name__ == "__main__":
    unittest.main()
