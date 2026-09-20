#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
from pathlib import Path

from hapa_wisdom_studio.creative_admission import build_creative_admission


def main() -> int:
    parser = argparse.ArgumentParser(description="Create the user-authorized MWP-036 role-specific creative admission artifact.")
    parser.add_argument("--mwp035-directory", required=True)
    parser.add_argument("--output-directory", required=True)
    args = parser.parse_args()
    source = Path(args.mwp035_directory)
    output = Path(args.output_directory)
    output.mkdir(parents=True, exist_ok=True)
    ablation = json.loads((source / "mwp-035-report.json").read_text(encoding="utf-8"))
    proxy = json.loads((source / ".simulated-proxy-unblinded-results.json").read_text(encoding="utf-8"))
    override = json.loads((source / "user-authorized-review-override.json").read_text(encoding="utf-8"))
    report = build_creative_admission(ablation, proxy, override)
    path = output / "mwp-036-proxy-admission.json"
    rendered = json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != rendered:
        raise SystemExit(f"refusing to overwrite non-identical admission report: {path}")
    if not path.exists():
        path.write_text(rendered, encoding="utf-8")
    print(json.dumps({
        "ok": True,
        "path": str(path),
        "recordDigest": report["recordDigest"],
        "admittedCandidateCount": len(report["admitted"]),
        "rejectedConfigurationCount": len(report["rejected"]),
        "notTestedConfigurationCount": len(report["notTested"]),
        "genuineHumanLiteraryEvidencePresent": False,
        "operationalRoleAdmissionAllowed": True,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
