"""Tests for local notes: remembering, recalling and forgetting little things.
The store is redirected to a temp file; nothing real is touched."""
import tempfile
import unittest
from pathlib import Path

import actions
import notes


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        notes.SAVED = Path(self.dir.name) / "notes.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_remember_then_recall(self):
        notes.remember("The spare key is under the mat")
        hits = notes.recall("key")
        self.assertEqual(len(hits), 1)
        self.assertIn("spare key", hits[0]["text"])

    def test_empty_query_returns_all_newest_first(self):
        notes.remember("first")
        notes.remember("second")
        self.assertEqual([n["text"] for n in notes.recall("")], ["second", "first"])

    def test_recall_matches_on_a_word(self):
        notes.remember("Dentist appointment on Friday morning")
        self.assertTrue(notes.recall("dentist"))
        self.assertFalse(notes.recall("plumber"))

    def test_blank_note_refused(self):
        with self.assertRaises(notes.NoteError):
            notes.remember("  ")

    def test_forget_by_query(self):
        notes.remember("The spare key is under the mat")
        notes.forget("key")
        self.assertEqual(notes.everyone(), [])


class RuleTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        notes.SAVED = Path(self.dir.name) / "notes.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_remember_that_saves_a_note(self):
        done = actions.understand("remember that the spare key is under the mat")
        self.assertIn("remember", done["say"].lower())
        self.assertEqual(len(notes.everyone()), 1)

    def test_what_did_i_say_recalls(self):
        notes.remember("The spare key is under the mat")
        done = actions.understand("what did I say about the key")
        self.assertIn("spare key", done["say"])

    def test_forget_what_i_said(self):
        notes.remember("The spare key is under the mat")
        done = actions.understand("forget what I said about the key")
        self.assertIn("forgotten", done["say"].lower())
        self.assertEqual(notes.everyone(), [])

    def test_soft_question_with_no_note_falls_through(self):
        self.assertIsNone(actions.understand("what do you remember about dragons"))

    def test_remember_to_is_not_a_note(self):
        actions.understand("remember to call mum")
        self.assertEqual(notes.everyone(), [])   # that's a reminder, not a note


if __name__ == "__main__":
    unittest.main()
