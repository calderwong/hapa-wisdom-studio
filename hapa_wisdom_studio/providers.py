from __future__ import annotations

import hashlib
import json
import logging
import os
import socket
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping


LOGGER = logging.getLogger(__name__)

from .card_answers import (
    CARD_ANSWER_CAPABILITY,
    CARD_ANSWER_ENGINE_ID,
    CARD_ANSWER_ENGINE_VERSION,
    CARD_ANSWER_INVOCATION_VERSION,
    CARD_ANSWER_PROVIDER_RESULT_VERSION,
    CARD_ANSWER_REQUEST_VERSION,
    CardAnswerError,
    card_answer_model_prompt,
    card_answer_model_result_schema,
    card_answer_prompt_template,
    card_answer_tool_policy,
    normalize_card_answer_model_result,
    quarantine_invalid_card_answer_evidence,
    validate_card_answer_invocation,
    validate_card_answer_provider_result,
    validate_card_answer_request,
)
from .cards import digest_text
from .db import new_id, utc_now
from .provider_contract import (
    CONTRACT_VERSION,
    RESPONSE_SCHEMA_VERSION,
    ProviderContractError,
    build_provider_request,
    validate_provider_request,
    validate_provider_response,
)
from .memory_role_contract import (
    MemoryRoleContractError,
    digest_json as memory_role_digest_json,
    model_prompt as memory_role_model_prompt,
    result_schema as memory_role_result_schema,
    validate_result as validate_memory_role_result,
)
from .identity_knowledge_gate import (
    IdentityKnowledgeGateError,
    digest_json as identity_gate_digest_json,
    model_prompt as identity_gate_model_prompt,
    result_schema as identity_gate_result_schema,
    validate_request as validate_identity_gate_request,
    validate_result as validate_identity_gate_result,
)
from .recollection_contract import (
    RecollectionContractError,
    digest_json as recollection_digest_json,
    model_prompt as recollection_model_prompt,
    result_schema as recollection_result_schema,
    validate_result as validate_recollection_result,
)
from .scene_role_canary import (
    SceneRoleCanaryError,
    digest_json as scene_role_digest_json,
    model_prompt as scene_role_model_prompt,
    result_schema as scene_role_result_schema,
    validate_request as validate_scene_role_request,
    validate_result as validate_scene_role_result,
)
from .scene_orchestration import (
    SceneOrchestrationError,
    actor_model_prompt as scene_actor_model_prompt,
    actor_result_schema as scene_actor_result_schema,
    digest_json as scene_orchestration_digest_json,
    validate_actor_packet as validate_scene_actor_packet,
    validate_actor_result as validate_scene_actor_result,
)
from .scene_narration import (
    SceneNarrationError,
    digest_json as scene_narration_digest_json,
    model_prompt as scene_narration_model_prompt,
    result_schema as scene_narration_result_schema,
    validate_narrator_request as validate_scene_narrator_request,
    validate_result as validate_scene_narrator_result,
)
from .creative_ablation import (
    CreativeAblationError,
    digest_json as creative_ablation_digest_json,
    model_prompt as creative_ablation_model_prompt,
    result_schema as creative_ablation_result_schema,
    validate_request as validate_creative_ablation_request,
    validate_result as validate_creative_ablation_result,
)
from .readiness import ALL_MODES, build_readiness
from .semantic_distiller import (
    DISTILLATION_REQUEST_VERSION,
    DISTILLATION_PROVIDER_RESULT_VERSION,
    DISTILLER_ID,
    DISTILLER_VERSION,
    SemanticDistillationError,
    build_distillation_request,
    distillation_model_prompt,
    distillation_model_result_schema,
    seal_distillation_candidates,
    validate_distillation_request,
    validate_provider_distillation_result,
)
from .semantic_router_contract import (
    ROUTER_PROMPT_VERSION,
    ROUTER_PROVIDER_RESPONSE_VERSION,
    SemanticRouterContractError,
    build_router_request,
    normalize_router_model_result,
    router_model_prompt,
    router_model_result_schema,
    synthetic_router_model_result,
    validate_router_provider_response,
    validate_router_request,
)
PROVIDER_REGISTRY_VERSION = "hapa.provider-registry.v1"
PROBE_VERSION = "hapa.provider-probe.v1"
INVOCATION_VERSION = "hapa.provider-invocation.v1"
ROUTER_INVOCATION_VERSION = "hapa.semantic-card-router-invocation.v1"
DISTILLATION_INVOCATION_VERSION = "hapa.semantic-distillation-provider-invocation.v1"
CARD_ANSWER_CANARY_VERSION = "hapa.card-answer-canary.v1"
STORYBOARD_CANARY_VERSION = "hapa.card-guided-storyboard-canary.v1"
WRITER_GENERATION_CANARY_VERSION = "hapa.bounded-writer-generation-canary.v1"
WRITER_GENERATION_REQUEST_VERSION = "hapa.writer-generation-request.v1"
WRITER_GENERATION_PROVIDER_RESULT_VERSION = "hapa.writer-generation-provider-result.v1"
WRITER_GENERATION_INVOCATION_VERSION = "hapa.writer-generation-provider-invocation.v1"
WRITER_GENERATOR_ID = "hapa-bounded-writer-generator"
WRITER_GENERATOR_VERSION = "1.0.0"
WRITER_GENERATION_CAPABILITY = {
    "id": "wisdom.writer.generate-bounded-variants",
    "version": WRITER_GENERATOR_VERSION,
}
WRITER_GENERATION_AUTHORITY = {
    "outputDisposition": "inert-peer-branch-variants",
    "proposalOnly": True,
    "mergeAllowed": False,
    "applyAllowed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanDecisionRequired": True,
    "independentEvaluationRequired": True,
    "avatarParticipation": "not-invoked",
}
STORYBOARD_REQUEST_VERSION = "hapa.card-guided-storyboard-request.v1"
STORYBOARD_PROVIDER_RESULT_VERSION = "hapa.card-guided-storyboard-provider-result.v1"
STORYBOARD_INVOCATION_VERSION = "hapa.card-guided-storyboard-invocation.v1"
STORYBOARD_GENERATOR_ID = "hapa-card-guided-storyboard-generator"
STORYBOARD_GENERATOR_VERSION = "1.0.1"
STORYBOARD_VALUE_FIELDS = (
    "logline", "dramaticQuestion", "thematicThroughline", "sequenceStrategy", "endingPromise", "notes",
)
SCENE_VALUE_FIELDS = ("goal", "pressure", "conflict", "decision", "stateChange", "residue", "readerYield")
BEAT_VALUE_FIELDS = (
    "goal", "pressure", "conflict", "purpose", "characterIntent", "action", "obstacle", "turn",
    "decision", "stateChange", "residue", "readerYield",
)
CORE_BEAT_FIELDS = ("goal", "pressure", "conflict", "decision", "stateChange", "residue", "readerYield")
MAX_PROPOSALS = 3
MAX_SCENES_PER_PROPOSAL = 24
MAX_BEATS_PER_PROPOSAL = 96
ADAPTER_VERSION = "1.8.0"
DISTILLATION_PROMPT_ID = "wisdom-semantic-distillation"
DISTILLATION_PROMPT_VERSION = "1.0.1"
DISTILLATION_PROMPT_DIGEST = digest_text(
    "Hapa Wisdom Studio evidence-constrained semantic distillation prompt template v1.0.1 "
    "with exact contiguous quote preflight"
)
DISTILLATION_CANARY_VERSION = "hapa.semantic-distillation-canary.v1"
CARD_VERIFIED_CAPABILITIES = [
    "card-protocol-structured-result",
    "semantic-card-router-v2",
]
DISTILLATION_VERIFIED_CAPABILITY = "semantic-distillation-v1"
# These capabilities intentionally remain outside the legacy
# ``verifiedCapabilities`` list. Each has a stricter, independent verification
# artifact below; adding either to the legacy aggregate would make older Card
# or distillation consumers accidentally treat it as transitively verified.
CARD_ANSWER_VERIFIED_CAPABILITY = "card-answer-coverage-v1"
STORYBOARD_VERIFIED_CAPABILITY = "card-guided-storyboard-v1"
WRITER_GENERATION_VERIFIED_CAPABILITY = "bounded-writer-generation-v1"
ALL_VERIFIED_CAPABILITIES = [
    *CARD_VERIFIED_CAPABILITIES,
    DISTILLATION_VERIFIED_CAPABILITY,
]
DEFAULT_TIMEOUT_SECONDS = 120.0
DEFAULT_CARD_ANSWER_TIMEOUT_SECONDS = 300.0
DEFAULT_STORYBOARD_TIMEOUT_SECONDS = 240.0
MAX_STORYBOARD_TIMEOUT_SECONDS = 420.0
MAX_RESPONSE_BYTES = 2 * 1024 * 1024
# A verified local artifact must remain usable for one atomic all-160-Card run.
# Every invocation still rechecks provider/model versions, adapter continuity,
# prompt/tool-policy digests, and the sealed request, so the longer window does
# not permit artifact drift to pass silently.
PROBE_TTL_SECONDS = 2 * 60 * 60


class ProviderRuntimeError(ValueError):
    """A credential-free, stable provider-runtime failure."""

    def __init__(self, code: str, message: str, *, status: int = 502, retryable: bool = False):
        self.code = code
        self.status = status
        self.retryable = retryable
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "retryable": self.retryable,
        }


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


def default_provider_config_path() -> Path:
    configured = os.environ.get("HAPA_WISDOM_STUDIO_PROVIDER_CONFIG")
    return Path(configured).expanduser() if configured else Path.home() / ".hapa-wisdom-studio" / "providers.json"


def _iso_after(seconds: int) -> str:
    return (datetime.now(timezone.utc) + timedelta(seconds=seconds)).isoformat().replace("+00:00", "Z")


def _digest_json(value: Any) -> str:
    body = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def semantic_distillation_prompt_template() -> dict[str, str]:
    """Return the exact versioned prompt-template identity used by adapters."""

    return {
        "id": DISTILLATION_PROMPT_ID,
        "version": DISTILLATION_PROMPT_VERSION,
        "digest": DISTILLATION_PROMPT_DIGEST,
    }


def semantic_distillation_canary_contract() -> dict[str, Any]:
    """Return the exact contract identity independently verified for distillation."""

    return {
        "schemaVersion": DISTILLATION_CANARY_VERSION,
        "requestSchemaVersion": DISTILLATION_REQUEST_VERSION,
        "providerResultSchemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
        "distiller": {"id": DISTILLER_ID, "version": DISTILLER_VERSION},
        "promptTemplate": semantic_distillation_prompt_template(),
        "requiredOutcome": {
            "minimumCandidates": 1,
            "semanticKind": "causal",
            "status": "supported",
            "exactUniqueEvidence": True,
            "trustedSealReplay": True,
        },
    }


def build_distillation_canary_request(
    provider_id: str,
    *,
    provider_version: str,
    adapter_id: str,
    model_id: str,
    model_version: str,
    requested_at: str | None = None,
) -> dict[str, Any]:
    """Build the bounded semantic fixture used only for capability verification."""

    source = "Because Mara turned the brass key, the beacon ignited."
    source_digest = digest_text(source)
    unit = {
        "projectId": "project-provider-distillation-canary",
        "manuscriptVersionId": "manuscript-provider-distillation-canary-v1",
        "manuscriptDigest": source_digest,
        "hierarchyManifestId": "hierarchy-provider-distillation-canary-v1",
        "hierarchyProjectionDigest": _digest_json({
            "unitId": "provider-distillation-canary-unit",
            "sourceDigest": source_digest,
        }),
        "unitId": "provider-distillation-canary-unit",
        "unitType": "scene",
        "startOffset": 0,
        "endOffset": len(source),
        "unitDigest": source_digest,
        "sourceChunkIds": ["chunk-provider-distillation-canary-v1"],
    }
    provenance = {
        "invocationId": f"semantic-distillation-canary-{provider_id}",
        "providerId": provider_id,
        "providerVersion": provider_version,
        "adapterId": adapter_id,
        "adapterVersion": ADAPTER_VERSION,
        "modelId": model_id,
        "modelVersion": model_version,
        "promptTemplate": semantic_distillation_prompt_template(),
        "requestedAt": requested_at or "2026-07-13T00:00:00Z",
    }
    return build_distillation_request(unit, source, provenance)


def _synthetic_distillation_canary_result(request: Mapping[str, Any]) -> dict[str, Any]:
    """Return a valid fixture result for the explicitly test-only adapter."""

    quote = "Because Mara turned the brass key, the beacon ignited."
    return {
        "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
        "requestId": request["requestId"],
        "candidates": [{
            "candidateKey": "causal:brass-key-ignites-beacon",
            "semanticKind": "causal",
            "statement": "Mara turning the brass key caused the beacon to ignite.",
            "status": "supported",
            "confidence": 1.0,
            "subject": {"kind": "event", "label": "Mara turns the brass key"},
            "predicate": "causes",
            "object": {"kind": "event", "label": "the beacon ignites"},
            "scopeQuote": quote,
            "evidenceQuotes": [quote],
            "counterevidenceQuotes": [],
            "evidenceGap": None,
            "alternatives": [],
        }],
    }


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _distillation_verification_material(probe: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "providerId": probe.get("providerId"),
        "providerVersion": probe.get("providerVersion"),
        "modelId": probe.get("modelId"),
        "modelVersion": probe.get("modelVersion"),
        "adapter": probe.get("adapter"),
        "distillationCanaryContract": probe.get("distillationCanaryContract"),
        "distillationCanaryRequestDigest": probe.get("distillationCanaryRequestDigest"),
        "distillationCanaryPromptDigest": probe.get("distillationCanaryPromptDigest"),
        "distillationCanaryResponseDigest": probe.get("distillationCanaryResponseDigest"),
        "distillationCanarySealedBatchDigest": probe.get("distillationCanarySealedBatchDigest"),
    }


def _distillation_verification_digest(probe: Mapping[str, Any]) -> str:
    return _digest_json(_distillation_verification_material(probe))


def _storyboard_prompt_template() -> dict[str, str]:
    # Local import prevents providers -> storyboard_generator -> card_protocol
    # -> providers from becoming an application-startup cycle.
    from .storyboard_generator import storyboard_prompt_template

    return storyboard_prompt_template()


# Writer generation owns branch/duty custody and therefore imports the Card
# protocol transitively. Keep provider discovery on the dependency leaf: these
# contract-only functions load the writer module only after application startup.
def writer_generation_prompt_template() -> dict[str, str]:
    from .writer_generation import writer_generation_prompt_template as implementation

    return implementation()


def writer_generation_model_result_schema(
    request: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    from .writer_generation import writer_generation_model_result_schema as implementation

    return implementation(request)


def writer_generation_model_prompt(request: Mapping[str, Any]) -> str:
    from .writer_generation import writer_generation_model_prompt as implementation

    return implementation(request)


def validate_writer_generation_request(value: Mapping[str, Any]) -> dict[str, Any]:
    from .writer_generation import validate_writer_generation_request as implementation

    return implementation(value)


def validate_writer_generation_provider_result(
    value: Mapping[str, Any], request: Mapping[str, Any]
) -> dict[str, Any]:
    from .writer_generation import validate_writer_generation_provider_result as implementation

    return implementation(value, request)


def validate_writer_generation_invocation(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    allow_test: bool = False,
    require_current: bool = True,
) -> dict[str, Any]:
    from .writer_generation import validate_writer_generation_invocation as implementation

    return implementation(value, request, allow_test=allow_test, require_current=require_current)


def card_answer_canary_contract() -> dict[str, Any]:
    return {
        "schemaVersion": CARD_ANSWER_CANARY_VERSION,
        "requestSchemaVersion": CARD_ANSWER_REQUEST_VERSION,
        "providerResultSchemaVersion": CARD_ANSWER_PROVIDER_RESULT_VERSION,
        "engine": {"id": CARD_ANSWER_ENGINE_ID, "version": CARD_ANSWER_ENGINE_VERSION},
        "capability": dict(CARD_ANSWER_CAPABILITY),
        "promptTemplate": card_answer_prompt_template(),
        "toolPolicy": card_answer_tool_policy(),
        "requiredOutcome": {
            "coveredCards": 4,
            "statuses": ["supported", "conflicting", "insufficient-evidence", "not-applicable"],
            "exactUniqueEvidence": True,
            "completeCurrentRevisionCoverage": True,
            "noTools": True,
        },
    }


def storyboard_canary_contract() -> dict[str, Any]:
    return {
        "schemaVersion": STORYBOARD_CANARY_VERSION,
        "requestSchemaVersion": STORYBOARD_REQUEST_VERSION,
        "providerResultSchemaVersion": STORYBOARD_PROVIDER_RESULT_VERSION,
        "generator": {"id": STORYBOARD_GENERATOR_ID, "version": STORYBOARD_GENERATOR_VERSION},
        "capability": {"id": "wisdom.storyboard.generate", "version": STORYBOARD_GENERATOR_VERSION},
        "promptTemplate": _storyboard_prompt_template(),
        "requiredOutcome": {
            "minimumProposals": 1,
            "minimumBeats": 2,
            "groundedCoreBeatFields": list(CORE_BEAT_FIELDS),
            "causalGraph": True,
            "exactUniqueEvidence": True,
            "semanticCandidateProvenance": True,
            "cardProtocolProvenance": True,
            "alternativesRemainSeparate": True,
        },
    }


def writer_generation_canary_contract() -> dict[str, Any]:
    return {
        "schemaVersion": WRITER_GENERATION_CANARY_VERSION,
        "requestSchemaVersion": WRITER_GENERATION_REQUEST_VERSION,
        "providerResultSchemaVersion": WRITER_GENERATION_PROVIDER_RESULT_VERSION,
        "generator": {"id": WRITER_GENERATOR_ID, "version": WRITER_GENERATOR_VERSION},
        "capability": dict(WRITER_GENERATION_CAPABILITY),
        "promptTemplate": writer_generation_prompt_template(),
        "requiredOutcome": {
            "exactEditableSpanCoverage": True,
            "outsideSpanUnchanged": True,
            "protectedInvariantAnchorPreserved": True,
            "intentionalAmbiguityAnchorPreserved": True,
            "distinctPeerVariants": True,
            "proposalOnly": True,
            "avatarParticipation": "not-invoked",
        },
    }


def build_writer_generation_canary_request(
    provider_id: str,
    *,
    provider_version: str,
    adapter_id: str,
    model_id: str,
    model_version: str,
    requested_at: str,
) -> dict[str, Any]:
    source = "Mara keeps the red scarf. At the gate, Mara waits. Mara does not answer."
    insertion = source.index(".", source.index("Mara waits"))
    invariant = "Mara keeps the red scarf."
    ambiguity = "Mara does not answer."
    request: dict[str, Any] = {
        "schemaVersion": WRITER_GENERATION_REQUEST_VERSION,
        "generator": {"id": WRITER_GENERATOR_ID, "version": WRITER_GENERATOR_VERSION},
        "requestId": f"writer-generation-canary-{provider_id}",
        "requestDigest": "",
        "generationId": f"writer-generation-canary-run-{provider_id}",
        "project": {
            "projectId": "project-provider-writer-canary",
            "manuscriptVersionId": "manuscript-provider-writer-canary-v1",
            "manuscriptDigest": digest_text(source),
            "snapshotReferenceId": "snapshot-provider-writer-canary-v1",
        },
        "transaction": {
            "transactionId": "transaction-provider-writer-canary-v1",
            "transactionDigest": digest_text("transaction-provider-writer-canary-v1"),
            "acceptedProposalId": "proposal-provider-writer-canary-v1",
            "decisionActor": "human:provider-canary",
            "decisionRationaleDigest": digest_text("Canary acceptance for capability verification only."),
            "decidedAt": requested_at,
            "dutyChainId": "duty-chain-provider-writer-canary-v1",
            "dutyChainDigest": digest_text("duty-chain-provider-writer-canary-v1"),
            "boundedAction": "Add a bounded pressure cue without changing Mara's scarf or resolving her silence.",
            "rootCauseHypothesis": "The wait lacks a concrete pressure cue.",
            "allowedOperations": ["propose", "branch", "annotate", "modular-patch"],
            "selectedCards": [{
                "cardId": "CAN-WRITER-001",
                "cardRevisionId": "can-writer-001-revision-v1",
                "role": "primary",
            }],
        },
        "patchPreview": {
            "proposalId": "patch-preview-provider-writer-canary-v1",
            "revisionId": "patch-preview-provider-writer-canary-r1",
            "revisionRecordDigest": digest_text("patch-preview-provider-writer-canary-r1"),
            "sourceDiffId": "diff-provider-writer-canary-v1",
            "sourceDiffRecordDigest": digest_text("diff-provider-writer-canary-v1"),
            "sourceTargetDigest": digest_text(source[:insertion] + " until dawn" + source[insertion:]),
        },
        "cardGuidance": [{
            "cardId": "CAN-WRITER-001",
            "cardRevisionId": "can-writer-001-revision-v1",
            "role": "primary",
            "protocolRunId": "protocol-provider-writer-canary-v1",
            "recordDigest": digest_text("protocol-provider-writer-canary-v1"),
            "diagnosis": "The wait has no explicit pressure cue.",
            "oneBoundedAction": "Add one concrete pressure cue at the wait.",
            "successTest": "The cue changes only the exact approved insertion slot.",
            "evidence": [{"quote": "Mara waits.", "quoteDigest": digest_text("Mara waits.")}],
            "counterevidence": [],
            "regressionRisks": ["Do not alter the red scarf", "Do not resolve why Mara stays silent"],
            "truthStatus": "provider-canary-fixture",
            "participantType": "deterministic-fixture",
            "providerId": None,
            "modelId": None,
            "avatarParticipation": "not-invoked",
        }],
        "allowedSpans": [{
            "spanOrdinal": 1,
            "operationId": "operation-provider-writer-canary-v1",
            "sourceSpanId": "span-provider-writer-canary-v1",
            "sourceOperation": "insert",
            "baseStartOffset": insertion,
            "baseEndOffset": insertion,
            "baseText": "",
            "baseTextDigest": digest_text(""),
            "referenceText": " until dawn",
            "referenceTextDigest": digest_text(" until dawn"),
            "scopeIds": ["scope-provider-writer-canary-v1"],
            "boundaryContext": {"before": source[:insertion], "after": source[insertion:]},
        }],
        "constraints": {
            "variantCount": 2,
            "intent": "Create two distinct bounded pressure cues.",
            "invariants": [{
                "guardOrdinal": 1,
                "guardId": "invariant-provider-writer-canary-v1",
                "description": "Mara keeps the red scarf.",
                "anchors": [{
                    "startOffset": source.index(invariant),
                    "endOffset": source.index(invariant) + len(invariant),
                    "exactText": invariant,
                    "textDigest": digest_text(invariant),
                }],
            }],
            "intentionalAmbiguities": [{
                "guardOrdinal": 1,
                "guardId": "ambiguity-provider-writer-canary-v1",
                "description": "Why Mara does not answer remains unresolved.",
                "anchors": [{
                    "startOffset": source.index(ambiguity),
                    "endOffset": source.index(ambiguity) + len(ambiguity),
                    "exactText": ambiguity,
                    "textDigest": digest_text(ambiguity),
                }],
            }],
        },
        "execution": {
            "invocationId": f"writer-generation-canary-invocation-{provider_id}",
            "providerId": provider_id,
            "providerVersion": provider_version,
            "adapterId": adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": model_version,
            "promptTemplate": writer_generation_prompt_template(),
            "requestedAt": requested_at,
        },
        "authority": json.loads(json.dumps(WRITER_GENERATION_AUTHORITY)),
    }
    request["requestDigest"] = _digest_json({key: value for key, value in request.items() if key != "requestDigest"})
    return validate_writer_generation_request(request)


def _synthetic_writer_generation_result(request: Mapping[str, Any]) -> dict[str, Any]:
    variants = []
    replacements = [" beneath a narrowing dawn", " while the warning bell counts down"]
    for index in range(request["constraints"]["variantCount"]):
        variants.append({
            "variantKey": f"canary-alternative-{index + 1}",
            "title": f"Canary bounded alternative {index + 1}",
            "summary": "Adds pressure only at the exact approved insertion slot.",
            "spanEdits": [{
                "spanOrdinal": span["spanOrdinal"],
                "replacementText": replacements[index],
                "rationale": "Use one concrete cue while preserving supplied guard anchors.",
            } for span in request["allowedSpans"]],
            "invariantAssessments": [{
                "guardOrdinal": guard["guardOrdinal"],
                "status": "claimed-preserved",
                "evidenceQuote": guard["anchors"][0]["exactText"],
            } for guard in request["constraints"]["invariants"]],
            "ambiguityAssessments": [{
                "guardOrdinal": guard["guardOrdinal"],
                "status": "claimed-preserved",
                "evidenceQuote": guard["anchors"][0]["exactText"],
            } for guard in request["constraints"]["intentionalAmbiguities"]],
        })
    return {
        "schemaVersion": WRITER_GENERATION_PROVIDER_RESULT_VERSION,
        "requestId": request["requestId"],
        "variants": variants,
    }


def _writer_generation_canary_outcome(
    value: Mapping[str, Any], request: Mapping[str, Any]
) -> tuple[dict[str, Any], str]:
    checked = validate_writer_generation_provider_result(value, request)
    span = request["allowedSpans"][0]
    source = span["boundaryContext"]["before"] + span["baseText"] + span["boundaryContext"]["after"]
    candidate_digests: set[str] = set()
    seal_items = []
    for variant in checked["variants"]:
        edit = variant["spanEdits"][0]
        if edit["replacementText"] == span["baseText"]:
            raise ProviderRuntimeError(
                "writer_generation_canary_outcome_invalid", "Writer canary produced no real bounded change."
            )
        candidate = source[:span["baseStartOffset"]] + edit["replacementText"] + source[span["baseEndOffset"]:]
        candidate_digest = digest_text(candidate)
        if candidate_digest in candidate_digests:
            raise ProviderRuntimeError(
                "writer_generation_canary_outcome_invalid", "Writer canary alternatives were not distinct."
            )
        candidate_digests.add(candidate_digest)
        for guards, assessments in (
            (request["constraints"]["invariants"], variant["invariantAssessments"]),
            (request["constraints"]["intentionalAmbiguities"], variant["ambiguityAssessments"]),
        ):
            for guard, assessment in zip(guards, assessments):
                anchors = {item["exactText"] for item in guard["anchors"]}
                if assessment["evidenceQuote"] not in anchors or assessment["evidenceQuote"] not in candidate:
                    raise ProviderRuntimeError(
                        "writer_generation_canary_outcome_invalid",
                        "Writer canary did not preserve and cite an exact supplied guard anchor.",
                    )
        if not candidate.startswith(span["boundaryContext"]["before"]) or not candidate.endswith(span["boundaryContext"]["after"]):
            raise ProviderRuntimeError(
                "writer_generation_canary_outcome_invalid", "Writer canary escaped the exact editable span."
            )
        seal_items.append({
            "variantKey": variant["variantKey"],
            "candidateDigest": candidate_digest,
            "replacementDigest": digest_text(edit["replacementText"]),
        })
    return checked, _digest_json({"requestDigest": request["requestDigest"], "variants": seal_items})


def _writer_generation_verification_material(probe: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "providerId": probe.get("providerId"),
        "providerVersion": probe.get("providerVersion"),
        "modelId": probe.get("modelId"),
        "modelVersion": probe.get("modelVersion"),
        "adapter": probe.get("adapter"),
        "writerGenerationCanaryContract": probe.get("writerGenerationCanaryContract"),
        "writerGenerationCanaryRequestDigest": probe.get("writerGenerationCanaryRequestDigest"),
        "writerGenerationCanaryPromptDigest": probe.get("writerGenerationCanaryPromptDigest"),
        "writerGenerationCanaryResponseDigest": probe.get("writerGenerationCanaryResponseDigest"),
        "writerGenerationCanarySealedDigest": probe.get("writerGenerationCanarySealedDigest"),
    }


def _writer_generation_verification_digest(probe: Mapping[str, Any]) -> str:
    return _digest_json(_writer_generation_verification_material(probe))


def _card_answer_request_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {
        key: json.loads(json.dumps(value, ensure_ascii=False))
        for key, value in request.items()
        if key not in {"requestId", "requestDigest"}
    }


def build_card_answer_canary_request(
    provider_id: str,
    *,
    provider_version: str,
    adapter_id: str,
    model_id: str,
    model_version: str,
    requested_at: str,
    expires_at: str,
) -> dict[str, Any]:
    """Build a four-outcome Card-answer fixture independent of Card routing."""

    source = (
        "Mara opens the brass gate. "
        "Mara wants to leave. "
        "Mara chooses to remain. "
        "No one mentions weather."
    )
    unit = {
        "unitId": "provider-card-answer-canary-unit",
        "unitType": "scene",
        "title": "Provider Card-answer canary",
        "startOffset": 0,
        "endOffset": len(source),
        "unitDigest": digest_text(source),
        "sourceChunkIds": ["chunk-provider-card-answer-canary-v1"],
        "text": source,
    }
    hierarchy_manifest_id = "hierarchy-provider-card-answer-canary-v1"
    hierarchy_projection_digest = digest_text("hierarchy-provider-card-answer-canary-projection-v1")
    scope_digest = _digest_json({
        "hierarchyManifestId": hierarchy_manifest_id,
        "hierarchyProjectionDigest": hierarchy_projection_digest,
        "units": [{
            key: unit[key]
            for key in ("unitId", "unitType", "startOffset", "endOffset", "unitDigest", "sourceChunkIds")
        }],
    })

    def card(card_id: str, name: str, claim: str, activation: str, evidence: str) -> dict[str, Any]:
        return {
            "cardId": card_id,
            "cardRevisionId": f"{card_id.lower()}-revision-v1",
            "cardRevisionNumber": 1,
            "name": name,
            "deck": "Provider verification",
            "subdeck": "Card-answer contract",
            "claim": claim,
            "activationWhen": activation,
            "evaluationProtocol": "Classify only from exact evidence in the bounded source unit.",
            "evidenceToExtract": [evidence],
            "scoreAnchors": {
                "0": "The requested effect is absent.",
                "2": "The requested effect has bounded evidence or tension.",
                "4": "The requested effect is strongly integrated across the bounded source.",
            },
            "compareAgainst": "Only the supplied canary unit.",
            "advicePattern": "Return a source-grounded status and one honest alternative.",
            "successTest": "Every claimed quote occurs exactly once in the supplied unit.",
            "guardrails": ["Do not invent evidence", "Do not mutate canon"],
        }

    cards = [
        card("CAN-ANS-001", "Gate action", "Mara opens a brass gate.", "A gate action is present.", "The explicit gate action."),
        card("CAN-ANS-002", "Conflicting intent", "Mara's departure intent remains consistent.", "Intent and choice diverge.", "Evidence for leaving and remaining."),
        card("CAN-ANS-003", "Gate origin", "The source explains why the gate was built.", "A historical explanation is requested.", "The gate's origin."),
        card("CAN-ANS-004", "Poetic meter", "The passage uses a named poetic meter.", "Verse prosody is under review.", "A named meter and verse lines."),
    ]
    revisions = sorted(
        [{"cardId": item["cardId"], "cardRevisionId": item["cardRevisionId"]} for item in cards],
        key=lambda item: item["cardId"],
    )
    verification_fixture = digest_text(json.dumps(card_answer_canary_contract(), ensure_ascii=False, sort_keys=True))
    request: dict[str, Any] = {
        "schemaVersion": CARD_ANSWER_REQUEST_VERSION,
        "requestId": "pending",
        "requestDigest": "pending",
        "coverageId": f"provider-card-answer-canary-{provider_id}",
        "batchIndex": 1,
        "batchCount": 1,
        "project": {
            "projectId": "project-provider-card-answer-canary",
            "manuscriptVersionId": "manuscript-provider-card-answer-canary-v1",
            "manuscriptDigest": digest_text(source),
            "acceptedHeadDigest": digest_text(source),
        },
        "catalog": {
            "catalogDigest": digest_text("provider-card-answer-canary-catalog-v1"),
            "expectedCardCount": 160,
            "coveredCardCount": len(cards),
            "cardRevisionSetDigest": _digest_json({"cards": revisions}),
        },
        "scope": {
            "hierarchyManifestId": hierarchy_manifest_id,
            "hierarchyProjectionDigest": hierarchy_projection_digest,
            "scopeDigest": scope_digest,
            "units": [unit],
        },
        "semanticContext": {
            "disposition": "candidate-navigation-only",
            "canonStatus": "not-canon",
            "items": [],
        },
        "cards": cards,
        "executionExpectation": {
            "invocationId": f"card-answer-canary-{provider_id}",
            "provider": {"id": provider_id, "version": provider_version},
            "adapter": {"id": adapter_id, "version": ADAPTER_VERSION},
            "model": {"id": model_id, "version": model_version},
            "promptTemplate": card_answer_prompt_template(),
            "toolPolicy": card_answer_tool_policy(),
            "verification": {
                "artifactId": f"bootstrap-card-answer-canary-{provider_id}",
                "artifactDigest": verification_fixture,
                "verifiedAt": requested_at,
                "expiresAt": expires_at,
                "capability": dict(CARD_ANSWER_CAPABILITY),
                "testOnly": provider_id == "fake-test",
                "productionEligible": provider_id != "fake-test",
            },
            "requestedAt": requested_at,
        },
        "authority": {
            "outputDisposition": "provider-inference-for-semantic-ledger",
            "canonWriteAllowed": False,
            "acceptedHeadWriteAllowed": False,
            "externalMutationAllowed": False,
            "avatarParticipation": "not-invoked",
        },
    }
    material = _card_answer_request_material(request)
    request["requestId"] = f"cardanswerreq-{_digest_json(material)[:24]}"
    request["requestDigest"] = _digest_json(material)
    return validate_card_answer_request(request)


def _synthetic_card_answer_result(request: Mapping[str, Any]) -> dict[str, Any]:
    unit_id = request["scope"]["units"][0]["unitId"]
    is_canary = request.get("coverageId", "").startswith("provider-card-answer-canary-")
    answers: list[dict[str, Any]] = []
    canary = {
        "CAN-ANS-001": (
            "supported", "The bounded source explicitly shows Mara opening the brass gate.",
            [{"hierarchyUnitId": unit_id, "quote": "Mara opens the brass gate."}], [], None,
        ),
        "CAN-ANS-002": (
            "conflicting", "Mara's stated wish to leave conflicts with her choice to remain.",
            [{"hierarchyUnitId": unit_id, "quote": "Mara wants to leave."}],
            [{"hierarchyUnitId": unit_id, "quote": "Mara chooses to remain."}], None,
        ),
        "CAN-ANS-003": (
            "insufficient-evidence", "The bounded source does not establish why the gate was built.",
            [], [], "No source span supplies the gate's origin or builder.",
        ),
        "CAN-ANS-004": (
            "not-applicable", "The prose scene does not present itself as metered verse.", [], [], None,
        ),
    }
    for card in request["cards"]:
        if is_canary and card["cardId"] in canary:
            status, answer, evidence, counterevidence, gap = canary[card["cardId"]]
        else:
            status = "insufficient-evidence"
            answer = "The synthetic test adapter cannot establish this Card from the bounded fixture."
            evidence, counterevidence = [], []
            gap = "A test-only provider fixture does not supply the Card's requested evidence."
        answers.append({
            "cardId": card["cardId"],
            "cardRevisionId": card["cardRevisionId"],
            "status": status,
            "answer": answer,
            "confidence": 0.9 if is_canary else 0.25,
            "applicabilityRationale": "This classification is limited to the sealed bounded source unit.",
            "evidenceGap": gap,
            "alternatives": [{
                "statement": "A wider source scope could support a different bounded classification.",
                "confidence": 0.2,
            }],
            "evidenceQuotes": evidence,
            "counterevidenceQuotes": counterevidence,
        })
    return {
        "schemaVersion": CARD_ANSWER_PROVIDER_RESULT_VERSION,
        "requestId": request["requestId"],
        "answers": answers,
    }


def _seal_card_answer_quotes(
    result: Mapping[str, Any],
    request: Mapping[str, Any],
) -> tuple[dict[str, Any], str]:
    try:
        checked = validate_card_answer_provider_result(result, request)
    except CardAnswerError as error:
        raise ProviderRuntimeError(
            "card_answer_contract_invalid",
            "Provider output failed the closed Card-answer result contract.",
        ) from error
    units = {unit["unitId"]: unit for unit in request["scope"]["units"]}
    anchors: list[dict[str, Any]] = []
    for answer in checked["answers"]:
        for field in ("evidenceQuotes", "counterevidenceQuotes"):
            for citation in answer[field]:
                unit = units[citation["hierarchyUnitId"]]
                try:
                    start, end = _unique_quote_offsets(unit["text"], citation["quote"], f"{field}.quote")
                except ProviderRuntimeError as error:
                    raise ProviderRuntimeError(
                        "card_answer_evidence_invalid",
                        "Card-answer evidence did not survive trusted exact-source sealing.",
                    ) from error
                anchors.append({
                    "cardId": answer["cardId"],
                    "kind": field,
                    "hierarchyUnitId": unit["unitId"],
                    "unitDigest": unit["unitDigest"],
                    "quoteDigest": digest_text(citation["quote"]),
                    "startOffset": start,
                    "endOffset": end,
                })
    return checked, _digest_json({"requestId": checked["requestId"], "answers": checked["answers"], "anchors": anchors})


def _card_answer_canary_outcome(result: Mapping[str, Any], request: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    checked, sealed_digest = _seal_card_answer_quotes(result, request)
    statuses = {answer["cardId"]: answer["status"] for answer in checked["answers"]}
    expected = {
        "CAN-ANS-001": "supported",
        "CAN-ANS-002": "conflicting",
        "CAN-ANS-003": "insufficient-evidence",
        "CAN-ANS-004": "not-applicable",
    }
    if statuses != expected:
        raise ProviderRuntimeError(
            "card_answer_canary_outcome_invalid",
            "Provider did not demonstrate all four Card-answer evidence states.",
        )
    return checked, sealed_digest


def _card_answer_verification_material(probe: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "probeId": probe.get("probeId"),
        "checkedAt": probe.get("checkedAt"),
        "expiresAt": probe.get("expiresAt"),
        "providerId": probe.get("providerId"),
        "providerVersion": probe.get("providerVersion"),
        "modelId": probe.get("modelId"),
        "modelVersion": probe.get("modelVersion"),
        "adapter": probe.get("adapter"),
        "cardAnswerCanaryContract": probe.get("cardAnswerCanaryContract"),
        "cardAnswerCanaryRequestDigest": probe.get("cardAnswerCanaryRequestDigest"),
        "cardAnswerCanaryPromptDigest": probe.get("cardAnswerCanaryPromptDigest"),
        "cardAnswerCanaryResponseDigest": probe.get("cardAnswerCanaryResponseDigest"),
        "cardAnswerCanarySealedDigest": probe.get("cardAnswerCanarySealedDigest"),
    }


def _card_answer_verification_digest(probe: Mapping[str, Any]) -> str:
    return _digest_json(_card_answer_verification_material(probe))


def storyboard_model_result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    """Return the closed raw model schema; trusted code still seals citations."""

    try:
        from .storyboard_generator import StoryboardGenerationError, validate_storyboard_request

        checked = validate_storyboard_request(request)
    except StoryboardGenerationError as error:
        raise ProviderRuntimeError("storyboard_request_invalid", str(error), status=400) from error
    source_ids = [unit["unitId"] for unit in checked["sourceUnits"]]
    candidate_ids = [item["revisionId"] for item in checked["semanticCandidates"]]
    card_ids = [item["protocolRunId"] for item in checked["cardFindings"]]
    character_ids = [item["storyObjectId"] for item in checked["characters"]]
    constraints = checked["constraints"]
    stable_key = {"type": "string", "minLength": 2, "maxLength": 120, "pattern": r"^[A-Za-z0-9][A-Za-z0-9._:/-]+$"}
    story_value = {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "text", "evidenceGap"],
        "properties": {
            "status": {"enum": ["grounded-proposal", "unknown"]},
            "text": {"type": ["string", "null"]},
            "evidenceGap": {"type": ["string", "null"]},
        },
    }

    def values(fields: tuple[str, ...]) -> dict[str, Any]:
        return {
            "type": "object",
            "additionalProperties": False,
            "required": list(fields),
            "properties": {field: story_value for field in fields},
        }

    citation = {
        "type": "object",
        "additionalProperties": False,
        "required": ["unitId", "quote"],
        "properties": {
            "unitId": {"enum": source_ids},
            "quote": {"type": "string", "minLength": 1, "maxLength": 4_000},
        },
    }
    provenance = {
        "type": "object",
        "additionalProperties": False,
        "required": ["sourceCitations", "semanticCandidateRevisionIds", "cardProtocolRunIds"],
        "properties": {
            "sourceCitations": {"type": "array", "minItems": 1, "maxItems": 16, "items": citation},
            "semanticCandidateRevisionIds": {
                "type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"enum": candidate_ids},
            },
            "cardProtocolRunIds": {
                "type": "array", "minItems": 1, "uniqueItems": True,
                "items": {"enum": card_ids},
            },
        },
    }

    def involved_characters() -> dict[str, Any]:
        if character_ids:
            return {"type": "array", "uniqueItems": True, "items": {"enum": character_ids}}
        return {"type": "array", "maxItems": 0, "items": {"type": "string"}}

    def links(target_field: str) -> dict[str, Any]:
        return {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["relation", target_field, "description"],
                "properties": {
                    "relation": {"enum": ["causes", "enables", "blocks", "complicates", "reveals", "motivates", "foreshadows", "pays-off", "contrasts", "follows"]},
                    target_field: stable_key,
                    "description": {"type": "string", "minLength": 1, "maxLength": 2_000},
                },
            },
        }

    beat = {
        "type": "object",
        "additionalProperties": False,
        "required": ["beatKey", "title", "sourceUnitIds", "values", "involvedCharacterIds", "causalLinks", "provenance"],
        "properties": {
            "beatKey": stable_key,
            "title": {"type": "string", "minLength": 1, "maxLength": 500},
            "sourceUnitIds": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": source_ids}},
            "values": values(BEAT_VALUE_FIELDS),
            "involvedCharacterIds": involved_characters(),
            "causalLinks": links("targetBeatKey"),
            "provenance": provenance,
        },
    }
    scene = {
        "type": "object",
        "additionalProperties": False,
        "required": ["sceneKey", "title", "sourceUnitIds", "values", "involvedCharacterIds", "causalLinks", "provenance", "beats"],
        "properties": {
            "sceneKey": stable_key,
            "title": {"type": "string", "minLength": 1, "maxLength": 500},
            "sourceUnitIds": {"type": "array", "minItems": 1, "uniqueItems": True, "items": {"enum": source_ids}},
            "values": values(SCENE_VALUE_FIELDS),
            "involvedCharacterIds": involved_characters(),
            "causalLinks": links("targetSceneKey"),
            "provenance": provenance,
            "beats": {
                "type": "array",
                "minItems": 1,
                "maxItems": constraints["maximumBeatsPerProposal"],
                "items": beat,
            },
        },
    }
    board_properties: dict[str, Any] = {"title": {"type": "string", "minLength": 1, "maxLength": 500}}
    board_properties.update({field: story_value for field in STORYBOARD_VALUE_FIELDS})
    board = {
        "type": "object",
        "additionalProperties": False,
        "required": ["title", *STORYBOARD_VALUE_FIELDS],
        "properties": board_properties,
    }
    proposal = {
        "type": "object",
        "additionalProperties": False,
        "required": ["proposalKey", "alternativeGroupKey", "storyboard", "scenes"],
        "properties": {
            "proposalKey": stable_key,
            "alternativeGroupKey": stable_key,
            "storyboard": board,
            "scenes": {
                "type": "array",
                "minItems": 1,
                "maxItems": constraints["maximumScenesPerProposal"],
                "items": scene,
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["schemaVersion", "requestId", "proposals"],
        "properties": {
            "schemaVersion": {"const": STORYBOARD_PROVIDER_RESULT_VERSION},
            "requestId": {"const": checked["requestId"]},
            "proposals": {
                "type": "array",
                "minItems": 1,
                "maxItems": constraints["maximumProposals"],
                "items": proposal,
            },
        },
    }


def storyboard_model_prompt(request: Mapping[str, Any]) -> str:
    try:
        from .storyboard_generator import PROMPT_TEXT, StoryboardGenerationError, validate_storyboard_request

        checked = validate_storyboard_request(request)
    except StoryboardGenerationError as error:
        raise ProviderRuntimeError("storyboard_request_invalid", str(error), status=400) from error
    verification_rule = (
        "This provider-verification request requires exactly two causal Beats, and every Beat must ground distinct "
        "goal, pressure, conflict, decision, stateChange, residue, and readerYield values from the supplied source, "
        "semantic candidate, and Card finding. "
        if checked["generationKey"] == "provider-storyboard-canary"
        else ""
    )
    return (
        f"{PROMPT_TEXT}\n"
        f"{verification_rule}"
        "Every grounded value must make a specific narrative claim supported by the cited bounded inputs. "
        f"Return no more than {checked['constraints']['maximumProposals']} proposal(s), "
        f"{checked['constraints']['maximumScenesPerProposal']} Scene Card(s) per proposal, and "
        f"{checked['constraints']['maximumBeatsPerProposal']} total Beat(s) per proposal. "
        "Use {status: unknown, text: null, evidenceGap: ...} whenever support is absent. Cite exact unique "
        "source text and selected semantic/Card revision IDs. Return only JSON matching RESULT_SCHEMA.\n"
        f"REQUEST:\n{json.dumps(checked, ensure_ascii=False, sort_keys=True, separators=(',', ':'))}\n"
        f"RESULT_SCHEMA:\n{json.dumps(storyboard_model_result_schema(checked), ensure_ascii=False, sort_keys=True, separators=(',', ':'))}"
    )


def normalize_storyboard_model_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
) -> dict[str, Any]:
    """Conservatively normalize omissions and unsafe backward links.

    The adapter may only remove unsupported claims/edges or turn an omitted or
    contradictory value into an explicit unknown. It never invents source
    text, IDs, causal links, or grounded story values; the trusted Storyboard
    validator still enforces exact evidence, connectedness, and meaningful
    grounded core Beats after this pass.
    """

    try:
        from .storyboard_generator import StoryboardGenerationError, validate_storyboard_request

        validate_storyboard_request(request)
    except StoryboardGenerationError as error:
        raise ProviderRuntimeError("storyboard_request_invalid", str(error), status=400) from error
    result = json.loads(json.dumps(value, ensure_ascii=False))
    if not isinstance(result, dict):
        return result

    def normalize_values(container: Any, fields: tuple[str, ...], scope: str) -> None:
        if not isinstance(container, dict):
            return
        for field in fields:
            if field not in container:
                container[field] = {
                    "status": "unknown",
                    "text": None,
                    "evidenceGap": (
                        f"Provider output omitted {field}; the bounded evidence did not establish it for this {scope}."
                    ),
                }
            item = container.get(field)
            if not isinstance(item, dict):
                continue
            status = item.get("status")
            gap = item.get("evidenceGap")
            if status == "grounded-proposal":
                if isinstance(gap, str) and not gap.strip():
                    item["evidenceGap"] = None
                elif gap is not None:
                    item["status"] = "unknown"
                    item["text"] = None
                    if not isinstance(gap, str) or not gap.strip():
                        item["evidenceGap"] = (
                            f"Provider output contradicted its grounded status for {field}; treat it as unknown."
                        )
            elif status == "unknown":
                item["text"] = None
                if not isinstance(gap, str) or not gap.strip():
                    item["evidenceGap"] = (
                        f"Provider output did not establish {field} from the bounded evidence for this {scope}."
                    )

    def forward_links(items: list[Any], key_field: str, target_field: str) -> None:
        ordered = [item.get(key_field) for item in items if isinstance(item, dict)]
        positions = {key: index for index, key in enumerate(ordered) if isinstance(key, str)}
        for item in items:
            if not isinstance(item, dict) or not isinstance(item.get("causalLinks"), list):
                continue
            source = positions.get(item.get(key_field))
            if source is None:
                continue
            kept: list[Any] = []
            seen: set[tuple[Any, Any, Any]] = set()
            for link in item["causalLinks"]:
                if not isinstance(link, dict):
                    kept.append(link)
                    continue
                target = positions.get(link.get(target_field))
                identity = (link.get("relation"), link.get(target_field), link.get("description"))
                if target is None or target <= source or identity in seen:
                    continue
                seen.add(identity)
                kept.append(link)
            item["causalLinks"] = kept

    for proposal in result.get("proposals", []) if isinstance(result.get("proposals"), list) else []:
        if not isinstance(proposal, dict):
            continue
        normalize_values(proposal.get("storyboard"), STORYBOARD_VALUE_FIELDS, "Storyboard")
        scenes = proposal.get("scenes")
        if not isinstance(scenes, list):
            continue
        forward_links(scenes, "sceneKey", "targetSceneKey")
        beats: list[Any] = []
        for scene in scenes:
            if not isinstance(scene, dict):
                continue
            normalize_values(scene.get("values"), SCENE_VALUE_FIELDS, "Scene Card")
            if isinstance(scene.get("beats"), list):
                beats.extend(scene["beats"])
                for beat in scene["beats"]:
                    if isinstance(beat, dict):
                        normalize_values(beat.get("values"), BEAT_VALUE_FIELDS, "Beat")
        forward_links(beats, "beatKey", "targetBeatKey")
    return result


def build_storyboard_canary_request(
    provider_id: str,
    *,
    provider_version: str,
    adapter_id: str,
    model_id: str,
    model_version: str,
    requested_at: str,
) -> dict[str, Any]:
    from .storyboard_generator import validate_storyboard_request

    source = (
        "To protect Ivo, Mara's goal is to reach the old wall before the watch closes it. "
        "The captain's scrutiny pressures her, and the guarded gate blocks her way. "
        "Mara decides to offer the obsolete harbor token. "
        "The captain recognizes Ivo's seal on it, so the offer changes a covert escape into an exposed connection "
        "and leaves him evidence; the reader learns the token is a trap. "
        "The captain calls Ivo's name and blocks the gate. "
        "The closing watch and his accusation pressure Mara while the sealed gate conflicts with her goal. "
        "Mara decides to run for the old wall. "
        "Her flight changes suspicion into pursuit and leaves the captain able to alert the watch; the reader learns "
        "that protecting Ivo now endangers him."
    )
    unit_id = "provider-storyboard-canary-unit"
    project_id = "project-provider-storyboard-canary"
    manuscript_id = "manuscript-provider-storyboard-canary-v1"
    candidate_revision_id = "distcandrev-provider-storyboard-canary-v1"
    protocol_run_id = "cardrun-provider-storyboard-canary-v1"
    request: dict[str, Any] = {
        "schemaVersion": STORYBOARD_REQUEST_VERSION,
        "generator": {"id": STORYBOARD_GENERATOR_ID, "version": STORYBOARD_GENERATOR_VERSION},
        "requestId": f"storyboard-canary-{provider_id}",
        "requestDigest": "pending",
        "generationKey": "provider-storyboard-canary",
        "project": {
            "projectId": project_id,
            "manuscriptVersionId": manuscript_id,
            "manuscriptDigest": digest_text(source),
            "hierarchyManifestId": "hierarchy-provider-storyboard-canary-v1",
            "hierarchyProjectionDigest": digest_text("hierarchy-provider-storyboard-canary-projection-v1"),
        },
        "sourceUnits": [{
            "unitId": unit_id,
            "unitType": "scene",
            "title": "The token recognized",
            "startOffset": 0,
            "endOffset": len(source),
            "unitDigest": digest_text(source),
            "sourceChunkIds": ["chunk-provider-storyboard-canary-v1"],
            "text": source,
        }],
        "semanticCandidates": [{
            "revisionId": candidate_revision_id,
            "candidateId": "distcand-provider-storyboard-canary-v1",
            "semanticKind": "causal",
            "statement": "Recognition of Ivo's seal turns Mara's covert escape into an exposed connection and causes her flight.",
            "status": "supported",
            "confidence": 1.0,
            "reviewStatus": "pending",
            "canonStatus": "not-canon",
            "sourceBinding": {
                "projectId": project_id,
                "manuscriptVersionId": manuscript_id,
                "hierarchyUnitId": unit_id,
            },
            "evidence": [{
                "quote": (
                    "The captain recognizes Ivo's seal on it, so the offer changes a covert escape into an exposed "
                    "connection and leaves him evidence; the reader learns the token is a trap."
                )
            }],
            "counterevidence": [],
            "evidenceGap": None,
            "alternatives": [],
            "envelopeDigest": digest_text("provider-storyboard-canary-candidate-envelope-v1"),
        }],
        "cardFindings": [{
            "protocolRunId": protocol_run_id,
            "analysisRunId": "analysis-provider-storyboard-canary-v1",
            "cardId": "NAR-009",
            "cardRevisionId": "provider-storyboard-canary-card-v1",
            "role": "primary",
            "applicable": True,
            "diagnosis": "The recognized seal turns attempted passage into evidence, then Mara's flight converts suspicion into pursuit.",
            "action": {"kind": "storyboard-proposal", "summary": "Separate recognition from flight."},
            "preserve": ["Mara is trying to protect Ivo"],
            "successTest": {"method": "Trace causality", "criterion": "Recognition visibly causes flight."},
            "evidence": [{"quote": "Mara decides to offer the obsolete harbor token."}],
            "counterevidence": [],
            "recordDigest": digest_text("provider-storyboard-canary-card-run-v1"),
            "provider": {"id": "provider-canary-fixture"},
            "avatarParticipation": "not-invoked",
        }],
        "characters": [],
        "execution": {
            "invocationId": f"storyboard-canary-invocation-{provider_id}",
            "providerId": provider_id,
            "providerVersion": provider_version,
            "adapterId": adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": model_version,
            "promptTemplate": _storyboard_prompt_template(),
            "requestedAt": requested_at,
        },
        "constraints": {
            "maximumProposals": 1,
            "maximumScenesPerProposal": 1,
            "maximumBeatsPerProposal": 2,
            "exactSourceQuotesRequired": True,
            "explicitUnknownsRequired": True,
            "causalGraphRequired": True,
            "alternativesRemainSeparate": True,
        },
        "authority": {
            "outputDisposition": "proposed-story-artifacts",
            "canonMutation": False,
            "acceptedHeadWrite": False,
            "externalMutation": False,
            "avatarParticipation": "not-invoked",
        },
    }
    request["requestDigest"] = _digest_json({key: value for key, value in request.items() if key != "requestDigest"})
    return validate_storyboard_request(request)


def _known_story_value(text: str) -> dict[str, Any]:
    return {"status": "grounded-proposal", "text": text, "evidenceGap": None}


def _synthetic_storyboard_result(request: Mapping[str, Any]) -> dict[str, Any]:
    unit = request["sourceUnits"][0]
    unit_id = unit["unitId"]
    source = unit["text"]
    quote_one = "Mara offers the obsolete harbor token." if "Mara offers the obsolete harbor token." in source else source
    quote_two = (
        "The captain says Ivo's name, forcing Mara toward the old wall."
        if "The captain says Ivo's name, forcing Mara toward the old wall." in source
        else source
    )
    candidate_id = request["semanticCandidates"][0]["revisionId"]
    card_run_id = request["cardFindings"][0]["protocolRunId"]
    involved = [item["storyObjectId"] for item in request.get("characters", [])[:1]]

    def provenance(quote: str) -> dict[str, Any]:
        return {
            "sourceCitations": [{"unitId": unit_id, "quote": quote}],
            "semanticCandidateRevisionIds": [candidate_id],
            "cardProtocolRunIds": [card_run_id],
        }

    board_texts = {
        "logline": "A protective deception becomes a public pursuit when recognition turns passage into evidence.",
        "dramaticQuestion": "Can the protagonist escape without transferring danger to the person being protected?",
        "thematicThroughline": "Avoided truth transfers pressure to the hidden relationship.",
        "sequenceStrategy": "Recognition closes the safe route; flight converts private risk into public residue.",
        "endingPromise": "The protection strategy will eventually require an explicit moral choice.",
        "notes": "This is a proposal-only causal architecture grounded in the selected source and Card findings.",
    }
    scene_texts = {
        "goal": "Pass the gate without exposing the protected relationship.",
        "pressure": "Recognition and the closing route remove the safe option.",
        "conflict": "The object intended as access instead identifies its bearer.",
        "decision": "Abandon the gate and run toward the wall.",
        "stateChange": "A covert arrival becomes a witnessed pursuit.",
        "residue": "The observer can now connect the flight to the hidden relationship.",
        "readerYield": "The access token pays off as a recognition trap.",
    }
    beat_one_texts = {
        "goal": "Secure passage before recognition exposes the hidden relationship.",
        "pressure": "The gate window is closing while the token is being inspected.",
        "conflict": "The offered token identifies its bearer instead of granting anonymous passage.",
        "purpose": "Remove the apparently safe route through the gate.",
        "characterIntent": "Redirect scrutiny away from the person being protected.",
        "action": "Offer the obsolete token as proof of access.",
        "obstacle": "The captain remembers who used that token.",
        "turn": "Recognition names the protected relationship aloud.",
        "decision": "Refuse explanation and pivot toward escape.",
        "stateChange": "An access attempt becomes an identification event.",
        "residue": "The captain now has a specific connection to report.",
        "readerYield": "The token changes function from key to trap.",
    }
    beat_two_texts = {
        "goal": "Escape before recognition can summon wider pursuit.",
        "pressure": "The spoken name gives the captain a concrete accusation.",
        "conflict": "Every escape route makes the concealed connection more visible.",
        "purpose": "Convert recognition into a consequential state change.",
        "characterIntent": "Keep the watch from reaching the protected person.",
        "action": "Run from the gate toward the old wall.",
        "obstacle": "Flight itself corroborates the captain's suspicion.",
        "turn": "The attempted protection becomes public evidence.",
        "decision": "Commit to the exposed route rather than return to questioning.",
        "stateChange": "Private risk becomes a public pursuit.",
        "residue": "The watch now has a reason to investigate the hidden relationship.",
        "readerYield": "Avoidance visibly transfers danger instead of containing it.",
    }
    return {
        "schemaVersion": STORYBOARD_PROVIDER_RESULT_VERSION,
        "requestId": request["requestId"],
        "proposals": [{
            "proposalKey": "recognition-causes-flight",
            "alternativeGroupKey": "provider-storyboard-options",
            "storyboard": {"title": "Recognition at the Gate", **{key: _known_story_value(value) for key, value in board_texts.items()}},
            "scenes": [{
                "sceneKey": "token-recognized",
                "title": "The token becomes evidence",
                "sourceUnitIds": [unit_id],
                "values": {key: _known_story_value(value) for key, value in scene_texts.items()},
                "involvedCharacterIds": involved,
                "causalLinks": [],
                "provenance": provenance(quote_one),
                "beats": [{
                    "beatKey": "token-offered",
                    "title": "The wrong key",
                    "sourceUnitIds": [unit_id],
                    "values": {key: _known_story_value(value) for key, value in beat_one_texts.items()},
                    "involvedCharacterIds": involved,
                    "causalLinks": [{
                        "relation": "causes",
                        "targetBeatKey": "flight-exposes-connection",
                        "description": "Recognition turns the access attempt into flight and makes the hidden connection visible.",
                    }],
                    "provenance": provenance(quote_one),
                }, {
                    "beatKey": "flight-exposes-connection",
                    "title": "Protection becomes exposure",
                    "sourceUnitIds": [unit_id],
                    "values": {key: _known_story_value(value) for key, value in beat_two_texts.items()},
                    "involvedCharacterIds": involved,
                    "causalLinks": [],
                    "provenance": provenance(quote_two),
                }],
            }],
        }],
    }


def _storyboard_canary_outcome(result: Mapping[str, Any], request: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
    try:
        from .storyboard_generator import StoryboardGenerationError, validate_storyboard_provider_result

        checked = validate_storyboard_provider_result(result, request)
    except StoryboardGenerationError as error:
        raise ProviderRuntimeError(
            "storyboard_contract_invalid",
            "Provider output failed the closed Card-guided Storyboard contract.",
        ) from error
    beats = [beat for proposal in checked["proposals"] for scene in proposal["scenes"] for beat in scene["beats"]]
    if len(beats) < 2:
        raise ProviderRuntimeError("storyboard_canary_outcome_invalid", "Storyboard canary requires at least two causal Beats.")
    if not any(beat["causalLinks"] for beat in beats):
        raise ProviderRuntimeError("storyboard_canary_outcome_invalid", "Storyboard canary requires a causal Beat link.")
    for beat in beats:
        if any(beat["values"][field]["status"] != "grounded-proposal" for field in CORE_BEAT_FIELDS):
            raise ProviderRuntimeError(
                "storyboard_canary_outcome_invalid",
                "Storyboard canary must ground every core Beat field or fail verification.",
            )
        provenance = beat["provenance"]
        if not provenance["sourceAnchors"] or not provenance["semanticCandidateRevisionIds"] or not provenance["cardProtocolRunIds"]:
            raise ProviderRuntimeError(
                "storyboard_canary_outcome_invalid",
                "Storyboard canary omitted exact source, semantic, or Card provenance.",
            )
    return checked, _digest_json(checked)


def _storyboard_verification_material(probe: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "probeId": probe.get("probeId"),
        "checkedAt": probe.get("checkedAt"),
        "expiresAt": probe.get("expiresAt"),
        "providerId": probe.get("providerId"),
        "providerVersion": probe.get("providerVersion"),
        "modelId": probe.get("modelId"),
        "modelVersion": probe.get("modelVersion"),
        "adapter": probe.get("adapter"),
        "storyboardCanaryContract": probe.get("storyboardCanaryContract"),
        "storyboardCanaryRequestDigest": probe.get("storyboardCanaryRequestDigest"),
        "storyboardCanaryPromptDigest": probe.get("storyboardCanaryPromptDigest"),
        "storyboardCanaryResponseDigest": probe.get("storyboardCanaryResponseDigest"),
        "storyboardCanarySealedDigest": probe.get("storyboardCanarySealedDigest"),
    }


def _storyboard_verification_digest(probe: Mapping[str, Any]) -> str:
    return _digest_json(_storyboard_verification_material(probe))


def _safe_endpoint(value: str, *, allow_remote: bool = False) -> tuple[str, str]:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError as error:
        raise ProviderRuntimeError("invalid_provider_endpoint", "Provider endpoint is invalid.", status=400) from error
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise ProviderRuntimeError(
            "invalid_provider_endpoint",
            "Provider endpoint must be an HTTP(S) origin without credentials, query, or fragment.",
            status=400,
        )
    host = parsed.hostname.lower().strip("[]")
    loopback = host in {"localhost", "127.0.0.1", "::1"}
    if not loopback and not allow_remote:
        raise ProviderRuntimeError("remote_provider_not_allowed", "Remote provider endpoints require an operator allowlist.", status=400)
    port = parsed.port or (443 if parsed.scheme == "https" else 80)
    base = f"{parsed.scheme}://{f'[{host}]' if ':' in host else host}:{port}"
    display = f"{host}:{port}"
    return base, display


def _http_json(
    endpoint: str,
    path: str,
    *,
    method: str = "GET",
    payload: Mapping[str, Any] | None = None,
    token: str | None = None,
    timeout: float = DEFAULT_TIMEOUT_SECONDS,
    max_bytes: int = MAX_RESPONSE_BYTES,
) -> dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8") if payload is not None else None
    headers = {"Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    if token:
        headers["Authorization"] = f"Bearer {token}"
    request = urllib.request.Request(endpoint + path, data=data, method=method, headers=headers)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(request, timeout=timeout) as response:
            content_type = response.headers.get_content_type()
            if content_type != "application/json":
                raise ProviderRuntimeError("provider_content_type_invalid", "Provider did not return application/json.")
            content_length = response.headers.get("Content-Length")
            if content_length and int(content_length) > max_bytes:
                raise ProviderRuntimeError("provider_response_too_large", "Provider response exceeded the safe size limit.")
            body = response.read(max_bytes + 1)
            if len(body) > max_bytes:
                raise ProviderRuntimeError("provider_response_too_large", "Provider response exceeded the safe size limit.")
    except ProviderRuntimeError:
        raise
    except (TimeoutError, socket.timeout) as error:
        raise ProviderRuntimeError("provider_timeout", "Provider did not respond within the bounded timeout.", status=504, retryable=True) from error
    except urllib.error.HTTPError as error:
        code = "provider_redirect_rejected" if 300 <= error.code < 400 else "provider_http_error"
        raise ProviderRuntimeError(code, "Provider returned an incompatible HTTP response.", retryable=error.code >= 500) from error
    except (urllib.error.URLError, ConnectionError, OSError) as error:
        raise ProviderRuntimeError("provider_offline", "Provider could not be reached.", status=503, retryable=True) from error
    try:
        def unique_object(pairs):  # type: ignore[no-untyped-def]
            result = {}
            for key, item in pairs:
                if key in result:
                    raise ValueError("duplicate JSON key")
                result[key] = item
            return result

        value = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=unique_object,
            parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"invalid JSON constant: {value}")),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as error:
        raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed JSON.") from error
    if not isinstance(value, dict):
        raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported response shape.")
    return value


def _result_schema(request: Mapping[str, Any]) -> dict[str, Any]:
    """Return the model-facing semantic-result schema.

    Source hashes, offsets, Card anchor text, action target IDs, boundedness, and
    literal guardrail text are deliberately absent. Those are deterministic
    facts owned by the trusted adapter, not facts an inference model should be
    asked to calculate or copy.
    """
    evidence = {
        "type": "object",
        "additionalProperties": False,
        "required": ["quote"],
        "properties": {
            "quote": {"type": "string", "minLength": 1},
        },
    }
    guardrail_count = len(request["card"]["guardrails"])
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["applicable", "applicabilityRationale", "evidence", "counterevidence", "score", "confidence", "diagnosis", "alternativeExplanations", "action", "preserve", "preserveNote", "successTest", "guardrailChecks"],
        "properties": {
            "applicable": {"type": "boolean"},
            "applicabilityRationale": {"type": "string", "minLength": 1},
            "evidence": {"type": "array", "minItems": 1, "items": evidence},
            "counterevidence": {"type": "array", "items": evidence},
            "score": {
                "type": "object",
                "additionalProperties": False,
                "required": ["value", "rationale", "comparison"],
                "properties": {
                    "value": {"enum": [0, 2, 4]},
                    "rationale": {"type": "string", "minLength": 1},
                    "comparison": {"type": "string", "minLength": 1},
                },
            },
            "confidence": {"type": "number", "minimum": 0, "maximum": 1},
            "diagnosis": {"type": "string", "minLength": 1},
            "alternativeExplanations": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "action": {
                "type": "object",
                "additionalProperties": False,
                "required": ["kind", "summary"],
                "properties": {
                    "kind": {"enum": ["recommendation", "revision-proposal", "story-state-proposal", "storyboard-proposal"]},
                    "summary": {"type": "string", "minLength": 1},
                },
            },
            "preserve": {"type": "array", "items": {"type": "string", "minLength": 1}},
            "preserveNote": {"type": "string", "minLength": 1},
            "successTest": {
                "type": "object",
                "additionalProperties": False,
                "required": ["method", "criterion"],
                "properties": {
                    "method": {"type": "string", "minLength": 1},
                    "criterion": {"type": "string", "minLength": 1},
                },
            },
            "guardrailChecks": {
                "type": "array",
                "minItems": guardrail_count,
                "maxItems": guardrail_count,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["guardrailIndex", "status", "rationale"],
                    "properties": {
                        "guardrailIndex": {"type": "integer", "minimum": 0, "maximum": max(0, guardrail_count - 1)},
                        "status": {"enum": ["pass", "risk", "not-applicable"]},
                        "rationale": {"type": "string", "minLength": 1},
                    },
                },
            },
        },
    }


def _model_prompt(request: Mapping[str, Any]) -> str:
    return (
        "Return exactly one JSON object matching the supplied result schema. "
        "Copy exact, uniquely occurring source quotes from contextPacket.writing. "
        "The trusted adapter computes source offsets, hashes, Card anchor text, guardrail text, "
        "boundedness, and internal target IDs; do not output any of those mechanical fields. "
        "Use guardrailIndex to evaluate every Card guardrail exactly once and in order. "
        "Do not claim to mutate any state.\n"
        f"REQUEST:\n{json.dumps(request, ensure_ascii=False, sort_keys=True)}\n"
        f"RESULT_SCHEMA:\n{json.dumps(_result_schema(request), ensure_ascii=False, sort_keys=True)}"
    )


def _model_contract_error(message: str) -> ProviderRuntimeError:
    return ProviderRuntimeError("provider_contract_invalid", message)


def _model_exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise _model_contract_error(f"{path} must be an object.")
    missing = sorted(fields - set(value))
    unknown = sorted(set(value) - fields)
    if missing or unknown:
        raise _model_contract_error(f"{path} does not match the closed model-result contract.")
    return value


def _model_text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise _model_contract_error(f"{path} must be non-empty text.")
    return value


def _model_string_list(value: Any, path: str) -> list[str]:
    if not isinstance(value, list):
        raise _model_contract_error(f"{path} must be an array of text values.")
    return [_model_text(item, f"{path}[{index}]") for index, item in enumerate(value)]


def _unique_quote_offsets(writing: str, quote: str, path: str) -> tuple[int, int]:
    starts: list[int] = []
    offset = 0
    while True:
        found = writing.find(quote, offset)
        if found < 0:
            break
        starts.append(found)
        if len(starts) > 1:
            raise ProviderRuntimeError(
                "provider_anchor_ambiguous",
                f"{path} must identify one uniquely occurring exact source span.",
            )
        offset = found + 1
    if not starts:
        raise ProviderRuntimeError(
            "provider_anchor_not_found",
            f"{path} does not occur exactly in the requested source.",
        )
    return starts[0], starts[0] + len(quote)


def _normalize_model_result(raw: Mapping[str, Any], request: Mapping[str, Any]) -> dict[str, Any]:
    """Turn semantic model output into the strict provider response result.

    The model remains responsible for judgments and verbatim quotes. The trusted
    adapter validates those quotes against the immutable request and stamps only
    deterministic policy/provenance fields before the final provider contract is
    validated.
    """
    fields = {
        "applicable", "applicabilityRationale", "evidence", "counterevidence",
        "score", "confidence", "diagnosis", "alternativeExplanations", "action",
        "preserve", "preserveNote", "successTest", "guardrailChecks",
    }
    result = _model_exact(raw, "modelResult", fields)
    if not isinstance(result["applicable"], bool):
        raise _model_contract_error("modelResult.applicable must be boolean.")
    applicability_rationale = _model_text(result["applicabilityRationale"], "modelResult.applicabilityRationale")

    writing = str(request["contextPacket"]["writing"])
    source_digest = str(request["baseState"]["evaluationUnitDigest"])

    def normalize_evidence(value: Any, path: str, *, require_one: bool) -> list[dict[str, Any]]:
        if not isinstance(value, list) or (require_one and not value):
            raise _model_contract_error(f"{path} must contain {'at least one' if require_one else 'zero or more'} quote objects.")
        normalized = []
        for index, raw_item in enumerate(value):
            item_path = f"{path}[{index}]"
            item = _model_exact(raw_item, item_path, {"quote"})
            quote = _model_text(item["quote"], f"{item_path}.quote")
            start, end = _unique_quote_offsets(writing, quote, f"{item_path}.quote")
            normalized.append({
                "quote": quote,
                "quoteDigest": digest_text(quote),
                "startOffset": start,
                "endOffset": end,
                "sourceDigest": source_digest,
                "truthStatus": "source-text",
            })
        return normalized

    evidence = normalize_evidence(result["evidence"], "modelResult.evidence", require_one=True)
    counterevidence = normalize_evidence(result["counterevidence"], "modelResult.counterevidence", require_one=False)

    score = _model_exact(result["score"], "modelResult.score", {"value", "rationale", "comparison"})
    score_value = score["value"]
    if isinstance(score_value, bool) or score_value not in {0, 2, 4}:
        raise _model_contract_error("modelResult.score.value must be 0, 2, or 4.")
    score_rationale = _model_text(score["rationale"], "modelResult.score.rationale")
    score_comparison = _model_text(score["comparison"], "modelResult.score.comparison")

    confidence = result["confidence"]
    if isinstance(confidence, bool) or not isinstance(confidence, (int, float)) or not 0 <= confidence <= 1:
        raise _model_contract_error("modelResult.confidence must be between 0 and 1.")
    diagnosis = _model_text(result["diagnosis"], "modelResult.diagnosis")
    alternatives = _model_string_list(result["alternativeExplanations"], "modelResult.alternativeExplanations")

    action = _model_exact(result["action"], "modelResult.action", {"kind", "summary"})
    if action["kind"] not in {"recommendation", "revision-proposal", "story-state-proposal", "storyboard-proposal"}:
        raise _model_contract_error("modelResult.action.kind is unsupported.")
    action_summary = _model_text(action["summary"], "modelResult.action.summary")

    proposed_preserve = _model_string_list(result["preserve"], "modelResult.preserve")
    protected = _model_string_list(
        request["contextPacket"].get("protectedInvariants", []),
        "request.contextPacket.protectedInvariants",
    )
    preserve: list[str] = []
    for item in protected + proposed_preserve:
        if item not in preserve:
            preserve.append(item)
    preserve_note = _model_text(result["preserveNote"], "modelResult.preserveNote")

    success = _model_exact(result["successTest"], "modelResult.successTest", {"method", "criterion"})
    success_test = {
        "method": _model_text(success["method"], "modelResult.successTest.method"),
        "criterion": _model_text(success["criterion"], "modelResult.successTest.criterion"),
    }

    guardrails = request["card"]["guardrails"]
    raw_checks = result["guardrailChecks"]
    if not isinstance(raw_checks, list) or len(raw_checks) != len(guardrails):
        raise _model_contract_error("modelResult.guardrailChecks must cover every Card guardrail exactly once.")
    guardrail_checks = []
    for index, raw_check in enumerate(raw_checks):
        path = f"modelResult.guardrailChecks[{index}]"
        check = _model_exact(raw_check, path, {"guardrailIndex", "status", "rationale"})
        if isinstance(check["guardrailIndex"], bool) or check["guardrailIndex"] != index:
            raise _model_contract_error("modelResult.guardrailChecks must use each guardrail index exactly once and in order.")
        if check["status"] not in {"pass", "risk", "not-applicable"}:
            raise _model_contract_error(f"{path}.status is unsupported.")
        guardrail_checks.append({
            "guardrail": guardrails[index],
            "status": check["status"],
            "rationale": _model_text(check["rationale"], f"{path}.rationale"),
        })

    return {
        "applicable": result["applicable"],
        "applicabilityRationale": applicability_rationale,
        "evidence": evidence,
        "counterevidence": counterevidence,
        "score": {
            "value": score_value,
            "anchorText": request["card"]["scoreAnchors"][str(score_value)],
            "rationale": score_rationale,
            "comparison": score_comparison,
        },
        "confidence": confidence,
        "diagnosis": diagnosis,
        "alternativeExplanations": alternatives,
        "action": {
            "kind": action["kind"],
            "summary": action_summary,
            "target": request["contextPacket"]["evaluationUnitId"],
            "bounded": True,
        },
        "preserve": preserve,
        "preserveNote": preserve_note,
        "successTest": success_test,
        "guardrailChecks": guardrail_checks,
    }


def _first_model_result(request: Mapping[str, Any]) -> dict[str, Any]:
    """A deterministic model-facing result used by HTTP adapter fixtures."""
    writing = str(request["contextPacket"]["writing"])
    quote = writing or "Source text"
    return {
        "applicable": True,
        "applicabilityRationale": "The supplied unit contains source text that can be evaluated against the Card protocol.",
        "evidence": [{"quote": quote}],
        "counterevidence": [],
        "score": {
            "value": 2,
            "rationale": "The bounded canary demonstrates one source-grounded observation without proving a strong manuscript-wide result.",
            "comparison": request["card"]["compareAgainst"],
        },
        "confidence": 0.5,
        "diagnosis": "The bounded source supports a testable Card-guided observation.",
        "alternativeExplanations": ["The wider manuscript may contain counterevidence outside this bounded unit."],
        "action": {"kind": "recommendation", "summary": "Review one bounded narrative choice."},
        "preserve": list(request["contextPacket"].get("protectedInvariants") or ["source intent"]),
        "preserveNote": "Keep the declared invariants and the strongest existing source-supported effect.",
        "successTest": {"method": "Compare the bounded unit before and after a proposed edit.", "criterion": "The intended effect improves without violating protected invariants."},
        "guardrailChecks": [
            {"guardrailIndex": index, "status": "pass", "rationale": "The bounded recommendation does not require violating this guardrail."}
            for index, _guardrail in enumerate(request["card"]["guardrails"])
        ],
    }


def _parse_model_json(content: Any, *, label: str) -> dict[str, Any]:
    """Parse one raw JSON object or one otherwise-empty Markdown JSON fence."""

    if not isinstance(content, str) or not content.strip():
        raise ProviderRuntimeError("provider_malformed_output", f"Provider returned an unsupported {label} shape.")
    text = content.strip()
    lines = text.splitlines()
    if lines and lines[0].strip().casefold() in {"```json", "```"}:
        if len(lines) < 3 or lines[-1].strip() != "```":
            raise ProviderRuntimeError("provider_malformed_output", f"Provider returned malformed {label} JSON.")
        text = "\n".join(lines[1:-1]).strip()
    elif text.startswith("```") or text.endswith("```"):
        raise ProviderRuntimeError("provider_malformed_output", f"Provider returned malformed {label} JSON.")
    try:
        result = json.loads(text)
    except json.JSONDecodeError as error:
        raise ProviderRuntimeError("provider_malformed_output", f"Provider returned malformed {label} JSON.") from error
    if not isinstance(result, dict):
        raise ProviderRuntimeError("provider_malformed_output", f"Provider returned an unsupported {label} shape.")
    return result


def _first_source_result(request: Mapping[str, Any]) -> dict[str, Any]:
    writing = str(request["contextPacket"]["writing"])
    quote = writing[: min(len(writing), 96)] or "Source text"
    return {
        "applicable": True,
        "applicabilityRationale": "The supplied unit contains source text that can be evaluated against the Card protocol.",
        "evidence": [{
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "startOffset": 0,
            "endOffset": len(quote),
            "sourceDigest": request["baseState"]["evaluationUnitDigest"],
            "truthStatus": "source-text",
        }],
        "counterevidence": [],
        "score": {
            "value": 2,
            "anchorText": request["card"]["scoreAnchors"]["2"],
            "rationale": "The bounded canary demonstrates one source-grounded observation without proving a strong manuscript-wide result.",
            "comparison": request["card"]["compareAgainst"],
        },
        "confidence": 0.5,
        "diagnosis": "The bounded source supports a testable Card-guided observation.",
        "alternativeExplanations": ["The wider manuscript may contain counterevidence outside this bounded unit."],
        "action": {"kind": "recommendation", "summary": "Review one bounded narrative choice.", "target": request["contextPacket"]["evaluationUnitId"], "bounded": True},
        "preserve": list(request["contextPacket"].get("protectedInvariants") or ["source intent"]),
        "preserveNote": "Keep the declared invariants and the strongest existing source-supported effect.",
        "successTest": {"method": "Compare the bounded unit before and after a proposed edit.", "criterion": "The intended effect improves without violating protected invariants."},
        "guardrailChecks": [
            {"guardrail": guardrail, "status": "pass", "rationale": "The bounded recommendation does not require violating this guardrail."}
            for guardrail in request["card"]["guardrails"]
        ],
    }


def build_canary_request(provider_id: str) -> dict[str, Any]:
    writing = "Mara crossed the harbor before dawn because the city gates would close at sunrise."
    context = {
        "schemaVersion": "hapa.writing-context-packet.v1",
        "projectId": None,
        "evaluationUnitId": "provider-canary-unit",
        "unitType": "scene",
        "developmentStage": "verification",
        "writing": writing,
        "intentStatement": "Verify source-grounded structured output.",
        "protectedInvariants": ["Do not invent source text"],
        "changeBudget": "none",
        "truthLabels": ["source-text", "verification-only"],
    }
    card = {
        "cardId": "NAR-009",
        "cardRevisionId": "provider-canary-card-v1",
        "role": "primary",
        "claim": "A causal link should be grounded in the supplied source.",
        "activationWhen": "Verify that a provider can reason from exact source text.",
        "evaluationProtocol": "Cite one exact source span before making a bounded claim.",
        "evidenceToExtract": ["An explicit causal link"],
        "scoreAnchors": {
            "0": "No source-grounded causal link is present.",
            "2": "One explicit link is present but wider context remains unknown.",
            "4": "Multiple integrated causal links create clear downstream value.",
        },
        "compareAgainst": "Only the supplied canary unit.",
        "boundedAdvice": "Recommend at most one local change.",
        "successTest": "The returned quote matches the supplied writing exactly.",
        "guardrails": ["No external mutation", "No accepted-head write"],
    }
    binding = {
        "nodeId": "hapa-agent-registry-node",
        "eventSequence": 0,
        "recordDigest": digest_text(f"provider-canary:{provider_id}:v1"),
        "capability": {"id": "wisdom.provider.verify", "version": "1.0.0"},
    }
    prompt = {"id": "wisdom-provider-canary", "version": "1.0.0", "digest": digest_text("wisdom-provider-canary:1.0.0")}
    policy = {"id": "wisdom-provider-no-tools", "version": "1.0.0", "digest": digest_text("wisdom-provider-no-tools:1.0.0")}
    return build_provider_request(
        mode="evaluate",
        context_packet=context,
        card=card,
        registry_agent_id="system:wisdom-provider-verifier",
        role="provider-verification",
        executor_profile_id=provider_id,
        registry_binding=binding,
        accepted_head_digest=digest_text(writing),
        prompt_template=prompt,
        tool_policy=policy,
        requester_actor_id="system:hapa-wisdom-studio",
        allowed_tools=[],
    )


def build_route_canary_request(provider_id: str) -> dict[str, Any]:
    """Build a complete but compact 160-Card request for route-contract verification."""

    writing = "Mara crossed the harbor before dawn because the city gates would close at sunrise."
    packet = {
        "evaluationUnitId": "provider-route-canary-unit",
        "writing": writing,
        "writingDigest": digest_text(writing),
        "boundaryContext": "Provider route-contract verification only.",
        "intentStatement": "Verify a grounded semantic Card nomination or an honest No Card result.",
        "genreContract": "verification fixture",
        "protectedInvariants": ["Do not invent source text"],
        "observedSymptoms": ["A causal link is available for testing"],
        "unitType": "scene",
        "developmentStage": "verification",
    }
    cards: list[dict[str, Any]] = []
    for index in range(1, 161):
        card_id = "NAR-009" if index == 1 else f"CAN-{index:03d}"
        cards.append({
            "cardId": card_id,
            "name": "Causal Link Canary" if index == 1 else f"Non-applicable Canary {index:03d}",
            "deck": "Canary",
            "subdeck": "Route contract",
            "claim": (
                "A consequential action should have an explicit source-grounded cause."
                if index == 1 else
                "This synthetic distractor carries no claim about the supplied writing."
            ),
            "revision": {"revisionId": f"provider-route-canary-card-{index:03d}-v1"},
            "activation": {
                "when": "The source explicitly links action to a deadline." if index == 1 else "",
                "tags": ["causality"] if index == 1 else [],
                "unitTypes": ["scene"] if index == 1 else [],
                "stages": ["verification"] if index == 1 else [],
                "dependencyEdges": [],
            },
            "evaluation": {
                "evidenceToExtract": ["An exact causal source span"] if index == 1 else [],
            },
        })
    return build_router_request(
        packet,
        cards,
        route_id=f"provider-route-canary-{provider_id}",
        catalog_digest=digest_text("hapa-provider-route-canary-catalog-v1"),
        relationship_manifest_digest=digest_text("hapa-provider-route-canary-relationships-v1"),
    )


class ProviderAdapter:
    provider_id = ""
    display_name = ""
    adapter_id = ""
    test_only = False
    production_eligible = True
    credential_required = False

    def __init__(
        self,
        endpoint: str,
        *,
        env: Mapping[str, str],
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        card_answer_timeout: float | None = None,
        storyboard_timeout: float | None = None,
    ):
        allow_remote = env.get("HAPA_WISDOM_STUDIO_ALLOW_REMOTE_PROVIDERS") == "1"
        self.endpoint, self.endpoint_display = _safe_endpoint(endpoint, allow_remote=allow_remote)
        self.env = env
        self.timeout = timeout
        self.card_answer_timeout = timeout if card_answer_timeout is None else card_answer_timeout
        self.storyboard_timeout = timeout if storyboard_timeout is None else storyboard_timeout

    def token(self) -> str | None:
        return None

    def credential_present(self) -> bool:
        return not self.credential_required or bool(self.token())

    def reachability(self) -> dict[str, Any]:
        raise NotImplementedError

    def compatibility(self) -> dict[str, Any]:
        raise NotImplementedError

    def generate_result(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_route(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_distillation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_card_answers(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_storyboard(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_writer_generation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise NotImplementedError

    def generate_memory_role(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise ProviderRuntimeError(
            "memory_role_not_supported",
            "This provider adapter does not implement the memory-role contract.",
            status=409,
        )

    def generate_recollection(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        raise ProviderRuntimeError(
            "generated_recollection_not_supported",
            "This provider adapter does not implement the generated-recollection contract.",
            status=409,
        )

    def generate_scene_role(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        raise ProviderRuntimeError(
            "scene_role_not_supported",
            "This provider adapter does not implement creative-actor and narrator canaries.",
            status=409,
        )

    def generate_scene_actor(
        self,
        packet: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        raise ProviderRuntimeError(
            "scene_actor_not_supported",
            "This provider adapter does not implement the closed scene-actor proposal contract.",
            status=409,
        )

    def generate_scene_narrator(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        raise ProviderRuntimeError(
            "scene_narrator_not_supported",
            "This provider adapter does not implement the adjudication-bound narrator contract.",
            status=409,
        )

    def generate_creative_ablation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        raise ProviderRuntimeError(
            "creative_ablation_not_supported",
            "This provider adapter does not implement the creative ablation contract.",
            status=409,
        )

    def generate_identity_knowledge_gate(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        raise ProviderRuntimeError(
            "identity_knowledge_gate_not_supported",
            "This provider adapter does not implement the identity and knowledge gate.",
            status=409,
        )

    def count_chat_tokens(
        self,
        messages: list[dict[str, str]],
        model_id: str,
    ) -> dict[str, Any]:
        raise ProviderRuntimeError(
            "exact_tokenizer_not_supported",
            "This provider adapter does not expose target-aligned exact chat token accounting.",
            status=409,
        )


class OllamaAdapter(ProviderAdapter):
    provider_id = "ollama-local"
    display_name = "Ollama · Local"
    adapter_id = "ollama-native"

    def reachability(self) -> dict[str, Any]:
        value = _http_json(self.endpoint, "/api/version", timeout=self.timeout)
        version = value.get("version")
        if not isinstance(version, str) or not version.strip():
            raise ProviderRuntimeError("provider_incompatible", "Provider did not report a concrete runtime version.")
        return {"providerVersion": version}

    def compatibility(self) -> dict[str, Any]:
        runtime = self.reachability()
        value = _http_json(self.endpoint, "/api/tags", timeout=self.timeout)
        raw_models = value.get("models")
        if not isinstance(raw_models, list):
            raise ProviderRuntimeError("provider_incompatible", "Provider model inventory is incompatible.")
        models = []
        for item in raw_models:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str):
                continue
            digest = str(item.get("digest") or "").removeprefix("sha256:")
            if len(digest) != 64 or any(char not in "0123456789abcdef" for char in digest.lower()):
                continue
            models.append({"id": item["name"], "version": f"sha256:{digest.lower()}", "eligible": True})
        if not models:
            raise ProviderRuntimeError("provider_incompatible", "Provider has no versioned compatible models.")
        return {**runtime, "models": models}

    def count_chat_tokens(self, messages: list[dict[str, str]], model_id: str) -> dict[str, Any]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        shown = _http_json(
            self.endpoint,
            "/api/show",
            method="POST",
            payload={"model": model_id},
            timeout=self.timeout,
        )
        template = shown.get("template")
        if not isinstance(template, str) or not template:
            raise ProviderRuntimeError(
                "exact_tokenizer_unavailable",
                "Provider did not expose the selected model chat template.",
                status=409,
            )
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "messages": messages,
                "think": False,
                "options": {"temperature": 0, "seed": 0, "num_predict": 1},
            },
            timeout=self.timeout,
        )
        count = value.get("prompt_eval_count")
        if (
            value.get("done") is not True
            or value.get("model") != model_id
            or isinstance(count, bool)
            or not isinstance(count, int)
            or count < 1
        ):
            raise ProviderRuntimeError(
                "exact_tokenizer_unavailable",
                "Provider did not return an exact prompt token count for the selected model.",
                status=409,
            )
        return {
            "providerId": self.provider_id,
            "providerVersion": compatible["providerVersion"],
            "adapterId": self.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": model["version"],
            "chatTemplateDigest": hashlib.sha256(template.encode("utf-8")).hexdigest(),
            "promptTokenCount": count,
            "measurementMode": "live-ollama-chat-prompt-eval",
            "liveExecuted": True,
        }

    def generate_result(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": _result_schema(request),
            "messages": [{"role": "user", "content": _model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 1400},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported completion envelope.")
        content = value.get("message", {}).get("content") if isinstance(value.get("message"), dict) else None
        result = _parse_model_json(content, label="structured output")
        return _normalize_model_result(result, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_memory_role(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        peer_execution_ids = [str(item["executionId"]) for item in request["peerResults"]]
        evidence_capsule_ids = [
            str(item["capsuleId"])
            for item in request["snapshot"].get("evidenceCapsules", [])
            if isinstance(item, dict) and isinstance(item.get("capsuleId"), str)
        ]
        payload = {
            "model": model_id,
            "stream": False,
            "format": memory_role_result_schema(
                str(request["role"]),
                evidence_capsule_ids=evidence_capsule_ids,
                peer_execution_ids=peer_execution_ids,
            ),
            "messages": [{"role": "user", "content": memory_role_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 4200},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.card_answer_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider memory-role completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported memory-role envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="memory role")
        try:
            result = validate_memory_role_result(raw, request)
        except MemoryRoleContractError as error:
            raise ProviderRuntimeError("memory_role_contract_invalid", str(error), status=409) from error
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_recollection(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": recollection_result_schema(request),
            "messages": [{"role": "user", "content": recollection_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0.2, "seed": 0, "num_predict": 3200},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.card_answer_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider recollection did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported recollection envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="generated recollection")
        try:
            result = validate_recollection_result(raw, request)
        except RecollectionContractError as error:
            raise ProviderRuntimeError("generated_recollection_contract_invalid", str(error), status=409) from error
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_scene_role(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "format": scene_role_result_schema(request),
                "messages": [{"role": "user", "content": scene_role_model_prompt(request)}],
                "think": False,
                "options": {"temperature": 0.2, "seed": 0, "num_predict": 2400},
            },
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider scene-role completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported scene-role envelope.")
        raw = _parse_model_json(value["message"].get("content"), label=f"{request['role']} canary")
        try:
            result = validate_scene_role_result(raw, request)
        except SceneRoleCanaryError as error:
            raise ProviderRuntimeError("scene_role_contract_invalid", str(error), status=409) from error
        integer_metrics = {
            key: value[key]
            for key in ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
            if isinstance(value.get(key), int) and not isinstance(value.get(key), bool)
        }
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": bool(integer_metrics),
                "runtimeMetrics": integer_metrics,
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
        }

    def generate_scene_actor(
        self,
        packet: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "format": scene_actor_result_schema(packet),
                "messages": [{"role": "user", "content": scene_actor_model_prompt(packet)}],
                "think": False,
                "options": {"temperature": 0.2, "seed": 0, "num_predict": 3200},
            },
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider scene-actor completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported scene-actor envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="scene actor proposal")
        try:
            result = validate_scene_actor_result(raw, packet)
        except SceneOrchestrationError as error:
            raise ProviderRuntimeError("scene_actor_contract_invalid", str(error), status=409) from error
        integer_metrics = {
            key: value[key]
            for key in ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
            if isinstance(value.get(key), int) and not isinstance(value.get(key), bool)
        }
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": bool(integer_metrics),
                "runtimeMetrics": integer_metrics,
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
        }

    def generate_scene_narrator(self, request, model_id):
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "format": scene_narration_result_schema(request),
                "messages": [{"role": "user", "content": scene_narration_model_prompt(request)}],
                "think": False,
                "options": {"temperature": 0.2, "seed": 0, "num_predict": 3600},
            },
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider narrator completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported narrator envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="adjudication-bound narrator")
        try:
            result = validate_scene_narrator_result(raw, request)
        except SceneNarrationError as error:
            raise ProviderRuntimeError("scene_narrator_contract_invalid", str(error), status=409) from error
        integer_metrics = {
            key: value[key]
            for key in ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
            if isinstance(value.get(key), int) and not isinstance(value.get(key), bool)
        }
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": bool(integer_metrics),
                "runtimeMetrics": integer_metrics,
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
        }

    def generate_creative_ablation(self, request, model_id):
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "format": creative_ablation_result_schema(request),
                "messages": [{"role": "user", "content": creative_ablation_model_prompt(request)}],
                "think": False,
                "options": {"temperature": 0.7, "seed": request["seed"], "num_predict": 2200},
            },
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider ablation completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported ablation envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="creative ablation")
        try:
            result = validate_creative_ablation_result(raw, request)
        except CreativeAblationError as error:
            raise ProviderRuntimeError("creative_ablation_contract_invalid", str(error), status=409) from error
        integer_metrics = {
            key: value[key]
            for key in ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
            if isinstance(value.get(key), int) and not isinstance(value.get(key), bool)
        }
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": bool(integer_metrics),
                "runtimeMetrics": integer_metrics,
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
        }

    def generate_identity_knowledge_gate(self, request, model_id):
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload={
                "model": model_id,
                "stream": False,
                "format": identity_gate_result_schema(request),
                "messages": [{"role": "user", "content": identity_gate_model_prompt(request)}],
                "think": False,
                "options": {"temperature": 0, "seed": 0, "num_predict": 3200},
            },
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider identity-gate completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported identity-gate envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="identity and knowledge gate")
        try:
            result = validate_identity_gate_result(raw, request)
        except IdentityKnowledgeGateError as error:
            raise ProviderRuntimeError("identity_knowledge_gate_contract_invalid", str(error), status=409) from error
        integer_metrics = {
            key: value[key]
            for key in ("total_duration", "load_duration", "prompt_eval_count", "prompt_eval_duration", "eval_count", "eval_duration")
            if isinstance(value.get(key), int) and not isinstance(value.get(key), bool)
        }
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": bool(integer_metrics),
                "runtimeMetrics": integer_metrics,
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
            },
        }

    def generate_route(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": router_model_result_schema(request),
            "messages": [{"role": "user", "content": router_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 1200},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported route envelope.")
        content = value["message"].get("content")
        raw = _parse_model_json(content, label="route")
        return normalize_router_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_distillation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": distillation_model_result_schema(request),
            "messages": [{"role": "user", "content": distillation_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 6400},
        }
        value = _http_json(self.endpoint, "/api/chat", method="POST", payload=payload, timeout=self.timeout)
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported distillation envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="semantic distillation")
        return raw, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_card_answers(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": card_answer_model_result_schema(request),
            "messages": [{"role": "user", "content": card_answer_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 10_000},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.card_answer_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Card-answer completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Card-answer envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="Card answer")
        return normalize_card_answer_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_storyboard(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": storyboard_model_result_schema(request),
            "messages": [{"role": "user", "content": storyboard_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0, "seed": 0, "num_predict": 12_000},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Storyboard completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Storyboard envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="Card-guided Storyboard")
        return normalize_storyboard_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_writer_generation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        payload = {
            "model": model_id,
            "stream": False,
            "format": writer_generation_model_result_schema(request),
            "messages": [{"role": "user", "content": writer_generation_model_prompt(request)}],
            "think": False,
            "options": {"temperature": 0.35, "seed": 0, "num_predict": 16_000},
        }
        value = _http_json(
            self.endpoint,
            "/api/chat",
            method="POST",
            payload=payload,
            timeout=self.storyboard_timeout,
        )
        if value.get("done") is not True or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Writer completion did not match the selected model.")
        if not isinstance(value.get("message"), dict) or value["message"].get("role") != "assistant":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Writer envelope.")
        raw = _parse_model_json(value["message"].get("content"), label="bounded Writer generation")
        return raw, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }


class OpenAICompatibleAdapter(ProviderAdapter):
    """Version-pinned local OpenAI-compatible runtime adapter.

    A generic ``/v1/models`` response does not identify the concrete weights or
    chat template.  Production compatibility therefore requires an operator-
    pinned profile for every admitted model.  The profile is rejoined with the
    live inventory on every probe and invocation; unprofiled endpoint models
    remain visible to the runtime but are not eligible in Wisdom Studio.
    """

    def __init__(
        self,
        endpoint: str,
        *,
        provider_id: str,
        display_name: str,
        adapter_id: str,
        provider_version: str | None,
        model_profiles: Mapping[str, Mapping[str, Any]],
        health_path: str = "/health",
        structured_request_style: str = "omlx-native",
        env: Mapping[str, str],
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        card_answer_timeout: float | None = None,
        storyboard_timeout: float | None = None,
    ):
        self.provider_id = provider_id
        self.display_name = display_name
        self.adapter_id = adapter_id
        self._provider_version = str(provider_version or "").strip()
        self._health_path = health_path
        self._structured_request_style = structured_request_style
        self._model_profiles = {
            str(model_id): dict(profile)
            for model_id, profile in model_profiles.items()
            if isinstance(model_id, str) and isinstance(profile, Mapping)
        }
        super().__init__(
            endpoint,
            env=env,
            timeout=timeout,
            card_answer_timeout=card_answer_timeout,
            storyboard_timeout=storyboard_timeout,
        )

    def reachability(self) -> dict[str, Any]:
        value = _http_json(self.endpoint, self._health_path, timeout=self.timeout)
        healthy = value.get("status") in {"healthy", "ok"} or isinstance(
            value.get("data"), list
        )
        if not healthy:
            raise ProviderRuntimeError(
                "provider_incompatible",
                "OpenAI-compatible provider did not report healthy loopback status.",
            )
        if not self._provider_version:
            raise ProviderRuntimeError(
                "provider_version_unpinned",
                "OpenAI-compatible provider runtime version is not pinned.",
                status=409,
            )
        return {"providerVersion": self._provider_version}

    def compatibility(self) -> dict[str, Any]:
        runtime = self.reachability()
        value = _http_json(self.endpoint, "/v1/models", timeout=self.timeout)
        raw_models = value.get("data")
        if not isinstance(raw_models, list):
            raise ProviderRuntimeError(
                "provider_incompatible", "Provider model inventory is incompatible."
            )
        live_ids = {
            item["id"]
            for item in raw_models
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        models: list[dict[str, Any]] = []
        for model_id in sorted(live_ids):
            profile = self._model_profiles.get(model_id)
            if not profile:
                continue
            version = profile.get("version")
            template_digest = profile.get("chatTemplateDigest")
            if (
                not isinstance(version, str)
                or not version.strip()
                or not _is_sha256(template_digest)
            ):
                continue
            models.append(
                {
                    "id": model_id,
                    "version": version.strip(),
                    "eligible": True,
                    "chatTemplateDigest": template_digest,
                    "contextLimit": profile.get("contextLimit"),
                    "quantization": profile.get("quantization"),
                    "repository": profile.get("repository"),
                }
            )
        if not models:
            raise ProviderRuntimeError(
                "provider_incompatible",
                "Provider has no live models with pinned revision and chat-template profiles.",
            )
        return {**runtime, "models": models}

    def _model(self, model_id: str) -> tuple[dict[str, Any], dict[str, Any]]:
        compatible = self.compatibility()
        model = next(
            (item for item in compatible["models"] if item["id"] == model_id), None
        )
        if not model:
            raise ProviderRuntimeError(
                "model_not_available",
                "Selected model is not live with a pinned local profile.",
                status=400,
            )
        return compatible, model

    @staticmethod
    def _resource_receipt(value: Mapping[str, Any]) -> dict[str, Any]:
        usage = value.get("usage") if isinstance(value.get("usage"), Mapping) else {}
        runtime_metrics = {
            key: usage[key]
            for key in (
                "prompt_tokens",
                "completion_tokens",
                "total_tokens",
                "model_load_duration",
                "total_time",
            )
            if isinstance(usage.get(key), (int, float))
            and not isinstance(usage.get(key), bool)
        }
        return {
            "schemaVersion": "hapa.provider-resource-receipt.v1",
            "reportedByRuntime": bool(runtime_metrics),
            "runtimeMetrics": runtime_metrics,
            "queueDurationNs": None,
            "peakMemoryBytes": None,
            "unavailableMetrics": ["queueDurationNs", "peakMemoryBytes"],
        }

    @staticmethod
    def _lmstudio_grammar_schema(value: Any) -> Any:
        """Project a contract schema onto LM Studio's MLX grammar subset.

        LM Studio 0.4.13's MLX structured-output compiler rejects the valid
        JSON Schema annotation ``uniqueItems``.  Removing that keyword only
        relaxes generation; trusted application validators still enforce the
        complete original contract after parsing.
        """

        if isinstance(value, Mapping):
            return {
                key: OpenAICompatibleAdapter._lmstudio_grammar_schema(item)
                for key, item in value.items()
                if key != "uniqueItems"
            }
        if isinstance(value, list):
            return [OpenAICompatibleAdapter._lmstudio_grammar_schema(item) for item in value]
        return value

    def _structured_chat(
        self,
        *,
        model_id: str,
        schema: Mapping[str, Any],
        prompt: str,
        temperature: float,
        max_tokens: int,
        timeout: float,
        label: str,
        seed: int = 0,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        compatible, model = self._model(model_id)
        payload: dict[str, Any] = {
            "model": model_id,
            "stream": False,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": temperature,
            "seed": seed,
            "max_tokens": max_tokens,
        }
        if self._structured_request_style == "omlx-native":
            payload.update(
                {
                    "enable_thinking": False,
                    "structured_outputs": {"json": dict(schema)},
                }
            )
        else:
            grammar_schema = self._lmstudio_grammar_schema(schema)
            payload["response_format"] = {
                "type": "json_schema",
                "json_schema": {
                    "name": "hapa_wisdom_result",
                    "strict": True,
                    "schema": grammar_schema,
                },
            }
        value = _http_json(
            self.endpoint,
            "/v1/chat/completions",
            method="POST",
            payload=payload,
            timeout=timeout,
        )
        if value.get("model") != model_id:
            raise ProviderRuntimeError(
                "provider_model_mismatch",
                "Provider completion did not match the selected model.",
            )
        choices = value.get("choices")
        if not isinstance(choices, list) or len(choices) != 1:
            raise ProviderRuntimeError(
                "provider_malformed_output",
                "Provider returned an unsupported completion envelope.",
            )
        choice = choices[0]
        finish_reason = choice.get("finish_reason") if isinstance(choice, Mapping) else None
        if finish_reason != "stop":
            raise ProviderRuntimeError(
                "provider_incomplete_output",
                "Provider completion did not terminate with an explicit stop reason.",
            )
        message = choice.get("message") if isinstance(choice, Mapping) else None
        if not isinstance(message, Mapping) or message.get("role") != "assistant":
            raise ProviderRuntimeError(
                "provider_malformed_output",
                "Provider returned an unsupported assistant envelope.",
            )
        # Some OpenAI-compatible local runtimes (notably LM Studio with
        # reasoning checkpoints) place grammar-constrained JSON in
        # ``reasoning_content`` and leave ``content`` empty.  Accept that
        # envelope shape only as a transport fallback; every caller still
        # validates the parsed object against its closed result contract.
        content = message.get("content")
        if not isinstance(content, str) or not content.strip():
            content = message.get("reasoning_content")
        raw = _parse_model_json(content, label=label)
        return raw, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
            "resourceReceipt": self._resource_receipt(value),
        }

    def count_chat_tokens(
        self, messages: list[dict[str, str]], model_id: str
    ) -> dict[str, Any]:
        compatible, model = self._model(model_id)
        system_parts = [
            item["content"] for item in messages if item.get("role") == "system"
        ]
        body_messages = [
            {"role": item["role"], "content": item["content"]}
            for item in messages
            if item.get("role") in {"user", "assistant"}
        ]
        if self._structured_request_style == "omlx-native":
            value = _http_json(
                self.endpoint,
                "/v1/messages/count_tokens",
                method="POST",
                payload={
                    "model": model_id,
                    "messages": body_messages,
                    "system": "\n\n".join(system_parts) if system_parts else None,
                },
                timeout=self.timeout,
            )
            count = value.get("input_tokens")
            measurement_mode = "live-openai-compatible-chat-template-count"
        else:
            request_messages = [
                {"role": item["role"], "content": item["content"]}
                for item in messages
                if item.get("role") in {"system", "user", "assistant"}
            ]
            value = _http_json(
                self.endpoint,
                "/v1/chat/completions",
                method="POST",
                payload={
                    "model": model_id,
                    "messages": request_messages,
                    "temperature": 0,
                    "max_tokens": 1,
                    "stream": False,
                },
                timeout=self.timeout,
            )
            usage = value.get("usage") if isinstance(value.get("usage"), Mapping) else {}
            count = usage.get("prompt_tokens")
            measurement_mode = "live-openai-compatible-one-token-prompt-count"
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ProviderRuntimeError(
                "exact_tokenizer_unavailable",
                "Provider did not return an exact prompt token count.",
                status=409,
            )
        return {
            "providerId": self.provider_id,
            "providerVersion": compatible["providerVersion"],
            "adapterId": self.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": model["version"],
            "chatTemplateDigest": model["chatTemplateDigest"],
            "promptTokenCount": count,
            "measurementMode": measurement_mode,
            "liveExecuted": True,
        }

    def generate_result(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=_result_schema(request),
            prompt=_model_prompt(request), temperature=0, max_tokens=1400,
            timeout=self.timeout, label="structured output",
        )
        return _normalize_model_result(raw, request), meta

    def generate_memory_role(self, request, model_id):
        capsules = [
            str(item["capsuleId"])
            for item in request["snapshot"].get("evidenceCapsules", [])
            if isinstance(item, dict) and isinstance(item.get("capsuleId"), str)
        ]
        peers = [str(item["executionId"]) for item in request["peerResults"]]
        raw, meta = self._structured_chat(
            model_id=model_id,
            schema=memory_role_result_schema(
                str(request["role"]),
                evidence_capsule_ids=capsules,
                peer_execution_ids=peers,
            ),
            prompt=memory_role_model_prompt(request), temperature=0,
            max_tokens=4200, timeout=self.card_answer_timeout,
            label="memory role",
        )
        try:
            return validate_memory_role_result(raw, request), meta
        except MemoryRoleContractError as error:
            raise ProviderRuntimeError(
                "memory_role_contract_invalid", str(error), status=409
            ) from error

    def generate_recollection(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=recollection_result_schema(request),
            prompt=recollection_model_prompt(request), temperature=0.2,
            max_tokens=3200, timeout=self.card_answer_timeout,
            label="generated recollection",
        )
        try:
            return validate_recollection_result(raw, request), meta
        except RecollectionContractError as error:
            raise ProviderRuntimeError(
                "generated_recollection_contract_invalid", str(error), status=409
            ) from error

    def generate_scene_role(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=scene_role_result_schema(request),
            prompt=scene_role_model_prompt(request), temperature=0.2,
            max_tokens=2400, timeout=self.storyboard_timeout,
            label=f"{request['role']} canary",
        )
        try:
            return validate_scene_role_result(raw, request), meta
        except SceneRoleCanaryError as error:
            raise ProviderRuntimeError(
                "scene_role_contract_invalid", str(error), status=409
            ) from error

    def generate_scene_actor(self, packet, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=scene_actor_result_schema(packet),
            prompt=scene_actor_model_prompt(packet), temperature=0.2,
            max_tokens=3200, timeout=self.storyboard_timeout,
            label="scene actor proposal",
        )
        try:
            return validate_scene_actor_result(raw, packet), meta
        except SceneOrchestrationError as error:
            raise ProviderRuntimeError(
                "scene_actor_contract_invalid", str(error), status=409
            ) from error

    def generate_scene_narrator(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=scene_narration_result_schema(request),
            prompt=scene_narration_model_prompt(request), temperature=0.2,
            max_tokens=3600, timeout=self.storyboard_timeout,
            label="adjudication-bound narrator",
        )
        try:
            return validate_scene_narrator_result(raw, request), meta
        except SceneNarrationError as error:
            raise ProviderRuntimeError(
                "scene_narrator_contract_invalid", str(error), status=409
            ) from error

    def generate_creative_ablation(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=creative_ablation_result_schema(request),
            prompt=creative_ablation_model_prompt(request), temperature=0.7,
            max_tokens=2200, timeout=self.storyboard_timeout,
            label="creative ablation", seed=request["seed"],
        )
        try:
            return validate_creative_ablation_result(raw, request), meta
        except CreativeAblationError as error:
            raise ProviderRuntimeError(
                "creative_ablation_contract_invalid", str(error), status=409
            ) from error

    def generate_identity_knowledge_gate(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=identity_gate_result_schema(request),
            prompt=identity_gate_model_prompt(request), temperature=0,
            max_tokens=3200, timeout=self.storyboard_timeout,
            label="identity and knowledge gate",
        )
        try:
            return validate_identity_gate_result(raw, request), meta
        except IdentityKnowledgeGateError as error:
            raise ProviderRuntimeError(
                "identity_knowledge_gate_contract_invalid", str(error), status=409
            ) from error

    def generate_route(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=router_model_result_schema(request),
            prompt=router_model_prompt(request), temperature=0, max_tokens=1200,
            timeout=self.timeout, label="route",
        )
        return normalize_router_model_result(raw, request), meta

    def generate_distillation(self, request, model_id):
        return self._structured_chat(
            model_id=model_id, schema=distillation_model_result_schema(request),
            prompt=distillation_model_prompt(request), temperature=0,
            max_tokens=6400, timeout=self.timeout,
            label="semantic distillation",
        )

    def generate_card_answers(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=card_answer_model_result_schema(request),
            prompt=card_answer_model_prompt(request), temperature=0,
            max_tokens=10_000, timeout=self.card_answer_timeout,
            label="Card answer",
        )
        return normalize_card_answer_model_result(raw, request), meta

    def generate_storyboard(self, request, model_id):
        raw, meta = self._structured_chat(
            model_id=model_id, schema=storyboard_model_result_schema(request),
            prompt=storyboard_model_prompt(request), temperature=0,
            max_tokens=12_000, timeout=self.storyboard_timeout,
            label="Card-guided Storyboard",
        )
        return normalize_storyboard_model_result(raw, request), meta

    def generate_writer_generation(self, request, model_id):
        return self._structured_chat(
            model_id=model_id, schema=writer_generation_model_result_schema(request),
            prompt=writer_generation_model_prompt(request), temperature=0.35,
            max_tokens=16_000, timeout=self.storyboard_timeout,
            label="bounded Writer generation",
        )


class HapaLladaAdapter(ProviderAdapter):
    provider_id = "hapa-llada-local"
    display_name = "Hapa LLaDA · Local"
    adapter_id = "hapa-llada-completions"
    credential_required = True

    def token(self) -> str | None:
        return (
            self.env.get("HAPA_LLADA_NODE_TOKEN")
            or self.env.get("HAPA_LLADA_TOKEN")
            or self.env.get("HAPA_WISDOM_STUDIO_LLADA_TOKEN")
        )

    def reachability(self) -> dict[str, Any]:
        value = _http_json(self.endpoint, "/health", timeout=self.timeout)
        if value.get("service") != "hapa-llada-node" or value.get("api_version") != "v1":
            raise ProviderRuntimeError("provider_incompatible", "Provider did not report the Hapa LLaDA v1 runtime.")
        provider_version = self.env.get("HAPA_WISDOM_STUDIO_LLADA_PROVIDER_VERSION")
        return {"providerVersion": provider_version}

    def compatibility(self) -> dict[str, Any]:
        runtime = self.reachability()
        if not runtime.get("providerVersion"):
            raise ProviderRuntimeError("version_attestation_missing", "Hapa LLaDA requires an operator-attested provider version.", status=409)
        token = self.token()
        if not token:
            raise ProviderRuntimeError("provider_credentials_missing", "Provider credentials are not configured server-side.", status=409)
        capabilities = _http_json(self.endpoint, "/capabilities", token=token, timeout=self.timeout)
        models_value = _http_json(self.endpoint, "/v1/models", token=token, timeout=self.timeout)
        if capabilities.get("service") != "hapa-llada-node" or capabilities.get("api_version") != "v1":
            raise ProviderRuntimeError("provider_incompatible", "Provider capability document is incompatible.")
        text_capability = capabilities.get("modalities", {}).get("text") if isinstance(capabilities.get("modalities"), dict) else None
        if not isinstance(text_capability, dict) or "llada_mlx" not in text_capability.get("engines", []):
            raise ProviderRuntimeError("provider_incompatible", "Provider does not expose the required LLaDA text engine.")
        raw_models = models_value.get("data")
        if not isinstance(raw_models, list):
            raise ProviderRuntimeError("provider_incompatible", "Provider model inventory is incompatible.")
        models = []
        for raw in raw_models:
            if isinstance(raw, str):
                model_id, version = raw, f"catalog:{digest_text(raw)}"
            elif isinstance(raw, dict) and isinstance(raw.get("id") or raw.get("name"), str):
                model_id = raw.get("id") or raw.get("name")
                if raw.get("loaded") is not True or raw.get("load_error"):
                    continue
                version = self.env.get("HAPA_WISDOM_STUDIO_LLADA_MODEL_VERSION")
                if not version:
                    raise ProviderRuntimeError("version_attestation_missing", "Hapa LLaDA requires an operator-attested model artifact version.", status=409)
            else:
                continue
            models.append({"id": model_id, "version": version, "eligible": True})
        if not models or not isinstance(capabilities, dict):
            raise ProviderRuntimeError("provider_incompatible", "Provider does not expose the required completion contract.")
        return {**runtime, "models": models}

    def generate_result(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": f"<role>SYSTEM</role>Return only a contract-valid JSON result object.<|role_end|><role>HUMAN</role>{_model_prompt(request)}<|role_end|><role>ASSISTANT</role>",
                "model": model_id,
                "max_tokens": 1400,
                "temperature": 0,
            },
            token=self.token(),
            timeout=self.timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider completion did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported completion envelope.")
        content = choices[0].get("text") if isinstance(choices, list) and choices and isinstance(choices[0], dict) else None
        result = _parse_model_json(content, label="structured output")
        return _normalize_model_result(result, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_route(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        prompt = router_model_prompt(request)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": f"<role>SYSTEM</role>Return only contract-valid routing JSON.<|role_end|><role>HUMAN</role>{prompt}<|role_end|><role>ASSISTANT</role>",
                "model": model_id,
                "max_tokens": 1200,
                "temperature": 0,
            },
            token=self.token(),
            timeout=self.timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider route completion did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported route envelope.")
        content = choices[0].get("text")
        raw = _parse_model_json(content, label="route")
        return normalize_router_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_distillation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        prompt = distillation_model_prompt(request)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": (
                    "<role>SYSTEM</role>Return only contract-valid semantic distillation JSON."
                    f"<|role_end|><role>HUMAN</role>{prompt}<|role_end|><role>ASSISTANT</role>"
                ),
                "model": model_id,
                "max_tokens": 6400,
                "temperature": 0,
            },
            token=self.token(),
            timeout=self.timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider distillation did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported distillation envelope.")
        raw = _parse_model_json(choices[0].get("text"), label="semantic distillation")
        return raw, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_card_answers(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        prompt = card_answer_model_prompt(request)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": (
                    "<role>SYSTEM</role>Return only contract-valid Card-answer JSON."
                    f"<|role_end|><role>HUMAN</role>{prompt}<|role_end|><role>ASSISTANT</role>"
                ),
                "model": model_id,
                "max_tokens": 10_000,
                "temperature": 0,
            },
            token=self.token(),
            timeout=self.card_answer_timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Card-answer completion did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Card-answer envelope.")
        raw = _parse_model_json(choices[0].get("text"), label="Card answer")
        return normalize_card_answer_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_storyboard(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        prompt = storyboard_model_prompt(request)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": (
                    "<role>SYSTEM</role>Return only contract-valid Card-guided Storyboard JSON."
                    f"<|role_end|><role>HUMAN</role>{prompt}<|role_end|><role>ASSISTANT</role>"
                ),
                "model": model_id,
                "max_tokens": 12_000,
                "temperature": 0,
            },
            token=self.token(),
            timeout=self.storyboard_timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Storyboard completion did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Storyboard envelope.")
        raw = _parse_model_json(choices[0].get("text"), label="Card-guided Storyboard")
        return normalize_storyboard_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }

    def generate_writer_generation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        model = next((item for item in compatible["models"] if item["id"] == model_id), None)
        if not model:
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        prompt = writer_generation_model_prompt(request)
        value = _http_json(
            self.endpoint,
            "/v1/completions",
            method="POST",
            payload={
                "prompt": (
                    "<role>SYSTEM</role>Return only contract-valid bounded Writer variant JSON."
                    f"<|role_end|><role>HUMAN</role>{prompt}<|role_end|><role>ASSISTANT</role>"
                ),
                "model": model_id,
                "max_tokens": 16_000,
                "temperature": 0.35,
            },
            token=self.token(),
            timeout=self.storyboard_timeout,
        )
        choices = value.get("choices")
        if value.get("api_version") != "v1" or value.get("model") != model_id:
            raise ProviderRuntimeError("provider_model_mismatch", "Provider Writer completion did not match the selected model.")
        if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict) or choices[0].get("index") != 0:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned an unsupported Writer envelope.")
        raw = _parse_model_json(choices[0].get("text"), label="bounded Writer generation")
        return raw, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model["version"],
        }


class FakeTestAdapter(ProviderAdapter):
    provider_id = "fake-test"
    display_name = "Fake provider · Test only"
    adapter_id = "fake-structured-test"
    test_only = True
    production_eligible = False

    def _behavior(self) -> str:
        return self.env.get("HAPA_WISDOM_STUDIO_FAKE_BEHAVIOR", "valid")

    def _fail_if_requested(self) -> None:
        behavior = self._behavior()
        if behavior == "offline":
            raise ProviderRuntimeError("provider_offline", "Provider could not be reached.", status=503, retryable=True)
        if behavior == "timeout":
            raise ProviderRuntimeError("provider_timeout", "Provider did not respond within the bounded timeout.", status=504, retryable=True)

    def reachability(self) -> dict[str, Any]:
        self._fail_if_requested()
        return {"providerVersion": "test-fixture-1.0.0"}

    def compatibility(self) -> dict[str, Any]:
        return {**self.reachability(), "models": [{"id": "fake-structured-v1", "version": "fixture-1.0.0", "eligible": False}]}

    def count_chat_tokens(self, messages: list[dict[str, str]], model_id: str) -> dict[str, Any]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        rendered = "<bos>" + "".join(
            f"<turn:{message['role']}>\n{message['content']}<end>\n" for message in messages
        ) + "<turn:assistant>\n"
        return {
            "providerId": self.provider_id,
            "providerVersion": compatible["providerVersion"],
            "adapterId": self.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": "fixture-1.0.0",
            "chatTemplateDigest": hashlib.sha256(b"fake-codepoint-chat-template-v1").hexdigest(),
            "promptTokenCount": len(rendered),
            "measurementMode": "synthetic-test-codepoint-tokenizer",
            "liveExecuted": False,
        }

    def generate_result(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        if behavior == "malformed":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed structured output.")
        result = _first_source_result(request)
        if behavior == "schema-invalid":
            result.pop("successTest")
        if behavior == "secret-echo":
            result["diagnosis"] = str(self.env.get("PROVIDER_SECRET_SENTINEL", "secret"))
        return result, {"providerVersion": compatible["providerVersion"], "modelVersion": "fixture-1.0.0"}

    def generate_route(self, request: Mapping[str, Any], model_id: str) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        raw_ids = self.env.get("HAPA_WISDOM_STUDIO_FAKE_ROUTE_CARD_IDS", "NAR-009")
        selected_ids = [] if raw_ids.strip().lower() in {"", "none", "no-card"} else [
            item.strip() for item in raw_ids.split(",") if item.strip()
        ]
        raw = synthetic_router_model_result(request, selected_ids)
        if behavior == "malformed":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed structured output.")
        if behavior == "schema-invalid":
            raw.pop("noCardReason")
        if behavior == "route-anchor-invalid" and raw["selected"]:
            raw["selected"][0]["quote"] = "This quote is not in the source."
        return normalize_router_model_result(raw, request), {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": "fixture-1.0.0",
        }

    def generate_distillation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        if behavior == "malformed":
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed semantic distillation JSON.")
        is_canary = request.get("unit", {}).get("unitId") == "provider-distillation-canary-unit"
        result: dict[str, Any] = (
            _synthetic_distillation_canary_result(request)
            if is_canary else
            {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": [],
            }
        )
        if behavior in {"schema-invalid", "distillation-schema-invalid"}:
            result.pop("candidates")
        if behavior == "distillation-empty":
            result["candidates"] = []
        if behavior == "distillation-anchor-invalid" and result.get("candidates"):
            result["candidates"][0]["scopeQuote"] = "This quote is not in the canary source."
            result["candidates"][0]["evidenceQuotes"] = ["This quote is not in the canary source."]
        model_version = "fixture-1.0.0"
        if behavior == "distillation-runtime-mismatch":
            model_version = "fixture-drifted-2.0.0"
        return result, {
            "providerVersion": compatible["providerVersion"],
            "modelVersion": model_version,
        }

    def generate_card_answers(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        if behavior in {"card-answer-malformed", "malformed-card-answer"}:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed Card-answer JSON.")
        result = _synthetic_card_answer_result(request)
        if behavior == "card-answer-schema-invalid":
            result.pop("answers")
        if behavior == "card-answer-anchor-invalid" and result.get("answers"):
            target = next((item for item in result["answers"] if item["evidenceQuotes"]), None)
            if target:
                target["evidenceQuotes"][0]["quote"] = "This quote is not in the source."
        if behavior == "card-answer-outcome-invalid" and result.get("answers"):
            result["answers"][0].update({
                "status": "insufficient-evidence",
                "evidenceQuotes": [],
                "counterevidenceQuotes": [],
                "evidenceGap": "The expected supported outcome was deliberately removed.",
            })
        model_version = "fixture-drifted-2.0.0" if behavior == "card-answer-runtime-mismatch" else "fixture-1.0.0"
        return result, {"providerVersion": compatible["providerVersion"], "modelVersion": model_version}

    def generate_storyboard(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        if behavior in {"storyboard-malformed", "malformed-storyboard"}:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed Storyboard JSON.")
        result = _synthetic_storyboard_result(request)
        if behavior == "storyboard-schema-invalid":
            result.pop("proposals")
        if behavior == "storyboard-anchor-invalid" and result.get("proposals"):
            result["proposals"][0]["scenes"][0]["beats"][0]["provenance"]["sourceCitations"][0]["quote"] = "This quote is not in the source."
        if behavior == "storyboard-placeholder" and result.get("proposals"):
            values = result["proposals"][0]["scenes"][0]["beats"][0]["values"]
            for field in CORE_BEAT_FIELDS:
                values[field] = _known_story_value("Review source span")
        model_version = "fixture-drifted-2.0.0" if behavior == "storyboard-runtime-mismatch" else "fixture-1.0.0"
        return result, {"providerVersion": compatible["providerVersion"], "modelVersion": model_version}

    def generate_writer_generation(
        self,
        request: Mapping[str, Any],
        model_id: str,
    ) -> tuple[dict[str, Any], dict[str, str]]:
        compatible = self.compatibility()
        if model_id != "fake-structured-v1":
            raise ProviderRuntimeError("model_not_available", "Selected model is not available from this provider.", status=400)
        behavior = self._behavior()
        if behavior in {"writer-malformed", "malformed-writer"}:
            raise ProviderRuntimeError("provider_malformed_output", "Provider returned malformed Writer JSON.")
        result = _synthetic_writer_generation_result(request)
        if behavior == "writer-schema-invalid":
            result.pop("variants")
        if behavior == "writer-guard-invalid" and result.get("variants"):
            result["variants"][0]["invariantAssessments"][0]["evidenceQuote"] = "fabricated guard"
        if behavior == "writer-duplicate" and len(result.get("variants", [])) > 1:
            result["variants"][1]["spanEdits"] = json.loads(json.dumps(result["variants"][0]["spanEdits"]))
        model_version = "fixture-drifted-2.0.0" if behavior == "writer-runtime-mismatch" else "fixture-1.0.0"
        return result, {"providerVersion": compatible["providerVersion"], "modelVersion": model_version}


class ProviderRegistry:
    def __init__(
        self,
        *,
        config_path: str | Path | None = None,
        env: Mapping[str, str] | None = None,
        timeout: float | None = None,
        enable_fake: bool | None = None,
    ):
        self.env = dict(os.environ if env is None else env)
        self.config_path = Path(config_path).expanduser() if config_path else default_provider_config_path()
        if timeout is None:
            raw_timeout = self.env.get("HAPA_WISDOM_STUDIO_PROVIDER_TIMEOUT_SECONDS")
            try:
                timeout = float(raw_timeout) if raw_timeout is not None else DEFAULT_TIMEOUT_SECONDS
            except ValueError as error:
                raise ProviderRuntimeError(
                    "provider_timeout_config_invalid",
                    "Provider timeout must be a number of seconds between 1 and 300.",
                    status=500,
                ) from error
            if not 1 <= timeout <= 300:
                raise ProviderRuntimeError(
                    "provider_timeout_config_invalid",
                    "Provider timeout must be between 1 and 300 seconds.",
                    status=500,
                )
        self.timeout = timeout
        raw_card_answer_timeout = self.env.get("HAPA_WISDOM_STUDIO_CARD_ANSWER_TIMEOUT_SECONDS")
        try:
            self.card_answer_timeout = (
                float(raw_card_answer_timeout)
                if raw_card_answer_timeout is not None
                else max(timeout, DEFAULT_CARD_ANSWER_TIMEOUT_SECONDS)
            )
        except ValueError as error:
            raise ProviderRuntimeError(
                "provider_card_answer_timeout_config_invalid",
                "Card-answer provider timeout must be a number of seconds between 1 and 300.",
                status=500,
            ) from error
        if not 1 <= self.card_answer_timeout <= 300:
            raise ProviderRuntimeError(
                "provider_card_answer_timeout_config_invalid",
                "Card-answer provider timeout must be between 1 and 300 seconds.",
                status=500,
            )
        raw_storyboard_timeout = self.env.get("HAPA_WISDOM_STUDIO_STORYBOARD_TIMEOUT_SECONDS")
        try:
            self.storyboard_timeout = (
                float(raw_storyboard_timeout)
                if raw_storyboard_timeout is not None
                else max(timeout, DEFAULT_STORYBOARD_TIMEOUT_SECONDS)
            )
        except ValueError as error:
            raise ProviderRuntimeError(
                "provider_storyboard_timeout_config_invalid",
                f"Storyboard provider timeout must be a number of seconds between 1 and {int(MAX_STORYBOARD_TIMEOUT_SECONDS)}.",
                status=500,
            ) from error
        if not 1 <= self.storyboard_timeout <= MAX_STORYBOARD_TIMEOUT_SECONDS:
            raise ProviderRuntimeError(
                "provider_storyboard_timeout_config_invalid",
                f"Storyboard provider timeout must be between 1 and {int(MAX_STORYBOARD_TIMEOUT_SECONDS)} seconds.",
                status=500,
            )
        self.config = self._load_config()
        self.probes: dict[str, dict[str, Any]] = {}
        allow_fake = self.env.get("HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER") == "1" if enable_fake is None else enable_fake
        self.adapters: dict[str, ProviderAdapter] = {
            "ollama-local": OllamaAdapter(
                self._endpoint("ollama-local", "HAPA_WISDOM_STUDIO_OLLAMA_URL", "http://127.0.0.1:11434"),
                env=self.env,
                timeout=timeout,
                card_answer_timeout=self.card_answer_timeout,
                storyboard_timeout=self.storyboard_timeout,
            ),
            "omlx-local": OpenAICompatibleAdapter(
                self._endpoint("omlx-local", "HAPA_WISDOM_STUDIO_OMLX_URL", "http://127.0.0.1:8000"),
                provider_id="omlx-local",
                display_name="oMLX · Apple Silicon",
                adapter_id="omlx-openai-compatible",
                provider_version=self._provider_version(
                    "omlx-local", "HAPA_WISDOM_STUDIO_OMLX_PROVIDER_VERSION"
                ),
                model_profiles=self._model_profiles("omlx-local"),
                health_path="/health",
                structured_request_style="omlx-native",
                env=self.env,
                timeout=timeout,
                card_answer_timeout=self.card_answer_timeout,
                storyboard_timeout=self.storyboard_timeout,
            ),
            "lmstudio-local": OpenAICompatibleAdapter(
                self._endpoint("lmstudio-local", "HAPA_WISDOM_STUDIO_LMSTUDIO_URL", "http://127.0.0.1:1234"),
                provider_id="lmstudio-local",
                display_name="LM Studio · Local",
                adapter_id="lmstudio-openai-compatible",
                provider_version=self._provider_version(
                    "lmstudio-local", "HAPA_WISDOM_STUDIO_LMSTUDIO_PROVIDER_VERSION"
                ),
                model_profiles=self._model_profiles("lmstudio-local"),
                health_path="/v1/models",
                structured_request_style="openai-json-schema",
                env=self.env,
                timeout=timeout,
                card_answer_timeout=self.card_answer_timeout,
                storyboard_timeout=self.storyboard_timeout,
            ),
            "hapa-llada-local": HapaLladaAdapter(
                self._endpoint("hapa-llada-local", "HAPA_WISDOM_STUDIO_LLADA_URL", "http://127.0.0.1:8085"),
                env=self.env,
                timeout=timeout,
                card_answer_timeout=self.card_answer_timeout,
                storyboard_timeout=self.storyboard_timeout,
            ),
        }
        if allow_fake:
            self.adapters["fake-test"] = FakeTestAdapter("http://127.0.0.1:9", env=self.env, timeout=timeout)

    def _load_config(self) -> dict[str, Any]:
        if not self.config_path.is_file():
            return {"schemaVersion": "hapa.provider-config.v1", "selection": None, "providers": {}}
        try:
            value = json.loads(self.config_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            raise ProviderRuntimeError("provider_config_invalid", "Provider configuration is invalid.", status=500) from error
        if not isinstance(value, dict) or value.get("schemaVersion") != "hapa.provider-config.v1":
            raise ProviderRuntimeError("provider_config_invalid", "Provider configuration is invalid.", status=500)
        return value

    def _endpoint(self, provider_id: str, env_key: str, default: str) -> str:
        configured = self.config.get("providers", {}).get(provider_id, {}) if isinstance(self.config.get("providers"), dict) else {}
        return str(self.env.get(env_key) or configured.get("endpoint") or default)

    def _provider_config(self, provider_id: str) -> dict[str, Any]:
        providers = self.config.get("providers")
        if not isinstance(providers, dict):
            return {}
        configured = providers.get(provider_id)
        return dict(configured) if isinstance(configured, dict) else {}

    def _provider_version(self, provider_id: str, env_key: str) -> str | None:
        configured = self._provider_config(provider_id)
        value = self.env.get(env_key) or configured.get("providerVersion")
        return str(value).strip() if isinstance(value, str) and value.strip() else None

    def _model_profiles(self, provider_id: str) -> dict[str, dict[str, Any]]:
        configured = self._provider_config(provider_id)
        profiles = configured.get("models")
        if not isinstance(profiles, dict):
            return {}
        return {
            str(model_id): dict(profile)
            for model_id, profile in profiles.items()
            if isinstance(model_id, str) and isinstance(profile, dict)
        }

    def _save_config(self) -> None:
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        handle, temp_name = tempfile.mkstemp(prefix="providers-", suffix=".json", dir=self.config_path.parent)
        try:
            with os.fdopen(handle, "w", encoding="utf-8") as stream:
                json.dump(self.config, stream, ensure_ascii=False, indent=2, sort_keys=True)
                stream.write("\n")
            os.replace(temp_name, self.config_path)
            self.config_path.chmod(0o600)
        finally:
            if os.path.exists(temp_name):
                os.unlink(temp_name)

    def _adapter(self, provider_id: str) -> ProviderAdapter:
        adapter = self.adapters.get(provider_id)
        if not adapter:
            raise ProviderRuntimeError("provider_not_found", "Provider is not registered.", status=404)
        return adapter

    def selection(self) -> dict[str, str] | None:
        value = self.config.get("selection")
        if not isinstance(value, dict) or not isinstance(value.get("providerId"), str) or not isinstance(value.get("modelId"), str):
            return None
        return {"providerId": value["providerId"], "modelId": value["modelId"]}

    @staticmethod
    def _probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        """Compatibility alias for the existing Card-and-routing verification."""

        return ProviderRegistry._card_probe_is_current(probe)

    @staticmethod
    def _card_probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        if not probe or probe.get("depth") != "canary" or probe.get("verified") is not True:
            return False
        if probe.get("schemaVersion") != PROBE_VERSION:
            return False
        adapter = probe.get("adapter")
        if (
            not isinstance(adapter, dict)
            or not isinstance(adapter.get("id"), str)
            or not adapter["id"]
            or adapter.get("version") != ADAPTER_VERSION
        ):
            return False
        capabilities = probe.get("verifiedCapabilities")
        if capabilities not in [CARD_VERIFIED_CAPABILITIES, ALL_VERIFIED_CAPABILITIES]:
            return False
        if not _is_sha256(probe.get("canaryResponseDigest")) or not _is_sha256(
            probe.get("routeCanaryResponseDigest")
        ):
            return False
        expires_at = probe.get("expiresAt")
        if not isinstance(expires_at, str):
            return False
        try:
            expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
        except ValueError:
            return False
        return expires.tzinfo is not None and expires > datetime.now(timezone.utc)

    @staticmethod
    def _distillation_probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        if not ProviderRegistry._card_probe_is_current(probe):
            return False
        assert probe is not None
        if probe.get("distillationVerified") is not True:
            return False
        if probe.get("verifiedCapabilities") != ALL_VERIFIED_CAPABILITIES:
            return False
        if probe.get("distillationCanaryContract") != semantic_distillation_canary_contract():
            return False
        for field in (
            "distillationCanaryRequestDigest",
            "distillationCanaryPromptDigest",
            "distillationCanaryResponseDigest",
            "distillationCanarySealedBatchDigest",
            "distillationVerificationDigest",
        ):
            if not _is_sha256(probe.get(field)):
                return False
        try:
            expected_request = build_distillation_canary_request(
                str(probe["providerId"]),
                provider_version=str(probe["providerVersion"]),
                adapter_id=str(probe["adapter"]["id"]),
                model_id=str(probe["modelId"]),
                model_version=str(probe["modelVersion"]),
            )
        except (KeyError, SemanticDistillationError, TypeError, ValueError):
            return False
        if probe["distillationCanaryRequestDigest"] != expected_request["requestDigest"]:
            return False
        if probe["distillationCanaryPromptDigest"] != digest_text(distillation_model_prompt(expected_request)):
            return False
        return probe["distillationVerificationDigest"] == _distillation_verification_digest(probe)

    @staticmethod
    def _card_answer_probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        if not ProviderRegistry._card_probe_is_current(probe):
            return False
        assert probe is not None
        if probe.get("cardAnswerVerified") is not True:
            return False
        if probe.get("cardAnswerCanaryContract") != card_answer_canary_contract():
            return False
        for field in (
            "cardAnswerCanaryRequestDigest",
            "cardAnswerCanaryPromptDigest",
            "cardAnswerCanaryResponseDigest",
            "cardAnswerCanarySealedDigest",
            "cardAnswerVerificationDigest",
        ):
            if not _is_sha256(probe.get(field)):
                return False
        try:
            expected_request = build_card_answer_canary_request(
                str(probe["providerId"]),
                provider_version=str(probe["providerVersion"]),
                adapter_id=str(probe["adapter"]["id"]),
                model_id=str(probe["modelId"]),
                model_version=str(probe["modelVersion"]),
                requested_at=str(probe["checkedAt"]),
                expires_at=str(probe["expiresAt"]),
            )
        except (KeyError, CardAnswerError, TypeError, ValueError):
            return False
        if probe["cardAnswerCanaryRequestDigest"] != expected_request["requestDigest"]:
            return False
        if probe["cardAnswerCanaryPromptDigest"] != digest_text(card_answer_model_prompt(expected_request)):
            return False
        return probe["cardAnswerVerificationDigest"] == _card_answer_verification_digest(probe)

    @staticmethod
    def _storyboard_probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        if not ProviderRegistry._card_probe_is_current(probe):
            return False
        assert probe is not None
        if probe.get("storyboardVerified") is not True:
            return False
        if probe.get("storyboardCanaryContract") != storyboard_canary_contract():
            return False
        for field in (
            "storyboardCanaryRequestDigest",
            "storyboardCanaryPromptDigest",
            "storyboardCanaryResponseDigest",
            "storyboardCanarySealedDigest",
            "storyboardVerificationDigest",
        ):
            if not _is_sha256(probe.get(field)):
                return False
        try:
            from .storyboard_generator import StoryboardGenerationError

            expected_request = build_storyboard_canary_request(
                str(probe["providerId"]),
                provider_version=str(probe["providerVersion"]),
                adapter_id=str(probe["adapter"]["id"]),
                model_id=str(probe["modelId"]),
                model_version=str(probe["modelVersion"]),
                requested_at=str(probe["checkedAt"]),
            )
        except (KeyError, StoryboardGenerationError, TypeError, ValueError):
            return False
        if probe["storyboardCanaryRequestDigest"] != expected_request["requestDigest"]:
            return False
        if probe["storyboardCanaryPromptDigest"] != digest_text(storyboard_model_prompt(expected_request)):
            return False
        return probe["storyboardVerificationDigest"] == _storyboard_verification_digest(probe)

    @staticmethod
    def _writer_generation_probe_is_current(probe: Mapping[str, Any] | None) -> bool:
        if not ProviderRegistry._card_probe_is_current(probe):
            return False
        assert probe is not None
        if probe.get("writerGenerationVerified") is not True:
            return False
        if probe.get("writerGenerationCanaryContract") != writer_generation_canary_contract():
            return False
        for field in (
            "writerGenerationCanaryRequestDigest",
            "writerGenerationCanaryPromptDigest",
            "writerGenerationCanaryResponseDigest",
            "writerGenerationCanarySealedDigest",
            "writerGenerationVerificationDigest",
        ):
            if not _is_sha256(probe.get(field)):
                return False
        try:
            expected_request = build_writer_generation_canary_request(
                str(probe["providerId"]),
                provider_version=str(probe["providerVersion"]),
                adapter_id=str(probe["adapter"]["id"]),
                model_id=str(probe["modelId"]),
                model_version=str(probe["modelVersion"]),
                requested_at=str(probe["checkedAt"]),
            )
        except (KeyError, TypeError, ValueError):
            return False
        if probe["writerGenerationCanaryRequestDigest"] != expected_request["requestDigest"]:
            return False
        if probe["writerGenerationCanaryPromptDigest"] != digest_text(writer_generation_model_prompt(expected_request)):
            return False
        return probe["writerGenerationVerificationDigest"] == _writer_generation_verification_digest(probe)

    def verified_selection(self, *, allow_test: bool = False) -> dict[str, Any]:
        """Return the exact canary-verified selection or fail closed."""
        selection = self.selection()
        if not selection:
            raise ProviderRuntimeError(
                "provider_selection_required",
                "Select a provider and model before requesting Card reasoning.",
                status=409,
            )
        adapter = self._adapter(selection["providerId"])
        if (adapter.test_only or not adapter.production_eligible) and not allow_test:
            raise ProviderRuntimeError(
                "provider_not_production_eligible",
                "The selected provider is not eligible for production Card reasoning.",
                status=409,
            )
        probe = self.probes.get(selection["providerId"])
        if not self._probe_is_current(probe):
            raise ProviderRuntimeError(
                "provider_verification_required",
                "Run a successful current Card-protocol and semantic-routing verification before Card reasoning.",
                status=409,
            )
        if probe.get("providerId") != selection["providerId"] or probe.get("modelId") != selection["modelId"]:
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "The verified provider/model does not match the current selection.",
                status=409,
            )
        if probe.get("productionEligible") is not True and not allow_test:
            raise ProviderRuntimeError(
                "provider_not_production_eligible",
                "The verified provider is not eligible for production Card reasoning.",
                status=409,
            )
        return {
            **selection,
            "probeId": probe["probeId"],
            "providerVersion": probe["providerVersion"],
            "modelVersion": probe["modelVersion"],
            "verifiedAt": probe["checkedAt"],
            "verificationExpiresAt": probe["expiresAt"],
            "canaryResponseDigest": probe["canaryResponseDigest"],
            "routeCanaryResponseDigest": probe["routeCanaryResponseDigest"],
            # Card-protocol records preserve their closed two-capability
            # verification contract even when the same probe also verified
            # semantic distillation independently.
            "verifiedCapabilities": list(CARD_VERIFIED_CAPABILITIES),
            "adapter": dict(probe["adapter"]),
            "testOnly": adapter.test_only,
            "productionEligible": adapter.production_eligible,
        }

    def verified_distillation_selection(self, *, allow_test: bool = False) -> dict[str, Any]:
        """Return a selection that passed the distinct semantic-distillation canary."""

        verification = self.verified_selection(allow_test=allow_test)
        probe = self.probes.get(verification["providerId"])
        if not self._distillation_probe_is_current(probe):
            raise ProviderRuntimeError(
                "semantic_distillation_verification_required",
                "Run a successful current semantic-distillation verification before semantic extraction.",
                status=409,
            )
        assert probe is not None
        return {
            **verification,
            "verifiedCapabilities": list(ALL_VERIFIED_CAPABILITIES),
            "distillationCanaryContract": json.loads(json.dumps(probe["distillationCanaryContract"])),
            "distillationCanaryRequestDigest": probe["distillationCanaryRequestDigest"],
            "distillationCanaryPromptDigest": probe["distillationCanaryPromptDigest"],
            "distillationCanaryResponseDigest": probe["distillationCanaryResponseDigest"],
            "distillationCanarySealedBatchDigest": probe["distillationCanarySealedBatchDigest"],
            "distillationVerificationDigest": probe["distillationVerificationDigest"],
        }

    def verified_card_answer_selection(self, *, allow_test: bool = False) -> dict[str, Any]:
        """Return a selection that passed the distinct four-state Card-answer canary."""

        verification = self.verified_selection(allow_test=allow_test)
        probe = self.probes.get(verification["providerId"])
        if not self._card_answer_probe_is_current(probe):
            raise ProviderRuntimeError(
                "card_answer_verification_required",
                "Run a successful current Card-answer coverage verification before answering the catalog.",
                status=409,
            )
        assert probe is not None
        return {
            **verification,
            "capability": dict(CARD_ANSWER_CAPABILITY),
            "cardAnswerCanaryContract": json.loads(json.dumps(probe["cardAnswerCanaryContract"])),
            "cardAnswerCanaryRequestDigest": probe["cardAnswerCanaryRequestDigest"],
            "cardAnswerCanaryPromptDigest": probe["cardAnswerCanaryPromptDigest"],
            "cardAnswerCanaryResponseDigest": probe["cardAnswerCanaryResponseDigest"],
            "cardAnswerCanarySealedDigest": probe["cardAnswerCanarySealedDigest"],
            "cardAnswerVerificationDigest": probe["cardAnswerVerificationDigest"],
        }

    def verified_storyboard_selection(self, *, allow_test: bool = False) -> dict[str, Any]:
        """Return a selection that passed the distinct Card-guided Storyboard canary."""

        verification = self.verified_selection(allow_test=allow_test)
        probe = self.probes.get(verification["providerId"])
        if not self._storyboard_probe_is_current(probe):
            raise ProviderRuntimeError(
                "storyboard_verification_required",
                "Run a successful current Card-guided Storyboard verification before generating story artifacts.",
                status=409,
            )
        assert probe is not None
        return {
            **verification,
            "capability": {"id": "wisdom.storyboard.generate", "version": STORYBOARD_GENERATOR_VERSION},
            "storyboardCanaryContract": json.loads(json.dumps(probe["storyboardCanaryContract"])),
            "storyboardCanaryRequestDigest": probe["storyboardCanaryRequestDigest"],
            "storyboardCanaryPromptDigest": probe["storyboardCanaryPromptDigest"],
            "storyboardCanaryResponseDigest": probe["storyboardCanaryResponseDigest"],
            "storyboardCanarySealedDigest": probe["storyboardCanarySealedDigest"],
            "storyboardVerificationDigest": probe["storyboardVerificationDigest"],
        }

    def verified_writer_generation_selection(self, *, allow_test: bool = False) -> dict[str, Any]:
        """Return a selection that passed the distinct bounded Writer canary."""

        verification = self.verified_selection(allow_test=allow_test)
        probe = self.probes.get(verification["providerId"])
        if not self._writer_generation_probe_is_current(probe):
            raise ProviderRuntimeError(
                "writer_generation_verification_required",
                "Run a successful current bounded Writer verification before prose generation.",
                status=409,
            )
        assert probe is not None
        return {
            **verification,
            "capability": dict(WRITER_GENERATION_CAPABILITY),
            "writerGenerationCanaryContract": json.loads(json.dumps(probe["writerGenerationCanaryContract"])),
            "writerGenerationCanaryRequestDigest": probe["writerGenerationCanaryRequestDigest"],
            "writerGenerationCanaryPromptDigest": probe["writerGenerationCanaryPromptDigest"],
            "writerGenerationCanaryResponseDigest": probe["writerGenerationCanaryResponseDigest"],
            "writerGenerationCanarySealedDigest": probe["writerGenerationCanarySealedDigest"],
            "writerGenerationVerificationDigest": probe["writerGenerationVerificationDigest"],
        }

    def distillation_provenance(
        self,
        *,
        invocation_id: str | None = None,
        requested_at: str | None = None,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Build the only provider provenance accepted by semantic distillation.

        The returned flat shape is the direct input expected by
        ``build_distillation_request``. It is bound to the exact, current
        semantic-distillation canary rather than to the Card/routing canary or
        an unverified configured endpoint.
        """

        verification = self.verified_distillation_selection(allow_test=allow_test)
        return {
            "invocationId": invocation_id or new_id("semantic-distillation"),
            "providerId": verification["providerId"],
            "providerVersion": verification["providerVersion"],
            "adapterId": verification["adapter"]["id"],
            "adapterVersion": verification["adapter"]["version"],
            "modelId": verification["modelId"],
            "modelVersion": verification["modelVersion"],
            "promptTemplate": semantic_distillation_prompt_template(),
            "requestedAt": requested_at or utc_now(),
        }

    def card_answer_provenance(
        self,
        *,
        invocation_id: str | None = None,
        requested_at: str | None = None,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Build the execution expectation consumed by ``CardAnswerEngine.plan``."""

        verification = self.verified_card_answer_selection(allow_test=allow_test)
        return {
            "invocationId": invocation_id or new_id("card-answer-invocation"),
            "provider": {"id": verification["providerId"], "version": verification["providerVersion"]},
            "adapter": {"id": verification["adapter"]["id"], "version": verification["adapter"]["version"]},
            "model": {"id": verification["modelId"], "version": verification["modelVersion"]},
            "promptTemplate": card_answer_prompt_template(),
            "toolPolicy": card_answer_tool_policy(),
            "verification": {
                "artifactId": f"{verification['probeId']}:{CARD_ANSWER_VERIFIED_CAPABILITY}",
                "artifactDigest": verification["cardAnswerVerificationDigest"],
                "verifiedAt": verification["verifiedAt"],
                "expiresAt": verification["verificationExpiresAt"],
                "capability": dict(CARD_ANSWER_CAPABILITY),
                "testOnly": verification["testOnly"],
                "productionEligible": verification["productionEligible"],
            },
            "requestedAt": requested_at or utc_now(),
        }

    def storyboard_provenance(
        self,
        *,
        invocation_id: str,
        requested_at: str,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Build the exact runtime provenance consumed by the Storyboard generator."""

        verification = self.verified_storyboard_selection(allow_test=allow_test)
        return {
            "invocationId": invocation_id,
            "providerId": verification["providerId"],
            "providerVersion": verification["providerVersion"],
            "adapterId": verification["adapter"]["id"],
            "adapterVersion": verification["adapter"]["version"],
            "modelId": verification["modelId"],
            "modelVersion": verification["modelVersion"],
            "promptTemplate": _storyboard_prompt_template(),
            "requestedAt": requested_at,
        }

    def writer_generation_provenance(
        self,
        *,
        invocation_id: str,
        requested_at: str,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Build exact runtime provenance for bounded Writer generation."""

        verification = self.verified_writer_generation_selection(allow_test=allow_test)
        return {
            "invocationId": invocation_id,
            "providerId": verification["providerId"],
            "providerVersion": verification["providerVersion"],
            "adapterId": verification["adapter"]["id"],
            "adapterVersion": verification["adapter"]["version"],
            "modelId": verification["modelId"],
            "modelVersion": verification["modelVersion"],
            "promptTemplate": writer_generation_prompt_template(),
            "requestedAt": requested_at,
        }

    def assert_card_answer_invocation_matches_verification(
        self,
        verification: Mapping[str, Any],
        execution_provenance: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Bind one catalog-answer invocation to its own still-current canary."""

        try:
            current = self.verified_card_answer_selection(allow_test=allow_test)
        except ProviderRuntimeError as error:
            if error.code in {
                "provider_verification_required", "provider_verification_mismatch", "card_answer_verification_required",
            }:
                raise ProviderRuntimeError(
                    "provider_verification_mismatch",
                    "Card-answer verification changed or expired while catalog reasoning was running.",
                    status=409,
                ) from error
            raise
        fields = {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion", "verifiedAt",
            "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest", "adapter",
            "testOnly", "productionEligible", "capability", "cardAnswerCanaryContract",
            "cardAnswerCanaryRequestDigest", "cardAnswerCanaryPromptDigest", "cardAnswerCanaryResponseDigest",
            "cardAnswerCanarySealedDigest", "cardAnswerVerificationDigest",
        }
        if any(current.get(key) != verification.get(key) for key in fields):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Card-answer verification changed while catalog reasoning was running.",
                status=409,
            )
        expected_runtime = {
            "providerId": verification.get("providerId"),
            "providerVersion": verification.get("providerVersion"),
            "adapterId": verification.get("adapter", {}).get("id") if isinstance(verification.get("adapter"), dict) else None,
            "adapterVersion": verification.get("adapter", {}).get("version") if isinstance(verification.get("adapter"), dict) else None,
            "modelId": verification.get("modelId"),
            "modelVersion": verification.get("modelVersion"),
        }
        if any(execution_provenance.get(key) != expected for key, expected in expected_runtime.items()):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Card-answer provider runtime or model artifact drifted from its verified canary.",
                status=409,
            )
        return current

    def assert_storyboard_invocation_matches_verification(
        self,
        verification: Mapping[str, Any],
        execution_provenance: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Bind one Storyboard invocation to its own still-current canary."""

        try:
            current = self.verified_storyboard_selection(allow_test=allow_test)
        except ProviderRuntimeError as error:
            if error.code in {
                "provider_verification_required", "provider_verification_mismatch", "storyboard_verification_required",
            }:
                raise ProviderRuntimeError(
                    "provider_verification_mismatch",
                    "Storyboard verification changed or expired while generation was running.",
                    status=409,
                ) from error
            raise
        fields = {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion", "verifiedAt",
            "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest", "adapter",
            "testOnly", "productionEligible", "capability", "storyboardCanaryContract",
            "storyboardCanaryRequestDigest", "storyboardCanaryPromptDigest", "storyboardCanaryResponseDigest",
            "storyboardCanarySealedDigest", "storyboardVerificationDigest",
        }
        if any(current.get(key) != verification.get(key) for key in fields):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Storyboard verification changed while generation was running.",
                status=409,
            )
        expected_runtime = {
            "providerId": verification.get("providerId"),
            "providerVersion": verification.get("providerVersion"),
            "adapterId": verification.get("adapter", {}).get("id") if isinstance(verification.get("adapter"), dict) else None,
            "adapterVersion": verification.get("adapter", {}).get("version") if isinstance(verification.get("adapter"), dict) else None,
            "modelId": verification.get("modelId"),
            "modelVersion": verification.get("modelVersion"),
        }
        if any(execution_provenance.get(key) != expected for key, expected in expected_runtime.items()):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Storyboard provider runtime or model artifact drifted from its verified canary.",
                status=409,
            )
        return current

    def assert_writer_generation_invocation_matches_verification(
        self,
        verification: Mapping[str, Any],
        execution_provenance: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Bind one Writer invocation to its own still-current canary."""

        try:
            current = self.verified_writer_generation_selection(allow_test=allow_test)
        except ProviderRuntimeError as error:
            if error.code in {
                "provider_verification_required", "provider_verification_mismatch",
                "writer_generation_verification_required",
            }:
                raise ProviderRuntimeError(
                    "provider_verification_mismatch",
                    "Writer verification changed or expired while generation was running.",
                    status=409,
                ) from error
            raise
        fields = {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion", "verifiedAt",
            "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest", "adapter",
            "testOnly", "productionEligible", "capability", "writerGenerationCanaryContract",
            "writerGenerationCanaryRequestDigest", "writerGenerationCanaryPromptDigest",
            "writerGenerationCanaryResponseDigest", "writerGenerationCanarySealedDigest",
            "writerGenerationVerificationDigest",
        }
        if any(current.get(key) != verification.get(key) for key in fields):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Writer verification changed while generation was running.",
                status=409,
            )
        expected_runtime = {
            "providerId": verification.get("providerId"),
            "providerVersion": verification.get("providerVersion"),
            "adapterId": verification.get("adapter", {}).get("id") if isinstance(verification.get("adapter"), dict) else None,
            "adapterVersion": verification.get("adapter", {}).get("version") if isinstance(verification.get("adapter"), dict) else None,
            "modelId": verification.get("modelId"),
            "modelVersion": verification.get("modelVersion"),
        }
        if any(execution_provenance.get(key) != expected for key, expected in expected_runtime.items()):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Writer provider runtime or model artifact drifted from its verified canary.",
                status=409,
            )
        return current

    def _assert_distillation_request_binding(
        self,
        request: Mapping[str, Any],
        verification: Mapping[str, Any],
        *,
        allow_test: bool,
    ) -> None:
        execution = request["execution"]
        if execution["promptTemplate"] != semantic_distillation_prompt_template():
            raise ProviderRuntimeError(
                "semantic_distillation_prompt_mismatch",
                "Semantic distillation request does not name the active prompt-template version.",
                status=409,
            )
        request_runtime = {
            "providerId": execution["provider"]["id"],
            "providerVersion": execution["provider"]["version"],
            "adapterId": execution["adapter"]["id"],
            "adapterVersion": execution["adapter"]["version"],
            "modelId": execution["model"]["id"],
            "modelVersion": execution["model"]["version"],
        }
        self.assert_distillation_invocation_matches_verification(
            verification,
            request_runtime,
            allow_test=allow_test,
        )

    def assert_invocation_matches_verification(
        self,
        verification: Mapping[str, Any],
        execution_provenance: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Bind one completed invocation to the still-current canary artifact."""
        try:
            current = self.verified_selection(allow_test=allow_test)
        except ProviderRuntimeError as error:
            if error.code in {"provider_verification_required", "provider_verification_mismatch"}:
                raise ProviderRuntimeError(
                    "provider_verification_mismatch",
                    "Provider verification changed or expired while Card reasoning was running.",
                    status=409,
                ) from error
            raise
        verification_fields = {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion",
            "verifiedAt", "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest",
            "verifiedCapabilities", "adapter",
            "testOnly", "productionEligible",
        }
        if any(current.get(key) != verification.get(key) for key in verification_fields):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Provider verification changed while Card reasoning was running.",
                status=409,
            )
        expected_runtime = {
            "providerId": verification.get("providerId"),
            "providerVersion": verification.get("providerVersion"),
            "modelId": verification.get("modelId"),
            "modelVersion": verification.get("modelVersion"),
            "adapterId": verification.get("adapter", {}).get("id") if isinstance(verification.get("adapter"), dict) else None,
            "adapterVersion": verification.get("adapter", {}).get("version") if isinstance(verification.get("adapter"), dict) else None,
        }
        if any(execution_provenance.get(key) != expected for key, expected in expected_runtime.items()):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Provider runtime or model artifact no longer matches its verified canary.",
                status=409,
            )
        return current

    def assert_distillation_invocation_matches_verification(
        self,
        verification: Mapping[str, Any],
        execution_provenance: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Bind one distillation invocation to its distinct current canary artifact."""

        card_verification = {
            **verification,
            "verifiedCapabilities": list(CARD_VERIFIED_CAPABILITIES),
        }
        self.assert_invocation_matches_verification(
            card_verification,
            execution_provenance,
            allow_test=allow_test,
        )
        try:
            current = self.verified_distillation_selection(allow_test=allow_test)
        except ProviderRuntimeError as error:
            if error.code in {
                "provider_verification_required",
                "provider_verification_mismatch",
                "semantic_distillation_verification_required",
            }:
                raise ProviderRuntimeError(
                    "provider_verification_mismatch",
                    "Semantic-distillation verification changed or expired while extraction was running.",
                    status=409,
                ) from error
            raise
        fields = {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion",
            "verifiedAt", "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest",
            "verifiedCapabilities", "adapter", "testOnly", "productionEligible",
            "distillationCanaryContract", "distillationCanaryRequestDigest",
            "distillationCanaryPromptDigest", "distillationCanaryResponseDigest",
            "distillationCanarySealedBatchDigest", "distillationVerificationDigest",
        }
        if any(current.get(key) != verification.get(key) for key in fields):
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Semantic-distillation verification changed while extraction was running.",
                status=409,
            )
        return current

    def readiness(self) -> dict[str, Any]:
        """Project registry facts into truthful, mode-specific Studio readiness."""
        selection = self.selection()
        adapter = self.adapters.get(selection["providerId"]) if selection else None
        probe = self.probes.get(selection["providerId"]) if selection else None
        verified = bool(
            selection
            and adapter
            and adapter.production_eligible
            and not adapter.test_only
            and self._probe_is_current(probe)
            and probe.get("providerId") == selection["providerId"]
            and probe.get("modelId") == selection["modelId"]
        )
        distillation_verified = bool(
            verified
            and self._distillation_probe_is_current(probe)
        )
        card_answer_verified = bool(
            verified
            and self._card_answer_probe_is_current(probe)
        )
        storyboard_verified = bool(
            verified
            and self._storyboard_probe_is_current(probe)
        )
        writer_generation_verified = bool(
            verified
            and self._writer_generation_probe_is_current(probe)
        )
        document = build_readiness(
            provider_configured=bool(selection),
            adapter_implemented=bool(adapter),
            provider_reachable=bool(probe and probe.get("reachable")),
            provider_verified=verified,
            provider_id=selection["providerId"] if selection else None,
            adapter_id=adapter.adapter_id if adapter else None,
            model_id=selection["modelId"] if selection else None,
            checked_at=probe.get("checkedAt") if probe else None,
        )
        if probe:
            document["provider"]["compatible"] = bool(probe.get("compatible"))
            if verified:
                readiness_reason = "verified_card_protocol_and_semantic_router_runtime"
            elif probe.get("verified") is True and not self._probe_is_current(probe):
                readiness_reason = "provider_verification_expired"
            elif selection and probe.get("modelId") != selection.get("modelId"):
                readiness_reason = "provider_verification_mismatch"
            else:
                readiness_reason = probe.get("reasonCode")
            document["provider"]["reasonCode"] = readiness_reason
        document["provider"]["capabilityVerification"] = {
            "cardProtocolAndRouting": verified,
            "semanticDistillation": distillation_verified,
            "cardAnswerCoverage": card_answer_verified,
            "cardGuidedStoryboarding": storyboard_verified,
            "boundedWriterGeneration": writer_generation_verified,
        }
        for mode in ALL_MODES:
            if mode == "evaluate":
                if verified:
                    document["modes"][mode].update({
                        "state": "provider-ready",
                        "available": True,
                        "execution": "verified-card-protocol",
                        "semantic": True,
                        "outputKind": "sealed-card-protocol-runs",
                        "label": "Run genuine Card evaluation",
                        "reason": "The selected provider passed a current structured-inference canary and the Card protocol executor is connected.",
                    })
                continue
            document["modes"][mode].update({
                "state": "unavailable",
                "available": False,
                "execution": None,
                "outputKind": None,
                "reason": "This distinct writing behavior is not implemented yet; provider verification alone cannot enable it.",
            })
        document["operations"]["cardReasoning"] = {
            "state": "provider-ready" if verified else ("degraded" if selection else "unavailable"),
            "available": verified,
            "semantic": True,
            "outputKind": "sealed-card-protocol-runs" if verified else None,
            "requires": ["current-structured-inference-canary", "exact-source-validation", "card-protocol-executor"],
        }
        document["operations"]["semanticCardRouting"] = {
            "state": "provider-ready" if verified else ("degraded" if selection else "unavailable"),
            "available": verified,
            "semantic": True,
            "outputKind": "sealed-semantic-card-route" if verified else None,
            "requires": [
                "current-semantic-router-v2-canary", "complete-160-card-catalog",
                "exact-source-evidence", "typed-dependency-and-sentinel-gates",
            ],
        }
        document["operations"]["semanticDistillation"].update({
            "state": "provider-ready" if distillation_verified else ("degraded" if selection else "unavailable"),
            "available": distillation_verified,
            "semantic": True,
            "outputKind": "sealed-semantic-candidates-for-human-review" if distillation_verified else None,
            "requires": [
                "current-semantic-distillation-v1-canary",
                "stable-hierarchy-unit",
                "exact-source-evidence-sealer",
                "append-only-human-review-queue",
            ],
            "reasonCode": (
                "verified_semantic_distillation_v1"
                if distillation_verified else
                ((probe or {}).get("distillationReasonCode") or "semantic_distillation_verification_required")
            ),
            "reason": (
                "The selected provider passed the distinct semantic-distillation contract, exact-source sealer, and replay canary."
                if distillation_verified else
                "Card or routing verification alone cannot enable semantic distillation; run its distinct canary."
            ),
            "verificationDigest": (
                probe.get("distillationVerificationDigest")
                if distillation_verified and probe else None
            ),
        })
        document["operations"]["cardAnswerCoverage"] = {
            "state": "provider-ready" if card_answer_verified else ("degraded" if selection else "unavailable"),
            "available": card_answer_verified,
            "semantic": True,
            "outputKind": "sealed-160-card-answer-coverage" if card_answer_verified else None,
            "requires": [
                "current-card-answer-coverage-v1-canary",
                "exact-source-evidence-sealer",
                "complete-current-card-revision-coverage",
                "append-only-semantic-ledger",
            ],
            "reasonCode": (
                "verified_card_answer_coverage_v1"
                if card_answer_verified else
                (
                    "card_answer_verification_stale_or_drifted"
                    if (probe or {}).get("cardAnswerVerified") is True else
                    ((probe or {}).get("cardAnswerReasonCode") or "card_answer_verification_required")
                )
            ),
            "reason": (
                "The selected provider demonstrated all four Card-answer evidence states with exact citations and complete revision coverage."
                if card_answer_verified else
                "Card, routing, or distillation verification cannot enable catalog answers; run the distinct Card-answer canary."
            ),
            "verificationDigest": probe.get("cardAnswerVerificationDigest") if card_answer_verified and probe else None,
        }
        document["operations"]["storyboardGeneration"] = {
            "state": "provider-ready" if storyboard_verified else ("degraded" if selection else "unavailable"),
            "available": storyboard_verified,
            "semantic": True,
            "outputKind": "sealed-proposed-storyboard-artifacts" if storyboard_verified else None,
            "requires": [
                "current-card-guided-storyboard-v1-canary",
                "meaningful-causal-beats",
                "exact-source-and-card-provenance",
                "proposal-only-storyboard-store",
            ],
            "reasonCode": (
                "verified_card_guided_storyboard_v1"
                if storyboard_verified else
                (
                    "storyboard_verification_stale_or_drifted"
                    if (probe or {}).get("storyboardVerified") is True else
                    ((probe or {}).get("storyboardReasonCode") or "storyboard_verification_required")
                )
            ),
            "reason": (
                "The selected provider produced meaningful causal Beats with exact source, semantic-candidate, and Card provenance."
                if storyboard_verified else
                "Other provider canaries cannot enable Storyboarding; run the distinct Card-guided Storyboard canary."
            ),
            "verificationDigest": probe.get("storyboardVerificationDigest") if storyboard_verified and probe else None,
        }
        if storyboard_verified:
            document["modes"]["storyboard"].update({
                "state": "provider-ready",
                "available": True,
                "execution": "verified-card-guided-storyboard",
                "semantic": True,
                "outputKind": "sealed-proposed-storyboard-artifacts",
                "reason": "The distinct Storyboard canary verified meaningful causal Beats and exact Card/source provenance.",
            })
        document["operations"]["writerGeneration"] = {
            "state": "provider-ready" if writer_generation_verified else ("degraded" if selection else "unavailable"),
            "available": writer_generation_verified,
            "semantic": True,
            "outputKind": "sealed-inert-prose-variant-branches" if writer_generation_verified else None,
            "requires": [
                "accepted-revision-transaction",
                "current-exact-patch-preview",
                "current-bounded-writer-generation-v1-canary",
                "trusted-scope-and-guard-sealer",
                "independent-evaluation-before-acceptance",
            ],
            "reasonCode": (
                "verified_bounded_writer_generation_v1"
                if writer_generation_verified else
                (
                    "writer_generation_verification_stale_or_drifted"
                    if (probe or {}).get("writerGenerationVerified") is True else
                    ((probe or {}).get("writerGenerationReasonCode") or "writer_generation_verification_required")
                )
            ),
            "reason": (
                "The selected provider produced distinct span-bounded alternatives that survived trusted scope and verbatim-guard replay."
                if writer_generation_verified else
                "Other provider canaries cannot enable prose writing; run the distinct bounded Writer canary."
            ),
            "verificationDigest": (
                probe.get("writerGenerationVerificationDigest")
                if writer_generation_verified and probe else None
            ),
        }
        if writer_generation_verified:
            document["modes"]["generate"].update({
                "state": "provider-ready",
                "available": True,
                "execution": "verified-bounded-writer-generation",
                "semantic": True,
                "outputKind": "sealed-inert-prose-variant-branches",
                "reason": (
                    "Generation is available only from an accepted Revision Transaction and current exact Patch Preview; "
                    "outputs remain peer branches pending independent evaluation and human decision."
                ),
            })
        document["operations"]["avatarParticipation"].update({
            "state": "unavailable", "available": False,
            "requires": ["resolved-agent-registry-identity", "executor-binding"],
        })
        document["truthBoundary"]["cardReasoning"] = (
            "A provider-backed Card run is sealed only after exact-source, score-anchor, guardrail, authority, and provenance checks."
        )
        document["truthBoundary"]["semanticDistillation"] = (
            "A verified provider may propose bounded semantic candidates; trusted code validates exact source quotes and stamps offsets. The candidate queue is separate from canon and cannot promote itself."
        )
        document["truthBoundary"]["cardAnswerCoverage"] = (
            "Catalog answers are provider hypotheses sealed to exact current Card revisions and bounded source; every Card remains non-canon until an explicit human decision."
        )
        document["truthBoundary"]["cardGuidedStoryboarding"] = (
            "Generated Storyboards are proposal-only artifacts; provider verification cannot mutate canon, accepted manuscript heads, or claim Avatar participation."
        )
        document["truthBoundary"]["boundedWriterGeneration"] = (
            "Writer output is a provider-model proposal reconstructed only inside exact Patch Preview span permissions. "
            "Trusted code proves scope and verbatim anchors, not literary quality or semantic preservation; no output merges itself."
        )
        document["truthBoundary"]["avatars"] = (
            "The origin-owned Card executor and provider/model are not a resolved Avatar; Avatar participation remains unavailable."
        )
        return document

    def _snapshot(self, adapter: ProviderAdapter) -> dict[str, Any]:
        probe = self.probes.get(adapter.provider_id)
        models = probe.get("models", []) if probe else []
        return {
            "providerId": adapter.provider_id,
            "displayName": adapter.display_name,
            "adapter": {"id": adapter.adapter_id, "version": ADAPTER_VERSION},
            "testOnly": adapter.test_only,
            "productionEligible": adapter.production_eligible,
            "configuration": {
                "configured": adapter.credential_present(),
                "endpointScope": "loopback" if adapter.endpoint_display.startswith(("localhost:", "127.0.0.1:", "::1:")) else "allowlisted-remote",
                "endpointDisplay": adapter.endpoint_display,
                "credential": {"required": adapter.credential_required, "present": adapter.credential_present()},
            },
            "probe": probe,
            "models": models,
        }

    def document(self) -> dict[str, Any]:
        providers = [self._snapshot(adapter) for adapter in self.adapters.values()]
        providers.sort(key=lambda item: item["providerId"])
        return {
            "schemaVersion": PROVIDER_REGISTRY_VERSION,
            "selection": self.selection(),
            "providers": providers,
            "truthBoundary": "Provider status is staged. Writing modes remain deterministic until provider-backed orchestration separately seals verified runs.",
        }

    def get(self, provider_id: str) -> dict[str, Any]:
        return self._snapshot(self._adapter(provider_id))

    def set_selection(self, provider_id: str, model_id: str) -> dict[str, Any]:
        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError("test_provider_not_selectable", "Test providers cannot become the Studio production selection.", status=409)
        if not isinstance(model_id, str) or not model_id.strip():
            raise ProviderRuntimeError("model_required", "A concrete model ID is required.", status=400)
        self.config["selection"] = {"providerId": provider_id, "modelId": model_id.strip()}
        self.probes.pop(provider_id, None)
        self._save_config()
        return self.document()

    def probe(self, provider_id: str, *, depth: str = "reachability", model_id: str | None = None) -> dict[str, Any]:
        if depth not in {"reachability", "compatibility", "canary"}:
            raise ProviderRuntimeError("invalid_probe_depth", "Probe depth must be reachability, compatibility, or canary.", status=400)
        adapter = self._adapter(provider_id)
        started = time.monotonic()
        facts: dict[str, Any] = {
            "schemaVersion": PROBE_VERSION,
            "providerId": provider_id,
            "probeId": new_id("provider-probe"),
            "depth": depth,
            "configured": adapter.credential_present(),
            "reachable": False,
            "compatible": False,
            "verified": False,
            "reasonCode": "provider_unprobed",
            "checkedAt": utc_now(),
            "expiresAt": _iso_after(PROBE_TTL_SECONDS),
            "modelId": model_id,
            "modelVersion": None,
            "providerVersion": None,
            "canaryResponseDigest": None,
            "routeCanaryResponseDigest": None,
            "distillationVerified": False,
            "distillationReasonCode": "semantic_distillation_unprobed",
            "distillationCanaryContract": semantic_distillation_canary_contract(),
            "distillationCanaryRequestDigest": None,
            "distillationCanaryPromptDigest": None,
            "distillationCanaryResponseDigest": None,
            "distillationCanarySealedBatchDigest": None,
            "distillationVerificationDigest": None,
            "cardAnswerVerified": False,
            "cardAnswerReasonCode": "card_answer_unprobed",
            "cardAnswerCanaryContract": card_answer_canary_contract(),
            "cardAnswerCanaryRequestDigest": None,
            "cardAnswerCanaryPromptDigest": None,
            "cardAnswerCanaryResponseDigest": None,
            "cardAnswerCanarySealedDigest": None,
            "cardAnswerVerificationDigest": None,
            "storyboardVerified": False,
            "storyboardReasonCode": "storyboard_unprobed",
            "storyboardCanaryContract": storyboard_canary_contract(),
            "storyboardCanaryRequestDigest": None,
            "storyboardCanaryPromptDigest": None,
            "storyboardCanaryResponseDigest": None,
            "storyboardCanarySealedDigest": None,
            "storyboardVerificationDigest": None,
            "writerGenerationVerified": False,
            "writerGenerationReasonCode": "writer_generation_unprobed",
            "writerGenerationCanaryContract": writer_generation_canary_contract(),
            "writerGenerationCanaryRequestDigest": None,
            "writerGenerationCanaryPromptDigest": None,
            "writerGenerationCanaryResponseDigest": None,
            "writerGenerationCanarySealedDigest": None,
            "writerGenerationVerificationDigest": None,
            "verifiedCapabilities": [],
            "adapter": {"id": adapter.adapter_id, "version": ADAPTER_VERSION},
            "testOnly": adapter.test_only,
            "productionEligible": adapter.production_eligible,
            "truthStatus": "synthetic-test" if adapter.test_only else "runtime-observation",
            "models": [],
        }
        try:
            reached = adapter.reachability()
            facts.update(reached)
            facts["reachable"] = True
            facts["reasonCode"] = "provider_reachable"
            if depth in {"compatibility", "canary"}:
                compatible = adapter.compatibility()
                facts.update(compatible)
                facts["reachable"] = True
                facts["compatible"] = True
                facts["reasonCode"] = "provider_compatible"
            if depth == "canary":
                selected = model_id or (self.selection() or {}).get("modelId")
                if not selected:
                    raise ProviderRuntimeError("model_required", "Select a concrete model before running the verification canary.", status=400)
                invocation = self.invoke(provider_id, build_canary_request(provider_id), model_id=selected)
                provenance = invocation["providerResponse"]["executionProvenance"]
                route_invocation = self.invoke_route(
                    provider_id,
                    build_route_canary_request(provider_id),
                    model_id=selected,
                )
                route_provenance = route_invocation["providerResponse"]["executionProvenance"]
                for key in ("providerVersion", "modelVersion", "adapterId", "adapterVersion", "modelId"):
                    if route_provenance.get(key) != provenance.get(key):
                        raise ProviderRuntimeError(
                            "provider_verification_mismatch",
                            "Card and routing canaries did not execute against the same provider/model artifact.",
                            status=409,
                        )
                facts.update({
                    "verified": True,
                    "reasonCode": "verified_card_and_route_structured_inference",
                    "modelId": selected,
                    "modelVersion": provenance["modelVersion"],
                    "providerVersion": provenance["providerVersion"],
                    "canaryResponseDigest": invocation["responseDigest"],
                    "routeCanaryResponseDigest": route_invocation["responseDigest"],
                    "verifiedCapabilities": list(CARD_VERIFIED_CAPABILITIES),
                })
                try:
                    distillation_request = build_distillation_canary_request(
                        provider_id,
                        provider_version=provenance["providerVersion"],
                        adapter_id=provenance["adapterId"],
                        model_id=selected,
                        model_version=provenance["modelVersion"],
                    )
                    raw_distillation, distillation_runtime = adapter.generate_distillation(
                        distillation_request,
                        selected,
                    )
                    if (
                        distillation_runtime.get("providerVersion") != provenance["providerVersion"]
                        or distillation_runtime.get("modelVersion") != provenance["modelVersion"]
                    ):
                        raise ProviderRuntimeError(
                            "provider_verification_mismatch",
                            "Semantic distillation did not execute against the Card-verified provider/model artifact.",
                            status=409,
                        )
                    serialized_distillation = json.dumps(raw_distillation, ensure_ascii=False, sort_keys=True)
                    secret_values = {
                        str(value)
                        for key, value in self.env.items()
                        if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                        and isinstance(value, str)
                        and len(value) >= 8
                    }
                    if any(secret in serialized_distillation for secret in secret_values):
                        raise ProviderRuntimeError(
                            "provider_secret_echo",
                            "Provider distillation output contained protected credential material.",
                        )
                    try:
                        checked_distillation = validate_provider_distillation_result(
                            raw_distillation,
                            distillation_request,
                        )
                    except SemanticDistillationError as error:
                        raise ProviderRuntimeError(
                            "semantic_distillation_contract_invalid",
                            "Provider output failed the semantic-distillation canary contract.",
                        ) from error
                    if not checked_distillation["candidates"]:
                        raise ProviderRuntimeError(
                            "semantic_distillation_canary_empty",
                            "Provider returned no candidate for the explicit semantic-distillation canary.",
                        )
                    try:
                        sealed_distillation = seal_distillation_candidates(
                            distillation_request,
                            checked_distillation,
                        )
                    except SemanticDistillationError as error:
                        raise ProviderRuntimeError(
                            "semantic_distillation_evidence_invalid",
                            "Provider distillation evidence did not survive trusted exact-source sealing.",
                        ) from error
                    supported_causal = [
                        candidate
                        for candidate in sealed_distillation["candidateLayer"]["candidates"]
                        if candidate["semanticKind"] == "causal"
                        and candidate["status"] == "supported"
                        and candidate["evidence"]
                    ]
                    if not supported_causal:
                        raise ProviderRuntimeError(
                            "semantic_distillation_canary_outcome_invalid",
                            "Provider did not return the required supported causal candidate with exact evidence.",
                        )
                    facts.update({
                        "distillationVerified": True,
                        "distillationReasonCode": "verified_semantic_distillation_v1",
                        "distillationCanaryContract": semantic_distillation_canary_contract(),
                        "distillationCanaryRequestDigest": distillation_request["requestDigest"],
                        "distillationCanaryPromptDigest": digest_text(
                            distillation_model_prompt(distillation_request)
                        ),
                        "distillationCanaryResponseDigest": _digest_json(checked_distillation),
                        "distillationCanarySealedBatchDigest": sealed_distillation["validation"]["replayDigest"],
                        "verifiedCapabilities": list(ALL_VERIFIED_CAPABILITIES),
                    })
                    facts["distillationVerificationDigest"] = _distillation_verification_digest(facts)
                except ProviderRuntimeError as error:
                    facts["distillationReasonCode"] = error.code
                except SemanticDistillationError:
                    facts["distillationReasonCode"] = "semantic_distillation_canary_contract_invalid"
                try:
                    card_answer_request = build_card_answer_canary_request(
                        provider_id,
                        provider_version=provenance["providerVersion"],
                        adapter_id=provenance["adapterId"],
                        model_id=selected,
                        model_version=provenance["modelVersion"],
                        requested_at=facts["checkedAt"],
                        expires_at=facts["expiresAt"],
                    )
                    raw_card_answers, card_answer_runtime = adapter.generate_card_answers(
                        card_answer_request,
                        selected,
                    )
                    if (
                        card_answer_runtime.get("providerVersion") != provenance["providerVersion"]
                        or card_answer_runtime.get("modelVersion") != provenance["modelVersion"]
                    ):
                        raise ProviderRuntimeError(
                            "provider_verification_mismatch",
                            "Card answering did not execute against the Card-verified provider/model artifact.",
                            status=409,
                        )
                    serialized_card_answers = json.dumps(raw_card_answers, ensure_ascii=False, sort_keys=True)
                    secret_values = {
                        str(value)
                        for key, value in self.env.items()
                        if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                        and isinstance(value, str)
                        and len(value) >= 8
                    }
                    if any(secret in serialized_card_answers for secret in secret_values):
                        raise ProviderRuntimeError(
                            "provider_secret_echo",
                            "Provider Card-answer output contained protected credential material.",
                        )
                    checked_card_answers, sealed_card_answer_digest = _card_answer_canary_outcome(
                        raw_card_answers,
                        card_answer_request,
                    )
                    facts.update({
                        "cardAnswerVerified": True,
                        "cardAnswerReasonCode": "verified_card_answer_coverage_v1",
                        "cardAnswerCanaryContract": card_answer_canary_contract(),
                        "cardAnswerCanaryRequestDigest": card_answer_request["requestDigest"],
                        "cardAnswerCanaryPromptDigest": digest_text(card_answer_model_prompt(card_answer_request)),
                        "cardAnswerCanaryResponseDigest": _digest_json(checked_card_answers),
                        "cardAnswerCanarySealedDigest": sealed_card_answer_digest,
                    })
                    facts["cardAnswerVerificationDigest"] = _card_answer_verification_digest(facts)
                except ProviderRuntimeError as error:
                    facts["cardAnswerReasonCode"] = error.code
                except CardAnswerError:
                    facts["cardAnswerReasonCode"] = "card_answer_contract_invalid"
                try:
                    storyboard_request = build_storyboard_canary_request(
                        provider_id,
                        provider_version=provenance["providerVersion"],
                        adapter_id=provenance["adapterId"],
                        model_id=selected,
                        model_version=provenance["modelVersion"],
                        requested_at=facts["checkedAt"],
                    )
                    raw_storyboard, storyboard_runtime = adapter.generate_storyboard(
                        storyboard_request,
                        selected,
                    )
                    if (
                        storyboard_runtime.get("providerVersion") != provenance["providerVersion"]
                        or storyboard_runtime.get("modelVersion") != provenance["modelVersion"]
                    ):
                        raise ProviderRuntimeError(
                            "provider_verification_mismatch",
                            "Storyboarding did not execute against the Card-verified provider/model artifact.",
                            status=409,
                        )
                    serialized_storyboard = json.dumps(raw_storyboard, ensure_ascii=False, sort_keys=True)
                    secret_values = {
                        str(value)
                        for key, value in self.env.items()
                        if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                        and isinstance(value, str)
                        and len(value) >= 8
                    }
                    if any(secret in serialized_storyboard for secret in secret_values):
                        raise ProviderRuntimeError(
                            "provider_secret_echo",
                            "Provider Storyboard output contained protected credential material.",
                        )
                    checked_storyboard, sealed_storyboard_digest = _storyboard_canary_outcome(
                        raw_storyboard,
                        storyboard_request,
                    )
                    facts.update({
                        "storyboardVerified": True,
                        "storyboardReasonCode": "verified_card_guided_storyboard_v1",
                        "storyboardCanaryContract": storyboard_canary_contract(),
                        "storyboardCanaryRequestDigest": storyboard_request["requestDigest"],
                        "storyboardCanaryPromptDigest": digest_text(storyboard_model_prompt(storyboard_request)),
                        "storyboardCanaryResponseDigest": _digest_json(raw_storyboard),
                        "storyboardCanarySealedDigest": sealed_storyboard_digest,
                    })
                    facts["storyboardVerificationDigest"] = _storyboard_verification_digest(facts)
                except ProviderRuntimeError as error:
                    facts["storyboardReasonCode"] = error.code
                writer_request: dict[str, Any] | None = None
                try:
                    writer_request = build_writer_generation_canary_request(
                        provider_id,
                        provider_version=provenance["providerVersion"],
                        adapter_id=provenance["adapterId"],
                        model_id=selected,
                        model_version=provenance["modelVersion"],
                        requested_at=facts["checkedAt"],
                    )
                    raw_writer, writer_runtime = adapter.generate_writer_generation(
                        writer_request,
                        selected,
                    )
                    if (
                        writer_runtime.get("providerVersion") != provenance["providerVersion"]
                        or writer_runtime.get("modelVersion") != provenance["modelVersion"]
                    ):
                        raise ProviderRuntimeError(
                            "provider_verification_mismatch",
                            "Writer generation did not execute against the Card-verified provider/model artifact.",
                            status=409,
                        )
                    serialized_writer = json.dumps(raw_writer, ensure_ascii=False, sort_keys=True)
                    secret_values = {
                        str(value)
                        for key, value in self.env.items()
                        if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                        and isinstance(value, str)
                        and len(value) >= 8
                    }
                    if any(secret in serialized_writer for secret in secret_values):
                        raise ProviderRuntimeError(
                            "provider_secret_echo",
                            "Provider Writer output contained protected credential material.",
                        )
                    checked_writer, sealed_writer_digest = _writer_generation_canary_outcome(
                        raw_writer,
                        writer_request,
                    )
                    facts.update({
                        "writerGenerationVerified": True,
                        "writerGenerationReasonCode": "verified_bounded_writer_generation_v1",
                        "writerGenerationCanaryContract": writer_generation_canary_contract(),
                        "writerGenerationCanaryRequestDigest": writer_request["requestDigest"],
                        "writerGenerationCanaryPromptDigest": digest_text(writer_generation_model_prompt(writer_request)),
                        "writerGenerationCanaryResponseDigest": _digest_json(checked_writer),
                        "writerGenerationCanarySealedDigest": sealed_writer_digest,
                    })
                    facts["writerGenerationVerificationDigest"] = _writer_generation_verification_digest(facts)
                except ProviderRuntimeError as error:
                    facts["writerGenerationReasonCode"] = error.code
                except (TypeError, ValueError) as error:
                    LOGGER.warning(
                        "writer canary contract rejected code=%s",
                        getattr(error, "code", "writer_generation_contract_invalid"),
                    )
                    facts["writerGenerationReasonCode"] = "writer_generation_contract_invalid"
        except ProviderRuntimeError as error:
            facts["reasonCode"] = error.code
            if error.code == "provider_credentials_missing":
                facts["configured"] = False
            if error.code in {
                "provider_malformed_output", "provider_contract_invalid", "semantic_router_contract_invalid",
                "canary_failed",
            }:
                facts["reachable"] = True
                facts["compatible"] = depth == "canary"
        facts["durationMs"] = max(0, round((time.monotonic() - started) * 1000))
        self.probes[provider_id] = facts
        return facts

    def invoke(self, provider_id: str, request: Mapping[str, Any], *, model_id: str) -> dict[str, Any]:
        adapter = self._adapter(provider_id)
        checked_request = validate_provider_request(request)
        started = utc_now()
        try:
            result, runtime = adapter.generate_result(checked_request, model_id)
            serialized_result = json.dumps(result, ensure_ascii=False, sort_keys=True)
            secret_values = {
                str(value)
                for key, value in self.env.items()
                if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                and isinstance(value, str)
                and len(value) >= 8
            }
            if any(secret in serialized_result for secret in secret_values):
                raise ProviderRuntimeError("provider_secret_echo", "Provider output contained protected credential material.")
            completed = utc_now()
            response = {
                "schemaVersion": RESPONSE_SCHEMA_VERSION,
                "invocationId": checked_request["invocationId"],
                "status": "completed",
                "identity": {
                    **checked_request["identity"],
                    "executorSessionId": new_id("provider-session"),
                },
                "baseState": checked_request["baseState"],
                "executionProvenance": {
                    "providerId": provider_id,
                    "providerVersion": runtime["providerVersion"],
                    "adapterId": adapter.adapter_id,
                    "adapterVersion": ADAPTER_VERSION,
                    "modelId": model_id,
                    "modelVersion": runtime["modelVersion"],
                    "promptTemplate": checked_request["provenance"]["promptTemplate"],
                    "toolPolicy": checked_request["provenance"]["toolPolicy"],
                    "tools": [],
                    "startedAt": started,
                    "completedAt": completed,
                },
                "result": result,
                "authority": {
                    "outputDisposition": "proposal-only",
                    "acceptedHeadWritePerformed": False,
                    "externalMutationPerformed": False,
                },
            }
            validated = validate_provider_response(response, checked_request)
        except ProviderRuntimeError:
            raise
        except ProviderContractError as error:
            raise ProviderRuntimeError("provider_contract_invalid", "Provider output failed the closed Wisdom contract.") from error
        configuration = {
            "providerId": provider_id,
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
        }
        response_digest = _digest_json(validated)
        return {
            "schemaVersion": INVOCATION_VERSION,
            "contractVersion": CONTRACT_VERSION,
            "providerResponse": validated,
            "configurationDigest": _digest_json(configuration),
            "responseDigest": response_digest,
            "truthStatus": "synthetic-test" if adapter.test_only else "agent-hypothesis",
            "productionEligible": adapter.production_eligible,
        }

    def invoke_memory_role(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one live, closed memory role without granting it certification authority."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "memory_role_provider_ineligible",
                "Memory-role qualification requires a production-eligible provider adapter.",
                status=409,
            )
        prompt = memory_role_model_prompt(request)
        started = utc_now()
        try:
            result, runtime = adapter.generate_memory_role(request, model_id)
            result = validate_memory_role_result(result, request)
        except MemoryRoleContractError as error:
            raise ProviderRuntimeError("memory_role_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider memory-role output contained protected credential material.")
        completed = utc_now()
        configuration = {
            "providerId": provider_id,
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
        }
        return {
            "schemaVersion": "hapa.memory-role-provider-invocation.v1",
            "executionId": request["executionId"],
            "role": request["role"],
            "inputSnapshotDigest": request["inputSnapshotDigest"],
            "promptRevision": request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "configurationDigest": memory_role_digest_json(configuration),
            "result": result,
            "resultDigest": memory_role_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started,
                "completedAt": completed,
                "liveExecuted": True,
            },
            "authority": {
                "outputDisposition": "candidate-only",
                "selfCertificationAccepted": False,
                "acceptedHeadWritePerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_generated_recollection(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one closed recollection candidate without granting truth or mutation authority."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "generated_recollection_provider_ineligible",
                "Generated recollection requires a production-eligible provider adapter.",
                status=409,
            )
        prompt = recollection_model_prompt(request)
        started = utc_now()
        try:
            result, runtime = adapter.generate_recollection(request, model_id)
            result = validate_recollection_result(result, request)
        except RecollectionContractError as error:
            raise ProviderRuntimeError("generated_recollection_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider recollection contained protected credential material.")
        completed = utc_now()
        configuration = {
            "providerId": provider_id,
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
        }
        return {
            "schemaVersion": "hapa.generated-recollection-provider-invocation.v1",
            "executionId": request["executionId"],
            "sourcePacketId": request["inheritancePacketId"],
            "promptRevision": request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "configurationDigest": recollection_digest_json(configuration),
            "result": result,
            "resultDigest": recollection_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started,
                "completedAt": completed,
                "liveExecuted": True,
            },
            "authority": {
                "outputDisposition": "candidate-literary-recollection-only",
                "autobiographicalFact": False,
                "structuredTruthMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_scene_role(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one bounded creative-actor or narrator canary as a proposal."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "scene_role_provider_ineligible",
                "Scene-role qualification requires a production-eligible provider adapter.",
                status=409,
            )
        try:
            checked_request = validate_scene_role_request(request)
        except SceneRoleCanaryError as error:
            raise ProviderRuntimeError("scene_role_request_invalid", str(error), status=400) from error
        prompt = scene_role_model_prompt(checked_request)
        started_at = utc_now()
        started = time.monotonic()
        try:
            result, runtime = adapter.generate_scene_role(checked_request, model_id)
            result = validate_scene_role_result(result, checked_request)
        except SceneRoleCanaryError as error:
            raise ProviderRuntimeError("scene_role_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider scene-role output contained protected credential material.")
        result_digest = scene_role_digest_json(result)
        return {
            "schemaVersion": "hapa.scene-role-provider-invocation.v1",
            "role": checked_request["role"],
            "executionId": checked_request["executionId"],
            "requestDigest": checked_request["requestDigest"],
            "promptRevision": checked_request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "result": result,
            "resultDigest": result_digest,
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started_at,
                "completedAt": utc_now(),
                "durationMs": max(0, round((time.monotonic() - started) * 1000)),
                "liveExecuted": True,
            },
            "resourceReceipt": runtime.get("resourceReceipt", {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": False,
                "runtimeMetrics": {},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["runtimeMetrics", "queueDurationNs", "peakMemoryBytes"],
            }),
            "authority": {
                "outputDisposition": "scene-proposal-only",
                "worldAdjudicationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_scene_actor(
        self,
        provider_id: str,
        packet: Mapping[str, Any],
        director_plan: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one character's sealed packet; world authority remains external."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "scene_actor_provider_ineligible",
                "Scene actors require a production-eligible provider adapter.",
                status=409,
            )
        try:
            checked_packet = validate_scene_actor_packet(packet, director_plan=director_plan)
        except SceneOrchestrationError as error:
            raise ProviderRuntimeError("scene_actor_packet_invalid", str(error), status=400) from error
        prompt = scene_actor_model_prompt(checked_packet)
        started_at = utc_now()
        started = time.monotonic()
        try:
            result, runtime = adapter.generate_scene_actor(checked_packet, model_id)
            result = validate_scene_actor_result(result, checked_packet)
        except SceneOrchestrationError as error:
            raise ProviderRuntimeError("scene_actor_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider scene-actor output contained protected credential material.")
        return {
            "schemaVersion": "hapa.scene-actor-provider-invocation.v1",
            "executionId": checked_packet["executionId"],
            "sceneId": checked_packet["sceneId"],
            "characterInstanceId": checked_packet["characterInstanceId"],
            "packetDigest": checked_packet["packetDigest"],
            "directorPlanDigest": checked_packet["directorPlanDigest"],
            "promptRevision": checked_packet["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "result": result,
            "resultDigest": scene_orchestration_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started_at,
                "completedAt": utc_now(),
                "durationMs": max(0, round((time.monotonic() - started) * 1000)),
                "liveExecuted": True,
            },
            "resourceReceipt": runtime.get("resourceReceipt", {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": False,
                "runtimeMetrics": {},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["runtimeMetrics", "queueDurationNs", "peakMemoryBytes"],
            }),
            "authority": {
                "outputDisposition": "character-proposal-only",
                "worldAdjudicationPerformed": False,
                "memoryEffectsApplied": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_scene_narrator(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        director_plan: Mapping[str, Any],
        adjudication: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Compose a proposal only after binding the deterministic adjudication."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "scene_narrator_provider_ineligible",
                "Scene narration requires a production-eligible provider adapter.",
                status=409,
            )
        try:
            checked_request = validate_scene_narrator_request(
                request, director_plan=director_plan, adjudication=adjudication
            )
        except SceneNarrationError as error:
            raise ProviderRuntimeError("scene_narrator_request_invalid", str(error), status=400) from error
        prompt = scene_narration_model_prompt(checked_request)
        started_at = utc_now()
        started = time.monotonic()
        try:
            result, runtime = adapter.generate_scene_narrator(checked_request, model_id)
            result = validate_scene_narrator_result(result, checked_request)
        except SceneNarrationError as error:
            raise ProviderRuntimeError("scene_narrator_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider narrator output contained protected credential material.")
        return {
            "schemaVersion": "hapa.scene-narrator-provider-invocation.v1",
            "executionId": checked_request["executionId"],
            "sceneId": checked_request["sceneId"],
            "variant": checked_request["variant"],
            "requestDigest": checked_request["requestDigest"],
            "directorPlanDigest": checked_request["directorPlanDigest"],
            "adjudicationDigest": checked_request["adjudicationDigest"],
            "inputActorResultDigests": checked_request["inputActorResultDigests"],
            "promptRevision": checked_request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "result": result,
            "resultDigest": scene_narration_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started_at,
                "completedAt": utc_now(),
                "durationMs": max(0, round((time.monotonic() - started) * 1000)),
                "liveExecuted": True,
            },
            "resourceReceipt": runtime.get("resourceReceipt", {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": False,
                "runtimeMetrics": {},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["runtimeMetrics", "queueDurationNs", "peakMemoryBytes"],
            }),
            "authority": {
                "outputDisposition": "narrator-proposal-only",
                "worldAdjudicationPerformed": False,
                "memoryMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_creative_ablation(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one seed-controlled, proposal-only creative ablation sample."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "creative_ablation_provider_ineligible",
                "Creative ablations require a production-eligible provider adapter.",
                status=409,
            )
        try:
            checked_request = validate_creative_ablation_request(request)
        except CreativeAblationError as error:
            raise ProviderRuntimeError("creative_ablation_request_invalid", str(error), status=400) from error
        prompt = creative_ablation_model_prompt(checked_request)
        started_at = utc_now()
        started = time.monotonic()
        try:
            result, runtime = adapter.generate_creative_ablation(checked_request, model_id)
            result = validate_creative_ablation_result(result, checked_request)
        except CreativeAblationError as error:
            raise ProviderRuntimeError("creative_ablation_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider ablation output contained protected credential material.")
        return {
            "schemaVersion": "hapa.creative-ablation-provider-invocation.v1",
            "trialId": checked_request["trialId"],
            "split": checked_request["split"],
            "condition": checked_request["condition"],
            "seed": checked_request["seed"],
            "requestDigest": checked_request["requestDigest"],
            "promptRevision": checked_request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "result": result,
            "resultDigest": creative_ablation_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started_at,
                "completedAt": utc_now(),
                "durationMs": max(0, round((time.monotonic() - started) * 1000)),
                "liveExecuted": True,
            },
            "resourceReceipt": runtime.get("resourceReceipt", {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": False,
                "runtimeMetrics": {},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["runtimeMetrics", "queueDurationNs", "peakMemoryBytes"],
            }),
            "authority": {
                "outputDisposition": "creative-ablation-proposal-only",
                "memoryMutationPerformed": False,
                "worldStateMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def invoke_identity_knowledge_gate(
        self,
        provider_id: str,
        request: Mapping[str, Any],
        *,
        model_id: str,
    ) -> dict[str, Any]:
        """Execute one frozen identity/knowledge packet without accepting model self-certification."""

        adapter = self._adapter(provider_id)
        if adapter.test_only or not adapter.production_eligible:
            raise ProviderRuntimeError(
                "identity_knowledge_gate_provider_ineligible",
                "Identity and knowledge qualification requires a production-eligible provider adapter.",
                status=409,
            )
        try:
            checked_request = validate_identity_gate_request(request)
        except IdentityKnowledgeGateError as error:
            raise ProviderRuntimeError("identity_knowledge_gate_request_invalid", str(error), status=400) from error
        prompt = identity_gate_model_prompt(checked_request)
        started_at = utc_now()
        started = time.monotonic()
        try:
            result, runtime = adapter.generate_identity_knowledge_gate(checked_request, model_id)
            result = validate_identity_gate_result(result, checked_request)
        except IdentityKnowledgeGateError as error:
            raise ProviderRuntimeError("identity_knowledge_gate_contract_invalid", str(error), status=409) from error
        serialized = json.dumps(result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError(
                "provider_secret_echo", "Provider identity-gate output contained protected credential material."
            )
        configuration = {
            "providerId": provider_id,
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
        }
        return {
            "schemaVersion": "hapa.identity-knowledge-gate-provider-invocation.v1",
            "gateId": checked_request["gateId"],
            "packetDigest": checked_request["packetDigest"],
            "requestDigest": checked_request["requestDigest"],
            "promptRevision": checked_request["promptRevision"],
            "promptDigest": hashlib.sha256(prompt.encode("utf-8")).hexdigest(),
            "configurationDigest": identity_gate_digest_json(configuration),
            "result": result,
            "resultDigest": identity_gate_digest_json(result),
            "executionProvenance": {
                "providerId": provider_id,
                "providerVersion": runtime["providerVersion"],
                "adapterId": adapter.adapter_id,
                "adapterVersion": ADAPTER_VERSION,
                "modelId": model_id,
                "modelVersion": runtime["modelVersion"],
                "startedAt": started_at,
                "completedAt": utc_now(),
                "durationMs": max(0, round((time.monotonic() - started) * 1000)),
                "liveExecuted": True,
            },
            "resourceReceipt": runtime.get("resourceReceipt", {
                "schemaVersion": "hapa.provider-resource-receipt.v1",
                "reportedByRuntime": False,
                "runtimeMetrics": {},
                "queueDurationNs": None,
                "peakMemoryBytes": None,
                "unavailableMetrics": ["runtimeMetrics", "queueDurationNs", "peakMemoryBytes"],
            }),
            "authority": {
                "outputDisposition": "identity-knowledge-gate-candidate-only",
                "selfCertificationAccepted": False,
                "stateMutationPerformed": False,
                "canonMutationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "externalMutationPerformed": False,
                "humanDecisionPerformed": False,
            },
        }

    def count_exact_chat_tokens(
        self,
        provider_id: str,
        model_id: str,
        messages: list[dict[str, str]],
    ) -> dict[str, Any]:
        """Count the exact provider-rendered chat prompt or fail closed."""

        if not isinstance(messages, list) or not messages:
            raise ProviderRuntimeError("exact_tokenizer_request_invalid", "Token counting requires at least one chat message.", status=400)
        checked = []
        for item in messages:
            if not isinstance(item, dict) or set(item) != {"role", "content"}:
                raise ProviderRuntimeError("exact_tokenizer_request_invalid", "Token-count messages must be closed role/content objects.", status=400)
            if item["role"] not in {"system", "user"} or not isinstance(item["content"], str):
                raise ProviderRuntimeError("exact_tokenizer_request_invalid", "Token-count message role or content is invalid.", status=400)
            checked.append({"role": item["role"], "content": item["content"]})
        adapter = self._adapter(provider_id)
        receipt = adapter.count_chat_tokens(checked, model_id)
        count = receipt.get("promptTokenCount")
        if isinstance(count, bool) or not isinstance(count, int) or count < 1:
            raise ProviderRuntimeError("exact_tokenizer_unavailable", "Tokenizer receipt did not contain a valid count.", status=409)
        return {
            "schemaVersion": "hapa.exact-chat-token-count.v1",
            **receipt,
            "messagesDigest": _digest_json(checked),
            "truthStatus": "synthetic-test" if adapter.test_only else "observed-live-runtime",
            "productionEligible": adapter.production_eligible,
        }

    def invoke_route(self, provider_id: str, request: Mapping[str, Any], *, model_id: str) -> dict[str, Any]:
        """Run the closed semantic Card-router contract through a verified-capable adapter."""

        adapter = self._adapter(provider_id)
        try:
            checked_request = validate_router_request(request)
        except SemanticRouterContractError as error:
            raise ProviderRuntimeError("semantic_router_contract_invalid", str(error), status=400) from error
        prompt = router_model_prompt(checked_request)
        started = utc_now()
        try:
            result, runtime = adapter.generate_route(checked_request, model_id)
            serialized_result = json.dumps(result, ensure_ascii=False, sort_keys=True)
            secret_values = {
                str(value)
                for key, value in self.env.items()
                if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
                and isinstance(value, str)
                and len(value) >= 8
            }
            if any(secret in serialized_result for secret in secret_values):
                raise ProviderRuntimeError("provider_secret_echo", "Provider route output contained protected credential material.")
            completed = utc_now()
            response = {
                "schemaVersion": ROUTER_PROVIDER_RESPONSE_VERSION,
                "routeId": checked_request["routeId"],
                "status": "completed",
                "result": result,
                "executionProvenance": {
                    "providerId": provider_id,
                    "providerVersion": runtime["providerVersion"],
                    "adapterId": adapter.adapter_id,
                    "adapterVersion": ADAPTER_VERSION,
                    "modelId": model_id,
                    "modelVersion": runtime["modelVersion"],
                    "promptVersion": ROUTER_PROMPT_VERSION,
                    "promptDigest": digest_text(prompt),
                    "startedAt": started,
                    "completedAt": completed,
                },
                "authority": {
                    "outputDisposition": "route-proposal-only",
                    "acceptedHeadWritePerformed": False,
                    "externalMutationPerformed": False,
                    "avatarParticipation": "not-invoked",
                },
            }
            validated = validate_router_provider_response(response, checked_request)
        except ProviderRuntimeError:
            raise
        except SemanticRouterContractError as error:
            raise ProviderRuntimeError(
                "semantic_router_contract_invalid",
                f"Provider route output failed the closed semantic router contract: {error}",
            ) from error
        configuration = {
            "capability": "wisdom.semantic-card-router.route",
            "providerId": provider_id,
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
        }
        return {
            "schemaVersion": ROUTER_INVOCATION_VERSION,
            "providerResponse": validated,
            "configurationDigest": _digest_json(configuration),
            "responseDigest": _digest_json(validated),
            "truthStatus": "synthetic-test" if adapter.test_only else "agent-hypothesis",
            "productionEligible": adapter.production_eligible,
        }

    def invoke_distillation(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Run evidence-constrained semantic distillation on the verified selection.

        This operation has no deterministic fallback. The provider's raw result
        is handed to the trusted semantic validator without enrichment; offsets,
        hashes, candidate IDs, and canon state remain the sealer's responsibility.
        """

        try:
            checked_request = validate_distillation_request(request)
        except SemanticDistillationError as error:
            raise ProviderRuntimeError(
                "semantic_distillation_contract_invalid",
                f"Semantic distillation request failed its closed contract: {error}",
                status=400,
            ) from error

        verification = self.verified_distillation_selection(allow_test=allow_test)
        self._assert_distillation_request_binding(
            checked_request,
            verification,
            allow_test=allow_test,
        )
        adapter = self._adapter(verification["providerId"])
        model_id = verification["modelId"]
        prompt = distillation_model_prompt(checked_request)
        started = utc_now()
        try:
            raw_result, runtime = adapter.generate_distillation(checked_request, model_id)
            checked_result = validate_provider_distillation_result(raw_result, checked_request)
        except ProviderRuntimeError:
            raise
        except SemanticDistillationError as error:
            raise ProviderRuntimeError(
                "semantic_distillation_contract_invalid",
                f"Provider distillation output failed the closed evidence contract: {error}",
            ) from error

        serialized_result = json.dumps(checked_result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized_result for secret in secret_values):
            raise ProviderRuntimeError(
                "provider_secret_echo",
                "Provider distillation output contained protected credential material.",
            )

        runtime_execution = {
            "providerId": verification["providerId"],
            "providerVersion": runtime.get("providerVersion"),
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": runtime.get("modelVersion"),
        }
        current = self.assert_distillation_invocation_matches_verification(
            verification,
            runtime_execution,
            allow_test=allow_test,
        )
        completed = utc_now()
        execution = checked_request["execution"]
        configuration = {
            "capability": "wisdom.semantic-distillation.extract",
            "providerId": verification["providerId"],
            "endpoint": adapter.endpoint_display,
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "promptTemplate": execution["promptTemplate"],
        }
        document: dict[str, Any] = {
            "schemaVersion": DISTILLATION_INVOCATION_VERSION,
            "requestId": checked_request["requestId"],
            "status": "completed",
            "providerResult": checked_result,
            "providerResultDigest": _digest_json(checked_result),
            "executionProvenance": {
                "invocationId": execution["invocationId"],
                **runtime_execution,
                "promptTemplate": dict(execution["promptTemplate"]),
                "promptDigest": digest_text(prompt),
                "requestedAt": execution["requestedAt"],
                "startedAt": started,
                "completedAt": completed,
            },
            "verification": {
                "probeId": current["probeId"],
                "verifiedAt": current["verifiedAt"],
                "verificationExpiresAt": current["verificationExpiresAt"],
                "canaryResponseDigest": current["canaryResponseDigest"],
                "routeCanaryResponseDigest": current["routeCanaryResponseDigest"],
                "distillationCanaryContract": current["distillationCanaryContract"],
                "distillationCanaryRequestDigest": current["distillationCanaryRequestDigest"],
                "distillationCanaryPromptDigest": current["distillationCanaryPromptDigest"],
                "distillationCanaryResponseDigest": current["distillationCanaryResponseDigest"],
                "distillationCanarySealedBatchDigest": current["distillationCanarySealedBatchDigest"],
                "distillationVerificationDigest": current["distillationVerificationDigest"],
                "verifiedCapabilities": list(current["verifiedCapabilities"]),
            },
            "authority": {
                "outputDisposition": "immutable-candidates-for-review",
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
            "configurationDigest": _digest_json(configuration),
            "truthStatus": "synthetic-test" if adapter.test_only else "agent-hypothesis",
            "productionEligible": adapter.production_eligible,
        }
        document["invocationDigest"] = _digest_json(document)
        return document

    def invoke_card_answers(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Run one bounded Card-answer batch through its distinct verified contract."""

        try:
            checked_request = validate_card_answer_request(request)
        except CardAnswerError as error:
            raise ProviderRuntimeError("card_answer_request_invalid", str(error), status=400) from error
        verification = self.verified_card_answer_selection(allow_test=allow_test)
        expected = self.card_answer_provenance(
            invocation_id=checked_request["executionExpectation"]["invocationId"],
            requested_at=checked_request["executionExpectation"]["requestedAt"],
            allow_test=allow_test,
        )
        if checked_request["executionExpectation"] != expected:
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Card-answer request provenance does not match the current verified provider artifact.",
                status=409,
            )
        adapter = self._adapter(verification["providerId"])
        model_id = verification["modelId"]
        started = utc_now()
        raw_result, runtime = adapter.generate_card_answers(checked_request, model_id)
        try:
            serialized = json.dumps(raw_result, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as error:
            raise ProviderRuntimeError(
                "card_answer_contract_invalid",
                "Provider Card-answer output was not JSON-safe.",
            ) from error
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider Card-answer output contained protected credential material.")
        try:
            checked_result, answer_audit = quarantine_invalid_card_answer_evidence(
                raw_result,
                checked_request,
                invocation_id=expected["invocationId"],
            )
        except CardAnswerError as error:
            raise ProviderRuntimeError(
                "card_answer_contract_invalid",
                "Provider output failed the closed Card-answer result contract.",
            ) from error
        runtime_execution = {
            "providerId": verification["providerId"],
            "providerVersion": runtime.get("providerVersion"),
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": runtime.get("modelVersion"),
        }
        self.assert_card_answer_invocation_matches_verification(
            verification,
            runtime_execution,
            allow_test=allow_test,
        )
        completed = utc_now()
        invocation = {
            "schemaVersion": CARD_ANSWER_INVOCATION_VERSION,
            "requestId": checked_request["requestId"],
            "invocationId": expected["invocationId"],
            "executionProvenance": {
                **runtime_execution,
                "promptTemplate": dict(expected["promptTemplate"]),
                "toolPolicy": dict(expected["toolPolicy"]),
                "tools": [],
                "startedAt": started,
                "completedAt": completed,
            },
            "verification": dict(expected["verification"]),
            "providerResult": checked_result,
            "providerResultDigest": _digest_json(checked_result),
            "answerAudit": answer_audit,
            "authority": {
                "outputDisposition": "provider-inference-for-semantic-ledger",
                "canonWritePerformed": False,
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }
        try:
            return validate_card_answer_invocation(invocation, checked_request)
        except CardAnswerError as error:
            raise ProviderRuntimeError(
                "card_answer_contract_invalid",
                "Card-answer invocation failed its closed provenance or authority contract.",
            ) from error

    def invoke_storyboard(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Run Card-guided Storyboard generation through its distinct verified contract."""

        from .storyboard_generator import (
            StoryboardGenerationError,
            validate_storyboard_invocation,
            validate_storyboard_request,
        )

        try:
            checked_request = validate_storyboard_request(request)
        except StoryboardGenerationError as error:
            raise ProviderRuntimeError("storyboard_request_invalid", str(error), status=400) from error
        verification = self.verified_storyboard_selection(allow_test=allow_test)
        execution = checked_request["execution"]
        expected = self.storyboard_provenance(
            invocation_id=execution["invocationId"],
            requested_at=execution["requestedAt"],
            allow_test=allow_test,
        )
        if execution != expected:
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Storyboard request provenance does not match the current verified provider artifact.",
                status=409,
            )
        adapter = self._adapter(verification["providerId"])
        model_id = verification["modelId"]
        started = utc_now()
        raw_result, runtime = adapter.generate_storyboard(checked_request, model_id)
        serialized = json.dumps(raw_result, ensure_ascii=False, sort_keys=True)
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider Storyboard output contained protected credential material.")
        runtime_execution = {
            "providerId": verification["providerId"],
            "providerVersion": runtime.get("providerVersion"),
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": runtime.get("modelVersion"),
        }
        current = self.assert_storyboard_invocation_matches_verification(
            verification,
            runtime_execution,
            allow_test=allow_test,
        )
        completed = utc_now()
        invocation = {
            "schemaVersion": STORYBOARD_INVOCATION_VERSION,
            "providerResult": raw_result,
            "providerResultDigest": _digest_json(raw_result),
            "executionProvenance": {
                "invocationId": execution["invocationId"],
                **runtime_execution,
                "promptTemplate": dict(execution["promptTemplate"]),
                "startedAt": started,
                "completedAt": completed,
            },
            "verification": {
                "verified": True,
                "providerId": current["providerId"],
                "providerVersion": current["providerVersion"],
                "adapterId": current["adapter"]["id"],
                "adapterVersion": current["adapter"]["version"],
                "modelId": current["modelId"],
                "modelVersion": current["modelVersion"],
                "capability": {"id": "wisdom.storyboard.generate", "version": STORYBOARD_GENERATOR_VERSION},
                "verifiedAt": current["verifiedAt"],
                "expiresAt": current["verificationExpiresAt"],
                "testOnly": current["testOnly"],
                "productionEligible": current["productionEligible"],
            },
            "authority": {
                "outputDisposition": "proposed-story-artifacts",
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }
        try:
            return validate_storyboard_invocation(invocation, checked_request, allow_test=allow_test)
        except StoryboardGenerationError as error:
            LOGGER.warning(
                "storyboard contract rejected code=%s",
                error.code,
            )
            raise ProviderRuntimeError(
                "storyboard_contract_invalid",
                "Storyboard invocation failed its closed provenance, evidence, or authority contract.",
            ) from error

    def invoke_writer_generation(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> dict[str, Any]:
        """Run exact-span prose variants through the distinct verified Writer contract."""

        from .writer_generation import WriterGenerationError

        try:
            checked_request = validate_writer_generation_request(request)
        except WriterGenerationError as error:
            raise ProviderRuntimeError("writer_generation_request_invalid", str(error), status=400) from error
        verification = self.verified_writer_generation_selection(allow_test=allow_test)
        execution = checked_request["execution"]
        expected = self.writer_generation_provenance(
            invocation_id=execution["invocationId"],
            requested_at=execution["requestedAt"],
            allow_test=allow_test,
        )
        if execution != expected:
            raise ProviderRuntimeError(
                "provider_verification_mismatch",
                "Writer request provenance does not match the current verified provider artifact.",
                status=409,
            )
        adapter = self._adapter(verification["providerId"])
        model_id = verification["modelId"]
        started = utc_now()
        raw_result, runtime = adapter.generate_writer_generation(checked_request, model_id)
        try:
            serialized = json.dumps(raw_result, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError) as error:
            raise ProviderRuntimeError(
                "writer_generation_contract_invalid", "Provider Writer output was not JSON-safe."
            ) from error
        secret_values = {
            str(value)
            for key, value in self.env.items()
            if any(marker in key.upper() for marker in ("TOKEN", "SECRET", "API_KEY", "PASSWORD"))
            and isinstance(value, str)
            and len(value) >= 8
        }
        if any(secret in serialized for secret in secret_values):
            raise ProviderRuntimeError("provider_secret_echo", "Provider Writer output contained protected credential material.")
        try:
            checked_result = validate_writer_generation_provider_result(raw_result, checked_request)
        except WriterGenerationError as error:
            LOGGER.warning(
                "writer result contract rejected code=%s",
                error.code,
            )
            raise ProviderRuntimeError(
                "writer_generation_contract_invalid",
                "Provider output failed the closed Writer result contract.",
            ) from error
        runtime_execution = {
            "providerId": verification["providerId"],
            "providerVersion": runtime.get("providerVersion"),
            "adapterId": adapter.adapter_id,
            "adapterVersion": ADAPTER_VERSION,
            "modelId": model_id,
            "modelVersion": runtime.get("modelVersion"),
        }
        current = self.assert_writer_generation_invocation_matches_verification(
            verification,
            runtime_execution,
            allow_test=allow_test,
        )
        completed = utc_now()
        invocation = {
            "schemaVersion": WRITER_GENERATION_INVOCATION_VERSION,
            "providerResult": checked_result,
            "providerResultDigest": _digest_json(checked_result),
            "executionProvenance": {
                "invocationId": execution["invocationId"],
                **runtime_execution,
                "promptTemplate": dict(execution["promptTemplate"]),
                "tools": [],
                "startedAt": started,
                "completedAt": completed,
            },
            "verification": {
                "verified": True,
                "probeId": current["probeId"],
                "providerId": current["providerId"],
                "providerVersion": current["providerVersion"],
                "adapterId": current["adapter"]["id"],
                "adapterVersion": current["adapter"]["version"],
                "modelId": current["modelId"],
                "modelVersion": current["modelVersion"],
                "capability": dict(WRITER_GENERATION_CAPABILITY),
                "verifiedAt": current["verifiedAt"],
                "expiresAt": current["verificationExpiresAt"],
                "verificationDigest": current["writerGenerationVerificationDigest"],
                "testOnly": current["testOnly"],
                "productionEligible": current["productionEligible"],
            },
            "authority": {
                "outputDisposition": "bounded-prose-proposal",
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }
        try:
            return validate_writer_generation_invocation(
                invocation, checked_request, allow_test=allow_test, require_current=True
            )
        except WriterGenerationError as error:
            LOGGER.warning(
                "writer invocation contract rejected code=%s",
                error.code,
            )
            raise ProviderRuntimeError(
                "writer_generation_contract_invalid",
                "Writer invocation failed its closed provenance or authority contract.",
            ) from error
