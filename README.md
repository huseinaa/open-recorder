<img src="src/open_recorder/assets/icon.png" alt="Open Recorder logo" width="96">

# Open Recorder

A free screen + webcam recorder **and editor** for Windows. I built it to film the lectures for my
coding program, because I wanted something free and stable that does exactly this. It records your
screen and your face at the same time, shows your face in a round bubble while you talk, and the
controls never show up in the video.

Then you edit right there: a simple timeline to cut, trim and move clips, your face as a circle or
a square anywhere on the frame, landscape or vertical, and an AI that makes the cuts for you on
your own Claude or ChatGPT subscription.

It's the tool I use every day. Here's how to use it too.

---

## What it does

- **Records your screen and your webcam as two separate files**, so in the edit you can move your
  face, resize it, or cut the screen without touching the voice.
- **Shows your face in a round bubble** in the bottom-left corner while you record, so you see what
  your viewers will see. Drag it anywhere.
- **The bar and the bubble are invisible to the recording.** You see them on your monitor, the
  video doesn't.
- **Pause and resume as many times as you want.** When you stop, you get one video, not a folder of
  pieces.
- **Crash safe.** If the PC, the recorder or ffmpeg dies mid-recording, everything up to the last
  second is kept and joined into a normal video the next time you open it.
- **Keeps the camera and the screen in sync.** The camera always starts a fraction of a second
  before the screen. Open Recorder measures that gap on every recording and writes it into the file
  (see [What you get](#what-you-get)).
- **Warns you when the mic goes silent**: a live level meter in the bar, and three beeps if the mic
  stops picking anything up while you record.
- **Keeps your screen awake while recording**, so Windows doesn't turn the display off in the middle
  of a long explanation.
- **Uses your graphics card to encode** (Nvidia, Intel or AMD), and your CPU if there isn't one.
- **Global hotkeys** that work while any other app is in front.

**And the editor:**

- **Projects.** Pick one folder on the first launch. *Record now* saves straight into it; every
  *New project* is a named folder inside it, and every take you record in a project lands on its
  timeline.
- **A simple timeline** with identical lanes that accept video, images, sound, text and blur clips.
  Restore trimmed footage by dragging an edge, and insert clips with later material moving together.
  Split, trim, move, delete, close gaps, split
  the sound from the picture, undo everything.
- **Your face where you want it.** Drag it, resize it, make it a circle or a rounded square. It
  starts bottom-left, the way it was recorded.
- **Any shape of video:** landscape 16:9, vertical 9:16 for Reels, Shorts and TikTok, square, or
  4:5. The layout follows: on 9:16 the screen sits across the top and your face in a tall rounded
  rectangle under it.
- **Blur** a part of the screen (a password, an email) for as long as you need.
- **Text and captions** with no image files: type the words, `*word*` colours one word, `{word}` makes it
  big. Arabic and English mix properly. Tajawal and Inter are built in (SIL Open Font License).
- **An AI that edits.** Ask "cut the silences" or "remove the repeated takes" and it changes the
  timeline. It runs on the Claude Code or Codex you already use, on your own subscription. Every AI
  edit is one Ctrl+Z.
- **Export** to an MP4 at the canvas size, with your graphics card doing the work.

---

## What you need

- **Windows 10 (version 2004 or newer) or Windows 11.** It's Windows only.
- **Python 3.10 or newer:** [python.org/downloads](https://www.python.org/downloads/). Tick
  "Add python.exe to PATH" in the installer.
- **ffmpeg**, the video engine. Open a terminal and run:
  ```
  winget install Gyan.FFmpeg
  ```
  Close the terminal and open a new one afterwards, so it can find ffmpeg.
- A webcam and a mic. Both are optional: it can record just the screen, or just the camera.

---

## Install (about 5 minutes)

**1. Install it**

```
pip install git+https://github.com/huseinaa/open-recorder.git
```

No git? Download the ZIP from the GitHub page (**Code > Download ZIP**), unzip it, open a terminal
in that folder and run `pip install .`

**2. Check everything**

```
open-recorder --check
```

Every line should say `OK`. A `MISS` line tells you exactly what to install. A `NOTE` is fine, it's
just worth knowing (for example, which screens get the fast capture).

**3. Put it on your Desktop**

```
open-recorder --shortcut
```

This makes an **Open Recorder** shortcut on your Desktop that opens it with no terminal window.

---

## Use it

Double-click the shortcut (or run `open-recorder` in a terminal). The first time, it asks for one
folder: your recordings and your projects all go in it.

Then you get the start screen:

- **Record now** opens the recorder bar. Takes are saved straight into your folder. When you stop,
  the editor offers to open the take.
- **New project** asks for a name and a canvas shape (landscape, vertical, square, portrait) and
  makes a folder for it inside your folder. Press **Record** in a project and every take you make
  lands at the end of its timeline.
- Your recent projects are underneath. *Open a folder* opens any folder of recordings as a project.
  Right-click a project (or use its **⋯** button) to rename it or delete it. Deleting sends its
  folder to the Recycle Bin, so you can restore it.

### Recording

When you record, the editor gets out of the way and a bar appears at the top of the screen with
three cards:

| Card | Toggle | Menu (the arrow) |
|---|---|---|
| **Screen** | record the screen or not | which monitor |
| **Camera** | record the webcam or not | which camera |
| **Mic** | record your voice or not | which microphone |

Then:

| Action | Button | Hotkey |
|---|---|---|
| Start recording | the big **rec** button | `Ctrl+Alt+R` |
| Pause / resume | pause | `Ctrl+Alt+P` |
| Stop and save | stop | `Ctrl+Alt+R` |
| Throw this recording away and start again | restart | |
| Open or change the save folder | the folder icon | |
| Shrink the bar to a small timer | the minimize icon | |

One beep = recording started (start talking after it). Two beeps = stopped and saved. Three fast
high beeps = something's wrong (the mic went silent, or the recording broke), and the bar says
which.

Want just the bar, no editor? `open-recorder --record`. Want the editor straight in one project
(from a script or a shortcut)? `open-recorder --open "C:\path\to\project"`.

### Editing

The editor has four panels: **Project** (your original source files) on the left, **Program** (the video)
in the middle, **Effect Controls** and **AI** on the right, and the **timeline** across the bottom.

- Drag a file to a gap on a lane, or double-click it to append it. Right-click a recorded source
  for **Add face and screen** to place both in sync.
- With Selection, drag either edge to shorten a clip or restore available footage within its lane.
  Use the Ripple tool to trim and shift later material.
- Each original file appears once in **Project**, including after splitting and trimming its clips.
- Ctrl-click to toggle clips, Shift-click to add them, or drag a selection box from empty timeline
  space. Drag any selected clip to move the group left, right, up or down with its spacing intact.
- A move or paste needs enough space for every clip on its destination lane. Drag beyond the top
  or bottom lane to create lanes. Escape cancels a drag.
- Edit clips independently or select several and choose **Link clips**. The timeline chain button
  controls whether active links select together. Right-click a clip from a legacy group and choose
  **Restore saved link** to reactivate the group.
- Copy or cut selected clips, then paste at the playhead onto the lowest unlocked lane with room.
  Pasting a group keeps its spacing. Right-click a timeline position for **Paste here** on that lane.
- Select your face clip and drag it on the video, pull a corner to resize it (a side to stretch it),
  and pick circle, square or none in the small bar above it. Double-click it, or press the crop
  button, to crop: drag the picture inside its box and scroll to zoom, the box stays put.
- Right-click a source file to delete it. It goes to the Recycle Bin, and its clips leave the
  timeline. A file you linked from another folder is only removed from the project.
- **Add Lane** adds an unnamed lane for any clip type. Each lane has hide, mute, lock and ordering
  controls. The blur and text buttons add a blur or a text clip at the playhead. Type a text clip's
  words and pick its size, colours, outline and pill in Effect Controls (or double-click it).
- **Export** (top right) renders an MP4 into the project's `Exports` folder.

| Shortcut | What it does |
|---|---|
| `Space` | play / pause |
| `V` / `C` / `B` / `H` | Selection (move and trim), Razor, Ripple trim, Hand |
| `S` | split at the playhead |
| `Delete` / `Shift+Delete` | delete / delete and close the gap |
| `Ctrl+C` / `Ctrl+X` / `Ctrl+V` | copy / cut / paste clips |
| `Ctrl+Z` / `Ctrl+Y` | undo / redo |
| `Left` / `Right` | one frame back / forward (`Shift` for one second) |
| `Home` / `End` | start / end |
| `+` / `-`, `Ctrl` + wheel | zoom the timeline around the playhead |
| `R` | record a take into this project |
| `Ctrl+E` | export |

---

## The AI

Open the **AI** tab. It walks you through two things:

**1. Connect Claude or Codex.** The AI is the command-line agent you already have, signed in with
your own account:

- **Claude**: install [Claude Code](https://docs.claude.com/en/docs/claude-code/setup), run
  `claude` in a terminal once and sign in. Then press **Connect Claude**.
- **Codex**: install the [Codex CLI](https://developers.openai.com/codex/cli), run `codex login`.
  Then press **Connect Codex**.

Connect both and the second one answers whenever the first is out of usage.

**2. Pick how your voice is transcribed**, so the AI knows what you said and can cut retakes and
mistakes, not only silences:

- **Whisper**: free, runs on your PC, nothing is uploaded. The app downloads it once (about 500 MB
  for the recommended size). The same as `pip install "open-recorder[ai]"`.
- **AssemblyAI**: more accurate, especially with mixed languages and fast speech. Needs your own API
  key from [assemblyai.com](https://www.assemblyai.com), and the sound of each take is uploaded to
  them.
- Or skip it: the AI can still cut silences.

Then just ask: *"cut the silences"*, *"remove the repeated takes"*, *"make it vertical"*, *"blur the
top right corner for the first 5 seconds"*, *"show just my face while I talk about why"*. The answer says
what changed, with an **Undo** button.

**It already knows how to edit.** Out of the box it follows a built-in editing guide: never cut inside a
sentence, keep the last clean retake, drop leftover stumbles, keep the quiet moments where you're doing
something on screen, and pick the layout from what's on screen (your face alone, the split, the screen
first with you small in the corner, a hard half-and-half split, or a small image over your face).

**Your own editing rules.** In **Settings > Your editing rules**, write how you like your videos cut, one
rule per line ("cut every pause longer than 0.8 s", "I speak English and Spanish in one sentence"). The
AI follows them on every edit, and they win over the built-in guide. They're saved on your computer
(`rules.md` in the settings folder), never in a project or in this repo.

**How it runs.** Open Recorder never signs you in to anything and never sees your password or
tokens. It runs the `claude` or `codex` program you installed, on your computer, with any API key
removed from its environment, so the work is billed to your subscription, not to a key. It sends
the AI the timeline and the transcript, never the video. (Anthropic doesn't allow third-party apps
to offer a Claude.ai login of their own, which is why it only uses the one you made yourself.)

---

## What you get

Every recording is a pair of files with the same id (the date and time you pressed record):

```
screen_20261105_194954.mp4   the screen, no sound
camera_20261105_194954.mp4   your webcam + your voice
```

With the camera switched off, your voice goes into the screen file instead.

**Syncing them in your editor.** The screen file carries a `screen_offset` tag: the seconds to add
to a time in the camera file to get the same moment in the screen file. It's usually around -0.5.
Read it with:

```
ffprobe -v error -show_entries format_tags=screen_offset -of csv=p=0 screen_20261105_194954.mp4
```

In practice: put the camera file on your timeline at 0, and the screen file at `-screen_offset`
seconds (so with -0.5, the screen starts 0.5 s later than the camera).

---

## Settings

Every toggle and device you pick in the bar is remembered. The settings file is at:

```
C:\Users\<you>\AppData\Local\Open Recorder\config.json
```

Close Open Recorder before editing it. The ones worth knowing:

| Setting | What it changes | Default |
|---|---|---|
| `output_dir` | the folder for recordings and projects (changeable in the editor's settings) | asked on first open |
| `fps` | frames per second of both files | `30` |
| `width`, `height` | the camera resolution it asks for first | `1920`, `1080` |
| `encoder` | `auto`, `h264_nvenc` (Nvidia), `h264_qsv` (Intel), `h264_amf` (AMD) or `libx264` (CPU) | `auto` |
| `quality` | lower = sharper and bigger files | `19` |
| `bubble_size` | the face bubble on screen, in pixels | `300` |
| `bubble_margin` | its distance from the corner, in pixels | `25` |
| `bar_scale` | the size of the bar (`1.0` = large) | `0.75` |
| `hotkey_record_stop`, `hotkey_pause` | for example `ctrl+alt+r`, `ctrl+shift+f9` | |
| `silent_mic_db`, `silent_mic_seconds` | how quiet, for how long, before the silent-mic beeps | `-75`, `4` |
| `theme` | colours, for example `{"accent": "#E5484D"}` for a red record button | |
| `claude_model`, `claude_effort` | the model and effort the AI uses with Claude (also in the editor's settings) | `sonnet`, `medium` |
| `codex_model`, `codex_effort` | the same for Codex (empty = Codex's default) | `""`, `medium` |
| `transcriber` | `whisper`, `assemblyai`, or `skip` | asked in the AI tab |
| `whisper_model`, `whisper_device` | `tiny`, `base`, `small` or `medium`; `cpu` or `cuda` | `small`, `cpu` |

The colour names for `theme` are in [`src/open_recorder/recorder/ui/theme.py`](src/open_recorder/recorder/ui/theme.py).

---

## If something goes wrong

- **Everything is logged** to `C:\Users\<you>\AppData\Local\Open Recorder\Logs\recorder.log`,
  ffmpeg's own messages included. That's the first place to look, and the file to attach if you
  open an issue.
- **"Recovered 1 recording from last time"** means the last session didn't close properly. Nothing
  was lost: it's saved in your folder like any other recording.
- **One screen says "slower capture" in `--check`.** Laptops with two graphics chips (the laptop
  screen on one, an external monitor on the other) are handled automatically. If a screen still
  can't use the fast capture, it records at about 18 fps instead of 30. Make sure the screen is
  awake when you run the check.
- **The camera shows "No picture".** Another app (Zoom, Teams, the Camera app) may be using it.
  Close that app, then pick the camera again from the camera menu.
- **A hotkey does nothing.** Another app has taken it. Change it in the settings file.

---

## For developers

```
git clone https://github.com/huseinaa/open-recorder.git
cd open-recorder
pip install -e ".[dev]"
pytest
```

`open-recorder --selftest` records, pauses and resumes twice, stops and quits on its own (about 25
seconds), which is the quickest way to check a recorder change end to end.
`open-recorder --visible` leaves the bar and bubble visible to capture, for taking screenshots of
the recorder itself. `open-recorder --debug` opens the editor with the web inspector.

`python tools/ui_harness.py OUT_DIR` drives the editor's real back end and page in a headless Edge
(needs `pip install playwright`), walks every screen and saves screenshots, with no window on your
screen. Add `--ai` to include one real AI edit.

`python tools/make_icon.py` draws the logo (the numbers for the ring and the colours are at the top
of the file) and writes every file that shows it: the app icon, the README image, the editor's
favicon and the mark in its top bar.

The code is in layers that only call downward: the page, then `editor/`, then the services, then
`core/`.

| Package | What's in it |
|---|---|
| `recorder/` | the recorder bar: state machine (`app.py`), ffmpeg capture, segments and crash recovery, screens, the bar and bubble UI |
| `core/` | the project model, the edit language (`core/ops/`, every change is an op), undo, default layouts per canvas shape. Pure Python, no I/O |
| `project/` | projects on disk: the root folder library, `project.json`, finding takes and pairing screen + camera |
| `media/` | ffprobe facts, thumbnail strips, waveforms, silence detection, all cached in the project |
| `export/` | the project as one ffmpeg command (`graph.py`, pure), masks, the running export |
| `ai/` | Claude and Codex runners, the fallback router, the answer schema, the prompt, one chat turn |
| `transcribe/` | Whisper and AssemblyAI behind one interface, the transcript cache |
| `editor/` | the window (pywebview), the local media server, the API the page calls, the session, background jobs, the link to the recorder |
| `editor/ui/` | the page: plain HTML, CSS and JavaScript modules, no build step |
| `ffmpeg.py`, `config.py`, `win32.py`, `check.py` | shared: finding ffmpeg, the settings file, Windows calls, `--check` |

---

Built by Husein, [unemployedhusein.com](https://unemployedhusein.com). If you record something with
it, send it to me. MIT licensed.
