#!/usr/bin/env bash
# Start the KonDream server and chat page on Linux (Vulkan local voice is supported).
set -euo pipefail
cd "$(dirname "$(readlink -f "$0")")"

PY=.petservice/bin/python
if [[ ! -x "$PY" ]]; then
    echo "Missing $PY. Create a Python 3.12 environment in .petservice first." >&2
    exit 1
fi
# --stop cannot be combined with --open.
if [[ " $* " == *" --stop "* ]]; then
    exec "$PY" -u -m pet_voice.server "$@"
fi
exec "$PY" -u -m pet_voice.server --chat --open "$@"
