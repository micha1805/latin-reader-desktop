# Latin Reader

A Mac window that reads Latin aloud with your Piper voice.

The voice files stay on your Mac. They are not in this repo, and the app does not download them.

You need a Mac, Python 3.11 or newer, and the two voice files `orberg.onnx` and `orberg.onnx.json`.

## 1. Get the code

Open Terminal and run:

```bash
git clone https://github.com/micha1805/latin-reader-desktop.git
cd latin-reader-desktop
```

## 2. Put the voice in `models/`

Copy both files into the `models` folder inside this project:

- `models/orberg.onnx`
- `models/orberg.onnx.json`

They must sit side by side. Git ignores them. Do not commit them.

The built app does not look in `models/`. For that app, put the same two files in:

`~/Library/Application Support/LatinReader/`

If the voice is not in either place, the first launch asks you to choose `orberg.onnx`. The `.json` file must be in the same folder. The app remembers that choice. **Voice → Choose voice model…** changes it later.

Each time the app starts, it uses the first voice it finds:

1. This project's `models` folder, only when you run `./run.sh` (not the built app).
2. `~/Library/Application Support/LatinReader/orberg.onnx`
3. The file you last chose with **Voice → Choose voice model…**

## 3. Run it

From this folder:

```bash
./run.sh
```

The first run creates a `.venv` and installs the libraries. That can take a few minutes.

If this folder already had a `.venv` from an older copy of the app, install the new library once:

```bash
.venv/bin/pip install -r requirements.txt
```

Paste Latin into the big box. Letters with macrons (ā ē ī ō ū) are fine. Press **Play**.

## 4. Noise removal

Each sentence is cleaned with DeepFilterNet before it plays. This is on by default.

The cleaner is a separate program, `deep-filter` version 0.5.6. It is not a Python library, and `./run.sh` does not install it. The program already contains its model. The app does not download one.

The app resamples each sentence to 48 kHz, which is the rate DeepFilterNet expects, runs `deep-filter -D`, and limits the level so the audio does not clip. Play, Pause, Stop, and the sentence highlight keep working while that runs.

### Install deep-filter on your Mac

1. Download the file that matches your Mac. Apple menu → About This Mac. If Chip says Apple, use the first file. If it says Intel, use the second.

   Apple silicon:

   `https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-aarch64-apple-darwin`

   Intel:

   `https://github.com/Rikorose/DeepFilterNet/releases/download/v0.5.6/deep-filter-0.5.6-x86_64-apple-darwin`

2. Move it into place and allow it to run. On an Intel Mac, change the file name in the `mv` line to the Intel download.

```bash
mkdir -p "$HOME/Library/Application Support/LatinReader"
mv ~/Downloads/deep-filter-0.5.6-aarch64-apple-darwin "$HOME/Library/Application Support/LatinReader/deep-filter"
chmod +x "$HOME/Library/Application Support/LatinReader/deep-filter"
xattr -d com.apple.quarantine "$HOME/Library/Application Support/LatinReader/deep-filter"
"$HOME/Library/Application Support/LatinReader/deep-filter" -V
```

The last line should print `deep_filter 0.5.6`.

You can instead put a program named `deep-filter` on your PATH, or set `DEEP_FILTER` to the full path of the program. The app checks `DEEP_FILTER` first, then `~/Library/Application Support/LatinReader/deep-filter`, then `PATH`.

### Turn it off

**Voice settings**, under the text, has a **Noise removal** checkbox. **Voice → Noise removal** is the same switch. **Reset to defaults** turns it back on. The choice is remembered with the other voice settings.

A change applies to the next sentences. The sentence already playing finishes as it is.

If `deep-filter` is missing or a sentence cannot be cleaned, that sentence plays without cleaning. A warning is written to `~/Library/Application Support/LatinReader/LatinReader.log`. The app keeps going.

## 5. Build a double-clickable app

On your Mac, from this folder:

```bash
./build_mac_app.sh
```

This creates `dist/LatinReader.app`. The voice is not inside the app. Put the two files in `~/Library/Application Support/LatinReader/`, or choose the `.onnx` file from the Voice menu.

`deep-filter` is not inside the app either. Install it as described above. The built app looks in the same places.

You can drag `LatinReader.app` to your Applications folder.

The app is not signed. The first time you open it:

1. Right-click `LatinReader.app`.
2. Choose **Open**.
3. Click **Open** in the dialog.

If it still refuses: open **System Settings → Privacy & Security** and click **Open Anyway**.

If something goes wrong, details are written to:

`~/Library/Application Support/LatinReader/LatinReader.log`

## How to use the window

- **Play** starts at the highlighted sentence. Press it again (**Pause**) to stop in the middle of that sentence. **Play** continues from that spot.
- **Stop** goes back to the start of the current sentence. The next **Play** starts there.
- The sentence being read is highlighted, and the window scrolls to keep it on screen. There is no word-by-word highlight.
- While audio is stopped, you can type and paste. A click chooses the sentence **Play** will start from, and the text cursor stays where you clicked. Dragging a selection does not change the sentence.
- While audio is playing or paused, the text is locked. Click another sentence to jump there.
- When the passage finishes, **Play** starts again from the top.
- A sentence ends at `.` `?` `!` `;` `:` or an ellipsis (`…` or `...`). A closing quote or bracket after that mark stays with the sentence, as in `est."`. A blank line ends a sentence too, and the blank line is skipped. A single line break inside a paragraph is read as a space, so pasted text that wraps at the edge of the page stays one sentence. The highlight covers the whole sentence, including the wrapped lines. A period after a single letter, a number, or a short form such as `M.` or `etc.` stays with the rest of the paragraph.
- **Voice settings**, under the text, opens five sliders and **Noise removal**. **Speed** is slower on the left and faster on the right; 100% is the normal pace. **Expressiveness** and **Rhythm variation** start at the voice file's own values. **Comma pause** (0.25 seconds) is a breath after each comma. **Sentence pause** (0.6 seconds) is the silence after each sentence. **Noise removal** cleans each sentence with DeepFilterNet. It is on by default. **Reset to defaults** puts the sliders back and turns noise removal on. The choices are remembered. A change applies to the next sentences; the one already playing finishes as it is. Pause and Stop still work during a pause.
- **Voice → Noise removal** is the same switch as the checkbox.
- **Playback → Play / Pause** is Command-Return. **Playback → Stop** is Command-Period.

The app sends the spelling, including macrons, to your Piper voice. Pronunciation is whatever that voice does.

## Roadmap

- **Voice picker:** choose the reading voice from a list of installed voice models (for example several Piper voices in the `models` folder or in Application Support), instead of a single model.
