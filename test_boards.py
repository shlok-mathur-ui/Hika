"""Tests for boards.py (USB serial) and the board actions. Run: python3 -m unittest -v

Nothing here touches real hardware or the screen: ports are faked with os.openpty() and
board detection is faked with mocked /sys reads.
"""
import os
import threading
import time
import unittest
from unittest import mock

import actions
import app
import boards


class Identify(unittest.TestCase):
    def test_name_prefers_product(self):
        self.assertEqual(boards._name({"vid": "2341", "product": "UNO R4 Minima", "maker": "Arduino"}),
                         "Arduino UNO R4 Minima")

    def test_bridge_chip_is_not_called_an_arduino(self):
        self.assertEqual(boards._name({"vid": "1a86", "product": "", "maker": ""}),
                         "USB serial device (CH340)")
        self.assertEqual(boards._name({"vid": "0403", "product": "", "maker": ""}),
                         "USB serial device (FTDI)")

    def test_known_maker_without_product(self):
        self.assertEqual(boards._name({"vid": "2341", "product": "", "maker": ""}), "Arduino board")

    def test_unknown_is_generic(self):
        self.assertEqual(boards._name({"vid": "dead", "product": "", "maker": ""}), "USB serial device")

    def test_scan_assembles_from_sys(self):
        info = {"/dev/ttyACM0": {"vid": "2341", "pid": "0069", "product": "UNO R4 Minima", "maker": "Arduino"},
                "/dev/ttyUSB0": {"vid": "1a86", "pid": "7523", "product": "", "maker": ""}}
        with mock.patch("boards.glob.glob", side_effect=lambda p: ["/dev/ttyACM0"] if "ACM" in p else ["/dev/ttyUSB0"]), \
             mock.patch("boards._usb", side_effect=lambda name: info["/dev/tty" + ("ACM0" if "ACM" in name else "USB0")]):
            ports = boards.scan()
        self.assertEqual([p["path"] for p in ports], ["/dev/ttyACM0", "/dev/ttyUSB0"])   # ACM first
        self.assertEqual(ports[0]["name"], "Arduino UNO R4 Minima")
        self.assertEqual(ports[1]["name"], "USB serial device (CH340)")

    def test_describe(self):
        self.assertIn("don't see any board", boards.describe([]))
        one = boards.describe([{"name": "Arduino UNO R4 Minima", "path": "/dev/ttyACM0"}])
        self.assertEqual(one, "I can see an Arduino UNO R4 Minima on /dev/ttyACM0.")
        two = boards.describe([{"name": "A", "path": "/dev/ttyACM0"}, {"name": "B", "path": "/dev/ttyUSB0"}])
        self.assertIn("2 boards", two)


class Safety(unittest.TestCase):
    def test_no_bootloader_baud(self):
        self.assertNotIn(1200, boards.BAUDS)
        self.assertNotIn(300, boards.BAUDS)
        self.assertIn(9600, boards.BAUDS)

    def test_safe_port_rejects_unknown(self):
        with mock.patch("boards.scan", return_value=[]):
            with self.assertRaises(boards.BoardError):
                boards._safe_port("/dev/ttyACM9")

    def test_safe_port_rejects_non_serial(self):
        with mock.patch("boards.scan", return_value=[{"path": "/etc/passwd"}]):
            with self.assertRaises(boards.BoardError):
                boards._safe_port("/etc/passwd")


class Wire(unittest.TestCase):
    """A pretend board: what the test writes to self.master is what the board sends."""
    baud = 9600

    def setUp(self):
        boards.close_board()
        self.addCleanup(boards.close_board)
        self.master, slave = os.openpty()
        self.addCleanup(self.unplug)
        self.link = boards.open_board(os.ttyname(slave), self.baud, fd=slave)
        self.got, self.why = [], []

    def unplug(self):
        if self.master is not None:
            os.close(self.master)
            self.master = None

    def read(self, link=None):
        t = threading.Thread(target=lambda: self.why.append(boards.stream(link or self.link, self.got.append)), daemon=True)
        t.start()
        return t

    def until(self, check, seconds=3):
        end = time.monotonic() + seconds
        while not check() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(check())

    def text(self):
        return "\n".join(self.got)


class LinkStream(Wire):
    def test_reads_lines_and_keeps_partial(self):
        t = self.read()
        os.write(self.master, b"temp=21.5\r\njoyX=512\npart")
        self.until(lambda: "joyX" in self.text())
        boards.close_board()
        t.join(2)
        self.assertEqual((self.text(), self.why), ("temp=21.5\njoyX=512\npart", ["stopped"]))

    def test_flood_without_newline_is_capped(self):
        t = self.read()
        os.set_blocking(self.master, False)
        sent, end = 0, time.monotonic() + 5
        while sent < 20000 and time.monotonic() < end:
            try:
                sent += os.write(self.master, b"X" * (20000 - sent))
            except BlockingIOError:
                time.sleep(0.01)
        self.until(lambda: self.text().count("X") >= 16000)
        time.sleep(0.2)
        boards.close_board()
        t.join(2)
        self.assertLessEqual(max(map(len, self.text().split("\n"))), 4000)
        self.assertEqual(self.text().count("X"), 20000)

    def test_bad_and_split_utf8(self):
        self.read()
        os.write(self.master, b"\xff ok\n\xe2\x82")
        self.until(lambda: "ok" in self.text())
        os.write(self.master, b"\xac\n")
        self.until(lambda: "\u20ac" in self.text())

    def test_unplugged(self):
        t = self.read()
        self.unplug()
        t.join(2)
        self.assertEqual(self.why, ["gone"])
        self.assertIn("unplugged", self.text())

    def test_disconnected_before_reading_starts(self):
        boards.close_board()
        t = self.read()
        t.join(1)
        self.assertEqual((self.why, self.got), (["stopped"], []))

    def test_a_second_connection_never_replaces_the_first(self):
        with self.assertRaises(boards.BoardError):
            boards.open_board("/dev/ttyACM0", 9600, fd=0)
        self.assertIs(boards.board(), self.link)

    def test_closing_an_old_link_leaves_the_new_one(self):
        boards.close_board()
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        new = boards.open_board("/dev/pty", 9600, fd=slave)
        boards.close_board(self.link)
        self.assertIs(boards.board(), new)

    def test_sends_exactly_one_line(self):
        self.link.send("LED  1 ")
        self.assertEqual(os.read(self.master, 50), b"LED  1 \n")
        for bad in ("A\nSERVO 0", "A\rB", "\x03", " ", "", "x" * 201):
            with self.assertRaises(boards.BoardError):
                self.link.send(bad)

    def test_a_closed_link_never_touches_its_old_number(self):
        boards.close_board()
        r, w = os.pipe()                                 # may get the same file number
        self.addCleanup(os.close, r)
        self.addCleanup(os.close, w)
        with self.assertRaises(boards.BoardError):
            self.link.send("x")
        self.assertEqual(self.link.read(), b"")

    def test_a_board_that_stops_listening(self):
        with mock.patch.object(boards.os, "write", side_effect=BlockingIOError), \
             mock.patch.object(boards.time, "monotonic", side_effect=[0, 1, 3]), self.assertRaises(boards.BoardError):
            self.link.send("x")

    def test_page_closed_lets_go_of_the_port(self):
        handler = app.Handler.__new__(app.Handler)
        handler._event = mock.Mock(side_effect=BrokenPipeError)
        with mock.patch.object(actions, "need"), mock.patch.object(boards, "take", return_value=("/dev/x", 9600, "B")), \
             mock.patch.object(boards, "open_board", return_value=self.link), self.assertRaises(BrokenPipeError):
            handler._board_monitor({"token": "t"})
        self.assertIsNone(boards.board())


class Speed(Wire):
    baud = None

    def listen(self, speaks_at):
        """A board that only makes sense at one speed."""
        line = b"S light=512 pot=300 dist=45\r\n"
        link = self.link
        link.read = lambda n=0: b"" if link.closed else line if link.baud == speaks_at else b"\x00\xf8\x80" * 9
        self.read()

    def test_the_sketchs_own_speed_first(self):
        self.listen(115200)
        self.until(lambda: self.got)
        self.assertTrue(self.got[0].startswith("S light=512"))

    def test_falls_back_without_opening_again(self):
        with mock.patch.object(boards.os, "open", side_effect=AssertionError):
            self.listen(9600)
            self.until(lambda: "light=512" in self.text())
        self.assertEqual((self.got[0], self.link.baud), ("[reading at 9600 baud]", 9600))

    def test_no_speed_fits(self):
        self.listen(19200)
        self.until(lambda: "can't read this" in self.text())

    def test_a_short_word_is_still_shown(self):
        self.read()
        os.write(self.master, b"hi\n")
        self.until(lambda: "hi" in self.text())


class Refused(unittest.TestCase):
    def test_reasons_in_plain_words(self):
        for error, word in ((PermissionError(13, "no"), "dialout"), (OSError(16, "busy"), "busy"), (OSError(2, "gone"), "plugged in")):
            with mock.patch.object(boards.os, "open", side_effect=error), self.assertRaises(boards.BoardError) as e:
                boards.Link("/dev/ttyACM0")
            self.assertIn(word, str(e.exception))

    def test_something_that_is_not_a_serial_port(self):
        r, w = os.pipe()
        self.addCleanup(os.close, w)
        with self.assertRaises(boards.BoardError):
            boards.Link("/dev/x", fd=r)


class Offers(unittest.TestCase):
    def setUp(self):
        boards.close_board()

    def test_token_round_trip(self):
        with mock.patch("boards._safe_port", side_effect=lambda p: p):
            token = boards.stage("/dev/ttyACM0", 9600, "Arduino")
            self.assertEqual(boards.take(token), ("/dev/ttyACM0", 9600, "Arduino"))

    def test_token_used_once(self):
        with mock.patch("boards._safe_port", side_effect=lambda p: p):
            token = boards.stage("/dev/ttyACM0", 9600, "Arduino")
            boards.take(token)
            with self.assertRaises(boards.BoardError):
                boards.take(token)

    def test_unknown_token(self):
        with self.assertRaises(boards.BoardError):
            boards.take("nope")

    def test_expired_token(self):
        with mock.patch("boards._safe_port", side_effect=lambda p: p):
            token = boards.stage("/dev/ttyACM0", 9600, "Arduino")
        boards._offers[token] = boards._offers[token][:3] + (time.monotonic() - 9999,)
        with self.assertRaises(boards.BoardError):
            boards.take(token)


class BoardActions(unittest.TestCase):
    """The chat rules in actions.py. permissions() is mocked so nothing reads real settings."""
    def setUp(self):
        boards.close_board()
        self.perms = {k: "allow" for k in actions.PERMISSIONS} | {"shell": "ask"} | \
                     {k: "allow" for k in actions.SWITCHES}
        self.one = [{"path": "/dev/ttyACM0", "name": "Arduino UNO R4 Minima", "vid": "2341", "pid": "0069"}]

    def on(self):
        return mock.patch.object(actions, "permissions", return_value={**self.perms, "devices": "allow"})

    def off(self):
        return mock.patch.object(actions, "permissions", return_value={**self.perms, "devices": "off"})

    def test_devices_defaults_off(self):
        with mock.patch.object(actions, "SETTINGS") as s:
            s.read_text.side_effect = OSError
            self.assertEqual(actions.permissions()["devices"], "off")

    def test_scan_phrase_read_only(self):
        with self.off(), mock.patch("boards.scan", return_value=[]):
            self.assertIn("don't see any board", actions.understand("is the arduino connected")["say"])
        with self.off(), mock.patch("boards.scan", return_value=self.one):
            self.assertIn("Settings", actions.understand("scan for devices")["say"])   # hint to switch on

    def test_connect_needs_devices_on(self):
        with self.off(), mock.patch("boards.scan", return_value=self.one):
            with self.assertRaises(actions.ActionError):
                actions.understand("connect to the arduino")

    def test_connect_gives_monitor_token(self):
        with self.on(), mock.patch("boards.scan", return_value=self.one), \
             mock.patch("boards._safe_port", side_effect=lambda p: p):
            r = actions.understand("connect to the arduino")
        self.assertEqual(r["board"]["op"], "monitor")
        self.assertTrue(r["board"]["token"])

    def test_two_arduinos_ask_which(self):
        two = self.one + [{"path": "/dev/ttyACM1", "name": "Arduino Uno", "vid": "2341", "pid": "0043"}]
        with self.on(), mock.patch("boards.scan", return_value=two):
            r = actions.understand("connect to the board")
        self.assertIn("choices", r)
        self.assertEqual(len(r["choices"]), 2)

    def test_single_arduino_among_clones_autopicks(self):
        mix = self.one + [{"path": "/dev/ttyUSB0", "name": "USB serial device (CH340)", "vid": "1a86", "pid": "7523"}]
        with self.on(), mock.patch("boards.scan", return_value=mix), \
             mock.patch("boards._safe_port", side_effect=lambda p: p):
            r = actions.understand("connect to the arduino")
        self.assertIn("board", r)

    def plug(self, **more):
        master, slave = os.openpty()
        self.addCleanup(os.close, master)
        self.addCleanup(boards.close_board)
        boards.open_board("/dev/pty", 9600, fd=slave, **more)
        return master

    def test_first_send_asks_on_every_connection(self):
        with self.on():
            for _ in range(2):
                master = self.plug()
                asked = actions.understand("send LED 1 to the board")
                self.assertTrue(asked["confirm"])
                self.assertTrue(actions.press(asked["choices"][0]["id"])["sent"])
                self.assertEqual(os.read(master, 50), b"LED 1\n")
                self.assertTrue(actions.board_line("LED 0")["sent"])
                boards.close_board()

    def test_a_yes_never_reaches_another_board(self):
        with self.on():
            self.plug()
            asked = actions.board_line("SERVO 90")
            boards.close_board()
            master = self.plug()
            self.assertIn("sent nothing", actions.press(asked["choices"][0]["id"])["say"])
        os.set_blocking(master, False)
        with self.assertRaises(BlockingIOError):
            os.read(master, 50)

    def test_the_send_box_keeps_the_line_as_typed(self):
        with self.on():
            master = self.plug()
            boards.board().sent = True
            for line in ("open firefox and play music now", "a to the board", '"quoted"', "RGB 0 0 255."):
                actions.board_line(line)
                self.assertEqual(os.read(master, 99).decode(), line + "\n")

    def test_one_unknown_chip_is_asked_about(self):
        with self.on(), mock.patch("boards.scan", return_value=[{"path": "/dev/ttyUSB0", "name": "USB serial device (CH340)", "vid": "1a86", "pid": "7523"}]):
            r = actions.understand("connect to the arduino")
        self.assertEqual((len(r["choices"]), "board" in r), (1, False))
        self.assertIn("a USB serial device", r["say"])

    def test_speeds(self):
        with self.on(), mock.patch("boards.scan", return_value=self.one), mock.patch("boards._safe_port", side_effect=lambda p: p):
            self.assertEqual(actions.understand("connect to the arduino at 9600")["board"]["baud"], 9600)
            self.assertIsNone(actions.understand("connect to the arduino")["board"]["baud"])
            self.assertIn("can't use 1200", actions.understand("connect to the arduino at 1200")["say"])

    def test_other_meanings_are_left_alone(self):
        words = ("send an email to the board", "write a letter to the board", "tell the board to meet at 5", "tell it to stop", "close it",
                 "open it", "watch it", "send hello to it", "disconnect", "scan", "show devices", "what's connected", "open my device")
        with self.on(), mock.patch("boards.scan", return_value=[]):
            for text in words:
                self.assertIsNone(actions._board(text), text)
            self.plug()
            for text in ("send an email to the board", "tell it to stop", "close it"):
                self.assertIsNone(actions._board(text), text)

    def test_send_without_board(self):
        with self.on(), mock.patch("boards.scan", return_value=self.one):
            self.assertIn("No board is connected", actions.understand("send LED 1 to the arduino")["say"])

    def test_send_needs_devices_on(self):
        with self.off():
            with self.assertRaises(actions.ActionError):
                actions.understand("send LED 1 to the arduino")

    def test_disconnect(self):
        self.assertIn("No board is connected", actions.understand("disconnect the arduino")["say"])
        self.plug()
        self.assertIn("Disconnected", actions.understand("disconnect")["say"])
        self.assertIsNone(boards.board())

    def test_body_owned_board_not_yanked(self):
        self.plug(owner="hika-body")
        self.assertIn("Hika's body", actions.understand("disconnect")["say"])
        boards.close_from_chat()
        with self.on():
            self.assertIn("Hika's body", actions.board_line("LED 1")["say"])
        self.assertIsNotNone(boards.board())

    def test_plain_chat_is_left_alone(self):
        with self.on():
            self.assertIsNone(actions._board("what's the weather"))
            self.assertIsNone(actions._board("open firefox"))
            self.assertIsNone(actions._board("read my notes"))


if __name__ == "__main__":
    unittest.main()
