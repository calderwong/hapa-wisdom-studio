from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timezone
from typing import Any, Mapping, Protocol, Sequence

from .card_protocol import CardProtocolError, validate_card_protocol_run
from .cards import digest_text
from .db import Database, json_load, new_id, utc_now
from .distillation_store import SemanticDistillationStore
from .hierarchy import HierarchyStore
from .storyboard import CAUSAL_RELATIONS, StoryboardStore, stable_story_artifact_id


REQUEST_VERSION = "hapa.card-guided-storyboard-request.v1"
PROVIDER_RESULT_VERSION = "hapa.card-guided-storyboard-provider-result.v1"
INVOCATION_VERSION = "hapa.card-guided-storyboard-invocation.v1"
GENERATION_VERSION = "hapa.card-guided-storyboard-generation.v1"
ARTIFACT_PROVENANCE_VERSION = "hapa.card-guided-storyboard-artifact-provenance.v1"
GENERATOR_ID = "hapa-card-guided-storyboard-generator"
GENERATOR_VERSION = "1.0.1"
PROMPT_ID = "wisdom-card-guided-storyboard"
PROMPT_VERSION = "1.0.3"
PROMPT_TEXT = (
    "Create one to three separate proposal-only storyboards from the bounded hierarchy source, "
    "stored non-canon semantic candidates, and sealed Wisdom Card protocol findings. Every Scene "
    "Card and Beat must cite exact unique source quotes plus the semantic candidate revisions and "
    "Card protocol runs it used. Beats must explicitly model goal, pressure, conflict, decision, "
    "state change, residue, reader yield, causal links, and involved characters. Represent every "
    "unsupported value as a structured unknown with an evidence gap. Never summarize only the first "
    "sentence, merge alternatives, mutate canon, claim Avatar participation, or invent IDs, offsets, "
    "digests, provider provenance, or source text. Every Beat must contain at least two distinct grounded "
    "causal-core values among goal, pressure, conflict, decision, state change, residue, and reader yield, "
    "plus at least three distinct grounded values overall; combine adjacent actions when a thinner split "
    "would fail that causal-Beat threshold. Include every value field "
    "required by the result schema: grounded-proposal requires non-empty text and a null evidenceGap, while "
    "unknown requires null text and a non-empty evidenceGap. Order Beats causally, link only to a later Beat, "
    "leave the final Beat without an outgoing causal link, and never create a cycle. Return only the closed "
    "provider result JSON."
)
MAX_SOURCE_CHARS = 24_000
MAX_SOURCE_UNITS = 16
MAX_SEMANTIC_CANDIDATES = 64
MAX_CARD_FINDINGS = 3
MAX_PROPOSALS = 3
MAX_SCENES_PER_PROPOSAL = 24
MAX_BEATS_PER_PROPOSAL = 96

STORYBOARD_VALUE_FIELDS = (
    "logline",
    "dramaticQuestion",
    "thematicThroughline",
    "sequenceStrategy",
    "endingPromise",
    "notes",
)
SCENE_VALUE_FIELDS = (
    "goal",
    "pressure",
    "conflict",
    "decision",
    "stateChange",
    "residue",
    "readerYield",
)
BEAT_VALUE_FIELDS = (
    "goal",
    "pressure",
    "conflict",
    "purpose",
    "characterIntent",
    "action",
    "obstacle",
    "turn",
    "decision",
    "stateChange",
    "residue",
    "readerYield",
)
CORE_BEAT_FIELDS = (
    "goal",
    "pressure",
    "conflict",
    "decision",
    "stateChange",
    "residue",
    "readerYield",
)
PLACEHOLDER_PHRASES = {
    "review source span",
    "identify the consequential state change",
    "name what pressures the next beat",
    "not yet established",
    "candidate needs review",
}
PLACEHOLDER_VERSIONS = {"", "unknown", "latest", "unversioned", "n/a", "none"}
STABLE_KEY_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{1,119}$")
HEX_64 = re.compile(r"^[a-f0-9]{64}$")


class StoryboardGenerationError(ValueError):
    """Provider storyboarding failed a source, Card, or proposal boundary."""

    def __init__(self, message: str, code: str = "storyboard_generation_invalid"):
        super().__init__(message)
        self.code = code


class StoryboardProvider(Protocol):
    def storyboard_provenance(
        self,
        *,
        invocation_id: str,
        requested_at: str,
        allow_test: bool = False,
    ) -> Mapping[str, Any]: ...

    def invoke_storyboard(
        self,
        request: Mapping[str, Any],
        *,
        allow_test: bool = False,
    ) -> Mapping[str, Any]: ...


def _copy(value: Any) -> Any:
    return json.loads(json.dumps(value, ensure_ascii=False))


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def _digest(value: Any) -> str:
    material = value if isinstance(value, str) else _canonical_json(value)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise StoryboardGenerationError(f"{path} must be an object")
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        detail: list[str] = []
        if missing:
            detail.append("missing " + ", ".join(missing))
        if extra:
            detail.append("unsupported " + ", ".join(extra))
        raise StoryboardGenerationError(f"{path} does not match its closed contract ({'; '.join(detail)})")
    return value


def _text(value: Any, path: str, maximum: int = 20_000) -> str:
    if not isinstance(value, str) or not value.strip():
        raise StoryboardGenerationError(f"{path} must be non-empty text")
    result = value.strip()
    if len(result) > maximum:
        raise StoryboardGenerationError(f"{path} exceeds {maximum} characters")
    return result


def _identifier(value: Any, path: str) -> str:
    return _text(value, path, 240)


def _concrete_version(value: Any, path: str) -> str:
    result = _identifier(value, path)
    if result.lower() in PLACEHOLDER_VERSIONS:
        raise StoryboardGenerationError(f"{path} must be a concrete version")
    return result


def _timestamp(value: Any, path: str) -> str:
    result = _text(value, path, 100)
    try:
        parsed = datetime.fromisoformat(result.replace("Z", "+00:00"))
    except ValueError as error:
        raise StoryboardGenerationError(f"{path} must be an ISO-8601 timestamp") from error
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise StoryboardGenerationError(f"{path} must include a timezone")
    return result


def _stable_key(value: Any, path: str) -> str:
    result = _identifier(value, path)
    if not STABLE_KEY_RE.fullmatch(result):
        raise StoryboardGenerationError(f"{path} must be a stable key")
    return result


def _string_list(
    value: Any,
    path: str,
    *,
    minimum: int = 0,
    maximum: int = 256,
) -> list[str]:
    if not isinstance(value, list) or not minimum <= len(value) <= maximum:
        raise StoryboardGenerationError(
            f"{path} must be an array with {minimum} through {maximum} items"
        )
    result = [_identifier(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if len(set(result)) != len(result):
        raise StoryboardGenerationError(f"{path} must not contain duplicates")
    return result


def _execution(value: Any, path: str = "execution") -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {
            "invocationId",
            "providerId",
            "providerVersion",
            "adapterId",
            "adapterVersion",
            "modelId",
            "modelVersion",
            "promptTemplate",
            "requestedAt",
        },
    )
    prompt = _exact(item["promptTemplate"], f"{path}.promptTemplate", {"id", "version", "digest"})
    if not HEX_64.fullmatch(str(prompt["digest"])):
        raise StoryboardGenerationError(f"{path}.promptTemplate.digest must be a SHA-256 digest")
    return {
        "invocationId": _identifier(item["invocationId"], f"{path}.invocationId"),
        "providerId": _identifier(item["providerId"], f"{path}.providerId"),
        "providerVersion": _concrete_version(item["providerVersion"], f"{path}.providerVersion"),
        "adapterId": _identifier(item["adapterId"], f"{path}.adapterId"),
        "adapterVersion": _concrete_version(item["adapterVersion"], f"{path}.adapterVersion"),
        "modelId": _identifier(item["modelId"], f"{path}.modelId"),
        "modelVersion": _concrete_version(item["modelVersion"], f"{path}.modelVersion"),
        "promptTemplate": {
            "id": _identifier(prompt["id"], f"{path}.promptTemplate.id"),
            "version": _concrete_version(prompt["version"], f"{path}.promptTemplate.version"),
            "digest": str(prompt["digest"]),
        },
        "requestedAt": _timestamp(item["requestedAt"], f"{path}.requestedAt"),
    }


def _first_sentence(text: str) -> str:
    clean = " ".join(text.strip().split())
    return re.split(r"(?<=[.!?])\s+", clean, maxsplit=1)[0] if clean else ""


def storyboard_prompt_template() -> dict[str, str]:
    return {"id": PROMPT_ID, "version": PROMPT_VERSION, "digest": digest_text(PROMPT_TEXT)}


def _request_digest_material(request: Mapping[str, Any]) -> dict[str, Any]:
    return {key: _copy(value) for key, value in request.items() if key != "requestDigest"}


def validate_storyboard_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = _copy(value)
    _exact(
        request,
        "request",
        {
            "schemaVersion",
            "generator",
            "requestId",
            "requestDigest",
            "generationKey",
            "project",
            "sourceUnits",
            "semanticCandidates",
            "cardFindings",
            "characters",
            "execution",
            "constraints",
            "authority",
        },
    )
    if request["schemaVersion"] != REQUEST_VERSION:
        raise StoryboardGenerationError("request.schemaVersion is unsupported")
    if request["generator"] != {"id": GENERATOR_ID, "version": GENERATOR_VERSION}:
        raise StoryboardGenerationError("request.generator is unsupported")
    _identifier(request["requestId"], "request.requestId")
    _stable_key(request["generationKey"], "request.generationKey")
    project = _exact(
        request["project"],
        "request.project",
        {"projectId", "manuscriptVersionId", "manuscriptDigest", "hierarchyManifestId", "hierarchyProjectionDigest"},
    )
    for field in ("projectId", "manuscriptVersionId", "hierarchyManifestId"):
        _identifier(project[field], f"request.project.{field}")
    for field in ("manuscriptDigest", "hierarchyProjectionDigest"):
        if not HEX_64.fullmatch(str(project[field])):
            raise StoryboardGenerationError(f"request.project.{field} must be a SHA-256 digest")
    if not isinstance(request["sourceUnits"], list) or not 1 <= len(request["sourceUnits"]) <= MAX_SOURCE_UNITS:
        raise StoryboardGenerationError("request.sourceUnits must contain bounded hierarchy units")
    total = 0
    unit_ids: set[str] = set()
    for index, source in enumerate(request["sourceUnits"]):
        item = _exact(
            source,
            f"request.sourceUnits[{index}]",
            {"unitId", "unitType", "title", "startOffset", "endOffset", "unitDigest", "sourceChunkIds", "text"},
        )
        unit_id = _identifier(item["unitId"], f"request.sourceUnits[{index}].unitId")
        if unit_id in unit_ids:
            raise StoryboardGenerationError("request.sourceUnits repeats a unitId")
        unit_ids.add(unit_id)
        _identifier(item["unitType"], f"request.sourceUnits[{index}].unitType")
        if not isinstance(item["title"], str):
            raise StoryboardGenerationError(f"request.sourceUnits[{index}].title must be text")
        if any(isinstance(item[field], bool) or not isinstance(item[field], int) for field in ("startOffset", "endOffset")):
            raise StoryboardGenerationError(f"request.sourceUnits[{index}] offsets must be integers")
        if item["endOffset"] <= item["startOffset"] or item["endOffset"] - item["startOffset"] != len(item["text"]):
            raise StoryboardGenerationError(f"request.sourceUnits[{index}] offsets do not bound text")
        if digest_text(item["text"]) != item["unitDigest"]:
            raise StoryboardGenerationError(f"request.sourceUnits[{index}].unitDigest does not match text")
        _string_list(item["sourceChunkIds"], f"request.sourceUnits[{index}].sourceChunkIds")
        total += len(item["text"])
    if total > MAX_SOURCE_CHARS:
        raise StoryboardGenerationError(f"request source exceeds the {MAX_SOURCE_CHARS}-character bound")
    if not isinstance(request["semanticCandidates"], list) or not 1 <= len(request["semanticCandidates"]) <= MAX_SEMANTIC_CANDIDATES:
        raise StoryboardGenerationError("request.semanticCandidates must contain stored candidates")
    candidate_ids: set[str] = set()
    for index, candidate in enumerate(request["semanticCandidates"]):
        item = _exact(
            candidate,
            f"request.semanticCandidates[{index}]",
            {
                "revisionId",
                "candidateId",
                "semanticKind",
                "statement",
                "status",
                "confidence",
                "reviewStatus",
                "canonStatus",
                "sourceBinding",
                "evidence",
                "counterevidence",
                "evidenceGap",
                "alternatives",
                "envelopeDigest",
            },
        )
        revision_id = _identifier(item["revisionId"], f"request.semanticCandidates[{index}].revisionId")
        if revision_id in candidate_ids:
            raise StoryboardGenerationError("request.semanticCandidates repeats a revisionId")
        candidate_ids.add(revision_id)
        binding = item["sourceBinding"]
        if binding.get("projectId") != project["projectId"] or binding.get("manuscriptVersionId") != project["manuscriptVersionId"]:
            raise StoryboardGenerationError("semantic candidate is not bound to the accepted project head")
        if binding.get("hierarchyUnitId") not in unit_ids:
            raise StoryboardGenerationError("semantic candidate falls outside the bounded source units")
        if item["canonStatus"] != "not-canon":
            raise StoryboardGenerationError("semantic candidate input must remain explicitly non-canon")
        if not HEX_64.fullmatch(str(item["envelopeDigest"])):
            raise StoryboardGenerationError("semantic candidate envelope digest is invalid")
    if not isinstance(request["cardFindings"], list) or not 1 <= len(request["cardFindings"]) <= MAX_CARD_FINDINGS:
        raise StoryboardGenerationError("request.cardFindings must contain one to three sealed Card findings")
    protocol_ids: set[str] = set()
    for index, finding in enumerate(request["cardFindings"]):
        item = _exact(
            finding,
            f"request.cardFindings[{index}]",
            {
                "protocolRunId",
                "analysisRunId",
                "cardId",
                "cardRevisionId",
                "role",
                "applicable",
                "diagnosis",
                "action",
                "preserve",
                "successTest",
                "evidence",
                "counterevidence",
                "recordDigest",
                "provider",
                "avatarParticipation",
            },
        )
        protocol_id = _identifier(item["protocolRunId"], f"request.cardFindings[{index}].protocolRunId")
        if protocol_id in protocol_ids:
            raise StoryboardGenerationError("request.cardFindings repeats a protocolRunId")
        protocol_ids.add(protocol_id)
        if item["avatarParticipation"] != "not-invoked":
            raise StoryboardGenerationError("Card provider findings cannot be presented as Avatar participation")
        if not HEX_64.fullmatch(str(item["recordDigest"])):
            raise StoryboardGenerationError("Card finding recordDigest is invalid")
    if not isinstance(request["characters"], list) or len(request["characters"]) > 128:
        raise StoryboardGenerationError("request.characters must be a bounded array")
    character_ids: set[str] = set()
    for index, character in enumerate(request["characters"]):
        item = _exact(
            character,
            f"request.characters[{index}]",
            {"storyObjectId", "stableKey", "truthStatus", "confidence", "payload", "sourceRefs"},
        )
        character_id = _identifier(item["storyObjectId"], f"request.characters[{index}].storyObjectId")
        if character_id in character_ids:
            raise StoryboardGenerationError("request.characters repeats a storyObjectId")
        character_ids.add(character_id)
    checked_execution = _execution(request["execution"], "request.execution")
    if checked_execution["promptTemplate"] != storyboard_prompt_template():
        raise StoryboardGenerationError("request.execution.promptTemplate is unsupported")
    constraints = _exact(
        request["constraints"],
        "request.constraints",
        {
            "maximumProposals",
            "maximumScenesPerProposal",
            "maximumBeatsPerProposal",
            "exactSourceQuotesRequired",
            "explicitUnknownsRequired",
            "causalGraphRequired",
            "alternativesRemainSeparate",
        },
    )
    for field, upper in (
        ("maximumProposals", MAX_PROPOSALS),
        ("maximumScenesPerProposal", MAX_SCENES_PER_PROPOSAL),
        ("maximumBeatsPerProposal", MAX_BEATS_PER_PROPOSAL),
    ):
        value = constraints[field]
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= upper:
            raise StoryboardGenerationError(
                f"request.constraints.{field} must be an integer from 1 through {upper}"
            )
    for field in (
        "exactSourceQuotesRequired",
        "explicitUnknownsRequired",
        "causalGraphRequired",
        "alternativesRemainSeparate",
    ):
        if constraints[field] is not True:
            raise StoryboardGenerationError(f"request.constraints.{field} must remain true")
    expected_authority = {
        "outputDisposition": "proposed-story-artifacts",
        "canonMutation": False,
        "acceptedHeadWrite": False,
        "externalMutation": False,
        "avatarParticipation": "not-invoked",
    }
    if request["authority"] != expected_authority:
        raise StoryboardGenerationError("request.authority must remain proposal-only")
    expected_digest = _digest(_request_digest_material(request))
    if request["requestDigest"] != expected_digest:
        raise StoryboardGenerationError("request.requestDigest does not match the request")
    return request


def _story_value(value: Any, path: str) -> dict[str, Any]:
    item = _exact(value, path, {"status", "text", "evidenceGap"})
    status = item["status"]
    if status == "grounded-proposal":
        text = _text(item["text"], f"{path}.text", 4_000)
        if item["evidenceGap"] is not None:
            raise StoryboardGenerationError(f"{path}.evidenceGap must be null for a grounded proposal")
        normalized = " ".join(text.lower().split()).rstrip(".")
        if normalized in PLACEHOLDER_PHRASES or normalized.startswith("unknown"):
            raise StoryboardGenerationError(
                f"{path} uses a placeholder as if it were a grounded story value",
                "storyboard_placeholder_rejected",
            )
        return {"status": status, "text": text, "evidenceGap": None}
    if status == "unknown":
        if item["text"] is not None:
            raise StoryboardGenerationError(f"{path}.text must be null when the value is unknown")
        return {
            "status": status,
            "text": None,
            "evidenceGap": _text(item["evidenceGap"], f"{path}.evidenceGap", 2_000),
        }
    raise StoryboardGenerationError(f"{path}.status must be grounded-proposal or unknown")


def _values(value: Any, path: str, fields: Sequence[str]) -> dict[str, dict[str, Any]]:
    item = _exact(value, path, set(fields))
    return {field: _story_value(item[field], f"{path}.{field}") for field in fields}


def _render_value(value: Mapping[str, Any]) -> str:
    if value["status"] == "grounded-proposal":
        return str(value["text"]).strip()
    return f"Unknown — {str(value['evidenceGap']).strip()}"


def _raw_provenance(value: Any, path: str) -> dict[str, Any]:
    item = _exact(
        value,
        path,
        {"sourceCitations", "semanticCandidateRevisionIds", "cardProtocolRunIds"},
    )
    citations = item["sourceCitations"]
    if not isinstance(citations, list) or not 1 <= len(citations) <= 16:
        raise StoryboardGenerationError(f"{path}.sourceCitations must contain one through 16 citations")
    clean_citations: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index, citation in enumerate(citations):
        source = _exact(citation, f"{path}.sourceCitations[{index}]", {"unitId", "quote"})
        unit_id = _identifier(source["unitId"], f"{path}.sourceCitations[{index}].unitId")
        quote = _text(source["quote"], f"{path}.sourceCitations[{index}].quote", 4_000)
        if (unit_id, quote) in seen:
            raise StoryboardGenerationError(f"{path}.sourceCitations must not repeat a citation")
        seen.add((unit_id, quote))
        clean_citations.append({"unitId": unit_id, "quote": quote})
    return {
        "sourceCitations": clean_citations,
        "semanticCandidateRevisionIds": _string_list(
            item["semanticCandidateRevisionIds"],
            f"{path}.semanticCandidateRevisionIds",
            minimum=1,
            maximum=MAX_SEMANTIC_CANDIDATES,
        ),
        "cardProtocolRunIds": _string_list(
            item["cardProtocolRunIds"],
            f"{path}.cardProtocolRunIds",
            minimum=1,
            maximum=MAX_CARD_FINDINGS,
        ),
    }


def _causal_links(value: Any, path: str, target_field: str) -> list[dict[str, str]]:
    if not isinstance(value, list) or len(value) > MAX_BEATS_PER_PROPOSAL:
        raise StoryboardGenerationError(f"{path} must be a bounded array")
    clean: list[dict[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for index, link in enumerate(value):
        item = _exact(link, f"{path}[{index}]", {"relation", target_field, "description"})
        relation = _identifier(item["relation"], f"{path}[{index}].relation")
        if relation not in CAUSAL_RELATIONS:
            raise StoryboardGenerationError(f"{path}[{index}].relation is unsupported")
        target = _stable_key(item[target_field], f"{path}[{index}].{target_field}")
        description = _text(item["description"], f"{path}[{index}].description", 2_000)
        if (relation, target) in seen:
            raise StoryboardGenerationError(f"{path} repeats a causal target")
        seen.add((relation, target))
        clean.append({"relation": relation, target_field: target, "description": description})
    return clean


def _seal_citations(
    citations: Sequence[Mapping[str, str]],
    units: Mapping[str, Mapping[str, Any]],
    path: str,
) -> list[dict[str, Any]]:
    anchors: list[dict[str, Any]] = []
    for index, citation in enumerate(citations):
        unit_id = citation["unitId"]
        if unit_id not in units:
            raise StoryboardGenerationError(f"{path}[{index}].unitId is outside the bounded source")
        source = units[unit_id]
        quote = citation["quote"]
        first = source["text"].find(quote)
        if first < 0:
            raise StoryboardGenerationError(
                f"{path}[{index}].quote is not exact source text",
                "storyboard_fabricated_quote",
            )
        if source["text"].find(quote, first + 1) >= 0:
            raise StoryboardGenerationError(
                f"{path}[{index}].quote is ambiguous in its hierarchy unit",
                "storyboard_ambiguous_quote",
            )
        end = first + len(quote)
        anchors.append({
            "anchorId": "storyanchor-" + _digest({
                "unitId": unit_id,
                "quoteDigest": digest_text(quote),
                "unitStartOffset": first,
                "unitEndOffset": end,
            })[:24],
            "hierarchyUnitId": unit_id,
            "unitDigest": source["unitDigest"],
            "unitStartOffset": first,
            "unitEndOffset": end,
            "manuscriptStartOffset": source["startOffset"] + first,
            "manuscriptEndOffset": source["startOffset"] + end,
            "quote": quote,
            "quoteDigest": digest_text(quote),
            "truthStatus": "source-text",
        })
    return anchors


def _graph_check(
    keys: set[str],
    edges: Sequence[tuple[str, str]],
    path: str,
    *,
    require_connected: bool,
) -> None:
    adjacency: dict[str, list[str]] = {key: [] for key in keys}
    undirected: dict[str, set[str]] = {key: set() for key in keys}
    for source, target in edges:
        if target not in keys:
            raise StoryboardGenerationError(f"{path} references unknown target {target}")
        if source == target:
            raise StoryboardGenerationError(f"{path} contains a self-link")
        adjacency[source].append(target)
        undirected[source].add(target)
        undirected[target].add(source)
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node: str) -> None:
        if node in visiting:
            raise StoryboardGenerationError(f"{path} must be an acyclic causal graph")
        if node in visited:
            return
        visiting.add(node)
        for target in adjacency[node]:
            visit(target)
        visiting.remove(node)
        visited.add(node)

    for key in sorted(keys):
        visit(key)
    if require_connected and len(keys) > 1:
        if len(edges) < len(keys) - 1:
            raise StoryboardGenerationError(f"{path} does not causally connect every Beat")
        reached: set[str] = set()
        pending = [next(iter(keys))]
        while pending:
            node = pending.pop()
            if node in reached:
                continue
            reached.add(node)
            pending.extend(undirected[node] - reached)
        if reached != keys:
            raise StoryboardGenerationError(f"{path} leaves disconnected Beats")


def validate_storyboard_provider_result(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
) -> dict[str, Any]:
    checked_request = validate_storyboard_request(request)
    result = _copy(value)
    _exact(result, "providerResult", {"schemaVersion", "requestId", "proposals"})
    if result["schemaVersion"] != PROVIDER_RESULT_VERSION:
        raise StoryboardGenerationError("providerResult.schemaVersion is unsupported")
    if result["requestId"] != checked_request["requestId"]:
        raise StoryboardGenerationError("providerResult.requestId does not match the trusted request")
    constraints = checked_request["constraints"]
    if not isinstance(result["proposals"], list) or not 1 <= len(result["proposals"]) <= constraints["maximumProposals"]:
        raise StoryboardGenerationError(
            f"providerResult.proposals must contain one through {constraints['maximumProposals']} separate proposals"
        )
    units = {item["unitId"]: item for item in checked_request["sourceUnits"]}
    candidate_map = {item["revisionId"]: item for item in checked_request["semanticCandidates"]}
    card_map = {item["protocolRunId"]: item for item in checked_request["cardFindings"]}
    character_ids = {item["storyObjectId"] for item in checked_request["characters"]}
    proposal_keys: set[str] = set()
    normalized: list[dict[str, Any]] = []
    alternative_groups: set[str] = set()
    for proposal_index, raw_proposal in enumerate(result["proposals"]):
        path = f"providerResult.proposals[{proposal_index}]"
        proposal = _exact(
            raw_proposal,
            path,
            {"proposalKey", "alternativeGroupKey", "storyboard", "scenes"},
        )
        proposal_key = _stable_key(proposal["proposalKey"], f"{path}.proposalKey")
        if proposal_key in proposal_keys:
            raise StoryboardGenerationError("providerResult.proposals repeats a proposalKey")
        proposal_keys.add(proposal_key)
        alternative_group = _stable_key(proposal["alternativeGroupKey"], f"{path}.alternativeGroupKey")
        alternative_groups.add(alternative_group)
        board = _exact(proposal["storyboard"], f"{path}.storyboard", {"title", *STORYBOARD_VALUE_FIELDS})
        clean_board: dict[str, Any] = {"title": _text(board["title"], f"{path}.storyboard.title", 500)}
        clean_board.update(_values(
            {field: board[field] for field in STORYBOARD_VALUE_FIELDS},
            f"{path}.storyboard.values",
            STORYBOARD_VALUE_FIELDS,
        ))
        if not isinstance(proposal["scenes"], list) or not 1 <= len(proposal["scenes"]) <= constraints["maximumScenesPerProposal"]:
            raise StoryboardGenerationError(
                f"{path}.scenes must contain one through {constraints['maximumScenesPerProposal']} scenes"
            )
        scene_keys: set[str] = set()
        beat_keys: set[str] = set()
        clean_scenes: list[dict[str, Any]] = []
        scene_edges: list[tuple[str, str]] = []
        beat_edges: list[tuple[str, str]] = []
        for scene_index, raw_scene in enumerate(proposal["scenes"]):
            scene_path = f"{path}.scenes[{scene_index}]"
            scene = _exact(
                raw_scene,
                scene_path,
                {
                    "sceneKey",
                    "title",
                    "sourceUnitIds",
                    "values",
                    "involvedCharacterIds",
                    "causalLinks",
                    "provenance",
                    "beats",
                },
            )
            scene_key = _stable_key(scene["sceneKey"], f"{scene_path}.sceneKey")
            if scene_key in scene_keys:
                raise StoryboardGenerationError(f"{path}.scenes repeats sceneKey {scene_key}")
            scene_keys.add(scene_key)
            source_ids = _string_list(scene["sourceUnitIds"], f"{scene_path}.sourceUnitIds", minimum=1, maximum=MAX_SOURCE_UNITS)
            if not set(source_ids).issubset(units):
                raise StoryboardGenerationError(f"{scene_path}.sourceUnitIds exceed the bounded source")
            involved = _string_list(scene["involvedCharacterIds"], f"{scene_path}.involvedCharacterIds", maximum=128)
            if not set(involved).issubset(character_ids):
                raise StoryboardGenerationError(f"{scene_path}.involvedCharacterIds contain an unknown story object")
            provenance = _raw_provenance(scene["provenance"], f"{scene_path}.provenance")
            anchors = _seal_citations(provenance["sourceCitations"], units, f"{scene_path}.provenance.sourceCitations")
            if not {anchor["hierarchyUnitId"] for anchor in anchors}.issubset(source_ids):
                raise StoryboardGenerationError(f"{scene_path} cites source outside its declared sourceUnitIds")
            if not set(provenance["semanticCandidateRevisionIds"]).issubset(candidate_map):
                raise StoryboardGenerationError(f"{scene_path} cites an unselected semantic candidate")
            if not set(provenance["cardProtocolRunIds"]).issubset(card_map):
                raise StoryboardGenerationError(f"{scene_path} cites an unselected Card finding")
            for candidate_id in provenance["semanticCandidateRevisionIds"]:
                if candidate_map[candidate_id]["sourceBinding"]["hierarchyUnitId"] not in source_ids:
                    raise StoryboardGenerationError(f"{scene_path} cites a semantic candidate outside its source units")
            scene_links = _causal_links(scene["causalLinks"], f"{scene_path}.causalLinks", "targetSceneKey")
            scene_edges.extend((scene_key, link["targetSceneKey"]) for link in scene_links)
            if not isinstance(scene["beats"], list) or not scene["beats"]:
                raise StoryboardGenerationError(f"{scene_path}.beats must contain at least one Beat")
            clean_beats: list[dict[str, Any]] = []
            for beat_index, raw_beat in enumerate(scene["beats"]):
                beat_path = f"{scene_path}.beats[{beat_index}]"
                beat = _exact(
                    raw_beat,
                    beat_path,
                    {
                        "beatKey",
                        "title",
                        "sourceUnitIds",
                        "values",
                        "involvedCharacterIds",
                        "causalLinks",
                        "provenance",
                    },
                )
                beat_key = _stable_key(beat["beatKey"], f"{beat_path}.beatKey")
                if beat_key in beat_keys:
                    raise StoryboardGenerationError(f"{path} repeats beatKey {beat_key}")
                beat_keys.add(beat_key)
                beat_sources = _string_list(beat["sourceUnitIds"], f"{beat_path}.sourceUnitIds", minimum=1, maximum=MAX_SOURCE_UNITS)
                if not set(beat_sources).issubset(source_ids):
                    raise StoryboardGenerationError(f"{beat_path}.sourceUnitIds must remain within its Scene Card")
                beat_involved = _string_list(beat["involvedCharacterIds"], f"{beat_path}.involvedCharacterIds", maximum=128)
                if not set(beat_involved).issubset(character_ids):
                    raise StoryboardGenerationError(f"{beat_path}.involvedCharacterIds contain an unknown story object")
                beat_provenance = _raw_provenance(beat["provenance"], f"{beat_path}.provenance")
                beat_anchors = _seal_citations(beat_provenance["sourceCitations"], units, f"{beat_path}.provenance.sourceCitations")
                if not {anchor["hierarchyUnitId"] for anchor in beat_anchors}.issubset(beat_sources):
                    raise StoryboardGenerationError(f"{beat_path} cites source outside its declared sourceUnitIds")
                if not set(beat_provenance["semanticCandidateRevisionIds"]).issubset(candidate_map):
                    raise StoryboardGenerationError(f"{beat_path} cites an unselected semantic candidate")
                if not set(beat_provenance["cardProtocolRunIds"]).issubset(card_map):
                    raise StoryboardGenerationError(f"{beat_path} cites an unselected Card finding")
                for candidate_id in beat_provenance["semanticCandidateRevisionIds"]:
                    if candidate_map[candidate_id]["sourceBinding"]["hierarchyUnitId"] not in beat_sources:
                        raise StoryboardGenerationError(f"{beat_path} cites a semantic candidate outside its source units")
                beat_values = _values(beat["values"], f"{beat_path}.values", BEAT_VALUE_FIELDS)
                grounded_core = [
                    beat_values[field]["text"]
                    for field in CORE_BEAT_FIELDS
                    if beat_values[field]["status"] == "grounded-proposal"
                ]
                grounded_all = [
                    beat_values[field]["text"]
                    for field in BEAT_VALUE_FIELDS
                    if beat_values[field]["status"] == "grounded-proposal"
                ]
                distinct_core = {" ".join(str(item).lower().split()) for item in grounded_core}
                distinct_all = {" ".join(str(item).lower().split()) for item in grounded_all}
                if len(distinct_core) < 2 or len(distinct_all) < 3:
                    raise StoryboardGenerationError(
                        f"{beat_path} is not a meaningful causal Beat; at least two distinct grounded core values and three distinct grounded values overall are required",
                        "storyboard_placeholder_rejected",
                    )
                first_sentences = {_first_sentence(units[unit_id]["text"]) for unit_id in beat_sources}
                normalized_values = {" ".join(str(item).split()) for item in grounded_core}
                if len(normalized_values) == 1 and normalized_values.issubset(first_sentences):
                    raise StoryboardGenerationError(
                        f"{beat_path} merely repeats the first source sentence",
                        "storyboard_placeholder_rejected",
                    )
                beat_links = _causal_links(beat["causalLinks"], f"{beat_path}.causalLinks", "targetBeatKey")
                beat_edges.extend((beat_key, link["targetBeatKey"]) for link in beat_links)
                clean_beats.append({
                    "beatKey": beat_key,
                    "title": _text(beat["title"], f"{beat_path}.title", 500),
                    "sourceUnitIds": beat_sources,
                    "values": beat_values,
                    "involvedCharacterIds": beat_involved,
                    "causalLinks": beat_links,
                    "provenance": {**beat_provenance, "sourceAnchors": beat_anchors},
                })
            clean_scenes.append({
                "sceneKey": scene_key,
                "title": _text(scene["title"], f"{scene_path}.title", 500),
                "sourceUnitIds": source_ids,
                "values": _values(scene["values"], f"{scene_path}.values", SCENE_VALUE_FIELDS),
                "involvedCharacterIds": involved,
                "causalLinks": scene_links,
                "provenance": {**provenance, "sourceAnchors": anchors},
                "beats": clean_beats,
            })
        if sum(len(scene["beats"]) for scene in clean_scenes) > constraints["maximumBeatsPerProposal"]:
            raise StoryboardGenerationError(f"{path} exceeds the bounded Beat count")
        _graph_check(scene_keys, scene_edges, f"{path}.sceneCausalGraph", require_connected=False)
        _graph_check(beat_keys, beat_edges, f"{path}.beatCausalGraph", require_connected=True)
        normalized.append({
            "proposalKey": proposal_key,
            "alternativeGroupKey": alternative_group,
            "storyboard": clean_board,
            "scenes": clean_scenes,
        })
    if len(normalized) > 1 and len(alternative_groups) != 1:
        raise StoryboardGenerationError(
            "alternative proposals must remain separate while sharing one explicit alternativeGroupKey"
        )
    return {
        "schemaVersion": PROVIDER_RESULT_VERSION,
        "requestId": checked_request["requestId"],
        "proposals": normalized,
    }


def validate_storyboard_invocation(
    value: Mapping[str, Any],
    request: Mapping[str, Any],
    *,
    allow_test: bool = False,
    require_current: bool = True,
) -> dict[str, Any]:
    checked_request = validate_storyboard_request(request)
    invocation = _copy(value)
    supplied_sealed_result = invocation.pop("sealedProviderResult", None)
    _exact(
        invocation,
        "invocation",
        {
            "schemaVersion",
            "providerResult",
            "providerResultDigest",
            "executionProvenance",
            "verification",
            "authority",
        },
    )
    if invocation["schemaVersion"] != INVOCATION_VERSION:
        raise StoryboardGenerationError("invocation.schemaVersion is unsupported")
    raw_result = _copy(invocation["providerResult"])
    if invocation["providerResultDigest"] != _digest(raw_result):
        raise StoryboardGenerationError("invocation.providerResultDigest does not match providerResult")
    sealed_result = validate_storyboard_provider_result(raw_result, checked_request)
    if supplied_sealed_result is not None and supplied_sealed_result != sealed_result:
        raise StoryboardGenerationError(
            "invocation.sealedProviderResult does not match trusted sealing"
        )
    raw_execution = _copy(invocation["executionProvenance"])
    supplied_requested_at = raw_execution.pop("requestedAt", None)
    execution = _exact(
        raw_execution,
        "invocation.executionProvenance",
        {
            "invocationId",
            "providerId",
            "providerVersion",
            "adapterId",
            "adapterVersion",
            "modelId",
            "modelVersion",
            "promptTemplate",
            "startedAt",
            "completedAt",
        },
    )
    comparable = _execution({
        "invocationId": execution["invocationId"],
        "providerId": execution["providerId"],
        "providerVersion": execution["providerVersion"],
        "adapterId": execution["adapterId"],
        "adapterVersion": execution["adapterVersion"],
        "modelId": execution["modelId"],
        "modelVersion": execution["modelVersion"],
        "promptTemplate": execution["promptTemplate"],
        "requestedAt": checked_request["execution"]["requestedAt"],
    }, "invocation.executionProvenance")
    if supplied_requested_at is not None and supplied_requested_at != comparable["requestedAt"]:
        raise StoryboardGenerationError(
            "invocation.executionProvenance.requestedAt does not match the verified request"
        )
    if comparable != checked_request["execution"]:
        raise StoryboardGenerationError("provider execution does not match the verified request provenance")
    started = _timestamp(execution["startedAt"], "invocation.executionProvenance.startedAt")
    completed = _timestamp(execution["completedAt"], "invocation.executionProvenance.completedAt")
    if datetime.fromisoformat(completed.replace("Z", "+00:00")) < datetime.fromisoformat(started.replace("Z", "+00:00")):
        raise StoryboardGenerationError("provider completion precedes provider start")
    verification = _exact(
        invocation["verification"],
        "invocation.verification",
        {
            "verified",
            "providerId",
            "providerVersion",
            "adapterId",
            "adapterVersion",
            "modelId",
            "modelVersion",
            "capability",
            "verifiedAt",
            "expiresAt",
            "testOnly",
            "productionEligible",
        },
    )
    if verification["verified"] is not True:
        raise StoryboardGenerationError("storyboard provider is not verified")
    for field in ("providerId", "providerVersion", "adapterId", "adapterVersion", "modelId", "modelVersion"):
        if verification[field] != comparable[field]:
            raise StoryboardGenerationError(f"provider verification drifted at {field}")
    if verification["capability"] != {"id": "wisdom.storyboard.generate", "version": GENERATOR_VERSION}:
        raise StoryboardGenerationError("provider verification lacks the exact storyboard capability")
    verified_at = _timestamp(verification["verifiedAt"], "invocation.verification.verifiedAt")
    expires_at = _timestamp(verification["expiresAt"], "invocation.verification.expiresAt")
    now = datetime.now(timezone.utc)
    expires = datetime.fromisoformat(expires_at.replace("Z", "+00:00"))
    completed_time = datetime.fromisoformat(completed.replace("Z", "+00:00"))
    if completed_time > expires:
        raise StoryboardGenerationError(
            "storyboard provider verification expired before completion"
        )
    if require_current and expires <= now:
        raise StoryboardGenerationError("storyboard provider verification is expired")
    if datetime.fromisoformat(verified_at.replace("Z", "+00:00")) > now:
        raise StoryboardGenerationError("storyboard provider verification is from the future")
    if not isinstance(verification["testOnly"], bool) or not isinstance(verification["productionEligible"], bool):
        raise StoryboardGenerationError("provider verification eligibility flags must be boolean")
    if (verification["testOnly"] or not verification["productionEligible"]) and not allow_test:
        raise StoryboardGenerationError(
            "test-only storyboard providers cannot produce production proposals",
            "storyboard_provider_not_production_eligible",
        )
    authority = invocation["authority"]
    if authority != {
        "outputDisposition": "proposed-story-artifacts",
        "canonMutationPerformed": False,
        "acceptedHeadWritePerformed": False,
        "externalMutationPerformed": False,
        "avatarParticipation": "not-invoked",
    }:
        raise StoryboardGenerationError("provider invocation violated proposal-only authority")
    return {
        "schemaVersion": INVOCATION_VERSION,
        "providerResult": raw_result,
        "sealedProviderResult": sealed_result,
        "providerResultDigest": invocation["providerResultDigest"],
        "executionProvenance": {
            **comparable,
            "startedAt": started,
            "completedAt": completed,
        },
        "verification": verification,
        "authority": authority,
    }


def _artifact_key(
    generation_key: str,
    proposal_key: str,
    artifact_type: str,
    local_key: str,
) -> str:
    seed = f"{generation_key}/{proposal_key}/{artifact_type}/{local_key}"
    clean = re.sub(r"[^a-zA-Z0-9._:/-]+", "-", seed).strip("-/")
    suffix = _digest(seed)[:12]
    return f"{clean[:180 - len(suffix)]}-{suffix}"


def _target_first_order(keys: Sequence[str], edges: Sequence[tuple[str, str]]) -> list[str]:
    adjacency: dict[str, list[str]] = {key: [] for key in keys}
    for source, target in edges:
        adjacency[source].append(target)
    visited: set[str] = set()
    order: list[str] = []

    def visit(key: str) -> None:
        if key in visited:
            return
        for target in sorted(adjacency[key]):
            visit(target)
        visited.add(key)
        order.append(key)

    for key in keys:
        visit(key)
    return order


class CardGuidedStoryboardGenerator:
    """Generate durable proposal-only story artifacts through a verified provider.

    The provider supplies literary judgments and exact quotes. This trusted
    boundary supplies IDs, offsets, hashes, source/Card bindings, unknown-state
    enforcement, graph validation, and append-only StoryboardStore writes.
    """

    def __init__(self, db: Database, provider: StoryboardProvider):
        self.db = db
        self.provider = provider
        self.hierarchies = HierarchyStore(db)
        self.semantic_candidates = SemanticDistillationStore(db)
        self.storyboards = StoryboardStore(db)

    def _project_snapshot(
        self,
        project_id: str,
        source_unit_ids: Sequence[str],
    ) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
        project = self.db.one("SELECT * FROM projects WHERE id=?", (project_id,))
        if not project:
            raise KeyError(project_id)
        version_id = project["current_manuscript_version_id"]
        if not version_id:
            raise StoryboardGenerationError("project has no accepted manuscript head")
        version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        if not version:
            raise StoryboardGenerationError("accepted manuscript head is missing")
        hierarchy = self.hierarchies.inspect(project_id, version_id)
        ids = _string_list(
            list(source_unit_ids),
            "sourceUnitIds",
            minimum=1,
            maximum=MAX_SOURCE_UNITS,
        )
        active = {item["unitId"]: item for item in hierarchy["units"]}
        missing = sorted(set(ids) - set(active))
        if missing:
            raise StoryboardGenerationError(
                "sourceUnitIds are not active in the accepted hierarchy: " + ", ".join(missing)
            )
        source_units: list[dict[str, Any]] = []
        for unit_id in ids:
            unit = active[unit_id]
            source_units.append({
                "unitId": unit_id,
                "unitType": unit["type"],
                "title": str(unit.get("title") or ""),
                "startOffset": unit["startOffset"],
                "endOffset": unit["endOffset"],
                "unitDigest": unit["contentDigest"],
                "sourceChunkIds": list(unit["sourceChunkIds"]),
                "text": version["content"][unit["startOffset"]:unit["endOffset"]],
            })
        if sum(len(unit["text"]) for unit in source_units) > MAX_SOURCE_CHARS:
            raise StoryboardGenerationError(
                f"selected source units exceed the {MAX_SOURCE_CHARS}-character provider bound"
            )
        project_binding = {
            "projectId": project_id,
            "manuscriptVersionId": version_id,
            "manuscriptDigest": version["content_digest"],
            "hierarchyManifestId": hierarchy["manifestId"],
            "hierarchyProjectionDigest": hierarchy["projectionDigest"],
        }
        return project_binding, version, source_units

    def _candidate_inputs(
        self,
        project_id: str,
        version_id: str,
        source_unit_ids: set[str],
        revision_ids: Sequence[str],
    ) -> list[dict[str, Any]]:
        ids = _string_list(
            list(revision_ids),
            "semanticCandidateRevisionIds",
            minimum=1,
            maximum=MAX_SEMANTIC_CANDIDATES,
        )
        result: list[dict[str, Any]] = []
        for revision_id in ids:
            candidate = self.semantic_candidates.get_candidate(
                project_id,
                revision_id,
                include_history=True,
            )
            if not candidate:
                raise StoryboardGenerationError(
                    f"semantic candidate is not stored in this project: {revision_id}"
                )
            if candidate["review"]["status"] == "rejected":
                raise StoryboardGenerationError(
                    "rejected semantic candidates cannot guide a new storyboard",
                    "storyboard_candidate_rejected",
                )
            binding = candidate["sourceBinding"]
            if binding["manuscriptVersionId"] != version_id:
                raise StoryboardGenerationError("semantic candidate is not bound to the accepted manuscript head")
            if binding["hierarchyUnitId"] not in source_unit_ids:
                raise StoryboardGenerationError("semantic candidate is outside the selected hierarchy source")
            result.append({
                "revisionId": candidate["revisionId"],
                "candidateId": candidate["candidateId"],
                "semanticKind": candidate["semanticKind"],
                "statement": candidate["statement"],
                "status": candidate["status"],
                "confidence": candidate["confidence"],
                "reviewStatus": candidate["review"]["status"],
                "canonStatus": candidate["review"]["canonStatus"],
                "sourceBinding": _copy(candidate["sourceBinding"]),
                "evidence": _copy(candidate["evidence"]),
                "counterevidence": _copy(candidate["counterevidence"]),
                "evidenceGap": candidate["evidenceGap"],
                "alternatives": _copy(candidate["alternatives"]),
                "envelopeDigest": candidate["envelopeDigest"],
            })
        return result

    def _card_inputs(
        self,
        project_id: str,
        version: Mapping[str, Any],
        protocol_run_ids: Sequence[str],
        source_scope_ids: set[str],
    ) -> list[dict[str, Any]]:
        ids = _string_list(
            list(protocol_run_ids),
            "cardProtocolRunIds",
            minimum=1,
            maximum=MAX_CARD_FINDINGS,
        )
        placeholders = ",".join("?" for _ in ids)
        rows = self.db.all(
            f"""SELECT r.record_json,r.run_id FROM card_run_records r
                JOIN analysis_runs a ON a.id=r.run_id
                  WHERE a.project_id=? AND r.id IN ({placeholders})
                ORDER BY r.rowid""",
            (project_id, *ids),
        )
        available: dict[str, tuple[dict[str, Any], str]] = {}
        for row in rows:
            record = json_load(row["record_json"], {})
            try:
                checked = validate_card_protocol_run(record)
            except CardProtocolError as error:
                raise StoryboardGenerationError(
                    f"stored Card protocol record failed replay: {error}",
                    "storyboard_card_finding_invalid",
                ) from error
            available[checked["protocolRunId"]] = (checked, row["run_id"])
        missing = [protocol_id for protocol_id in ids if protocol_id not in available]
        if missing:
            raise StoryboardGenerationError(
                "sealed Card protocol runs are missing from this project: " + ", ".join(missing)
            )
        current_card_revisions = {
            row["id"]: row["current_revision_id"]
            for row in self.db.all("SELECT id,current_revision_id FROM cards")
        }
        result: list[dict[str, Any]] = []
        for protocol_id in ids:
            record, analysis_run_id = available[protocol_id]
            validation = record["sourceValidation"]
            if record["manuscriptVersionId"] != version["id"]:
                raise StoryboardGenerationError("Card finding is not bound to the accepted manuscript head")
            if validation["acceptedHeadDigest"] != version["content_digest"]:
                raise StoryboardGenerationError("Card finding accepted-head digest is stale")
            if current_card_revisions.get(record["cardId"]) != record["cardRevisionId"]:
                raise StoryboardGenerationError(
                    "Card finding is not bound to the current Card revision",
                    "storyboard_card_finding_card_revision_stale",
                )
            if record["evaluationUnitId"] not in source_scope_ids:
                raise StoryboardGenerationError(
                    "Card finding is outside the selected hierarchy source",
                    "storyboard_card_finding_out_of_scope",
                )
            if record["avatarParticipation"] != "not-invoked":
                raise StoryboardGenerationError("Card provider finding falsely claims Avatar participation")
            result.append({
                "protocolRunId": protocol_id,
                "analysisRunId": analysis_run_id,
                "cardId": record["cardId"],
                "cardRevisionId": record["cardRevisionId"],
                "role": record["role"],
                "applicable": record["applicable"],
                "diagnosis": record["diagnosis"],
                "action": _copy(record["action"]),
                "preserve": _copy(record["preserve"]),
                "successTest": _copy(record["successTest"]),
                "evidence": _copy(record["evidence"]),
                "counterevidence": _copy(record["counterevidence"]),
                "recordDigest": record["recordDigest"],
                "provider": {
                    "providerId": record["providerId"],
                    "modelId": record["modelId"],
                    "truthStatus": record["truthStatus"],
                    "providerResponseDigest": record["providerResponseDigest"],
                },
                "avatarParticipation": "not-invoked",
            })
        return result

    def _character_inputs(self, project_id: str) -> list[dict[str, Any]]:
        rows = self.db.all(
            """SELECT o.id,o.stable_key,r.truth_status,r.confidence,r.payload_json,r.source_refs_json
               FROM story_objects o JOIN story_object_revisions r ON r.id=o.current_revision_id
               WHERE o.project_id=? AND o.object_type='character'
               ORDER BY o.stable_key,o.id LIMIT 128""",
            (project_id,),
        )
        return [{
            "storyObjectId": row["id"],
            "stableKey": row["stable_key"],
            "truthStatus": row["truth_status"],
            "confidence": row["confidence"],
            "payload": json_load(row["payload_json"], {}),
            "sourceRefs": json_load(row["source_refs_json"], []),
        } for row in rows]

    def build_request(
        self,
        project_id: str,
        *,
        generation_key: str,
        source_unit_ids: Sequence[str],
        semantic_candidate_revision_ids: Sequence[str],
        card_protocol_run_ids: Sequence[str],
        allow_test: bool = False,
    ) -> dict[str, Any]:
        generation_key = _stable_key(generation_key, "generationKey")
        project, version, source_units = self._project_snapshot(project_id, source_unit_ids)
        candidates = self._candidate_inputs(
            project_id,
            version["id"],
            {unit["unitId"] for unit in source_units},
            semantic_candidate_revision_ids,
        )
        source_scope_ids = {
            source_id
            for unit in source_units
            for source_id in [unit["unitId"], *unit["sourceChunkIds"]]
        }
        cards = self._card_inputs(
            project_id,
            version,
            card_protocol_run_ids,
            source_scope_ids,
        )
        invocation_id = new_id("storygen-invocation")
        requested_at = utc_now()
        provenance = self.provider.storyboard_provenance(
            invocation_id=invocation_id,
            requested_at=requested_at,
            allow_test=allow_test,
        )
        execution = _execution(provenance, "provider.storyboardProvenance")
        if execution["invocationId"] != invocation_id or execution["requestedAt"] != requested_at:
            raise StoryboardGenerationError("provider substituted the trusted invocation identity or request time")
        if execution["promptTemplate"] != storyboard_prompt_template():
            raise StoryboardGenerationError("provider storyboard prompt provenance is unsupported")
        request: dict[str, Any] = {
            "schemaVersion": REQUEST_VERSION,
            "generator": {"id": GENERATOR_ID, "version": GENERATOR_VERSION},
            "requestId": "",
            "requestDigest": "",
            "generationKey": generation_key,
            "project": project,
            "sourceUnits": source_units,
            "semanticCandidates": candidates,
            "cardFindings": cards,
            "characters": self._character_inputs(project_id),
            "execution": execution,
            "constraints": {
                "maximumProposals": MAX_PROPOSALS,
                "maximumScenesPerProposal": min(MAX_SCENES_PER_PROPOSAL, len(source_units)),
                "maximumBeatsPerProposal": min(
                    MAX_BEATS_PER_PROPOSAL,
                    max(2, len(source_units) * 4),
                ),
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
        identity = {key: value for key, value in request.items() if key not in {"requestId", "requestDigest"}}
        request["requestId"] = "storyreq-" + _digest(identity)[:24]
        request["requestDigest"] = _digest(_request_digest_material(request))
        return validate_storyboard_request(request)

    @staticmethod
    def _artifact_notes(
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        provenance: Mapping[str, Any],
    ) -> str:
        card_map = {item["protocolRunId"]: item for item in request["cardFindings"]}
        document = {
            "schemaVersion": ARTIFACT_PROVENANCE_VERSION,
            "generator": {"id": GENERATOR_ID, "version": GENERATOR_VERSION},
            "requestId": request["requestId"],
            "requestDigest": request["requestDigest"],
            "providerResultDigest": invocation["providerResultDigest"],
            "provider": _copy(invocation["executionProvenance"]),
            "verification": _copy(invocation["verification"]),
            "sourceAnchors": _copy(provenance["sourceAnchors"]),
            "semanticCandidateRevisionIds": list(provenance["semanticCandidateRevisionIds"]),
            "cardFindings": [{
                "protocolRunId": protocol_id,
                "analysisRunId": card_map[protocol_id]["analysisRunId"],
                "cardId": card_map[protocol_id]["cardId"],
                "cardRevisionId": card_map[protocol_id]["cardRevisionId"],
                "recordDigest": card_map[protocol_id]["recordDigest"],
            } for protocol_id in provenance["cardProtocolRunIds"]],
            "authority": {
                "decisionState": "proposed",
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }
        document["provenanceDigest"] = _digest(document)
        return _canonical_json(document)

    def _create_artifacts(
        self,
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        actor_id: str,
    ) -> list[dict[str, Any]]:
        result = invocation["sealedProviderResult"]
        project_id = request["project"]["projectId"]
        version_id = request["project"]["manuscriptVersionId"]
        projection_digest = request["project"]["hierarchyProjectionDigest"]
        card_map = {item["protocolRunId"]: item for item in request["cardFindings"]}
        artifact_ids: dict[tuple[str, str, str], str] = {}
        stable_keys: dict[tuple[str, str, str], str] = {}
        for proposal in result["proposals"]:
            proposal_key = proposal["proposalKey"]
            board_key = _artifact_key(request["generationKey"], proposal_key, "storyboard", "root")
            stable_keys[(proposal_key, "storyboard", "root")] = board_key
            artifact_ids[(proposal_key, "storyboard", "root")] = stable_story_artifact_id(project_id, "storyboard", board_key)
            for scene in proposal["scenes"]:
                scene_key = _artifact_key(request["generationKey"], proposal_key, "scene", scene["sceneKey"])
                stable_keys[(proposal_key, "scene", scene["sceneKey"])] = scene_key
                artifact_ids[(proposal_key, "scene", scene["sceneKey"])] = stable_story_artifact_id(project_id, "scene-card", scene_key)
                for beat in scene["beats"]:
                    beat_key = _artifact_key(request["generationKey"], proposal_key, "beat", beat["beatKey"])
                    stable_keys[(proposal_key, "beat", beat["beatKey"])] = beat_key
                    artifact_ids[(proposal_key, "beat", beat["beatKey"])] = stable_story_artifact_id(project_id, "beat", beat_key)
        if len(set(artifact_ids.values())) != len(artifact_ids):
            raise StoryboardGenerationError("provider proposal keys collapse to duplicate artifact identities")

        def existing_artifact(
            artifact_id: str,
            artifact_type: str,
            stable_key: str,
        ) -> dict[str, Any] | None:
            """Replay an exact artifact created by this invocation after interruption.

            StoryboardStore writes one append-only artifact at a time. A process
            interruption can therefore leave a valid prefix. Deterministic IDs
            let the durable job resume that prefix, but only when its immutable
            first revision proves it came from this exact verified invocation.
            Human-revised or unrelated collisions still fail closed.
            """

            stored = self.storyboards.get(project_id, artifact_id, include_history=True)
            if stored is None:
                return None
            revision = stored.get("revision", {})
            history = stored.get("history", [])
            provenance = revision.get("provenance", {}) if isinstance(revision, Mapping) else {}
            notes = json_load(provenance.get("notes"), {}) if isinstance(provenance, Mapping) else {}
            exact = (
                stored.get("artifactType") == artifact_type
                and stored.get("stableKey") == stable_key
                and len(history) == 1
                and revision.get("revisionNumber") == 1
                and revision.get("decisionState") == "proposed"
                and provenance.get("origin") == "verified-provider"
                and provenance.get("method") == f"{GENERATOR_ID}/{GENERATOR_VERSION}"
                and provenance.get("providerInvocationId")
                == invocation["executionProvenance"]["invocationId"]
                and notes.get("requestId") == request["requestId"]
                and notes.get("requestDigest") == request["requestDigest"]
                and notes.get("providerResultDigest") == invocation["providerResultDigest"]
            )
            if not exact:
                raise StoryboardGenerationError(
                    "generationKey collides with an artifact outside this exact interrupted invocation",
                    "storyboard_generation_identity_exists",
                )
            replayed = _copy(stored)
            replayed["manuscriptHeadUnchanged"] = True
            replayed["projectionDigest"] = self.storyboards.projection_digest(project_id)
            return replayed
        created: list[dict[str, Any]] = []
        for proposal in result["proposals"]:
            proposal_key = proposal["proposalKey"]
            all_units = sorted({unit_id for scene in proposal["scenes"] for unit_id in scene["sourceUnitIds"]})
            all_provenance = {
                "sourceAnchors": [
                    anchor
                    for scene in proposal["scenes"]
                    for anchor in scene["provenance"]["sourceAnchors"]
                ],
                "semanticCandidateRevisionIds": sorted({
                    revision_id
                    for scene in proposal["scenes"]
                    for revision_id in scene["provenance"]["semanticCandidateRevisionIds"]
                }),
                "cardProtocolRunIds": sorted({
                    protocol_id
                    for scene in proposal["scenes"]
                    for protocol_id in scene["provenance"]["cardProtocolRunIds"]
                }),
            }
            board_values = proposal["storyboard"]
            board = existing_artifact(
                artifact_ids[(proposal_key, "storyboard", "root")],
                "storyboard",
                stable_keys[(proposal_key, "storyboard", "root")],
            ) or self.storyboards.create(
                project_id,
                "storyboard",
                stable_keys[(proposal_key, "storyboard", "root")],
                {
                    "title": board_values["title"],
                    **{field: _render_value(board_values[field]) for field in STORYBOARD_VALUE_FIELDS},
                },
                decision_state="proposed",
                source_unit_ids=all_units,
                manuscript_version_id=version_id,
                hierarchy_projection_digest=projection_digest,
                card_refs=list({
                    (card_map[protocol_id]["cardId"], card_map[protocol_id]["cardRevisionId"]): {
                        "cardId": card_map[protocol_id]["cardId"],
                        "cardRevisionId": card_map[protocol_id]["cardRevisionId"],
                    }
                    for protocol_id in all_provenance["cardProtocolRunIds"]
                }.values()),
                run_ids=sorted({card_map[protocol_id]["analysisRunId"] for protocol_id in all_provenance["cardProtocolRunIds"]}),
                alternative_group_key=f"storygen/{request['generationKey']}/{proposal['alternativeGroupKey']}/storyboard",
                provenance={
                    "origin": "verified-provider",
                    "method": f"{GENERATOR_ID}/{GENERATOR_VERSION}",
                    "notes": self._artifact_notes(request, invocation, all_provenance),
                    "providerId": invocation["executionProvenance"]["providerId"],
                    "modelId": invocation["executionProvenance"]["modelId"],
                    "providerInvocationId": invocation["executionProvenance"]["invocationId"],
                },
                actor_id=actor_id,
            )
            created.append(board)
            scene_map = {scene["sceneKey"]: scene for scene in proposal["scenes"]}
            scene_edges = [
                (scene["sceneKey"], link["targetSceneKey"])
                for scene in proposal["scenes"]
                for link in scene["causalLinks"]
            ]
            for scene_key in _target_first_order(list(scene_map), scene_edges):
                scene = scene_map[scene_key]
                provenance = scene["provenance"]
                scene_artifact = existing_artifact(
                    artifact_ids[(proposal_key, "scene", scene_key)],
                    "scene-card",
                    stable_keys[(proposal_key, "scene", scene_key)],
                ) or self.storyboards.create(
                    project_id,
                    "scene-card",
                    stable_keys[(proposal_key, "scene", scene_key)],
                    {
                        "title": scene["title"],
                        **{field: _render_value(scene["values"][field]) for field in SCENE_VALUE_FIELDS},
                        "causalLinks": [{
                            "relation": link["relation"],
                            "artifactId": artifact_ids[(proposal_key, "scene", link["targetSceneKey"])],
                            "description": link["description"],
                        } for link in scene["causalLinks"]],
                        "involvedCharacterIds": scene["involvedCharacterIds"],
                    },
                    decision_state="proposed",
                    source_unit_ids=scene["sourceUnitIds"],
                    manuscript_version_id=version_id,
                    hierarchy_projection_digest=projection_digest,
                    story_object_ids=scene["involvedCharacterIds"],
                    card_refs=list({
                        (card_map[protocol_id]["cardId"], card_map[protocol_id]["cardRevisionId"]): {
                            "cardId": card_map[protocol_id]["cardId"],
                            "cardRevisionId": card_map[protocol_id]["cardRevisionId"],
                        }
                        for protocol_id in provenance["cardProtocolRunIds"]
                    }.values()),
                    run_ids=sorted({card_map[protocol_id]["analysisRunId"] for protocol_id in provenance["cardProtocolRunIds"]}),
                    parent_artifact_id=board["artifactId"],
                    alternative_group_key=f"storygen/{request['generationKey']}/scene/{scene_key}",
                    provenance={
                        "origin": "verified-provider",
                        "method": f"{GENERATOR_ID}/{GENERATOR_VERSION}",
                        "notes": self._artifact_notes(request, invocation, provenance),
                        "providerId": invocation["executionProvenance"]["providerId"],
                        "modelId": invocation["executionProvenance"]["modelId"],
                        "providerInvocationId": invocation["executionProvenance"]["invocationId"],
                    },
                    actor_id=actor_id,
                )
                created.append(scene_artifact)
            beat_map = {
                beat["beatKey"]: (scene, beat)
                for scene in proposal["scenes"]
                for beat in scene["beats"]
            }
            beat_edges = [
                (beat["beatKey"], link["targetBeatKey"])
                for _scene, beat in beat_map.values()
                for link in beat["causalLinks"]
            ]
            for beat_key in _target_first_order(list(beat_map), beat_edges):
                scene, beat = beat_map[beat_key]
                provenance = beat["provenance"]
                beat_artifact = existing_artifact(
                    artifact_ids[(proposal_key, "beat", beat_key)],
                    "beat",
                    stable_keys[(proposal_key, "beat", beat_key)],
                ) or self.storyboards.create(
                    project_id,
                    "beat",
                    stable_keys[(proposal_key, "beat", beat_key)],
                    {
                        "title": beat["title"],
                        **{field: _render_value(beat["values"][field]) for field in BEAT_VALUE_FIELDS},
                        "causalLinks": [{
                            "relation": link["relation"],
                            "artifactId": artifact_ids[(proposal_key, "beat", link["targetBeatKey"])],
                            "description": link["description"],
                        } for link in beat["causalLinks"]],
                        "involvedCharacterIds": beat["involvedCharacterIds"],
                    },
                    decision_state="proposed",
                    source_unit_ids=beat["sourceUnitIds"],
                    manuscript_version_id=version_id,
                    hierarchy_projection_digest=projection_digest,
                    story_object_ids=beat["involvedCharacterIds"],
                    card_refs=list({
                        (card_map[protocol_id]["cardId"], card_map[protocol_id]["cardRevisionId"]): {
                            "cardId": card_map[protocol_id]["cardId"],
                            "cardRevisionId": card_map[protocol_id]["cardRevisionId"],
                        }
                        for protocol_id in provenance["cardProtocolRunIds"]
                    }.values()),
                    run_ids=sorted({card_map[protocol_id]["analysisRunId"] for protocol_id in provenance["cardProtocolRunIds"]}),
                    parent_artifact_id=artifact_ids[(proposal_key, "scene", scene["sceneKey"])],
                    alternative_group_key=f"storygen/{request['generationKey']}/beat/{beat_key}",
                    provenance={
                        "origin": "verified-provider",
                        "method": f"{GENERATOR_ID}/{GENERATOR_VERSION}",
                        "notes": self._artifact_notes(request, invocation, provenance),
                        "providerId": invocation["executionProvenance"]["providerId"],
                        "modelId": invocation["executionProvenance"]["modelId"],
                        "providerInvocationId": invocation["executionProvenance"]["invocationId"],
                    },
                    actor_id=actor_id,
                )
                created.append(beat_artifact)
        return created

    def generate(
        self,
        project_id: str,
        *,
        generation_key: str,
        source_unit_ids: Sequence[str],
        semantic_candidate_revision_ids: Sequence[str],
        card_protocol_run_ids: Sequence[str],
        allow_test: bool = False,
    ) -> dict[str, Any]:
        request = self.build_request(
            project_id,
            generation_key=generation_key,
            source_unit_ids=source_unit_ids,
            semantic_candidate_revision_ids=semantic_candidate_revision_ids,
            card_protocol_run_ids=card_protocol_run_ids,
            allow_test=allow_test,
        )
        raw_invocation = self.provider.invoke_storyboard(request, allow_test=allow_test)
        invocation = validate_storyboard_invocation(raw_invocation, request, allow_test=allow_test)
        return self.materialize(
            request,
            invocation,
            allow_test=allow_test,
            require_current_verification=True,
        )

    def materialize(
        self,
        request: Mapping[str, Any],
        invocation: Mapping[str, Any],
        *,
        allow_test: bool = False,
        require_current_verification: bool = False,
    ) -> dict[str, Any]:
        """Idempotently materialize a sealed provider result after checkpointing.

        A durable job checkpoints the exact validated invocation before writes.
        On restart, this method may replay a prefix created by that same
        invocation and creates only missing proposal artifacts. Verification
        must have been current when the provider completed; it need not still
        be current merely to finish local append-only materialization.
        """

        checked_request = validate_storyboard_request(request)
        checked_invocation = validate_storyboard_invocation(
            invocation,
            checked_request,
            allow_test=allow_test,
            require_current=require_current_verification,
        )
        project_id = checked_request["project"]["projectId"]
        accepted_head = checked_request["project"]["manuscriptVersionId"]
        current = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        )
        if not current or current["current_manuscript_version_id"] != accepted_head:
            raise StoryboardGenerationError(
                "accepted manuscript head changed during provider storyboarding",
                "storyboard_accepted_head_drift",
            )
        actor_id = (
            f"provider-model:{checked_invocation['executionProvenance']['providerId']}:"
            f"{checked_invocation['executionProvenance']['modelId']}"
        )
        artifacts = self._create_artifacts(checked_request, checked_invocation, actor_id)
        current = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (project_id,),
        )
        if not current or current["current_manuscript_version_id"] != accepted_head:
            raise StoryboardGenerationError("storyboard generation attempted to mutate the accepted manuscript head")
        generation_id = "storygen-" + _digest({
            "requestDigest": checked_request["requestDigest"],
            "providerResultDigest": checked_invocation["providerResultDigest"],
        })[:24]
        event_payload = {
                "projectId": project_id,
                "generationKey": checked_request["generationKey"],
                "requestId": checked_request["requestId"],
                "requestDigest": checked_request["requestDigest"],
                "providerResultDigest": checked_invocation["providerResultDigest"],
                "providerId": checked_invocation["executionProvenance"]["providerId"],
                "providerVersion": checked_invocation["executionProvenance"]["providerVersion"],
                "modelId": checked_invocation["executionProvenance"]["modelId"],
                "modelVersion": checked_invocation["executionProvenance"]["modelVersion"],
                "artifactIds": [artifact["artifactId"] for artifact in artifacts],
                "artifactRevisionIds": [artifact["currentRevisionId"] for artifact in artifacts],
                "proposalCount": len(checked_invocation["sealedProviderResult"]["proposals"]),
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "avatarParticipation": "not-invoked",
        }
        existing_event = self.db.one(
            """SELECT id,payload_json FROM events
               WHERE event_type='storyboard-generation.completed'
                 AND aggregate_type='storyboard-generation' AND aggregate_id=?
               ORDER BY sequence LIMIT 1""",
            (generation_id,),
        )
        if existing_event is not None:
            if json_load(existing_event["payload_json"], {}) != event_payload:
                raise StoryboardGenerationError(
                    "stored storyboard completion conflicts with exact materialization",
                    "storyboard_generation_identity_exists",
                )
            event_id = existing_event["id"]
        else:
            event_id = self.db.append_event(
                "storyboard-generation.completed",
                "storyboard-generation",
                generation_id,
                event_payload,
                actor_id=actor_id,
                causation_id=checked_invocation["executionProvenance"]["invocationId"],
                correlation_id=generation_id,
            )
        return {
            "ok": True,
            "schemaVersion": GENERATION_VERSION,
            "generator": {"id": GENERATOR_ID, "version": GENERATOR_VERSION},
            "generationId": generation_id,
            "generationKey": checked_request["generationKey"],
            "projectId": project_id,
            "manuscriptVersionId": accepted_head,
            "requestId": checked_request["requestId"],
            "requestDigest": checked_request["requestDigest"],
            "providerResultDigest": checked_invocation["providerResultDigest"],
            "provider": _copy(checked_invocation["executionProvenance"]),
            "verification": _copy(checked_invocation["verification"]),
            "proposals": _copy(checked_invocation["sealedProviderResult"]["proposals"]),
            "artifacts": artifacts,
            "eventId": event_id,
            "authority": {
                "decisionState": "proposed",
                "alternativesRemainSeparate": True,
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
                "participantType": "provider-model",
            },
        }
