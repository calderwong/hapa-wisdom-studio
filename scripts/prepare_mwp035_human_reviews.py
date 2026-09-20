#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.literary_review import build_worksheet


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare the two still-blinded MWP-035 human literary review worksheets.")
    parser.add_argument("--directory", required=True)
    args = parser.parse_args()
    directory = Path(args.directory)
    blind = json.loads((directory / "blind-outputs.json").read_text(encoding="utf-8"))
    packet = json.loads((directory / "sealed-literary-review-packet.json").read_text(encoding="utf-8"))
    intake = directory / "human-review-intake"
    intake.mkdir(parents=True, exist_ok=True)
    written = []
    for reviewer in packet["reviewers"]:
        seat = reviewer["reviewerSeatId"]
        suffix = seat.rsplit("-", 1)[-1]
        path = intake / f"reviewer-{suffix}.json"
        worksheet = build_worksheet(blind, packet, seat)
        if path.exists():
            existing = json.loads(path.read_text(encoding="utf-8"))
            if existing.get("blindOutputSetDigest") != worksheet["blindOutputSetDigest"] or existing.get("reviewerSeatId") != seat:
                raise SystemExit(f"refusing to overwrite drifted worksheet: {path}")
            pristine = (
                existing.get("sealed") is False
                and all(
                    isinstance(row, dict)
                    and row.get("abstain") is False
                    and row.get("notes") is None
                    and row.get("uncertainty") is None
                    and isinstance(row.get("scores"), dict)
                    and all(value is None for value in row["scores"].values())
                    for row in existing.get("reviews", [])
                )
            )
            if existing != worksheet:
                if not pristine:
                    raise SystemExit(f"refusing to overwrite a reviewer-edited worksheet: {path}")
                path.write_text(json.dumps(worksheet, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
                written.append(str(path))
        else:
            path.write_text(json.dumps(worksheet, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            written.append(str(path))
    print(json.dumps({"ok": True, "directory": str(intake), "written": written}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
