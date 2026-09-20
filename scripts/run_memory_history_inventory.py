#!/usr/bin/env python3
"""Create a body-free provider-history inventory and bounded workload report."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.history_inventory import (  # noqa: E402
    build_report,
    inventory_chatgpt_curated,
    inventory_codex,
    inventory_gemini_antigravity,
    inventory_grok_export,
    inventory_hapa_native,
    inventory_hermes,
    inventory_windsurf,
    measure_codex_sample,
    unavailable_provider,
    write_report,
)


def parser() -> argparse.ArgumentParser:
    result = argparse.ArgumentParser(description=__doc__)
    result.add_argument("--codex-root", required=True)
    result.add_argument("--codex-sample", required=True)
    result.add_argument("--chatgpt-curated-root")
    result.add_argument("--grok-export")
    result.add_argument("--windsurf-root")
    result.add_argument("--gemini-antigravity-root")
    result.add_argument("--hermes-root")
    result.add_argument("--hapa-native-db")
    result.add_argument("--output-dir", required=True)
    return result


def main(argv: list[str] | None = None) -> int:
    args = parser().parse_args(argv)
    providers = [inventory_codex(args.codex_root)]
    providers.append(
        inventory_chatgpt_curated(args.chatgpt_curated_root)
        if args.chatgpt_curated_root else unavailable_provider("chatgpt", "No curated export location was supplied.")
    )
    providers.append(
        inventory_grok_export(args.grok_export)
        if args.grok_export else unavailable_provider("grok", "No export location was supplied.")
    )
    providers.append(
        inventory_windsurf(args.windsurf_root)
        if args.windsurf_root else unavailable_provider("windsurf", "No trajectory-export location was supplied.")
    )
    providers.append(
        inventory_gemini_antigravity(args.gemini_antigravity_root)
        if args.gemini_antigravity_root else unavailable_provider("gemini-antigravity", "No local store was supplied.")
    )
    providers.append(
        inventory_hermes(args.hermes_root)
        if args.hermes_root else unavailable_provider("hermes", "No local profile store was supplied.")
    )
    providers.append(
        inventory_hapa_native(args.hapa_native_db)
        if args.hapa_native_db else unavailable_provider("hapa-native", "No local Studio database was supplied.")
    )
    providers.append(unavailable_provider("claude", "No accessible Claude provider history or export was supplied."))
    sample = measure_codex_sample(args.codex_sample)
    report = build_report(providers, sample)
    paths = write_report(report, args.output_dir)
    print(json.dumps({
        "schemaVersion": "hapa.provider-history-workload-run-result.v1",
        "reportDigest": report["reportDigest"],
        "providerCount": report["scope"]["providerCount"],
        "completeHistoryClaim": False,
        "sourceBodiesIncluded": False,
        "unsupportedProviderImportPerformed": False,
        "reports": paths,
    }, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
