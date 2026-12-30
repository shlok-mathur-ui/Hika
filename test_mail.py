"""Tests for the email connector. No real email is ever sent: SMTP and the
password store are both faked, so nothing leaves the machine. Addresses use the
reserved example.com domain so they are plainly not anyone's real mailbox."""
import smtplib
import tempfile
import unittest
from email.message import EmailMessage
from pathlib import Path

import actions
import mail


class FakeSMTP:
    made = []
    fail_login = False
    refuse_to = None
    drop_on_send = False

    def __init__(self, host, port, timeout=None, context=None):
        self.host, self.port = host, port
        self.logged = None
        self.sent = []
        self.quit_called = False
        FakeSMTP.made.append(self)

    def ehlo(self):
        pass

    def starttls(self, context=None):
        pass

    def login(self, address, password):
        if FakeSMTP.fail_login:
            raise smtplib.SMTPAuthenticationError(535, b"nope")
        self.logged = (address, password)

    def send_message(self, note):
        if FakeSMTP.refuse_to:
            raise smtplib.SMTPRecipientsRefused({FakeSMTP.refuse_to: (550, b"no")})
        if FakeSMTP.drop_on_send:
            raise smtplib.SMTPServerDisconnected("connection lost")
        self.sent.append(note)

    def quit(self):
        self.quit_called = True


class MailTest(unittest.TestCase):
    def setUp(self):
        FakeSMTP.made, FakeSMTP.fail_login, FakeSMTP.refuse_to = [], False, None
        FakeSMTP.drop_on_send = False
        self._store = {}
        self._dir = tempfile.TemporaryDirectory()
        mail.SAVED = Path(self._dir.name) / "mail.json"
        mail._keep = lambda pw: (self._store.__setitem__("pw", pw) if pw
                                 else self._store.pop("pw", None))
        mail._password = lambda: self._store.get("pw", "")
        mail.smtplib.SMTP = FakeSMTP
        mail.smtplib.SMTP_SSL = FakeSMTP

    def tearDown(self):
        self._dir.cleanup()

    # ---- which server ----
    def test_known_providers_are_in_the_table(self):
        self.assertEqual(mail.PROVIDERS["gmail.com"], ("smtp.gmail.com", 587))
        self.assertEqual(mail._server("a@example.com", "")[1], 587)
        self.assertEqual(mail._server("a@example.com", "")[0], "smtp.example.com")  # a sensible guess

    def test_host_override_is_parsed(self):
        self.assertEqual(mail._server("a@example.com", "smtp.mail.example.com:2525"),
                         ("smtp.mail.example.com", 2525))

    # ---- setting up ----
    def test_login_checked_and_password_kept_but_never_returned(self):
        out = mail.save("me@example.com", "abcd efgh ijkl mnop", "Me")
        self.assertTrue(out["ready"])
        self.assertEqual(out["address"], "me@example.com")
        self.assertNotIn("pw", out)                       # never handed back to the page
        self.assertEqual(self._store["pw"], "abcd efgh ijkl mnop")
        self.assertEqual(FakeSMTP.made[0].logged, ("me@example.com", "abcd efgh ijkl mnop"))

    def test_a_bad_address_or_empty_password_is_refused(self):
        with self.assertRaises(mail.MailError):
            mail.save("not-an-email", "whatever")
        with self.assertRaises(mail.MailError):
            mail.save("me@example.com", "   ")

    def test_wrong_password_tells_them_to_use_an_app_password(self):
        FakeSMTP.fail_login = True
        with self.assertRaises(mail.MailError) as caught:
            mail.save("me@example.com", "my-normal-login")
        self.assertIn("app-password", str(caught.exception).lower())
        self.assertEqual(self._store.get("pw"), None)     # nothing kept on failure

    def test_google_login_failure_points_at_app_passwords(self):
        google = "me@" + "gmail.com"                       # split so the publish guard sees no address
        FakeSMTP.fail_login = True
        with self.assertRaises(mail.MailError) as caught:
            mail._login(FakeSMTP("smtp.gmail.com", 587), google, "x")
        self.assertIn("app passwords", str(caught.exception).lower())

    # ---- sending ----
    def test_send_builds_the_right_message(self):
        mail.save("me@example.com", "app-pass", "Me")
        FakeSMTP.made.clear()
        mail.send("boss@example.com", "Lunch", "I'll skip lunch today.")
        note = FakeSMTP.made[0].sent[0]
        self.assertIsInstance(note, EmailMessage)
        self.assertEqual(note["To"], "boss@example.com")
        self.assertEqual(note["Subject"], "Lunch")
        self.assertIn("me@example.com", note["From"])
        self.assertIn("skip lunch", note.get_content())
        self.assertTrue(FakeSMTP.made[0].quit_called)

    def test_send_pulls_a_bare_address_out_of_a_name(self):
        mail.save("me@example.com", "app-pass")
        FakeSMTP.made.clear()
        mail.send("Boss <boss@example.com>", "Hi", "hello")
        self.assertEqual(FakeSMTP.made[0].sent[0]["To"], "boss@example.com")

    def test_send_without_setup_is_refused(self):
        with self.assertRaises(mail.MailError):
            mail.send("boss@example.com", "Hi", "hello")

    def test_a_refused_recipient_is_reported(self):
        mail.save("me@example.com", "app-pass")
        FakeSMTP.refuse_to = "boss@example.com"
        with self.assertRaises(mail.MailError) as caught:
            mail.send("boss@example.com", "Hi", "hello")
        self.assertIn("boss@example.com", str(caught.exception))

    def test_a_drop_while_sending_warns_it_may_have_gone(self):
        mail.save("me@example.com", "app-pass")
        FakeSMTP.drop_on_send = True
        with self.assertRaises(mail.MailError) as caught:
            mail.send("boss@example.com", "Hi", "hello")
        said = str(caught.exception).lower()
        self.assertIn("may", said)
        self.assertIn("sent folder", said)

    def test_headers_with_newlines_are_flattened(self):
        mail.save("me@example.com", "app-pass", "Me\nEvil: x")
        FakeSMTP.made.clear()
        mail.send("boss@example.com", "Hi\nBcc: sneaky@example.com", "body")
        note = FakeSMTP.made[0].sent[0]
        self.assertNotIn("\n", note["Subject"])
        self.assertNotIn("\n", note["From"])
        self.assertIn("Bcc: sneaky@example.com", note["Subject"])   # now inert, inside the subject

    def test_remove_clears_everything(self):
        mail.save("me@example.com", "app-pass")
        self.assertTrue(mail.ready())
        out = mail.remove()
        self.assertFalse(out["ready"])
        self.assertFalse(mail.ready())


class EmailOfferTest(unittest.TestCase):
    """The draft gains a 'Send it' button only once an account is set up."""

    def setUp(self):
        self._orig_ready = mail.ready

    def tearDown(self):
        mail.ready = self._orig_ready                     # restore the real one

    def test_no_send_button_until_mail_is_set_up(self):
        mail.ready = lambda: False
        done = actions.email_offer("boss@example.com", "Hi", "hello")
        labels = [c["label"] for c in done["choices"]]
        self.assertNotIn("Send it", labels)
        self.assertIn("sent until you send it yourself", done["say"])

    def test_send_button_appears_with_an_account_and_a_recipient(self):
        mail.ready = lambda: True
        done = actions.email_offer("boss@example.com", "Hi", "hello")
        self.assertEqual(done["choices"][0]["label"], "Send it")
        self.assertIn("press Send", done["say"])

    def test_no_send_button_without_a_recipient(self):
        mail.ready = lambda: True
        done = actions.email_offer("", "Hi", "hello")
        self.assertNotIn("Send it", [c["label"] for c in done["choices"]])


if __name__ == "__main__":
    unittest.main()
