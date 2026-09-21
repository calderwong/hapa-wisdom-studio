from __future__ import annotations

import argparse
import hashlib
import json
import platform
import re
import sys
import time
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, default_db_path, json_dump, json_load, utc_now
from hapa_wisdom_studio.story import StoryStudio


COUNT_TABLES = (
    "analysis_runs",
    "card_run_records",
    "card_experiences",
    "revision_transactions",
    "proposals",
    "opportunity_tickets",
    "manuscript_versions",
    "revision_head_decisions",
    "story_objects",
    "events",
)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _counts(db: Database) -> dict[str, int]:
    counts = {}
    for table in COUNT_TABLES:
        exists = db.connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        counts[table] = (
            int(db.connection.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            if exists else 0
        )
    return counts


def _word_spans(content: str, count: int) -> list[tuple[int, int, int]]:
    words = list(re.finditer(r"\S+", content))
    if len(words) < count:
        raise RuntimeError(f"source has {len(words)} words; at least {count} are required")
    spans = []
    for index in range(count):
        first = index * len(words) // count
        after = (index + 1) * len(words) // count
        start = words[first].start()
        end = words[after - 1].end()
        spans.append((start, end, after - first))
    return spans


def _project_head(db: Database, project_id: str) -> dict[str, Any]:
    project = db.one(
        "SELECT id,kind,status,current_manuscript_version_id FROM projects WHERE id=?",
        (project_id,),
    )
    if not project:
        raise RuntimeError("pilot project does not exist")
    version_id = project["current_manuscript_version_id"]
    if not version_id:
        raise RuntimeError("pilot project has no current manuscript version")
    version = db.one(
        "SELECT id,content_digest,word_count,accepted FROM manuscript_versions WHERE id=? AND project_id=?",
        (version_id, project_id),
    )
    if not version:
        raise RuntimeError("current manuscript version is missing")
    return {"project": project, "version": version}


def run_pilot(
    *,
    db_path: Path,
    project_id: str,
    card_id: str,
    cycle_count: int,
    source_snapshot_sha256: str,
    authorization_id: str,
    authorized_by: str,
    operational_reviewer: str,
    source_kind: str,
    data_classification: str,
    source_revision: str,
) -> dict[str, Any]:
    path = db_path.expanduser().resolve()
    if path == default_db_path().expanduser().resolve():
        raise RuntimeError("real-novel pilot refuses the default live database; use an isolated clone")
    if path.is_symlink() or not path.is_file():
        raise RuntimeError("pilot database must be an existing non-symlinked isolated clone")
    if not re.fullmatch(r"[a-f0-9]{64}", source_snapshot_sha256):
        raise RuntimeError("source snapshot SHA-256 is required")
    if not 10 <= cycle_count <= 50:
        raise RuntimeError("cycle count must be between 10 and 50")
    if source_kind not in {"operator-owned-real-novel", "synthetic-fixture"}:
        raise RuntimeError("source kind must explicitly distinguish real novel from synthetic fixture")
    if data_classification not in {"PRIVATE_REAL", "SYNTHETIC_PUBLIC"}:
        raise RuntimeError("unsupported data classification")
    if not re.fullmatch(r"[a-f0-9]{7,64}", source_revision):
        raise RuntimeError("exact hexadecimal source revision is required")
    started_at = utc_now()
    started = time.perf_counter()
    working_database_sha256_before = _sha256(path)

    with Database(path) as db:
        studio = StoryStudio(db)
        engine = WisdomEngine(db)
        card = CardCatalog(db).get(card_id)
        if card is None:
            raise RuntimeError(f"pilot Card is unavailable: {card_id}")
        head_before = _project_head(db, project_id)
        if head_before["project"]["kind"] != "novel":
            raise RuntimeError("pilot project is not declared as a novel")
        manuscript = studio.manuscript(project_id, head_before["version"]["id"])
        content = manuscript["version"]["content"]
        content_digest = digest_text(content)
        if content_digest != head_before["version"]["content_digest"]:
            raise RuntimeError("current manuscript body does not match its sealed digest")
        spans = _word_spans(content, cycle_count)
        before = _counts(db)
        cycle_receipts = []
        for index, (start, end, word_count) in enumerate(spans, start=1):
            writing = content[start:end]
            cycle_started = time.perf_counter()
            result = engine.run(
                {
                    "projectId": project_id,
                    "manuscriptVersionId": head_before["version"]["id"],
                    "evaluationUnitId": f"wis127:{content_digest}:span:{index:02d}",
                    "unitType": "span",
                    "developmentStage": "draft",
                    "mode": "evaluate",
                    "executionPath": "deterministic",
                    "cardIds": [card_id],
                    "writing": writing,
                    "context": "WIS-127 local-private operational walkthrough; source remains unchanged.",
                    "intentStatement": "Inspect causal-chain mechanics without asserting author intent or literary benefit.",
                    "observedSymptoms": ["Operational comparison only; no literary symptom is asserted."],
                    "protectedInvariants": [
                        "Source prose remains immutable during this pilot.",
                        "Accepted head and canon remain unchanged.",
                    ],
                    "forbiddenOperations": ["accept-prose", "move-accepted-head", "mutate-canon", "external-writeback"],
                },
                actor_id=operational_reviewer,
            )
            if result.get("runId") is None or len(result.get("cardRuns", [])) != 1:
                raise RuntimeError(f"cycle {index} did not create exactly one Card run")
            record = db.one(
                "SELECT id,record_json FROM card_run_records WHERE run_id=? AND card_id=?",
                (result["runId"], card_id),
            )
            experience = db.one(
                "SELECT id,event_digest,record_digest FROM card_experiences WHERE idempotency_key=?",
                (f"experience:{result['runId']}:{card_id}:run-sealed",),
            )
            transaction = result["revisionTransaction"]
            card_run = result["cardRuns"][0]
            if not record or not experience or transaction.get("status") != "proposed":
                raise RuntimeError(f"cycle {index} did not seal its append-only evidence")
            stored_record = json_load(record["record_json"], {})
            cycle_receipts.append({
                "cycle": index,
                "sourceSpan": {
                    "startOffset": start,
                    "endOffset": end,
                    "wordCount": word_count,
                    "contentDigest": digest_text(writing),
                    "bodyIncluded": False,
                },
                "runId": result["runId"],
                "routeId": result["route"]["routeId"],
                "routeDigest": result["route"]["recordDigest"],
                "cardRunRecordId": record["id"],
                "cardRunRecordDigest": WisdomEngine._card_run_record_digest(stored_record),
                "experienceEventId": experience["id"],
                "experienceEventDigest": experience["event_digest"],
                "experienceRecordDigest": experience["record_digest"],
                "revisionTransactionId": transaction["transactionId"],
                "proposalId": result["proposalId"],
                "proposalState": transaction["status"],
                "evidenceSpanCount": len(card_run.get("evidence", [])),
                "applicable": bool(card_run.get("applicable")),
                "priorityScore": card_run.get("priorityScore"),
                "execution": {
                    "kind": result["execution"]["kind"],
                    "semantic": result["execution"]["semantic"],
                    "providerId": result["execution"]["providerId"],
                    "modelId": result["execution"]["modelId"],
                    "avatarParticipation": result["execution"]["avatarParticipation"],
                },
                "elapsedMilliseconds": round((time.perf_counter() - cycle_started) * 1000, 3),
            })

        after = _counts(db)
        head_after = _project_head(db, project_id)
        manuscript_after = studio.manuscript(project_id, head_after["version"]["id"])
        content_digest_after = digest_text(manuscript_after["version"]["content"])
        expected_exact_deltas = {
            "analysis_runs": cycle_count,
            "card_run_records": cycle_count,
            "card_experiences": cycle_count,
            "revision_transactions": cycle_count,
            "proposals": cycle_count,
            "manuscript_versions": 0,
            "revision_head_decisions": 0,
            "story_objects": 0,
        }
        actual_deltas = {table: after[table] - before[table] for table in COUNT_TABLES}
        for table, expected in expected_exact_deltas.items():
            if actual_deltas[table] != expected:
                raise RuntimeError(f"unexpected {table} delta: {actual_deltas[table]} != {expected}")
        head_unchanged = (
            head_after["version"]["id"] == head_before["version"]["id"]
            and head_after["version"]["content_digest"] == head_before["version"]["content_digest"]
            and content_digest_after == content_digest
        )
        if not head_unchanged:
            raise RuntimeError("pilot changed the accepted manuscript head or source digest")

    elapsed = time.perf_counter() - started
    cycle_times = [item["elapsedMilliseconds"] for item in cycle_receipts]
    evidence_free = sum(item["evidenceSpanCount"] == 0 for item in cycle_receipts)
    applicable = sum(item["applicable"] for item in cycle_receipts)
    report = {
        "schemaVersion": "hapa.real-novel-card-pilot-report.v1",
        "cardId": "wis-127-real-novel-pilot",
        "startedAt": started_at,
        "completedAt": utc_now(),
        "implementation": {
            "sourceRevision": source_revision,
            "pythonVersion": platform.python_version(),
            "pythonImplementation": platform.python_implementation(),
        },
        "authorization": {
            "authorizationId": authorization_id,
            "authorizedBy": authorized_by,
            "scope": "local-private-isolated-clone-ten-cycle-operational-walkthrough",
            "privacyAuthorityGranted": True,
            "externalTransmissionAuthorized": False,
            "operationalProxyAuthorized": True,
            "rawAuthorizationStatementIncluded": False,
        },
        "source": {
            "sourceKind": source_kind,
            "dataClassification": data_classification,
            "projectId": project_id,
            "projectNameIncluded": False,
            "manuscriptVersionId": head_before["version"]["id"],
            "manuscriptDigest": content_digest,
            "wordCount": head_before["version"]["word_count"],
            "bodyIncluded": False,
            "absolutePathIncluded": False,
            "sourceSnapshotSha256": source_snapshot_sha256,
            "workingDatabaseSha256Before": working_database_sha256_before,
        },
        "pilot": {
            "card": {"cardId": card_id, "cardRevisionId": card["revision"]["revisionId"]},
            "cycleCount": cycle_count,
            "comparisonDesign": "one current Card over ten ordered non-overlapping word-balanced spans of one accepted novel version",
            "cycles": cycle_receipts,
            "countsBefore": before,
            "countsAfter": after,
            "countDeltas": actual_deltas,
            "allCyclesComplete": len(cycle_receipts) == cycle_count,
            "allRunsProposalOnly": all(item["proposalState"] == "proposed" for item in cycle_receipts),
            "allSourceSpansBodyFree": all(not item["sourceSpan"]["bodyIncluded"] for item in cycle_receipts),
            "acceptedHeadUnchanged": head_unchanged,
            "sourceDigestUnchanged": content_digest_after == content_digest,
            "providerInvocationCount": sum(item["execution"]["providerId"] is not None for item in cycle_receipts),
            "avatarParticipationCount": sum(item["execution"]["avatarParticipation"] != "not-invoked" for item in cycle_receipts),
        },
        "outcomeAndFriction": {
            "operationalOutcome": "complete",
            "completedCycleCount": len(cycle_receipts),
            "applicableCycleCount": applicable,
            "evidenceFreeCycleCount": evidence_free,
            "totalElapsedSeconds": round(elapsed, 6),
            "meanCycleMilliseconds": round(sum(cycle_times) / len(cycle_times), 3),
            "maximumCycleMilliseconds": max(cycle_times),
            "frictionObservations": [
                "The accepted source is one large stored Scene, so the pilot needed exact body-free span partitioning to obtain ten comparable units.",
                "Every deterministic Card run creates a separate proposal and transaction; the product has no single ten-cycle pilot command or aggregate UI.",
                "Deterministic explicit selection can verify mechanics without a ready provider, but it cannot establish semantic or literary quality.",
                "No genuine author outcome was collected; operational completion and literary benefit remain separate facts.",
            ],
            "recommendedFollowUp": [
                "Keep multi-cycle experiment lineage and aggregate comparison work in the existing efficacy-lab roadmap.",
                "Require a separately recorded genuine-author review before any literary-benefit or lovability claim.",
            ],
            "literaryBenefit": "not-measured",
            "readerEffectQuality": "not-measured",
            "canonJudgment": "not-performed",
        },
        "review": {
            "reviewedBy": operational_reviewer,
            "reviewKind": "Calder-authorized-operational-proxy",
            "operationalDecision": "accept-mechanics-and-friction-report",
            "genuineHumanAuthorReviewPerformed": False,
            "genuineHumanLiteraryAcceptanceClaimed": False,
            "humanCanonJudgmentClaimed": False,
            "qualityMeasured": False,
        },
        "authority": {
            "sourceDatabaseMutationPerformed": False,
            "isolatedCloneMutationPerformed": True,
            "acceptedStateMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "externalWritebackPerformed": False,
            "providerInvocationPerformed": False,
            "avatarInvocationPerformed": False,
        },
        "receiptDigest": "",
    }
    report["receiptDigest"] = hashlib.sha256(
        json_dump({key: value for key, value in report.items() if key != "receiptDigest"}).encode("utf-8")
    ).hexdigest()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Run a body-free ten-cycle WIS-127 Card pilot on an isolated database clone")
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--project", required=True)
    parser.add_argument("--card", default="NAR-007")
    parser.add_argument("--cycles", type=int, default=10)
    parser.add_argument("--source-snapshot-sha256", required=True)
    parser.add_argument("--authorization-id", required=True)
    parser.add_argument("--authorized-by", required=True)
    parser.add_argument("--operational-reviewer", default="codex:calder-authorized-operational-proxy")
    parser.add_argument("--source-kind", choices=["operator-owned-real-novel", "synthetic-fixture"], required=True)
    parser.add_argument("--data-classification", choices=["PRIVATE_REAL", "SYNTHETIC_PUBLIC"], required=True)
    parser.add_argument("--source-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = run_pilot(
        db_path=args.db,
        project_id=args.project,
        card_id=args.card,
        cycle_count=args.cycles,
        source_snapshot_sha256=args.source_snapshot_sha256,
        authorization_id=args.authorization_id,
        authorized_by=args.authorized_by,
        operational_reviewer=args.operational_reviewer,
        source_kind=args.source_kind,
        data_classification=args.data_classification,
        source_revision=args.source_revision,
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({
        "ok": report["pilot"]["allCyclesComplete"] and report["pilot"]["acceptedHeadUnchanged"],
        "cycleCount": report["pilot"]["cycleCount"],
        "literaryBenefit": report["outcomeAndFriction"]["literaryBenefit"],
        "genuineHumanAuthorReviewPerformed": report["review"]["genuineHumanAuthorReviewPerformed"],
        "receiptDigest": report["receiptDigest"],
        "output": str(args.output),
    }, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
