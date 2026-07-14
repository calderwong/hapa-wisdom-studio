from __future__ import annotations

import copy
import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence


REGISTRY_SCHEMA_VERSION = "hapa.source-registry.v1"
ENTRY_SCHEMA_VERSION = "hapa.source-registry-entry.v1"
CITATION_SCHEMA_VERSION = "hapa.opaque-source-citation.v1"
CARD_SOURCE_SCHEMA_VERSION = "hapa.card-source-provenance.v1"
REPLAY_SCHEMA_VERSION = "hapa.source-registry-replay.v1"
REGISTRY_ID = "hapa-wisdom-research-sources"
REGISTRY_VERSION = "1.0.0"
REGISTRY_REVIEWED_AT = "2026-07-13T08:00:00Z"

DEFAULT_SOURCE_ROOT = Path("/Users/calderwong/Desktop/boba-tea-strum-set")
CATALOG_FILE_NAME = "hapa_card_catalog.csv"
CATALOG_SHA256 = "ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08"
CATALOG_BYTE_COUNT = 226939


@dataclass(frozen=True)
class SourceSpec:
    source_id: str
    file_name: str
    title: str
    sha256: str
    byte_count: int
    role: str
    aliases: tuple[tuple[str, str, int], ...] = ()


SOURCE_SPECS: tuple[SourceSpec, ...] = (
    SourceSpec(
        "S1",
        "deep-research-report (2).md",
        "A Wide Survey of Long-Form Fiction and Character Craft",
        "066ffee61b12036b0cca9b8a38a8f1905d8b1fb935299a7a548ddadb3a2ea01c",
        26122,
        "foundation-level field survey, genre logic, and course map",
    ),
    SourceSpec(
        "S2",
        "deep-research-report.md",
        "Advanced Narrative for Long-Form Character-Driven Fiction",
        "4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009",
        46162,
        "advanced narrative architecture, technique, cognition, and pedagogy",
        aliases=((
            "deep-research-report (3).md",
            "4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009",
            46162,
        ),),
    ),
    SourceSpec(
        "S3",
        "deep-research-report (1).md",
        "Character and Reader Psychology for Long-Form Character-Driven Fiction",
        "147c2f05fbacc3e1cc498d69668f845b7238c7e7736bf3207f87bf340516cac6",
        50753,
        "character design, reader psychology, engagement, and assessment",
    ),
    SourceSpec(
        "S4",
        "deep-research-report (4).md",
        "Graduate Survey of Worldbuilding as Systems Thinking",
        "aeb4c83f33333acef1b4ceb2da545b14cd79a3b3dfd42c0dfbeda91de6d387e4",
        39415,
        "graduate survey of worldbuilding systems, research, and curriculum",
    ),
    SourceSpec(
        "S5",
        "deep-research-report (5).md",
        "Worldbuilding as Systems Thinking for Long-Form Fiction",
        "a47e581bf2501b8e03478ac48ce114cc27a35790b0cbadf3611dc66dc358daf1",
        43660,
        "operational world-system models, methods, ethics, and structured artifacts",
    ),
    SourceSpec(
        "S6",
        "deep-research-report (6).md",
        "Revision and Diagnostics for Long-Form, Character-Driven Fiction",
        "231d04de7711e90bbf573bfff6c81a8bd1e191a89fe12210178240152f71ae1d",
        42345,
        "macro-to-micro revision, diagnostics, evidence, and AI governance",
    ),
)

# Filled after the v1 document shape was frozen. A changed builder must append a
# registry version rather than silently changing the meaning of v1 citations.
EXPECTED_REGISTRY_SHA256 = "599334f34c011b1221e82734c6afa138b03f9ff1ddaf3967e592c8af6816032d"

_HEADING = re.compile(r"^(?P<marks>#{1,6})\s+(?P<title>.+?)\s*$")
_OPAQUE_CITATION = re.compile(r"cite(?P<body>[^]+)")
_OPAQUE_TOKEN = re.compile(r"^turn[0-9]+(?:view|search|academia)[0-9]+$")
_SOURCE_ID = re.compile(r"^S[1-6]$")


class SourceRegistryError(ValueError):
    """A source registry contract, custody file, or replay failed validation."""

    def __init__(self, message: str, *, code: str = "source_registry_invalid", details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": str(self), "details": copy.deepcopy(self.details)}


def _digest(value: Any) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _digest_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _digest_bytes(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _without_digest(value: Mapping[str, Any], digest_field: str) -> dict[str, Any]:
    result = copy.deepcopy(dict(value))
    result.pop(digest_field, None)
    return result


def _source_uri(source_id: str, sha256: str) -> str:
    return f"hapa-source://wisdom-research/{source_id}/sha256-{sha256}"


def _citation_uri(source_id: str, locator_id: str) -> str:
    return f"hapa-cite://wisdom-research/{source_id}/{locator_id}"


def _locator_id(source_id: str, kind: str, ordinal: int, payload: Mapping[str, Any]) -> str:
    return f"hsrc-{source_id.casefold()}-{kind}-{ordinal:04d}-{_digest(payload)[:16]}"


def _verify_file(path: Path, *, file_name: str, sha256: str, byte_count: int) -> bytes:
    if not path.is_file():
        raise SourceRegistryError(
            "A pinned source custody file is missing",
            code="source_registry_source_missing",
            details={"fileName": file_name},
        )
    raw = path.read_bytes()
    actual_sha256 = _digest_bytes(raw)
    if actual_sha256 != sha256 or len(raw) != byte_count:
        raise SourceRegistryError(
            "A pinned source custody file drifted",
            code="source_registry_source_drift",
            details={
                "fileName": file_name,
                "expectedSha256": sha256,
                "actualSha256": actual_sha256,
                "expectedByteCount": byte_count,
                "actualByteCount": len(raw),
            },
        )
    return raw


def _section_locators(source_id: str, source_uri: str, lines: Sequence[str]) -> list[dict[str, Any]]:
    headings: list[dict[str, Any]] = []
    for line_number, line in enumerate(lines, start=1):
        match = _HEADING.match(line)
        if match:
            headings.append({
                "lineStart": line_number,
                "headingLevel": len(match.group("marks")),
                "headingText": match.group("title"),
                "headingLineSha256": _digest_text(line),
            })
    for index, heading in enumerate(headings):
        line_end = len(lines)
        for following in headings[index + 1:]:
            if following["headingLevel"] <= heading["headingLevel"]:
                line_end = following["lineStart"] - 1
                break
        span = "\n".join(lines[heading["lineStart"] - 1:line_end])
        locator_payload = {
            "sourceId": source_id,
            "lineStart": heading["lineStart"],
            "lineEnd": line_end,
            "spanSha256": _digest_text(span),
        }
        locator_id = _locator_id(source_id, "section", index + 1, locator_payload)
        heading.update({
            "schemaVersion": CITATION_SCHEMA_VERSION,
            "locatorId": locator_id,
            "citationUri": _citation_uri(source_id, locator_id),
            "sourceId": source_id,
            "sourceUri": source_uri,
            "locatorKind": "markdown-section",
            "lineEnd": line_end,
            "spanSha256": locator_payload["spanSha256"],
            "truthStatus": "exact-pinned-source-span",
        })
    return headings


def _opaque_citation_locators(source_id: str, source_uri: str, lines: Sequence[str]) -> list[dict[str, Any]]:
    locators: list[dict[str, Any]] = []
    for line_number, line in enumerate(lines, start=1):
        for match in _OPAQUE_CITATION.finditer(line):
            marker_text = match.group(0)
            tokens = match.group("body").split("")
            if not tokens or any(not _OPAQUE_TOKEN.fullmatch(token) for token in tokens):
                raise SourceRegistryError(
                    "A report-local citation marker has an unknown token shape",
                    code="source_registry_opaque_marker_invalid",
                    details={"sourceId": source_id, "lineStart": line_number},
                )
            payload = {
                "sourceId": source_id,
                "lineStart": line_number,
                "columnStart": match.start() + 1,
                "columnEnd": match.end(),
                "markerSha256": _digest_text(marker_text),
            }
            locator_id = _locator_id(source_id, "opaque", len(locators) + 1, payload)
            locators.append({
                "schemaVersion": CITATION_SCHEMA_VERSION,
                "locatorId": locator_id,
                "citationUri": _citation_uri(source_id, locator_id),
                "sourceId": source_id,
                "sourceUri": source_uri,
                "locatorKind": "report-local-opaque-citation-marker",
                "lineStart": line_number,
                "lineEnd": line_number,
                "columnStart": match.start() + 1,
                "columnEnd": match.end(),
                "markerText": marker_text,
                "markerSha256": payload["markerSha256"],
                "opaqueTokens": tokens,
                "truthStatus": "exact-marker-unresolved-external-reference",
                "externalResolutionStatus": "unresolved-not-recoverable-from-pinned-corpus",
            })
    return locators


def _entry(spec: SourceSpec, raw: bytes) -> dict[str, Any]:
    text = raw.decode("utf-8")
    lines = text.splitlines()
    source_uri = _source_uri(spec.source_id, spec.sha256)
    if not lines or lines[0] != f"# {spec.title}":
        raise SourceRegistryError(
            "A source title no longer matches its pinned source heading",
            code="source_registry_title_drift",
            details={"sourceId": spec.source_id, "fileName": spec.file_name},
        )
    sections = _section_locators(spec.source_id, source_uri, lines)
    opaque_markers = _opaque_citation_locators(spec.source_id, source_uri, lines)
    document_payload = {
        "sourceId": spec.source_id,
        "lineStart": 1,
        "lineEnd": len(lines),
        "spanSha256": spec.sha256,
    }
    document_locator_id = _locator_id(spec.source_id, "document", 1, document_payload)
    entry: dict[str, Any] = {
        "schemaVersion": ENTRY_SCHEMA_VERSION,
        "sourceId": spec.source_id,
        "sourceClass": "research-report",
        "title": spec.title,
        "author": None,
        "authoredDate": None,
        "version": f"unversioned-sha256-{spec.sha256[:16]}",
        "sourceUri": source_uri,
        "custodyFileName": spec.file_name,
        "custodyAliases": [
            {
                "fileName": file_name,
                "relationship": "byte-identical-duplicate",
                "sha256": sha256,
                "byteCount": byte_count,
                "truthStatus": "verified-byte-identical-alias",
            }
            for file_name, sha256, byte_count in spec.aliases
        ],
        "mediaType": "text/markdown",
        "encoding": "utf-8",
        "role": spec.role,
        "sha256": spec.sha256,
        "byteCount": spec.byte_count,
        "lineCount": len(lines),
        "metadataTruth": {
            "title": "exact-source-heading",
            "author": "not-stated-in-source",
            "authoredDate": "not-stated-in-source",
            "version": "custody-derived-unversioned-snapshot",
            "role": "curator-description-not-source-claim",
        },
        "documentLocator": {
            "schemaVersion": CITATION_SCHEMA_VERSION,
            "locatorId": document_locator_id,
            "citationUri": _citation_uri(spec.source_id, document_locator_id),
            "sourceId": spec.source_id,
            "sourceUri": source_uri,
            "locatorKind": "whole-document",
            "lineStart": 1,
            "lineEnd": len(lines),
            "spanSha256": spec.sha256,
            "truthStatus": "exact-pinned-source-span",
        },
        "sectionLocators": sections,
        "opaqueCitationAudit": {
            "status": "report-local-markers-indexed-external-targets-unresolved",
            "markerCount": len(opaque_markers),
            "tokenOccurrenceCount": sum(len(item["opaqueTokens"]) for item in opaque_markers),
            "uniqueTokenCount": len({token for item in opaque_markers for token in item["opaqueTokens"]}),
            "markerSetSha256": _digest(opaque_markers),
            "truthStatus": "verified-corpus-fact",
            "externalBibliographyStatus": "unresolved-not-recoverable-from-pinned-corpus",
            "markers": opaque_markers,
        },
        "truthBoundary": (
            "S1-S6 resolve to pinned local research-report content. Titles are source headings. "
            "No author, publication date, or report version is stated in the reports. Report-local "
            "turn/view/search/academia markers are indexed exactly but do not identify recoverable "
            "external references in this corpus."
        ),
        "immutability": {
            "status": "frozen-registry-entry",
            "correctionPolicy": "append a new registry version and retain v1; never mutate this entry in place",
        },
    }
    entry["entrySha256"] = _digest(entry)
    return entry


def build_registry_document(source_root: str | Path = DEFAULT_SOURCE_ROOT) -> dict[str, Any]:
    """Build the frozen public registry without exposing its absolute custody root."""

    root = Path(source_root).expanduser().resolve()
    if not root.is_dir():
        raise SourceRegistryError(
            "The source custody root is unavailable",
            code="source_registry_root_missing",
            details={"configured": True},
        )
    catalog_raw = _verify_file(
        root / CATALOG_FILE_NAME,
        file_name=CATALOG_FILE_NAME,
        sha256=CATALOG_SHA256,
        byte_count=CATALOG_BYTE_COUNT,
    )
    entries: list[dict[str, Any]] = []
    for spec in SOURCE_SPECS:
        raw = _verify_file(
            root / spec.file_name,
            file_name=spec.file_name,
            sha256=spec.sha256,
            byte_count=spec.byte_count,
        )
        for alias_name, alias_sha256, alias_bytes in spec.aliases:
            alias_raw = _verify_file(
                root / alias_name,
                file_name=alias_name,
                sha256=alias_sha256,
                byte_count=alias_bytes,
            )
            if alias_raw != raw:
                raise SourceRegistryError(
                    "A claimed source alias is not byte-identical to its canonical report",
                    code="source_registry_alias_drift",
                    details={"sourceId": spec.source_id, "fileName": alias_name},
                )
        entries.append(_entry(spec, raw))

    document: dict[str, Any] = {
        "schemaVersion": REGISTRY_SCHEMA_VERSION,
        "registryId": REGISTRY_ID,
        "registryVersion": REGISTRY_VERSION,
        "reviewedAt": REGISTRY_REVIEWED_AT,
        "sourceClassCount": 6,
        "sourceIds": [spec.source_id for spec in SOURCE_SPECS],
        "catalog": {
            "sourceUri": f"hapa-source://wisdom-card-catalog/sha256-{CATALOG_SHA256}",
            "custodyFileName": CATALOG_FILE_NAME,
            "sha256": _digest_bytes(catalog_raw),
            "byteCount": len(catalog_raw),
            "version": "0.1",
            "truthStatus": "verified-pinned-source",
        },
        "entries": entries,
        "citationPolicy": {
            "publicLocatorForm": "opaque-hapa-uri-plus-pinned-digest-and-bounded-line-range",
            "absoluteCustodyPaths": "forbidden-in-public-or-model-facing-payloads",
            "reportTokens": "S1-S6-resolved-to-pinned-registry-entries",
            "sourceSectionLabels": "anchored-to-exact-Card-catalog-row-and-field",
            "reportSectionPairing": "unresolved-source-metadata-is-many-to-many",
            "opaqueExternalTargets": "unresolved-not-recoverable-from-pinned-corpus",
        },
        "immutability": {
            "status": "frozen-v1",
            "correctionPolicy": "append a new registry version; retain v1 citations and entry digests",
        },
        "integrity": "verified",
    }
    document["registrySha256"] = _digest(document)
    return document


def _card_section_citations(
    *,
    card_id: str,
    catalog_row_number: int,
    source_sections: Sequence[str],
    catalog_digest: str,
    catalog_row_digest: str,
) -> list[dict[str, Any]]:
    source_uri = f"hapa-source://wisdom-card-catalog/sha256-{catalog_digest}"
    citations: list[dict[str, Any]] = []
    for ordinal, label in enumerate(source_sections, start=1):
        payload = {
            "cardId": card_id,
            "catalogRowNumber": catalog_row_number,
            "catalogField": "Source Sections",
            "sourceSectionOrdinal": ordinal,
            "sourceSectionLabelSha256": _digest_text(label),
            "catalogRowSha256": catalog_row_digest,
        }
        locator_id = f"hsrc-catalog-section-{_digest(payload)[:20]}"
        citations.append({
            "schemaVersion": CITATION_SCHEMA_VERSION,
            "locatorId": locator_id,
            "citationUri": f"hapa-cite://wisdom-card-catalog/{card_id}/{locator_id}",
            "sourceId": "wisdom-card-catalog",
            "sourceUri": source_uri,
            "locatorKind": "csv-field-item",
            "cardId": card_id,
            "catalogRowNumber": catalog_row_number,
            "catalogField": "Source Sections",
            "sourceSectionOrdinal": ordinal,
            "sourceSectionLabel": label,
            "sourceSectionLabelSha256": payload["sourceSectionLabelSha256"],
            "catalogRowSha256": catalog_row_digest,
            "catalogSha256": catalog_digest,
            "truthStatus": "exact-catalog-source-section-label",
            "reportSectionResolution": "unresolved-source-does-not-pair-report-tokens-to-section-labels",
        })
    return citations


class SourceRegistry:
    """Read-only S1-S6 registry and safe citation factory.

    Absolute custody paths are used only to read and verify files. They are not
    copied into the public document, entries, citations, replay report, or Card
    provenance returned by this class.
    """

    def __init__(self, source_root: str | Path = DEFAULT_SOURCE_ROOT):
        self._source_root = Path(source_root).expanduser().resolve()
        self._document = build_registry_document(self._source_root)
        actual_digest = self._document["registrySha256"]
        if EXPECTED_REGISTRY_SHA256 and actual_digest != EXPECTED_REGISTRY_SHA256:
            raise SourceRegistryError(
                "The v1 source registry projection drifted; append a registry version instead",
                code="source_registry_projection_drift",
                details={"expectedRegistrySha256": EXPECTED_REGISTRY_SHA256, "actualRegistrySha256": actual_digest},
            )
        self._entries = {entry["sourceId"]: entry for entry in self._document["entries"]}
        self._locators: dict[str, dict[str, Any]] = {}
        for entry in self._document["entries"]:
            candidates: Iterable[dict[str, Any]] = (
                [entry["documentLocator"]]
                + entry["sectionLocators"]
                + entry["opaqueCitationAudit"]["markers"]
            )
            for locator in candidates:
                locator_id = locator["locatorId"]
                if locator_id in self._locators:
                    raise SourceRegistryError(
                        "The source registry generated a duplicate locator",
                        code="source_registry_locator_collision",
                        details={"locatorId": locator_id},
                    )
                self._locators[locator_id] = locator

    def document(self) -> dict[str, Any]:
        return copy.deepcopy(self._document)

    def entry(self, source_id: str) -> dict[str, Any]:
        if not _SOURCE_ID.fullmatch(source_id or "") or source_id not in self._entries:
            raise SourceRegistryError(
                "Unknown source registry ID",
                code="source_registry_source_unknown",
                details={"sourceId": source_id},
            )
        return copy.deepcopy(self._entries[source_id])

    def citation(self, locator_id: str) -> dict[str, Any]:
        locator = self._locators.get(locator_id)
        if locator is None:
            raise SourceRegistryError(
                "Unknown source locator",
                code="source_registry_locator_unknown",
                details={"locatorId": locator_id},
            )
        return copy.deepcopy(locator)

    def report_refs(self, source_ids: Sequence[str]) -> list[dict[str, Any]]:
        refs: list[dict[str, Any]] = []
        seen: set[str] = set()
        for source_id in source_ids:
            if source_id in seen:
                raise SourceRegistryError(
                    "A Card repeats a source report token",
                    code="source_registry_card_source_duplicate",
                    details={"sourceId": source_id},
                )
            seen.add(source_id)
            entry = self.entry(source_id)
            refs.append({
                "sourceId": source_id,
                "sourceUri": entry["sourceUri"],
                "title": entry["title"],
                "sourceSha256": entry["sha256"],
                "entrySha256": entry["entrySha256"],
                "documentLocatorId": entry["documentLocator"]["locatorId"],
                "documentCitationUri": entry["documentLocator"]["citationUri"],
                "truthStatus": "catalog-token-resolved-to-pinned-source-entry",
                "opaqueExternalCitationStatus": entry["opaqueCitationAudit"]["externalBibliographyStatus"],
            })
        return refs

    def card_provenance(
        self,
        *,
        card_id: str,
        catalog_row_number: int,
        source_reports: Sequence[str],
        source_sections: Sequence[str],
        catalog_digest: str,
        catalog_row_digest: str,
    ) -> dict[str, Any]:
        if catalog_digest != CATALOG_SHA256:
            raise SourceRegistryError(
                "Card source provenance is pinned to the audited catalog",
                code="source_registry_catalog_drift",
                details={"expectedCatalogSha256": CATALOG_SHA256, "actualCatalogSha256": catalog_digest},
            )
        report_refs = self.report_refs(source_reports)
        section_refs = _card_section_citations(
            card_id=card_id,
            catalog_row_number=catalog_row_number,
            source_sections=source_sections,
            catalog_digest=catalog_digest,
            catalog_row_digest=catalog_row_digest,
        )
        provenance = {
            "schemaVersion": CARD_SOURCE_SCHEMA_VERSION,
            "registryId": REGISTRY_ID,
            "registryVersion": REGISTRY_VERSION,
            "registrySha256": self._document["registrySha256"],
            "sourceReportRefs": report_refs,
            "sourceSectionRefs": section_refs,
            "sourceReportTokenStatus": "resolved-to-six-class-pinned-registry",
            "sourceSectionStatus": "exact-catalog-labels-report-heading-pairing-unresolved",
            "externalBibliographyStatus": "unresolved-not-recoverable-from-pinned-corpus",
            "truthBoundary": (
                "Source Reports tokens resolve to pinned report documents. Source Sections labels are exact "
                "catalog-row facts, but the catalog does not pair each label with one report heading. The "
                "reports' opaque turn/view/search/academia markers remain unresolved external references."
            ),
        }
        provenance["provenanceSha256"] = _digest(provenance)
        return provenance

    def replay(self, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
        rebuilt = build_registry_document(self._source_root)
        candidate = copy.deepcopy(dict(document)) if document is not None else self.document()
        supplied_digest = candidate.get("registrySha256")
        computed_digest = _digest(_without_digest(candidate, "registrySha256"))
        entry_digests_valid = all(
            isinstance(entry, dict)
            and entry.get("entrySha256") == _digest(_without_digest(entry, "entrySha256"))
            for entry in candidate.get("entries", [])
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
            "documentMatchesRebuild": candidate == rebuilt,
        }
        result["deterministic"] = bool(
            supplied_digest == computed_digest
            and computed_digest == rebuilt["registrySha256"]
            and entry_digests_valid
            and result["documentMatchesRebuild"]
            and result["pinnedRegistrySha256"] == rebuilt["registrySha256"]
        )
        return result

    def assert_replay(self, document: Mapping[str, Any] | None = None) -> dict[str, Any]:
        result = self.replay(document)
        if not result["deterministic"]:
            raise SourceRegistryError(
                "The source registry failed deterministic replay",
                code="source_registry_replay_failed",
                details=result,
            )
        return result


__all__ = [
    "CARD_SOURCE_SCHEMA_VERSION",
    "CATALOG_SHA256",
    "CITATION_SCHEMA_VERSION",
    "DEFAULT_SOURCE_ROOT",
    "ENTRY_SCHEMA_VERSION",
    "EXPECTED_REGISTRY_SHA256",
    "REGISTRY_ID",
    "REGISTRY_SCHEMA_VERSION",
    "REGISTRY_VERSION",
    "REPLAY_SCHEMA_VERSION",
    "SOURCE_SPECS",
    "SourceRegistry",
    "SourceRegistryError",
    "build_registry_document",
]
