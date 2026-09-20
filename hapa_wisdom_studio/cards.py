from __future__ import annotations

import csv
import hashlib
import io
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

from .card_relationships import (
    RELATIONSHIP_RULE_VERSION,
    RELATION_TYPES,
    classify_catalog_relationships,
    edges_by_source,
    requires_dag_audit,
)
from .card_output_contracts import (
    CURRENT_OUTPUT_CONTRACT_VERSION,
    LEGACY_OUTPUT_CONTRACT_VERSION,
    LEGACY_SUCCESS_TEST,
    REQUIRED_OUTPUT_ARTIFACTS,
    build_card_output_contract,
    output_contract_success_text,
    validate_card_output_contract,
)
from .db import Database, json_dump, json_load, new_id, utc_now
from .experience_store import ExperienceStore
from .source_registry import (
    CATALOG_BYTE_COUNT,
    CATALOG_SHA256,
    CARD_SOURCE_SCHEMA_VERSION,
    EXPECTED_REGISTRY_SHA256 as EXPECTED_SOURCE_REGISTRY_SHA256,
    SourceRegistry,
)
from .tag_registry import (
    CARD_PROJECTION_SCHEMA_VERSION,
    CARD_REFERENCE_SCHEMA_VERSION,
    CATALOG_SHA256 as TAG_REGISTRY_CATALOG_SHA256,
    EXPECTED_REGISTRY_SHA256 as EXPECTED_TAG_REGISTRY_SHA256,
    REGISTRY_ID as TAG_REGISTRY_ID,
    REGISTRY_VERSION as TAG_REGISTRY_VERSION,
    TagRegistry,
    normalize_tag,
)


EXPECTED_COLUMNS = [
    "Card ID", "Card Name", "Deck", "Subdeck", "Wisdom / Claim",
    "Activate When", "Evaluation Protocol", "Evidence to Extract",
    "Score Anchors (0 / 2 / 4)", "Compare Against", "Advice Pattern",
    "Guardrails / Misuse", "Lineage", "Source Reports", "Source Sections",
    "Group Tags", "Dependencies", "Output Artifact", "Version",
]

CATALOG_VERIFICATION_SCHEMA_VERSION = "hapa.wisdom-card-catalog-verification.v1"
EXPECTED_DECK_COUNTS = {
    "Narrative": 28,
    "Character & Reader Psychology": 30,
    "Worldbuilding as Systems Thinking": 42,
    "Genre Logic": 24,
    "Revision & Diagnostics": 36,
}


def verify_catalog_source(path: str | Path) -> dict[str, Any]:
    """Verify the frozen 160-row catalog without writing to it or the database."""

    source = Path(path).expanduser().resolve()
    if not source.is_file():
        raise FileNotFoundError(source)
    before = source.read_bytes()
    source_sha256 = hashlib.sha256(before).hexdigest()
    with io.StringIO(before.decode("utf-8-sig"), newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = list(reader.fieldnames or [])
        rows = list(reader)
    after_sha256 = hashlib.sha256(source.read_bytes()).hexdigest()

    ids = [(row.get("Card ID") or "").strip() for row in rows]
    expected_ids = [
        *(f"NAR-{index:03d}" for index in range(1, 29)),
        *(f"CHR-{index:03d}" for index in range(1, 31)),
        *(f"WLD-{index:03d}" for index in range(1, 43)),
        *(f"GEN-{index:03d}" for index in range(1, 25)),
        *(f"REV-{index:03d}" for index in range(1, 37)),
    ]
    deck_counts = dict(sorted(Counter((row.get("Deck") or "").strip() for row in rows).items()))
    duplicate_fields = {}
    for field in ("Card ID", "Card Name", "Wisdom / Claim", "Evaluation Protocol", "Lineage"):
        values = [(row.get(field) or "").strip() for row in rows]
        duplicate_fields[field] = sorted(value for value, count in Counter(values).items() if value and count > 1)
    blank_cells = [
        {"row": index, "field": field}
        for index, row in enumerate(rows, start=2)
        for field in EXPECTED_COLUMNS
        if not (row.get(field) or "").strip()
    ]
    malformed_anchors = [
        (row.get("Card ID") or "").strip()
        for row in rows
        if list(parse_score_anchors(row.get("Score Anchors (0 / 2 / 4)") or "")) != ["0", "2", "4"]
    ]
    dependency_errors = []
    known_ids = set(ids)
    for row in rows:
        for dependency in split_values(row.get("Dependencies") or "", r"[;]"):
            if dependency not in known_ids:
                dependency_errors.append({"cardId": (row.get("Card ID") or "").strip(), "dependency": dependency})
    canonical_row_digests = [
        digest_text(json_dump({column: (row.get(column) or "").strip() for column in EXPECTED_COLUMNS}))
        for row in rows
    ]
    checks = {
        "sourceSha256": source_sha256 == CATALOG_SHA256,
        "sourceByteCount": len(before) == CATALOG_BYTE_COUNT,
        "sourceBytesUnchanged": before == source.read_bytes() and source_sha256 == after_sha256,
        "exactColumnOrder": fieldnames == EXPECTED_COLUMNS,
        "exactRowCount": len(rows) == 160,
        "noBlankCells": not blank_cells,
        "contiguousCardIds": ids == expected_ids,
        "uniqueCardIds": len(ids) == len(set(ids)),
        "uniqueNamesClaimsProtocolsLineages": not any(duplicate_fields.values()),
        "exactDeckCounts": deck_counts == dict(sorted(EXPECTED_DECK_COUNTS.items())),
        "orderedScoreAnchors": not malformed_anchors,
        "catalogVersion": {str(row.get("Version") or "").strip() for row in rows} == {"0.1"},
        "dependencyReferences": not dependency_errors,
        "uniqueCanonicalRows": len(canonical_row_digests) == len(set(canonical_row_digests)),
    }
    report: dict[str, Any] = {
        "schemaVersion": CATALOG_VERIFICATION_SCHEMA_VERSION,
        "source": {
            "fileName": source.name,
            "sha256": source_sha256,
            "expectedSha256": CATALOG_SHA256,
            "byteCount": len(before),
            "expectedByteCount": CATALOG_BYTE_COUNT,
            "truthStatus": "exact-source-bytes",
        },
        "shape": {
            "rowCount": len(rows),
            "columnCount": len(fieldnames),
            "columns": fieldnames,
            "deckCounts": deck_counts,
            "canonicalRowDigestCount": len(canonical_row_digests),
            "uniqueCanonicalRowDigestCount": len(set(canonical_row_digests)),
        },
        "checks": checks,
        "problems": {
            "blankCells": blank_cells,
            "duplicateFields": duplicate_fields,
            "malformedAnchorCardIds": malformed_anchors,
            "dependencyErrors": dependency_errors,
        },
        "layers": {
            "sourceClaims": "catalog-v0.1-exact-source-fields",
            "operationalContracts": "studio-authored-v0.2-not-source-text",
            "cases": "immutable-observations-bound-to-exact-card-revisions",
            "counterexamples": "case-evidence-role-not-source-claim",
            "revisions": "append-only-card-definition-history",
            "wisdomCandidates": "proposal-only-not-card-until-separately-authored-and-human-governed",
        },
        "verified": all(checks.values()),
    }
    report["reportDigest"] = digest_text(json_dump(report))
    return report


def digest_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def split_values(value: str, separators: str = r"[;,]") -> list[str]:
    return [part.strip() for part in re.split(separators, value or "") if part.strip() and part.strip().lower() != "none"]


def normalized_tag_registry_id(prefix: str, value: Any) -> str | None:
    try:
        return f"{prefix}-{normalize_tag(value)}" if isinstance(value, str) else None
    except ValueError:
        return None


def parse_score_anchors(value: str) -> dict[str, str]:
    anchors: dict[str, str] = {}
    matches = list(re.finditer(r"(?:^|\s)([024]):\s*", value or ""))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) else len(value)
        anchors[match.group(1)] = value[match.end():end].strip(" .")
    return anchors


def row_to_payload(
    row: dict[str, str],
    source_digest: str,
    materialization_digest: str,
    catalog_row_digest: str,
    catalog_digest: str,
    relationship_edges: list[dict[str, Any]],
    card_source_provenance: dict[str, Any],
    card_tag_projection: dict[str, Any],
    revision: int,
    revision_id: str,
    parent: str | None,
    output_contract: dict[str, Any] | None,
    previous_output_contract_version: str | None,
) -> dict[str, Any]:
    raw_version = (row.get("Version") or "0.1").strip()
    source_dependencies = split_values(row.get("Dependencies") or "", r"[;]")
    output_contract_version = (
        output_contract.get("contractVersion") if output_contract else LEGACY_OUTPUT_CONTRACT_VERSION
    )
    if revision == 1:
        revision_reason = (
            f"catalog import with Wisdom Card output contract v{output_contract_version}"
            if output_contract
            else "catalog import"
        )
    elif previous_output_contract_version != output_contract_version:
        revision_reason = (
            f"Wisdom Card output contract upgraded from v{previous_output_contract_version or LEGACY_OUTPUT_CONTRACT_VERSION} "
            f"to v{output_contract_version}"
        )
    else:
        revision_reason = "catalog source, tag projection, relationship classification, or materialization policy changed"
    payload = {
        "schemaVersion": "hapa.wisdom-card.v1",
        "cardId": (row.get("Card ID") or "").strip(),
        "name": (row.get("Card Name") or "").strip(),
        "kind": "wisdom",
        "deck": (row.get("Deck") or "").strip(),
        "subdeck": (row.get("Subdeck") or "").strip(),
        "claim": (row.get("Wisdom / Claim") or "").strip(),
        "activation": {
            "when": (row.get("Activate When") or "").strip(),
            "unitTypes": [],
            "stages": [],
            "tags": split_values(row.get("Group Tags") or ""),
            "tagRegistry": card_tag_projection,
            "dependencies": source_dependencies,
            "dependencyEdges": [
                {**edge, "sourceCardRevisionId": revision_id}
                for edge in relationship_edges
            ],
            "dependencyPolicy": (
                "Catalog v0.1 source links are untyped. Classification v1 records explicit curator semantics; "
                "only requires edges are hard gates, while all cyclic-component edges remain reciprocal and nonblocking."
            ),
        },
        "evaluation": {
            "protocol": (row.get("Evaluation Protocol") or "").strip(),
            "evidenceToExtract": split_values(row.get("Evidence to Extract") or "", r"[;]"),
            "scoreAnchors": parse_score_anchors(row.get("Score Anchors (0 / 2 / 4)") or ""),
            "compareAgainst": (row.get("Compare Against") or "").strip(),
            "outputArtifacts": split_values(row.get("Output Artifact") or "", r"[;,]"),
        },
        "advice": {
            "pattern": (row.get("Advice Pattern") or "").strip(),
            "boundedActionOnly": True,
            "successTest": LEGACY_SUCCESS_TEST,
        },
        "guardrails": split_values(row.get("Guardrails / Misuse") or "", r"[;]"),
        "provenance": {
            "lineage": (row.get("Lineage") or "").strip(),
            "sourceReports": split_values(row.get("Source Reports") or "", r"[;]"),
            "sourceSections": split_values(row.get("Source Sections") or "", r"[;]"),
            "sourceDigest": source_digest,
            "catalogRowDigest": catalog_row_digest,
            "catalogDigest": catalog_digest,
            "relationshipClassificationVersion": RELATIONSHIP_RULE_VERSION,
            "sourceRegistry": card_source_provenance,
            "upstreamCitationStatus": (
                "S1-S6 report tokens resolve to pinned opaque source URIs; exact catalog Source Sections "
                "labels are stable, but report-heading pairing and report-local external citation targets remain unresolved"
            ),
            "catalogVersion": raw_version,
            "importedAt": utc_now(),
        },
        "revision": {
            "number": revision,
            "revisionId": revision_id,
            "parentRevisionId": parent,
            "reason": revision_reason,
            "actorId": "hapa-wisdom-studio:catalog-importer",
            "createdAt": utc_now(),
        },
    }
    if output_contract:
        payload["outputContract"] = output_contract
        payload["advice"]["preserve"] = output_contract["preserveNote"]["instruction"]
        payload["advice"]["successTest"] = output_contract_success_text(output_contract)
        payload["provenance"].update({
            "outputContractVersion": output_contract_version,
            "outputContractDigest": output_contract["contractDigest"],
            "materializationDigest": materialization_digest,
            "materializationTruthStatus": "derived-equality-key-not-source-custody",
        })
    return payload


class CardCatalog:
    def __init__(self, db: Database):
        self.db = db

    def verify_source(self, path: str | Path) -> dict[str, Any]:
        return verify_catalog_source(path)

    def import_csv(
        self,
        path: str | Path,
        actor_id: str = "catalog-importer",
        output_contract_version: str = CURRENT_OUTPUT_CONTRACT_VERSION,
    ) -> dict[str, Any]:
        if output_contract_version not in {LEGACY_OUTPUT_CONTRACT_VERSION, CURRENT_OUTPUT_CONTRACT_VERSION}:
            raise ValueError(
                f"unsupported Wisdom Card output contract version: {output_contract_version}"
            )
        source = Path(path).expanduser().resolve()
        if not source.is_file():
            raise FileNotFoundError(source)
        catalog_digest = hashlib.sha256(source.read_bytes()).hexdigest()
        source_registry = SourceRegistry(source.parent)
        source_registry_document = source_registry.document()
        tag_registry = TagRegistry(source.parent)
        tag_registry_document = tag_registry.document()
        catalog_source_uri = source_registry_document["catalog"]["sourceUri"]
        imported = 0
        unchanged = 0
        revised = 0
        errors: list[dict[str, Any]] = []
        with source.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            missing = [name for name in EXPECTED_COLUMNS if name not in (reader.fieldnames or [])]
            if missing:
                raise ValueError(f"catalog is missing columns: {', '.join(missing)}")
            rows = list(reader)
        relationship_registry = classify_catalog_relationships(rows, catalog_digest)
        relationship_edges = edges_by_source(relationship_registry)
        with self.db.transaction() as cx:
            for line_number, row in enumerate(rows, start=2):
                card_id = (row.get("Card ID") or "").strip()
                name = (row.get("Card Name") or "").strip()
                if not card_id or not name:
                    errors.append({"line": line_number, "error": "missing card id or name"})
                    continue
                canonical_row = {column: (row.get(column) or "").strip() for column in EXPECTED_COLUMNS}
                catalog_row_digest = digest_text(json_dump(canonical_row))
                source_reports = split_values(canonical_row.get("Source Reports") or "", r"[;]")
                source_sections = split_values(canonical_row.get("Source Sections") or "", r"[;]")
                card_source_provenance = source_registry.card_provenance(
                    card_id=card_id,
                    catalog_row_number=line_number,
                    source_reports=source_reports,
                    source_sections=source_sections,
                    catalog_digest=catalog_digest,
                    catalog_row_digest=catalog_row_digest,
                )
                card_tag_projection = tag_registry.card_projection(card_id)
                source_tags = split_values(canonical_row.get("Group Tags") or "")
                if card_tag_projection["sourceTags"] != source_tags or any(
                    reference["catalogRowSha256"] != catalog_row_digest
                    for reference in card_tag_projection["references"]
                ):
                    raise ValueError(f"tag projection differs from catalog row for {card_id}")
                edge_digests = [
                    edge["classificationDigest"] for edge in relationship_edges.get(card_id, [])
                ]
                score_anchors = parse_score_anchors(canonical_row.get("Score Anchors (0 / 2 / 4)") or "")
                required_artifacts = split_values(canonical_row.get("Output Artifact") or "", r"[;,]")
                output_contract = None
                if output_contract_version == CURRENT_OUTPUT_CONTRACT_VERSION:
                    output_contract = build_card_output_contract(
                        card_id=card_id,
                        card_name=name,
                        source_catalog_version=(canonical_row.get("Version") or LEGACY_OUTPUT_CONTRACT_VERSION),
                        source_catalog_row_sha256=catalog_row_digest,
                        advice_pattern=canonical_row.get("Advice Pattern") or "",
                        guardrail_text=canonical_row.get("Guardrails / Misuse") or "",
                        evaluation_protocol=canonical_row.get("Evaluation Protocol") or "",
                        compare_against=canonical_row.get("Compare Against") or "",
                        quality_4_anchor=score_anchors.get("4") or "",
                        required_artifacts=required_artifacts,
                    )
                source_digest = digest_text(json_dump({
                    "catalogRowDigest": catalog_row_digest,
                    "catalogDigest": catalog_digest,
                    "relationshipClassificationVersion": RELATIONSHIP_RULE_VERSION,
                    "relationshipClassificationDigests": edge_digests,
                    "sourceRegistrySha256": source_registry_document["registrySha256"],
                    "cardSourceProvenanceSha256": card_source_provenance["provenanceSha256"],
                    "tagRegistrySha256": tag_registry_document["registrySha256"],
                    "cardTagProjectionSha256": card_tag_projection["projectionSha256"],
                }))
                materialization_digest = (
                    digest_text(json_dump({
                        "sourceDigest": source_digest,
                        "outputContractVersion": output_contract_version,
                        "outputContractDigest": output_contract["contractDigest"],
                    }))
                    if output_contract
                    else source_digest
                )
                existing = cx.execute("SELECT * FROM cards WHERE id = ?", (card_id,)).fetchone()
                if existing and existing["source_digest"] == materialization_digest:
                    unchanged += 1
                    continue
                current = None
                revision_number = 1
                previous_output_contract_version = None
                if existing:
                    current = existing["current_revision_id"]
                    prior_payload_row = cx.execute(
                        "SELECT payload_json FROM card_revisions WHERE id = ?", (current,)
                    ).fetchone()
                    prior_payload = json_load(prior_payload_row["payload_json"], {}) if prior_payload_row else {}
                    previous_output_contract_version = (
                        prior_payload.get("provenance", {}).get("outputContractVersion")
                        or prior_payload.get("outputContract", {}).get("contractVersion")
                        or LEGACY_OUTPUT_CONTRACT_VERSION
                    )
                    prior = cx.execute(
                        "SELECT MAX(revision_number) FROM card_revisions WHERE card_id = ?", (card_id,)
                    ).fetchone()[0]
                    revision_number = int(prior or 0) + 1
                revision_id = new_id("cardrev")
                payload = row_to_payload(
                    canonical_row,
                    source_digest,
                    materialization_digest,
                    catalog_row_digest,
                    catalog_digest,
                    relationship_edges.get(card_id, []),
                    card_source_provenance,
                    card_tag_projection,
                    revision_number,
                    revision_id,
                    current,
                    output_contract,
                    previous_output_contract_version,
                )
                now = utc_now()
                if existing:
                    cx.execute(
                        """UPDATE cards SET name=?, kind='wisdom', deck=?, subdeck=?,
                           current_revision_id=?, source_digest=?, updated_at=? WHERE id=?""",
                        (name, row.get("Deck", "").strip(), row.get("Subdeck", "").strip(), revision_id, materialization_digest, now, card_id),
                    )
                    revised += 1
                else:
                    cx.execute(
                        """INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at)
                           VALUES(?,?,?,?,?,?,?,?,?)""",
                        (card_id, name, "wisdom", row.get("Deck", "").strip(), row.get("Subdeck", "").strip(), revision_id, materialization_digest, now, now),
                    )
                    imported += 1
                cx.execute(
                    """INSERT INTO card_revisions(
                       id, card_id, revision_number, parent_revision_id, payload_json,
                       reason, actor_id, created_at) VALUES(?,?,?,?,?,?,?,?)""",
                    (revision_id, card_id, revision_number, current, json_dump(payload), payload["revision"]["reason"], actor_id, now),
                )
                self.db.append_event(
                    "card.created" if revision_number == 1 else "card.revised",
                    "wisdom-card", card_id,
                    {
                        "cardId": card_id,
                        "revisionId": revision_id,
                        "sourceDigest": source_digest,
                        "materializationDigest": materialization_digest,
                        "outputContractVersion": output_contract_version,
                        "outputContractDigest": output_contract["contractDigest"] if output_contract else None,
                        "source": catalog_source_uri,
                        "sourceFileName": source.name,
                        "sourceRegistrySha256": source_registry_document["registrySha256"],
                        "tagRegistrySha256": tag_registry_document["registrySha256"],
                        "cardTagProjectionSha256": card_tag_projection["projectionSha256"],
                    },
                    actor_id=actor_id, connection=cx,
                )
        return {
            "ok": not errors,
            "source": catalog_source_uri,
            "sourceFileName": source.name,
            "sourceDigest": catalog_digest,
            "outputContract": {
                "version": output_contract_version,
                "currentVersion": CURRENT_OUTPUT_CONTRACT_VERSION,
                "truthStatus": (
                    "studio-authored-operational-contract"
                    if output_contract_version == CURRENT_OUTPUT_CONTRACT_VERSION
                    else "preserved-legacy-v0.1-without-structured-output-contract"
                ),
                "materializationDigestIsSourceCustody": False,
            },
            "sourceRegistry": {
                "registryId": source_registry_document["registryId"],
                "registryVersion": source_registry_document["registryVersion"],
                "registrySha256": source_registry_document["registrySha256"],
                "sourceClassCount": source_registry_document["sourceClassCount"],
                "integrity": source_registry_document["integrity"],
            },
            "tagRegistry": {
                "registryId": tag_registry_document["registryId"],
                "registryVersion": tag_registry_document["registryVersion"],
                "registrySha256": tag_registry_document["registrySha256"],
                "sourceMentionCount": tag_registry_document["countAudit"]["sourceMentionCount"],
                "sourceUniqueLabelCount": tag_registry_document["countAudit"]["sourceUniqueLabelCount"],
                "canonicalTagCount": tag_registry_document["countAudit"]["canonicalTagCount"],
                "aliasRecordCount": tag_registry_document["countAudit"]["aliasRecordCount"],
                "integrity": tag_registry_document["integrity"],
            },
            "rows": len(rows),
            "imported": imported,
            "revised": revised,
            "unchanged": unchanged,
            "errors": errors,
            "relationshipClassification": {
                "version": relationship_registry["classificationRuleVersion"],
                "manifestSha256": relationship_registry["classificationManifestSha256"],
                "relationshipCount": relationship_registry["relationshipCount"],
                "relationCounts": relationship_registry["relationCounts"],
                "cyclicComponentAudit": {
                    key: relationship_registry["cyclicComponentAudit"][key]
                    for key in ("componentCount", "cardCount", "edgeCount", "allReviewed", "sizeDistribution")
                },
                "requiresDag": relationship_registry["requiresDag"],
            },
        }

    def list(self, deck: str | None = None, query: str | None = None, limit: int = 500, offset: int = 0) -> list[dict[str, Any]]:
        where: list[str] = []
        params: list[Any] = []
        if deck:
            where.append("c.deck = ?")
            params.append(deck)
        if query:
            where.append("(c.id LIKE ? OR c.name LIKE ? OR r.payload_json LIKE ?)")
            needle = f"%{query}%"
            params.extend([needle, needle, needle])
        sql = """
            SELECT c.*, r.payload_json,
              (SELECT COUNT(*) FROM card_experiences e WHERE e.card_id=c.id) AS experience_count,
              (SELECT COUNT(*) FROM card_experiences e WHERE e.card_id=c.id AND e.event_type='accepted') AS accepted_count
            FROM cards c JOIN card_revisions r ON r.id=c.current_revision_id
        """
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY c.deck, c.subdeck, c.id LIMIT ? OFFSET ?"
        params.extend([max(1, min(limit, 2000)), max(0, offset)])
        items = self.db.all(sql, tuple(params))
        result = []
        for item in items:
            payload = json_load(item.pop("payload_json"), {})
            payload["experienceProjection"] = {
                "events": item.pop("experience_count"),
                "accepted": item.pop("accepted_count"),
            }
            result.append(payload)
        return result

    def get(self, card_id: str) -> dict[str, Any] | None:
        row = self.db.one(
            """SELECT c.*, r.payload_json FROM cards c
               JOIN card_revisions r ON r.id=c.current_revision_id WHERE c.id=?""",
            (card_id,),
        )
        if not row:
            return None
        payload = json_load(row["payload_json"], {})
        # Card dossiers may span projects, but they must never bypass the
        # Experience ledger's integrity checks or expose legacy raw payloads.
        experience_store = ExperienceStore(self.db)
        event_rows = self.db.all(
            """SELECT id FROM card_experiences
               WHERE card_id=? ORDER BY created_at DESC,id DESC LIMIT 100""",
            (card_id,),
        )
        payload["experience"] = [experience_store.get(item["id"]) for item in event_rows]
        payload["history"] = [
            {
                **{key: row[key] for key in ("id", "revision_number", "parent_revision_id", "reason", "actor_id", "created_at")},
                "payload": json_load(row["payload_json"], {}),
            }
            for row in self.db.all("SELECT * FROM card_revisions WHERE card_id=? ORDER BY revision_number", (card_id,))
        ]
        # Governance cases are a separate evidence layer, not Card source text.
        # The dossier projects them with their exact immutable records plus any
        # explicit supporting/counterexample role assigned by a Wisdom candidate.
        # Local imports avoid making the catalog importer depend on governance.
        from .card_governance import CardGovernanceStore
        from .wisdom_candidates import WisdomCandidateStore

        governance = CardGovernanceStore(self.db)
        candidates = WisdomCandidateStore(self.db).list(source_card_id=card_id, limit=2_000)
        role_bindings: dict[str, list[dict[str, Any]]] = {}
        for dossier in candidates:
            proposal = dossier["proposal"]
            for binding in proposal.get("caseBindings", []):
                role_bindings.setdefault(binding["caseId"], []).append({
                    "candidateId": proposal["candidateId"],
                    "candidateType": proposal["candidateType"],
                    "candidateDigest": proposal["candidateDigest"],
                    "evidenceRole": binding["evidenceRole"],
                    "effectiveStatus": dossier["effectiveStatus"],
                    "truthStatus": binding["truthStatus"],
                })
        case_rows = self.db.all(
            """SELECT id FROM card_governance_cases
               WHERE card_id=? ORDER BY observed_at DESC,id DESC LIMIT 500""",
            (card_id,),
        )
        payload["caseHistory"] = []
        for case_row in case_rows:
            case = governance.get_case(case_row["id"])
            if case is None:
                continue
            actor_id = case["actorId"]
            actor_kind = (
                "human" if actor_id == "human" or actor_id.startswith("human:")
                else "agent" if actor_id.startswith("agent:")
                else "system"
            )
            bindings = role_bindings.get(case["caseId"], [])
            payload["caseHistory"].append({
                "case": case,
                "candidateBindings": bindings,
                "evidenceRoles": sorted({item["evidenceRole"] for item in bindings}),
                "authorship": {
                    "actorId": actor_id,
                    "actorKind": actor_kind,
                    "label": f"{actor_kind}-authored observation",
                    "truthStatus": case["truthStatus"],
                },
                "truthBoundary": (
                    "Immutable governance observation bound to this exact Card revision; "
                    "supporting/counterexample is an explicit candidate-evidence role, not Card source text."
                ),
            })
        return payload

    def decks(self) -> list[dict[str, Any]]:
        return self.db.all(
            "SELECT deck, COUNT(*) AS card_count, COUNT(DISTINCT subdeck) AS subdeck_count FROM cards GROUP BY deck ORDER BY deck"
        )

    def relationships(
        self,
        relation: str | None = None,
        source_card_id: str | None = None,
        target_card_id: str | None = None,
    ) -> dict[str, Any]:
        if relation and relation not in RELATION_TYPES:
            raise ValueError(f"unknown relationship type: {relation}")
        cards = self.list(limit=2000)
        revision_ids = {card["cardId"]: card["revision"]["revisionId"] for card in cards}
        all_edges: list[dict[str, Any]] = []
        for card in cards:
            for stored in card.get("activation", {}).get("dependencyEdges", []):
                edge = dict(stored)
                edge.setdefault("sourceCardId", card["cardId"])
                edge.setdefault("sourceCardRevisionId", card["revision"]["revisionId"])
                edge["targetCardRevisionId"] = revision_ids.get(edge.get("targetCardId"))
                all_edges.append(edge)
        all_edges.sort(key=lambda edge: (edge.get("sourceOrdinal", 0), edge.get("targetOrdinal", 0), edge["edgeId"]))
        relation_counts = {
            item: sum(1 for edge in all_edges if edge.get("relation") == item)
            for item in RELATION_TYPES
        }
        components: dict[str, dict[str, Any]] = {}
        for edge in all_edges:
            component_id = edge.get("cyclicComponentId")
            if not component_id:
                continue
            component = components.setdefault(component_id, {
                "componentId": component_id,
                "cardIds": set(),
                "edgeCount": 0,
                "reviewStatus": "reviewed",
                "disposition": "reciprocal_system",
                "curatorId": edge.get("curatorId"),
            })
            component["cardIds"].update((edge["sourceCardId"], edge["targetCardId"]))
            component["edgeCount"] += 1
        component_items = []
        for component_id in sorted(components):
            component = components[component_id]
            component["cardIds"] = sorted(component["cardIds"])
            component["cardCount"] = len(component["cardIds"])
            component_items.append(component)
        size_distribution = {
            str(size): sum(1 for component in component_items if component["cardCount"] == size)
            for size in sorted({component["cardCount"] for component in component_items})
        }
        filtered = [
            edge for edge in all_edges
            if (not relation or edge.get("relation") == relation)
            and (not source_card_id or edge.get("sourceCardId") == source_card_id)
            and (not target_card_id or edge.get("targetCardId") == target_card_id)
        ]
        catalog_digests = sorted({
            card.get("provenance", {}).get("catalogDigest")
            for card in cards if card.get("provenance", {}).get("catalogDigest")
        })
        classification_manifests = sorted({
            edge.get("classificationManifestSha256") for edge in all_edges
            if edge.get("classificationManifestSha256")
        })
        return {
            "schemaVersion": "hapa.card-relationship-registry.v1",
            "registryId": "hapa-wisdom-card-relationships",
            "classificationRuleVersion": RELATIONSHIP_RULE_VERSION,
            "classificationManifestSha256": classification_manifests[0] if len(classification_manifests) == 1 else None,
            "sourceCatalogSha256": catalog_digests[0] if len(catalog_digests) == 1 else None,
            "sourceCatalogDigestStatus": "consistent" if len(catalog_digests) == 1 else "missing-or-mixed",
            "authority": {
                "sourceSemantics": "untyped",
                "classificationTruthStatus": "curator-classified",
                "correctionPolicy": "append a new Card/classification revision; never mutate a prior relationship record",
            },
            "relationshipTypes": list(RELATION_TYPES),
            "relationshipCount": len(all_edges),
            "relationCounts": relation_counts,
            "hardGateCount": sum(1 for edge in all_edges if edge.get("hardGate")),
            "requiresDag": requires_dag_audit(revision_ids, all_edges),
            "cyclicComponentAudit": {
                "componentCount": len(component_items),
                "cardCount": len({card_id for component in component_items for card_id in component["cardIds"]}),
                "edgeCount": sum(component["edgeCount"] for component in component_items),
                "allReviewed": all(component["reviewStatus"] == "reviewed" for component in component_items),
                "sizeDistribution": size_distribution,
                "components": component_items,
            },
            "query": {
                "relation": relation,
                "sourceCardId": source_card_id,
                "targetCardId": target_card_id,
            },
            "filteredCount": len(filtered),
            "items": filtered,
        }

    def dependency_gate(
        self,
        card_ids: list[str],
        satisfied_card_ids: list[str] | None = None,
    ) -> dict[str, Any]:
        """Plan hard prerequisites while keeping every soft relationship nonblocking."""

        requested = list(dict.fromkeys(card_id.strip() for card_id in card_ids if card_id and card_id.strip()))
        satisfied = set(
            card_id.strip() for card_id in (satisfied_card_ids or []) if card_id and card_id.strip()
        )
        known = {card["cardId"] for card in self.list(limit=2000)}
        unknown = sorted((set(requested) | satisfied) - known)
        if unknown:
            raise ValueError(f"unknown Card IDs: {', '.join(unknown)}")
        registry = self.relationships()
        requires_by_source: dict[str, list[str]] = {card_id: [] for card_id in known}
        edge_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
        for edge in registry["items"]:
            edge_by_pair[(edge["sourceCardId"], edge["targetCardId"])] = edge
            if edge["relation"] == "requires":
                requires_by_source[edge["sourceCardId"]].append(edge["targetCardId"])
        for targets in requires_by_source.values():
            targets.sort()

        closure: set[str] = set()
        visiting: set[str] = set()
        visited: set[str] = set()
        execution_order: list[str] = []

        def schedule(card_id: str) -> None:
            if card_id in visited or card_id in satisfied:
                closure.add(card_id)
                return
            if card_id in visiting:
                raise ValueError(f"requires cycle reached while scheduling {card_id}")
            visiting.add(card_id)
            closure.add(card_id)
            for prerequisite in requires_by_source.get(card_id, []):
                schedule(prerequisite)
            visiting.remove(card_id)
            visited.add(card_id)
            execution_order.append(card_id)

        for card_id in requested:
            schedule(card_id)

        pending = [card_id for card_id in execution_order if card_id not in satisfied]
        runnable_now = [
            card_id for card_id in pending
            if all(prerequisite in satisfied for prerequisite in requires_by_source.get(card_id, []))
        ]
        blocked_requested = []
        for card_id in requested:
            missing = [
                prerequisite for prerequisite in requires_by_source.get(card_id, [])
                if prerequisite not in satisfied
            ]
            if missing:
                blocked_requested.append({
                    "cardId": card_id,
                    "missingRequires": missing,
                    "requiredEdges": [edge_by_pair[(card_id, target)] for target in missing],
                    "resolution": "execute or explicitly satisfy prerequisites in executionPlan order",
                })
        nonblocking_edges = [
            edge for edge in registry["items"]
            if edge["sourceCardId"] in closure and edge["relation"] != "requires"
        ]
        auto_scheduled = [
            card_id for card_id in execution_order
            if card_id not in requested and card_id not in satisfied
        ]
        deadlock = bool(pending) and not runnable_now
        return {
            "schemaVersion": "hapa.card-dependency-gate.v1",
            "requestedCardIds": requested,
            "satisfiedCardIds": sorted(satisfied),
            "requiresClosureCardIds": execution_order,
            "autoScheduledPrerequisiteIds": auto_scheduled,
            "executionPlan": [
                {
                    "ordinal": index,
                    "cardId": card_id,
                    "requested": card_id in requested,
                    "status": "satisfied" if card_id in satisfied else "pending",
                    "requires": requires_by_source.get(card_id, []),
                }
                for index, card_id in enumerate(execution_order, start=1)
            ],
            "runnableNowCardIds": runnable_now,
            "requestedReadyNowCardIds": [card_id for card_id in requested if card_id in runnable_now],
            "blockedRequestedCards": blocked_requested,
            "nonBlockingRelationshipCount": len(nonblocking_edges),
            "nonBlockingRelationships": nonblocking_edges,
            "deadlock": deadlock,
            "gateStatus": "deadlocked" if deadlock else ("ready" if not blocked_requested else "prerequisites-scheduled"),
            "requiresDag": registry["requiresDag"],
            "policy": {
                "hardGateRelation": "requires",
                "nonBlockingRelations": [relation for relation in RELATION_TYPES if relation != "requires"],
                "cyclePolicy": "requires cycles fail validation and scheduling; reciprocal systems never gate",
                "emptyRequestPolicy": "valid-no-op",
            },
        }

    def validate(self) -> dict[str, Any]:
        problems: list[dict[str, Any]] = []
        cards = self.list(limit=2000)
        ids = {card["cardId"] for card in cards}
        seen_edges: set[tuple[str, str]] = set()
        output_contract_digests: list[str] = []
        preserve_instructions: list[str] = []
        success_methods: list[str] = []
        for card in cards:
            for field in ("cardId", "name", "deck", "claim", "activation", "evaluation", "advice", "provenance", "revision"):
                if not card.get(field):
                    problems.append({"cardId": card.get("cardId"), "problem": f"missing {field}"})
            output_contract = card.get("outputContract")
            for problem in validate_card_output_contract(output_contract, card=card):
                problems.append({"cardId": card.get("cardId"), "problem": problem})
            if isinstance(output_contract, dict):
                digest = output_contract.get("contractDigest")
                preserve_instruction = output_contract.get("preserveNote", {}).get("instruction")
                success_method = output_contract.get("successTest", {}).get("method")
                if isinstance(digest, str):
                    output_contract_digests.append(digest)
                if isinstance(preserve_instruction, str):
                    preserve_instructions.append(preserve_instruction)
                if isinstance(success_method, str):
                    success_methods.append(success_method)
            activation = card.get("activation", {})
            tag_projection = activation.get("tagRegistry", {})
            tag_references = tag_projection.get("references", [])
            source_tags = activation.get("tags", [])
            if tag_projection.get("schemaVersion") != CARD_PROJECTION_SCHEMA_VERSION:
                problems.append({"cardId": card["cardId"], "problem": "missing or invalid Card tag projection version"})
            if (
                tag_projection.get("registryId") != TAG_REGISTRY_ID
                or tag_projection.get("registryVersion") != TAG_REGISTRY_VERSION
                or tag_projection.get("sourceCatalogSha256") != TAG_REGISTRY_CATALOG_SHA256
                or tag_projection.get("sourceField") != "Group Tags"
            ):
                problems.append({"cardId": card["cardId"], "problem": "Card tag projection registry/source binding is invalid"})
            if tag_projection.get("registrySha256") != EXPECTED_TAG_REGISTRY_SHA256:
                problems.append({"cardId": card["cardId"], "problem": "Card tag registry digest drift"})
            if tag_projection.get("sourceTags") != source_tags:
                problems.append({"cardId": card["cardId"], "problem": "tag projection source text/order differs from activation tags"})
            if source_tags != [reference.get("sourceTagText") for reference in tag_references]:
                problems.append({"cardId": card["cardId"], "problem": "tag references differ from exact source tags"})
            canonical_tag_ids = list(dict.fromkeys(
                reference.get("tagId") for reference in tag_references if reference.get("tagId")
            ))
            if tag_projection.get("canonicalTagIds") != canonical_tag_ids:
                problems.append({"cardId": card["cardId"], "problem": "canonical tag facet IDs differ from references"})
            if [reference.get("sourceTagOrdinal") for reference in tag_references] != list(range(1, len(source_tags) + 1)):
                problems.append({"cardId": card["cardId"], "problem": "tag source ordinals are missing or out of order"})
            tag_locator_ids = [reference.get("locatorId") for reference in tag_references]
            if len(tag_locator_ids) != len(set(tag_locator_ids)) or any(not locator for locator in tag_locator_ids):
                problems.append({"cardId": card["cardId"], "problem": "tag source locators are missing or duplicated"})
            if any(
                reference.get("schemaVersion") != CARD_REFERENCE_SCHEMA_VERSION
                or reference.get("truthStatus") != "exact-source-form-resolved-by-frozen-v1-curation"
                or not isinstance(reference.get("sourceTagText"), str)
                or reference.get("sourceTagSha256") != digest_text(reference.get("sourceTagText", ""))
                or reference.get("tagId") != normalized_tag_registry_id("wtag", reference.get("canonicalLabel"))
                or reference.get("categoryId") != normalized_tag_registry_id("wtagcat", card.get("deck"))
                or reference.get("familyId") != normalized_tag_registry_id("wtagfam", card.get("subdeck"))
                for reference in tag_references
            ):
                problems.append({"cardId": card["cardId"], "problem": "tag reference provenance is invalid"})
            projection_without_digest = {
                key: value for key, value in tag_projection.items() if key != "projectionSha256"
            }
            if tag_projection.get("projectionSha256") != digest_text(json_dump(projection_without_digest)):
                problems.append({"cardId": card["cardId"], "problem": "Card tag projection digest mismatch"})
            if "/Users/" in json_dump(tag_projection) or "file://" in json_dump(tag_projection):
                problems.append({"cardId": card["cardId"], "problem": "Card tag projection leaks a custody path"})
            dependencies = activation.get("dependencies", [])
            edges = activation.get("dependencyEdges", [])
            for dependency in dependencies:
                if dependency not in ids:
                    problems.append({"cardId": card["cardId"], "problem": "unknown dependency", "dependency": dependency})
            if dependencies != [edge.get("targetCardId") for edge in edges]:
                problems.append({"cardId": card["cardId"], "problem": "dependency edge order/set differs from source dependencies"})
            for edge in edges:
                key = (card["cardId"], edge.get("targetCardId"))
                if key in seen_edges:
                    problems.append({"cardId": card["cardId"], "problem": "duplicate relationship", "targetCardId": key[1]})
                seen_edges.add(key)
                if edge.get("sourceCardId") != card["cardId"]:
                    problems.append({"cardId": card["cardId"], "problem": "relationship source mismatch"})
                if edge.get("targetCardId") not in ids:
                    problems.append({"cardId": card["cardId"], "problem": "unknown relationship target", "targetCardId": edge.get("targetCardId")})
                if edge.get("relation") not in RELATION_TYPES:
                    problems.append({"cardId": card["cardId"], "problem": "unknown relationship type", "relation": edge.get("relation")})
                if bool(edge.get("hardGate")) != (edge.get("relation") == "requires"):
                    problems.append({"cardId": card["cardId"], "problem": "hardGate must be true exactly for requires"})
                for required in ("edgeId", "sourceField", "sourceCatalogSha256", "classificationVersion", "classificationManifestSha256", "rationaleCode", "rationale", "curator", "truthStatus", "reviewedAt", "classificationDigest"):
                    if not edge.get(required):
                        problems.append({"cardId": card["cardId"], "problem": f"relationship missing {required}", "targetCardId": edge.get("targetCardId")})
                if edge.get("relation") == "protects" and edge.get("sentinelCardId") not in ids:
                    problems.append({"cardId": card["cardId"], "problem": "protects relationship lacks valid Sentinel"})
            provenance = card.get("provenance", {})
            if tag_projection.get("sourceCatalogSha256") != provenance.get("catalogDigest"):
                problems.append({"cardId": card["cardId"], "problem": "Card tag projection catalog binding differs from Card provenance"})
            if any(
                reference.get("catalogRowSha256") != provenance.get("catalogRowDigest")
                for reference in tag_references
            ):
                problems.append({"cardId": card["cardId"], "problem": "tag reference row binding differs from Card provenance"})
            source_registry = provenance.get("sourceRegistry", {})
            report_refs = source_registry.get("sourceReportRefs", [])
            section_refs = source_registry.get("sourceSectionRefs", [])
            if source_registry.get("schemaVersion") != CARD_SOURCE_SCHEMA_VERSION:
                problems.append({"cardId": card["cardId"], "problem": "missing or invalid Card source registry version"})
            if source_registry.get("registrySha256") != EXPECTED_SOURCE_REGISTRY_SHA256:
                problems.append({"cardId": card["cardId"], "problem": "Card source registry digest drift"})
            if provenance.get("sourceReports", []) != [ref.get("sourceId") for ref in report_refs]:
                problems.append({"cardId": card["cardId"], "problem": "source report refs differ from catalog tokens"})
            if provenance.get("sourceSections", []) != [ref.get("sourceSectionLabel") for ref in section_refs]:
                problems.append({"cardId": card["cardId"], "problem": "source section refs differ from catalog labels"})
            locator_ids = [ref.get("locatorId") for ref in section_refs]
            if len(locator_ids) != len(set(locator_ids)) or any(not locator_id for locator_id in locator_ids):
                problems.append({"cardId": card["cardId"], "problem": "source section locators are missing or duplicated"})
            if any(ref.get("truthStatus") != "exact-catalog-source-section-label" for ref in section_refs):
                problems.append({"cardId": card["cardId"], "problem": "source section locator lacks exact truth label"})
            if "/Users/" in json_dump(source_registry) or "file://" in json_dump(source_registry):
                problems.append({"cardId": card["cardId"], "problem": "Card source provenance leaks a custody path"})
        registry = self.relationships()
        if len(cards) == 160:
            if (
                len(output_contract_digests), len(set(output_contract_digests)),
                len(preserve_instructions), len(set(preserve_instructions)),
                len(success_methods), len(set(success_methods)),
            ) != (160, 160, 160, 160, 160, 160):
                problems.append({
                    "problem": "all 160 Cards must have distinct preserve and success-test output contracts",
                    "actual": {
                        "contractDigests": len(output_contract_digests),
                        "uniqueContractDigests": len(set(output_contract_digests)),
                        "preserveInstructions": len(preserve_instructions),
                        "uniquePreserveInstructions": len(set(preserve_instructions)),
                        "successMethods": len(success_methods),
                        "uniqueSuccessMethods": len(set(success_methods)),
                    },
                })
            expected_counts = {
                "requires": 58, "recommended_precheck": 10, "informs": 72,
                "protects": 20, "related": 6, "reciprocal_system": 112,
            }
            if registry["relationshipCount"] != 278:
                problems.append({"problem": "expected exactly 278 classified relationships", "actual": registry["relationshipCount"]})
            if registry["relationCounts"] != expected_counts:
                problems.append({"problem": "relationship type count drift", "actual": registry["relationCounts"]})
            audit = registry["cyclicComponentAudit"]
            if (audit["componentCount"], audit["cardCount"], audit["edgeCount"], audit["allReviewed"]) != (26, 80, 112, True):
                problems.append({"problem": "cyclic component audit drift", "actual": audit})
            dag = registry["requiresDag"]
            if not dag["acyclic"] or dag["maximumDependencyDepth"] != 3:
                problems.append({"problem": "requires graph must be a depth-3 DAG", "actual": dag})
        return {"ok": not problems, "cardCount": len(cards), "problems": problems}
