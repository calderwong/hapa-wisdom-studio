from __future__ import annotations

import copy
import hashlib
import re
from typing import Any, Mapping, Protocol, Sequence

from .analysis import WisdomEngine
from .db import Database, json_dump, json_load, utc_now
from .partial_merge import PartialMergeStore
from .providers import ProviderRegistry
from .storyboard_service import StoryboardGenerationService
from .tool_authority import (
    ToolAuthorityError,
    ToolAuthorityStore,
    authority_target,
)
from .writer_generation import WriterGenerationStore, validate_writer_generation_command


STORE_VERSION = "hapa-mode-orchestrator/1.0.0"
COMMAND_VERSION = "hapa.mode-orchestration-command.v1"
EXECUTION_RESULT_VERSION = "hapa.mode-execution-result.v1"
RUN_VERSION = "hapa.mode-orchestration-run.v1"
LIST_VERSION = "hapa.mode-orchestration-list.v1"
REPLAY_VERSION = "hapa.mode-orchestration-replay.v1"
RECOVERY_VERSION = "hapa.mode-orchestration-recovery.v1"
RECOMMENDATION_VERSION = "hapa.card-recommendation.v1"
READINESS_VERSION = "hapa.mode-orchestration-readiness.v1"

MODES = ("evaluate", "recommend", "enhance", "storyboard", "generate", "update")

_IDENTIFIER_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,299}$")
_DIGEST_RE = re.compile(r"^[a-f0-9]{64}$")

_ANALYSIS_REQUEST_FIELDS = {
    "activationBundleIds",
    "agentRoster",
    "baselineMeasures",
    "boundaryContext",
    "cardAdvocateTimeoutSeconds",
    "cardIds",
    "changeBudget",
    "context",
    "developmentStage",
    "evaluationUnitId",
    "executionPath",
    "forbiddenOperations",
    "genreContract",
    "historyWindow",
    "intentStatement",
    "knownState",
    "manuscriptVersionId",
    "mode",
    "observedSymptoms",
    "projectId",
    "protectedInvariants",
    "satisfiedCardIds",
    "targetId",
    "unitType",
    "writing",
}

_AUTHORITY_COMMON = {
    "proposalOnly": True,
    "mergeAllowed": False,
    "applyAllowed": False,
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "storyStateMutationPerformed": False,
    "externalMutationPerformed": False,
    "humanDecisionRequired": True,
}

MODE_AUTHORITY: dict[str, dict[str, Any]] = {
    "evaluate": {
        **_AUTHORITY_COMMON,
        "scope": "card-evaluation-only",
        "outputDisposition": "card-analysis-and-revision-proposal",
        "proseRewriteAllowed": False,
        "proseRewritePerformed": False,
        "exactTargetRequired": False,
    },
    "recommend": {
        **_AUTHORITY_COMMON,
        "scope": "sealed-card-recommendation-only",
        "outputDisposition": "bounded-recommendation",
        "proseRewriteAllowed": False,
        "proseRewritePerformed": False,
        "exactTargetRequired": False,
    },
    "enhance": {
        **_AUTHORITY_COMMON,
        "scope": "card-bound-existing-prose-enhancement",
        "outputDisposition": "inert-peer-branch-variants",
        "proseRewriteAllowed": True,
        "proseRewritePerformed": True,
        "exactTargetRequired": True,
    },
    "storyboard": {
        **_AUTHORITY_COMMON,
        "scope": "card-guided-story-architecture",
        "outputDisposition": "proposed-story-artifacts",
        "proseRewriteAllowed": False,
        "proseRewritePerformed": False,
        "exactTargetRequired": True,
    },
    "generate": {
        **_AUTHORITY_COMMON,
        "scope": "bounded-prose-generation",
        "outputDisposition": "inert-peer-branch-variants",
        "proseRewriteAllowed": True,
        "proseRewritePerformed": True,
        "exactTargetRequired": True,
    },
    "update": {
        **_AUTHORITY_COMMON,
        "scope": "exact-target-update-selection",
        "outputDisposition": "inert-partial-update-decision",
        "proseRewriteAllowed": False,
        "proseRewritePerformed": False,
        "exactTargetRequired": True,
    },
}

TRUTH_BOUNDARY = (
    "A mode receipt proves which closed contract dispatched which domain workflow and records its immutable "
    "result reference. Evaluate and Recommend cannot create prose. Storyboard cannot change manuscript prose. "
    "Enhance and Generate may create only inert peer-branch variants, and Generate has no merge authority. "
    "Update requires an exact Patch Preview revision target and records only an inert human selection. No mode "
    "receipt accepts prose, moves the accepted manuscript head, promotes canon, or proves Avatar participation."
)


class ModeOrchestrationError(RuntimeError):
    """A mode command, authority boundary, or immutable receipt failed closed."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status: int = 409,
        details: Mapping[str, Any] | None = None,
    ):
        self.code = code
        self.status = status
        self.details = copy.deepcopy(dict(details or {}))
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "details": copy.deepcopy(self.details),
        }


class ModeExecutionBackend(Protocol):
    def execute(
        self,
        project_id: str,
        mode: str,
        mode_input: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> Mapping[str, Any]: ...


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def mode_orchestration_readiness(readiness: Mapping[str, Any]) -> dict[str, Any]:
    """Project domain readiness into six separate orchestration contracts.

    The legacy ``readiness.modes`` object belongs to ``WisdomEngine.run`` and is
    deliberately left untouched. Only Evaluate is a Card-analysis mode there;
    the Mode Orchestrator owns the other distinct contracts.
    """

    core_available = bool((readiness.get("core") or {}).get("available"))
    legacy_modes = readiness.get("modes") or {}
    operations = readiness.get("operations") or {}
    evaluate = legacy_modes.get("evaluate") or {}
    storyboard = operations.get("storyboardGeneration") or {}
    writer = operations.get("writerGeneration") or {}

    def provider_contract(
        mode: str,
        source: Mapping[str, Any],
        *,
        execution: str,
        output_kind: str,
        requires: list[str],
    ) -> dict[str, Any]:
        available = core_available and bool(source.get("available"))
        return {
            "mode": mode,
            "state": source.get("state", "unavailable") if core_available else "unavailable",
            "available": available,
            "semantic": True,
            "execution": execution if available else None,
            "outputKind": output_kind if available else None,
            "requires": requires,
            "reason": (
                source.get("reason")
                if source.get("reason")
                else "The mode's distinct provider canary must be current."
            ),
            "authority": _copy(MODE_AUTHORITY[mode]),
        }

    evaluate_available = core_available and bool(evaluate.get("available"))
    contracts: dict[str, dict[str, Any]] = {
        "evaluate": {
            "mode": "evaluate",
            "state": evaluate.get("state", "unavailable") if core_available else "unavailable",
            "available": evaluate_available,
            "semantic": bool(evaluate.get("semantic")),
            "execution": evaluate.get("execution") if evaluate_available else None,
            "outputKind": evaluate.get("outputKind") if evaluate_available else None,
            "requires": ["closed-analysis-request", "card-evaluation-only"],
            "reason": evaluate.get("reason"),
            "authority": _copy(MODE_AUTHORITY["evaluate"]),
        },
        "recommend": {
            "mode": "recommend",
            "state": "deterministic" if core_available else "unavailable",
            "available": core_available,
            "semantic": False,
            "execution": "sealed-card-recommendation-projection" if core_available else None,
            "outputKind": "bounded-recommendation" if core_available else None,
            "requires": ["exact-evaluate-run", "sealed-card-protocol-runs"],
            "reason": (
                "Projects bounded actions from one exact sealed Evaluate run; it performs no new inference."
                if core_available
                else "The deterministic Studio core is unavailable."
            ),
            "authority": _copy(MODE_AUTHORITY["recommend"]),
        },
        "enhance": provider_contract(
            "enhance",
            writer,
            execution="verified-card-bound-enhancement",
            output_kind="sealed-inert-prose-variant-branches",
            requires=[
                "exact-evaluate-run",
                "accepted-revision-transaction",
                "current-exact-patch-preview",
                "current-bounded-writer-generation-v1-canary",
            ],
        ),
        "storyboard": provider_contract(
            "storyboard",
            storyboard,
            execution="verified-card-guided-storyboard",
            output_kind="sealed-proposed-storyboard-artifacts",
            requires=[
                "exact-source-units",
                "exact-semantic-candidate-revisions",
                "exact-card-protocol-runs",
                "current-card-guided-storyboard-v1-canary",
            ],
        ),
        "generate": provider_contract(
            "generate",
            writer,
            execution="verified-bounded-writer-generation",
            output_kind="sealed-inert-prose-variant-branches",
            requires=[
                "accepted-revision-transaction",
                "current-exact-patch-preview",
                "current-bounded-writer-generation-v1-canary",
            ],
        ),
        "update": {
            "mode": "update",
            "state": "deterministic" if core_available else "unavailable",
            "available": core_available,
            "semantic": False,
            "execution": "exact-target-partial-update-selection" if core_available else None,
            "outputKind": "inert-partial-update-decision" if core_available else None,
            "requires": [
                "exact-patch-preview-id",
                "exact-patch-preview-revision",
                "exact-patch-preview-record-digest",
                "explicit-human-selection",
            ],
            "reason": (
                "Records an exact-target partial update decision without applying or merging it."
                if core_available
                else "The deterministic Studio core is unavailable."
            ),
            "authority": _copy(MODE_AUTHORITY["update"]),
        },
    }
    available_modes = [mode for mode in MODES if contracts[mode]["available"]]
    return {
        "schemaVersion": READINESS_VERSION,
        "state": (
            "provider-ready"
            if core_available and len(available_modes) == len(MODES)
            else "deterministic" if core_available else "unavailable"
        ),
        "available": core_available,
        "allContractsReady": len(available_modes) == len(MODES),
        "availableModes": available_modes,
        "route": "/v1/projects/{projectId}/mode-runs",
        "cli": "mode run PROJECT MODE IDEMPOTENCY_KEY INPUT",
        "contracts": contracts,
        "truthBoundary": (
            "Contract readiness is separate from the legacy generic analysis modes. "
            "No mode may merge, apply, move the accepted head, or mutate canon."
        ),
    }


def _digest(value: Any) -> str:
    material = value if isinstance(value, str) else json_dump(value)
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _sealed(value: Mapping[str, Any], field: str = "recordDigest") -> str:
    return _digest({key: _copy(item) for key, item in value.items() if key != field})


def _closed(value: Any, fields: set[str], path: str) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ModeOrchestrationError(
            "mode_contract_invalid", f"{path} must be an object", status=400
        )
    missing = sorted(fields - set(value))
    extra = sorted(set(value) - fields)
    if missing or extra:
        raise ModeOrchestrationError(
            "mode_contract_invalid",
            f"{path} must match its closed contract",
            status=400,
            details={"path": path, "missingFields": missing, "unsupportedFields": extra},
        )
    return _copy(dict(value))


def _identifier(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER_RE.fullmatch(value):
        raise ModeOrchestrationError(
            "mode_contract_invalid", f"{path} must be a bounded identifier", status=400
        )
    return value


def _digest_value(value: Any, path: str) -> str:
    if not isinstance(value, str) or not _DIGEST_RE.fullmatch(value):
        raise ModeOrchestrationError(
            "mode_contract_invalid", f"{path} must be a lowercase SHA-256 digest", status=400
        )
    return value


def _boolean(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise ModeOrchestrationError(
            "mode_contract_invalid", f"{path} must be boolean", status=400
        )
    return value


def _identifier_list(
    value: Any,
    path: str,
    *,
    maximum: int,
    minimum: int = 0,
) -> list[str]:
    if (
        not isinstance(value, Sequence)
        or isinstance(value, (str, bytes, bytearray))
        or not minimum <= len(value) <= maximum
    ):
        raise ModeOrchestrationError(
            "mode_contract_invalid",
            f"{path} must contain {minimum} through {maximum} identifiers",
            status=400,
        )
    result = [_identifier(item, f"{path}[{index}]") for index, item in enumerate(value)]
    if len(result) != len(set(result)):
        raise ModeOrchestrationError(
            "mode_contract_invalid", f"{path} must not contain duplicates", status=400
        )
    return result


def _validate_analysis_request(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise ModeOrchestrationError(
            "mode_contract_invalid", "input.analysisRequest must be an object", status=400
        )
    extra = sorted(set(value) - _ANALYSIS_REQUEST_FIELDS)
    if extra:
        raise ModeOrchestrationError(
            "mode_contract_invalid",
            "input.analysisRequest contains unsupported fields",
            status=400,
            details={"unsupportedFields": extra},
        )
    request = _copy(dict(value))
    if request.get("mode", "evaluate") != "evaluate":
        raise ModeOrchestrationError(
            "mode_authority_forbidden",
            "Evaluate may invoke only the evaluate Card-reasoning contract",
            status=403,
        )
    request["mode"] = "evaluate"
    return request


def _validate_update_target(value: Any) -> dict[str, Any]:
    target = _closed(
        value,
        {"targetKind", "targetId", "targetRevisionId", "targetDigest"},
        "input.target",
    )
    if target["targetKind"] != "patch-preview-revision":
        raise ModeOrchestrationError(
            "mode_update_target_invalid",
            "Update currently requires an exact Patch Preview revision target",
            status=400,
        )
    for field in ("targetId", "targetRevisionId"):
        target[field] = _identifier(target[field], f"input.target.{field}")
    target["targetDigest"] = _digest_value(
        target["targetDigest"], "input.target.targetDigest"
    )
    return target


def _validate_mode_input(mode: str, value: Any) -> dict[str, Any]:
    if mode == "evaluate":
        item = _closed(value, {"analysisRequest"}, "input")
        item["analysisRequest"] = _validate_analysis_request(item["analysisRequest"])
        return item
    if mode == "recommend":
        item = _closed(value, {"evaluationRunId"}, "input")
        item["evaluationRunId"] = _identifier(
            item["evaluationRunId"], "input.evaluationRunId"
        )
        return item
    if mode == "enhance":
        item = _closed(
            value,
            {"evaluationRunId", "generationCommand", "allowTest"},
            "input",
        )
        item["evaluationRunId"] = _identifier(
            item["evaluationRunId"], "input.evaluationRunId"
        )
        if not isinstance(item["generationCommand"], Mapping):
            raise ModeOrchestrationError(
                "mode_contract_invalid", "input.generationCommand must be an object", status=400
            )
        try:
            item["generationCommand"] = validate_writer_generation_command(
                item["generationCommand"]
            )
        except Exception as error:
            raise ModeOrchestrationError(
                "mode_contract_invalid",
                f"input.generationCommand is invalid: {error}",
                status=getattr(error, "status", 400),
            ) from error
        item["allowTest"] = _boolean(item["allowTest"], "input.allowTest")
        return item
    if mode == "storyboard":
        item = _closed(
            value,
            {
                "generationKey",
                "sourceUnitIds",
                "semanticCandidateRevisionIds",
                "cardProtocolRunIds",
                "allowTest",
            },
            "input",
        )
        item["generationKey"] = _identifier(item["generationKey"], "input.generationKey")
        item["sourceUnitIds"] = _identifier_list(
            item["sourceUnitIds"], "input.sourceUnitIds", maximum=16, minimum=1
        )
        item["semanticCandidateRevisionIds"] = _identifier_list(
            item["semanticCandidateRevisionIds"],
            "input.semanticCandidateRevisionIds",
            maximum=64,
        )
        item["cardProtocolRunIds"] = _identifier_list(
            item["cardProtocolRunIds"], "input.cardProtocolRunIds", maximum=3, minimum=1
        )
        item["allowTest"] = _boolean(item["allowTest"], "input.allowTest")
        return item
    if mode == "generate":
        item = _closed(value, {"generationCommand", "allowTest"}, "input")
        if not isinstance(item["generationCommand"], Mapping):
            raise ModeOrchestrationError(
                "mode_contract_invalid", "input.generationCommand must be an object", status=400
            )
        try:
            item["generationCommand"] = validate_writer_generation_command(
                item["generationCommand"]
            )
        except Exception as error:
            raise ModeOrchestrationError(
                "mode_contract_invalid",
                f"input.generationCommand is invalid: {error}",
                status=getattr(error, "status", 400),
            ) from error
        item["allowTest"] = _boolean(item["allowTest"], "input.allowTest")
        return item
    if mode == "update":
        item = _closed(value, {"target", "partialMergeRequest"}, "input")
        item["target"] = _validate_update_target(item["target"])
        if not isinstance(item["partialMergeRequest"], Mapping):
            raise ModeOrchestrationError(
                "mode_contract_invalid", "input.partialMergeRequest must be an object", status=400
            )
        item["partialMergeRequest"] = _copy(dict(item["partialMergeRequest"]))
        return item
    raise ModeOrchestrationError(
        "mode_contract_invalid", "mode is unsupported", status=400
    )


def validate_mode_command(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _closed(
        value,
        {"schemaVersion", "runId", "projectId", "mode", "idempotencyKey", "input"},
        "modeCommand",
    )
    if item["schemaVersion"] != COMMAND_VERSION:
        raise ModeOrchestrationError(
            "mode_contract_invalid", "modeCommand.schemaVersion is unsupported", status=400
        )
    for field in ("runId", "projectId", "idempotencyKey"):
        item[field] = _identifier(item[field], f"modeCommand.{field}")
    if item["mode"] not in MODES:
        raise ModeOrchestrationError(
            "mode_contract_invalid", "modeCommand.mode is unsupported", status=400
        )
    item["input"] = _validate_mode_input(item["mode"], item["input"])
    return item


def prepare_mode_command(project_id: str, value: Mapping[str, Any]) -> dict[str, Any]:
    """Close the ergonomic API/CLI body into the immutable mode command."""

    project_id = _identifier(project_id, "projectId")
    if not isinstance(value, Mapping):
        raise ModeOrchestrationError(
            "mode_contract_invalid", "mode command must be an object", status=400
        )
    allowed = {"schemaVersion", "runId", "projectId", "mode", "idempotencyKey", "input"}
    extra = sorted(set(value) - allowed)
    missing = sorted({"mode", "idempotencyKey", "input"} - set(value))
    if extra or missing:
        raise ModeOrchestrationError(
            "mode_contract_invalid",
            "mode command does not match its closed API contract",
            status=400,
            details={"missingFields": missing, "unsupportedFields": extra},
        )
    if value.get("projectId", project_id) != project_id:
        raise ModeOrchestrationError(
            "mode_cross_project",
            "modeCommand.projectId does not match the route project",
            status=404,
        )
    if value.get("schemaVersion", COMMAND_VERSION) != COMMAND_VERSION:
        raise ModeOrchestrationError(
            "mode_contract_invalid", "modeCommand.schemaVersion is unsupported", status=400
        )
    idempotency_key = _identifier(value["idempotencyKey"], "modeCommand.idempotencyKey")
    run_id = value.get("runId")
    if not run_id:
        suffix = hashlib.sha256(
            f"{project_id}\x00{idempotency_key}".encode("utf-8")
        ).hexdigest()[:24]
        run_id = f"mode-run-{suffix}"
    return validate_mode_command(
        {
            "schemaVersion": COMMAND_VERSION,
            "runId": run_id,
            "projectId": project_id,
            "mode": value["mode"],
            "idempotencyKey": idempotency_key,
            "input": _copy(value["input"]),
        }
    )


def _reference(
    kind: str,
    identifier: str,
    *,
    revision_id: str | None = None,
    record_digest: str | None = None,
) -> dict[str, Any]:
    return {
        "kind": _identifier(kind, "reference.kind"),
        "id": _identifier(identifier, "reference.id"),
        "revisionId": (
            _identifier(revision_id, "reference.revisionId") if revision_id is not None else None
        ),
        "recordDigest": (
            _digest_value(record_digest, "reference.recordDigest")
            if record_digest is not None
            else None
        ),
    }


def build_mode_execution_result(
    mode: str,
    *,
    primary_reference: Mapping[str, Any],
    references: Sequence[Mapping[str, Any]],
    payload: Mapping[str, Any],
) -> dict[str, Any]:
    if mode not in MODES:
        raise ModeOrchestrationError(
            "mode_contract_invalid", "execution result mode is unsupported", status=400
        )
    result = {
        "schemaVersion": EXECUTION_RESULT_VERSION,
        "mode": mode,
        "outputDisposition": MODE_AUTHORITY[mode]["outputDisposition"],
        "primaryReference": _copy(dict(primary_reference)),
        "references": [_copy(dict(item)) for item in references],
        "authority": _copy(MODE_AUTHORITY[mode]),
        "payload": _copy(dict(payload)),
        "resultDigest": "",
    }
    result["resultDigest"] = _sealed(result, "resultDigest")
    return validate_mode_execution_result(result, expected_mode=mode)


def _validate_reference(value: Any, path: str) -> dict[str, Any]:
    item = _closed(value, {"kind", "id", "revisionId", "recordDigest"}, path)
    item["kind"] = _identifier(item["kind"], f"{path}.kind")
    item["id"] = _identifier(item["id"], f"{path}.id")
    if item["revisionId"] is not None:
        item["revisionId"] = _identifier(item["revisionId"], f"{path}.revisionId")
    if item["recordDigest"] is not None:
        item["recordDigest"] = _digest_value(item["recordDigest"], f"{path}.recordDigest")
    return item


def validate_mode_execution_result(
    value: Mapping[str, Any],
    *,
    expected_mode: str | None = None,
) -> dict[str, Any]:
    item = _closed(
        value,
        {
            "schemaVersion",
            "mode",
            "outputDisposition",
            "primaryReference",
            "references",
            "authority",
            "payload",
            "resultDigest",
        },
        "modeExecutionResult",
    )
    if item["schemaVersion"] != EXECUTION_RESULT_VERSION:
        raise ModeOrchestrationError(
            "mode_result_invalid", "modeExecutionResult.schemaVersion is unsupported"
        )
    if item["mode"] not in MODES or (expected_mode is not None and item["mode"] != expected_mode):
        raise ModeOrchestrationError(
            "mode_result_invalid", "modeExecutionResult.mode does not match the command"
        )
    mode = item["mode"]
    if item["outputDisposition"] != MODE_AUTHORITY[mode]["outputDisposition"]:
        raise ModeOrchestrationError(
            "mode_authority_breach", "mode output disposition crossed its authority boundary"
        )
    item["primaryReference"] = _validate_reference(
        item["primaryReference"], "modeExecutionResult.primaryReference"
    )
    if not isinstance(item["references"], list) or len(item["references"]) > 1_000:
        raise ModeOrchestrationError(
            "mode_result_invalid", "modeExecutionResult.references must be a bounded array"
        )
    item["references"] = [
        _validate_reference(reference, f"modeExecutionResult.references[{index}]")
        for index, reference in enumerate(item["references"])
    ]
    if item["authority"] != MODE_AUTHORITY[mode]:
        raise ModeOrchestrationError(
            "mode_authority_breach", "modeExecutionResult.authority does not match the selected mode"
        )
    if not isinstance(item["payload"], Mapping):
        raise ModeOrchestrationError(
            "mode_result_invalid", "modeExecutionResult.payload must be an object"
        )
    item["payload"] = _copy(dict(item["payload"]))
    item["resultDigest"] = _digest_value(
        item["resultDigest"], "modeExecutionResult.resultDigest"
    )
    if item["resultDigest"] != _sealed(item, "resultDigest"):
        raise ModeOrchestrationError(
            "mode_result_digest_drift", "modeExecutionResult digest does not replay"
        )
    return item


class StudioModeBackend:
    """Bind each mode to one existing domain workflow without broadening authority."""

    def __init__(
        self,
        db: Database,
        providers: ProviderRegistry,
        *,
        engine: WisdomEngine | None = None,
        storyboard: StoryboardGenerationService | None = None,
        writer: WriterGenerationStore | None = None,
        partial_merge: PartialMergeStore | None = None,
    ):
        self.db = db
        self.engine = engine or WisdomEngine(db, provider_registry=providers)
        self.storyboard = storyboard or StoryboardGenerationService(db, providers)
        self.writer = writer or WriterGenerationStore(db, providers)
        self.partial_merge = partial_merge or PartialMergeStore(db)

    def _evaluation(self, project_id: str, run_id: str) -> dict[str, Any]:
        run = self.engine.get_run(run_id)
        if run is None or run.get("project_id") != project_id:
            raise ModeOrchestrationError(
                "mode_evaluation_unknown",
                "the evaluate run does not belong to this project",
                status=404,
            )
        if run.get("mode") != "evaluate":
            raise ModeOrchestrationError(
                "mode_evaluation_invalid", "recommendations require an evaluate-mode source run"
            )
        return run

    @staticmethod
    def _evaluation_transaction(run: Mapping[str, Any]) -> tuple[dict[str, Any], str]:
        output = run.get("output")
        if not isinstance(output, Mapping):
            raise ModeOrchestrationError(
                "mode_evaluation_invalid", "evaluate run output is unavailable"
            )
        transaction = output.get("revisionTransaction")
        if not isinstance(transaction, Mapping):
            raise ModeOrchestrationError(
                "mode_evaluation_invalid", "evaluate run has no sealed Revision Transaction"
            )
        proposals = run.get("proposals")
        if not isinstance(proposals, list) or not proposals:
            raise ModeOrchestrationError(
                "mode_evaluation_invalid", "evaluate run has no proposal reference"
            )
        return _copy(dict(transaction)), str(proposals[0]["id"])

    def _evaluate(
        self, project_id: str, mode_input: Mapping[str, Any], actor_id: str
    ) -> dict[str, Any]:
        request = _copy(mode_input["analysisRequest"])
        supplied_project = request.get("projectId")
        if supplied_project is not None and supplied_project != project_id:
            raise ModeOrchestrationError(
                "mode_cross_project", "analysisRequest.projectId does not match the mode project", status=404
            )
        request["projectId"] = project_id
        request["mode"] = "evaluate"
        output = self.engine.run(request, actor_id=actor_id)
        if output.get("mode") != "evaluate" or output.get("storyboard") is not None:
            raise ModeOrchestrationError(
                "mode_authority_breach", "Evaluate returned a non-evaluation result"
            )
        run_id = output.get("runId")
        if not isinstance(run_id, str):
            raise ModeOrchestrationError(
                "mode_result_invalid", "Evaluate did not return a durable analysis run"
            )
        refs = [_reference("analysis-run", run_id)]
        if output.get("proposalId"):
            refs.append(_reference("revision-proposal", output["proposalId"]))
        transaction = output.get("revisionTransaction") or {}
        if transaction.get("transactionId"):
            refs.append(_reference("revision-transaction", transaction["transactionId"]))
        return build_mode_execution_result(
            "evaluate",
            primary_reference=refs[0],
            references=refs,
            payload=output,
        )

    def _recommend(self, project_id: str, mode_input: Mapping[str, Any]) -> dict[str, Any]:
        run_id = mode_input["evaluationRunId"]
        run = self._evaluation(project_id, run_id)
        transaction, proposal_id = self._evaluation_transaction(run)
        output = run["output"]
        card_runs = output.get("cardRuns") or []
        recommendations = []
        refs = [_reference("analysis-run", run_id), _reference("revision-proposal", proposal_id)]
        for record in card_runs:
            if not isinstance(record, Mapping):
                continue
            card_id = record.get("cardId")
            protocol_run_id = record.get("protocolRunId")
            if not isinstance(card_id, str) or not isinstance(protocol_run_id, str):
                continue
            recommendations.append(
                {
                    "cardId": card_id,
                    "cardRevisionId": record.get("cardRevisionId"),
                    "protocolRunId": protocol_run_id,
                    "recordDigest": record.get("recordDigest"),
                    "role": record.get("role"),
                    "diagnosis": record.get("diagnosis"),
                    "oneBoundedAction": record.get("oneBoundedAction"),
                    "successTest": record.get("successTest"),
                    "truthStatus": record.get("truthStatus"),
                }
            )
            refs.append(
                _reference(
                    "card-protocol-run",
                    protocol_run_id,
                    revision_id=(
                        record.get("cardRevisionId")
                        if isinstance(record.get("cardRevisionId"), str)
                        else None
                    ),
                    record_digest=(
                        record.get("recordDigest")
                        if isinstance(record.get("recordDigest"), str)
                        and _DIGEST_RE.fullmatch(record["recordDigest"])
                        else None
                    ),
                )
            )
        if not recommendations:
            raise ModeOrchestrationError(
                "mode_recommendation_unavailable", "evaluate run has no sealed Card recommendations"
            )
        recommendation_id = f"recommendation-{_digest({'projectId': project_id, 'runId': run_id})[:24]}"
        payload = {
            "schemaVersion": RECOMMENDATION_VERSION,
            "recommendationId": recommendation_id,
            "projectId": project_id,
            "evaluationRunId": run_id,
            "revisionTransactionId": transaction["transactionId"],
            "proposalId": proposal_id,
            "recommendations": recommendations,
            "boundedAction": transaction.get("boundedAction"),
            "protectedInvariants": _copy(transaction.get("protectedInvariants") or []),
            "successGate": _copy(transaction.get("validation") or {}),
            "authority": _copy(MODE_AUTHORITY["recommend"]),
        }
        return build_mode_execution_result(
            "recommend",
            primary_reference=_reference("card-recommendation", recommendation_id),
            references=refs,
            payload=payload,
        )

    def _enhance(
        self, project_id: str, mode_input: Mapping[str, Any], actor_id: str
    ) -> dict[str, Any]:
        run = self._evaluation(project_id, mode_input["evaluationRunId"])
        transaction, proposal_id = self._evaluation_transaction(run)
        command = mode_input["generationCommand"]
        if (
            command["revisionTransactionId"] != transaction["transactionId"]
            or command["acceptedProposalId"] != proposal_id
        ):
            raise ModeOrchestrationError(
                "mode_enhance_lineage_mismatch",
                "Enhance must bind the exact evaluate Revision Transaction and proposal",
            )
        output = self.writer.generate(
            project_id,
            command,
            actor_id=actor_id,
            allow_test=mode_input["allowTest"],
        )
        authority = output.get("authority") or {}
        if authority.get("mergeAllowed") is not False or authority.get("acceptedHeadMutationPerformed") is not False:
            raise ModeOrchestrationError(
                "mode_authority_breach", "Enhance crossed the inert-variant boundary"
            )
        generation_id = output["run"]["generationId"]
        completion = output.get("completion") or {}
        refs = [
            _reference("writer-generation", generation_id),
            _reference("analysis-run", mode_input["evaluationRunId"]),
        ]
        return build_mode_execution_result(
            "enhance",
            primary_reference=refs[0],
            references=refs,
            payload=output,
        )

    def _storyboard(self, project_id: str, mode_input: Mapping[str, Any]) -> dict[str, Any]:
        output = self.storyboard.generate(
            project_id,
            generation_key=mode_input["generationKey"],
            source_unit_ids=mode_input["sourceUnitIds"],
            semantic_candidate_revision_ids=mode_input["semanticCandidateRevisionIds"],
            card_protocol_run_ids=mode_input["cardProtocolRunIds"],
            allow_test=mode_input["allowTest"],
        )
        authority = output.get("authority") or {}
        if authority.get("acceptedHeadMutationPerformed") is not False or authority.get("canonMutationPerformed") is not False:
            raise ModeOrchestrationError(
                "mode_authority_breach", "Storyboard crossed the proposal-only boundary"
            )
        generation_id = output["generationId"]
        refs = [_reference("storyboard-generation", generation_id)]
        for artifact in output.get("artifacts") or []:
            if isinstance(artifact, Mapping) and isinstance(artifact.get("artifactId"), str):
                refs.append(_reference("story-artifact", artifact["artifactId"]))
        return build_mode_execution_result(
            "storyboard",
            primary_reference=refs[0],
            references=refs,
            payload=output,
        )

    def _generate(
        self, project_id: str, mode_input: Mapping[str, Any], actor_id: str
    ) -> dict[str, Any]:
        output = self.writer.generate(
            project_id,
            mode_input["generationCommand"],
            actor_id=actor_id,
            allow_test=mode_input["allowTest"],
        )
        authority = output.get("authority") or {}
        if (
            authority.get("mergeAllowed") is not False
            or authority.get("applyAllowed") is not False
            or authority.get("acceptedHeadMutationPerformed") is not False
        ):
            raise ModeOrchestrationError(
                "mode_authority_breach", "Generate cannot merge, apply, or move the accepted head"
            )
        generation_id = output["run"]["generationId"]
        return build_mode_execution_result(
            "generate",
            primary_reference=_reference("writer-generation", generation_id),
            references=[_reference("writer-generation", generation_id)],
            payload=output,
        )

    def _update(
        self, project_id: str, mode_input: Mapping[str, Any], actor_id: str
    ) -> dict[str, Any]:
        target = mode_input["target"]
        request = mode_input["partialMergeRequest"]
        expected = {
            "targetId": request.get("previewProposalId"),
            "targetRevisionId": request.get("expectedPreviewRevisionId"),
            "targetDigest": request.get("expectedPreviewRecordDigest"),
        }
        actual = {key: target[key] for key in expected}
        if actual != expected:
            raise ModeOrchestrationError(
                "mode_update_target_mismatch",
                "Update target must exactly match the Patch Preview revision in partialMergeRequest",
                details={"target": actual, "requestBinding": expected},
            )
        output = self.partial_merge.create(project_id, request, actor_id=actor_id)
        if output.get("acceptedHeadMutationPerformed") is not False:
            raise ModeOrchestrationError(
                "mode_authority_breach", "Update crossed the inert-selection boundary"
            )
        partial = output.get("partialMerge") or {}
        partial_id = partial.get("partialMergeId") or request.get("partialMergeId")
        revision_id = partial.get("revisionId") or request.get("selectionRevisionId")
        if not isinstance(partial_id, str) or not isinstance(revision_id, str):
            raise ModeOrchestrationError(
                "mode_result_invalid", "Update did not return an exact partial-selection revision"
            )
        return build_mode_execution_result(
            "update",
            primary_reference=_reference(
                "partial-merge-selection", partial_id, revision_id=revision_id
            ),
            references=[
                _reference("partial-merge-selection", partial_id, revision_id=revision_id),
                _reference(
                    "patch-preview",
                    target["targetId"],
                    revision_id=target["targetRevisionId"],
                    record_digest=target["targetDigest"],
                ),
            ],
            payload=output,
        )

    def execute(
        self,
        project_id: str,
        mode: str,
        mode_input: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> Mapping[str, Any]:
        if mode == "evaluate":
            return self._evaluate(project_id, mode_input, actor_id)
        if mode == "recommend":
            return self._recommend(project_id, mode_input)
        if mode == "enhance":
            return self._enhance(project_id, mode_input, actor_id)
        if mode == "storyboard":
            return self._storyboard(project_id, mode_input)
        if mode == "generate":
            return self._generate(project_id, mode_input, actor_id)
        if mode == "update":
            return self._update(project_id, mode_input, actor_id)
        raise ModeOrchestrationError(
            "mode_contract_invalid", "mode is unsupported", status=400
        )


class ModeOrchestrator:
    """Append-only receipt ledger around six strict, domain-owned mode contracts."""

    def __init__(
        self,
        db: Database,
        backend: ModeExecutionBackend,
        authority_store: ToolAuthorityStore | None = None,
    ):
        self.db = db
        self.backend = backend
        self.tool_authority = authority_store or ToolAuthorityStore(db)
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS mode_orchestration_runs (
              run_id TEXT PRIMARY KEY,
              project_id TEXT NOT NULL REFERENCES projects(id),
              mode TEXT NOT NULL CHECK(mode IN (
                'evaluate','recommend','enhance','storyboard','generate','update'
              )),
              idempotency_key TEXT NOT NULL,
              command_json TEXT NOT NULL,
              command_digest TEXT NOT NULL CHECK(length(command_digest)=64),
              result_json TEXT NOT NULL,
              result_digest TEXT NOT NULL CHECK(length(result_digest)=64),
              record_json TEXT NOT NULL,
              record_digest TEXT NOT NULL CHECK(length(record_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(project_id,idempotency_key)
            );
            CREATE INDEX IF NOT EXISTS idx_mode_orchestration_project
              ON mode_orchestration_runs(project_id,created_at,run_id);

            CREATE TRIGGER IF NOT EXISTS mode_orchestration_runs_no_update
            BEFORE UPDATE ON mode_orchestration_runs
            BEGIN SELECT RAISE(ABORT, 'mode orchestration receipts are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS mode_orchestration_runs_no_delete
            BEFORE DELETE ON mode_orchestration_runs
            BEGIN SELECT RAISE(ABORT, 'mode orchestration receipts are durable'); END;
            """
        )
        self.db.connection.commit()

    def _project_head(self, project_id: str) -> tuple[str | None, str | None]:
        project = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?", (project_id,)
        )
        if project is None:
            raise ModeOrchestrationError(
                "mode_project_unknown", "project does not exist", status=404
            )
        version_id = project["current_manuscript_version_id"]
        if version_id is None:
            return None, None
        version = self.db.one(
            "SELECT content_digest FROM manuscript_versions WHERE id=? AND project_id=?",
            (version_id, project_id),
        )
        return version_id, version["content_digest"] if version else None

    def _record(self, row: Mapping[str, Any]) -> dict[str, Any]:
        record = json_load(row["record_json"], {})
        return _copy(record if isinstance(record, dict) else {})

    def execute(
        self,
        command_value: Mapping[str, Any],
        *,
        actor_id: str,
    ) -> dict[str, Any]:
        command = validate_mode_command(command_value)
        actor_id = _identifier(actor_id, "actorId")
        command_digest = _digest(command)
        existing = self.db.one(
            "SELECT * FROM mode_orchestration_runs WHERE project_id=? AND idempotency_key=?",
            (command["projectId"], command["idempotencyKey"]),
        )
        if existing is not None:
            if existing["command_digest"] != command_digest:
                raise ModeOrchestrationError(
                    "mode_idempotency_conflict",
                    "mode idempotency key is already bound to different immutable work",
                )
            return {"modeRun": self._record(existing), "idempotentReplay": True}
        if self.db.one(
            "SELECT run_id FROM mode_orchestration_runs WHERE run_id=?", (command["runId"],)
        ):
            raise ModeOrchestrationError(
                "mode_duplicate_run", "runId already exists", status=409
            )
        head_before = self._project_head(command["projectId"])
        authority_action = (
            "branch" if command["mode"] in {"enhance", "generate"} else "propose"
        )
        authority_target_document = authority_target(
            project_id=command["projectId"],
            resource_type="mode-run",
            resource_id=command["runId"],
            operation=command["mode"],
            expected_state_digest=head_before[1],
            request_binding={
                "projectId": command["projectId"],
                "runId": command["runId"],
                "mode": command["mode"],
                "commandDigest": command_digest,
                "acceptedHeadVersionId": head_before[0],
            },
        )
        authority_key = "mode-authority-" + hashlib.sha256(
            f"{command['projectId']}\0{command['idempotencyKey']}".encode("utf-8")
        ).hexdigest()[:32]
        try:
            authority_record = self.tool_authority.authorize(
                actor_id=actor_id,
                action=authority_action,
                scope="mode-run",
                target=authority_target_document,
                idempotency_key=authority_key,
            )
        except ToolAuthorityError as error:
            raise ModeOrchestrationError(
                "mode_tool_authority_denied",
                "Tool Authority denied this exact mode request before execution.",
                status=error.status,
                details={
                    "auditRecordId": (
                        error.audit_record.get("recordId") if error.audit_record else None
                    ),
                    "reasonCode": (
                        error.audit_record.get("reasonCode") if error.audit_record else None
                    ),
                },
            ) from error
        raw_result = self.backend.execute(
            command["projectId"],
            command["mode"],
            command["input"],
            actor_id=actor_id,
        )
        result = validate_mode_execution_result(raw_result, expected_mode=command["mode"])
        head_after = self._project_head(command["projectId"])
        if head_after != head_before:
            raise ModeOrchestrationError(
                "mode_authority_breach",
                "mode execution changed the accepted manuscript head",
                details={"before": head_before, "after": head_after},
            )
        created_at = utc_now()
        record = {
            "schemaVersion": RUN_VERSION,
            "storeVersion": STORE_VERSION,
            "runId": command["runId"],
            "projectId": command["projectId"],
            "mode": command["mode"],
            "state": "completed",
            "idempotencyKey": command["idempotencyKey"],
            "commandDigest": command_digest,
            "executionResult": result,
            "authority": _copy(MODE_AUTHORITY[command["mode"]]),
            "toolAuthority": {
                "recordId": authority_record["recordId"],
                "decision": authority_record["decision"],
                "policyVersion": authority_record["policyVersion"],
                "targetDigest": authority_record["targetDigest"],
            },
            "truthBoundary": TRUTH_BOUNDARY,
            "actorId": actor_id,
            "createdAt": created_at,
            "recordDigest": "",
        }
        record["recordDigest"] = _sealed(record)
        with self.db.transaction() as connection:
            connection.execute(
                """INSERT INTO mode_orchestration_runs(
                   run_id,project_id,mode,idempotency_key,command_json,command_digest,
                   result_json,result_digest,record_json,record_digest,actor_id,created_at
                   ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    command["runId"],
                    command["projectId"],
                    command["mode"],
                    command["idempotencyKey"],
                    json_dump(command),
                    command_digest,
                    json_dump(result),
                    result["resultDigest"],
                    json_dump(record),
                    record["recordDigest"],
                    actor_id,
                    created_at,
                ),
            )
            self.db.append_event(
                "mode-orchestration.completed",
                "mode-orchestration",
                command["runId"],
                {
                    "projectId": command["projectId"],
                    "mode": command["mode"],
                    "commandDigest": command_digest,
                    "resultDigest": result["resultDigest"],
                    "recordDigest": record["recordDigest"],
                    "toolAuthorityRecordId": authority_record["recordId"],
                    "toolAuthorityTargetDigest": authority_record["targetDigest"],
                    "bodyFree": True,
                    "acceptedHeadMutationPerformed": False,
                    "canonMutationPerformed": False,
                },
                actor_id=actor_id,
                correlation_id=command["runId"],
                connection=connection,
            )
        return {"modeRun": record, "idempotentReplay": False}

    def get(self, project_id: str, run_id: str) -> dict[str, Any] | None:
        project_id = _identifier(project_id, "projectId")
        run_id = _identifier(run_id, "runId")
        row = self.db.one(
            "SELECT * FROM mode_orchestration_runs WHERE run_id=? AND project_id=?",
            (run_id, project_id),
        )
        return self._record(row) if row is not None else None

    def list(self, project_id: str, *, mode: str | None = None) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project_head(project_id)
        if mode is not None and mode not in MODES:
            raise ModeOrchestrationError(
                "mode_contract_invalid", "mode filter is unsupported", status=400
            )
        if mode is None:
            rows = self.db.all(
                "SELECT * FROM mode_orchestration_runs WHERE project_id=? ORDER BY created_at DESC,run_id DESC",
                (project_id,),
            )
        else:
            rows = self.db.all(
                """SELECT * FROM mode_orchestration_runs
                   WHERE project_id=? AND mode=? ORDER BY created_at DESC,run_id DESC""",
                (project_id, mode),
            )
        items = [self._record(row) for row in rows]
        return {
            "schemaVersion": LIST_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "mode": mode,
            "items": items,
            "count": len(items),
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def replay(self, project_id: str, run_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        run_id = _identifier(run_id, "runId")
        row = self.db.one(
            "SELECT * FROM mode_orchestration_runs WHERE run_id=? AND project_id=?",
            (run_id, project_id),
        )
        if row is None:
            raise ModeOrchestrationError(
                "mode_run_unknown", "mode run was not found", status=404
            )
        failures: list[str] = []
        command = json_load(row["command_json"], {})
        result = json_load(row["result_json"], {})
        record = json_load(row["record_json"], {})
        try:
            checked_command = validate_mode_command(command)
        except ModeOrchestrationError as error:
            failures.append(error.code)
            checked_command = None
        try:
            checked_result = validate_mode_execution_result(
                result, expected_mode=row["mode"]
            )
        except ModeOrchestrationError as error:
            failures.append(error.code)
            checked_result = None
        if checked_command is not None and _digest(checked_command) != row["command_digest"]:
            failures.append("command-digest-mismatch")
        if (
            checked_result is not None
            and checked_result["resultDigest"] != row["result_digest"]
        ):
            failures.append("result-digest-mismatch")
        if not isinstance(record, Mapping) or _sealed(record) != row["record_digest"]:
            failures.append("record-digest-mismatch")
        elif (
            record.get("recordDigest") != row["record_digest"]
            or record.get("commandDigest") != row["command_digest"]
            or (record.get("executionResult") or {}).get("resultDigest") != row["result_digest"]
        ):
            failures.append("record-binding-mismatch")
        tool_authority = record.get("toolAuthority") if isinstance(record, Mapping) else None
        if not isinstance(tool_authority, Mapping):
            failures.append("tool-authority-binding-missing")
        else:
            authority_record = self.tool_authority.get(str(tool_authority.get("recordId") or "missing"))
            if (
                authority_record is None
                or authority_record.get("decision") != "allow"
                or authority_record.get("targetDigest") != tool_authority.get("targetDigest")
                or authority_record.get("policyVersion") != tool_authority.get("policyVersion")
            ):
                failures.append("tool-authority-binding-invalid")
            elif not self.tool_authority.replay(authority_record["recordId"])["valid"]:
                failures.append("tool-authority-audit-invalid")
        return {
            "schemaVersion": REPLAY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "runId": run_id,
            "valid": not failures,
            "failures": sorted(set(failures)),
            "mutationPerformed": False,
            "truthBoundary": TRUTH_BOUNDARY,
        }

    def recover(self, project_id: str) -> dict[str, Any]:
        project_id = _identifier(project_id, "projectId")
        self._project_head(project_id)
        rows = self.db.all(
            "SELECT run_id FROM mode_orchestration_runs WHERE project_id=? ORDER BY created_at,run_id",
            (project_id,),
        )
        items = [self.replay(project_id, row["run_id"]) for row in rows]
        invalid = [item["runId"] for item in items if not item["valid"]]
        return {
            "schemaVersion": RECOVERY_VERSION,
            "storeVersion": STORE_VERSION,
            "projectId": project_id,
            "receiptCount": len(items),
            "validCount": len(items) - len(invalid),
            "invalidRunIds": invalid,
            "recoverableIncompleteCount": 0,
            "recoveryNote": (
                "Mode receipts are written atomically only after the domain workflow returns. "
                "Domain-owned writer, storyboard, and selection stores retain their own replay/recovery ledgers."
            ),
            "mutationPerformed": False,
            "truthBoundary": TRUTH_BOUNDARY,
        }
