"""Tests for remembered contacts and writing email by name.
The store is redirected to a temp file; no real file or mail is touched."""
import tempfile
import unittest
from pathlib import Path

import actions
import contacts
import mail


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        contacts.SAVED = Path(self.dir.name) / "contacts.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_remember_and_look_up_is_case_insensitive(self):
        contacts.remember("Mum", "mum@example.com")
        self.assertEqual(contacts.look_up("mum"), "mum@example.com")
        self.assertEqual(contacts.look_up("MUM"), "mum@example.com")

    def test_key_drops_my_the_and_possessive(self):
        contacts.remember("my boss", "boss@example.com")
        self.assertEqual(contacts.look_up("boss"), "boss@example.com")
        self.assertEqual(contacts.look_up("my boss"), "boss@example.com")
        self.assertEqual(contacts.look_up("the boss"), "boss@example.com")
        self.assertEqual(contacts.look_up("boss's"), "boss@example.com")

    def test_unknown_name_has_no_address(self):
        self.assertEqual(contacts.look_up("nobody"), "")

    def test_a_non_address_is_refused(self):
        with self.assertRaises(contacts.ContactError):
            contacts.remember("x", "not-an-email")

    def test_forget_removes_it(self):
        contacts.remember("Mum", "mum@example.com")
        contacts.forget("mum")
        self.assertEqual(contacts.look_up("mum"), "")

    def test_everyone_is_sorted_by_name(self):
        contacts.remember("Zoe", "z@example.com")
        contacts.remember("Amy", "a@example.com")
        self.assertEqual([p["name"] for p in contacts.everyone()], ["Amy", "Zoe"])


class TeachTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        contacts.SAVED = Path(self.dir.name) / "contacts.json"

    def tearDown(self):
        self.dir.cleanup()

    def test_name_is_email_teaches(self):
        done = actions.understand("Mum is mum@example.com")
        self.assertIn("remember", done["say"].lower())
        self.assertEqual(contacts.look_up("mum"), "mum@example.com")

    def test_possessive_email_is_teaches(self):
        actions.understand("my boss's email is boss@example.com")
        self.assertEqual(contacts.look_up("boss"), "boss@example.com")

    def test_forget_by_voice(self):
        contacts.remember("Mum", "mum@example.com")
        done = actions.understand("forget Mum's email")
        self.assertIn("forgotten", done["say"].lower())
        self.assertEqual(contacts.look_up("mum"), "")

    def test_a_plain_sentence_is_left_alone(self):
        self.assertIsNone(actions.understand("the sky is blue today"))


class EmailByNameTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        contacts.SAVED = Path(self.dir.name) / "contacts.json"
        self._ready = mail.ready
        mail.ready = lambda: True                        # pretend mail is set up

    def tearDown(self):
        self.dir.cleanup()
        mail.ready = self._ready

    def test_a_known_name_can_be_sent(self):
        contacts.remember("boss", "boss@example.com")
        done = actions.understand("email my boss saying I'll be late")
        self.assertIn("Send it", [c["label"] for c in done["choices"]])

    def test_an_unknown_name_offers_to_learn_it(self):
        done = actions.understand("email my boss saying I'll be late")
        self.assertNotIn("Send it", [c["label"] for c in done["choices"]])
        self.assertIn("name@example.com", done["say"])


if __name__ == "__main__":
    unittest.main()
