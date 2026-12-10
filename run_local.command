#!/bin/zsh
cd -- "$(dirname -- "$0")" || exit 1
exec python3 code/app.py --port 8765
