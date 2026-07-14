from __future__ import annotations

import csv
import hashlib
import json
import re
from copy import deepcopy
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parent
MANIFEST_PATH = ROOT / "manifest.json"
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
EMAIL = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
PHONE = re.compile(r"(?<!\d)(?:\+?1[-. ]?)?\(?\d{3}\)?[-. ]?\d{3}[-. ]?\d{4}(?!\d)")
ABSOLUTE_PATH = re.compile(r"(?:^|[\s'\"])(?:/Users/|/home/|[A-Za-z]:\\)")
CREDENTIAL = re.compile(r"(?i)(?:bearer\s+[A-Za-z0-9._~-]{8,}|(?:api[_-]?key|token|password|secret)\s*[:=]\s*\S+)")


class GoldenFixtureError(ValueError):
    pass


def digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def digest_text(value: str) -> str:
    return digest_bytes(value.encode("utf-8"))


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise GoldenFixtureError(f"{path.name} must contain a JSON object")
    return value


def expand_recipe(recipe: dict[str, Any]) -> str:
    if recipe.get("schemaVersion") != "hapa.synthetic-narrative-recipe.v1":
        raise GoldenFixtureError("unsupported golden narrative recipe")
    segments = recipe.get("segments")
    if not isinstance(segments, list) or not segments:
        raise GoldenFixtureError("recipe.segments must be a non-empty array")
    output: list[str] = []
    for segment in segments:
        if not isinstance(segment, dict):
            raise GoldenFixtureError("recipe segment must be an object")
        if segment.get("kind") == "literal":
            text = segment.get("text")
            if not isinstance(text, str):
                raise GoldenFixtureError("literal recipe segment requires text")
            output.append(text)
            continue
        if segment.get("kind") != "numbered":
            raise GoldenFixtureError(f"unsupported segment kind: {segment.get('kind')}")
        start, count, template = segment.get("start"), segment.get("count"), segment.get("template")
        if isinstance(start, bool) or isinstance(count, bool) or not isinstance(start, int) or not isinstance(count, int) or start < 0 or count < 1 or not isinstance(template, str):
            raise GoldenFixtureError("numbered segment requires non-negative start, positive count, and template")
        for index in range(start, start + count):
            output.append(template.replace("{{index}}", str(index)).replace("{{index_padded}}", str(index).zfill(3)))
    return "".join(output)


def manifest() -> dict[str, Any]:
    return read_json(MANIFEST_PATH)


def fixture_entry(fixture_id: str) -> dict[str, Any]:
    for item in manifest().get("fixtures", []):
        if item.get("fixtureId") == fixture_id:
            return item
    raise GoldenFixtureError(f"unknown golden fixture: {fixture_id}")


def load_fixture(fixture_id: str) -> dict[str, Any]:
    entry = fixture_entry(fixture_id)
    expected_path = ROOT / entry["expectedPath"]
    source_path = ROOT / entry["sourcePath"]
    expected = read_json(expected_path)
    if digest_bytes(expected_path.read_bytes()) != entry["expectedSha256"]:
        raise GoldenFixtureError(f"{fixture_id} expected oracle digest changed")
    if entry.get("generated"):
        recipe = read_json(source_path)
        text = expand_recipe(recipe)
    else:
        recipe = None
        text = source_path.read_text(encoding="utf-8")
    return {"entry": deepcopy(entry), "expected": expected, "text": text, "recipe": recipe}


def _occurrences(text: str, quote: str) -> list[int]:
    starts: list[int] = []
    cursor = 0
    while True:
        start = text.find(quote, cursor)
        if start < 0:
            return starts
        starts.append(start)
        cursor = start + max(1, len(quote))


def _anchor_ids(expected: dict[str, Any]) -> set[str]:
    anchors = expected.get("anchors")
    if not isinstance(anchors, dict) or not anchors:
        raise GoldenFixtureError("expected.anchors must be a non-empty object")
    return set(anchors)


def _require_anchor_refs(items: Any, anchors: set[str], path: str) -> None:
    if isinstance(items, dict):
        for key, value in items.items():
            if key in {"anchorIds", "mustPreserveAnchorIds"}:
                if not isinstance(value, list) or any(item not in anchors for item in value):
                    raise GoldenFixtureError(f"{path}.{key} references an unknown anchor")
            elif key in {"targetAnchorId"}:
                if value not in anchors:
                    raise GoldenFixtureError(f"{path}.{key} references an unknown anchor")
            else:
                _require_anchor_refs(value, anchors, f"{path}.{key}")
    elif isinstance(items, list):
        for index, value in enumerate(items):
            _require_anchor_refs(value, anchors, f"{path}[{index}]")


def validate_fixture(fixture_id: str, *, card_catalog: str | Path | None = None) -> dict[str, Any]:
    loaded = load_fixture(fixture_id)
    expected, text, entry = loaded["expected"], loaded["text"], loaded["entry"]
    if expected.get("schemaVersion") != "hapa.golden-narrative-expected.v1" or expected.get("fixtureId") != fixture_id:
        raise GoldenFixtureError("expected oracle identity is invalid")
    if expected.get("scale") != entry.get("scale"):
        raise GoldenFixtureError("manifest and expected scale disagree")
    provenance = expected.get("provenance", {})
    if provenance != {
        "classification": "SYNTHETIC_PUBLIC",
        "origin": "Original synthetic text authored for this repository",
        "license": "CC0-1.0",
        "externalDependencies": [],
        "dependsOnNonpublicMaterial": False,
    }:
        raise GoldenFixtureError("fixture provenance must prove synthetic public authorship")
    source = expected.get("source", {})
    encoded = text.encode("utf-8")
    metrics = {
        "sha256": digest_bytes(encoded),
        "byteLength": len(encoded),
        "characterLength": len(text),
        "whitespaceWordCount": len(text.split()),
    }
    for key, actual in metrics.items():
        if source.get(key) != actual:
            raise GoldenFixtureError(f"source.{key} does not match the loaded fixture")
    if metrics["whitespaceWordCount"] < int(source.get("minimumScaleWords", 0)):
        raise GoldenFixtureError("fixture does not satisfy its declared scale floor")
    anchors = _anchor_ids(expected)
    for anchor_id, anchor in expected["anchors"].items():
        quote = anchor.get("quote")
        if not isinstance(quote, str) or not quote:
            raise GoldenFixtureError(f"anchor {anchor_id} has no quote")
        starts = _occurrences(text, quote)
        occurrence = anchor.get("occurrence")
        if isinstance(occurrence, bool) or not isinstance(occurrence, int) or occurrence < 1 or occurrence > len(starts):
            raise GoldenFixtureError(f"anchor {anchor_id} occurrence is invalid")
        start = starts[occurrence - 1]
        if anchor.get("expectedOccurrences") != len(starts) or anchor.get("start") != start or anchor.get("end") != start + len(quote):
            raise GoldenFixtureError(f"anchor {anchor_id} offsets or occurrence count do not match source")
        quote_digest = anchor.get("quoteSha256")
        if not isinstance(quote_digest, str) or not HEX_64.fullmatch(quote_digest) or quote_digest != digest_text(quote):
            raise GoldenFixtureError(f"anchor {anchor_id} quote digest is invalid")
        if text[start:start + len(quote)] != quote:
            raise GoldenFixtureError(f"anchor {anchor_id} is fabricated")
    _require_anchor_refs(expected, anchors, "expected")

    identities = expected.get("identities")
    if not isinstance(identities, list) or not identities:
        raise GoldenFixtureError("expected.identities must be a non-empty array")
    identity_ids = [item.get("id") for item in identities if isinstance(item, dict)]
    if len(identity_ids) != len(set(identity_ids)) or any(not isinstance(item, str) for item in identity_ids):
        raise GoldenFixtureError("identity IDs must be unique strings")
    for relation in expected.get("relationships", []):
        if relation.get("sourceId") not in identity_ids or relation.get("targetId") not in identity_ids:
            raise GoldenFixtureError("relationship references an unknown identity")
    card_evidence = expected.get("cardEvidence")
    if not isinstance(card_evidence, list) or not card_evidence:
        raise GoldenFixtureError("Card evidence oracle must not be empty")
    if card_catalog:
        with Path(card_catalog).open(encoding="utf-8-sig", newline="") as stream:
            catalog = {row["Card ID"]: row["Card Name"] for row in csv.DictReader(stream)}
        for finding in card_evidence:
            if catalog.get(finding.get("cardId")) != finding.get("cardName"):
                raise GoldenFixtureError("Card evidence references an unknown Card revision identity")
    if not expected.get("storyboardBeats") or not expected.get("rewriteExpectations") or not expected.get("protectedVoice"):
        raise GoldenFixtureError("fixture must cover storyboard, bounded rewrite, and protected voice")
    for pattern, label in ((EMAIL, "email"), (PHONE, "phone"), (ABSOLUTE_PATH, "absolute path"), (CREDENTIAL, "credential")):
        if pattern.search(text):
            raise GoldenFixtureError(f"synthetic fixture contains a prohibited {label} pattern")
    return {
        "ok": True,
        "fixtureId": fixture_id,
        "scale": expected["scale"],
        "wordCount": metrics["whitespaceWordCount"],
        "sourceDigest": metrics["sha256"],
        "anchors": len(anchors),
        "identities": len(identities),
        "relationships": len(expected.get("relationships", [])),
        "cardEvidence": len(card_evidence),
        "storyboardBeats": len(expected["storyboardBeats"]),
        "rewriteExpectations": len(expected["rewriteExpectations"]),
    }
