from __future__ import annotations

import copy
from datetime import datetime
import re
from typing import Any, Mapping

from .cards import CardCatalog, digest_text
from .db import Database, json_dump, new_id, utc_now
from .provider_contract import (
    CONTRACT_VERSION,
    RESPONSE_SCHEMA_VERSION,
    ProviderContractError,
    build_provider_request,
    validate_provider_response,
)
from .providers import ProviderRegistry, ProviderRuntimeError


CARD_PROTOCOL_SCHEMA_VERSION = "hapa.card-protocol-run.v1"
CARD_EXECUTOR_ID = "system:hapa-wisdom-card-executor"
CARD_PROTOCOL_VERSION = "1.0.0"
MAX_EVALUATION_UNIT_CHARS = 120_000
PROMPT_TEMPLATE_TEXT = (
    "Evaluate exactly one bounded writing unit through exactly one versioned Wisdom Card. "
    "Cite exact source spans before judgment; test counterevidence and alternatives; select one of the "
    "Card's literal 0/2/4 score anchors; propose exactly one bounded action targeting the supplied unit; "
    "preserve declared invariants; check every Card guardrail; and return a falsifiable success test."
)
TOOL_POLICY_TEXT = "No tools and no side effects. Provider output is proposal-only and cannot mutate accepted state."
TRUTH_BOUNDARY = "Provider/model hypothesis sealed after exact Card-protocol validation; proposal-only, not canon, not human acceptance, and not Avatar participation."
HEX_64 = re.compile(r"^[a-f0-9]{64}$")
CONCRETE_VERSION_PLACEHOLDERS = {"unknown", "latest", "unversioned", "n/a", "none"}


class CardProtocolError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _require_text(value: Any, path: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CardProtocolError("card_protocol_invalid", f"{path} must be a non-empty string", status=400)
    return value


def _protocol_digest(value: Mapping[str, Any]) -> str:
    return digest_text(json_dump(value))


def _exact_object(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise CardProtocolError("card_protocol_invalid", f"{path} must match its closed schema", status=400)
    return value


def _require_id(value: Any, path: str) -> str:
    text = _require_text(value, path)
    if len(text) > 300:
        raise CardProtocolError("card_protocol_invalid", f"{path} is too long", status=400)
    return text


def _require_digest(value: Any, path: str) -> str:
    text = _require_text(value, path)
    if not HEX_64.fullmatch(text):
        raise CardProtocolError("card_protocol_invalid", f"{path} must be a lowercase SHA-256 digest", status=400)
    return text


def _require_strings(value: Any, path: str) -> list[str]:
    if not isinstance(value, list):
        raise CardProtocolError("card_protocol_invalid", f"{path} must be an array", status=400)
    return [_require_text(item, f"{path}[{index}]") for index, item in enumerate(value)]


def _require_integer(value: Any, path: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise CardProtocolError("card_protocol_invalid", f"{path} must be an integer of at least {minimum}", status=400)
    return value


def _require_datetime(value: Any, path: str) -> datetime:
    text = _require_text(value, path)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise CardProtocolError("card_protocol_invalid", f"{path} must be an ISO date-time", status=400) from error
    if parsed.tzinfo is None:
        raise CardProtocolError("card_protocol_invalid", f"{path} must include a timezone", status=400)
    return parsed


def _require_concrete_version(value: Any, path: str) -> str:
    version = _require_text(value, path)
    if version.strip().lower() in CONCRETE_VERSION_PLACEHOLDERS:
        raise CardProtocolError("card_protocol_invalid", f"{path} must be a concrete version", status=400)
    return version


def validate_card_protocol_run(value: Mapping[str, Any]) -> dict[str, Any]:
    """Validate a sealed record independently of provider transport or storage."""
    record = _copy(value)
    required = {
        "schemaVersion", "protocolRunId", "analysisRunId", "cardId", "cardRevisionId", "role", "evaluationUnitId", "manuscriptVersionId",
        "protocolSnapshot", "applicable", "applicabilityRationale", "evidence", "counterevidence",
        "anchoredScore", "confidence", "diagnosis", "alternativeExplanations", "action",
        "oneBoundedAction", "preserve", "preserveNote", "successTest", "guardrailChecks",
        "priorityScore", "advocateId", "participantType", "avatarParticipation", "providerId", "modelId",
        "providerProvenance", "providerResponseDigest", "configurationDigest", "sourceValidation",
        "truthStatus", "truthBoundary", "sealedAt", "recordDigest",
    }
    _exact_object(record, "sealed Card record", required)
    if record["schemaVersion"] != CARD_PROTOCOL_SCHEMA_VERSION:
        raise CardProtocolError("card_protocol_invalid", "sealed Card record schemaVersion is unsupported", status=400)
    for key in ("protocolRunId", "analysisRunId", "cardId", "cardRevisionId", "evaluationUnitId", "providerId", "modelId"):
        _require_id(record[key], key)
    for key in ("applicabilityRationale", "diagnosis", "oneBoundedAction", "preserveNote"):
        _require_text(record[key], key)
    if record["manuscriptVersionId"] is not None:
        _require_id(record["manuscriptVersionId"], "manuscriptVersionId")
    if record["role"] not in {"primary", "companion", "sentinel"}:
        raise CardProtocolError("card_protocol_invalid", "role is unsupported", status=400)
    if record["advocateId"] != CARD_EXECUTOR_ID or record["participantType"] != "provider-model" or record["avatarParticipation"] != "not-invoked":
        raise CardProtocolError("card_protocol_invalid", "sealed participant truth boundary is invalid", status=400)
    if record["truthBoundary"] != TRUTH_BOUNDARY:
        raise CardProtocolError("card_protocol_invalid", "sealed truth boundary is invalid", status=400)
    if record["truthStatus"] not in {"agent-hypothesis", "synthetic-test"}:
        raise CardProtocolError("card_protocol_invalid", "truthStatus is unsupported", status=400)
    sealed_at = _require_datetime(record["sealedAt"], "sealedAt")
    _require_digest(record["recordDigest"], "recordDigest")
    _require_digest(record["providerResponseDigest"], "providerResponseDigest")
    _require_digest(record["configurationDigest"], "configurationDigest")
    if not isinstance(record["applicable"], bool):
        raise CardProtocolError("card_protocol_invalid", "applicable must be boolean", status=400)
    if isinstance(record["confidence"], bool) or not isinstance(record["confidence"], (int, float)) or not 0 <= record["confidence"] <= 1:
        raise CardProtocolError("card_protocol_invalid", "confidence must be between 0 and 1", status=400)
    if isinstance(record["priorityScore"], bool) or not isinstance(record["priorityScore"], int) or not 0 <= record["priorityScore"] <= 100:
        raise CardProtocolError("card_protocol_invalid", "priorityScore must be an integer from 0 to 100", status=400)
    score = _exact_object(record["anchoredScore"], "anchoredScore", {"value", "anchorText", "rationale", "comparison"})
    if isinstance(score["value"], bool) or score["value"] not in {0, 2, 4}:
        raise CardProtocolError("card_protocol_invalid", "anchoredScore must select one literal 0/2/4 Card anchor", status=400)
    for key in ("anchorText", "rationale", "comparison"):
        _require_text(score[key], f"anchoredScore.{key}")

    snapshot_fields = {
        "cardId", "cardRevisionId", "role", "claim", "activationWhen", "evaluationProtocol",
        "evidenceToExtract", "scoreAnchors", "compareAgainst", "boundedAdvice", "successTest",
        "guardrails", "cardName", "cardRevisionNumber",
    }
    snapshot = _exact_object(record["protocolSnapshot"], "protocolSnapshot", snapshot_fields)
    for key in ("cardId", "cardRevisionId"):
        _require_id(snapshot[key], f"protocolSnapshot.{key}")
    for key in ("claim", "activationWhen", "evaluationProtocol", "compareAgainst", "boundedAdvice", "successTest", "cardName"):
        _require_text(snapshot[key], f"protocolSnapshot.{key}")
    if snapshot["role"] not in {"primary", "companion", "sentinel"}:
        raise CardProtocolError("card_protocol_invalid", "protocolSnapshot.role is unsupported", status=400)
    _require_strings(snapshot["evidenceToExtract"], "protocolSnapshot.evidenceToExtract")
    guardrails = _require_strings(snapshot["guardrails"], "protocolSnapshot.guardrails")
    _require_integer(snapshot["cardRevisionNumber"], "protocolSnapshot.cardRevisionNumber", minimum=1)
    anchors = _exact_object(snapshot["scoreAnchors"], "protocolSnapshot.scoreAnchors", {"0", "2", "4"})
    for key in ("0", "2", "4"):
        _require_text(anchors[key], f"protocolSnapshot.scoreAnchors.{key}")
    if (snapshot["cardId"], snapshot["cardRevisionId"], snapshot["role"]) != (record["cardId"], record["cardRevisionId"], record["role"]):
        raise CardProtocolError("card_protocol_invalid", "sealed Card identity does not match its protocol snapshot", status=400)
    if score["anchorText"] != anchors[str(score["value"])]:
        raise CardProtocolError("card_protocol_invalid", "anchoredScore does not match the sealed Card protocol", status=400)

    action = _exact_object(record["action"], "action", {"kind", "summary", "target", "bounded"})
    if action["kind"] not in {"recommendation", "revision-proposal", "story-state-proposal", "storyboard-proposal"}:
        raise CardProtocolError("card_protocol_invalid", "action.kind is unsupported", status=400)
    _require_text(action["summary"], "action.summary")
    _require_id(action["target"], "action.target")
    if action["bounded"] is not True or action["target"] != record["evaluationUnitId"]:
        raise CardProtocolError("card_protocol_invalid", "action must be bounded to the evaluation unit", status=400)
    if record["oneBoundedAction"] != action["summary"]:
        raise CardProtocolError("card_protocol_invalid", "oneBoundedAction must match action.summary", status=400)

    _require_strings(record["alternativeExplanations"], "alternativeExplanations")
    _require_strings(record["preserve"], "preserve")
    success = _exact_object(record["successTest"], "successTest", {"method", "criterion"})
    _require_text(success["method"], "successTest.method")
    _require_text(success["criterion"], "successTest.criterion")
    checks = record["guardrailChecks"]
    if not isinstance(checks, list):
        raise CardProtocolError("card_protocol_invalid", "guardrailChecks must be an array", status=400)
    for index, raw in enumerate(checks):
        check = _exact_object(raw, f"guardrailChecks[{index}]", {"guardrail", "status", "rationale"})
        _require_text(check["guardrail"], f"guardrailChecks[{index}].guardrail")
        if check["status"] not in {"pass", "risk", "not-applicable"}:
            raise CardProtocolError("card_protocol_invalid", f"guardrailChecks[{index}].status is unsupported", status=400)
        _require_text(check["rationale"], f"guardrailChecks[{index}].rationale")
    if [item["guardrail"] for item in checks] != guardrails:
        raise CardProtocolError("card_protocol_invalid", "guardrail checks must exactly cover the sealed Card guardrails", status=400)

    source_fields = {
        "status", "projectId", "manuscriptVersionId", "evaluationUnitId", "acceptedHeadDigest",
        "evaluationUnitDigest", "anchorCount", "evidenceCount", "counterevidenceCount",
    }
    source = _exact_object(record["sourceValidation"], "sourceValidation", source_fields)
    if source["status"] != "verified-exact-source":
        raise CardProtocolError("card_protocol_invalid", "source validation proof is incomplete", status=400)
    if source["projectId"] is not None:
        _require_id(source["projectId"], "sourceValidation.projectId")
    if source["manuscriptVersionId"] is not None:
        _require_id(source["manuscriptVersionId"], "sourceValidation.manuscriptVersionId")
    _require_id(source["evaluationUnitId"], "sourceValidation.evaluationUnitId")
    for key in ("acceptedHeadDigest", "evaluationUnitDigest"):
        _require_digest(source[key], f"sourceValidation.{key}")
    for key, minimum in (("anchorCount", 1), ("evidenceCount", 1), ("counterevidenceCount", 0)):
        _require_integer(source[key], f"sourceValidation.{key}", minimum=minimum)
    evidence = record["evidence"]
    counterevidence = record["counterevidence"]
    if not isinstance(evidence, list) or not evidence or not isinstance(counterevidence, list):
        raise CardProtocolError("card_protocol_invalid", "evidence must contain at least one anchor and counterevidence must be an array", status=400)
    all_evidence = evidence + counterevidence
    if source["evidenceCount"] != len(evidence) or source["counterevidenceCount"] != len(counterevidence) or source["anchorCount"] != len(all_evidence):
        raise CardProtocolError("card_protocol_invalid", "source validation counts do not match sealed anchors", status=400)
    if source["evaluationUnitId"] != record["evaluationUnitId"] or source["manuscriptVersionId"] != record["manuscriptVersionId"]:
        raise CardProtocolError("card_protocol_invalid", "source validation identity does not match the sealed unit", status=400)
    for index, item in enumerate(all_evidence):
        path = f"anchors[{index}]"
        checked = _exact_object(item, path, {"quote", "quoteDigest", "startOffset", "endOffset", "sourceDigest", "truthStatus"})
        quote = _require_text(checked["quote"], f"{path}.quote")
        if _require_digest(checked["quoteDigest"], f"{path}.quoteDigest") != digest_text(quote):
            raise CardProtocolError("card_protocol_invalid", f"{path}.quoteDigest does not match quote", status=400)
        start = _require_integer(checked["startOffset"], f"{path}.startOffset")
        end = _require_integer(checked["endOffset"], f"{path}.endOffset", minimum=1)
        if end <= start or end - start != len(quote):
            raise CardProtocolError("card_protocol_invalid", f"{path} offsets do not bound the exact quote", status=400)
        if _require_digest(checked["sourceDigest"], f"{path}.sourceDigest") != source["evaluationUnitDigest"] or checked["truthStatus"] != "source-text":
            raise CardProtocolError("card_protocol_invalid", f"{path} is not bound to the verified source", status=400)

    provenance_fields = {
        "contractVersion", "responseSchemaVersion", "invocationId", "identity",
        "baseState", "executionProvenance", "verification",
    }
    provenance = _exact_object(record["providerProvenance"], "providerProvenance", provenance_fields)
    if provenance["contractVersion"] != CONTRACT_VERSION or provenance["responseSchemaVersion"] != RESPONSE_SCHEMA_VERSION:
        raise CardProtocolError("card_protocol_invalid", "provider contract versions are invalid", status=400)
    _require_id(provenance["invocationId"], "providerProvenance.invocationId")
    execution = provenance["executionProvenance"]
    verification = _exact_object(
        provenance["verification"],
        "providerProvenance.verification",
        {
            "providerId", "modelId", "probeId", "providerVersion", "modelVersion", "verifiedAt",
            "verificationExpiresAt", "canaryResponseDigest", "routeCanaryResponseDigest",
            "verifiedCapabilities", "adapter", "testOnly", "productionEligible",
        },
    )
    for key in ("providerId", "modelId", "probeId"):
        _require_id(verification[key], f"providerProvenance.verification.{key}")
    for key in ("providerVersion", "modelVersion"):
        _require_concrete_version(verification[key], f"providerProvenance.verification.{key}")
    verified_at = _require_datetime(verification["verifiedAt"], "providerProvenance.verification.verifiedAt")
    expires_at = _require_datetime(verification["verificationExpiresAt"], "providerProvenance.verification.verificationExpiresAt")
    if not verified_at <= sealed_at <= expires_at:
        raise CardProtocolError("card_protocol_invalid", "Card run was not sealed during its verification window", status=400)
    _require_digest(verification["canaryResponseDigest"], "providerProvenance.verification.canaryResponseDigest")
    _require_digest(
        verification["routeCanaryResponseDigest"],
        "providerProvenance.verification.routeCanaryResponseDigest",
    )
    if verification["verifiedCapabilities"] != [
        "card-protocol-structured-result",
        "semantic-card-router-v2",
    ]:
        raise CardProtocolError(
            "card_protocol_invalid",
            "provider verification did not seal both required structured capabilities",
            status=400,
        )
    adapter = _exact_object(verification["adapter"], "providerProvenance.verification.adapter", {"id", "version"})
    _require_id(adapter["id"], "providerProvenance.verification.adapter.id")
    _require_concrete_version(adapter["version"], "providerProvenance.verification.adapter.version")
    if not isinstance(verification["testOnly"], bool) or not isinstance(verification["productionEligible"], bool):
        raise CardProtocolError("card_protocol_invalid", "verification eligibility flags must be boolean", status=400)

    response = {
        "schemaVersion": RESPONSE_SCHEMA_VERSION,
        "invocationId": provenance["invocationId"],
        "status": "completed",
        "identity": provenance["identity"],
        "baseState": provenance["baseState"],
        "executionProvenance": execution,
        "result": {
            "applicable": record["applicable"],
            "applicabilityRationale": record["applicabilityRationale"],
            "evidence": evidence,
            "counterevidence": counterevidence,
            "score": score,
            "confidence": record["confidence"],
            "diagnosis": record["diagnosis"],
            "alternativeExplanations": record["alternativeExplanations"],
            "action": action,
            "preserve": record["preserve"],
            "preserveNote": record["preserveNote"],
            "successTest": success,
            "guardrailChecks": checks,
        },
        "authority": {
            "outputDisposition": "proposal-only",
            "acceptedHeadWritePerformed": False,
            "externalMutationPerformed": False,
        },
    }
    try:
        validate_provider_response(response)
    except ProviderContractError as error:
        raise CardProtocolError("card_protocol_invalid", f"provider provenance/result is invalid: {error}", status=400) from error

    identity = provenance["identity"]
    registry_binding = identity["registryBinding"]
    base_state = provenance["baseState"]
    if identity["registryAgentId"] != CARD_EXECUTOR_ID or identity["role"] != f"{record['role']}-card-protocol-executor":
        raise CardProtocolError("card_protocol_invalid", "provider identity is not the origin-owned Card executor", status=400)
    if identity["executorProfileId"] != f"provider:{record['providerId']}:{record['modelId']}":
        raise CardProtocolError("card_protocol_invalid", "provider executor profile does not match the sealed provider/model", status=400)
    if registry_binding["nodeId"] != "hapa-wisdom-studio" or registry_binding["capability"] != {"id": "wisdom.card-protocol.execute", "version": CARD_PROTOCOL_VERSION}:
        raise CardProtocolError("card_protocol_invalid", "provider registry binding is not the Card executor capability", status=400)
    if base_state != {
        "projectId": source["projectId"],
        "baseVersionId": source["manuscriptVersionId"],
        "acceptedHeadDigest": source["acceptedHeadDigest"],
        "evaluationUnitDigest": source["evaluationUnitDigest"],
    }:
        raise CardProtocolError("card_protocol_invalid", "provider base state does not match source validation", status=400)
    expected_binding = {
        "providerId": record["providerId"],
        "modelId": record["modelId"],
        "providerVersion": execution["providerVersion"],
        "modelVersion": execution["modelVersion"],
        "adapterId": execution["adapterId"],
        "adapterVersion": execution["adapterVersion"],
    }
    actual_binding = {
        "providerId": verification["providerId"],
        "modelId": verification["modelId"],
        "providerVersion": verification["providerVersion"],
        "modelVersion": verification["modelVersion"],
        "adapterId": adapter["id"],
        "adapterVersion": adapter["version"],
    }
    if actual_binding != expected_binding or execution["providerId"] != record["providerId"] or execution["modelId"] != record["modelId"]:
        raise CardProtocolError("card_protocol_invalid", "execution artifact does not match its canary verification", status=400)
    started_at = _require_datetime(execution["startedAt"], "providerProvenance.executionProvenance.startedAt")
    completed_at = _require_datetime(execution["completedAt"], "providerProvenance.executionProvenance.completedAt")
    if not verified_at <= started_at <= completed_at <= sealed_at <= expires_at:
        raise CardProtocolError("card_protocol_invalid", "provider execution timestamps fall outside the verified seal window", status=400)
    if execution["promptTemplate"] != {"id": "wisdom-card-protocol", "version": CARD_PROTOCOL_VERSION, "digest": digest_text(PROMPT_TEMPLATE_TEXT)}:
        raise CardProtocolError("card_protocol_invalid", "prompt provenance does not match the Card protocol", status=400)
    if execution["toolPolicy"] != {"id": "wisdom-card-proposal-only-no-tools", "version": CARD_PROTOCOL_VERSION, "digest": digest_text(TOOL_POLICY_TEXT)} or execution["tools"] != []:
        raise CardProtocolError("card_protocol_invalid", "tool provenance violates the no-tools Card policy", status=400)
    if (verification["testOnly"] and record["truthStatus"] != "synthetic-test") or (
        not verification["testOnly"] and (record["truthStatus"] != "agent-hypothesis" or verification["productionEligible"] is not True)
    ):
        raise CardProtocolError("card_protocol_invalid", "truthStatus does not match provider eligibility", status=400)
    if record["providerResponseDigest"] != digest_text(json_dump(response)):
        raise CardProtocolError("card_protocol_invalid", "provider response digest does not match the sealed provider response", status=400)

    expected = _protocol_digest({key: item for key, item in record.items() if key != "recordDigest"})
    if record["recordDigest"] != expected:
        raise CardProtocolError("card_protocol_digest_mismatch", "sealed Card record digest does not match its contents", status=400)
    return record


class CardProtocolExecutor:
    def __init__(self, db: Database, providers: ProviderRegistry):
        self.db = db
        self.providers = providers
        self.cards = CardCatalog(db)

    def _context_base(self, packet: Mapping[str, Any], project_id: str | None) -> dict[str, Any]:
        writing = _require_text(packet.get("writing"), "contextPacket.writing")
        if len(writing) > MAX_EVALUATION_UNIT_CHARS:
            raise CardProtocolError(
                "evaluation_unit_too_large",
                f"Card reasoning is bounded to {MAX_EVALUATION_UNIT_CHARS:,} characters per unit; choose a smaller stable unit.",
                status=413,
            )
        writing_digest = packet.get("writingDigest")
        if writing_digest != digest_text(writing):
            raise CardProtocolError("evaluation_unit_digest_mismatch", "context writing digest is stale or fabricated")
        packet_project = packet.get("projectId")
        if packet_project != project_id:
            raise CardProtocolError("project_context_mismatch", "context packet project does not match the requested project")
        evaluation_unit_id = _require_text(packet.get("evaluationUnitId"), "contextPacket.evaluationUnitId")
        version_id = packet.get("manuscriptVersionId")
        if project_id is None:
            if version_id is not None:
                raise CardProtocolError("standalone_version_invalid", "standalone Card reasoning cannot claim a manuscript version")
            return {
                "projectId": None,
                "versionId": None,
                "evaluationUnitId": evaluation_unit_id,
                "acceptedHeadDigest": writing_digest,
                "evaluationUnitDigest": writing_digest,
            }
        project = self.db.one("SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,))
        if not project or not project["current_manuscript_version_id"]:
            raise CardProtocolError("accepted_head_missing", "project has no accepted manuscript head")
        if version_id != project["current_manuscript_version_id"]:
            raise CardProtocolError("accepted_head_stale", "Card reasoning requires the current accepted manuscript version")
        version = self.db.one("SELECT * FROM manuscript_versions WHERE id=? AND project_id=?", (version_id, project_id))
        if not version:
            raise CardProtocolError("accepted_head_missing", "accepted manuscript version is unavailable")
        if evaluation_unit_id == version_id:
            exact = version["content"] == writing and version["content_digest"] == writing_digest
        else:
            chunk = self.db.one(
                "SELECT * FROM chunks WHERE id=? AND project_id=? AND manuscript_version_id=?",
                (evaluation_unit_id, project_id, version_id),
            )
            exact = bool(chunk and chunk["content"] == writing and chunk["content_digest"] == writing_digest)
        if not exact:
            raise CardProtocolError(
                "evaluation_unit_not_current",
                "Card reasoning requires writing that exactly matches the current manuscript or one current stable unit.",
            )
        return {
            "projectId": project_id,
            "versionId": version_id,
            "evaluationUnitId": evaluation_unit_id,
            "acceptedHeadDigest": version["content_digest"],
            "evaluationUnitDigest": writing_digest,
        }

    def _card_request(self, card: Mapping[str, Any], role: str) -> dict[str, Any]:
        anchors = card.get("evaluation", {}).get("scoreAnchors", {})
        if set(anchors) != {"0", "2", "4"} or any(not anchors[key] for key in ("0", "2", "4")):
            raise CardProtocolError("card_protocol_incomplete", "Card revision does not contain complete 0/2/4 score anchors")
        return {
            "cardId": card["cardId"],
            "cardRevisionId": card["revision"]["revisionId"],
            "role": role,
            "claim": card["claim"],
            "activationWhen": card["activation"]["when"],
            "evaluationProtocol": card["evaluation"]["protocol"],
            "evidenceToExtract": list(card["evaluation"]["evidenceToExtract"]),
            "scoreAnchors": dict(anchors),
            "compareAgainst": card["evaluation"]["compareAgainst"],
            "boundedAdvice": card["advice"]["pattern"],
            "successTest": card["advice"]["successTest"],
            "guardrails": list(card["guardrails"]),
        }

    def execute(
        self,
        *,
        context_packet: Mapping[str, Any],
        card_id: str,
        role: str = "primary",
        mode: str = "evaluate",
        project_id: str | None = None,
        requester_actor_id: str = "human:operator",
        allow_test: bool = False,
        analysis_run_id: str | None = None,
    ) -> dict[str, Any]:
        if mode != "evaluate":
            raise CardProtocolError("card_protocol_mode_unsupported", "Card protocol execution currently supports evaluate only")
        if role not in {"primary", "companion", "sentinel"}:
            raise CardProtocolError("card_role_invalid", "Card role must be primary, companion, or sentinel", status=400)
        selection = self.providers.verified_selection(allow_test=allow_test)
        base = self._context_base(context_packet, project_id)
        card = self.cards.get(card_id)
        if not card:
            raise CardProtocolError("card_not_found", f"Wisdom Card {card_id} does not exist", status=404)
        card_request = self._card_request(card, role)
        binding_seed = {
            "nodeId": "hapa-wisdom-studio",
            "subjectId": CARD_EXECUTOR_ID,
            "capability": "wisdom.card-protocol.execute",
            "version": CARD_PROTOCOL_VERSION,
        }
        binding = {
            "nodeId": "hapa-wisdom-studio",
            "eventSequence": int(self.db.connection.execute("SELECT COALESCE(MAX(sequence),0) FROM events").fetchone()[0]),
            "recordDigest": _protocol_digest(binding_seed),
            "capability": {"id": "wisdom.card-protocol.execute", "version": CARD_PROTOCOL_VERSION},
        }
        request = build_provider_request(
            mode=mode,
            context_packet=context_packet,
            card=card_request,
            registry_agent_id=CARD_EXECUTOR_ID,
            role=f"{role}-card-protocol-executor",
            executor_profile_id=f"provider:{selection['providerId']}:{selection['modelId']}",
            registry_binding=binding,
            accepted_head_digest=base["acceptedHeadDigest"],
            prompt_template={
                "id": "wisdom-card-protocol",
                "version": CARD_PROTOCOL_VERSION,
                "digest": digest_text(PROMPT_TEMPLATE_TEXT),
            },
            tool_policy={
                "id": "wisdom-card-proposal-only-no-tools",
                "version": CARD_PROTOCOL_VERSION,
                "digest": digest_text(TOOL_POLICY_TEXT),
            },
            requester_actor_id=requester_actor_id,
            allowed_tools=[],
            invocation_id=new_id("card-invocation"),
        )
        try:
            invocation = self.providers.invoke(
                selection["providerId"], request, model_id=selection["modelId"]
            )
        except ProviderRuntimeError:
            raise
        selection = self.providers.assert_invocation_matches_verification(
            selection,
            invocation["providerResponse"]["executionProvenance"],
            allow_test=allow_test,
        )
        # A provider may be slow. Re-read the accepted head after inference and fail
        # before sealing if the author advanced it while this evaluation ran.
        current = self._context_base(context_packet, project_id)
        if current != base:
            raise CardProtocolError("accepted_head_drift", "accepted manuscript state changed during Card reasoning")
        response = invocation["providerResponse"]
        result = response["result"]
        score = dict(result["score"])
        impact = 3 if role == "primary" else 2
        priority = round(100 * (1 if result["applicable"] else 0) * ((4 - score["value"]) / 4) * (impact / 5) * result["confidence"])
        sealed_at = utc_now()
        protocol_snapshot = {
            **card_request,
            "cardName": card["name"],
            "cardRevisionNumber": card["revision"]["number"],
        }
        provider_provenance = {
            "contractVersion": CONTRACT_VERSION,
            "responseSchemaVersion": RESPONSE_SCHEMA_VERSION,
            "invocationId": response["invocationId"],
            "identity": _copy(response["identity"]),
            "baseState": _copy(response["baseState"]),
            "executionProvenance": _copy(response["executionProvenance"]),
            "verification": _copy(selection),
        }
        anchors = list(result["evidence"]) + list(result["counterevidence"])
        record: dict[str, Any] = {
            "schemaVersion": CARD_PROTOCOL_SCHEMA_VERSION,
            "protocolRunId": new_id("cardrun"),
            "analysisRunId": analysis_run_id or new_id("run"),
            "cardId": card["cardId"],
            "cardRevisionId": card["revision"]["revisionId"],
            "role": role,
            "evaluationUnitId": base["evaluationUnitId"],
            "manuscriptVersionId": base["versionId"],
            "protocolSnapshot": protocol_snapshot,
            "applicable": result["applicable"],
            "applicabilityRationale": result["applicabilityRationale"],
            "evidence": _copy(result["evidence"]),
            "counterevidence": _copy(result["counterevidence"]),
            "anchoredScore": score,
            "confidence": result["confidence"],
            "diagnosis": result["diagnosis"],
            "alternativeExplanations": list(result["alternativeExplanations"]),
            "action": _copy(result["action"]),
            "oneBoundedAction": result["action"]["summary"],
            "preserve": list(result["preserve"]),
            "preserveNote": result["preserveNote"],
            "successTest": _copy(result["successTest"]),
            "guardrailChecks": _copy(result["guardrailChecks"]),
            "priorityScore": max(0, min(100, priority)),
            "advocateId": CARD_EXECUTOR_ID,
            "participantType": "provider-model",
            "avatarParticipation": "not-invoked",
            "providerId": response["executionProvenance"]["providerId"],
            "modelId": response["executionProvenance"]["modelId"],
            "providerProvenance": provider_provenance,
            "providerResponseDigest": invocation["responseDigest"],
            "configurationDigest": invocation["configurationDigest"],
            "sourceValidation": {
                "status": "verified-exact-source",
                "projectId": base["projectId"],
                "manuscriptVersionId": base["versionId"],
                "evaluationUnitId": base["evaluationUnitId"],
                "acceptedHeadDigest": base["acceptedHeadDigest"],
                "evaluationUnitDigest": base["evaluationUnitDigest"],
                "anchorCount": len(anchors),
                "evidenceCount": len(result["evidence"]),
                "counterevidenceCount": len(result["counterevidence"]),
            },
            "truthStatus": invocation["truthStatus"],
            "truthBoundary": TRUTH_BOUNDARY,
            "sealedAt": sealed_at,
            "recordDigest": "pending",
        }
        record["recordDigest"] = _protocol_digest({key: item for key, item in record.items() if key != "recordDigest"})
        return validate_card_protocol_run(record)
