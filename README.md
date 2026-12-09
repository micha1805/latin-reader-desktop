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

Paste Latin into the big box. Letters with macrons (ā ē ī ō ū) are fine. Press **Play**.

## 4. Build a double-clickable app

On your Mac, from this folder:

```bash
./build_mac_app.sh
```

This creates `dist/LatinReader.app`. The voice is not inside the app. Put the two files in `~/Library/Application Support/LatinReader/`, or choose the `.onnx` file from the Voice menu.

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
- **Voice settings**, under the text, opens five sliders. **Speed** is slower on the left and faster on the right; 100% is the normal pace. **Expressiveness** and **Rhythm variation** start at the voice file's own values. **Comma pause** (0.25 seconds) is a breath after each comma. **Sentence pause** (0.6 seconds) is the silence after each sentence. **Reset to defaults** puts those back. The choices are remembered. A change applies to the next sentences; the one already playing finishes as it is. Pause and Stop still work during a pause.
- **Playback → Play / Pause** is Command-Return. **Playback → Stop** is Command-Period.

The app sends the spelling, including macrons, to your Piper voice. Pronunciation is whatever that voice does.

## Roadmap

- **Voice picker:** choose the reading voice from a list of installed voice models (for example several Piper voices in the `models` folder or in Application Support), instead of a single model.
