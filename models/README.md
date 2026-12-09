# Voice model

Copy these two files into this folder when you run Latin Reader with `./run.sh`:

- `orberg.onnx`
- `orberg.onnx.json`

They must sit side by side. The app does not download them.

Git ignores everything in this folder except this file. Do not commit the voice.

`./run.sh` looks here first. The double-clickable app does not look here. For that app, put the same two files in:

`~/Library/Application Support/LatinReader/`

If the voice is not in either place, the app asks you to choose `orberg.onnx` and remembers that choice.
