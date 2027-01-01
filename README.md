# Hika

A small chat assistant. No API keys, no accounts, nothing to install except
Python 3.11 or newer.

```bash
python3 app.py
```

It opens in its own window and stops when you close it. Without GTK and
WebKit (most non-Linux systems) it opens in your browser instead; use
`--browser` to choose that yourself.

- **Online** uses Pollinations, a free public service. Messages leave your
  computer, and replies can be slow when it is busy.
- **This computer** uses a model from [Ollama](https://ollama.com). Private and
  works offline.
- **Automatic** picks your local model if there is one, otherwise online.

## What is in each file

- `app.py`: the server and window. Avatars, personality and languages are at the top.
- `actions.py`: opening, finding, volume and permissions. No AI is involved here.
- `quick.py`: sums, units, times and dates, worked out by the app itself.
- `radio.py`: music by kind, from free internet radio. `windows.py`: apps side by side.
- `discord.py`: posts to your channel, always after a yes.
- `guide.py`, `screen.py`: Hika shows how things are done with the real cursor. The
  lessons are at the top of `guide.py`.
- `watch.py`: talks to the Fire-Boltt watch. Reminders buzz it, Hika's
  own notices (not songs) land in its messages, and chat understands
  "buzz my watch", "send ... to my watch", its battery, steps and face.
- `update.py`: an open window takes in changed files by itself, once nothing is going on.
- `alerts.py`: copies Discord, email and calendar notifications to the watch. Say "turn
  off discord alerts on my watch" to change it. Apps and websites are at the top.
- `reminders.py`: understanding and saving reminders and timers.
- `thread.py`, `bluetooth.py`: the notch, which also works without Hika.
- `hands.py`: hand control through the camera.
- `voice.py`, `media.py`, `stats.py`: speech, the music player, live system numbers.
- `desktop.py`: widgets on the desktop itself. They keep running when Hika is closed.
- `hika.py`, `drawing.py`: Hika on the desktop, and how the character is drawn.
- `index.html`, `style.css`, `ui.js`: everything you see. `themes.js` has the themes
  and `widgets.js` the home screen.

Files that can run as programs always need a yes before they open. Requests that act
on this computer — open, find, controls — are handled here and never sent to the
online AI. Two things do send text to the AI, which may be the free online service:
summarizing a file or page sends that text, and a chat falls back to the online
service if your local model can't answer (Hika tells you when it does). Permissions
are in Settings.

## The terminal

Ask with the word terminal or with backticks, such as *run ls in the terminal*. Hika shows the
exact command and its folder, and runs it only when you click **Approve**. **Allow until Hika
closes** covers that one command in that one folder. **Stop** ends it, closing Hika does too, and
nothing runs longer than two minutes. Commands run as you, so they can change or delete your
files. The output is not sent to the AI. Turn the terminal off under *What Hika can do* in
Settings.

### Git

In a project folder, ask *what's changed*, *show my changes*, *last 5 commits* or *what branch am
I on*, and Hika shows it straight away. If the project's own settings could start another program,
Hika asks first. Anything that changes the project, such as *commit "fix the login bug"*, *push*
or a git command you type, shows the exact command and waits for your yes, every time.

## Arduino and other boards

Plug the board in with a USB cable, turn on *Connecting to boards over USB* in Settings and say
*connect to the arduino*. Hika shows what the board sends, and you can send it a line back; the
first one on each connection asks, since it may move something. Hika finds a real Arduino by
itself and asks about other USB chips. What a line does is up to the program on the board. An Uno
may restart when Hika connects. If the port is refused on Linux, run
`sudo usermod -aG dialout $USER` once and restart the computer.

## Music, windows, Discord and email

Music comes from [Radio Browser](https://www.radio-browser.info), a free public list;
only the kind of music is sent. It stops when you close Hika. Songs and videos by
name play on YouTube, or on Spotify if you opened that last.

Side by side uses the keyboard through the desktop's own permission window, which
appears every time. Discord needs a webhook link from your channel, added in Settings
and kept in the system's password store. Email drafts open in Gmail or your email app
and are never sent for you. When you give only a topic, the AI writes the words: the
topic and the person's name are sent to it, but not the address.

## Hika shows you how

Ask "show me how to turn on night light" or "click the Save button". Ubuntu asks first,
every time. Escape, **Stop Hika** or the orange button in the top bar ends it. A lesson
points at its last button and leaves it to you; start with "control my screen and" to
have it pressed. Deleting, sending, paying and similar buttons need a yes first.

It finds buttons through the accessibility service, so this must be on (then log out
and in once): `gsettings set org.gnome.desktop.interface toolkit-accessibility true`.
It reads only names and places of buttons. Some apps, many games among them, show it
nothing. Keep your hand off the mouse while Hika moves it, and it expects one screen.

## Quick answers

Greetings, sums, units and the time are answered by the app itself. "What is a volcano?" or
"Who is Ada Lovelace?" comes from Wikipedia, which gets only that subject. Everything else
goes to the AI. **What Hika can do** in Settings turns each ability on or off.

## Voice

The **Voices** button in the left bar is where you pick who you talk to. Each one has their
own voice and manner, set in `AVATARS` in `app.py`.

Press **Mic**, wait for "Listening", and talk. It stops when you pause. Replies
are read aloud unless you turn that off. Speech is handled on your computer and
recordings are never saved; the text is then sent like a typed message.

Voice needs `arecord` and `aplay` (Linux), plus faster-whisper and Piper. It uses
the copies installed with Mitsu in `~/.venvs/mitsu` and
`~/.local/share/mitsu/voices`, so keep those. Without them, text chat still works.
The accuracy setting is at the top of `voice.py`, and languages are in Settings.
English and Hindi can be read aloud. Other languages need a Piper voice in
`~/.local/share/jarvis/voices` (the `.onnx` file and its `.onnx.json`).

The Hindi voices, Pratham (male) and Priyamvada (female), come from
[Piper voices](https://huggingface.co/rhasspy/piper-voices/tree/main/hi/hi_IN) and
are licensed CC BY-NC-SA 4.0: **non-commercial use only**, with credit. They are not
part of this folder. Leave them out of anything you sell.

Hindi speech is understood by its own, larger model in
`~/.local/share/jarvis/listening/hi`: [whisper-small-hindi by
Collabora](https://huggingface.co/collabora/faster-whisper-small-hindi), CC BY 4.0,
so credit Collabora if you share it. It loads when you speak Hindi, is unloaded
after five quiet minutes, and needs some free memory. Every other language uses the
small model. Another language can have its own model in a folder named after it.

## Home screen widgets

Choose, move and remove them in Settings. Besides this computer, music, date, to-do,
reminders, calendar and notes there are a focus timer, quick open, radio, internet
speed, the programs using the most memory, the weather for the next days, a world
clock, a countdown, glasses of water, the volume, a calculator, a money converter, daily
habits, a stopwatch and tic-tac-toe. Exchange rates come from [Frankfurter](https://frankfurter.dev),
which needs no key. What you put in them stays on this computer.

## Anime mode

Hika ships with an **Anime** theme (dark sakura night, pink and cyan glow, petals
drifting behind the app) and a cast of **20 character voices** in the Voices window
(ten boys, ten girls) alongside the original six. Each has its own manner and a
pitch/speed voice shaped from the installed Piper voice (an approximation, not the
real actor). And when you switch language mid-chat — type Japanese, Korean, Hindi,
even romaji like *yowai* — Hika reacts like an anime power-up ("Nani?! A Japanese
shift… you've leveled up.") and then answers. English stays normal.

## Your profile

On first open, Hika asks your name, and you can add a photo. It greets you by name
and shows a small picture in the top bar. Your name and photo are kept on this
computer only (in the app's own storage) — there is no password and nothing is sent
online. Change it or sign out under **You** in Settings.

## Pictures, beats, pixel art and quiet

The left bar has four studios. **Make pictures** turns words into a picture through
[Pollinations](https://pollinations.ai) (free, no key; it adds a small mark). You can
also just ask Hika "draw a cat on the moon". **Beat maker** and **Relax** (rain, sea,
wind, fire and a breathing circle) make their sound in the app itself, downloading
nothing. **Pixel art** is a 24x24 drawing pad. Pictures are saved in `Pictures/Hika`.

## On your desktop, until you hide it

When Hika does something, a card with the answer stays above your other windows until
you say "hide it" (drag it anywhere). Turn this off, or limit it to when you're in
another app, in Settings. Needs the same desktop support as the rest of Hika on the
desktop (`card.py`).

## Quick answers

Weather, news (BBC), currency, word meanings, "how many days until...", battery and
storage, a coin flip or a dice roll are answered straight away. The online ones send
only the city, subject or word, and can be switched off in Settings.

## A pixel character

Hika on the desktop is a pixel-art girl (`chibi.png`) who blinks, talks, waves and walks.

## Hand control

Turn it on in the left column. Ubuntu asks you first, every time, and the camera
starts only after you agree. Your hand moves the pointer, a quick pinch clicks,
and holding the pinch while you move drags. Near the edge of the camera's picture
the pointer glides on by itself; move back a little to stop it. **Turn off**, **Camera on. Stop**, Escape or
closing the app ends it, and so does three minutes without a hand.

Pictures are used in memory to find your hand and are never saved or sent. It needs
PyAV and ONNX Runtime (in `~/.venvs/mitsu`) and two model files from
[OpenCV Zoo](https://github.com/opencv/opencv_zoo) (Apache 2.0) in
`~/.local/share/jarvis/models`: `palm_detection_mediapipe_2023feb.onnx` and
`handpose_estimation_mediapipe_2023feb.onnx`. Without them the section is hidden.
How firm a pinch must be is at the top of `hands.py`.

## Reminders and timers

Ask Hika for a reminder, timer or alarm by voice or typing. Thread counts down
and shows it with a sound, even after you close Hika. They are saved in
`~/.local/share/jarvis/reminders.json` and never sent online. If Thread was not
running when one was due, it shows as missed the next time Hika or Thread opens;
"Start when I log in" in Thread's options avoids that. Reminders and alarms can
repeat daily or on chosen weekdays. **Done** keeps the next one; **Cancel** ends them all.


## AI apps (optional)

Hika needs no key. If you have one for Claude, ChatGPT, Gemini, Groq, OpenRouter or Mistral,
choose the app at the top of Settings and paste it. The app that answers has a green dot, there
and at the top of the window. Keys are kept in the system's password store, sent only to their
own service and never shown again (`keys.py`). The service may charge your account.

## Hold Alt to talk

Hold **Alt**, talk, and let go. In Hika's own window this works straight away. To use it in every
app, press **Turn on** in Settings under *Voice and language*, then log out and in once. That adds a
small add-on to the GNOME desktop (`holdkey.js`), which sees only whether Alt is held, never what
you type. **Turn off** removes it again. Hika needs to be open. In a browser on a Mac the key is
Command, but the app itself is made for Linux.

## A Fire-Boltt watch

Put the watch's Bluetooth address in `~/.local/share/jarvis/watch.json`, like
`{"address": "AA:BB:CC:DD:EE:FF"}`.

## Thread

A notch at the top of the screen with music, Bluetooth and battery. Open it from
Hika or the apps menu, or run `python3 thread.py`; it needs only `thread.py`,
`media.py`, `bluetooth.py`, `reminders.py`, `stats.py` and `icon.svg`. The first time, the desktop
asks which key should open it. Super+T is suggested because Ctrl+T is "new tab" in
browsers. You can change it later in the system's keyboard or app settings.

Weather comes from Open-Meteo and is off until you enter a city.

Chats are saved only on your computer. Change the name and personality at the
top of `app.py`. Run the tests with `python3 -m unittest -v`.

The look is adapted from [Mitsu](https://github.com/virat013S/mitsu), used under
the MIT license. Keep `LICENSE-MITSU` with any copy you share.
