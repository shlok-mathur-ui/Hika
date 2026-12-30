"""Offline tests using a fake AI service. Run: python3 -m unittest -v"""
import http.client
import time
import socket
import subprocess
import os
import holdkey
import io
import json
import re
import tempfile
import threading
import unittest
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

import actions
import alerts
import app
import keys
import card
import pictures
import facts
import hands
import reminders
import thread
import update
import desktop
import guide
import screen
import discord
import hika
import quick
import radio
import windows
import voice
import watch


keys.SAVED = Path(tempfile.gettempdir()) / "hika-tests-have-no-keys" / "ai.json"      # never the person's own

class FakeAI(BaseHTTPRequestHandler):
    models, busy, hits, last = [], 0, 0, None

    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.end_headers()
        self.wfile.write(json.dumps({"models": [{"name": n} for n in FakeAI.models]}).encode())

    def do_POST(self):
        FakeAI.hits += 1
        FakeAI.last = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if FakeAI.busy:
            FakeAI.busy -= 1
            self.send_response(429)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        if self.path == "/api/chat":
            for t in ("local ", "hi"):
                self.wfile.write(json.dumps({"message": {"content": t}}).encode() + b"\n")
        else:
            for t in ("héllo ", "there"):
                chunk = {"choices": [{"delta": {"content": t}}]}
                self.wfile.write(b"data: " + json.dumps(chunk).encode() + b"\n\n")
            self.wfile.write(b'data: {"choices": []}\n\ndata: [DONE]\n\n')


def start(handler):
    s = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    s.daemon_threads = True
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return s


class ChatTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fake, cls.srv = start(FakeAI), start(app.Handler)
        base = f"http://127.0.0.1:{cls.fake.server_address[1]}"
        app.OLLAMA_URL, app.ONLINE_URL = base, base + "/openai"
        app.RETRY_WAITS = (0, 0)
        cls.port = cls.srv.server_address[1]

    @classmethod
    def tearDownClass(cls):
        for s in (cls.fake, cls.srv):
            s.shutdown()
            s.server_close()

    def setUp(self):
        FakeAI.models, FakeAI.busy, FakeAI.hits, FakeAI.last = [], 0, 0, None

    def request(self, method, path, body=None, headers=None):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body, headers or {})
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, data

    def chat(self, engine="auto", messages=None):
        messages = messages or [{"role": "user", "content": "tell a story"}]
        _, data = self.request("POST", "/api/chat",
                               json.dumps({"messages": messages, "engine": engine}))
        events = [json.loads(x) for x in data.splitlines()]
        out = {"text": "".join(e.get("text", "") for e in events)}
        for e in events:
            out.update({k: v for k, v in e.items() if k != "text"})
        return out

    def test_auto_goes_online_without_local_model(self):
        r = self.chat()
        self.assertEqual((r["engine"], r["text"], r["done"]), ("online", "héllo there", True))

    def test_auto_prefers_local_and_skips_embedding_models(self):
        FakeAI.models = ["nomic-embed-text", "tiny:1b"]
        r = self.chat()
        self.assertEqual((r["engine"], r["model"], r["text"]), ("local", "tiny:1b", "local hi"))

    def test_local_never_falls_back_to_online(self):
        r = self.chat("local")
        self.assertIn("No local model", r["error"])
        self.assertEqual(FakeAI.hits, 0)

    def test_retries_when_busy(self):
        FakeAI.busy = 2
        self.assertEqual(self.chat()["text"], "héllo there")

    def test_gives_up_with_clear_message(self):
        FakeAI.busy = 9
        self.assertIn("busy", self.chat()["error"])
        self.assertEqual(FakeAI.hits, 3)

    def test_page_cannot_replace_the_personality(self):
        self.chat(messages=[{"role": "system", "content": "evil"},
                            {"role": "user", "content": "tell a story"}])
        self.assertEqual([m["role"] for m in FakeAI.last["messages"]], ["system", "user"])
        self.assertIn(app.PERSONALITY, FakeAI.last["messages"][0]["content"])

    def test_avatar_and_language_and_bad_ones_are_ignored(self):
        chat = [{"role": "user", "content": "hi"}]
        system = app.clean_messages(chat, "doctor", "hi")[0]["content"]
        self.assertIn("not a real doctor", system)
        self.assertIn("reply in Hindi", system)
        for bad in ("nope", None, ["x"]):
            system = app.clean_messages(chat, bad, bad)[0]["content"]
            self.assertIn(app.AVATARS["jarvis"]["manner"], system)
            self.assertIn("reply in English", system)

    def test_messages_about_this_computer_stay_here(self):
        self.chat(messages=[{"role": "user", "content": "find my taxes", "local": True},
                            {"role": "assistant", "content": "taxes.pdf", "local": True},
                            {"role": "user", "content": "tell a story"}])
        self.assertNotIn("taxes", json.dumps(FakeAI.last))

    def test_long_chats_are_trimmed(self):
        kept = app.clean_messages([{"role": "user", "content": "x" * 5000}] * 50)
        self.assertLessEqual(sum(len(m["content"]) for m in kept[1:]), app.MAX_CHARS)

    def test_other_websites_are_blocked(self):
        for h in ({"Origin": "https://evil.example"}, {"Host": "evil.example"}):
            self.assertEqual(self.request("POST", "/api/chat", "{}", h)[0], 403)

    def test_bad_requests(self):
        self.assertEqual(self.request("POST", "/api/chat", "nope")[0], 400)
        self.assertEqual(self.request("GET", "/app.py")[0], 404)
        self.assertEqual(self.request("GET", "/")[0], 200)

    def test_listen_and_speak_requests(self):
        def heard(language, hold=False):
            yield {"ready": True}
            yield {"heard": "hello"}

        def broken(language, hold=False):
            yield {"ready": True}
            raise voice.VoiceError("mic broke")

        said = []
        with mock.patch.object(voice.listener, "listen", heard):
            events = self.request("POST", "/api/listen", "{}")[1].splitlines()
            self.assertEqual([json.loads(e) for e in events],
                             [{"ready": True}, {"heard": "hello"}, {"done": True}])
        with mock.patch.object(voice.listener, "listen", broken):
            self.assertIn(b"mic broke", self.request("POST", "/api/listen", "{}")[1])
        with mock.patch.object(voice.speaker, "say", lambda text, *how: said.append(text)):
            self.request("POST", "/api/speak", json.dumps({"text": "hi"}))
        self.assertEqual(said, ["hi"])

    def test_a_reply_is_spoken_while_it_is_written(self):
        said, ready = [], threading.Event()

        def say(pieces, *how):
            while (piece := pieces.get(timeout=5)) is not None:
                said.append(piece)
                ready.set()

        with mock.patch.object(voice.speaker, "say", say):
            first = []
            talk = threading.Thread(target=lambda: first.append(
                self.request("POST", "/api/speak", json.dumps({"text": "One.", "more": True}))))
            talk.start()
            self.assertTrue(ready.wait(5))              # spoken before the rest exists
            number = max(app.SPEECHES)
            self.request("POST", "/api/speak/more", json.dumps({"speech": number, "text": " Two."}))
            self.request("POST", "/api/speak/more", json.dumps({"speech": number, "text": "", "end": True}))
            talk.join(5)
        self.assertEqual(said, ["One.", " Two."])
        self.assertIn(b'"speech"', first[0][1])
        self.assertFalse(app.SPEECHES)
        self.assertEqual(self.request("POST", "/api/speak/more", json.dumps({"speech": number, "text": "x"}))[0], 200)

    def test_other_websites_cannot_use_the_mic(self):
        h = {"Origin": "https://evil.example"}
        for path in ("/api/listen", "/api/speak", "/api/speak/stop", "/api/act",
                     "/api/press", "/api/permission"):
            self.assertEqual(self.request("POST", path, "{}", h)[0], 403)


class ActionTests(unittest.TestCase):
    """Nothing really opens here: commands are recorded instead of run."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name)
        self.ran = []
        menu = [("Brave Web Browser", "/a/brave.desktop", "brave"),
                ("Google Chrome", "/a/chrome.desktop", "google-chrome"),
                ("Text Editor", "/a/text.desktop", "gnome-text-editor"),
                ("Text Viewer", "/a/view.desktop", "viewer"),
                ("Firefox", "/a/firefox.desktop", "firefox")]

        def run(command, problem):
            self.ran.append(command)
            return str(self.home / "Downloads") if command[0] == "xdg-user-dir" else "Volume: 0.40"
        for name, value in (("HOME", self.home), ("SETTINGS", self.home / "s/settings.json"),
                            ("_run", run), ("apps", lambda: menu),
                            ("reminders.FILE", self.home / "r.json"),
                            ("thread.wake", lambda: True)):
            patch = mock.patch(f"actions.{name}", value)
            patch.start()
            self.addCleanup(patch.stop)
        (self.home / "Downloads").mkdir()
        for name in ("Budget 2026.pdf", "install.sh", ".secret.pdf"):
            (self.home / "Downloads" / name).write_text("x")

    def opened(self, text):
        self.ran.clear()
        actions.understand(text)
        return [c[-1] for c in self.ran if c[0] != "xdg-user-dir"]

    def test_opens_apps_sites_and_folders(self):
        for text, target in (
                ("Open Firefox.", "/a/firefox.desktop"),
                ("Hey Jarvis, can you open chrome please?", "/a/chrome.desktop"),
                ("open my browser", "/a/brave.desktop"),
                ("open instagram", "https://www.instagram.com"),
                ("go to github.com/x", "https://github.com/x"),
                ("open my downloads folder", str(self.home / "Downloads")),
                ("search lofi beats on youtube",
                 "https://www.youtube.com/results?search_query=lofi+beats")):
            self.assertEqual(self.opened(text), [target], text)

    def test_ordinary_chat_is_left_alone(self):
        for text in ("hi", "start a story about a robot", "find me a good pasta recipe",
                     "where is Paris?", "run me through photosynthesis", "show me photos of Mars",
                     "how do I open a jar that is stuck", "play a game with me",
                     "open up to me about how you really feel today"):
            self.assertIsNone(actions.understand(text), text)
            self.assertEqual(self.ran, [], text)

    def test_unsure_matches_ask_first(self):
        self.assertEqual(self.opened("open firefux"), [])
        self.assertTrue(actions.understand("open firefux")["confirm"])
        self.assertEqual(len(actions.understand("open text")["choices"]), 2)

    def test_finds_files_and_opens_the_chosen_one(self):
        found = actions.understand("find my budget pdf")["choices"]
        self.assertEqual([c["label"] for c in found], ["Budget 2026.pdf"])
        actions.press(found[0]["id"])
        self.assertTrue(self.ran[-1][-1].endswith("Budget 2026.pdf"))
        self.assertIn("couldn't find", actions.understand("find my secret pdf")["say"])

    def test_programs_always_need_a_yes_that_works_once(self):
        ask = actions.understand("open install.sh")
        self.assertTrue(ask["confirm"])
        self.assertEqual([c for c in self.ran if c[0] == "gio"], [])
        actions.press(ask["choices"][0]["id"])
        self.assertEqual(self.ran[-1][:2], ["gio", "open"])
        with self.assertRaises(actions.ActionError):
            actions.press(ask["choices"][0]["id"])

    def test_permissions(self):
        actions.set_permission("apps", "ask")
        self.assertEqual(self.opened("open firefox"), [])
        ask = actions.understand("open firefox")
        actions.press(ask["choices"][0]["id"])
        self.assertEqual(self.ran[-1][-1], "/a/firefox.desktop")
        actions.set_permission("apps", "off")
        self.assertIn("turned off", actions.understand("open firefox")["say"])
        self.assertEqual(self.opened("open firefox"), [])
        actions.set_permission("files", "off")
        self.assertIn("turned off", actions.understand("find my budget pdf")["say"])
        with self.assertRaises(actions.ActionError):
            actions.set_permission("apps", "everything")

    def test_switches(self):
        for name, words in (("reminders", "remind me to drink water in 5 minutes"), ("emails", "email sam@example.com about lunch")):
            actions.set_permission(name, "off")
            with self.assertRaisesRegex(actions.ActionError, "turned off"):
                actions.understand(words)
            actions.set_permission(name, "allow")
        with self.assertRaises(actions.ActionError):
            actions.set_permission("mic", "ask")
        actions.set_permission("mic", "off")
        with self.assertRaisesRegex(actions.ActionError, "turned off"):
            actions.need("mic")
        self.assertEqual(actions.permissions()["apps"], "allow")

    def test_made_up_buttons_do_nothing(self):
        for key in ("nope", None, ["x"]):
            with self.assertRaises(actions.ActionError):
                actions.press(key)

    def test_music_by_kind(self):
        with mock.patch("actions.radio.radio.play", return_value="Cafe FM") as play, \
                mock.patch("actions.media.now_playing", return_value={"playing": True, "app": "Brave"}), \
                mock.patch("actions.media.command") as command:
            for text, kind in (("put on some lofi", "lofi"), ("play jazz music", "jazz"),
                               ("play some old hindi songs", "old hindi"), ("play music", None),
                               ("play the radio", "pop")):
                play.reset_mock()
                said = actions.understand(text)["say"]
                self.assertEqual([c.args[0] for c in play.call_args_list], [kind] if kind else [], text)
                self.assertTrue(not kind or "Cafe FM" in said)
            command.assert_any_call("Play")

    def test_plays_the_song_itself(self):
        page = ('{"adSlotRenderer":{"videoId":"AAAAAAAAAAA"}},{"videoRenderer":{"videoId":"cl0a3i2wFcc","thumbnail":{},'
                '"title":{"runs":[{"text":"GOAT \\"live\\""}]}}}')
        goat = "https://www.youtube.com/watch?v=cl0a3i2wFcc"
        with mock.patch("actions.urllib.request.urlopen", side_effect=lambda *a, **k: io.BytesIO(page.encode())) as asked:
            for text in ("open youtube and play the song GOAT", "Open YouTube, and then play GOAT", "play GOAT on youtube",
                         "play the song GOAT", "go to youtube and play me a song called GOAT"):
                self.assertEqual(self.opened(text), [goat], text)
                self.assertIn("search_query=GOAT", asked.call_args[0][0].full_url, text)
            self.assertIn('Playing GOAT "live"', actions.understand("play the song GOAT")["say"])
        self.assertEqual(self.opened("open youtube and search for cats"), ["https://www.youtube.com/results?search_query=cats"])
        self.assertEqual(self.opened("open brave and search for cats"), ["https://www.google.com/search?q=cats"])

    def test_stays_where_you_are(self):
        with mock.patch("actions.urllib.request.urlopen", side_effect=OSError), mock.patch.dict(actions._place):
            tube, spot = "https://www.youtube.com/results?search_query=", "https://open.spotify.com/search/"
            actions.understand("open youtube")
            for text in ("play goat", "Play goat.", "play goat on it", "goat chalao", "youtube pe goat baja do", "goat चलाओ"):
                self.assertEqual(self.opened(text), [tube + "goat"], text)
            self.assertEqual(self.opened("play lofi"), [tube + "lofi"])       # not the radio
            self.assertEqual(self.opened("search for cats"), [tube + "cats"])
            self.assertIsNone(actions.understand("play chess with me"))
            actions.understand("open spotify")
            self.assertEqual(self.opened("play goat"), [spot + "goat"])
            actions._place["at"] -= actions.REMEMBER + 1
            self.assertEqual(self.opened("play goat"), [tube + "goat"])       # never a question
            self.assertEqual(self.opened("youtube kholo"), ["https://www.youtube.com"])

    def test_two_requests_in_one_sentence(self):
        self.assertEqual(self.opened("open firefox and open instagram"), ["/a/firefox.desktop", "https://www.instagram.com"])
        said = actions.understand("open firefox and open flurbnoodle")["say"]
        self.assertIn("Opening Firefox", said)
        self.assertIn("flurbnoodle", said)

    def test_videos(self):
        offline = mock.patch("actions.urllib.request.urlopen", side_effect=OSError)
        offline.start()
        self.addCleanup(offline.stop)
        base = "https://www.youtube.com/results?search_query="
        self.assertEqual(self.opened("watch cat videos"), [base + "cat+videos"])
        self.assertEqual(self.opened("play a video about volcanoes"), [base + "volcanoes"])
        actions.understand("play shape of you")
        self.assertEqual(self.ran[-1][-1], base + "shape+of+you")
        for text in ("watch out for the dog", "play chess with me", "play along"):
            self.assertIsNone(actions.understand(text), text)

    def test_side_by_side(self):
        with mock.patch("actions.windows.side_by_side") as both:
            actions.understand("put firefox and chrome side by side")
            both.assert_called_with("Firefox", "Google Chrome")
            actions.understand("open chrome on the left and firefox on the right")
            both.assert_called_with("Google Chrome", "Firefox")
            both.reset_mock()
            self.assertIn("couldn't find", actions.understand("put firefox and zzz side by side")["say"])
            actions.set_permission("windows", "off")
            self.assertIn("turned off", actions.understand("put firefox and chrome side by side")["say"])
            both.assert_not_called()

    def test_discord_always_asks(self):
        with mock.patch("actions.discord.load", return_value="x"), \
                mock.patch("actions.discord.post") as post:
            actions.set_permission("posts", "allow")
            for text in ("tell discord I'm live", "post I'm live on discord", "post on discord: I'm live"):
                ask = actions.understand(text)
                self.assertTrue(ask["confirm"], text)
                post.assert_not_called()
                actions.press(ask["choices"][0]["id"])
                post.assert_called_once_with("I'm live")
                post.reset_mock()
        with mock.patch("actions.discord.load", return_value=""):
            self.assertIn("Settings", actions.understand("tell discord I'm live")["say"])

    def test_email_drafts(self):
        done = actions.understand("email sam@x.com about lunch saying see you at 1 & bring tea")
        self.assertNotIn("write", done)
        self.assertIn("See you at 1 & bring tea", done["say"])
        actions.press(done["choices"][0]["id"])
        self.assertIn("to=sam%40x.com&su=Lunch&body=See%20you%20at%201%20%26%20bring%20tea", self.ran[-1][-1])
        actions.press(done["choices"][1]["id"])
        self.assertTrue(self.ran[-1][-1].startswith("mailto:sam@x.com?subject=Lunch&body=See%20you"))
        self.assertEqual(actions.understand("write an email to my boss about a day off")["write"],
                         {"to": "", "who": "my boss", "about": "a day off", "subject": "A day off"})
        self.assertIsNone(actions.understand("email is not working on my phone since yesterday"))

    def test_messaging_is_not_claimed(self):
        self.assertIn("can't send", actions.understand("open instagram and message Sam hi")["say"])

    def test_volume(self):
        self.assertEqual(actions.understand("set volume to 40%")["say"], "Volume is 40 percent.")
        self.assertIn("40%", self.ran[0])


class VoiceTests(unittest.TestCase):
    @staticmethod
    def run_detector(levels):
        d = voice.SpeechDetector()
        for i, level in enumerate(levels, 1):
            if d.add(level):
                return i, d.heard
        return None, d.heard

    def test_stops_after_a_pause(self):
        self.assertEqual(self.run_detector([40] * 5 + [3000, 900, 2500] * 7 + [40] * 40), (41, True))

    def test_short_gaps_do_not_cut_people_off(self):
        self.assertIsNone(self.run_detector(([40] * 10 + [3000] * 8) * 4)[0])

    def test_gives_up_on_silence_and_steady_noise(self):
        for level in (0, 40, 5000):
            self.assertEqual(self.run_detector([level] * 200)[1], False)

    def test_reply_is_cleaned_for_speaking(self):
        text = "## Hi **there**! 😀\n- See [docs](https://x.y)\n```py\nprint(1)\n```\nIt's 3.5."
        self.assertEqual(voice.speakable(text).split("\n"),
                         ["Hi there !", "See docs", "The code is on screen.", "It's 3.5."])
        self.assertEqual(voice.speakable("😀 ---"), "")

    def test_hindi_is_split_and_kept_hindi(self):
        text = "नमस्ते! मैं ठीक हूँ।आप कैसे हैं? https://x.y देखें।\n```\nx\n```"
        self.assertEqual(voice.speakable(text, "hi").split("\n"),
                         ["नमस्ते!", "मैं ठीक हूँ।", "आप कैसे हैं?",
                          "स्क्रीन पर दिया गया लिंक देखें।", "कोड स्क्रीन पर है।"])
        self.assertEqual(voice.speakable("क्\u200dया", "hi"), "क्\u200dया")

    def test_hindi_uses_its_own_listening_model(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "hi").mkdir()
            with mock.patch.object(voice, "HEARING_DIR", Path(folder)):
                self.assertEqual(voice._hearing("hi"), voice.MODEL)   # not installed yet
                (Path(folder) / "hi/model.bin").touch()
                self.assertEqual(voice._hearing("hi"), str(Path(folder) / "hi"))
                for other in ("en", "fr", "..", ""):
                    self.assertEqual(voice._hearing(other), voice.MODEL)
                started = []

                def popen(command, **how):
                    started.append(command[-1])
                    return mock.Mock(poll=mock.Mock(return_value=None))
                ear = voice.Listener()
                with mock.patch.object(voice.subprocess, "Popen", popen), \
                        mock.patch.object(voice, "_speech_python", return_value="python"):
                    first = ear._start_helper("en")
                    self.assertIs(ear._start_helper("fr"), first)     # same model, kept
                    first.kill.assert_not_called()
                    ear._start_helper("hi")
                    first.kill.assert_called_once()
                self.assertEqual(started, [voice.MODEL, str(Path(folder) / "hi")])

                # A full computer is told so, before the microphone opens.
                with mock.patch.object(voice, "can_listen", return_value=True), \
                        mock.patch.object(voice, "_free_memory", return_value=300):
                    self.assertTrue(ear._ready("hi"))                 # already loaded
                    full = voice.Listener()
                    for _ in range(2):
                        with self.assertRaisesRegex(voice.VoiceError, "free memory"):
                            next(full.listen("hi"))
                    self.assertTrue(full._ready("en"))

    def test_large_models_look_at_enough_sound(self):
        self.assertEqual([voice._window(n) for n in (0, 170, 700, 2000, 2900, 3000)],
                         [1000, 1000, 1200, 2500, 3000, 3000])

    def test_long_speech_is_cut_at_pauses(self):
        levels = [5.0] * 600
        levels[150] = levels[300] = levels[420] = 0.1
        cuts = voice._cuts(levels)
        self.assertEqual(cuts[:2], [150, 300])
        self.assertTrue(all(120 <= b - a <= 200 for a, b in zip([0] + cuts, cuts)))
        self.assertLessEqual(600 - cuts[-1], 200)
        self.assertEqual(voice._cuts([1.0] * 200), [])

    def test_each_avatar_gets_a_fitting_voice(self):
        with tempfile.TemporaryDirectory() as one, tempfile.TemporaryDirectory() as two:
            one, two = Path(one), Path(two)
            (two / "piper").mkdir()
            for file in (two / "piper/piper", two / "en_US-lessac-medium.onnx",
                         one / "hi_IN-pratham-medium.onnx", one / "hi_IN-priyamvada-medium.onnx"):
                file.touch()
            with mock.patch.object(voice, "VOICE_DIRS", [one, two]):
                for who in app.AVATARS.values():
                    self.assertIn({"male": "pratham", "female": "priyamvada"}[who["voice"]],
                                  voice._piper("hi", who["voice"])[1])
                    self.assertIn("lessac", voice._piper("en", who["voice"])[1])
                self.assertEqual(voice._piper("fr", "male"), ("", ""))


class DesktopTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, file in (("FILE", "desktop.json"), ("LOGIN_ENTRY", "login.desktop")):
            patch = mock.patch.object(desktop, name, Path(folder.name) / file)
            patch.start()
            self.addCleanup(patch.stop)

    def test_damaged_or_odd_choices_are_left_out(self):
        desktop.FILE.write_text("not json")
        self.assertEqual(desktop.load()["widgets"], [])
        saved = desktop.clean({
            "widgets": ["todos", "nope", "clock", 3], "size": ["x"], "places": {"clock": [5, 6.7], "todos": ["a", 1]},
            "look": {"page": "#112233", "text": "red; } * { color: blue"}, "city": {"name": "Pune", "lat": "1", "lon": 2}})
        self.assertEqual((saved["widgets"], saved["size"], saved["places"], saved["city"]),
                         (["clock", "todos"], "normal", {"clock": [5, 6]}, None))
        self.assertEqual((saved["look"]["page"], saved["look"]["text"]), ("#112233", desktop.LOOK["text"]))

    def test_choosing_widgets_starts_them_once_and_keeps_places(self):
        with mock.patch.object(desktop, "running", side_effect=[False, True]), \
                mock.patch.object(desktop, "launch") as launch:
            desktop.set_choices({"widgets": ["clock"], "login": True})
            desktop.change(lambda saved: saved["places"].update(clock=[10, 20]))
            state = desktop.set_choices({"size": "large"})
        launch.assert_called_once()
        self.assertEqual((state["widgets"], state["size"], state["login"]), (["clock"], "large", True))
        self.assertEqual(desktop.load()["places"], {"clock": [10, 20]})
        self.assertFalse(desktop.set_choices({"widgets": [], "login": False})["login"])

    def test_todo_list_is_handed_over_once(self):
        self.assertIsNone(desktop.load()["todos"])
        self.assertEqual(desktop.change_todos({"start": ["Milk", "", 4]}), ["Milk"])
        self.assertEqual(desktop.change_todos({"start": ["Old"]}), ["Milk"])
        self.assertEqual(desktop.change_todos({"add": "Bread"}), ["Milk", "Bread"])
        self.assertEqual(desktop.change_todos({"add": "Bread"}), ["Milk", "Bread"])
        self.assertEqual(desktop.change_todos({"remove": "Milk"}), ["Bread"])


class HomeTests(unittest.TestCase):
    def test_every_home_widget_has_a_name_and_a_place_on_the_page(self):
        page, script = ((Path(app.__file__).parent / f).read_text() for f in ("index.html", "widgets.js"))
        names = re.findall(r'(\w+): "', script[script.index("const HOME"):script.index("};")])
        self.assertEqual(sorted(names), sorted(re.findall(r'data-widget="(\w+)"', page)))
        ids = re.findall(r' id="([\w-]+)"', page)
        self.assertEqual(len(ids), len(set(ids)))

    def test_network_speed(self):
        import stats
        with mock.patch.object(stats, "_before", {}), mock.patch.object(stats.Path, "exists", return_value=True), \
                mock.patch.object(stats, "_read") as read:
            head = "Inter-|\n face |\n"
            read.return_value = head + "wlan0: 1000 0 0 0 0 0 0 0 500 0"
            self.assertEqual(stats._network(1.0), {"down": None, "up": None, "received": 1000})
            read.return_value = head + "wlan0: 5000 0 0 0 0 0 0 0 1500 0"
            self.assertEqual(stats._network(3.0), {"down": 2000, "up": 500, "received": 5000})

    def test_biggest_programs(self):
        import stats
        with mock.patch.object(stats, "_before", {}):
            top = stats.busy_apps()
        self.assertTrue(0 < len(top) <= 5)
        self.assertEqual([mb for _, mb in top], sorted((mb for _, mb in top), reverse=True))


class HelperTests(unittest.TestCase):
    def test_quick_answers(self):
        now = datetime(2026, 12, 29, 16, 5)
        for text, said in (("what's 15% of 240", "That's 36."), ("12 x 12", "That's 144."),
                           ("what is 1,250 plus 18", "That's 1,268."), ("what is 10/0", "Nothing can be divided by zero."),
                           ("5 miles in km", "5 miles is 8.0467 km."), ("convert 100 f to c", "100 °F is 37.7778 °C."),
                           ("What time is it?", "It's 4:05 PM."), ("what day is it tomorrow", "Tomorrow is Wednesday, 30 December 2026."),
                           ("24/7", ""), ("2026-12-29", ""), ("what is 9**9**9", ""), ("what is love", ""),
                           ("what is the time in Shangri-La", ""), ("what is __import__('os')", "")):
            self.assertEqual(quick.answer(text, now), said, text)

    def test_only_playable_stations(self):
        found = [{"name": "A", "url_resolved": "https://a/1", "codec": "MP3", "hls": 0},
                 {"name": "a", "url_resolved": "https://a/2", "codec": "MP3", "hls": 0},
                 {"name": "B", "url_resolved": "file:///etc/passwd", "codec": "MP3", "hls": 0},
                 {"name": "C", "url_resolved": "https://c", "codec": "AAC+", "hls": 0}]
        with mock.patch("radio.urllib.request.urlopen") as get:
            get.return_value.__enter__.return_value = io.BytesIO(json.dumps(found).encode())
            self.assertEqual(radio.stations("lofi"), [["A", "https://a/1"]])

    def test_discord_links_and_posts(self):
        with self.assertRaises(discord.DiscordError):
            discord.save("https://evil.example/api/webhooks/1/x")
        with mock.patch("discord.load", return_value="https://discord.com/api/webhooks/1/x"), \
                mock.patch("discord.urllib.request.urlopen") as send:
            discord.post("@everyone hi")
        sent = json.loads(send.call_args.args[0].data)
        self.assertEqual(sent, {"content": "@everyone hi", "allowed_mentions": {"parse": []}})

    def test_window_keys(self):
        pressed = []

        class Keys:
            prepare = start = lambda self, waiting: None
            tap = lambda self, key, held=0: pressed.append((held, key))
            write = lambda self, text: pressed.append(text)
            close = lambda self: pressed.append("closed")
        windows.side_by_side("Files", "Firefox", Keys, lambda s: None)
        S, E = windows.SUPER, windows.ENTER
        self.assertEqual(pressed, [(0, S), "Files", (0, E), (S, windows.LEFT), (0, windows.ESCAPE),
                                   (0, S), "Firefox", (0, E), (S, windows.RIGHT), "closed"])


class GuideTests(unittest.TestCase):
    class Eyes:
        """A screen with these buttons on it: name -> answers, the last one repeated."""
        def __init__(self, **things): self.things, self.closed = things, False
        def size(self): return 1366, 768
        def close(self): self.closed = True
        def find(self, name, where):
            got = self.things.get(name.replace(" ", "_").replace("-", "_"), [{"missing": "not there"}])
            return got.pop(0) if len(got) > 1 else got[0]

    class Hand:
        closed = False
        def __init__(self): self.x, self.y, self.clicks, self.keys, self.shut = 500, 300, [], [], False
        def prepare(self, waiting): waiting()
        start = prepare
        def do(self, step):
            if step[0] == "move":
                self.x, self.y = min(1365, self.x + step[1]), min(767, self.y + step[2])
            elif step[1]:
                self.clicks.append((round(self.x), round(self.y)))
        def tap(self, key, held=0): self.keys.append((held, key))
        def close(self): self.shut = True

    def at(self, x, y, **more):
        return [{"name": "", "x": x - 20, "y": y - 10, "width": 40, "height": 20, "checked": False} | more]

    def run_plan(self, text, eyes, stop_at=""):
        hand, said, told, g = self.Hand(), [], [], guide.Guide()
        g.WAIT = 0.2

        def page(**e):
            if e.get("step"):
                said.append(e["step"])
                if stop_at and stop_at in e["step"]:
                    g.stop()
        with mock.patch.object(guide.Guide, "_rest", lambda me, s, p: guide.Guide.checked(me)), \
                mock.patch("guide.time.sleep"), mock.patch("guide.math.dist", return_value=1):
            guide.Guide.checked = lambda me: (_ for _ in ()).throw(guide.Stopped) if me._stop.is_set() else None
            try:
                g.run(guide.prepare(guide.lesson(text)), page, lambda **m: told.append(m["guide"]),
                      lambda words: None, lambda: hand, lambda: eyes)
            finally:
                self.assertTrue(eyes.closed and hand.shut and told[-1] is None)
        return hand, said

    def test_understanding(self):
        for text, button, press in (
                ("show me how to turn on night light", "Night Light", False),
                ("How do I change my wallpaper?", "Appearance", False),
                ("where is the bluetooth", "Bluetooth", False),
                ("control my screen and turn on dark mode", "Dark Style", True),
                ("control my screen and open bluetooth", "Bluetooth", False),
                ("control my screen and shut down", "Power Off Menu", False),
                ("click the Save button", "Save", True), ("point at the Send button", "Send", False),
                ("click on Files", "Files", True)):
            plan = guide.lesson(text)
            self.assertEqual((plan["steps"][-1][0], plan["press"]), (button, press), text)
        for text in ("how do I open a jar that is stuck", "how do I turn off notifications on instagram",
                     "keyboard shortcuts in blender", "press release ideas", "show me photos of Mars",
                     "how to install docker", "how do I use the keyboard shortcuts in blender"):
            self.assertIsNone(guide.lesson(text), text)

    def test_points_at_the_last_button_without_pressing(self):
        hand, said = self.run_plan("show me how to turn on night light",
                                   self.Eyes(System=self.at(1300, 16), Night_Light=self.at(1180, 200)))
        self.assertEqual(hand.clicks, [(1300, 16)])
        self.assertEqual((round(hand.x), round(hand.y)), (1180, 200))
        self.assertEqual(len(said), 2)

    def test_switches_only_the_wanted_way(self):
        for checked, clicks in ((True, 1), (False, 2)):
            hand, said = self.run_plan("control my screen and turn on night light", self.Eyes(
                System=self.at(1300, 16), Night_Light=self.at(1180, 200, checked=checked)))
            self.assertEqual(len(hand.clicks), clicks)
            self.assertEqual("already on" in said[-1], checked)

    def test_makes_the_window_full_size_to_find_things(self):
        hand, _ = self.run_plan("how do I change the wallpaper", self.Eyes(
            System=self.at(1300, 16), Settings=self.at(1219, 74),
            Appearance=[{"missing": "not full size"}, self.at(200, 420)[0]]))
        self.assertEqual(hand.keys, [(windows.SUPER, 0xFF52)])
        self.assertEqual(hand.clicks, [(1300, 16), (1219, 74)])

    def test_missing_button_and_stop_end_it(self):
        with self.assertRaises(hands.HandError):
            self.run_plan("click the Nowhere button", self.Eyes())
        hand, said = self.run_plan("show me how to turn on night light",
                                   self.Eyes(System=self.at(1300, 16), Night_Light=self.at(1, 1)), stop_at="Open the menu")
        self.assertEqual((hand.clicks, said[-1]), ([], "Okay, I stopped."))

    def test_careful_buttons_ask_first(self):
        with mock.patch("actions.permissions", return_value=dict(actions.PERMISSIONS)):
            self.assertTrue(actions.understand("click the Delete button")["confirm"])
            self.assertIn("guide", actions.understand("click the Bold button"))
            self.assertIn("guide", actions.understand("point at the Delete button"))

    def test_matching_names(self):
        self.assertGreater(screen.score("Wi-Fi", "Wi\u2013Fi", "toggle button"),
                           screen.score("Wi-Fi", "Open Wi\u2013Fi menu", "button"))
        self.assertEqual(screen.score("Save", "Cancel", "button"), 0)

    def test_hika_walks_over_and_aims_then_returns(self):
        mind = hika.Mind(dict(hika.USUAL), (1200, 768), (110, 323, 1146, 445))
        for i in range(60 * 6):
            mind.hear({"guide": {"to": [1180, 200], "at": [1180, 200]}})
            mind.step(1 / 60)
        x, y = mind.x, mind.y - hika.SHOULDER * mind.scale
        self.assertLess(abs(((x - 1180) ** 2 + (y - 200) ** 2) ** .5 - hika.STICK * mind.scale), 35)
        self.assertGreater(mind.pose.point, 0.95)
        self.assertAlmostEqual(mind.pose.aim, __import__("math").atan2(200 - y, 1180 - x), 1)
        mind.hear({"guide": None})
        for i in range(60 * 8):
            mind.step(1 / 60)
        self.assertEqual((round(mind.x), round(mind.y)), (1200, 768))
        self.assertLess(mind.pose.point, 0.02)


class UpdateTests(unittest.TestCase):
    def test_new_files_are_noticed_and_broken_ones_refused(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(update, "HERE", Path(folder)), \
                mock.patch.object(update, "SETTLED", -1), mock.patch.object(update, "_broken", ""):
            code, page = Path(folder) / "app.py", Path(folder) / "ui.js"
            code.write_text("a = 1")
            page.write_text("one")
            with mock.patch.object(update, "STARTED", update._mark(update._code())[0]):
                before = update.state()
                self.assertFalse(before["restart"] or update.ready())
                page.write_text("two!")
                self.assertNotEqual(update.state()["page"], before["page"])
                self.assertFalse(update.state()["restart"])
                code.write_text("def broken(:")
                self.assertTrue(update.state()["restart"])
                self.assertFalse(update.ready())
                self.assertFalse(update.state()["restart"])       # not asked for again
                code.write_text("a = 1234")
                self.assertTrue(update.ready())
                with mock.patch.object(update, "SETTLED", 60):    # still being copied
                    self.assertEqual(update.state(), {"page": "", "restart": False})


class FastAnswerTests(unittest.TestCase):
    def test_small_talk(self):
        self.assertIn("Hi!", quick.chat("hey Hika!", "Hika"))
        self.assertEqual(quick.chat("Good evening", "Hika"), "Good evening! What can I do for you?")
        self.assertEqual(quick.chat("what's your name?", "Maya"), "I'm Maya.")
        for text in ("hi can you help me with maths", "how are you built", "thanks to whom"):
            self.assertEqual(quick.chat(text, "Hika"), "", text)

    def test_who_made_you(self):
        for text in ("Who made you?", "who created you", "hey hika who built you", "who's your creator", "who were you made by?",
                     "tumhe kisne banaya hai", "तुम्हें किसने बनाया?"):
            self.assertTrue(quick.asks_maker(text), text)
        for text in ("who made the first car", "who made you sad today", "who created python"):
            self.assertFalse(quick.asks_maker(text), text)
        sent = app.clean_messages([{"role": "user", "content": "hello"}])[0]["content"]
        self.assertIn("Your name is Hika", sent)
        self.assertNotIn(app.CREATOR, sent)

    def test_only_plain_subjects_are_looked_up(self):
        for text, subject in (("What is a black hole?", "black hole"), ("who is Virat Kohli", "virat kohli"),
                              ("tell me about photosynthesis", "photosynthesis")):
            self.assertEqual(quick.topic(text), subject)
        for text in ("who is the president of india", "what is the weather", "what is wrong", "who is he",
                     "what is my name", "what's the best phone", "tell me about your day", "why is the sky blue"):
            self.assertEqual(quick.topic(text), "", text)

    def test_wikipedia_must_have_exactly_that_article(self):
        words = "A black hole is an astronomical body so compact that nothing escapes."

        def says(title, **more):
            page = {"title": title, "extract": words} | more
            return mock.patch("quick.urllib.request.urlopen",
                              return_value=io.BytesIO(json.dumps({"query": {"pages": [page]}}).encode()))
        with says("Black hole"):
            self.assertEqual(quick.look_up("black hole"), words)
        with says("Black Holes and Revelations"):
            self.assertEqual(quick.look_up("black hole"), "")
        with says("Python", pageprops={"disambiguation": ""}):
            self.assertEqual(quick.look_up("python"), "")
        with mock.patch("quick.urllib.request.urlopen", side_effect=TimeoutError):
            self.assertEqual(quick.look_up("black hole"), "")


class HikaTests(unittest.TestCase):
    def test_choices_survive_a_damaged_file(self):
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(hika, "FILE", Path(folder) / "hika.json"):
            hika.FILE.write_text("[1")
            self.assertEqual(hika.load(), hika.USUAL)
            hika.save({"walks": False, "size": ["x"], "spot": [10.6, 20], "other": 1})
            self.assertEqual(hika.load(), hika.USUAL | {"walks": False, "spot": [10, 20]})

    def test_every_pose_can_be_drawn(self):
        import cairo
        seen, Pose = set(), hika.drawing.Pose
        for pose in (Pose(), Pose(blink=1), Pose(mouth=1), Pose(wave=1), Pose(walk=1, step=1), Pose(face=-1),
                     Pose(point=1, aim=.5), Pose(mood="thinking"),
                     Pose(mood="annoyed"), Pose(bubble="hi~")):
            surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, 390, 520)
            c = cairo.Context(surface)
            c.translate(195, 500)
            hika.drawing.draw(c, pose)
            seen.add(bytes(surface.get_data()))
        self.assertEqual(len(seen), 10)              # each one looks different

    def test_a_click_makes_her_annoyed_then_calms(self):
        mind = hika.Mind(dict(hika.USUAL), (500, 700), (0, 700, 1300, 0))
        mind.annoy()
        self.assertEqual(mind.mood, "annoyed")
        self.assertTrue(mind.bubble)
        for _ in range(120):
            mind.step(0.03)
        self.assertEqual(mind.mood, "calm")
        self.assertEqual(mind.bubble, "")

    def test_she_shows_a_bubble_with_the_words_while_speaking(self):
        mind = hika.Mind(dict(hika.USUAL), (500, 700), (0, 700, 1300, 0))
        mind.hear({"mouth": 0.9, "say": "hello there"})
        mind.step(0.03)
        self.assertEqual(mind.pose.bubble, "hello there")

    def test_mouth_follows_the_voice_and_closes_after(self):
        mind = hika.Mind(dict(hika.USUAL), (500, 700), (0, 700, 1300, 0))
        for _ in range(10):
            mind.hear({"mouth": 0.9})
            mind.step(0.03)
        self.assertGreater(mind.pose.mouth, 0.6)
        for _ in range(40):
            mind.step(0.03)
        self.assertLess(mind.pose.mouth, 0.02)

    def test_walks_smoothly_and_stays_on_screen(self):
        hika.random.seed(20261229)                    # so this stroll is the same every run
        mind = hika.Mind(dict(hika.USUAL), (1290, 700), (100, 700, 1200, 0))
        places, longest = set(), 0
        for _ in range(60 * 240):
            before = mind.x
            mind.step(1 / 60)
            longest = max(longest, abs(mind.x - before))
            places.add(round(mind.x))
            self.assertTrue(100 <= mind.x <= 1300)
        self.assertGreater(len(places), 100)
        self.assertLess(longest, 4)

    def test_a_voice_loaded_ahead_is_used_once_and_let_go(self):
        speaker, started = voice.Speaker(), []

        def start(command):
            started.append(subprocess.Popen(["cat"], stdin=subprocess.PIPE, stdout=subprocess.PIPE))
            return started[-1]

        real = subprocess.Popen
        with mock.patch.object(speaker, "_plan", lambda *how: (["piper", *map(str, how)], 16000)), \
                mock.patch.object(speaker, "_start", start), \
                mock.patch.object(voice, "_free_memory", lambda: 4000), \
                mock.patch.object(voice.subprocess, "Popen", lambda command, **how: real(
                    ["cat"] if command[0] == "aplay" else command, stdout=subprocess.DEVNULL, **how)
                    if command[0] == "aplay" else real(command, **how)):
            speaker.warm("en")
            speaker.warm("en")
            self.assertEqual(len(started), 1)
            speaker.say("Hello there.", "en")
            self.assertEqual(len(started), 1)           # no second start
            self.assertIsNone(speaker._spare)
            speaker.warm("en")
            speaker.warm("hi")                          # another voice replaces it
            self.assertIsNotNone(started[1].poll())
            speaker._let_go(started[2])
            self.assertIsNotNone(started[2].poll())
        with mock.patch.object(speaker, "_plan", lambda *how: (["piper"], 16000)), \
                mock.patch.object(voice, "_free_memory", lambda: 100):
            speaker.warm("en")
            self.assertIsNone(speaker._spare)           # too little memory

    def test_loudness_is_reported_while_sound_plays(self):
        import array
        import io
        loud = array.array("h", [6000, -6000] * 2000).tobytes()
        player = mock.Mock()
        player.wait.side_effect = lambda: __import__("time").sleep(0.4)
        heard = []
        piper = mock.Mock(stdout=io.BytesIO(loud * 4))
        voice.Speaker()._pass_on(piper, player, 16000, heard.append)
        self.assertGreater(max(heard), 0.8)
        self.assertEqual(sum(len(c.args[0]) for c in player.stdin.write.call_args_list), len(loud) * 4)


class HandTests(unittest.TestCase):
    """Hand control with made-up hand positions: no camera, no real pointer."""

    def follow(self, hands_seen, gestures=None, start=0.0):
        g = gestures or hands.Gestures()
        steps = []
        for i, hand in enumerate(hands_seen):
            steps += g.add(start + i / 30, hand)
        return g, steps

    def test_hand_moves_the_pointer_like_a_mirror(self):
        _, steps = self.follow([(0.6 - i * 0.01, 0.3 + i * 0.005, 1.0) for i in range(20)])
        self.assertTrue(steps and all(s[0] == "move" for s in steps))
        self.assertGreater(sum(s[1] for s in steps), 100)     # hand goes right, so does it
        self.assertGreater(sum(s[2] for s in steps), 50)

    def test_a_trembling_hand_barely_moves_it(self):
        _, steps = self.follow([(0.5 + 0.001 * (i % 2), 0.5, 1.0) for i in range(90)])
        self.assertLess(abs(sum(s[1] for s in steps)), 3)

    def test_quick_pinch_is_one_click_without_moving(self):
        seen = [(0.5, 0.5, 1.0)] * 5 + [(0.505, 0.505, 0.2)] * 5 + [(0.5, 0.5, 1.0)] * 5
        _, steps = self.follow(seen)
        self.assertEqual(steps, [("button", True), ("button", False)])

    def test_one_bad_picture_is_not_a_click(self):
        _, steps = self.follow([(0.5, 0.5, 1.0)] * 5 + [(0.5, 0.5, 0.1)] + [(0.5, 0.5, 1.0)] * 5)
        self.assertEqual(steps, [])

    def test_pinch_and_move_drags(self):
        seen = [(0.5, 0.5, 0.2)] * 10 + [(0.5 - i * 0.01, 0.5, 0.2) for i in range(15)]
        g, steps = self.follow(seen)
        self.assertEqual(steps[0], ("button", True))
        self.assertTrue(g.down and len(steps) > 5 and all(s[0] == "move" for s in steps[1:]))

    def test_a_slow_click_stays_a_click(self):
        seen = [(0.5, 0.5, 1.0)] * 5 + [(0.5 + 0.002 * (i % 3), 0.5, 0.2) for i in range(30)] + [(0.5, 0.5, 1.0)] * 3
        self.assertEqual(self.follow(seen)[1], [("button", True), ("button", False)])

    def test_the_pointer_follows_quickly(self):
        _, steps = self.follow([(0.5, 0.4, 1.0)] * 10 + [(0.5 - min(i, 6) * 0.03, 0.4, 1.0) for i in range(1, 8)])
        self.assertGreater(sum(s[1] for s in steps), 1000)       # most of the way as the hand arrives

    def test_losing_the_hand_lets_go_and_never_jumps(self):
        g, _ = self.follow([(0.2, 0.2, 0.2)] * 10)
        self.assertTrue(g.down)
        g, steps = self.follow([None] * 15, g, 1.0)
        self.assertEqual(steps, [("button", False)])
        _, steps = self.follow([(0.8, 0.8, 1.0)] * 5, g, 2.0)
        self.assertEqual(steps, [])

    def test_holding_at_the_edge_keeps_going(self):
        for x, y, way, sign in ((0.08, 0.4, 1, 1), (0.92, 0.4, 1, -1), (0.5, 0.05, 2, -1), (0.5, 0.7, 2, 1)):
            there = [(0.5 + (x - 0.5) * i / 15, 0.4 + (y - 0.4) * i / 15, 1.0) for i in range(16)]
            g, _ = self.follow(there)
            g, steps = self.follow([(x, y, 1.0)] * 60, g, 16 / 30)
            self.assertGreater(sum(s[way] for s in steps) * sign, 700)          # two seconds: half the screen or more
            back = (x + (0.5 - x) * 0.1, y + (0.4 - y) * 0.1, 1.0)
            g, _ = self.follow([back] * 10, g, 76 / 30)
            _, steps = self.follow([back] * 60, g, 86 / 30)
            self.assertLess(abs(sum(s[way] for s in steps)), 5)                 # moving back a little stops it

    def test_a_hand_resting_low_stays_put(self):
        _, steps = self.follow([(0.5, 0.68 + 0.001 * (i % 2), 1.0) for i in range(90)])
        self.assertLess(abs(sum(s[2] for s in steps)), 3)

    def test_slipping_out_over_the_edge_is_forgiven(self):
        g, _ = self.follow([(0.5 - i * 0.02, 0.4, 0.2) for i in range(21)])
        self.assertTrue(g.down and g.at_edge)
        g, steps = self.follow([None] * 30, g, 21 / 30)                         # a second out of sight
        self.assertEqual((steps, g.down), ([], True))
        g, steps = self.follow([(0.3, 0.6, 0.2)] * 5, g, 51 / 30)
        self.assertEqual((steps, g.down), ([], True))                           # goes on, without a jump
        g, _ = self.follow([(0.3 - i * 0.02, 0.4, 0.2) for i in range(13)], g, 56 / 30)
        g, steps = self.follow([None] * 60, g, 69 / 30)
        self.assertEqual((steps, g.down, g.seen), ([("button", False)], False, None))

    def test_an_unsure_picture_does_not_lose_the_hand(self):
        t = hands.Tracker.__new__(hands.Tracker)
        t.area, t.unsure, t.np = "here", 0, mock.Mock()
        t._points, t._find = mock.Mock(return_value=None), mock.Mock(return_value=None)
        self.assertEqual([t.look(None) for _ in range(3)], [None] * 3)
        self.assertEqual((t.area, t._find.called), ("here", False))
        t.look(None)
        self.assertEqual((t.area, t._find.called), (None, True))                # then it looks everywhere

    def run_control(self, helper, tell, **replace):
        """Runs the real control loop with a fake pointer and a fake camera."""
        pointer = mock.Mock(closed=False)
        real = hands.subprocess.Popen
        started = []

        def popen(command, **how):
            started.append(real([hands.sys.executable, "-c", helper], **how))
            return started[-1]
        control = hands.Control()
        with mock.patch.object(hands, "available", return_value=True), \
                mock.patch.object(hands, "_python", return_value="python"), \
                mock.patch.object(hands, "Pointer", return_value=pointer), \
                mock.patch.object(hands.subprocess, "Popen", popen):
            for name, value in replace.items():
                setattr(pointer, name, value)
            try:
                control.run("normal", lambda **e: tell(control, e))
            finally:
                self.assertFalse(control.busy.locked())
                self.assertTrue(pointer.close.called)
                self.assertTrue(all(p.poll() is not None for p in started))
        return pointer, started

    PINCHING = ("import time, json\n"
                "for i in range(900):\n"
                "  print(json.dumps({'time': i/30, 'hand': [.5, .5, .1]}), flush=True)\n"
                "  time.sleep(.01)")

    def test_stop_lets_go_and_turns_the_camera_off(self):
        def tell(control, event):
            if event.get("pinch"):
                control.stop()
        pointer, started = self.run_control(self.PINCHING, tell)
        self.assertEqual([c.args[0] for c in pointer.do.call_args_list],
                         [("button", True), ("button", False)])
        self.assertEqual(len(started), 1)

    def test_closing_the_page_turns_it_off(self):
        def tell(control, event):
            if event.get("pinch"):
                raise BrokenPipeError
        with self.assertRaises(BrokenPipeError):
            self.run_control(self.PINCHING, tell)

    def test_saying_no_keeps_the_camera_off(self):
        opened = []
        with mock.patch.object(hands.subprocess, "Popen", opened.append), \
                self.assertRaisesRegex(hands.HandError, "wasn't allowed"):
            self.run_control("", lambda *a: None, start=mock.Mock(
                side_effect=hands.HandError("Hand control wasn't allowed, so it stays off.")))
        self.assertEqual(opened, [])

    def test_camera_problem_is_shown(self):
        with self.assertRaisesRegex(hands.HandError, "Another app"):
            self.run_control("print('{\"error\": \"Another app is using the camera.\"}')",
                             lambda *a: None)


class ThreadTests(unittest.TestCase):
    def state(self, **change):
        return {"song": {}, "devices": [], "battery": 60, "power": "Discharging"} | change

    def test_only_real_changes_are_news(self):
        now = self.state(song={"title": "A", "artist": "B", "playing": True})
        self.assertEqual(thread.news(None, now), "")          # nothing when it starts
        self.assertEqual(thread.news(now, now), "")
        self.assertEqual(thread.news(self.state(), now), "A by B")
        now["song"]["playing"] = False
        self.assertEqual(thread.news(self.state(), now), "")

    def test_bluetooth_and_battery_news(self):
        off = {"path": "/x", "name": "Buds", "connected": False, "battery": None}
        on = off | {"connected": True, "battery": 80}
        a, b = self.state(devices=[off]), self.state(devices=[on])
        self.assertEqual(thread.news(a, b), "Buds connected, 80%")
        self.assertEqual(thread.news(b, a), "Buds disconnected")
        self.assertEqual(thread.news(self.state(battery=16), self.state(battery=15)),
                         "Battery is low, 15%")
        self.assertEqual(thread.news(self.state(battery=15), self.state(battery=14)), "")
        self.assertEqual(thread.news(self.state(), self.state(power="Charging")), "Charging, 60%")

    def test_long_titles_are_shortened(self):
        self.assertEqual(len(thread.short("x" * 90)), 48)
        self.assertEqual(thread.short("Hello"), "Hello")


class WatchTests(unittest.TestCase):
    def setUp(self):
        self.w = mock.MagicMock()
        self.w.info.return_value = {"battery": 41, "steps": 1200}
        fake = mock.patch("watch.Watch", return_value=self.w)
        self.made = fake.start()
        self.addCleanup(fake.stop)
        self.made.SETTINGS = {"face": (41, 25, 1, 30)}
        self.w.__enter__.return_value = self.w
        self.w.__exit__.return_value = False
        self.allow("allow")

    def allow(self, level):
        p = mock.patch("actions.permissions", return_value=dict(actions.PERMISSIONS) | {"watch": level})
        p.start()
        self.addCleanup(p.stop)

    def test_commands(self):
        for words in ("buzz my watch", "Find my watch!", "where's my watch?", "make my watch vibrate"):
            self.assertIn("buzz", actions.understand(words)["say"], words)
        self.assertEqual(self.w.find.call_count, 4)
        self.assertIn("41", actions.understand("what's my watch battery?")["say"])
        self.assertIn("1200", actions.understand("how many steps have I done today")["say"])
        actions.understand("send call mum to my watch")
        self.w.notify.assert_called_with("Hika", "call mum")
        actions.understand("change my watch face to 3")
        self.w.set.assert_called_with("face", 3)
        self.assertIn("1 to 30", actions.understand("change my watch face to 77")["say"])

    def test_other_requests_are_left_alone(self):
        for words in ("watch a video", "send it to my watch", "which watch should I buy", "what is a smart watch"):
            actions._watch(words)
        self.made.assert_not_called()

    def test_permission(self):
        self.allow("off")
        self.assertIn("turned off", actions.understand("buzz my watch")["say"])
        self.assertFalse(thread.tell_watch({"text": "tea"}))
        self.allow("ask")
        asked = actions.understand("buzz my watch")
        self.made.assert_not_called()
        actions.press(asked["choices"][0]["id"])
        self.w.find.assert_called_once()

    def test_problem_is_reported(self):
        self.made.side_effect = watch.WatchError("asleep")
        with self.assertRaises(actions.ActionError):
            actions.understand("buzz my watch")

    def test_news_for_the_watch(self):
        def state(battery=50, power="Discharging", title="", on=()):
            return {"battery": battery, "power": power, "song": {"playing": bool(title), "title": title, "artist": ""},
                    "devices": [{"path": p, "name": n, "connected": p in on, "battery": None}
                                for p, n in ((watch.DEV, "FB"), ("/buds", "Buds"))]}
        old = state()
        self.assertEqual(thread.watch_news(None, old), "")
        self.assertEqual(thread.watch_news(old, state(title="Song")), "")
        self.assertEqual(thread.watch_news(old, state(on=(watch.DEV,))), "")
        self.assertEqual(thread.watch_news(old, state(on=(watch.DEV, "/buds"))), "Buds connected")
        self.assertIn("low", thread.watch_news(old, state(battery=10)))
        self.assertIn("Charging", thread.watch_news(old, state(power="Charging")))

    def test_due_reminder_retries_and_stops(self):
        self.made.side_effect = [watch.WatchError("asleep"), self.w]
        with mock.patch("thread.time.sleep"):
            self.assertTrue(thread.tell_watch({"text": "tea"}))
            self.w.notify.assert_called_once_with("Hika", "tea", True)
            self.assertFalse(thread.tell_watch({"text": "tea"}, lambda: False))


class WatchClientTests(unittest.TestCase):
    def make(self):
        w = watch.Watch.__new__(watch.Watch)
        w.prepared, w.listening, w.inbox = False, False, []
        w.c, w.context = {"fee3": "/r", "2a19": "/x"}, mock.Mock(**{"iteration.return_value": False})
        return w

    def test_setup_happens_once_per_connection(self):
        w = self.make()
        with mock.patch.multiple(w, set_time=mock.DEFAULT, send=mock.DEFAULT, _subscribe=mock.DEFAULT) as parts, \
                mock.patch("watch.time.sleep"):
            parts["_subscribe"].side_effect = [watch.WatchError("stuck"), None]     # messages go out anyway
            w.notify("a", "b", buzz=False)
            w.notify("c", "d")
        self.assertEqual(parts["_subscribe"].call_count, 2)
        self.assertEqual([c.args[0] for c in parts["send"].call_args_list], [65, 65, 97])

    def test_reply_in_pieces_among_others(self):
        w = self.make()
        pieces = [bytes.fromhex("feea2005" "64"), bytes.fromhex("feea2009" "26581b"), bytes.fromhex("0000")]
        with mock.patch.multiple(w, listen=mock.DEFAULT, send=mock.DEFAULT) as parts:
            parts["send"].side_effect = lambda *a: w.inbox.extend(pieces)
            self.assertEqual(w.query(38), bytes.fromhex("581b0000"))
            parts["send"].side_effect = None
            with self.assertRaises(watch.WatchError):
                w.query(38, timeout=0.05)


class AlertTests(unittest.TestCase):
    def test_lines_from_the_listener(self):
        a = alerts.Alerts()
        line = {"type": "method_call", "member": "Notify", "payload": {"type": "susssasa{sv}i", "data": [
            "", 0, "", "Sam", "hi", [], {"desktop-entry": {"type": "s", "data": "discord_discord"}}, -1]}}
        for text in ("", "not json", "[]", '{"type": "signal"}', json.dumps(line)):
            a.heard(text)
        self.assertEqual(a.waiting.get_nowait(), ("discord", "Sam - hi"))

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        p = mock.patch("alerts.SETTINGS", Path(folder.name) / "a.json")
        p.start()
        self.addCleanup(p.stop)

    def notify(self, app, title, body, entry=""):
        return "Notify", [app, 0, "", title, body, [], {"desktop-entry": entry}, -1]

    def test_only_the_chosen_kinds(self):
        self.assertEqual(alerts.sort("discord", "Sam", "hi <b>you</b> &amp; me"), ("discord", "Sam - hi you & me"))
        self.assertEqual(alerts.sort("Brave", "Mum", "mail.google.com\n\nDinner?"), ("email", "Mum - Dinner?"))
        self.assertEqual(alerts.sort("Google Chrome", "Maths", '<a href="x">calendar.google.com</a>\n5pm')[0], "calendar")
        self.assertEqual(alerts.sort("evolution-alarm-notify", "Dentist", "")[0], "calendar")
        for other in (("Brave", "Win!", "ads.example.com\nmail.google.com"), ("Spotify", "Song", "x"), ("Brave", "a", "b")):
            self.assertIsNone(alerts.sort(*other))

    def test_copies_and_switched_off_kinds_are_dropped(self):
        a = alerts.Alerts()
        a.arrived(*self.notify("", "Sam", "hi", "discord_discord"))
        a.arrived(*self.notify("", "Sam", "hi", "discord_discord"))
        a.arrived("AddNotification", ["org.gnome.Calendar", "1", {"title": "Dentist"}])
        a.arrived("Notify", [])
        self.assertEqual(a.waiting.qsize(), 2)
        self.assertIn("Email, Calendar", actions.understand("turn off discord alerts on my watch")["say"])
        a.arrived(*self.notify("discord", "Sam", "again"))
        self.assertEqual(a.waiting.qsize(), 2)
        self.assertIn("none", actions.understand("turn notifications on my watch off")["say"])
        self.assertIn("Discord", actions.understand("turn on alerts on my watch")["say"])

    def test_burst_buzzes_once_and_retry_never_repeats(self):
        a, w = alerts.Alerts(), mock.MagicMock()
        w.__enter__.return_value, w.__exit__.return_value = w, False
        w.notify.side_effect = [None, watch.WatchError("gone"), None, None, None]
        for n in range(6):
            a.waiting.put(("discord", str(n)))
        with mock.patch("alerts.time.sleep"), mock.patch("watch.Watch", return_value=w), \
                mock.patch("actions.permissions", return_value=dict(actions.PERMISSIONS)):
            a.deliver()
        self.assertEqual([c.args[1] for c in w.notify.call_args_list],
                         ["0", "1", "1", "2", "3 more alerts on your computer"])
        self.assertEqual([c.kwargs["buzz"] for c in w.notify.call_args_list], [False] * 4 + [True])


class ReminderTests(unittest.TestCase):
    NOW = datetime(2026, 12, 29, 12, 30).timestamp()      # a Tuesday

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        patch = mock.patch.object(reminders, "FILE", Path(folder.name) / "r.json")
        patch.start()
        self.addCleanup(patch.stop)
        reminders._waiting.clear()

    def ask(self, text):
        return reminders.understand(text, self.NOW)

    def test_times(self):
        for text, when, words in (
                ("Remind me to call Mom in 10 minutes", (29, 12, 40), "Call Mom"),
                ("remind me in two hours to buy 2 apples", (29, 14, 30), "Buy 2 apples"),
                ("Remind me at 5 to stretch", (29, 17, 0), "Stretch"),
                ("remind me at 5:30 p.m. to leave", (29, 17, 30), "Leave"),
                ("remind me to call Mom at 11 am", (30, 11, 0), "Call Mom"),
                ("remind me to plan Friday's party tomorrow at 5", (30, 17, 0), "Plan Friday's party"),
                ("remind me tonight to lock up", (29, 20, 0), "Lock up"),
                ("remind me at midnight to sleep", (30, 0, 0), "Sleep"),
                ("wake me up at half past six", (30, 6, 30), "Alarm"),
                ("set an alarm for 7 pm", (29, 19, 0), "Alarm"),
                ("remind me on Thursday to buy milk", (31, 9, 0), "Buy milk")):
            with self.subTest(text):
                reminders.remove({i["id"] for i in reminders.load()})
                self.assertTrue(self.ask(text)["set"])
                item, = reminders.load()
                self.assertEqual(item["due"], datetime(2026, 12, *when).timestamp())
                self.assertEqual(item["text"], words)

    def test_timers(self):
        for text, seconds in (("Set a timer for 10 minutes.", 600), ("timer for an hour and a half", 5400),
                              ("start a twenty-five minute timer", 1500), ("half an hour timer", 1800)):
            self.assertTrue(self.ask(text)["set"], text)
            self.assertIn(self.NOW + seconds, [i["due"] for i in reminders.load()], text)

    def test_ordinary_chat_is_left_alone(self):
        for text in ("remind me what a noun is", "what is a timer", "how long is the great wall",
                     "timer", "stop the music", "what time is it", "5 minutes"):
            self.assertIsNone(self.ask(text), text)

    def test_asks_when_and_takes_the_answer(self):
        self.assertIn("When", self.ask("remind me to drink water")["say"])
        self.assertEqual(reminders.load(), [])
        self.assertTrue(self.ask("in 5 minutes")["set"])
        self.assertEqual(reminders.load()[0]["text"], "Drink water")
        self.ask("set a timer")
        self.assertIn("nothing", self.ask("never mind")["say"])
        self.ask("set a timer")
        self.assertIsNone(self.ask("who wrote Hamlet"))
        self.assertIsNone(self.ask("5 minutes"))          # the question has gone

    def test_impossible_times_are_refused(self):
        for text in ("remind me at 25:00 to x", "remind me on 31 February to jump",
                     "remind me today at 9 am to run", "set a timer for 0 minutes",
                     "remind me every 2 hours to run", "remind me every other day at 8 to run",
                     "remind me every month to run", "remind me every week to run",
                     "remind me to take pills twice a day", "remind me to run every day starting tomorrow",
                     "remind me every day at 8 am and 25 pm to run"):
            self.assertNotIn("set", self.ask(text), text)
        self.assertEqual(reminders.load(), [])

    def test_cancel(self):
        for text in ("set a 5 minute timer", "set a 9 minute timer for pasta",
                     "remind me at 6 to stretch"):
            self.ask(text)
        self.assertIn("Tell me which", self.ask("cancel my timer")["say"])
        self.assertIn("Pasta", self.ask("cancel the pasta timer")["say"])
        self.assertIn("Timer", self.ask("cancel my timer")["say"])
        self.assertEqual([i["text"] for i in reminders.load()], ["Stretch"])
        self.assertIn("Cancelled", self.ask("cancel all reminders")["say"])

    def test_repeats(self):
        everyday = list(range(7))
        for text, days, at, first, words in (
                ("remind me every day at 8 to take medicine", everyday, (8, 0), (30, 8), "Take medicine"),
                ("remind me to take medicine every day at 8 pm with food", everyday, (20, 0), (29, 20),
                 "Take medicine with food"),
                ("remind me on Mondays and Thursdays at 7 pm to train", [0, 3], (19, 0), (31, 19), "Train"),
                ("wake me up every weekday at 6:30", [0, 1, 2, 3, 4], (6, 30), (30, 6, 30), "Alarm"),
                ("set a daily alarm for 7", everyday, (7, 0), (30, 7), "Alarm"),
                ("remind me every week on Friday at 4 to pay Sam", [4], (16, 0), None, "Pay Sam")):
            with self.subTest(text):
                reminders.remove({i["id"] for i in reminders.load()})
                self.assertTrue(self.ask(text)["set"])
                item, = reminders.load()
                self.assertEqual(item["repeat"], {"days": days, "hour": at[0], "minute": at[1]})
                self.assertEqual(item["text"], words)
                if first:
                    self.assertEqual(item["due"], datetime(2026, 12, *first).timestamp())

    def test_two_times_a_day_sets_both(self):
        for text in ("remind me every day at 8 am and 8 pm to take pills",
                     "remind me to take pills every day at 8 am and 8 pm"):
            reminders.remove({i["id"] for i in reminders.load()})
            self.assertTrue(self.ask(text)["set"], text)
            self.assertEqual([(i["repeat"]["hour"], i["text"]) for i in reminders.load()],
                             [(20, "Take pills"), (8, "Take pills")])

    def test_shared_am_and_pm(self):
        for words, hours in (("8 and 10 pm", [20, 22]), ("8 and 2 pm", [8, 14]), ("5 and 7", [17, 19]),
                             ("8 am, 2 pm and 9 pm", [8, 14, 21]), ("9 and noon", [9, 12]),
                             ("17:00 and 21:30", [17, 21]), ("6 and 9 am", [6, 9]), ("11 and 12 pm", [11, 12])):
            reminders.remove({i["id"] for i in reminders.load()})
            self.ask(f"remind me every day at {words} to run")
            self.assertEqual(sorted(i["repeat"]["hour"] for i in reminders.load()), hours, words)

    def test_done_waits_for_the_next_turn(self):
        self.ask("remind me every weekday at 8 to work")
        key = reminders.load()[0]["id"]
        friday = datetime(2027, 1, 1, 8, 0).timestamp()
        reminders.finish(key, friday + 5)
        monday = datetime(2027, 1, 4, 8, 0).timestamp()
        self.assertEqual(reminders.load()[0]["due"], monday)
        with mock.patch.object(reminders.time, "time", return_value=monday + 60):
            reminders.snooze(key)                       # doesn't move later days
        self.assertEqual(reminders.load()[0]["due"], monday + 360)
        reminders.finish(key, monday + 400)
        self.assertEqual(reminders.load()[0]["due"], monday + 86400)
        # Off for two weeks: one late alert, not ten.
        reminders.finish(key, monday + 14 * 86400 + 60)
        self.assertEqual(reminders.load()[0]["due"], monday + 15 * 86400)

    def test_rows_are_short(self):
        for text, row in (("every day at 8", "Every day, 8:00 AM"), ("every weekday at 8", "Weekdays, 8:00 AM"),
                          ("every Monday and Thursday at 7 pm", "Mon and Thu, 7:00 PM"),
                          ("every day except Sunday at 8", "Except Sun, 8:00 AM"),
                          ("tomorrow at 9", "tomorrow at 9:00 AM")):
            reminders.remove({i["id"] for i in reminders.load()})
            self.ask(f"remind me {text} to run")
            self.assertEqual(reminders.row_text(reminders.load()[0], self.NOW), row)

    def test_done_ends_a_single_reminder(self):
        self.ask("set a timer for 5 minutes")
        reminders.finish(reminders.load()[0]["id"])
        self.assertEqual(reminders.load(), [])

    def test_stop_ends_today_and_cancel_ends_all(self):
        self.ask("set an alarm for 7 every day")
        ringing = datetime(2026, 12, 30, 7, 0, 5).timestamp()
        self.assertIn("next one is tomorrow", reminders.understand("stop the alarm", ringing)["say"])
        self.assertEqual(len(reminders.load()), 1)
        self.assertIn("won't repeat", reminders.understand("cancel the alarm", ringing)["say"])
        self.assertEqual(reminders.load(), [])

    def test_two_programs_can_save_at_once(self):
        jobs = [threading.Thread(target=reminders.add, args=("timer", str(n), n)) for n in range(20)]
        [j.start() for j in jobs]
        [j.join() for j in jobs]
        self.assertEqual(len(reminders.load()), 20)

    def test_damaged_file_is_ignored(self):
        reminders.FILE.write_text('{"oops')
        self.assertEqual(reminders.load(), [])

    def test_says_so_when_nothing_can_show_it(self):
        with mock.patch.object(thread, "wake", return_value=False):
            self.assertIn("can't run", actions.understand("set a timer for 5 minutes")["say"])
        with mock.patch.object(thread, "wake", return_value=True) as wake:
            self.assertEqual(actions.understand("set a timer for 5 minutes"),
                             {"say": "Timer set for 5 minutes."})
            self.assertTrue(wake.called)


class HoldKeyTests(unittest.TestCase):
    def test_passes_on_what_the_add_on_says(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, XDG_RUNTIME_DIR=folder):
            key = holdkey.Key()
            key.start()
            words = key.watch()
            first = []
            reader = threading.Thread(target=lambda: first.append(next(words)))
            reader.start()
            while not key._pages:
                time.sleep(0.01)
            with socket.socket(socket.AF_UNIX) as addon:
                addon.settimeout(3)
                addon.connect(folder + "/hika-hold.sock")
                addon.sendall(b"junk\nup\ndown\n")
                reader.join(3)
                self.assertEqual(first, ["down"])
                key.listening()
                self.assertEqual(addon.recv(20), b"listening\n")
                addon.sendall(b"up\n")
                self.assertEqual(next(words), "up")
                addon.sendall(b"down\n")
                self.assertEqual(next(words), "down")
            self.assertEqual(next(words), "cancel")        # the add-on went away while held
            words.close()
            self.assertEqual(key._pages, [])

    def test_leaves_other_add_ons_alone(self):
        kept = {"enabled-extensions": "['other@x']", "disabled-extensions": f"['{holdkey.NAME}']"}

        def setting(way, _, name, value=None):
            if way == "set":
                kept[name] = value
            return kept[name]
        with tempfile.TemporaryDirectory() as folder, mock.patch("holdkey._setting", setting), \
                mock.patch("holdkey.available", return_value=True), \
                mock.patch("holdkey.FOLDER", Path(folder) / "add-on"):
            holdkey.switch(True)
            self.assertEqual(kept, {"enabled-extensions": f"['other@x', '{holdkey.NAME}']", "disabled-extensions": "[]"})
            self.assertTrue((Path(folder) / "add-on/extension.js").exists())
            holdkey.switch(False)
            self.assertEqual(kept["enabled-extensions"], "['other@x']")
            self.assertFalse((Path(folder) / "add-on").exists())

    def test_holding_ignores_pauses(self):
        chunk, quiet = b"\xff\x20" * (voice.CHUNK // 2), b"\x01\x00" * (voice.CHUNK // 2)
        sounds = [quiet] * 5 + [chunk] * 10 + [quiet] * 60 + [chunk] * 5
        for hold, length in ((True, 80), (False, None)):
            listener = voice.Listener()
            mic = mock.Mock()
            left = iter(sounds)

            def read(_):
                sound = next(left, None)
                if sound is None:
                    listener.finish()
                return sound or quiet
            mic.stdout.read = read
            with mock.patch("voice.subprocess.Popen", return_value=mic):
                steps = listener._record(hold)
                try:
                    while True:
                        next(steps)
                except StopIteration as done:
                    heard = len(done.value) // voice.CHUNK
            self.assertTrue(heard >= length if hold else heard < 60, (hold, heard))


if __name__ == "__main__":
    unittest.main()


class WhoHeIsTests(unittest.TestCase):
    def test_answers_about_himself_without_the_ai(self):
        for what, ways in {
                "name": ("who are you", "whats ur name", "What's your name?", "who r u", "ur name?", "your name", "introduce yourself",
                         "tell me about yourself", "hey hika who are you", "bro what is your name", "what are you",
                         "tumhara naam kya hai", "tum kaun ho", "तुम्हारा नाम क्या है?", "आप कौन हैं", "तुम कौन हो।"),
                "maker": ("who made you?", "who owns you", "tumhe kisne banaya", "तुम्हें किसने बनाया"),
                "model": ("are you chatgpt", "what model are you", "which ai are you", "are you made by nvidia", "are you an AI?"),
                "": ("who is ada lovelace", "what is nvidia", "what are you doing", "who are you voting for", "name a fruit",
                     "tell me about google", "what is my name", "write about yourself being a pirate")}.items():
            for text in ways:
                self.assertEqual(quick.about_him(text), what, text)

    def test_the_ai_never_uses_its_own_name(self):
        right = "I'm Hika. I was created by X."
        for said, shown in (
                ("My name is Nemotron. I am created by NVIDIA researchers.", right),
                ("Hello! I'm Nemotron, a language model. How can I help?", "Hello! " + right + " How can I help?"),
                ("I am a large language model trained by OpenAI.", right),
                ("As an AI model developed by Google, I can't.\nBye.", right + "Bye."),
                ("मेरा नाम नेमोट्रॉन है। कैसे मदद करूँ?", right + " कैसे मदद करूँ?")):
            for size in (1, 3, 7, 500):
                parts = [said[i:i + size] for i in range(0, len(said), size)]
                self.assertEqual("".join(quick.own_words(parts, right)).replace("\n", ""), shown, (said, size))
        for fine in ("NVIDIA was founded in 1993. It makes chips.", "I'm not sure about NVIDIA's price. It moves a lot.",
                     "ChatGPT was made by OpenAI. I think it's popular.", "Hi.", "```py\nx = 3.5\n```\nI like it.",
                     "I read that Claude Monet painted lilies. My favourite is blue.", "No"):
            for size in (1, 4, 500):
                parts = [fine[i:i + size] for i in range(0, len(fine), size)]
                self.assertEqual("".join(quick.own_words(parts, right)), fine)

    def test_nothing_wrong_or_private_goes_to_the_ai(self):
        sent = app.clean_messages([{"role": "assistant", "content": "My name is Nemotron. I am created by NVIDIA researchers."},
                                   {"role": "assistant", "content": f"I was created by {app.CREATOR}."},
                                   {"role": "user", "content": "tell a story"}])
        self.assertNotIn("Nemotron", str(sent))
        self.assertNotIn(app.CREATOR, str(sent))
        self.assertEqual(len(sent), 3)


class AIAppTests(unittest.TestCase):
    """Optional keys, with a pretend service and a pretend password store."""
    KEY = "test-key-for-nobody"

    def setUp(self):
        asked = self.asked = []

        class Service(BaseHTTPRequestHandler):
            def log_message(self, *a): pass

            def answer(self, code, text):
                self.send_response(code)
                self.end_headers()
                self.wfile.write(text.encode())

            def allowed(self):
                asked.append((self.path, dict(self.headers)))
                return AIAppTests.KEY in (self.headers.get("x-api-key"), (self.headers.get("Authorization") or "")[7:])

            def do_GET(self):
                if not self.allowed():
                    return self.answer(401, "{}")
                self.answer(200, json.dumps({"data": [{"id": m} for m in (
                    "claude-haiku-4-5", "claude-opus-5-6", "gpt-5-mini", "gpt-4.1-mini", "gpt-5", "text-embedding-3", "whisper-1")]}))

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                asked.append(body)
                if not self.allowed():
                    return self.answer(401, "{}")
                if body["messages"][-1]["content"] == "broke":
                    return self.answer(429, '{"error": {"message": "You exceeded your current quota"}}')
                events = ([{"type": "message_start", "message": {}}, {"type": "content_block_delta", "delta": {"type": "thinking_delta", "thinking": "x"}},
                           {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hi "}},
                           {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "there"}},
                           {"type": "message_delta", "delta": {"stop_reason": "end_turn"}}] if self.path == "/messages" else
                          [{"choices": [{"delta": {"content": "Hi "}}]}, {"choices": [{"delta": {"content": "there"}}]}, {"choices": []}])
                self.answer(200, "".join(f"event: x\ndata: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n")
        server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.kept = {}
        for patch in (mock.patch.object(keys, "SAVED", Path(folder.name) / "x/ai.json"),
                      mock.patch.object(keys, "_keep", lambda app, key: self.kept.update({app: key})),
                      mock.patch.object(keys, "_key", lambda app: self.kept.get(app, "")),
                      mock.patch.object(keys, "APPS", {a: s | {"url": f"http://127.0.0.1:{server.server_port}"} for a, s in keys.APPS.items()})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_key_makes_that_app_answer(self):
        self.assertEqual(keys.chosen(), ("", ""))
        for app_, model in (("claude", "claude-opus-5-6"), ("chatgpt", "gpt-5-mini")):
            now = keys.save(app_, f" {self.KEY} ")
            self.assertEqual((now["app"], keys.chosen()), (app_, (app_, model)))
            self.assertNotIn(self.KEY, json.dumps(now) + keys.SAVED.read_text())
            self.assertEqual(app.choose_engine("auto"), (app_, model))
            talk = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hello"}]
            self.assertEqual("".join(app.ask_ai(app_, model, talk)), "Hi there")
        claude = next(a for a in self.asked if isinstance(a, dict) and "system" in a)
        self.assertEqual((claude["system"], len(claude["messages"]), claude["max_tokens"] > 0), ("Be brief.", 1, True))
        self.assertEqual(keys.choose("claude")["app"], "claude")
        with self.assertRaises(keys.AppError):
            keys.choose("claude", "made-up")
        self.assertEqual(keys.choose("")["app"], "")
        self.assertEqual(app.choose_engine("online")[0], "online")
        keys.choose("claude")
        self.assertEqual((keys.remove("claude")["app"], self.kept["claude"]), ("", ""))

    def test_problems_are_plain_and_keep_the_key_secret(self):
        for app_, key, said in (("claude", "wrong-key-123", "didn't accept"), ("claude", "has a space in it", "doesn't look like"),
                                ("nope", self.KEY, "Choose an app"), ("groq", None, "doesn't look like")):
            with self.assertRaisesRegex(keys.AppError, said) as e:
                keys.save(app_, key)
            self.assertNotIn(str(key), str(e.exception))
        self.assertEqual((self.kept, keys.chosen()), ({}, ("", "")))
        keys.save("chatgpt", self.KEY)
        with self.assertRaisesRegex(keys.AppError, "no credit"):
            list(keys.ask("chatgpt", "gpt-5", [{"role": "user", "content": "broke"}]))
        with mock.patch("app.local_model", return_value="tiny"):
            self.assertEqual(app.choose_engine("local"), ("local", "tiny"))      # private stays private


class SoundTests(unittest.TestCase):
    """The volume slider, without touching this computer's real volume."""

    def test_volume_and_mute(self):
        now = {"level": 0.4, "muted": False}

        def wpctl(*words):
            if words[0] == "set-volume":
                now["level"] = int(words[-1][:-1]) / 100
            elif words[0] == "set-mute":
                now["muted"] = words[-1] == "1"
            return f"Volume: {now['level']:.2f}" + (" [MUTED]" if now["muted"] else "")
        with mock.patch("app.media._wpctl", wpctl):
            self.assertEqual(app.media.sound(0), {"volume": 40, "muted": False})
            self.assertEqual(app.media.set_sound(250), {"volume": 100, "muted": False})      # never louder than full
            self.assertEqual(app.media.set_sound(muted=True), {"volume": 100, "muted": True})
            self.assertEqual(app.media.set_sound("9; reboot", "yes"), {"volume": 100, "muted": True})
        with mock.patch("app.media._wpctl", side_effect=FileNotFoundError):
            self.assertIsNone(app.media.set_sound(30))
        app.media._heard = (0.0, None)


class FactsTests(unittest.TestCase):
    """Quick fresh-fact answers, with the internet stubbed out."""

    def off(self, text, place=None):
        return facts.answer(text, place, online=False)

    def test_no_internet_needed(self):
        self.assertEqual(self.off("flip a coin")["say"] in ("Heads!", "Tails!"), True)
        self.assertRegex(self.off("roll a dice")["say"], r"You rolled [1-6]\.")
        self.assertEqual(self.off("pick a number between 4 and 4")["say"], "4!")
        self.assertIn(self.off("choose between tea or coffee")["say"], ("I'd go with tea.", "I'd go with coffee."))
        self.assertIn("days", facts._days_until("how many days until christmas", facts.date(2026, 1, 1)))
        self.assertEqual(facts._days_until("how many days until christmas", facts.date(2026, 12, 25)), "That's today!")
        self.assertRegex(facts._days_until("how long until 1 january", facts.date(2026, 12, 20)), r"12 days")
        self.assertEqual(self.off("what's a cat"), None)        # left for the AI

    def test_computer_answers(self):
        with mock.patch("facts.stats.read", return_value={"battery": 80, "battery_text": "Charging",
                "disk_text": "9 GB free", "memory_text": "4 of 8 GB"}):
            self.assertEqual(self.off("how's my battery")["say"], "The battery is at 80%, charging.")
            self.assertIn("9 GB free on the disk", self.off("how much space is left")["say"])
            self.assertEqual("\n" in self.off("how is my computer doing")["say"], True)

    def test_online_answers_are_asked_for_but_respect_the_switch(self):
        calls = []

        def fake_get(address, seconds=6):
            calls.append(address)
            if "geocoding" in address:
                return b'{"results":[{"name":"Pune","latitude":18.5,"longitude":73.9}]}'
            if "forecast" in address:
                return (b'{"current":{"temperature_2m":24.3,"weather_code":2},'
                        b'"daily":{"temperature_2m_max":[26,27],"temperature_2m_min":[18,19],"precipitation_probability_max":[20,10]}}')
            if "frankfurter" in address:
                return b'{"rates":{"INR":90.0,"USD":1.1}}'
            if "dictionaryapi" in address:
                return b'[{"meanings":[{"partOfSpeech":"noun","definitions":[{"definition":"a test word"}]}]}]'
            if "feeds.bbci" in address:
                return b"<rss><channel><item><title>One</title></item><item><title>Two</title></item></channel></rss>"
            return b"{}"
        with mock.patch("facts._get", fake_get):
            self.assertIn("24", facts.answer("weather in pune", None)["say"])
            self.assertIn("Tomorrow", facts.answer("what's the weather in pune tomorrow", None)["say"])
            self.assertIn("1. ", facts.answer("show me the news", None)["say"])
            money = facts.answer("how much is 100 usd in inr", None)["say"]
            self.assertIn("INR", money)
            self.assertIn("test word", facts.answer("meaning of flume", None)["say"])
            self.assertIn("Which city", facts.answer("what's the weather", None)["say"])
        # Nothing is fetched when looking things up is turned off.
        before = len(calls)
        self.assertIn("turned off", facts.answer("weather in pune", None, online=False)["say"])
        self.assertEqual(len(calls), before)                 # nothing fetched when it's off

    def test_a_service_that_fails_says_so_plainly(self):
        with mock.patch("facts._get", side_effect=OSError):
            self.assertIn("didn't answer", facts.answer("news", None)["say"])


class PictureWordsTests(unittest.TestCase):
    def test_what_to_draw(self):
        self.assertEqual(pictures.wanted("draw a cat on the moon"), "a cat on the moon")
        self.assertEqual(pictures.wanted("generate an image of a red car"), "a red car")
        self.assertEqual(pictures.wanted("make me a logo for my shop"), "logo: my shop")
        self.assertEqual(pictures.wanted("design a wallpaper of stars"), "wallpaper: stars")
        for not_a_draw in ("draw", "make a list", "add milk to my list", "what is a drawing"):
            self.assertEqual(pictures.wanted(not_a_draw), "")

    def test_a_name_from_outside_the_folder_is_refused(self):
        self.assertIsNone(pictures.path("../secret.png"))
        self.assertIsNone(pictures.path("/etc/passwd"))
        self.assertIsNone(pictures.path("evil.txt"))

    def test_a_broken_drawing_is_refused(self):
        with self.assertRaises(pictures.PictureError):
            pictures.save("not a png")


class CardTests(unittest.TestCase):
    """The on-screen cards, without drawing any real window."""

    def setUp(self):
        self.board = card.Board()
        self.sent = []
        self.board._send = lambda: self.sent.append([dict(c) for c in self.board._cards])

    def test_cards_stay_until_hidden(self):
        self.assertEqual(self.board.show("what time", "It's 5 PM."), 1)
        self.assertEqual(self.board.show("weather", "It's sunny."), 2)
        self.assertEqual(len(self.sent[-1]), 2)
        self.assertEqual(self.sent[-1][0]["asked"], "weather")       # newest first
        self.assertEqual(self.board.hide(), 2)
        self.assertEqual(self.sent[-1], [])
        self.assertEqual(self.board.back(), 2)                        # brought back
        self.assertEqual(len(self.sent[-1]), 2)

    def test_a_question_is_replaced_by_the_next_card(self):
        self.board.show("delete file", "Delete report.txt?", question=True)
        self.board.show("time", "It's 5 PM.")
        self.assertEqual([c["asked"] for c in self.board._cards], ["time"])

    def test_only_three_newest_are_kept(self):
        for i in range(5):
            self.board.show(f"ask {i}", f"said {i}")
        self.assertEqual(len(self.board._cards), 3)
        self.assertEqual(self.board._cards[0]["asked"], "ask 4")

    def test_what_is_on_screen_survives_an_update(self):
        self.board.show("time", "It's 5 PM.", look={"page": "#101010", "text": "#ffffff", "muted": "#888888", "accent": "#00ff00"})
        kept = self.board.kept()
        fresh = card.Board()
        fresh._send = lambda: None
        fresh.restore(kept)
        self.assertEqual([c["said"] for c in fresh._cards], ["It's 5 PM."])
        self.assertEqual(fresh._look["accent"], "#00ff00")

