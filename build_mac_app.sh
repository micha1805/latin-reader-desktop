#!/usr/bin/env bash
# Build the double-clickable Mac app. The voice model is not inside the app.
set -euo pipefail
cd "$(dirname "$0")"

if [[ "$(uname -s)" != "Darwin" ]]; then
  echo "LatinReader.app has to be built on a Mac."
  echo "This computer is $(uname -s). Run this script on your Mac."
  exit 1
fi

if [[ ! -d .venv ]]; then
  echo "No .venv yet. Creating one and installing the libraries…"
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
fi

echo "Installing libraries…"
.venv/bin/pip install -r requirements.txt

echo "Building LatinReader.app. This can take a few minutes."
.venv/bin/pyinstaller --noconfirm --clean latin_reader.spec

echo
echo "Built: $(pwd)/dist/LatinReader.app"
echo "The voice model is not inside the app."
echo "Put orberg.onnx and orberg.onnx.json in:"
echo "  \$HOME/Library/Application Support/LatinReader/"
echo
echo "Noise removal uses the separate deep-filter 0.5.6 program."
echo "That program is not inside the app. See the README for where to put it."
echo
echo "The first time you open the app, macOS may block it because it is not signed."
echo "Right-click LatinReader.app, choose Open, then click Open again."
