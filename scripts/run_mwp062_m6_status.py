from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.m6_status import m6_status_document


DEFAULT_OUTPUT = ROOT / "reports" / "mwp-062-m6-status" / "2026-09-20" / "m6-status.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="Publish the deterministic M6 truth ledger")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    value = m6_status_document()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    try:
        output = args.output.relative_to(ROOT).as_posix()
    except ValueError:
        output = str(args.output)
    print(json.dumps({
        "ok": value["summary"]["allEvidenceDigestsMatch"],
        "output": output,
        "projectionDigest": value["projectionDigest"],
        "capabilityCount": value["summary"]["capabilityCount"],
        "blockedLiveCapabilityCount": value["summary"]["blockedLiveCapabilityCount"],
        "databaseRowsChanged": value["recovery"]["databaseRowsChanged"],
    }, indent=2))
    return 0 if value["summary"]["allEvidenceDigestsMatch"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
