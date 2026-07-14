from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Callable, Mapping, Sequence

from .ai_jobs import AIJobError
from .card_answer_service import CardAnswerService
from .cards import digest_text
from .db import Database, json_dump, utc_now
from .distillation_service import SemanticDistillationService
from .parallel_advocates import ParallelCardAdvocateCouncil
from .providers import ProviderRegistry
from .semantic_distiller import (
    build_distillation_request,
    seal_distillation_candidates_with_quarantine,
)
from .storyboard_generator import (
    CardGuidedStoryboardGenerator,
    validate_storyboard_invocation,
)
from .writer_generation import WriterGenerationStore, validate_writer_generation_command


HANDLER_VERSION = "hapa-ai-job-handlers/1.0.0"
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
    ]
    return {handler.kind: handler for handler in handlers}
