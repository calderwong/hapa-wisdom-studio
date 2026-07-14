#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

CATALOG="${HAPA_WISDOM_STUDIO_CATALOG:-$HOME/Desktop/boba-tea-strum-set/hapa_card_catalog.csv}"
if [[ -f "$CATALOG" ]]; then
  python3 -m hapa_wisdom_studio import-cards "$CATALOG" >/dev/null
fi

python3 -m hapa_wisdom_studio serve "$@"
