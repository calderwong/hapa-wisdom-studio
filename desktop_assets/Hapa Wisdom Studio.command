#!/bin/zsh
# Managed by Hapa Wisdom Studio desktop lifecycle. Do not add credentials here.
set -eu

SUPPORT_ROOT="${HAPA_WISDOM_STUDIO_SUPPORT_ROOT:-$HOME/Library/Application Support/Hapa Wisdom Studio}"
exec /usr/bin/python3 "$SUPPORT_ROOT/runtime/control_runner.py"
