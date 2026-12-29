"""Voice for the chat app: hear the person and read replies aloud.

Everything here runs on this computer. Recordings stay in memory and are
dropped once they have been turned into text.

  recording   arecord
  hearing     faster-whisper, in a helper process (it lives in its own Python
              environment, so the app itself still needs no packages)
  speaking    Piper, played with aplay
"""
from __future__ import annotations

import array
import atexit
import json
import math
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

MODEL = "tiny"             # "base" hears better but downloads about 145 MB
ROOM = 1200                # free memory (MB) needed before loading such a model
IDLE = 300                 # seconds before a language's own, larger model is unloaded

RATE = 16_000
CHUNK = RATE // 10 * 2     # bytes in a tenth of a second
WARM_UP = 4.0              # longest wait for the mic to wake (Bluetooth is slow)
NO_SPEECH = 8.0            # give up when nobody speaks
PAUSE = 1.5                # silence that ends a message
LONGEST = 60.0
SPARE_ROOM = 500           # free memory (MB) needed to load a voice before it is wanted
LONGEST_GAP = 90.0         # longest wait for the next sentence of a reply
SOUND_DELAY = 0.12         # from handing sound over to hearing it

HOME = Path.home()
# A language can have its own listening model here, in a folder like "hi".
HEARING_DIR = HOME / ".local/share/jarvis/listening"
VOICE_DIRS = [HOME / ".local/share/jarvis/voices", HOME / ".local/share/mitsu/voices"]
# Which voices are male or female, so each avatar can get one that fits.
KINDS = {"pratham": "male", "priyamvada": "female"}
# What is said in place of code and web addresses.
ON_SCREEN = {"en": ("The code is on screen.", "the link on screen"),
             "hi": ("कोड स्क्रीन पर है।", "स्क्रीन पर दिया गया लिंक")}
PYTHONS = [HOME / ".venvs/jarvis/bin/python", HOME / ".venvs/mitsu/bin/python"]


class VoiceError(Exception):
    """A problem worth showing to the person, in plain words."""


def _speech_python() -> str:
    """A Python that has faster-whisper installed, or ''."""
    for python in PYTHONS:
        if python.exists() and any(
                python.parent.parent.glob("lib/python*/site-packages/faster_whisper")):
            return str(python)
    return ""


def _hearing(language: str) -> str:
    """The listening model for a language: its own if there is one, or MODEL."""
    own = HEARING_DIR / language
    if re.fullmatch(r"[a-z]{2}", language) and (own / "model.bin").exists():
        return str(own)
    return MODEL


def _free_memory() -> int:
    """Memory that can still be used, in MB. Unknown counts as plenty."""
    try:
        return int(re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())[1]) // 1024
    except (OSError, TypeError):
        return 1_000_000


def _kind(voice: str) -> str:
    """"male" or "female" for a known voice file, otherwise ''."""
    return next((kind for name, kind in KINDS.items() if f"-{name}-" in Path(voice).name), "")


def _piper(language: str, kind: str = "") -> tuple[str, str]:
    """(piper program, voice file) for a language, or two empty strings.

    A voice of the wanted kind wins; any other voice for the language will do.
    """
    if not re.fullmatch(r"[a-z]{2}", language):
        return "", ""
    program = next((p for p in (d / "piper/piper" for d in VOICE_DIRS) if p.exists()), None)
    # Voice files are named after their language, like en_US-lessac-medium.
    voices = [str(file) for folder in VOICE_DIRS
              for file in sorted(folder.glob(f"{language}_*.onnx"))]
    if not program or not voices:
        return "", ""
    return str(program), next((v for v in voices if kind and _kind(v) == kind), voices[0])


def can_listen() -> bool:
    return bool(shutil.which("arecord") and _speech_python())


def spoken_languages() -> list[str]:
    """Languages that replies can be read aloud in."""
    if not shutil.which("aplay"):
        return []
    found = {file.name[:2] for folder in VOICE_DIRS for file in folder.glob("??_*.onnx")}
    return sorted(code for code in found if _piper(code)[0])


def _level(chunk: bytes) -> float:
    samples = array.array("h", chunk[:len(chunk) // 2 * 2])
    return math.sqrt(sum(s * s for s in samples) / len(samples)) if samples else 0.0


class SpeechDetector:
    """Decides, a tenth of a second at a time, when someone has finished."""

    def __init__(self):
        self.levels: list[float] = []
        self.spoken = 0      # chunks that sounded like speech
        self.quiet = 0       # quiet chunks in a row since then

    def add(self, level: float) -> bool:
        """Feed one loudness value; True means the recording should end."""
        self.levels.append(level)
        recent = sorted(self.levels[-50:])
        background = recent[len(recent) // 5]
        if level > max(250, background * 2.5):
            self.spoken += 1
            self.quiet = 0
        else:
            self.quiet += 1
        if self.heard:
            return self.quiet >= PAUSE * 10
        return len(self.levels) >= NO_SPEECH * 10

    @property
    def heard(self) -> bool:
        return self.spoken >= 3


class Listener:
    """Records one message at a time and turns it into text."""

    def __init__(self):
        self._busy = threading.Lock()
        self._finish = threading.Event()
        self._recorder = None
        self._helper = None
        self._model = ""     # what the helper has loaded
        self._helper_lock = threading.Lock()

    def finish(self) -> None:
        """End the recording now and use what was said so far."""
        self._finish.set()

    def close(self) -> None:
        for process in (self._recorder, self._helper):
            if process and process.poll() is None:
                process.kill()

    def listen(self, language: str = "en", hold: bool = False):
        """Yield progress: ready, level, transcribing, and finally heard.
        hold: a key is held down, so only letting go ends it, never a pause."""
        if not can_listen():
            raise VoiceError("The speech tools were not found on this computer.")
        if not self._busy.acquire(blocking=False):
            raise VoiceError("Already listening.")
        # Loading a large model into a full computer could close someone's work.
        if not self._ready(language) and _free_memory() < ROOM:
            self._busy.release()
            raise VoiceError("There isn't enough free memory to listen in this language. "
                             "Close something you aren't using, then try again.")
        try:
            self._finish.clear()
            # Load the model while the person talks, so there is less to wait for.
            threading.Thread(target=self._start_helper, args=(language,), daemon=True).start()
            audio = yield from self._record(hold)
            yield {"transcribing": True}
            text = self._transcribe(audio, language)
            if not text:
                raise VoiceError(self._why_nothing(audio))
            yield {"heard": text}
        finally:
            self._busy.release()

    def _record(self, hold: bool = False):
        self._recorder = subprocess.Popen(
            ["arecord", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(RATE), "-c", "1"],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        detector, audio, ready = SpeechDetector(), bytearray(), False
        started = time.monotonic()
        try:
            while True:
                chunk = self._recorder.stdout.read(CHUNK)
                if not chunk:
                    raise VoiceError("The microphone stopped. Check that one is connected.")
                if not ready:
                    # Bluetooth mics send pure silence while they wake up.
                    ready = any(chunk) or time.monotonic() - started > WARM_UP
                    if self._finish.is_set():
                        raise VoiceError("Stopped before the microphone was ready.")
                    yield {"ready": True} if ready else {"waiting": True}
                    continue
                audio += chunk
                level = _level(chunk)
                yield {"level": round(min(1.0, level / 6000), 2)}
                if (detector.add(level) and not hold or self._finish.is_set()
                        or len(audio) >= LONGEST * RATE * 2):
                    break
        finally:
            self._recorder.kill()
            self._recorder.wait()
            self._recorder.stdout.close()
        if not detector.heard and not self._finish.is_set():
            raise VoiceError(self._why_nothing(bytes(audio)))
        return bytes(audio)

    @staticmethod
    def _why_nothing(audio: bytes) -> str:
        samples = array.array("h", audio)
        if not any(samples):
            return "The microphone is silent. It may be muted."
        if sum(abs(s) > 32000 for s in samples) > len(samples) * 0.05:
            return "The microphone is too loud to understand. Lower its input volume."
        return "I didn't catch that. Try again, a little closer to the microphone."

    def _ready(self, language: str) -> bool:
        """True when listening in this language loads nothing large."""
        model = _hearing(language)
        return model == MODEL or (self._model == model and self._helper is not None
                                  and self._helper.poll() is None)

    def _start_helper(self, language: str):
        model = _hearing(language)
        with self._helper_lock:
            running = self._helper is not None and self._helper.poll() is None
            if running and self._model != model:
                self._helper.kill()     # one model at a time keeps memory free
                self._helper.wait()
                running = False
            if not running:
                self._model = model
                self._helper = subprocess.Popen(
                    [_speech_python(), str(Path(__file__).resolve()), "--helper", model],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL)
            return self._helper

    def _transcribe(self, audio: bytes, language: str) -> str:
        helper = self._start_helper(language)
        try:
            helper.stdin.write(b"%d %s\n" % (len(audio), language.encode()) + audio)
            helper.stdin.flush()
            answer = json.loads(helper.stdout.readline())
        except (OSError, ValueError) as e:
            helper.kill()
            raise VoiceError("Speech recognition stopped. Try again.") from e
        if "error" in answer:
            raise VoiceError(f"Speech recognition failed: {answer['error']}")
        return answer["text"]


def speakable(text: str, language: str = "en") -> str:
    """Reply text without code and symbols, one sentence per line."""
    code, link = ON_SCREEN.get(language, ON_SCREEN["en"])
    text = re.sub(r"```.*?(```|$)", f"\n{code}\n", text, flags=re.S)
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"https?://\S+", link, text)
    text = re.sub(r"^\s*(#+|[-*•]|>)\s+", "", text, flags=re.M)
    text = re.sub(r"[*_`#|~]", " ", text)
    text = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF\uFE0F]\u200D?", "", text)
    lines = (re.sub(r"\s+", " ", part).strip()
             for part in re.split(r"(?<=[.!?])\s+|(?<=[।॥])\s*|\n+", text))
    return "\n".join(line for line in lines if re.search(r"\w", line))


class Speaker:
    """Reads one reply at a time; a new one replaces the old one."""

    def __init__(self):
        self._lock = threading.Lock()
        self._processes: list[subprocess.Popen] = []
        self._spare = None       # Piper with its voice loaded, waiting for words
        self._spare_for: list[str] = []
        self._spare_timer = None

    def _plan(self, language: str, pitch: float, speed: float, kind: str) -> tuple[list[str], int]:
        """The Piper command for a voice, and the rate to play its sound at."""
        program, voice = _piper(language, kind)
        if not program or not shutil.which("aplay"):
            raise VoiceError("No voice for this language is installed.")
        if kind == "male" and _kind(voice) == "male":
            pitch += 0.1  # avatar pitches deepen a female voice; this one is deep already
        try:
            rate = json.loads(Path(voice + ".json").read_text())["audio"]["sample_rate"]
        except (OSError, ValueError, KeyError) as e:
            raise VoiceError("The voice file is damaged.") from e
        # Playing it at another rate changes the pitch; length_scale keeps the pace right.
        return [program, "--model", voice, "--output_raw",
                "--length_scale", f"{pitch / speed:.3f}"], round(rate * pitch)

    @staticmethod
    def _start(command: list[str]) -> subprocess.Popen:
        return subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                stderr=subprocess.DEVNULL)

    def _drop_spare(self) -> None:
        if self._spare_timer:
            self._spare_timer.cancel()
        if self._spare:
            self._spare.kill()
            self._spare.communicate()
        self._spare = self._spare_timer = None

    def close(self) -> None:
        self.stop()
        with self._lock:
            self._drop_spare()

    def warm(self, language: str = "en", pitch: float = 1.0, speed: float = 1.0, kind: str = "") -> None:
        """Load the voice ahead of a reply: that takes over a second, and speaking then a third of one.
        It takes about 110 MB, so it is let go again when no reply comes."""
        command, _ = self._plan(language, pitch, speed, kind)
        with self._lock:
            ready = self._spare is not None and self._spare.poll() is None and self._spare_for == command
            if not ready and _free_memory() < SPARE_ROOM:
                return
            if ready:
                self._spare_timer.cancel()
            else:
                self._drop_spare()
                self._spare, self._spare_for = self._start(command), command
            self._spare_timer = threading.Timer(IDLE, self._let_go, (self._spare,))
            self._spare_timer.daemon = True
            self._spare_timer.start()

    def _let_go(self, spare) -> None:
        with self._lock:
            if self._spare is spare:
                self._drop_spare()

    def stop(self) -> None:
        with self._lock:
            for process in self._processes:
                if process.poll() is None:
                    process.kill()
            self._processes = []

    def say(self, text: str | queue.Queue, language: str = "en", pitch: float = 1.0,
            speed: float = 1.0, kind: str = "", on_level=lambda level: None) -> None:
        """Speak and return when finished or stopped. on_level hears how loud
        the voice is as it plays, 0 to 1, so that a mouth can follow it.

        text can also be a queue of whole sentences, for a reply that is still
        being written. None in the queue ends it."""
        if isinstance(text, str):
            pieces = queue.Queue()
            if not speakable(text, language):
                return
            pieces.put(text)
            pieces.put(None)
        else:
            pieces = text
        command, rate = self._plan(language, pitch, speed, kind)
        self.stop()
        with self._lock:
            # Piper sends each sentence on as soon as it is made.
            if self._spare and self._spare.poll() is None and self._spare_for == command:
                piper, self._spare = self._spare, None
                self._spare_timer.cancel()
            else:
                piper = self._start(command)
            player = subprocess.Popen(
                ["aplay", "-q", "-t", "raw", "-f", "S16_LE", "-r", str(rate), "-c", "1"],
                stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self._processes = [piper, player]
        threading.Thread(target=self._feed, args=(piper, pieces, language), daemon=True).start()
        self._pass_on(piper, player, rate, on_level)
        # Negative codes mean stop() ended it, which is not a problem.
        if player.wait() > 0 or piper.wait() > 0:
            raise VoiceError("The reply could not be played. Check your speakers.")

    @staticmethod
    def _feed(piper, pieces: queue.Queue, language: str) -> None:
        """Give Piper the words as they come, until they end or it is stopped."""
        quiet_since = time.monotonic()
        try:
            while piper.poll() is None and time.monotonic() - quiet_since < LONGEST_GAP:
                try:
                    piece = pieces.get(timeout=0.5)
                except queue.Empty:
                    continue
                if piece is None:
                    break
                quiet_since = time.monotonic()
                if words := speakable(piece, language):
                    piper.stdin.write(words.encode() + b"\n")
                    piper.stdin.flush()
        except OSError:
            pass                               # stopped
        finally:
            try:
                piper.stdin.close()
            except OSError:
                pass

    def _pass_on(self, piper, player, rate: int, on_level) -> None:
        """Hand the sound to the player, and report its loudness as it is heard."""
        levels: list[float] = []
        started, ended = threading.Event(), threading.Event()
        size = rate // 20 * 2                  # a twentieth of a second
        first = 0.0                            # when the first sound was handed over

        def report():
            started.wait()
            begin = time.monotonic() + SOUND_DELAY
            try:
                while not ended.wait(0.05):
                    at = int((time.monotonic() - begin) * 20)
                    on_level(levels[at] if 0 <= at < len(levels) else 0.0)
            except OSError:
                self.stop()                    # the page closed, so be quiet too

        reporter = threading.Thread(target=report, daemon=True)
        reporter.start()
        try:
            while chunk := piper.stdout.read(size):
                # The next sentence may come late. That silence was heard too.
                first = first or time.monotonic()
                missed = int((time.monotonic() - first) * 20) - len(levels)
                levels.extend([0.0] * missed)
                levels.append(min(1.0, _level(chunk) / 5200) ** 0.8)
                player.stdin.write(chunk)
                player.stdin.flush()           # or Python keeps back seconds of sound
                started.set()
            player.stdin.close()
        except OSError:
            pass                               # stopped, or the speakers went away
        finally:
            piper.stdout.close()
            try:
                player.stdin.close()
            except OSError:
                pass
            player.wait()
            ended.set()
            started.set()
            reporter.join()


listener = Listener()
speaker = Speaker()
atexit.register(listener.close)
atexit.register(speaker.close)


def _window(used: int) -> int:
    """How much of the usual 30 seconds (3000 steps) a large model should look at.

    Less is much quicker, but with under 10 seconds, or no pause at the end, it repeats itself.
    """
    return min(3000, max(1000, (used + 501) // 2 * 2))


def _cuts(levels: list[float]) -> list[int]:
    """Where to cut a long recording, given its loudness for each tenth of a second.

    Pieces are 12 to 20 seconds and end at the quietest moment, so no sentence
    runs into the end of what the model can hear at once.
    """
    cuts, start = [], 0
    while len(levels) - start > 200:
        start += 120 + min(range(80), key=lambda i: levels[start + 120 + i])
        cuts.append(start)
    return cuts


def _helper(name: str) -> None:
    """Runs in the speech environment: audio in on stdin, text out as JSON."""
    import select

    import numpy as np
    import faster_whisper

    WhisperModel = faster_whisper.WhisperModel

    class Quick(WhisperModel):
        """Skips most of the silence that is added after a short recording."""

        def encode(self, features):
            loud = np.flatnonzero(features.reshape(-1, features.shape[-1]).any(axis=0))
            used = int(loud[-1]) + 1 if loud.size else 0
            return super().encode(np.ascontiguousarray(features[..., :_window(used)]))

    if name != MODEL:
        WhisperModel = Quick

    def load():
        try:  # use the copy on disk without going online
            return WhisperModel(name, device="cpu", compute_type="int8",
                                local_files_only=True)
        except Exception:
            return WhisperModel(name, device="cpu", compute_type="int8")

    model = load()
    while True:
        if name != MODEL and not select.select([sys.stdin], [], [], IDLE)[0]:
            return
        header = sys.stdin.buffer.readline()
        if not header:
            return
        size, language = header.decode().split()
        audio = sys.stdin.buffer.read(int(size))
        try:
            sound = np.frombuffer(audio, np.int16).astype(np.float32) / 32768
            pieces = [sound]
            if name != MODEL:
                step = RATE // 10
                levels = [float(np.abs(sound[i:i + step]).mean()) for i in range(0, len(sound), step)]
                pieces = np.split(sound, [cut * step for cut in _cuts(levels)])
            how = {} if name == MODEL else {
                "beam_size": 1, "temperature": 0, "without_timestamps": True,
                "condition_on_previous_text": False,
                "max_new_tokens": 440}
            parts = [part.text.strip() for piece in pieces
                     for part in model.transcribe(piece, language=language, vad_filter=True, **how)[0]]
            answer = {"text": " ".join(parts).strip()}
        except Exception as e:
            answer = {"error": str(e)}
        print(json.dumps(answer), flush=True)


if __name__ == "__main__" and "--helper" in sys.argv:
    os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
    _helper(sys.argv[-1])
