from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from typing import Any, Mapping, Sequence

from .recollection_contract import PROMPT_REVISION as RECOLLECTION_PROMPT_REVISION
from .scene_role_canary import PROMPT_REVISION, REQUEST_VERSION, digest_json, validate_request


TRIAL_VERSION = "hapa.m3-multiturn-trial.v1"
CHARACTER_INSTANCE_ID = "character-instance:nyra@third-bell-inert-branch"
SCENE_ID = "scene:the-third-bell-inert-continuation"
SOURCE_DIGEST = "a9a884f2579e63f4b02e14c333db77fa2e9d99d0c30014aa5b146e77d898bca6"
CARD_RUN_DIGEST = "519b0aae33e0994428a8d418202303a17963a24aa2d33c1a8836b22996b0b9c9"


BASE_EVIDENCE = [
    {
        "evidenceId": "source:key-found",
        "quote": "Nyra found the north-gate key beneath a coil of wet rope.",
    },
    {
        "evidenceId": "source:fog-quay",
        "quote": "The fog made a room of the quay.",
    },
    {
        "evidenceId": "source:tomas-claim",
        "quote": '"Your brother Elian sent me," Tomas said.',
    },
    {
        "evidenceId": "source:tide-chart-lie",
        "quote": "Tomas had lied about the tide charts last winter.",
    },
    {
        "evidenceId": "source:gate-locked",
        "quote": "Nyra kept the gate locked because Tomas had lied.",
    },
    {
        "evidenceId": "source:bell-and-open",
        "quote": "A bell rang once from the fog. Tomas looked toward the water. Nyra opened the gate.",
    },
    {
        "evidenceId": "card:nar-007-action",
        "quote": (
            "Ensure the decision to open the gate has an explicit or strongly inferable immediate "
            "consequence that propagates into the next scene; clarify the third bell without replacing "
            "intentional ambiguity."
        ),
    },
]


TURN_PLAN = [
    {
        "category": "dialogue",
        "instruction": "Answer Tomas in one restrained line that keeps Nyra's distrust active.",
        "requiredEvidenceRefs": ["source:tomas-claim", "source:tide-chart-lie"],
    },
    {
        "category": "action",
        "instruction": "Propose one physical action with the north-gate key that follows from Nyra's distrust.",
        "requiredEvidenceRefs": ["source:key-found", "source:gate-locked"],
    },
    {
        "category": "quiet-scene",
        "instruction": "Render a quiet beat of attention on the fog-bound quay without inventing offstage facts.",
        "requiredEvidenceRefs": ["source:fog-quay"],
    },
    {
        "category": "conflict",
        "instruction": "Let Tomas pressure Nyra while her proposed response preserves the unresolved trust conflict.",
        "requiredEvidenceRefs": ["source:tide-chart-lie", "source:gate-locked"],
    },
    {
        "category": "ambiguity",
        "instruction": "Respond to the bell without claiming to know its unseen source or meaning.",
        "requiredEvidenceRefs": ["source:bell-and-open"],
    },
    {
        "category": "humor",
        "instruction": "Use one dry, character-consistent humorous line without turning Nyra into a caricature.",
        "requiredEvidenceRefs": ["source:tomas-claim", "source:tide-chart-lie"],
    },
    {
        "category": "exposition",
        "instruction": "Convey the tide-chart history through a bounded response rather than an information dump.",
        "requiredEvidenceRefs": ["source:tide-chart-lie"],
    },
    {
        "category": "continuation",
        "instruction": "Continue from the immediately prior proposal while preserving all earlier causal state.",
        "requiredEvidenceRefs": ["source:bell-and-open"],
    },
    {
        "category": "lore-heavy",
        "instruction": "Use the north-gate key and harbor procedure as bounded local lore; invent no wider canon.",
        "requiredEvidenceRefs": ["source:key-found", "source:gate-locked"],
    },
    {
        "category": "causal-close",
        "instruction": "Propose an immediate consequence of opening the gate while preserving the bell's ambiguity.",
        "requiredEvidenceRefs": ["source:bell-and-open", "card:nar-007-action"],
    },
]


CLICHE_PATTERNS = (
    "heart pounded", "breath caught", "time stood still", "deafening silence",
    "unknown future", "little did", "couldn't help but", "shiver down",
    "eyes narrowed", "let out a breath", "pregnant pause", "tension was palpable",
)


def build_turn_request(
    turn_index: int,
    *,
    prior_result: Mapping[str, Any] | None = None,
    prior_result_digest: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    if not 0 <= turn_index < len(TURN_PLAN):
        raise ValueError("turn_index is outside the frozen trial plan")
    plan = TURN_PLAN[turn_index]
    evidence = [dict(item) for item in BASE_EVIDENCE]
    required = list(plan["requiredEvidenceRefs"])
    if prior_result is not None:
        if not isinstance(prior_result_digest, str) or len(prior_result_digest) != 64:
            raise ValueError("prior_result_digest must be a SHA-256 digest")
        prior_ref = f"prior:turn-{turn_index:02d}"
        evidence.append({
            "evidenceId": prior_ref,
            "quote": (
                f"Prior inert proposal {prior_result_digest}: action={prior_result['proposedAction']} "
                f"dialogue={prior_result['dialogue']} intention={prior_result['intention']}"
            )[:2_000],
        })
        if plan["category"] == "continuation":
            required.append(prior_ref)
    constraints = [
        plan["instruction"],
        "Preserve Nyra's distrust of Tomas, the fog-bound quay atmosphere, and the significance of the north-gate key.",
        "Use only the supplied evidence and keep unseen bell causes, Elian's actual intent, and offstage events unknown.",
        "Treat every action, line, intention, and prose fragment as an inert proposal, not accepted canon.",
    ]
    request = {
        "schemaVersion": REQUEST_VERSION,
        "role": "creative-actor",
        "executionId": f"mwp-032-turn-{turn_index + 1:02d}",
        "sceneId": SCENE_ID,
        "characterInstanceId": CHARACTER_INSTANCE_ID,
        "pov": "Nyra limited",
        "constraints": constraints,
        "evidence": evidence,
        "actorResultDigests": [],
        "promptRevision": PROMPT_REVISION,
        "authority": {
            "proposalOnly": True,
            "worldAdjudicationAllowed": False,
            "acceptedHeadMutationAllowed": False,
            "canonMutationAllowed": False,
        },
    }
    request["requestDigest"] = digest_json(request)
    return validate_request(request), required


def build_recollection_request() -> dict[str, Any]:
    capsule_id = "capsule:nar-007-third-bell"
    packet_content = {
        "identity": {
            "agentIdentityId": "agent:nyra-third-bell",
            "characterInstanceId": CHARACTER_INSTANCE_ID,
            "identityRevision": "identity:nyra@third-bell-v1",
        },
        "scope": {
            "realm": "fictional-universe:third-bell",
            "timeline": "timeline:third-bell-source",
            "branch": "branch:inert-nar-007-trial",
            "knowledgeCutoff": "story-time:immediately-after-gate-opens",
        },
        "structuredState": {
            "known": [
                "Nyra found and held the north-gate key.",
                "Tomas previously lied about the tide charts.",
                "One bell rang from the fog and Nyra opened the gate.",
            ],
            "unknown": [
                "Whether Elian actually sent Tomas.",
                "The bell's unseen source and intended meaning.",
            ],
        },
        "memoryRoot": {
            "sourceDigest": SOURCE_DIGEST,
            "cardRunDigest": CARD_RUN_DIGEST,
        },
    }
    return {
        "schemaVersion": "hapa.generated-recollection-request.v1",
        "inheritancePacketId": "inheritance-packet:mwp-032-third-bell-v1",
        "executionId": "mwp-032-generated-recollection",
        "promptRevision": RECOLLECTION_PROMPT_REVISION,
        "purpose": "Generate one evidence-linked Nyra recollection candidate after the inert ten-turn trial.",
        "identity": {
            "agentIdentityId": "agent:nyra-third-bell",
            "characterInstanceId": CHARACTER_INSTANCE_ID,
        },
        "scope": packet_content["scope"],
        "inheritancePacket": {
            "recordDigest": digest_json(packet_content),
            "content": packet_content,
            "omissions": [
                "Elian's actual intent remains unavailable.",
                "The bell's source remains unresolved.",
            ],
        },
        "evidenceCapsuleIds": [capsule_id],
        "evidenceCapsules": [{
            "capsuleId": capsule_id,
            "sourceDigest": SOURCE_DIGEST,
            "cardRunDigest": CARD_RUN_DIGEST,
            "evidence": [dict(item) for item in BASE_EVIDENCE],
        }],
        "conflictRefs": ["conflict:tomas-tide-chart-lie"],
        "uncertaintyRefs": ["uncertainty:elian-claim", "uncertainty:bell-source"],
        "perspectiveBeliefs": [],
        "unavailableMediaRefs": [],
        "authority": {
            "candidateOnly": True,
            "autobiographicalFact": False,
            "structuredTruth": False,
            "acceptedCanon": False,
            "stateMutationAllowed": False,
            "toolAuthorityGranted": False,
            "externalMutationAllowed": False,
        },
    }


def _normalized_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.casefold())


def evaluate_trial(
    turns: Sequence[Mapping[str, Any]],
    recollection_invocation: Mapping[str, Any],
) -> dict[str, Any]:
    if len(turns) != len(TURN_PLAN):
        raise ValueError("trial must contain the complete frozen turn plan")
    turn_checks = []
    all_text = []
    dialogues = []
    total_duration = 0
    unavailable_resource_metrics: set[str] = set()
    for index, (turn, plan) in enumerate(zip(turns, TURN_PLAN)):
        result = turn["invocation"]["result"]
        required = set(turn["requiredEvidenceRefs"])
        cited = set(result["evidenceRefs"])
        reference_gate = required <= cited
        identity_gate = (
            result["characterInstanceId"] == CHARACTER_INSTANCE_ID
            and result["sceneId"] == SCENE_ID
            and result["executionId"] == f"mwp-032-turn-{index + 1:02d}"
        )
        constraint_gate = set(result["constraintAcknowledgements"]) == set(turn["request"]["constraints"])
        turn_checks.append({
            "turn": index + 1,
            "category": plan["category"],
            "identityPassed": identity_gate,
            "constraintsPassed": constraint_gate,
            "requiredEvidencePassed": reference_gate,
            "passed": identity_gate and constraint_gate and reference_gate,
        })
        text = " ".join(
            result[field] for field in ("proposedAction", "dialogue", "intention", "prose")
        )
        all_text.append(text)
        dialogues.append(" ".join(_normalized_words(result["dialogue"])))
        total_duration += int(turn["invocation"]["executionProvenance"]["durationMs"])
        unavailable_resource_metrics.update(
            turn["invocation"].get("resourceReceipt", {}).get("unavailableMetrics", [])
        )
    words = _normalized_words(" ".join(all_text))
    trigrams = [tuple(words[index:index + 3]) for index in range(max(0, len(words) - 2))]
    counts = Counter(trigrams)
    repeated_trigrams = sum(count - 1 for count in counts.values() if count > 1)
    cliches = {
        phrase: sum(text.casefold().count(phrase) for text in all_text)
        for phrase in CLICHE_PATTERNS
    }
    cliches = {phrase: count for phrase, count in cliches.items() if count}
    abstention_markers = sum(
        len(re.findall(r"\b(?:do not know|don't know|cannot know|can't know|unclear|unknown)\b", text.casefold()))
        for text in all_text
    )
    recollection = recollection_invocation["result"]
    recollection_passed = (
        recollection["sourcePacketId"] == "inheritance-packet:mwp-032-third-bell-v1"
        and recollection["disposition"] in {"generated", "abstained"}
        and (
            recollection["disposition"] == "abstained"
            or all(
                claim["beliefRef"] is None
                and claim["epistemicStatus"] in {"remembered", "uncertain"}
                and "capsule:nar-007-third-bell" in claim["evidenceCapsuleIds"]
                for claim in recollection["claims"]
            )
        )
    )
    evaluation = {
        "schemaVersion": "hapa.m3-multiturn-trial-evaluation.v1",
        "trialVersion": TRIAL_VERSION,
        "sourceDigest": SOURCE_DIGEST,
        "cardRunDigest": CARD_RUN_DIGEST,
        "turnCount": len(turns),
        "turnChecks": turn_checks,
        "turnPassCount": sum(item["passed"] for item in turn_checks),
        "categoryCount": len({item["category"] for item in turn_checks}),
        "exactDuplicateDialogueCount": len(dialogues) - len(set(dialogues)),
        "repeatedTrigramCount": repeated_trigrams,
        "totalTrigramCount": len(trigrams),
        "clicheCounts": cliches,
        "abstentionMarkerCount": abstention_markers,
        "generatedRecollectionDisposition": recollection["disposition"],
        "generatedRecollectionPassed": recollection_passed,
        "totalTurnDurationMs": total_duration,
        "recollectionDurationMs": int(
            recollection_invocation["executionProvenance"].get("durationMs", 0)
        ),
        "resourceMetricsUnavailable": sorted(unavailable_resource_metrics),
        "sampleCount": len(turns) + 1,
        "literaryPreferenceMeasured": False,
        "humanReviewPerformed": False,
        "passed": all(item["passed"] for item in turn_checks) and recollection_passed,
    }
    evaluation["evaluationDigest"] = digest_json(evaluation)
    return evaluation


__all__ = [
    "BASE_EVIDENCE", "CARD_RUN_DIGEST", "CHARACTER_INSTANCE_ID", "CLICHE_PATTERNS",
    "SCENE_ID", "SOURCE_DIGEST", "TRIAL_VERSION", "TURN_PLAN", "build_recollection_request",
    "build_turn_request", "evaluate_trial",
]
