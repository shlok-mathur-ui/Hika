"""Tests for the Telegram connector. The network and the password store are
faked, so no real Telegram call is made and no real token is touched."""
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

import actions
import telegram

TOKEN = "123456789:ABCdefGHIjklMNOpqrSTUvwxYZ0123456789"


class FakeResp:
    def __init__(self, data):
        self._d = json.dumps(data).encode()

    def read(self, *a):
        return self._d

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class TelegramTest(unittest.TestCase):
    def setUp(self):
        self._store = {}
        self._dir = tempfile.TemporaryDirectory()
        telegram.SAVED = Path(self._dir.name) / "telegram.json"
        telegram._keep = lambda t: (self._store.__setitem__("t", t) if t else self._store.pop("t", None))
        telegram._token = lambda: self._store.get("t", "")
        self.updates = [{"message": {"chat": {"type": "private", "id": 55501234}}}]
        self.sent = []
        self.http_error = None

        def fake_urlopen(request, timeout=None):
            url = request.full_url
            if self.http_error:
                raise urllib.error.HTTPError(url, self.http_error, "no", {}, None)
            if "/getMe" in url:
                return FakeResp({"ok": True, "result": {"username": "myhika_bot"}})
            if "/getUpdates" in url:
                return FakeResp({"ok": True, "result": self.updates})
            if "/sendMessage" in url:
                self.sent.append(url)
                return FakeResp({"ok": True, "result": {}})
            return FakeResp({"ok": False, "description": "unknown"})

        telegram.urllib.request.urlopen = fake_urlopen

    def tearDown(self):
        self._dir.cleanup()

    def test_setup_finds_the_private_chat_and_keeps_the_token(self):
        out = telegram.save(TOKEN)
        self.assertTrue(out["ready"])
        self.assertEqual(out["who"], "@myhika_bot")
        self.assertNotIn("token", out)                     # never handed back
        self.assertEqual(self._store["t"], TOKEN)
        self.assertEqual(telegram._load()["chat"], 55501234)

    def test_a_token_that_isnt_one_is_refused(self):
        with self.assertRaises(telegram.TelegramError):
            telegram.save("not-a-token")

    def test_no_message_to_the_bot_yet_explains_what_to_do(self):
        self.updates = []
        with self.assertRaises(telegram.TelegramError) as caught:
            telegram.save(TOKEN)
        self.assertIn("send", str(caught.exception).lower())

    def test_a_bad_token_from_the_server_is_reported(self):
        self.http_error = 401
        with self.assertRaises(telegram.TelegramError) as caught:
            telegram.save(TOKEN)
        self.assertIn("token", str(caught.exception).lower())

    def test_send_posts_to_the_saved_chat(self):
        telegram.save(TOKEN)
        telegram.send("hello")
        self.assertEqual(len(self.sent), 1)
        self.assertIn("chat_id=55501234", self.sent[0])
        self.assertIn("text=hello", self.sent[0])

    def test_send_without_setup_is_refused(self):
        with self.assertRaises(telegram.TelegramError):
            telegram.send("hi")

    def test_remove_clears_everything(self):
        telegram.save(TOKEN)
        self.assertTrue(telegram.ready())
        self.assertFalse(telegram.remove()["ready"])
        self.assertFalse(telegram.ready())


class TelegramDispatchTest(unittest.TestCase):
    """The spoken/typed command asks first, then sends on approval."""

    def setUp(self):
        self._ready, self._send = telegram.ready, telegram.send
        self.sent = []
        telegram.ready = lambda: True
        telegram.send = lambda text: self.sent.append(text)

    def tearDown(self):
        telegram.ready, telegram.send = self._ready, self._send

    def test_it_asks_before_sending(self):
        done = actions.understand("send hello there on telegram")
        self.assertTrue(done.get("confirm"))
        self.assertEqual(done["choices"][0]["label"], "Send it")
        self.assertEqual(self.sent, [])                    # nothing sent yet

    def test_pressing_send_it_actually_sends(self):
        done = actions.understand("tell my telegram I'm on my way")
        actions.press(done["choices"][0]["id"])
        self.assertEqual(self.sent, ["I'm on my way"])

    def test_without_setup_it_asks_you_to_set_up(self):
        telegram.ready = lambda: False
        done = actions.understand("message me on telegram testing")
        self.assertIn("Set up Telegram", done["say"])
        self.assertEqual(self.sent, [])


if __name__ == "__main__":
    unittest.main()
