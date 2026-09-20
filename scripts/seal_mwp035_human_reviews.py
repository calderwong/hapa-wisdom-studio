#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from hapa_wisdom_studio.literary_review import build_unblinded_summary, seal_blind_reviews


def write_once(path: Path, document: dict, *, private: bool = False) -> None:
    rendered = json.dumps(document, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != rendered:
        raise SystemExit(f"refusing to overwrite an existing non-identical sealed result: {path}")
    if not path.exists():
        path.write_text(rendered, encoding="utf-8")
    if private:
        os.chmod(path, 0o600)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate, seal, and only then unblind two genuine MWP-035 human reviews.")
    parser.add_argument("--directory", required=True)
    parser.add_argument("--review-a", required=True)
    parser.add_argument("--review-b", required=True)
    args = parser.parse_args()
    directory = Path(args.directory)
    blind = json.loads((directory / "blind-outputs.json").read_text(encoding="utf-8"))
    packet = json.loads((directory / "sealed-literary-review-packet.json").read_text(encoding="utf-8"))
    worksheets = [
        json.loads(Path(args.review_a).read_text(encoding="utf-8")),
        json.loads(Path(args.review_b).read_text(encoding="utf-8")),
    ]
    sealed = seal_blind_reviews(blind, packet, worksheets)
    public_path = directory / "sealed-human-review-results.json"
    write_once(public_path, sealed)

    # The private mapping is intentionally read only after both blinded reviews pass every gate.
    private_mapping = json.loads((directory / ".blind-mapping.json").read_text(encoding="utf-8"))
    unblinded = build_unblinded_summary(sealed, private_mapping)
    private_path = directory / ".unblinded-human-review-results.json"
    write_once(private_path, unblinded, private=True)
    print(json.dumps({
        "ok": True,
        "sealedResult": str(public_path),
        "sealedResultDigest": sealed["recordDigest"],
        "privateUnblindedResult": str(private_path),
        "privateUnblindedResultDigest": unblinded["recordDigest"],
        "reviewerCount": sealed["reviewerCount"],
        "mappingRevealedOnlyAfterBothValidated": True,
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
