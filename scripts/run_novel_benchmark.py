#!/usr/bin/env python3
"""Run isolated synthetic novel-scale benchmark profiles and write sealed reports."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.db import json_dump  # noqa: E402
from hapa_wisdom_studio.novel_benchmark import (  # noqa: E402
    OFFICIAL_PROFILES,
    build_suite_report,
    run_profile,
    validate_profile_report,
    write_suite_report,
)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(
        description="Run body-free, synthetic-only Hapa Wisdom Studio novel benchmarks.",
    )
    selection = result.add_mutually_exclusive_group(required=False)
    selection.add_argument("--all", action="store_true", help="Run all official profiles.")
    selection.add_argument(
        "--profile",
        action="append",
        choices=list(OFFICIAL_PROFILES),
        help="Run one official profile; repeat to select more than one.",
    )
    result.add_argument(
        "--output-dir",
        default="benchmarks/novel-scale/latest",
        help="Directory for novel-scale-benchmark.json and .md.",
    )
    result.add_argument(
        "--enforce-budgets",
        action="store_true",
        help="Exit nonzero after writing reports if any budget gate fails.",
    )
    result.add_argument("--child-profile", choices=list(OFFICIAL_PROFILES), help=argparse.SUPPRESS)
    result.add_argument("--child-output", help=argparse.SUPPRESS)
    return result


def _child(profile_id: str, output: str) -> int:
    report = run_profile(profile_id)
    Path(output).write_text(json_dump(report) + "\n", encoding="utf-8")
    return 0


def _run_isolated(profile_id: str, output: Path) -> dict:
    command = [
        sys.executable,
        str(Path(__file__).resolve()),
        "--child-profile",
        profile_id,
        "--child-output",
        str(output),
    ]
    subprocess.run(command, cwd=ROOT, check=True)
    return validate_profile_report(json.loads(output.read_text(encoding="utf-8")))


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.child_profile:
        if not args.child_output:
            raise SystemExit("--child-output is required for an internal child run")
        return _child(args.child_profile, args.child_output)

    profile_ids = list(OFFICIAL_PROFILES) if args.all or not args.profile else args.profile
    if len(profile_ids) != len(set(profile_ids)):
        raise SystemExit("a benchmark profile may be selected only once")
    with tempfile.TemporaryDirectory(prefix="hapa-novel-benchmark-suite-") as directory:
        temporary = Path(directory)
        reports = [
            _run_isolated(profile_id, temporary / f"{profile_id}.json")
            for profile_id in profile_ids
        ]
    suite = build_suite_report(reports)
    paths = write_suite_report(suite, args.output_dir)
    summary = {
        "schemaVersion": "hapa.novel-scale-benchmark-run-result.v1",
        "suiteDigest": suite["suiteDigest"],
        "profileCount": suite["summary"]["profileCount"],
        "passed": suite["summary"]["passed"],
        "failedProfileCount": suite["summary"]["failedProfileCount"],
        "reports": paths,
        "realModelInvocationCount": 0,
        "sourceBodiesIncluded": False,
    }
    print(json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2))
    return 1 if args.enforce_budgets and not suite["summary"]["passed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
