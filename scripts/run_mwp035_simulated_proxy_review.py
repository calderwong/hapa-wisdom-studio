#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from hapa_wisdom_studio.simulated_literary_proxy import (
    build_proxy_unblinded_summary,
    build_simulated_proxy_result,
)


def write_once(path: Path, document: dict, *, private: bool = False) -> None:
    rendered = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != rendered:
        raise SystemExit(f"refusing to overwrite non-identical result: {path}")
    if not path.exists():
        path.write_text(rendered, encoding="utf-8")
    if private:
        os.chmod(path, 0o600)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the explicitly user-authorized still-blinded simulated MWP-035 literary proxy.")
    parser.add_argument("--directory", required=True)
    parser.add_argument("--override", required=True)
    args = parser.parse_args()
    directory = Path(args.directory)
    blind = json.loads((directory / "blind-outputs.json").read_text(encoding="utf-8"))
    override = json.loads(Path(args.override).read_text(encoding="utf-8"))
    proxy = build_simulated_proxy_result(blind, override)
    public_path = directory / "simulated-proxy-review-results.json"
    write_once(public_path, proxy)

    # Mapping remains unread until both still-blinded proxy passes are complete and sealed.
    mapping = json.loads((directory / ".blind-mapping.json").read_text(encoding="utf-8"))
    unblinded = build_proxy_unblinded_summary(proxy, mapping)
    private_path = directory / ".simulated-proxy-unblinded-results.json"
    write_once(private_path, unblinded, private=True)
    print(json.dumps({
        "ok": True,
        "proxyResult": str(public_path),
        "proxyResultDigest": proxy["recordDigest"],
        "privateUnblindedResult": str(private_path),
        "privateUnblindedResultDigest": unblinded["recordDigest"],
        "genuineHumanReviewerCount": 0,
        "humanLiteraryPreferenceMeasured": False,
        "operationalGateOverrideAuthorizedByUser": True,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
