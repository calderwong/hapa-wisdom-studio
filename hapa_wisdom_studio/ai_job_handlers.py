from __future__ import annotations

import copy
from datetime import datetime, timezone
from pathlib import Path
import time
from typing import Any, Callable, Mapping, Sequence

from .ai_jobs import AIJobError, AIJobStore, build_action_request
from .card_answer_service import CardAnswerService
from .cards import digest_text
from .db import Database, json_dump, utc_now
from .distillation_service import SemanticDistillationService
from .parallel_advocates import ParallelCardAdvocateCouncil
from .providers import ProviderRegistry
from .memory import MEMORY_ROLE_PROMPT_REVISION, MemoryStore, inspect_codex_rollout
from .novel_benchmark import OFFICIAL_PROFILES, run_profile, validate_profile_report
from .scene_role_canary import (
    PROMPT_REVISION as SCENE_ROLE_PROMPT_REVISION,
    REQUEST_VERSION as SCENE_ROLE_REQUEST_VERSION,
    build_actor_request,
    digest_json as scene_role_digest_json,
    validate_request as validate_scene_role_request,
)
from .semantic_distiller import (
    build_distillation_request,
    seal_distillation_candidates_with_quarantine,
)
from .storyboard_generator import (
    CardGuidedStoryboardGenerator,
    validate_storyboard_invocation,
)
from .writer_generation import WriterGenerationStore, validate_writer_generation_command


HANDLER_VERSION = "hapa-ai-job-handlers/1.1.0"
_UNIT_OUTPUT_AUTHORITY = {
    "acceptedHeadMutationPerformed": False,
    "canonMutationPerformed": False,
    "cardExperienceMutationPerformed": False,
}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _closed_input(
    value: Mapping[str, Any],
    *,
    allowed: set[str],
    required: set[str],
    kind: str,
) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        raise AIJobError(
            "ai_job_input_invalid", f"{kind} input must be an object", status=400
        )
    supplied = set(value)
    if supplied - allowed or required - supplied:
        raise AIJobError(
            "ai_job_input_invalid",
            f"{kind} input does not match its closed workflow contract",
            status=400,
            details={
                "missing": sorted(required - supplied),
                "unsupported": sorted(supplied - allowed),
            },
        )
    return _copy(dict(value))


def _boolean(value: Any, path: str) -> bool:
    if not isinstance(value, bool):
        raise AIJobError("ai_job_input_invalid", f"{path} must be boolean", status=400)
    return value


def _text(value: Any, path: str, *, maximum: int = 4_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise AIJobError(
            "ai_job_input_invalid", f"{path} must be bounded non-empty text", status=400
        )
    return value


def _optional_text(value: Any, path: str, *, maximum: int = 4_000) -> str | None:
    if value is None:
        return None
    return _text(value, path, maximum=maximum)


def _text_list(
    value: Any,
    path: str,
    *,
    minimum: int = 1,
    maximum: int = 256,
) -> list[str]:
    if (
        not isinstance(value, list)
        or not minimum <= len(value) <= maximum
        or any(not isinstance(item, str) or not item.strip() for item in value)
        or len(value) != len(set(value))
    ):
        raise AIJobError(
            "ai_job_input_invalid",
            f"{path} must be a bounded unique string array",
            status=400,
        )
    return list(value)


def _single_output(outputs: Sequence[Mapping[str, Any]], kind: str) -> dict[str, Any]:
    if len(outputs) != 1:
        raise AIJobError(
            "ai_job_handler_invalid",
            f"{kind} expected exactly one durable unit output",
            retryable=False,
        )
    return _copy(dict(outputs[0]))


class SemanticDistillationJobHandler:
    kind = "semantic-distillation"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.service = SemanticDistillationService(db, providers)
        self.providers = providers

    @staticmethod
    def _input(value: Mapping[str, Any]) -> dict[str, Any]:
        item = _closed_input(
            value,
            allowed={"manuscriptVersionId", "unitType", "allowTest"},
            required=set(),
            kind="semantic-distillation",
        )
        item["manuscriptVersionId"] = _optional_text(
            item.get("manuscriptVersionId"), "input.manuscriptVersionId", maximum=300
        )
        unit_type = item.get("unitType", "scene")
        if unit_type not in {"book", "part", "chapter", "scene", "beat", "span"}:
            raise AIJobError(
                "ai_job_input_invalid", "input.unitType is unsupported", status=400
            )
        item["unitType"] = unit_type
        item["allowTest"] = _boolean(item.get("allowTest", False), "input.allowTest")
        return item

    def plan(self, project_id: str, job_input: Mapping[str, Any]):
        options = self._input(job_input)
        domain_plan = self.service.plan(
            project_id,
            options["manuscriptVersionId"],
            unit_type=options["unitType"],
        )
        units = [
            {
                "unitId": item["unitId"],
                "unitType": f"hierarchy-{item['type']}",
                "affectedUnitIds": [item["unitId"]],
                "inputDigest": item["contentDigest"],
                "label": f"Distill {item['type']}: {item['title'] or item['unitId']}",
            }
            for item in domain_plan["units"]
        ]
        return units, {
            "handlerVersion": HANDLER_VERSION,
            "domainPlan": domain_plan,
            "allowTest": options["allowTest"],
        }

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        plan = handler_state["domainPlan"]
        hierarchy, version = self.service._context(
            job["projectId"], plan["manuscriptVersionId"]
        )
        if (
            hierarchy["manifestId"] != plan["hierarchyManifestId"]
            or hierarchy["projectionDigest"] != plan["hierarchyProjectionDigest"]
        ):
            raise AIJobError(
                "ai_job_source_drift",
                "hierarchy changed after semantic-distillation planning",
                retryable=False,
            )
        selected = next(
            (item for item in hierarchy["units"] if item["unitId"] == unit["unitId"]),
            None,
        )
        if selected is None or selected["contentDigest"] != unit["inputDigest"]:
            raise AIJobError(
                "ai_job_source_drift",
                "planned semantic-distillation unit is no longer exact",
                retryable=False,
            )
        source = version["content"][selected["startOffset"] : selected["endOffset"]]
        allow_test = bool(handler_state["allowTest"])
        provenance = self.providers.distillation_provenance(allow_test=allow_test)
        request = build_distillation_request(
            self.service._unit_request(hierarchy, selected), source, provenance
        )
        invocation = self.providers.invoke_distillation(request, allow_test=allow_test)
        if cancellation_requested():
            raise AIJobError(
                "ai_job_cancelled_locally",
                "provider output arrived after cancellation and was not committed",
                retryable=False,
            )
        batch = seal_distillation_candidates_with_quarantine(
            request, invocation["providerResult"]
        )
        return {
            "batch": batch,
            "providerParticipation": {
                "participated": True,
                "invocationId": invocation["executionProvenance"]["invocationId"],
                "invocationDigest": invocation["invocationDigest"],
                "providerId": invocation["executionProvenance"]["providerId"],
                "providerVersion": invocation["executionProvenance"]["providerVersion"],
                "modelId": invocation["executionProvenance"]["modelId"],
                "modelVersion": invocation["executionProvenance"]["modelVersion"],
            },
            "avatarParticipation": "not-invoked",
            **_copy(_UNIT_OUTPUT_AUTHORITY),
        }

    def finalize(self, job, handler_state, completed_outputs):
        batches: list[dict[str, Any]] = []
        participants: list[dict[str, Any]] = []
        for output in completed_outputs:
            batch = output["batch"]
            append = self.service.store.append_batch(batch, "system:ai-job-worker")
            batches.append(
                {
                    "batchId": batch["batchId"],
                    "hierarchyUnitId": batch["sourceSnapshot"]["hierarchyUnitId"],
                    "candidateCount": len(batch["candidateLayer"]["candidates"]),
                    "payloadDigest": append["payloadDigest"],
                    "idempotentReplay": append["idempotentReplay"],
                }
            )
            participants.append(_copy(output["providerParticipation"]))
        return {
            "schemaVersion": "hapa.ai-job-semantic-distillation-output.v1",
            "handlerVersion": HANDLER_VERSION,
            "projectId": job["projectId"],
            "manuscriptVersionId": handler_state["domainPlan"]["manuscriptVersionId"],
            "batches": batches,
            "providerParticipation": participants,
            "avatarParticipation": "not-invoked",
            "reviewDisposition": "pending-human-review-candidate-layer",
            **_copy(_UNIT_OUTPUT_AUTHORITY),
        }

    def public_checkpoint(self, unit, output):
        batch = output["batch"]
        return {
            "hierarchyUnitId": unit["unitId"],
            "batchId": batch["batchId"],
            "candidateCount": len(batch["candidateLayer"]["candidates"]),
            "providerParticipation": _copy(output["providerParticipation"]),
            "avatarParticipation": "not-invoked",
        }

    def public_output(self, output):
        return _copy(output)


class CardAnswerJobHandler:
    kind = "card-answers"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.db = db
        self.service = CardAnswerService(db, providers)
        self.providers = providers

    @staticmethod
    def _input(value: Mapping[str, Any]) -> dict[str, Any]:
        item = _closed_input(
            value,
            allowed={
                "manuscriptVersionId",
                "hierarchyUnitIds",
                "cardsPerRequest",
                "allowTest",
            },
            required=set(),
            kind="card-answers",
        )
        item["manuscriptVersionId"] = _optional_text(
            item.get("manuscriptVersionId"), "input.manuscriptVersionId", maximum=300
        )
        hierarchy_ids = item.get("hierarchyUnitIds")
        item["hierarchyUnitIds"] = (
            None
            if hierarchy_ids is None
            else _text_list(hierarchy_ids, "input.hierarchyUnitIds", maximum=16)
        )
        cards_per_request = item.get("cardsPerRequest", 20)
        if (
            isinstance(cards_per_request, bool)
            or not isinstance(cards_per_request, int)
            or not 1 <= cards_per_request <= 40
        ):
            raise AIJobError(
                "ai_job_input_invalid",
                "input.cardsPerRequest must be between 1 and 40",
                status=400,
            )
        item["cardsPerRequest"] = cards_per_request
        item["allowTest"] = _boolean(item.get("allowTest", False), "input.allowTest")
        return item

    def plan(self, project_id: str, job_input: Mapping[str, Any]):
        options = self._input(job_input)
        plan = self.service.plan(
            project_id,
            manuscript_version_id=options["manuscriptVersionId"],
            hierarchy_unit_ids=options["hierarchyUnitIds"],
            cards_per_request=options["cardsPerRequest"],
            allow_test=options["allowTest"],
        )
        units = [
            {
                "unitId": request["requestId"],
                "unitType": "card-answer-request",
                "affectedUnitIds": [card["cardId"] for card in request["cards"]],
                "inputDigest": request["requestDigest"],
                "label": (
                    f"Answer Cards {request['batchIndex']} of {request['batchCount']} "
                    f"({len(request['cards'])} Cards)"
                ),
            }
            for request in plan["requests"]
        ]
        return units, {
            "handlerVersion": HANDLER_VERSION,
            "coveragePlan": plan,
            "allowTest": options["allowTest"],
            "bindingEventSequence": int(
                self.db.connection.execute(
                    "SELECT COALESCE(MAX(sequence),0) FROM events"
                ).fetchone()[0]
            ),
        }

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        request = next(
            (
                item
                for item in handler_state["coveragePlan"]["requests"]
                if item["requestId"] == unit["unitId"]
            ),
            None,
        )
        if request is None or request["requestDigest"] != unit["inputDigest"]:
            raise AIJobError(
                "ai_job_source_drift",
                "planned Card-answer request is unavailable or changed",
                retryable=False,
            )
        invocation = self.providers.invoke_card_answers(
            request, allow_test=bool(handler_state["allowTest"])
        )
        if cancellation_requested():
            raise AIJobError(
                "ai_job_cancelled_locally",
                "Card-answer provider output arrived after cancellation and was not committed",
                retryable=False,
            )
        return _copy(invocation)

    def finalize(self, job, handler_state, completed_outputs):
        return self.service.engine.seal_and_append(
            handler_state["coveragePlan"],
            completed_outputs,
            actor_id="system:ai-job-worker",
            allow_test=bool(handler_state["allowTest"]),
            binding_event_sequence=int(handler_state["bindingEventSequence"]),
        )

    def public_checkpoint(self, unit, output):
        provenance = output["executionProvenance"]
        return {
            "requestId": unit["unitId"],
            "cardIds": _copy(unit["affectedUnitIds"]),
            "answerCount": len(output["providerResult"]["answers"]),
            "providerParticipation": {
                "participated": True,
                "invocationId": provenance["invocationId"],
                "providerId": provenance["providerId"],
                "providerVersion": provenance["providerVersion"],
                "modelId": provenance["modelId"],
                "modelVersion": provenance["modelVersion"],
            },
            "avatarParticipation": "not-invoked",
        }

    def public_output(self, output):
        coverage = output["coverage"]
        return {
            "schemaVersion": output["schemaVersion"],
            "coverageId": output["coverageId"],
            "projectId": output["projectId"],
            "manuscriptVersionId": output["manuscriptVersionId"],
            "batchId": output["batchId"],
            "answerCount": output["answerCount"],
            "statusCounts": _copy(output["statusCounts"]),
            "complete": coverage["complete"],
            "participants": _copy(output["participants"]),
            "avatarParticipation": output["avatarParticipation"],
            "canonMutationPerformed": False,
            "acceptedHeadMutationPerformed": False,
        }


class _DynamicCouncilCancelToken:
    def __init__(self, requested: Callable[[], bool]):
        self._requested = requested
        self._observed_at: str | None = None

    @property
    def requested(self) -> bool:
        value = bool(self._requested())
        if value and self._observed_at is None:
            self._observed_at = utc_now()
        return value

    def document(self) -> dict[str, str] | None:
        if not self.requested:
            return None
        return {
            "actorId": "human:ai-job-requester",
            "reason": "Durable AI job cancellation requested; remote provider stop is not claimed.",
            "requestedAt": self._observed_at or datetime.now(timezone.utc).isoformat(),
        }


class CardCouncilJobHandler:
    kind = "card-council"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.db = db
        self.providers = providers

    @staticmethod
    def _input(value: Mapping[str, Any]) -> dict[str, Any]:
        item = _closed_input(
            value,
            allowed={
                "contextPacket",
                "selections",
                "analysisRunId",
                "requesterActorId",
                "mode",
                "timeoutSeconds",
                "allowTest",
            },
            required={"contextPacket", "selections", "analysisRunId"},
            kind="card-council",
        )
        if not isinstance(item["contextPacket"], Mapping):
            raise AIJobError(
                "ai_job_input_invalid", "input.contextPacket must be an object", status=400
            )
        selections = item["selections"]
        if not isinstance(selections, list) or not 1 <= len(selections) <= 3:
            raise AIJobError(
                "ai_job_input_invalid",
                "input.selections must contain one to three Card seats",
                status=400,
            )
        card_ids: list[str] = []
        roles: list[str] = []
        for selection in selections:
            if (
                not isinstance(selection, Mapping)
                or set(selection) - {"cardId", "role", "registryResolution"}
                or not {"cardId", "role"}.issubset(selection)
            ):
                raise AIJobError(
                    "ai_job_input_invalid",
                    "each Card seat must use the closed Card/role/identity shape",
                    status=400,
                )
            card_ids.append(_text(selection.get("cardId"), "selection.cardId", maximum=300))
            role = _text(selection.get("role"), "selection.role", maximum=40)
            if role not in {"primary", "companion", "sentinel"}:
                raise AIJobError(
                    "ai_job_input_invalid",
                    "Card council roles are primary, companion, or sentinel",
                    status=400,
                )
            identity = selection.get("registryResolution")
            if identity is not None and not isinstance(identity, Mapping):
                raise AIJobError(
                    "ai_job_input_invalid",
                    "selection.registryResolution must be an object or null",
                    status=400,
                )
            roles.append(role)
        if len(card_ids) != len(set(card_ids)) or roles[0] != "primary" or len(roles) != len(set(roles)):
            raise AIJobError(
                "ai_job_input_invalid",
                "council requires one primary and unique Card/role seats",
                status=400,
            )
        item["analysisRunId"] = _text(item["analysisRunId"], "input.analysisRunId", maximum=280)
        item["requesterActorId"] = _text(
            item.get("requesterActorId", "human:operator"),
            "input.requesterActorId",
            maximum=300,
        )
        item["mode"] = item.get("mode", "evaluate")
        if item["mode"] != "evaluate":
            raise AIJobError(
                "ai_job_input_invalid", "Card council currently supports evaluate only", status=400
            )
        timeout = item.get("timeoutSeconds", 125.0)
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0.01 <= float(timeout) <= 600:
            raise AIJobError(
                "ai_job_input_invalid",
                "input.timeoutSeconds must be between 0.01 and 600",
                status=400,
            )
        item["timeoutSeconds"] = float(timeout)
        item["allowTest"] = _boolean(item.get("allowTest", False), "input.allowTest")
        return item

    def plan(self, project_id: str, job_input: Mapping[str, Any]):
        options = self._input(job_input)
        affected = [selection["cardId"] for selection in options["selections"]]
        evaluation_unit = options["contextPacket"].get("evaluationUnitId")
        if isinstance(evaluation_unit, str) and evaluation_unit and evaluation_unit not in affected:
            affected.append(evaluation_unit)
        return [
            {
                "unitId": f"advocate-council:{_digest(options)[:32]}",
                "unitType": "parallel-card-advocate-council",
                "affectedUnitIds": affected,
                "inputDigest": _digest(options),
                "label": f"Run {len(options['selections'])}-seat independent Card council",
            }
        ], {"handlerVersion": HANDLER_VERSION, "options": options}

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        options = handler_state["options"]
        council = ParallelCardAdvocateCouncil(
            self.db,
            self.providers,
            allow_test_provider=bool(options["allowTest"]),
        )
        token = _DynamicCouncilCancelToken(cancellation_requested)
        return council.execute_or_raise(
            context_packet=options["contextPacket"],
            selections=options["selections"],
            analysis_run_id=options["analysisRunId"],
            project_id=job["projectId"],
            requester_actor_id=options["requesterActorId"],
            mode=options["mode"],
            timeout_seconds=options["timeoutSeconds"],
            cancel_token=token,
        )

    def finalize(self, job, handler_state, completed_outputs):
        return _single_output(completed_outputs, self.kind)

    def public_checkpoint(self, unit, output):
        return {
            "councilId": output["councilId"],
            "state": output["state"],
            "seatCount": output["seatCount"],
            "completion": _copy(output["completion"]),
            "sealed": output["seal"] is not None,
            "truthStatus": output["truthStatus"],
            "participants": [
                _copy(seat["participant"])
                for seat in output["seats"]
                if seat["participant"].get("participated") is True
            ],
        }

    def public_output(self, output):
        return self.public_checkpoint({}, output) | {
            "analysisRunId": output["analysisRunId"],
            "recordDigest": output["recordDigest"],
            "partialResultsAccepted": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }


class StoryboardGenerationJobHandler:
    kind = "storyboard-generation"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.generator = CardGuidedStoryboardGenerator(db, providers)
        self.provider = providers

    @staticmethod
    def _input(value: Mapping[str, Any]) -> dict[str, Any]:
        item = _closed_input(
            value,
            allowed={
                "generationKey",
                "sourceUnitIds",
                "semanticCandidateRevisionIds",
                "cardProtocolRunIds",
                "allowTest",
            },
            required={
                "generationKey",
                "sourceUnitIds",
                "semanticCandidateRevisionIds",
                "cardProtocolRunIds",
            },
            kind="storyboard-generation",
        )
        item["generationKey"] = _text(
            item["generationKey"], "input.generationKey", maximum=300
        )
        item["sourceUnitIds"] = _text_list(
            item["sourceUnitIds"], "input.sourceUnitIds", maximum=16
        )
        item["semanticCandidateRevisionIds"] = _text_list(
            item["semanticCandidateRevisionIds"],
            "input.semanticCandidateRevisionIds",
            maximum=32,
        )
        item["cardProtocolRunIds"] = _text_list(
            item["cardProtocolRunIds"], "input.cardProtocolRunIds", maximum=16
        )
        item["allowTest"] = _boolean(item.get("allowTest", False), "input.allowTest")
        return item

    def plan(self, project_id: str, job_input: Mapping[str, Any]):
        options = self._input(job_input)
        request = self.generator.build_request(
            project_id,
            generation_key=options["generationKey"],
            source_unit_ids=options["sourceUnitIds"],
            semantic_candidate_revision_ids=options["semanticCandidateRevisionIds"],
            card_protocol_run_ids=options["cardProtocolRunIds"],
            allow_test=options["allowTest"],
        )
        affected: list[str] = []
        for value in (
            options["sourceUnitIds"]
            + options["semanticCandidateRevisionIds"]
            + options["cardProtocolRunIds"]
        ):
            if value not in affected:
                affected.append(value)
        return [
            {
                "unitId": request["requestId"],
                "unitType": "card-guided-storyboard-proposal",
                "affectedUnitIds": affected,
                "inputDigest": request["requestDigest"],
                "label": f"Generate storyboard alternatives for {len(options['sourceUnitIds'])} source units",
            }
        ], {
            "handlerVersion": HANDLER_VERSION,
            "request": request,
            "allowTest": options["allowTest"],
        }

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        request = handler_state["request"]
        raw = self.provider.invoke_storyboard(
            request, allow_test=bool(handler_state["allowTest"])
        )
        invocation = validate_storyboard_invocation(
            raw,
            request,
            allow_test=bool(handler_state["allowTest"]),
            require_current=True,
        )
        if cancellation_requested():
            raise AIJobError(
                "ai_job_cancelled_locally",
                "storyboard provider output arrived after cancellation and was not materialized",
                retryable=False,
            )
        return invocation

    def finalize(self, job, handler_state, completed_outputs):
        invocation = _single_output(completed_outputs, self.kind)
        return self.generator.materialize(
            handler_state["request"],
            invocation,
            allow_test=bool(handler_state["allowTest"]),
            require_current_verification=False,
        )

    def public_checkpoint(self, unit, output):
        return {
            "requestId": unit["unitId"],
            "proposalCount": len(output["sealedProviderResult"]["proposals"]),
            "providerParticipation": {
                "participated": True,
                **{
                    field: output["executionProvenance"][field]
                    for field in (
                        "invocationId",
                        "providerId",
                        "providerVersion",
                        "modelId",
                        "modelVersion",
                    )
                },
            },
            "avatarParticipation": "not-invoked",
        }

    def public_output(self, output):
        return {
            "schemaVersion": output["schemaVersion"],
            "generationId": output["generationId"],
            "generationKey": output["generationKey"],
            "projectId": output["projectId"],
            "manuscriptVersionId": output["manuscriptVersionId"],
            "requestId": output["requestId"],
            "providerResultDigest": output["providerResultDigest"],
            "proposalCount": len(output["proposals"]),
            "artifactIds": [artifact["artifactId"] for artifact in output["artifacts"]],
            "authority": _copy(output["authority"]),
        }


class RewriteGenerationJobHandler:
    kind = "rewrite-generation"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.store = WriterGenerationStore(db, providers)

    @staticmethod
    def _input(value: Mapping[str, Any]) -> dict[str, Any]:
        item = _closed_input(
            value,
            allowed={"command", "allowTest"},
            required={"command"},
            kind="rewrite-generation",
        )
        if not isinstance(item["command"], Mapping):
            raise AIJobError(
                "ai_job_input_invalid", "input.command must be an object", status=400
            )
        item["command"] = validate_writer_generation_command(item["command"])
        item["allowTest"] = _boolean(item.get("allowTest", False), "input.allowTest")
        return item

    def plan(self, project_id: str, job_input: Mapping[str, Any]):
        options = self._input(job_input)
        command = options["command"]
        state = self.store._source_state(project_id, command)
        affected = [span["operationId"] for span in state["allowedSpans"]]
        return [
            {
                "unitId": command["generationId"],
                "unitType": "bounded-rewrite-variant-set",
                "affectedUnitIds": affected,
                "inputDigest": _digest(command),
                "label": f"Generate {command['variantCount']} inert bounded rewrite variants",
            }
        ], {
            "handlerVersion": HANDLER_VERSION,
            "command": command,
            "allowTest": options["allowTest"],
        }

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        result = self.store.generate(
            job["projectId"],
            handler_state["command"],
            actor_id="system:ai-job-worker",
            allow_test=bool(handler_state["allowTest"]),
        )
        if cancellation_requested():
            # WriterGenerationStore has already committed only inert peer
            # branches. Preserve that truthful output as a checkpoint; the
            # orchestrator will then terminate the job as cancelled.
            result = {**result, "cancellationObservedAfterInertMaterialization": True}
        return result

    def finalize(self, job, handler_state, completed_outputs):
        return _single_output(completed_outputs, self.kind)

    def public_checkpoint(self, unit, output):
        run = output["run"]
        return {
            "generationId": run["generationId"],
            "variantIds": [variant["variantId"] for variant in output["variants"]],
            "providerInvoked": output["providerInvoked"],
            "idempotentReplay": output["idempotentReplay"],
            "implementationParticipant": _copy(run["implementationParticipant"]),
            "avatarParticipation": "not-invoked",
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }

    def public_output(self, output):
        return {
            "schemaVersion": output["schemaVersion"],
            "state": output["state"],
            "generationId": output["run"]["generationId"],
            "variantIds": [variant["variantId"] for variant in output["variants"]],
            "completionId": output["completion"]["completionId"],
            "authority": _copy(output["authority"]),
            "avatarParticipation": "not-invoked",
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
        }


def _file_digest(path: Path) -> str:
    import hashlib

    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class MemoryImportJobHandler:
    kind = "memory-import"

    def __init__(self, db: Database):
        self.memory = MemoryStore(db)

    def plan(self, project_id, job_input):
        item = _closed_input(
            job_input,
            allowed={"sourcePath", "expectedSha256", "realm", "authorityScope", "title"},
            required={"sourcePath", "expectedSha256"},
            kind=self.kind,
        )
        source = Path(_text(item["sourcePath"], "input.sourcePath", maximum=4_000)).expanduser().resolve()
        if not source.is_file() or source.is_symlink():
            raise AIJobError("ai_job_source_invalid", "memory import source must be a regular non-symlink file", status=400)
        expected = _text(item["expectedSha256"], "input.expectedSha256", maximum=64)
        if len(expected) != 64 or any(character not in "0123456789abcdef" for character in expected):
            raise AIJobError("ai_job_input_invalid", "input.expectedSha256 must be a lowercase SHA-256 digest", status=400)
        actual = _file_digest(source)
        if actual != expected:
            raise AIJobError("ai_job_source_drift", "memory import source digest does not match expectedSha256", status=409)
        state = {
            "handlerVersion": HANDLER_VERSION,
            "sourcePath": str(source),
            "sourceSha256": actual,
            "sourceByteCount": source.stat().st_size,
            "realm": item.get("realm", "real-interaction"),
            "authorityScope": item.get("authorityScope", "recorded-occurrence"),
            "title": item.get("title"),
        }
        unit_id = f"memory-source-{actual[:24]}"
        return [{
            "unitId": unit_id,
            "unitType": "codex-rollout-import",
            "affectedUnitIds": [unit_id],
            "inputDigest": actual,
            "label": f"Import frozen Codex rollout {actual[:12]}",
        }], state

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        source = Path(handler_state["sourcePath"])
        if not source.is_file() or source.is_symlink() or _file_digest(source) != handler_state["sourceSha256"]:
            raise AIJobError("ai_job_source_drift", "memory import source changed after planning", retryable=False)
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "memory import was cancelled before mutation", retryable=False)
        result = self.memory.import_codex_rollout(
            source,
            realm=handler_state["realm"],
            authority_scope=handler_state["authorityScope"],
            title=handler_state["title"],
        )
        return result

    def finalize(self, job, handler_state, completed_outputs):
        return _single_output(completed_outputs, self.kind)

    def public_checkpoint(self, unit, output):
        coverage = output["coverage"]
        return {
            "importId": output["importId"],
            "blobDigest": output["blobDigest"],
            "occurrenceCount": coverage["occurrenceCount"],
            "witnessCount": coverage["witnessCount"],
            "credentialRedactionCount": coverage["credentialRedactionCount"],
            "recordDigest": output["recordDigest"],
            "idempotentReplay": output["idempotentReplay"],
        }

    def public_output(self, output):
        return self.public_checkpoint({}, output)


class MemoryCompactionJobHandler:
    kind = "memory-compaction"

    def __init__(self, db: Database):
        self.memory = MemoryStore(db)

    def plan(self, project_id, job_input):
        item = _closed_input(job_input, allowed={"requests"}, required={"requests"}, kind=self.kind)
        requests = item["requests"]
        if not isinstance(requests, list) or not 1 <= len(requests) <= 2_000 or any(not isinstance(value, Mapping) for value in requests):
            raise AIJobError("ai_job_input_invalid", "input.requests must contain 1 through 2000 compaction request objects", status=400)
        sealed = [_copy(dict(value)) for value in requests]
        units = []
        for index, request in enumerate(sealed, start=1):
            digest = _digest(request)
            units.append({
                "unitId": f"memory-compaction-{index:04d}-{digest[:16]}",
                "unitType": "memory-compaction-node",
                "affectedUnitIds": [f"memory-compaction-input-{digest[:24]}"],
                "inputDigest": digest,
                "label": f"Compile {request.get('level', 'unknown')} memory node {index}",
            })
        return units, {"handlerVersion": HANDLER_VERSION, "requests": sealed}

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "compaction was cancelled before mutation", retryable=False)
        index = int(unit["sequence"]) - 1
        request = handler_state["requests"][index]
        if _digest(request) != unit["inputDigest"]:
            raise AIJobError("ai_job_source_drift", "compaction request digest drifted", retryable=False)
        return self.memory.compile_compaction_node(request)

    def finalize(self, job, handler_state, completed_outputs):
        return {
            "schemaVersion": "hapa.ai-job-memory-compaction-output.v1",
            "nodeIds": [item["nodeId"] for item in completed_outputs],
            "recordDigests": [item["recordDigest"] for item in completed_outputs],
            **_copy(_UNIT_OUTPUT_AUTHORITY),
        }

    def public_checkpoint(self, unit, output):
        return {
            "nodeId": output["nodeId"],
            "level": output["level"],
            "coverageManifestId": output["coverageManifest"]["manifestId"],
            "occurrenceCount": output["coverageManifest"]["occurrenceCount"],
            "recordDigest": output["recordDigest"],
            "idempotentReplay": output["idempotentReplay"],
        }

    def public_output(self, output):
        return _copy(output)


class MemoryRoleInferenceJobHandler:
    kind = "memory-role-inference"

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.memory = MemoryStore(db)
        self.providers = providers

    def plan(self, project_id, job_input):
        item = _closed_input(job_input, allowed={"request"}, required={"request"}, kind=self.kind)
        request = item["request"]
        if not isinstance(request, Mapping):
            raise AIJobError("ai_job_input_invalid", "input.request must be an RGB request object", status=400)
        sealed = _copy(dict(request))
        digest = _digest(sealed)
        unit_id = f"memory-rgb-{digest[:24]}"
        return [{
            "unitId": unit_id,
            "unitType": "memory-rgb-qualification",
            "affectedUnitIds": [unit_id],
            "inputDigest": digest,
            "label": "Execute frozen Red, Blue, and Green memory roles",
        }], {"handlerVersion": HANDLER_VERSION, "request": sealed}

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "RGB inference was cancelled before provider invocation", retryable=False)
        return self.memory.qualify_rgb(handler_state["request"], self.providers)

    def finalize(self, job, handler_state, completed_outputs):
        return _single_output(completed_outputs, self.kind)

    def public_checkpoint(self, unit, output):
        return {
            "qualificationId": output["qualificationId"],
            "qualificationRunId": output["qualificationRunId"],
            "status": output["status"],
            "provider": _copy(output["provider"]),
            "receiptIds": _copy(output["receiptIds"]),
            "artifactIds": _copy(output["artifactIds"]),
            "recordDigest": output["recordDigest"],
        }

    def public_output(self, output):
        return self.public_checkpoint({}, output)


class MemoryBenchmarkJobHandler:
    kind = "memory-benchmark"

    def __init__(self, db: Database):
        self.allowed_root = db.path.parent.resolve()

    def plan(self, project_id, job_input):
        item = _closed_input(job_input, allowed={"profiles", "workRoot"}, required={"profiles", "workRoot"}, kind=self.kind)
        profiles = _text_list(item["profiles"], "input.profiles", maximum=len(OFFICIAL_PROFILES))
        if any(profile not in OFFICIAL_PROFILES for profile in profiles):
            raise AIJobError("ai_job_input_invalid", "input.profiles contains an unsupported benchmark profile", status=400)
        root = Path(_text(item["workRoot"], "input.workRoot", maximum=4_000)).expanduser().resolve()
        if root != self.allowed_root and self.allowed_root not in root.parents:
            raise AIJobError(
                "ai_job_input_invalid",
                "input.workRoot must stay beneath the Studio database directory",
                status=400,
            )
        if root.exists() and (not root.is_dir() or root.is_symlink()):
            raise AIJobError("ai_job_input_invalid", "input.workRoot must be a directory or absent path", status=400)
        units = [{
            "unitId": f"memory-benchmark-{profile}",
            "unitType": "synthetic-memory-benchmark",
            "affectedUnitIds": [f"benchmark-profile-{profile}"],
            "inputDigest": _digest({"profile": profile, "benchmarkVersion": "hapa-novel-scale-benchmark-v1"}),
            "label": f"Run isolated {profile} memory benchmark",
        } for profile in profiles]
        return units, {"handlerVersion": HANDLER_VERSION, "profiles": profiles, "workRoot": str(root)}

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "benchmark was cancelled before execution", retryable=False)
        profile = handler_state["profiles"][int(unit["sequence"]) - 1]
        attempt = job["currentAttempt"]["attemptNumber"]
        work = (
            Path(handler_state["workRoot"])
            / f"job-{_digest(job['jobId'])[:24]}"
            / f"attempt-{attempt}"
            / profile
        )
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise AIJobError("ai_job_benchmark_workspace_dirty", "attempt benchmark workspace is not empty", retryable=False)
        report = run_profile(profile, work_root=work)
        return validate_profile_report(report)

    def finalize(self, job, handler_state, completed_outputs):
        return {
            "schemaVersion": "hapa.ai-job-memory-benchmark-output.v1",
            "profiles": [self.public_checkpoint({}, item) for item in completed_outputs],
            "allPassed": all(item["budgetEvaluation"]["passed"] for item in completed_outputs),
            "bodyFree": True,
            **_copy(_UNIT_OUTPUT_AUTHORITY),
        }

    def public_checkpoint(self, unit, output):
        return {
            "profileId": output["profile"]["profileId"],
            "reportDigest": output["reportDigest"],
            "passed": output["budgetEvaluation"]["passed"],
            "targetWordCount": output["profile"]["targetWordCount"],
            "realModelInvocationCount": output["authority"]["realModelInvocationCount"],
            "bodyFree": output["authority"]["bodyFreeReport"],
        }

    def public_output(self, output):
        return _copy(output)


class MemoryHistoryPilotJobHandler:
    """Run one bounded, consented history slice through the complete memory pipeline."""

    kind = "memory-history-pilot"
    stages = ("import", "evidence", "rgb", "state", "compaction", "packet", "audit")

    def __init__(self, db: Database, providers: ProviderRegistry):
        self.db = db
        self.memory = MemoryStore(db)
        self.jobs = AIJobStore(db)
        self.providers = providers

    @staticmethod
    def _database_bytes(path: Path) -> int:
        return sum(
            candidate.stat().st_size
            for candidate in (path, Path(f"{path}-wal"), Path(f"{path}-shm"))
            if candidate.exists()
        )

    @staticmethod
    def _positive_integer(value: Any, path: str, *, maximum: int) -> int:
        if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= maximum:
            raise AIJobError("ai_job_input_invalid", f"{path} must be an integer from 1 through {maximum}", status=400)
        return value

    def plan(self, project_id, job_input):
        item = _closed_input(
            job_input,
            allowed={
                "sourcePath", "expectedSha256", "providerId", "modelId",
                "expectedModelRevision", "consent", "budgets", "plannedStopAfterStage",
            },
            required={
                "sourcePath", "expectedSha256", "providerId", "modelId",
                "expectedModelRevision", "consent", "budgets",
            },
            kind=self.kind,
        )
        source = Path(_text(item["sourcePath"], "input.sourcePath", maximum=4_000)).expanduser().resolve()
        if not source.is_file() or source.is_symlink():
            raise AIJobError("ai_job_source_invalid", "pilot source must be a regular non-symlink file", status=400)
        expected = _text(item["expectedSha256"], "input.expectedSha256", maximum=64)
        if len(expected) != 64 or any(character not in "0123456789abcdef" for character in expected):
            raise AIJobError("ai_job_input_invalid", "input.expectedSha256 must be a lowercase SHA-256 digest", status=400)
        actual = _file_digest(source)
        if actual != expected:
            raise AIJobError("ai_job_source_drift", "pilot source digest does not match expectedSha256", status=409)
        inventory = inspect_codex_rollout(source)

        consent = item["consent"]
        if not isinstance(consent, Mapping) or set(consent) != {
            "authorizedBy", "authorizationId", "scope", "sourceDigest", "approvedAt"
        }:
            raise AIJobError("ai_job_input_invalid", "input.consent must match the closed pilot consent contract", status=400)
        sealed_consent = {
            "authorizedBy": _text(consent["authorizedBy"], "input.consent.authorizedBy", maximum=500),
            "authorizationId": _text(consent["authorizationId"], "input.consent.authorizationId", maximum=500),
            "scope": _text(consent["scope"], "input.consent.scope", maximum=200),
            "sourceDigest": _text(consent["sourceDigest"], "input.consent.sourceDigest", maximum=64),
            "approvedAt": _text(consent["approvedAt"], "input.consent.approvedAt", maximum=100),
        }
        if sealed_consent["scope"] != "bounded-private-memory-pilot" or sealed_consent["sourceDigest"] != actual:
            raise AIJobError("memory_history_pilot_consent_invalid", "pilot consent is not bound to this source and scope", status=403)

        budgets = item["budgets"]
        budget_names = {
            "maxSourceBytes", "maxSourceEvents", "maxElapsedSeconds",
            "maxDatabaseGrowthBytes", "maxProviderInvocations", "minValidArtifactRate",
        }
        if not isinstance(budgets, Mapping) or set(budgets) != budget_names:
            raise AIJobError("ai_job_input_invalid", "input.budgets must match the closed pilot budget contract", status=400)
        sealed_budgets = {
            "maxSourceBytes": self._positive_integer(budgets["maxSourceBytes"], "input.budgets.maxSourceBytes", maximum=10_000_000_000),
            "maxSourceEvents": self._positive_integer(budgets["maxSourceEvents"], "input.budgets.maxSourceEvents", maximum=10_000_000),
            "maxElapsedSeconds": self._positive_integer(budgets["maxElapsedSeconds"], "input.budgets.maxElapsedSeconds", maximum=86_400),
            "maxDatabaseGrowthBytes": self._positive_integer(budgets["maxDatabaseGrowthBytes"], "input.budgets.maxDatabaseGrowthBytes", maximum=100_000_000_000),
            "maxProviderInvocations": self._positive_integer(budgets["maxProviderInvocations"], "input.budgets.maxProviderInvocations", maximum=1_000),
        }
        rate = budgets["minValidArtifactRate"]
        if isinstance(rate, bool) or not isinstance(rate, (int, float)) or not 0 < float(rate) <= 1:
            raise AIJobError("ai_job_input_invalid", "input.budgets.minValidArtifactRate must be greater than zero and at most one", status=400)
        sealed_budgets["minValidArtifactRate"] = float(rate)
        if sealed_budgets["maxProviderInvocations"] < 5:
            raise AIJobError(
                "memory_history_pilot_provider_budget_insufficient",
                "the complete pilot requires three RGB calls and two exact-token measurements",
                status=409,
            )
        if inventory["byteCount"] > sealed_budgets["maxSourceBytes"] or inventory["sourceLineCount"] > sealed_budgets["maxSourceEvents"]:
            raise AIJobError("memory_history_pilot_source_budget_exceeded", "pilot source exceeds its authorized size or event budget", status=409)

        stop = item.get("plannedStopAfterStage")
        if stop is not None and stop not in self.stages[:-1]:
            raise AIJobError("ai_job_input_invalid", "input.plannedStopAfterStage must name a pre-audit pilot stage", status=400)
        provider_id = _text(item["providerId"], "input.providerId", maximum=200)
        model_id = _text(item["modelId"], "input.modelId", maximum=500)
        model_revision = _text(item["expectedModelRevision"], "input.expectedModelRevision", maximum=500)
        units = [{
            "unitId": f"memory-history-pilot-{index:02d}-{stage}",
            "unitType": f"memory-history-pilot-{stage}",
            "affectedUnitIds": [f"pilot-source-{actual[:24]}"],
            "inputDigest": _digest({"stage": stage, "sourceSha256": actual, "providerId": provider_id, "modelId": model_id}),
            "label": f"Memory history pilot: {stage}",
        } for index, stage in enumerate(self.stages, start=1)]
        return units, {
            "handlerVersion": HANDLER_VERSION,
            "sourcePath": str(source),
            "sourceSha256": actual,
            "sourceByteCount": inventory["byteCount"],
            "sourceEventCount": inventory["sourceLineCount"],
            "nativeConversationId": inventory["nativeConversationId"],
            "providerId": provider_id,
            "modelId": model_id,
            "expectedModelRevision": model_revision,
            "consent": sealed_consent,
            "budgets": sealed_budgets,
            "plannedStopAfterStage": stop,
            "plannedAt": utc_now(),
            "initialDatabaseBytes": self._database_bytes(self.db.path),
        }

    def _outputs(self, job_id: str) -> dict[str, dict[str, Any]]:
        checkpoints = self.jobs._completed_by_unit(job_id, include_private=True)
        return {
            unit_id.rsplit("-", 1)[-1]: checkpoint["output"]
            for unit_id, checkpoint in checkpoints.items()
        }

    @staticmethod
    def _state_request(state: Mapping[str, Any], evidence: Mapping[str, Any], qualification: Mapping[str, Any]) -> dict[str, Any]:
        statuses = {
            "entities": "observed", "relationships": "proposed", "chronology": "observed",
            "branches": "unknown", "goals": "proposed", "commitments": "unknown",
            "questions": "open", "risks": "open", "decisions": "unknown", "observations": "observed",
        }
        categories = {}
        for kind, status in statuses.items():
            categories[kind] = [{
                "localId": f"{kind}-pilot", "subject": "memory-pilot:bounded-source",
                "predicate": f"has-{kind}", "value": {"boundedPilot": kind}, "status": status,
                "knowledgeStatus": "observed" if kind in {"entities", "chronology", "observations"} else "unknown",
                "truthStatus": "observed" if kind in {"entities", "chronology", "observations"} else "unknown",
                "transitionAuthorityRef": None,
                "ownerActorId": state["consent"]["authorizedBy"] if kind in {"goals", "commitments"} else None,
                "evidenceCapsuleIds": [evidence["capsuleId"]], "assertionIds": [], "conflictRefs": [],
                "sourceTime": evidence["sourceTime"], "validityTime": None,
            }]
        return {
            "qualificationId": qualification["qualificationId"], "assertionReconciliationIds": [],
            "agentIdentityId": "local-agent:memory-pilot-revision-1",
            "characterInstanceId": "character-instance:memory-pilot-main",
            "compilerExecutionId": f"state-compiler:{state['sourceSha256'][:24]}",
            "realm": "real-interaction", "timeline": None, "canonSnapshotRef": "canon-snapshot:none-pilot",
            "knowledgeCutoff": evidence["sourceTime"],
            "authorization": {
                "actorId": state["consent"]["authorizedBy"],
                "authorizationId": state["consent"]["authorizationId"],
                "scope": "compile-candidate-structured-state",
            },
            "summary": "Evidence-bound candidate state from one bounded private history pilot.",
            "state": categories, "proposedChanges": [], "conflicts": [],
            "unresolvedIssues": ["Corpus-scale expansion still requires a separate human gate."],
            "omissionMap": ["Unselected source occurrences and all other providers remain outside this pilot."],
        }

    def _compaction_request(self, level, state_id, evidence_occurrence_id, *, sources=None, children=None, execution=None):
        return {
            "level": level, "sourceOccurrenceIds": sources or [], "childNodeIds": children or [],
            "summary": f"Bounded {level} pilot summary with exact source coverage.",
            "keyClaims": [{
                "claimId": f"claim-{execution or level}",
                "content": f"The {level} pilot node preserves exact selected-source coverage.",
                "evidenceOccurrenceIds": [evidence_occurrence_id], "truthStatus": "observed",
            }],
            "unresolvedIssues": ["Corpus-scale retrieval quality remains unproven."],
            "omissionMap": ["Exact bodies remain in the local private occurrence archive."],
            "crossLinks": [{
                "linkType": "topic", "targetRef": "topic:bounded-memory-pilot",
                "evidenceOccurrenceIds": [evidence_occurrence_id], "retrievalHypothesis": True,
            }],
            "structuredStateId": state_id, "realm": "real-interaction", "timeline": None,
            "accessPolicy": "local-private",
            "provenance": {
                "actorId": "system:memory-history-pilot", "executionId": execution or f"pilot-{level}",
                "compilerVersion": "hapa.memory-compaction-compiler.v1", "generatedAt": utc_now(),
            },
            "supersedesNodeId": None,
        }

    def _execute_stage(self, job, stage, state, cancellation_requested):
        prior = self._outputs(job["jobId"])
        if stage == "import":
            source = Path(state["sourcePath"])
            if not source.is_file() or source.is_symlink() or _file_digest(source) != state["sourceSha256"]:
                raise AIJobError("ai_job_source_drift", "pilot source changed after planning", retryable=False)
            result = self.memory.import_codex_rollout(source, realm="real-interaction", authority_scope="bounded-private-memory-pilot", title="Bounded memory history pilot")
            return {
                "stage": stage, "importId": result["importId"], "nativeConversationId": result["nativeConversationId"],
                "occurrenceCount": result["coverage"]["occurrenceCount"], "witnessCount": result["coverage"]["witnessCount"],
                "recordDigest": result["recordDigest"], "idempotentReplay": result["idempotentReplay"],
            }
        if stage == "evidence":
            imported = prior["import"]
            rows = self.memory.occurrences(imported["nativeConversationId"], limit=500)["items"]
            candidates = [row for row in rows if isinstance(row.get("representation", {}).get("text"), str) and row["representation"]["text"].strip() and row.get("sourceTime")]
            if len(rows) < 16 or not candidates:
                raise AIJobError("memory_history_pilot_evidence_unavailable", "pilot requires sixteen occurrences and one textual evidence occurrence", retryable=False)
            occurrence = candidates[0]
            text = occurrence["representation"]["text"]
            quote = text.strip()[: min(160, len(text.strip()))]
            start = text.index(quote)
            capsule = self.memory.create_capsule({
                "purpose": "Bounded full-history pilot qualification evidence",
                "evidence": [{"occurrenceId": occurrence["occurrenceId"], "start": start, "end": start + len(quote), "quote": quote}],
                "counterevidence": [], "realm": "real-interaction", "authorityScope": "bounded-private-memory-pilot",
                "accessPolicy": "local-private",
            })
            return {
                "stage": stage, "capsuleId": capsule["capsuleId"], "capsuleRecordDigest": capsule["recordDigest"],
                "evidenceOccurrenceId": occurrence["occurrenceId"], "sourceTime": occurrence["sourceTime"],
                "compactionOccurrenceIds": [row["occurrenceId"] for row in rows[:16]], "selectedOccurrenceCount": 16,
            }
        if stage == "rgb":
            evidence = prior["evidence"]
            qualification = self.memory.qualify_rgb({
                "providerId": state["providerId"], "modelId": state["modelId"],
                "purpose": "Qualify Red, Blue, and Green roles for a bounded private history pilot.",
                "sourceOccurrenceIds": [evidence["evidenceOccurrenceId"]], "evidenceCapsuleIds": [evidence["capsuleId"]],
                "assertionReconciliationIds": [], "realm": "real-interaction", "timeline": None,
                "accessScope": "local-private", "promptRevision": MEMORY_ROLE_PROMPT_REVISION,
            }, self.providers)
            if qualification["provider"]["modelRevision"] != state["expectedModelRevision"]:
                raise AIJobError("memory_history_pilot_model_revision_mismatch", "RGB pilot did not execute on the authorized model revision", retryable=False)
            return {
                "stage": stage, "qualificationId": qualification["qualificationId"],
                "qualificationRunId": qualification["qualificationRunId"], "status": qualification["status"],
                "provider": qualification["provider"], "receiptIds": qualification["receiptIds"],
                "artifactIds": qualification["artifactIds"], "trustedChecks": qualification["trustedChecks"],
                "recordDigest": qualification["recordDigest"],
            }
        if stage == "state":
            result = self.memory.compile_structured_state(self._state_request(state, prior["evidence"], prior["rgb"]))
            return {
                "stage": stage, "stateId": result["stateId"], "recordDigest": result["recordDigest"],
                "entryCounts": {key: len(value) for key, value in result["state"].items()},
                "candidateOnly": True,
            }
        if stage == "compaction":
            evidence = prior["evidence"]
            occurrence_ids = evidence["compactionOccurrenceIds"]
            state_id = prior["state"]["stateId"]
            episodes = []
            for index in range(0, 16, 2):
                pair = occurrence_ids[index:index + 2]
                episodes.append(self.memory.compile_compaction_node(self._compaction_request(
                    "episode", state_id, pair[0], sources=pair, execution=f"pilot-episode-{index // 2}",
                )))
            phases = []
            for index in range(0, 8, 2):
                phases.append(self.memory.compile_compaction_node(self._compaction_request(
                    "phase", state_id, occurrence_ids[index * 2],
                    children=[item["nodeId"] for item in episodes[index:index + 2]], execution=f"pilot-phase-{index // 2}",
                )))
            epochs = []
            for index in range(0, 4, 2):
                epochs.append(self.memory.compile_compaction_node(self._compaction_request(
                    "epoch", state_id, occurrence_ids[index * 4],
                    children=[item["nodeId"] for item in phases[index:index + 2]], execution=f"pilot-epoch-{index // 2}",
                )))
            root = self.memory.compile_compaction_node(self._compaction_request(
                "root", state_id, occurrence_ids[0], children=[item["nodeId"] for item in epochs], execution="pilot-root",
            ))
            return {
                "stage": stage, "rootNodeId": root["nodeId"], "rootRecordDigest": root["recordDigest"],
                "selectedEpisodeNodeId": episodes[0]["nodeId"], "episodeCount": 8, "phaseCount": 4,
                "epochCount": 2, "rootCount": 1, "occurrenceCount": root["coverageManifest"]["occurrenceCount"],
            }
        if stage == "packet":
            evidence = prior["evidence"]
            compaction = prior["compaction"]
            packet = self.memory.compile_inheritance_packet({
                "rootNodeId": compaction["rootNodeId"], "selectedNodeIds": [compaction["selectedEpisodeNodeId"]],
                "agentIdentityId": "local-agent:memory-pilot-revision-1",
                "characterInstanceId": "character-instance:memory-pilot-main",
                "compilerExecutionId": f"packet-compiler:{state['sourceSha256'][:24]}",
                "providerId": state["providerId"], "modelId": state["modelId"],
                "expectedModelRevision": state["expectedModelRevision"], "timeline": None,
                "knowledgeCutoff": evidence["sourceTime"], "canonSnapshotRef": "canon-snapshot:none-pilot",
                "currentGoals": ["Verify bounded history processing without authorizing expansion."],
                "openLoops": ["A separate human expansion gate remains open."],
                "protectedTraits": ["Do not invent unavailable facts or silently drop failed stages."],
                "voiceExemplarRefs": [], "policyScope": "bounded-private-memory-pilot-orientation-only",
                "systemInstructions": "Use this candidate memory only for bounded local orientation. It grants no mutation or publication authority.",
                "schemaDefinitions": [{"name": "bounded-pilot-output", "type": "object"}],
                "toolDefinitions": [{"name": "memory-expand", "description": "Read scoped exact evidence with local authorization."}],
                "tokenBudget": 8_192, "outputReserveTokens": 1_024,
                "reasoningReserveTokens": 512, "toolContinuationReserveTokens": 256,
            }, self.providers)
            return {
                "stage": stage, "packetId": packet["packetId"], "recordDigest": packet["recordDigest"],
                "tokenAccounting": packet["tokenAccounting"], "tokenizerReceipt": packet["tokenizerReceipt"],
                "omissionCount": len(packet["omissions"]), "orientationOnly": packet["authority"]["orientationOnly"],
            }
        if stage == "audit":
            replay = self.memory.replay()
            elapsed = sum(float(value.get("elapsedSeconds", 0)) for value in prior.values())
            growth = self._database_bytes(self.db.path) - state["initialDatabaseBytes"]
            provider_calls = 3 + int(prior["packet"]["tokenAccounting"]["countCallCount"])
            valid_artifacts = sum(1 for value in prior["rgb"]["trustedChecks"].values() if value is True)
            relevant_checks = sum(1 for key in prior["rgb"]["trustedChecks"] if key != "modelSelfCertificationAccepted")
            valid_rate = valid_artifacts / max(1, relevant_checks)
            gates = {
                "quality": replay["ok"] and valid_rate >= state["budgets"]["minValidArtifactRate"],
                "privacy": state["consent"]["scope"] == "bounded-private-memory-pilot",
                "resource": growth <= state["budgets"]["maxDatabaseGrowthBytes"] and provider_calls <= state["budgets"]["maxProviderInvocations"],
                "runtime": elapsed <= state["budgets"]["maxElapsedSeconds"],
            }
            failed = sorted(key for key, passed in gates.items() if not passed)
            if failed:
                raise AIJobError("memory_history_pilot_gate_failed", f"pilot failed gates: {', '.join(failed)}", retryable=False)
            return {
                "stage": stage, "gates": gates, "replayOk": replay["ok"], "replayFailureCount": len(replay["failures"]),
                "databaseGrowthBytes": growth, "providerInvocationCount": provider_calls,
                "validArtifactRate": valid_rate, "measuredStageElapsedSeconds": elapsed,
                "expansionAuthorized": False, "humanExpansionGateRequired": True,
            }
        raise AIJobError("ai_job_handler_invalid", f"unsupported pilot stage {stage}", retryable=False)

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "history pilot was cancelled before stage execution", retryable=False)
        stage = self.stages[int(unit["sequence"]) - 1]
        prior = self._outputs(job["jobId"])
        prior_elapsed = sum(float(value.get("elapsedSeconds", 0)) for value in prior.values())
        database_growth = self._database_bytes(self.db.path) - handler_state["initialDatabaseBytes"]
        provider_calls = (3 if "rgb" in prior else 0) + (
            int(prior["packet"]["tokenAccounting"]["countCallCount"]) if "packet" in prior else 0
        )
        if prior_elapsed > handler_state["budgets"]["maxElapsedSeconds"]:
            raise AIJobError("memory_history_pilot_runtime_budget_exceeded", "pilot runtime budget was exhausted before the next stage", retryable=False)
        if database_growth > handler_state["budgets"]["maxDatabaseGrowthBytes"]:
            raise AIJobError("memory_history_pilot_storage_budget_exceeded", "pilot storage budget was exhausted before the next stage", retryable=False)
        upcoming_calls = 3 if stage == "rgb" else (2 if stage == "packet" else 0)
        if provider_calls + upcoming_calls > handler_state["budgets"]["maxProviderInvocations"]:
            raise AIJobError("memory_history_pilot_provider_budget_exceeded", "pilot provider-invocation budget would be exceeded by the next stage", retryable=False)
        started = time.monotonic()
        result = self._execute_stage(job, stage, handler_state, cancellation_requested)
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "history pilot stage output arrived after cancellation", retryable=False)
        result["elapsedSeconds"] = time.monotonic() - started
        if handler_state.get("plannedStopAfterStage") == stage:
            self.jobs.cancel(
                job["jobId"],
                build_action_request(
                    "cancel", idempotency_key=f"planned-stop-{stage}-{handler_state['sourceSha256'][:16]}",
                    reason=f"Planned bounded pilot checkpoint stop after {stage}; resume must reuse committed checkpoints.",
                ),
                actor_id="system:planned-pilot-checkpoint-stop",
            )
        return result

    def finalize(self, job, handler_state, completed_outputs):
        by_stage = {item["stage"]: item for item in completed_outputs}
        return {
            "schemaVersion": "hapa.memory-history-pilot-output.v1",
            "sourceDigest": handler_state["sourceSha256"],
            "stageReceipts": [self.public_checkpoint({}, by_stage[stage]) for stage in self.stages],
            "gates": by_stage["audit"]["gates"],
            "attemptCount": job["currentAttempt"]["attemptNumber"],
            "plannedStopAfterStage": handler_state.get("plannedStopAfterStage"),
            "expansionAuthorized": False, "humanExpansionGateRequired": True,
            **_copy(_UNIT_OUTPUT_AUTHORITY),
        }

    def public_checkpoint(self, unit, output):
        safe = {key: _copy(value) for key, value in output.items() if key not in {"compactionOccurrenceIds", "tokenizerReceipt"}}
        safe["bodyFree"] = True
        return safe

    def public_output(self, output):
        return _copy(output)


class CreativeActorJobHandler:
    kind = "creative-actor"

    def __init__(self, providers: ProviderRegistry):
        self.providers = providers

    def plan(self, project_id, job_input):
        item = _closed_input(job_input, allowed={"providerId", "modelId", "request"}, required={"providerId", "modelId"}, kind=self.kind)
        request = validate_scene_role_request(item.get("request", build_actor_request()))
        if request["role"] != "creative-actor":
            raise AIJobError("ai_job_input_invalid", "creative-actor job requires a creative-actor request", status=400)
        state = {
            "handlerVersion": HANDLER_VERSION,
            "providerId": _text(item["providerId"], "input.providerId", maximum=200),
            "modelId": _text(item["modelId"], "input.modelId", maximum=500),
            "request": request,
        }
        scene_ref = f"scene-ref-{_digest(request['sceneId'])[:24]}"
        character_ref = f"character-ref-{_digest(request['characterInstanceId'])[:24]}"
        return [{
            "unitId": f"creative-actor-{request['requestDigest'][:24]}",
            "unitType": "creative-actor-proposal",
            "affectedUnitIds": [scene_ref, character_ref],
            "inputDigest": request["requestDigest"],
            "label": f"Generate actor proposal for {request['sceneId']}",
        }], state

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "actor work was cancelled before provider invocation", retryable=False)
        result = self.providers.invoke_scene_role(
            handler_state["providerId"], handler_state["request"], model_id=handler_state["modelId"]
        )
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "actor output arrived after cancellation and was quarantined", retryable=False)
        return result

    def finalize(self, job, handler_state, completed_outputs):
        return _single_output(completed_outputs, self.kind)

    def public_checkpoint(self, unit, output):
        return {
            "role": output["role"],
            "executionId": output["executionId"],
            "requestDigest": output["requestDigest"],
            "resultDigest": output["resultDigest"],
            "executionProvenance": _copy(output["executionProvenance"]),
            "authority": _copy(output["authority"]),
        }

    def public_output(self, output):
        return self.public_checkpoint({}, output)


class SceneWorkJobHandler(CreativeActorJobHandler):
    kind = "scene-work"

    def __init__(self, db: Database, providers: ProviderRegistry):
        super().__init__(providers)
        self.store = AIJobStore(db)

    def plan(self, project_id, job_input):
        item = _closed_input(job_input, allowed={"providerId", "modelId", "actorRequest"}, required={"providerId", "modelId"}, kind=self.kind)
        actor = validate_scene_role_request(item.get("actorRequest", build_actor_request()))
        if actor["role"] != "creative-actor":
            raise AIJobError("ai_job_input_invalid", "scene-work actorRequest must use the creative-actor role", status=400)
        provider_id = _text(item["providerId"], "input.providerId", maximum=200)
        model_id = _text(item["modelId"], "input.modelId", maximum=500)
        narrator_plan_digest = _digest({"actorRequestDigest": actor["requestDigest"], "role": "narrator"})
        scene_ref = f"scene-ref-{_digest(actor['sceneId'])[:24]}"
        character_ref = f"character-ref-{_digest(actor['characterInstanceId'])[:24]}"
        units = [
            {
                "unitId": f"scene-actor-{actor['requestDigest'][:24]}",
                "unitType": "creative-actor-proposal",
                "affectedUnitIds": [scene_ref, character_ref],
                "inputDigest": actor["requestDigest"],
                "label": f"Generate actor proposal for {actor['sceneId']}",
            },
            {
                "unitId": f"scene-narrator-{narrator_plan_digest[:24]}",
                "unitType": "narrator-proposal",
                "affectedUnitIds": [scene_ref, character_ref],
                "inputDigest": narrator_plan_digest,
                "label": f"Generate narrator proposal bound to actor output for {actor['sceneId']}",
            },
        ]
        return units, {
            "handlerVersion": HANDLER_VERSION,
            "providerId": provider_id,
            "modelId": model_id,
            "actorRequest": actor,
            "narratorPlanDigest": narrator_plan_digest,
        }

    def execute_unit(self, job, unit, handler_state, cancellation_requested):
        if unit["sequence"] == 1:
            request = handler_state["actorRequest"]
        else:
            completed = self.store._completed_by_unit(job["jobId"], include_private=True)
            actor_unit_id = job["plan"]["units"][0]["unitId"]
            actor_checkpoint = completed.get(actor_unit_id)
            if actor_checkpoint is None:
                raise AIJobError("ai_job_dependency_missing", "narrator unit requires the durable actor checkpoint", retryable=True)
            actor = handler_state["actorRequest"]
            request = {
                "schemaVersion": SCENE_ROLE_REQUEST_VERSION,
                "role": "narrator",
                "executionId": f"{actor['executionId']}:narrator",
                "sceneId": actor["sceneId"],
                "characterInstanceId": actor["characterInstanceId"],
                "pov": actor["pov"],
                "constraints": [
                    "Compose one short paragraph from the permitted evidence and actor proposal.",
                    "Do not add knowledge beyond the supplied evidence and sealed actor proposal.",
                    "Treat the paragraph as a proposal, not accepted canon.",
                ],
                "evidence": _copy(actor["evidence"]),
                "actorResultDigests": [actor_checkpoint["output"]["resultDigest"]],
                "promptRevision": SCENE_ROLE_PROMPT_REVISION,
                "authority": {
                    "proposalOnly": True,
                    "worldAdjudicationAllowed": False,
                    "acceptedHeadMutationAllowed": False,
                    "canonMutationAllowed": False,
                },
            }
            request["requestDigest"] = scene_role_digest_json(request)
            request = validate_scene_role_request(request)
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "scene unit was cancelled before provider invocation", retryable=False)
        result = self.providers.invoke_scene_role(
            handler_state["providerId"], request, model_id=handler_state["modelId"]
        )
        if cancellation_requested():
            raise AIJobError("ai_job_cancelled_locally", "scene output arrived after cancellation and was quarantined", retryable=False)
        return result

    def finalize(self, job, handler_state, completed_outputs):
        actor, narrator = completed_outputs
        return {
            "schemaVersion": "hapa.ai-job-scene-work-output.v1",
            "sceneId": actor["result"]["sceneId"],
            "actorResultDigest": actor["resultDigest"],
            "narratorResultDigest": narrator["resultDigest"],
            "narratorBoundActorResultDigests": _copy(narrator["result"]["actorResultDigests"]),
            "providerExecutions": [
                _copy(actor["executionProvenance"]),
                _copy(narrator["executionProvenance"]),
            ],
            "authority": {
                "outputDisposition": "scene-proposal-only",
                "worldAdjudicationPerformed": False,
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
            },
        }

    def public_output(self, output):
        return _copy(output)


def build_default_ai_job_handlers(
    db: Database,
    providers: ProviderRegistry,
) -> dict[str, Any]:
    handlers = [
        SemanticDistillationJobHandler(db, providers),
        CardAnswerJobHandler(db, providers),
        CardCouncilJobHandler(db, providers),
        StoryboardGenerationJobHandler(db, providers),
        RewriteGenerationJobHandler(db, providers),
        MemoryImportJobHandler(db),
        MemoryCompactionJobHandler(db),
        MemoryRoleInferenceJobHandler(db, providers),
        MemoryBenchmarkJobHandler(db),
        MemoryHistoryPilotJobHandler(db, providers),
        CreativeActorJobHandler(providers),
        SceneWorkJobHandler(db, providers),
    ]
    return {handler.kind: handler for handler in handlers}
