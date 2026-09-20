from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
from typing import Any


SCHEMA_VERSION = "hapa.m6-implementation-status.v1"
PUBLISHED_AT = "2026-09-20T00:00:00Z"
ROOT = Path(__file__).resolve().parents[1]


def _canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _file_digest(relative_path: str) -> str | None:
    path = ROOT / relative_path
    if not path.is_file():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


EVIDENCE = (
    {
        "evidenceId": "mwp060-report",
        "artifactKind": "versioned-implementation-report",
        "artifactPath": "reports/mwp-060-wisdom-specialists/2026-09-20/README.md",
        "expectedDigest": "13597f0269576194fef6454023f9c5906d3401094000c756de39357502c36301",
        "claimScope": "specialist implementation, authority boundaries, and verification",
    },
    {
        "evidenceId": "mwp060-live-projection",
        "artifactKind": "truth-labeled-live-projection-receipt",
        "artifactPath": "reports/mwp-060-wisdom-specialists/2026-09-20/live-projection-summary.json",
        "expectedDigest": "e6558b29911500f0288d1fa1a0a77c6e96fadff11861faa8ae37492f61f26eb0",
        "claimScope": "live specialist projection and zero-write recovery",
    },
    {
        "evidenceId": "mwp061-report",
        "artifactKind": "versioned-implementation-report",
        "artifactPath": "reports/mwp-061-media-handoffs/2026-09-20/README.md",
        "expectedDigest": "07f3d666f90d22bdbba1d146401170af70adb4c87da57f51ce402db558ac10b3",
        "claimScope": "media handoff contract, ownership, and verification",
    },
    {
        "evidenceId": "mwp061-live-and-fixture",
        "artifactKind": "live-health-and-deterministic-contract-receipt",
        "artifactPath": "reports/mwp-061-media-handoffs/2026-09-20/live-and-fixture-summary.json",
        "expectedDigest": "4d6a7898720880f1e68e2476e98e0cc35869a1378017495e0d3b559be0f4c688",
        "claimScope": "owner health, lifecycle fixtures, replay, and recovery",
    },
)


CAPABILITIES = (
    {
        "capabilityId": "m6-wisdom-proposal-mining",
        "name": "Evidence-backed Wisdom proposal mining",
        "implementationStatus": "implemented",
        "contractStatus": "implemented-closed-contract",
        "runnableIntegrationStatus": "runnable-local-read-only-projection",
        "liveReceiptStatus": "live-executed",
        "qualityEvidenceStatus": "structural-case-diversity-only",
        "crossNodeAcknowledgementStatus": "not-applicable",
        "owner": "hapa-wisdom-studio.card-governance-and-wisdom-candidate-ledgers",
        "evidenceRefs": ["mwp060-report", "mwp060-live-projection"],
        "limits": [
            "One NAR-007 proposal has supporting and counterexample cases.",
            "No literary usefulness, reader effect, Card acceptance, or independent-source diversity is claimed.",
        ],
    },
    {
        "capabilityId": "m6-timeline-canon-review",
        "name": "Timeline and canon candidate review",
        "implementationStatus": "implemented",
        "contractStatus": "implemented-owner-reusing-review",
        "runnableIntegrationStatus": "runnable-deterministic-fixture",
        "liveReceiptStatus": "not-tested-live-no-temporal-model",
        "qualityEvidenceStatus": "not-tested-live",
        "crossNodeAcknowledgementStatus": "not-applicable",
        "owner": "hapa-wisdom-studio.temporal-model-and-story-owners",
        "evidenceRefs": ["mwp060-report", "mwp060-live-projection"],
        "limits": [
            "The deterministic fixture executes and replays a candidate review.",
            "The live project has no temporal model; no clean canon result or canon promotion is claimed.",
        ],
    },
    {
        "capabilityId": "m6-curriculum-proposal",
        "name": "Exact-revision Card curriculum proposal",
        "implementationStatus": "implemented",
        "contractStatus": "implemented-bounded-proposal",
        "runnableIntegrationStatus": "runnable-local-read-only-projection",
        "liveReceiptStatus": "live-executed-candidate-only",
        "qualityEvidenceStatus": "not-tested-creative-benefit",
        "crossNodeAcknowledgementStatus": "not-applicable",
        "owner": "hapa-wisdom-studio.card-catalog-and-subdeck-taxonomy",
        "evidenceRefs": ["mwp060-report", "mwp060-live-projection"],
        "limits": [
            "The bounded NAR-007/NAR-019/NAR-024 plan is candidate-only.",
            "No learning outcome, creative benefit, or catalog promotion is claimed.",
        ],
    },
    {
        "capabilityId": "m6-image-handoff",
        "name": "Provenance-complete image draft handoff",
        "implementationStatus": "implemented",
        "contractStatus": "implemented-append-only-draft-contract",
        "runnableIntegrationStatus": "runnable-local-contract-fixture",
        "liveReceiptStatus": "blocked-owner-unreachable",
        "qualityEvidenceStatus": "not-tested-no-external-generation",
        "crossNodeAcknowledgementStatus": "not-tested-no-owner-acknowledgement",
        "owner": "hapa-media-node",
        "evidenceRefs": ["mwp061-report", "mwp061-live-and-fixture"],
        "limits": [
            "The owner health route at port 8723 was unreachable during the recorded run.",
            "No image was generated, acknowledged, quality-reviewed, or promoted.",
        ],
    },
    {
        "capabilityId": "m6-audio-handoff",
        "name": "Provenance-complete audio draft handoff",
        "implementationStatus": "implemented",
        "contractStatus": "implemented-append-only-draft-contract",
        "runnableIntegrationStatus": "runnable-local-contract-fixture",
        "liveReceiptStatus": "blocked-owner-unreachable",
        "qualityEvidenceStatus": "not-tested-no-external-generation",
        "crossNodeAcknowledgementStatus": "not-tested-no-owner-acknowledgement",
        "owner": "hapa-media-node:h3",
        "evidenceRefs": ["mwp061-report", "mwp061-live-and-fixture"],
        "limits": [
            "The owner health route at port 8723 was unreachable during the recorded run.",
            "Fixture receipts prove the lifecycle contract only, not a remote acknowledgement or audio quality.",
        ],
    },
    {
        "capabilityId": "m6-video-handoff",
        "name": "Provenance-complete video draft handoff",
        "implementationStatus": "scaffolded",
        "contractStatus": "implemented-studio-handoff-to-phase-1-owner",
        "runnableIntegrationStatus": "runnable-local-contract-fixture",
        "liveReceiptStatus": "blocked-owner-unreachable",
        "qualityEvidenceStatus": "not-tested-no-external-generation",
        "crossNodeAcknowledgementStatus": "not-tested-no-owner-acknowledgement",
        "owner": "hapa-video-generation-node",
        "evidenceRefs": ["mwp061-report", "mwp061-live-and-fixture"],
        "limits": [
            "The receiving owner is truth-labeled Phase 1 scaffold and its port 8742 route was unreachable.",
            "Stub output is not model generation; no video quality or promotion is claimed.",
        ],
    },
    {
        "capabilityId": "m6-proposed-media-generation-node",
        "name": "Proposed consolidated Media Generation Node",
        "implementationStatus": "future-proposal",
        "contractStatus": "not-implemented",
        "runnableIntegrationStatus": "not-runnable",
        "liveReceiptStatus": "not-tested-no-owner",
        "qualityEvidenceStatus": "not-tested",
        "crossNodeAcknowledgementStatus": "not-tested",
        "owner": None,
        "evidenceRefs": ["mwp061-report"],
        "limits": [
            "This proposal is not registered as an existing generation authority.",
            "Existing media-node owners remain authoritative until a separate reviewed integration exists.",
        ],
    },
)


REVIEWED_PATTERNS = (
    {
        "patternId": "m6-pattern-separate-truth-axes",
        "title": "Separate contract, runnable, live, quality, and acknowledgement facts",
        "reviewStatus": "operational-proxy-reviewed",
        "reviewedBy": "codex:operational-review-proxy",
        "evidenceRefs": ["mwp060-report", "mwp061-report"],
        "scope": "machine-verifiable implementation and operations only",
    },
    {
        "patternId": "m6-pattern-candidate-only-specialists",
        "title": "Specialist projections remain candidate-only at owner boundaries",
        "reviewStatus": "operational-proxy-reviewed",
        "reviewedBy": "codex:operational-review-proxy",
        "evidenceRefs": ["mwp060-report", "mwp060-live-projection"],
        "scope": "source/catalog/canon/accepted-head non-mutation and replay",
    },
    {
        "patternId": "m6-pattern-receipt-before-remote-claim",
        "title": "Owner readiness and acknowledgement are distinct append-only facts",
        "reviewStatus": "operational-proxy-reviewed",
        "reviewedBy": "codex:operational-review-proxy",
        "evidenceRefs": ["mwp061-report", "mwp061-live-and-fixture"],
        "scope": "handoff lifecycle, cancellation acknowledgement, rollback, and recovery",
    },
    {
        "patternId": "m6-pattern-draft-media-custody",
        "title": "Media handoffs carry exact provenance and remain draft-only",
        "reviewStatus": "operational-proxy-reviewed",
        "reviewedBy": "codex:operational-review-proxy",
        "evidenceRefs": ["mwp061-report", "mwp061-live-and-fixture"],
        "scope": "provenance completeness and promotion denial, not media quality",
    },
)


def m6_status_document() -> dict[str, Any]:
    evidence = []
    for declared in EVIDENCE:
        item = copy.deepcopy(declared)
        observed = _file_digest(item["artifactPath"])
        item["observedDigest"] = observed
        item["verificationStatus"] = (
            "digest-match"
            if observed == item["expectedDigest"]
            else "missing"
            if observed is None
            else "digest-mismatch"
        )
        evidence.append(item)

    capabilities = copy.deepcopy(list(CAPABILITIES))
    counts: dict[str, int] = {}
    for item in capabilities:
        counts[item["implementationStatus"]] = counts.get(item["implementationStatus"], 0) + 1
    blocked = sum(item["liveReceiptStatus"].startswith("blocked-") for item in capabilities)
    not_tested = sum(
        "not-tested" in item["liveReceiptStatus"]
        or "not-tested" in item["qualityEvidenceStatus"]
        or "not-tested" in item["crossNodeAcknowledgementStatus"]
        for item in capabilities
    )

    document: dict[str, Any] = {
        "schemaVersion": SCHEMA_VERSION,
        "publicationId": "m6-status-2026-09-20-v1",
        "publishedAt": PUBLISHED_AT,
        "milestone": "M6-additional-specialists",
        "summary": {
            "capabilityCount": len(capabilities),
            "implementationStatusCounts": dict(sorted(counts.items())),
            "blockedLiveCapabilityCount": blocked,
            "capabilitiesWithNotTestedAxisCount": not_tested,
            "allEvidenceDigestsMatch": all(
                item["verificationStatus"] == "digest-match" for item in evidence
            ),
        },
        "capabilities": capabilities,
        "evidence": evidence,
        "reviewedProtocolPatterns": copy.deepcopy(list(REVIEWED_PATTERNS)),
        "authority": {
            "operationalReviewProxyUsed": True,
            "operationalReviewProxyScope": [
                "contract closure",
                "evidence digest integrity",
                "deterministic replay and recovery",
                "authority non-mutation",
                "UI API CLI parity",
                "security and privacy assertions covered by tests",
            ],
            "genuineHumanLiteraryAcceptanceClaimed": False,
            "humanCanonJudgmentClaimed": False,
            "crossNodeAcknowledgementClaimed": False,
            "mediaQualityClaimed": False,
            "creativeBenefitClaimed": False,
            "cardPromotionPerformed": False,
            "canonPromotionPerformed": False,
            "generatedMediaPromotionPerformed": False,
        },
        "recovery": {
            "mode": "read-only-deterministic-republication",
            "databaseRowsChanged": 0,
        },
    }
    document["projectionDigest"] = _digest(document)
    return document
