#!/usr/bin/env bash
# Create the local environment if needed, then open the Latin Reader window.
set -euo pipefail
cd "$(dirname "$0")"

if [[ ! -d .venv ]]; then
  echo "Creating .venv and installing libraries. This can take a few minutes."
  python3 -m venv .venv
  .venv/bin/pip install --upgrade pip
  .venv/bin/pip install -r requirements.txt
fi

# shellcheck disable=SC1091
source .venv/bin/activate
exec python -m latin_reader_desktop
