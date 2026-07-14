from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import re
import unicodedata
from collections import defaultdict
from pathlib import Path
from typing import Any, Mapping, Sequence


REGISTRY_SCHEMA_VERSION = "hapa.wisdom-tag-registry.v1"
ENTRY_SCHEMA_VERSION = "hapa.wisdom-tag-registry-entry.v1"
ALIAS_SCHEMA_VERSION = "hapa.wisdom-tag-alias.v1"
RESOLUTION_SCHEMA_VERSION = "hapa.wisdom-tag-resolution.v1"
REPLAY_SCHEMA_VERSION = "hapa.wisdom-tag-registry-replay.v1"
CARD_PROJECTION_SCHEMA_VERSION = "hapa.card-tag-projection.v1"
CARD_REFERENCE_SCHEMA_VERSION = "hapa.card-tag-reference.v1"

REGISTRY_ID = "hapa-wisdom-tags"
REGISTRY_VERSION = "1.0.0"
REGISTRY_REVIEWED_AT = "2026-07-13T12:00:00Z"

DEFAULT_SOURCE_ROOT = Path("/Users/calderwong/Desktop/boba-tea-strum-set")
CATALOG_FILE_NAME = "hapa_card_catalog.csv"
CATALOG_SHA256 = "ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08"
CATALOG_BYTE_COUNT = 226939

EXPECTED_CARD_COUNT = 160
EXPECTED_MENTION_COUNT = 906
EXPECTED_SOURCE_LABEL_COUNT = 387
EXPECTED_SOURCE_SINGLETON_COUNT = 247
EXPECTED_CANONICAL_TAG_COUNT = 383
EXPECTED_CANONICAL_SINGLETON_COUNT = 242
EXPECTED_CATEGORY_COUNT = 5
EXPECTED_FAMILY_COUNT = 140

CATALOG_COLUMNS = (
    "Card ID",
    "Card Name",
    "Deck",
    "Subdeck",
    "Wisdom / Claim",
    "Activate When",
    "Evaluation Protocol",
    "Evidence to Extract",
    "Score Anchors (0 / 2 / 4)",
    "Compare Against",
    "Advice Pattern",
    "Guardrails / Misuse",
    "Lineage",
    "Source Reports",
    "Source Sections",
    "Group Tags",
    "Dependencies",
    "Output Artifact",
    "Version",
)

# These are the only source-label merges in v1. They are narrow, reviewable
# number inflections whose singular forms also occur in the pinned catalog.
# No general stemming or guessed synonym expansion is permitted.
SOURCE_INFLECTION_REDIRECTS: dict[str, str] = {
    "clues": "clue",
    "consequences": "consequence",
    "costs": "cost",
    "markets": "market",
}

# These long forms are curator-supplied query aliases. The catalog supplies the
# short tags, not the alias relationship, so every redirect remains explicitly
# truth-labeled as curation rather than source fact.
ACRONYM_LONG_FORM_ALIASES: dict[str, str] = {
    "AI": "artificial intelligence",
    "AI-agent": "artificial intelligence agent",
    "CLD": "causal loop diagram",
    "FID": "free indirect discourse",
    "HEA": "happily ever after",
    "HEXACO": "HEXACO personality model",
    "LitRPG": "literary role-playing game",
    "MBTI": "Myers-Briggs Type Indicator",
    "MICE": "milieu idea character event",
    "NPC": "non-player character",
    "POV": "point of view",
    "SDT": "self-determination theory",
}

# Filled after the public v1 projection is frozen. A change to the source,
# normalization policy, curation, or document shape must append a new version.
EXPECTED_REGISTRY_SHA256 = "3b29889b86c7cd76701144083ffdbe4b542ae1754c9f7cd419f17f0cd29d700c"

class TagRegistryError(ValueError):
    """A source, registry, resolution, or Card tag contract failed closed."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "tag_registry_invalid",
        details: dict[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": str(self),
            "details": copy.deepcopy(self.details),
        }


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _without_digest(value: Mapping[str, Any], field: str) -> dict[str, Any]:
    result = copy.deepcopy(dict(value))
    result.pop(field, None)
    return result


def normalize_tag(value: str) -> str:
    """Return the stable lookup/path key without guessing semantic synonyms."""

    if not isinstance(value, str):
        raise TagRegistryError(
            "A tag must be text",
            code="tag_registry_tag_invalid",
            details={"reason": "not-text"},
        )
    normalized = unicodedata.normalize("NFKC", value).strip().casefold()
    normalized = normalized.replace("&", " and ")
    normalized = re.sub(r"[^a-z0-9]+", "-", normalized).strip("-")
    normalized = re.sub(r"-+", "-", normalized)
    if not normalized:
        raise TagRegistryError(
            "A tag has no path-safe normalized content",
            code="tag_registry_tag_invalid",
            details={"reason": "empty-normalized-key"},
        )
    return normalized


def split_tag_values(value: str) -> list[str]:
    return [
        part.strip()
        for part in re.split(r"[;,]", value or "")
        if part.strip() and part.strip().casefold() != "none"
    ]


def _tag_id(label: str) -> str:
    return f"wtag-{normalize_tag(label)}"


def _category_id(deck: str) -> str:
    return f"wtagcat-{normalize_tag(deck)}"


def _family_id(subdeck: str) -> str:
    return f"wtagfam-{normalize_tag(subdeck)}"


def _alias_id(alias_text: str) -> str:
    return f"wtagalias-{normalize_tag(alias_text)}"


def _catalog_source_uri() -> str:
    return f"hapa-source://wisdom-card-catalog/sha256-{CATALOG_SHA256}"


def _verify_catalog(root: Path) -> bytes:
    path = root / CATALOG_FILE_NAME
    if not path.is_file():
        raise TagRegistryError(
            "The pinned Wisdom Card catalog is missing",
            code="tag_registry_source_missing",
            details={"fileName": CATALOG_FILE_NAME},
        )
    raw = path.read_bytes()
    actual_digest = hashlib.sha256(raw).hexdigest()
    if actual_digest != CATALOG_SHA256 or len(raw) != CATALOG_BYTE_COUNT:
        raise TagRegistryError(
            "The pinned Wisdom Card catalog drifted",
            code="tag_registry_source_drift",
            details={
                "fileName": CATALOG_FILE_NAME,
                "expectedSha256": CATALOG_SHA256,
                "actualSha256": actual_digest,
                "expectedByteCount": CATALOG_BYTE_COUNT,
                "actualByteCount": len(raw),
            },
        )
    return raw


def _canonical_row(row: Mapping[str, str]) -> dict[str, str]:
    return {column: (row.get(column) or "").strip() for column in CATALOG_COLUMNS}


def _source_locator(
    *,
    card_id: str,
    row_number: int,
    ordinal: int,
    source_text: str,
    row_sha256: str,
) -> dict[str, Any]:
    payload = {
        "cardId": card_id,
        "catalogRowNumber": row_number,
        "catalogField": "Group Tags",
        "sourceTagOrdinal": ordinal,
        "sourceTagSha256": _digest_text(source_text),
        "catalogRowSha256": row_sha256,
    }
    locator_id = f"wtagloc-{card_id.casefold()}-{ordinal:02d}-{_digest(payload)[:16]}"
    return {
        "locatorId": locator_id,
        "citationUri": (
            f"hapa-cite://wisdom-card-catalog/{card_id.casefold()}/group-tags/{locator_id}"
        ),
        "sourceUri": _catalog_source_uri(),
        "cardId": card_id,
        "catalogRowNumber": row_number,
        "catalogField": "Group Tags",
        "sourceTagOrdinal": ordinal,
        "sourceTagText": source_text,
        "sourceTagSha256": payload["sourceTagSha256"],
        "catalogRowSha256": row_sha256,
        "catalogSha256": CATALOG_SHA256,
        "truthStatus": "exact-catalog-field-item",
    }


def _canonical_label(source_label: str) -> str:
    return SOURCE_INFLECTION_REDIRECTS.get(source_label, source_label)


def _read_rows(raw: bytes) -> list[dict[str, str]]:
    text = raw.decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text, newline=""))
    fieldnames = reader.fieldnames or []
    missing = [column for column in CATALOG_COLUMNS if column not in fieldnames]
    if missing:
        raise TagRegistryError(
            "The catalog is missing fields required by the tag registry",
            code="tag_registry_source_shape_drift",
            details={"missingFields": missing},
        )
    return [_canonical_row(row) for row in reader]


def _validate_source_audit(rows: Sequence[Mapping[str, str]]) -> None:
    card_ids = [row["Card ID"] for row in rows]
    mentions = [tag for row in rows for tag in split_tag_values(row["Group Tags"])]
    source_labels = set(mentions)
    singleton_count = sum(mentions.count(label) == 1 for label in source_labels)
    family_count = len({row["Subdeck"] for row in rows})
    category_count = len({row["Deck"] for row in rows})
    actual = {
        "cardCount": len(rows),
        "distinctCardIdCount": len(set(card_ids)),
        "mentionCount": len(mentions),
        "sourceLabelCount": len(source_labels),
        "sourceSingletonCount": singleton_count,
        "categoryCount": category_count,
        "familyCount": family_count,
    }
    expected = {
        "cardCount": EXPECTED_CARD_COUNT,
        "distinctCardIdCount": EXPECTED_CARD_COUNT,
        "mentionCount": EXPECTED_MENTION_COUNT,
        "sourceLabelCount": EXPECTED_SOURCE_LABEL_COUNT,
        "sourceSingletonCount": EXPECTED_SOURCE_SINGLETON_COUNT,
        "categoryCount": EXPECTED_CATEGORY_COUNT,
        "familyCount": EXPECTED_FAMILY_COUNT,
    }
    if actual != expected:
        raise TagRegistryError(
            "The catalog tag audit no longer matches the pinned v1 source facts",
            code="tag_registry_count_drift",
            details={"expected": expected, "actual": actual},
        )
    duplicates = sorted(card_id for card_id in set(card_ids) if card_ids.count(card_id) > 1)
    if duplicates:
        raise TagRegistryError(
            "The catalog contains duplicate Card IDs",
            code="tag_registry_card_id_collision",
            details={"cardIds": duplicates},
        )
    for alias, target in SOURCE_INFLECTION_REDIRECTS.items():
        if alias not in source_labels or target not in source_labels:
            raise TagRegistryError(
                "A frozen source-inflection redirect no longer has both source forms",
                code="tag_registry_inflection_drift",
                details={"alias": alias, "target": target},
            )
    for acronym in ACRONYM_LONG_FORM_ALIASES:
        if acronym not in source_labels:
            raise TagRegistryError(
                "A frozen acronym alias no longer targets a source tag",
                code="tag_registry_acronym_drift",
                details={"sourceTag": acronym},
            )


def build_registry_document(source_root: str | Path = DEFAULT_SOURCE_ROOT) -> dict[str, Any]:
    """Build the frozen public tag registry without returning a custody path."""

    root = Path(source_root).expanduser().resolve()
    if not root.is_dir():
        raise TagRegistryError(
            "The tag registry source root is unavailable",
            code="tag_registry_root_missing",
            details={"configured": True},
        )
    raw = _verify_catalog(root)
    rows = _read_rows(raw)
    _validate_source_audit(rows)

    source_form_mentions: dict[str, list[dict[str, Any]]] = defaultdict(list)
    tag_categories: dict[str, set[str]] = defaultdict(set)
    tag_families: dict[str, set[str]] = defaultdict(set)
    tag_cards: dict[str, set[str]] = defaultdict(set)
    category_cards: dict[str, set[str]] = defaultdict(set)
    category_tags: dict[str, set[str]] = defaultdict(set)
    category_families: dict[str, set[str]] = defaultdict(set)
    family_cards: dict[str, set[str]] = defaultdict(set)
    family_tags: dict[str, set[str]] = defaultdict(set)
    family_categories: dict[str, set[str]] = defaultdict(set)
    category_labels: dict[str, str] = {}
    family_labels: dict[str, str] = {}
    normalized_source_forms: dict[str, set[str]] = defaultdict(set)
    canonical_keys_by_id: dict[str, set[str]] = defaultdict(set)

    for row_number, row in enumerate(rows, start=2):
        card_id = row["Card ID"]
        deck = row["Deck"]
        subdeck = row["Subdeck"]
        category_id = _category_id(deck)
        family_id = _family_id(subdeck)
        category_labels[category_id] = deck
        family_labels[family_id] = subdeck
        category_cards[category_id].add(card_id)
        category_families[category_id].add(family_id)
        family_cards[family_id].add(card_id)
        family_categories[family_id].add(category_id)
        row_sha256 = _digest(row)
        source_tags = split_tag_values(row["Group Tags"])
        if len(source_tags) != len(set(source_tags)):
            raise TagRegistryError(
                "A Card repeats an exact Group Tags value",
                code="tag_registry_card_tag_duplicate",
                details={"cardId": card_id},
            )
        for ordinal, source_text in enumerate(source_tags, start=1):
            normalized_source_key = normalize_tag(source_text)
            canonical_label = _canonical_label(source_text)
            canonical_key = normalize_tag(canonical_label)
            tag_id = _tag_id(canonical_label)
            locator = _source_locator(
                card_id=card_id,
                row_number=row_number,
                ordinal=ordinal,
                source_text=source_text,
                row_sha256=row_sha256,
            )
            normalized_source_forms[normalized_source_key].add(source_text)
            canonical_keys_by_id[tag_id].add(canonical_key)
            source_form_mentions[source_text].append(locator)
            tag_categories[tag_id].add(category_id)
            tag_families[tag_id].add(family_id)
            tag_cards[tag_id].add(card_id)
            category_tags[category_id].add(tag_id)
            family_tags[family_id].add(tag_id)
    normalized_source_collisions = [
        {"normalizedKey": key, "sourceTexts": sorted(values, key=str.casefold)}
        for key, values in sorted(normalized_source_forms.items())
        if len(values) > 1
    ]
    canonical_id_collisions = [
        {"tagId": tag_id, "canonicalKeys": sorted(values)}
        for tag_id, values in sorted(canonical_keys_by_id.items())
        if len(values) > 1
    ]

    source_forms_by_tag: dict[str, list[str]] = defaultdict(list)
    for source_text in source_form_mentions:
        source_forms_by_tag[_tag_id(_canonical_label(source_text))].append(source_text)

    tags: list[dict[str, Any]] = []
    for tag_id in sorted(source_forms_by_tag):
        source_texts = source_forms_by_tag[tag_id]
        canonical_candidates = [text for text in source_texts if _canonical_label(text) == text]
        if len(canonical_candidates) != 1:
            raise TagRegistryError(
                "A canonical tag does not have exactly one preferred source form",
                code="tag_registry_canonical_form_ambiguous",
                details={"tagId": tag_id, "sourceForms": sorted(source_texts)},
            )
        canonical_label = canonical_candidates[0]
        form_records = []
        for source_text in sorted(
            source_texts,
            key=lambda item: (item != canonical_label, normalize_tag(item), item),
        ):
            locators = source_form_mentions[source_text]
            form_records.append({
                "sourceText": source_text,
                "normalizedKey": normalize_tag(source_text),
                "sourceTextSha256": _digest_text(source_text),
                "relationship": (
                    "canonical-source-form"
                    if source_text == canonical_label
                    else "curator-approved-inflection-alias"
                ),
                "mentionCount": len(locators),
                "cardIds": sorted({item["cardId"] for item in locators}),
                "locators": copy.deepcopy(locators),
            })
        entry: dict[str, Any] = {
            "schemaVersion": ENTRY_SCHEMA_VERSION,
            "tagId": tag_id,
            "canonicalLabel": canonical_label,
            "normalizedKey": normalize_tag(canonical_label),
            "pathSegment": normalize_tag(canonical_label),
            "publicUri": f"hapa-tag://wisdom/{tag_id}",
            "sourceForms": form_records,
            "mentionCount": sum(item["mentionCount"] for item in form_records),
            "cardCount": len(tag_cards[tag_id]),
            "cardIds": sorted(tag_cards[tag_id]),
            "categoryIds": sorted(tag_categories[tag_id]),
            "familyIds": sorted(tag_families[tag_id]),
            "truthStatus": "catalog-source-label-with-curator-normalization",
            "authority": {
                "sourceLabels": "exact-pinned-catalog-field-items",
                "canonicalization": "origin-custody-curation-v1",
                "semanticInference": "none-beyond-explicit-inflection-redirects",
            },
            "immutability": {
                "status": "frozen-registry-entry",
                "correctionPolicy": (
                    "append a new registry version and retain v1 IDs, aliases, and locators"
                ),
            },
        }
        entry["entrySha256"] = _digest(entry)
        tags.append(entry)

    aliases: list[dict[str, Any]] = []
    for alias_text, canonical_label in sorted(SOURCE_INFLECTION_REDIRECTS.items()):
        target_id = _tag_id(canonical_label)
        alias: dict[str, Any] = {
            "schemaVersion": ALIAS_SCHEMA_VERSION,
            "aliasId": _alias_id(alias_text),
            "aliasText": alias_text,
            "normalizedKey": normalize_tag(alias_text),
            "targetTagId": target_id,
            "relationship": "source-inflection-redirect",
            "truthStatus": "exact-source-label-with-curator-approved-redirect",
            "sourceTagSha256": _digest_text(alias_text),
            "curatorBasis": (
                "audited singular/plural pair; both exact forms occur in the pinned catalog"
            ),
        }
        alias["aliasSha256"] = _digest(alias)
        aliases.append(alias)
    for source_tag, alias_text in sorted(ACRONYM_LONG_FORM_ALIASES.items()):
        alias = {
            "schemaVersion": ALIAS_SCHEMA_VERSION,
            "aliasId": _alias_id(alias_text),
            "aliasText": alias_text,
            "normalizedKey": normalize_tag(alias_text),
            "targetTagId": _tag_id(source_tag),
            "relationship": "curator-long-form-alias",
            "truthStatus": "curator-supplied-query-alias-not-catalog-source-text",
            "sourceTagSha256": None,
            "curatorBasis": f"long-form lookup alias for the exact catalog tag {source_tag}",
        }
        alias["aliasSha256"] = _digest(alias)
        aliases.append(alias)
    aliases.sort(key=lambda item: (item["normalizedKey"], item["aliasId"]))

    canonical_lookup = {item["normalizedKey"]: item["tagId"] for item in tags}
    alias_targets: dict[str, set[str]] = defaultdict(set)
    alias_ids_by_key: dict[str, list[str]] = defaultdict(list)
    alias_key_collisions: list[dict[str, Any]] = []
    for alias in aliases:
        key = alias["normalizedKey"]
        alias_targets[key].add(alias["targetTagId"])
        alias_ids_by_key[key].append(alias["aliasId"])
        direct = canonical_lookup.get(key)
        if direct and direct != alias["targetTagId"]:
            alias_targets[key].add(direct)
    for key, targets in sorted(alias_targets.items()):
        if len(targets) > 1:
            alias_key_collisions.append({
                "normalizedKey": key,
                "candidateTagIds": sorted(targets),
                "aliasIds": sorted(alias_ids_by_key[key]),
            })

    categories = []
    for category_id in sorted(category_labels):
        categories.append({
            "categoryId": category_id,
            "label": category_labels[category_id],
            "pathSegment": normalize_tag(category_labels[category_id]),
            "cardCount": len(category_cards[category_id]),
            "cardIds": sorted(category_cards[category_id]),
            "tagCount": len(category_tags[category_id]),
            "tagIds": sorted(category_tags[category_id]),
            "familyIds": sorted(category_families[category_id]),
            "truthStatus": "exact-catalog-deck-projection",
        })

    families = []
    for family_id in sorted(family_labels):
        families.append({
            "familyId": family_id,
            "label": family_labels[family_id],
            "pathSegment": normalize_tag(family_labels[family_id]),
            "categoryIds": sorted(family_categories[family_id]),
            "cardCount": len(family_cards[family_id]),
            "cardIds": sorted(family_cards[family_id]),
            "tagCount": len(family_tags[family_id]),
            "tagIds": sorted(family_tags[family_id]),
            "truthStatus": "exact-catalog-subdeck-projection-not-curated-family-taxonomy",
        })

    canonical_singletons = sum(item["mentionCount"] == 1 for item in tags)
    document: dict[str, Any] = {
        "schemaVersion": REGISTRY_SCHEMA_VERSION,
        "registryId": REGISTRY_ID,
        "registryVersion": REGISTRY_VERSION,
        "reviewedAt": REGISTRY_REVIEWED_AT,
        "source": {
            "sourceUri": _catalog_source_uri(),
            "custodyFileName": CATALOG_FILE_NAME,
            "sha256": hashlib.sha256(raw).hexdigest(),
            "byteCount": len(raw),
            "catalogVersion": "0.1",
            "sourceField": "Group Tags",
            "truthStatus": "verified-pinned-source",
        },
        "countAudit": {
            "cardCount": len(rows),
            "sourceMentionCount": sum(item["mentionCount"] for item in tags),
            "sourceUniqueLabelCount": len(source_form_mentions),
            "sourceSingletonLabelCount": sum(
                len(items) == 1 for items in source_form_mentions.values()
            ),
            "canonicalTagCount": len(tags),
            "canonicalSingletonTagCount": canonical_singletons,
            "sourceInflectionRedirectCount": len(SOURCE_INFLECTION_REDIRECTS),
            "curatorLongFormAliasCount": len(ACRONYM_LONG_FORM_ALIASES),
            "aliasRecordCount": len(aliases),
            "categoryCount": len(categories),
            "sourceSubdeckLabelCount": len(families),
            "familyProjectionCount": len(families),
            "claimed387Status": "verified-as-exact-source-label-count-not-canonical-concept-count",
        },
        "normalizationPolicy": {
            "unicode": "NFKC",
            "case": "Unicode casefold",
            "separators": "non-alphanumeric-runs-collapse-to-single-hyphen",
            "ids": "lowercase-path-safe-stable-prefix-plus-normalized-key",
            "stemming": "forbidden",
            "sourceInflections": "four-frozen-curator-reviewed-redirects-only",
            "acronyms": "twelve-curator-long-form-query-aliases",
            "unknownInputs": "remain-unknown-no-fuzzy-fallback",
            "ambiguousInputs": "return-all-candidates-no-silent-winner",
        },
        "categories": categories,
        "families": families,
        "tags": tags,
        "aliases": aliases,
        "collisionAudit": {
            "normalizedSourceKeyCollisionCount": len(normalized_source_collisions),
            "normalizedSourceKeyCollisions": normalized_source_collisions,
            "canonicalIdCollisionCount": len(canonical_id_collisions),
            "canonicalIdCollisions": canonical_id_collisions,
            "aliasKeyCollisionCount": len(alias_key_collisions),
            "aliasKeyCollisions": alias_key_collisions,
            "ambiguousLookupKeyCount": len(alias_key_collisions),
            "intentionalInflectionMergeCount": len(SOURCE_INFLECTION_REDIRECTS),
            "intentionalInflectionMerges": [
                {
                    "sourceAlias": alias,
                    "canonicalSourceForm": target,
                    "targetTagId": _tag_id(target),
                    "truthStatus": "curator-approved-audited-inflection-pair",
                }
                for alias, target in sorted(SOURCE_INFLECTION_REDIRECTS.items())
            ],
        },
        "truthBoundary": (
            "The catalog proves 387 exact Group Tags labels across 906 mentions. V1 merges only four "
            "audited singular/plural pairs into 383 canonical tags. Acronym long forms are curator query "
            "aliases, not source claims. Decks and the 140 exact subdeck labels are projections only; this "
            "registry does not claim the subdecks are already a consolidated learning taxonomy."
        ),
        "privacy": {
            "absoluteCustodyPaths": "forbidden-in-public-or-model-facing-payloads",
            "publicReferences": "opaque-hapa-uris-plus-pinned-digests-and-csv-field-locators",
        },
        "immutability": {
            "status": "frozen-v1",
            "correctionPolicy": (
                "append a new registry version; retain v1 IDs, redirects, provenance, and digests"
            ),
        },
        "integrity": "verified" if not (
            normalized_source_collisions or canonical_id_collisions or alias_key_collisions
        ) else "ambiguities-reported",
    }
    document["registrySha256"] = _digest(document)
    return document


class TagRegistry:
    """Read-only canonical tag registry and exact Card-tag projection factory."""

    def __init__(self, source_root: str | Path = DEFAULT_SOURCE_ROOT):
        self._source_root = Path(source_root).expanduser().resolve()
        self._document = build_registry_document(self._source_root)
        actual_digest = self._document["registrySha256"]
        if EXPECTED_REGISTRY_SHA256 and actual_digest != EXPECTED_REGISTRY_SHA256:
            raise TagRegistryError(
                "The frozen v1 tag registry projection drifted; append a registry version instead",
                code="tag_registry_projection_drift",
                details={
                    "expectedRegistrySha256": EXPECTED_REGISTRY_SHA256,
                    "actualRegistrySha256": actual_digest,
                },
            )
        self._tags = {item["tagId"]: item for item in self._document["tags"]}
        self._categories = {
            item["categoryId"]: item for item in self._document["categories"]
        }
        self._families = {item["familyId"]: item for item in self._document["families"]}
        self._aliases = {item["aliasId"]: item for item in self._document["aliases"]}
        self._locators: dict[str, dict[str, Any]] = {}
        self._lookup: dict[str, set[str]] = defaultdict(set)
        self._alias_ids_by_key: dict[str, list[str]] = defaultdict(list)
        for item in self._document["tags"]:
            self._lookup[item["normalizedKey"]].add(item["tagId"])
            for form in item["sourceForms"]:
                self._lookup[form["normalizedKey"]].add(item["tagId"])
                for locator in form["locators"]:
                    locator_id = locator["locatorId"]
                    if locator_id in self._locators:
                        raise TagRegistryError(
                            "The tag registry generated a duplicate source locator",
                            code="tag_registry_locator_collision",
                            details={"locatorId": locator_id},
                        )
                    self._locators[locator_id] = locator
        for item in self._document["aliases"]:
            self._lookup[item["normalizedKey"]].add(item["targetTagId"])
            self._alias_ids_by_key[item["normalizedKey"]].append(item["aliasId"])
        self._references_by_card: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for tag in self._document["tags"]:
            for form in tag["sourceForms"]:
                for locator in form["locators"]:
                    self._references_by_card[locator["cardId"]].append({
                        "schemaVersion": CARD_REFERENCE_SCHEMA_VERSION,
                        "tagId": tag["tagId"],
                        "canonicalLabel": tag["canonicalLabel"],
                        "sourceTagText": locator["sourceTagText"],
                        "normalizedSourceKey": normalize_tag(locator["sourceTagText"]),
                        "sourceTagOrdinal": locator["sourceTagOrdinal"],
                        "locatorId": locator["locatorId"],
                        "citationUri": locator["citationUri"],
                        "sourceTagSha256": locator["sourceTagSha256"],
                        "catalogRowNumber": locator["catalogRowNumber"],
                        "catalogRowSha256": locator["catalogRowSha256"],
                        "categoryId": next(
                            category_id
                            for category_id in tag["categoryIds"]
                            if locator["cardId"] in self._categories[category_id]["cardIds"]
                        ),
                        "familyId": next(
                            family_id
                            for family_id in tag["familyIds"]
                            if locator["cardId"] in self._families[family_id]["cardIds"]
                        ),
                        "truthStatus": "exact-source-form-resolved-by-frozen-v1-curation",
                    })
        for references in self._references_by_card.values():
            references.sort(key=lambda item: item["sourceTagOrdinal"])

    def document(self) -> dict[str, Any]:
        return copy.deepcopy(self._document)

    def get(self, tag_id: str) -> dict[str, Any]:
        item = self._tags.get(tag_id)
        if item is None:
            raise TagRegistryError(
                "Unknown canonical tag ID",
                code="tag_registry_tag_unknown",
                details={"tagId": tag_id},
            )
        return copy.deepcopy(item)

    def category(self, category_id: str) -> dict[str, Any]:
        item = self._categories.get(category_id)
        if item is None:
            raise TagRegistryError(
                "Unknown tag category ID",
                code="tag_registry_category_unknown",
                details={"categoryId": category_id},
            )
        return copy.deepcopy(item)

    def alias(self, alias_id: str) -> dict[str, Any]:
        item = self._aliases.get(alias_id)
        if item is None:
            raise TagRegistryError(
                "Unknown tag alias ID",
                code="tag_registry_alias_unknown",
                details={"aliasId": alias_id},
            )
        return copy.deepcopy(item)

    def locator(self, locator_id: str) -> dict[str, Any]:
        item = self._locators.get(locator_id)
        if item is None:
            raise TagRegistryError(
                "Unknown tag source locator",
                code="tag_registry_locator_unknown",
                details={"locatorId": locator_id},
            )
        return copy.deepcopy(item)

    def family(self, family_id: str) -> dict[str, Any]:
        item = self._families.get(family_id)
        if item is None:
            raise TagRegistryError(
                "Unknown tag family ID",
                code="tag_registry_family_unknown",
                details={"familyId": family_id},
            )
        return copy.deepcopy(item)

    def resolve(self, value: str) -> dict[str, Any]:
        try:
            normalized = normalize_tag(value)
        except TagRegistryError:
            return {
                "schemaVersion": RESOLUTION_SCHEMA_VERSION,
                "inputText": value if isinstance(value, str) else "",
                "normalizedKey": None,
                "status": "invalid",
                "resolutionBasis": None,
                "canonicalTagId": None,
                "canonicalLabel": None,
                "matchedAliasIds": [],
                "candidateTagIds": [],
                "registryId": REGISTRY_ID,
                "registryVersion": REGISTRY_VERSION,
                "registrySha256": self._document["registrySha256"],
            }
        candidates = sorted(self._lookup.get(normalized, set()))
        matched_alias_ids = sorted(self._alias_ids_by_key.get(normalized, []))
        if not candidates:
            status = "unknown"
            basis = None
            tag_id = None
            label = None
        elif len(candidates) > 1:
            status = "ambiguous"
            basis = "collision-report"
            tag_id = None
            label = None
        else:
            status = "resolved"
            tag_id = candidates[0]
            label = self._tags[tag_id]["canonicalLabel"]
            if matched_alias_ids:
                basis = "alias-redirect"
            elif normalized == self._tags[tag_id]["normalizedKey"]:
                basis = "canonical-normalized-key"
            else:
                basis = "source-form-normalized-key"
        return {
            "schemaVersion": RESOLUTION_SCHEMA_VERSION,
            "inputText": value,
            "normalizedKey": normalized,
            "status": status,
            "resolutionBasis": basis,
            "canonicalTagId": tag_id,
            "canonicalLabel": label,
            "matchedAliasIds": matched_alias_ids,
            "candidateTagIds": candidates,
            "registryId": REGISTRY_ID,
            "registryVersion": REGISTRY_VERSION,
            "registrySha256": self._document["registrySha256"],
        }

    def search(
        self,
        query: str | None = None,
        *,
        category_id: str | None = None,
        family_id: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> dict[str, Any]:
        if category_id is not None and category_id not in self._categories:
            raise TagRegistryError(
                "Unknown tag category ID",
                code="tag_registry_category_unknown",
                details={"categoryId": category_id},
            )
        if family_id is not None and family_id not in self._families:
            raise TagRegistryError(
                "Unknown tag family ID",
                code="tag_registry_family_unknown",
                details={"familyId": family_id},
            )
        needle = normalize_tag(query) if query and query.strip() else None
        items = []
        for item in self._document["tags"]:
            searchable = {item["normalizedKey"]}
            searchable.update(form["normalizedKey"] for form in item["sourceForms"])
            searchable.update(
                alias["normalizedKey"]
                for alias in self._document["aliases"]
                if alias["targetTagId"] == item["tagId"]
            )
            if needle and not any(needle in candidate for candidate in searchable):
                continue
            if category_id and category_id not in item["categoryIds"]:
                continue
            if family_id and family_id not in item["familyIds"]:
                continue
            items.append(copy.deepcopy(item))
        bounded_offset = max(0, int(offset))
        bounded_limit = max(1, min(int(limit), 2000))
        page = items[bounded_offset:bounded_offset + bounded_limit]
        return {
            "schemaVersion": "hapa.wisdom-tag-search.v1",
            "registryId": REGISTRY_ID,
            "registryVersion": REGISTRY_VERSION,
            "registrySha256": self._document["registrySha256"],
            "query": query,
            "categoryId": category_id,
            "familyId": family_id,
            "total": len(items),
            "offset": bounded_offset,
            "limit": bounded_limit,
            "items": page,
        }

    def card_projection(self, card_id: str) -> dict[str, Any]:
        references = copy.deepcopy(self._references_by_card.get(card_id, []))
        if not references:
            raise TagRegistryError(
                "Unknown Card ID for tag projection",
                code="tag_registry_card_unknown",
                details={"cardId": card_id},
            )
        projection: dict[str, Any] = {
            "schemaVersion": CARD_PROJECTION_SCHEMA_VERSION,
            "registryId": REGISTRY_ID,
            "registryVersion": REGISTRY_VERSION,
            "registrySha256": self._document["registrySha256"],
            "sourceCatalogSha256": CATALOG_SHA256,
            "sourceField": "Group Tags",
            "sourceTags": [item["sourceTagText"] for item in references],
            "canonicalTagIds": list(dict.fromkeys(item["tagId"] for item in references)),
            "references": references,
            "truthBoundary": (
                "sourceTags preserve exact catalog text and order; canonicalTagIds apply only the frozen "
                "v1 normalization and four explicit inflection redirects"
            ),
        }
        projection["projectionSha256"] = _digest(projection)
        return projection

    def replay(self, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
        rebuilt = build_registry_document(self._source_root)
        candidate = copy.deepcopy(dict(document)) if document is not None else self.document()
        supplied_digest = candidate.get("registrySha256")
        computed_digest = _digest(_without_digest(candidate, "registrySha256"))
        entry_digests_valid = all(
            isinstance(item, dict)
            and item.get("entrySha256") == _digest(_without_digest(item, "entrySha256"))
            for item in candidate.get("tags", [])
        )
        alias_digests_valid = all(
            isinstance(item, dict)
            and item.get("aliasSha256") == _digest(_without_digest(item, "aliasSha256"))
            for item in candidate.get("aliases", [])
        )
        result = {
            "schemaVersion": REPLAY_SCHEMA_VERSION,
            "registryId": REGISTRY_ID,
            "registryVersion": REGISTRY_VERSION,
            "sourceIntegrity": "verified",
            "suppliedRegistrySha256": supplied_digest,
            "computedRegistrySha256": computed_digest,
            "rebuiltRegistrySha256": rebuilt["registrySha256"],
            "pinnedRegistrySha256": EXPECTED_REGISTRY_SHA256 or rebuilt["registrySha256"],
            "entryDigestsValid": entry_digests_valid,
            "aliasDigestsValid": alias_digests_valid,
            "documentMatchesRebuild": candidate == rebuilt,
        }
        result["deterministic"] = bool(
            supplied_digest == computed_digest
            and computed_digest == rebuilt["registrySha256"]
            and entry_digests_valid
            and alias_digests_valid
            and result["documentMatchesRebuild"]
            and result["pinnedRegistrySha256"] == rebuilt["registrySha256"]
        )
        return result

    def assert_replay(self, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
        result = self.replay(document)
        if not result["deterministic"]:
            raise TagRegistryError(
                "The tag registry failed deterministic replay",
                code="tag_registry_replay_failed",
                details=result,
            )
        return result


__all__ = [
    "ACRONYM_LONG_FORM_ALIASES",
    "ALIAS_SCHEMA_VERSION",
    "CARD_PROJECTION_SCHEMA_VERSION",
    "CARD_REFERENCE_SCHEMA_VERSION",
    "CATALOG_BYTE_COUNT",
    "CATALOG_FILE_NAME",
    "CATALOG_SHA256",
    "DEFAULT_SOURCE_ROOT",
    "ENTRY_SCHEMA_VERSION",
    "EXPECTED_REGISTRY_SHA256",
    "REGISTRY_ID",
    "REGISTRY_SCHEMA_VERSION",
    "REGISTRY_VERSION",
    "REPLAY_SCHEMA_VERSION",
    "RESOLUTION_SCHEMA_VERSION",
    "SOURCE_INFLECTION_REDIRECTS",
    "TagRegistry",
    "TagRegistryError",
    "build_registry_document",
    "normalize_tag",
    "split_tag_values",
]
