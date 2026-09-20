#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.card_governance import CASE_APPEND_SCHEMA_VERSION, CardGovernanceService
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.wisdom_candidates import PROPOSAL_REQUEST_SCHEMA_VERSION, WisdomCandidateStore
from hapa_wisdom_studio.wisdom_specialists import WisdomSpecialistWorkbench


OBSERVED_AT = "2026-09-20T18:57:55Z"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main() -> int:
    parser = argparse.ArgumentParser(description="Append and project the bounded MWP-060 NAR-007 live specialist evidence.")
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    database = args.database.expanduser().resolve()
    support_report = ROOT / "reports/mwp-025-m2-integration/2026-09-20/mwp-025-report.json"
    counter_report = ROOT / "reports/mwp-052-quality-scale/2026-09-20/mwp-052-quality-scale-report.json"

    with Database(database) as db:
        card = db.one("SELECT current_revision_id FROM cards WHERE id='NAR-007'")
        project = db.one("SELECT id FROM projects ORDER BY created_at LIMIT 1")
        if card is None or project is None:
            raise SystemExit("The target database must contain NAR-007 and one project")
        revision_id = card["current_revision_id"]
        governance = CardGovernanceService(db)
        support = governance.record_case({
            "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
            "caseId": "case-mwp060-nar007-live-support",
            "cardId": "NAR-007",
            "cardRevisionId": revision_id,
            "caseType": "experience-case",
            "summary": "The live qualified oMLX run applied exact NAR-007 evidence and guardrails, then produced an inert proposal without changing the accepted head or canon.",
            "sourceRefs": [{"recordType": "external-artifact", "recordId": "mwp025-live-integration-report", "recordDigest": sha256(support_report)}],
            "truthStatus": "agent-hypothesis",
            "actorId": "system:mwp060-evidence-curator",
            "observedAt": OBSERVED_AT,
        })
        counter = governance.record_case({
            "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
            "caseId": "case-mwp060-nar007-quality-counterexample",
            "cardId": "NAR-007",
            "cardRevisionId": revision_id,
            "caseType": "quality-case",
            "summary": "Structural correctness and sealed provenance do not establish general literary benefit or human reader preference; those outcomes remain separately measured and may be not-tested.",
            "sourceRefs": [{"recordType": "external-artifact", "recordId": "mwp052-quality-scale-report", "recordDigest": sha256(counter_report)}],
            "truthStatus": "synthetic-quality-case",
            "actorId": "system:mwp060-evidence-curator",
            "observedAt": OBSERVED_AT,
        })
        candidate = WisdomCandidateStore(db).propose({
            "schemaVersion": PROPOSAL_REQUEST_SCHEMA_VERSION,
            "candidateId": "wisdom-candidate-mwp060-nar007-boundary",
            "candidateType": "operational-contract-amendment",
            "sourceCardId": "NAR-007",
            "sourceCardRevisionId": revision_id,
            "title": "Separate causal correctness from literary efficacy",
            "rationale": "The live Card run supports exact causal analysis, while the quality counterexample shows that trusted-code correctness cannot substitute for a human literary outcome.",
            "proposedChange": "Report causal-chain correctness, proposal authority, and literary efficacy as three independent outcomes; never infer reader benefit from a structurally valid NAR-007 run.",
            "preserve": "Preserve NAR-007 source text, exact evidence, fair inferability, the inert proposal boundary, and all not-tested literary outcomes.",
            "successTest": "Replay the supporting and counterexample cases: exact causal checks remain actionable, no catalog/canon/head mutation occurs, and literary efficacy stays not-tested until independently reviewed.",
            "caseRefs": [
                {"caseId": support["caseId"], "caseDigest": support["caseDigest"], "evidenceRole": "supporting"},
                {"caseId": counter["caseId"], "caseDigest": counter["caseDigest"], "evidenceRole": "counterexample"},
            ],
            "miner": {"actorId": "system:mwp060-deterministic-miner", "actorKind": "deterministic-extractor", "providerId": None, "modelId": None, "invocationId": None},
            "observedAt": OBSERVED_AT,
        })
        first = WisdomSpecialistWorkbench(db).overview(project["id"])
        second = WisdomSpecialistWorkbench(db).overview(project["id"])
        output = {
            "ok": True,
            "database": str(database),
            "projectId": project["id"],
            "cardId": "NAR-007",
            "cardRevisionId": revision_id,
            "supportCaseId": support["caseId"],
            "supportCaseDigest": support["caseDigest"],
            "counterexampleCaseId": counter["caseId"],
            "counterexampleCaseDigest": counter["caseDigest"],
            "candidateId": candidate["candidateId"],
            "candidateDigest": candidate["candidateDigest"],
            "caseDiversityPassed": first["wisdomMining"]["proposals"][0]["caseDiversityGate"]["passed"],
            "timelineCanonReviewStatus": first["timelineCanonReview"]["status"],
            "curriculumPlanId": first["curriculumProposal"]["planId"],
            "curriculumCardCount": first["curriculumProposal"]["cardCount"],
            "projectionDigest": first["projectionDigest"],
            "reloadStable": first["projectionDigest"] == second["projectionDigest"],
            "databaseRowsChangedByProjection": first["recovery"]["databaseRowsChanged"],
            "authority": first["authority"],
        }
        print(json.dumps(output, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
