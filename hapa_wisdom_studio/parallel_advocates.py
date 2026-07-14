from __future__ import annotations

import copy
import re
import sqlite3
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from datetime import datetime
from typing import Any, Mapping, Sequence

from .agent_registry import validate_resolved_actor_document
from .card_protocol import (
    CARD_EXECUTOR_ID,
    CardProtocolError,
    CardProtocolExecutor,
    validate_card_protocol_run,
)
from .cards import CardCatalog, digest_text
from .db import Database, json_dump, utc_now
from .providers import ProviderRegistry, ProviderRuntimeError


PARALLEL_ADVOCATE_REQUEST_VERSION = "hapa.parallel-card-advocate-request.v1"
PARALLEL_ADVOCATE_COUNCIL_VERSION = "hapa.parallel-card-advocate-council.v1"
PARALLEL_ADVOCATE_SEAL_VERSION = "hapa.parallel-card-advocate-council-seal.v1"
PEER_BLINDNESS_VERSION = "hapa.card-advocate-peer-blind.v1"
MAX_CARD_ADVOCATES = 3
TERMINAL_SEAT_STATES = {"completed", "failed", "timed-out", "cancelled"}
HEX_64 = re.compile(r"^[a-f0-9]{64}$")

COUNCIL_TRUTH_BOUNDARY = (
    "Each provider-model Advocate receives one Card and no peer output. A completed council is proposal-only and "
    "requires every seat to seal; partial, failed, timed-out, or cancelled attempts produce no council Card runs. "
    "Provider-model execution is genuine reasoning participation but is not Avatar participation. Agent Registry "
    "resolution is discovery evidence only; an Avatar claim requires a separate hardened Hermes run and output seal."
)


class ParallelAdvocateCouncilConfigError(ValueError):
    pass


class ParallelAdvocateCouncilError(ProviderRuntimeError):
    def __init__(
        self,
        report: Mapping[str, Any],
        *,
        cause: ProviderRuntimeError | CardProtocolError | None = None,
    ):
        self.report = copy.deepcopy(dict(report))
        failure = report.get("councilFailure") if isinstance(report, Mapping) else None
        code = (
            cause.code
            if cause is not None
            else str(failure.get("code")) if isinstance(failure, Mapping)
            else "advocate_council_incomplete"
        )
        message = (
            str(cause)
            if cause is not None
            else "The independent Card Advocate council did not seal; inspect the bounded seat outcomes."
        )
        super().__init__(
            code,
            message,
            status=cause.status if cause is not None else 504 if report.get("state") == "timed-out" else 502,
            retryable=cause.retryable if isinstance(cause, ProviderRuntimeError) else report.get("state") in {"timed-out", "failed"},
        )

    def document(self) -> dict[str, Any]:
        return {
            "ok": False,
            "code": self.code,
            "error": str(self),
            "retryable": self.retryable,
            "advocateCouncil": copy.deepcopy(self.report),
        }


class CouncilCancelToken:
    """A cooperative local seal-cancellation token.

    ProviderRegistry transports do not expose a remote stop operation. Cancelling
    therefore rejects all late outputs and prevents a council seal; it does not
    claim that an already-dispatched provider computation was remotely stopped.
    """

    def __init__(self) -> None:
        self._event = threading.Event()
        self._lock = threading.Lock()
        self._request: dict[str, str] | None = None

    def cancel(
        self,
        *,
        actor_id: str = "human:operator",
        reason: str = "Operator cancelled the bounded Advocate council.",
    ) -> bool:
        actor = str(actor_id).strip()
        message = str(reason).strip()
        if not actor or len(actor) > 160:
            raise ValueError("cancel actor_id must be a bounded non-empty string")
        if not message or len(message) > 500:
            raise ValueError("cancel reason must be a bounded non-empty string")
        with self._lock:
            if self._request is not None:
                return False
            self._request = {"actorId": actor, "reason": message, "requestedAt": utc_now()}
            self._event.set()
            return True

    @property
    def requested(self) -> bool:
        return self._event.is_set()

    def document(self) -> dict[str, str] | None:
        with self._lock:
            return copy.deepcopy(self._request)


class _ReadOnlyWorkerDatabase:
    """The minimal Database surface CardProtocolExecutor needs in a worker.

    `Database(...)` performs schema initialization and a metadata upsert. A
    council seat must be strictly read/inference-only, so workers instead use a
    SQLite read-only URI plus `query_only` and cannot begin a write transaction.
    """

    def __init__(self, path: Any) -> None:
        self.path = path
        self.connection = sqlite3.connect(
            f"{path.as_uri()}?mode=ro",
            uri=True,
            timeout=30,
        )
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA query_only = ON")

    def close(self) -> None:
        self.connection.close()

    def one(self, query: str, params: tuple[Any, ...] = ()) -> dict[str, Any] | None:
        row = self.connection.execute(query, params).fetchone()
        return dict(row) if row else None

    def all(self, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(row) for row in self.connection.execute(query, params).fetchall()]


def _digest(value: Any) -> str:
    return digest_text(json_dump(value))


def _require_text(value: Any, path: str, *, maximum: int = 500) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ParallelAdvocateCouncilConfigError(f"{path} must be a bounded non-empty string")
    return value


def _require_datetime(value: Any, path: str, *, nullable: bool = False) -> str | None:
    if value is None and nullable:
        return None
    text = _require_text(value, path, maximum=80)
    try:
        parsed = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError as error:
        raise ParallelAdvocateCouncilConfigError(f"{path} must be an ISO date-time") from error
    if parsed.tzinfo is None:
        raise ParallelAdvocateCouncilConfigError(f"{path} must include a timezone")
    return text


def _require_digest(value: Any, path: str) -> str:
    text = _require_text(value, path, maximum=64)
    if not HEX_64.fullmatch(text):
        raise ParallelAdvocateCouncilConfigError(f"{path} must be a lowercase SHA-256 digest")
    return text


def _exact(value: Any, path: str, fields: set[str]) -> dict[str, Any]:
    if not isinstance(value, dict) or set(value) != fields:
        raise ParallelAdvocateCouncilConfigError(f"{path} must match its closed contract")
    return value


def _provider_snapshot(value: Mapping[str, Any]) -> dict[str, Any]:
    adapter = value.get("adapter") if isinstance(value.get("adapter"), Mapping) else {}
    return {
        "providerId": value.get("providerId"),
        "providerVersion": value.get("providerVersion"),
        "modelId": value.get("modelId"),
        "modelVersion": value.get("modelVersion"),
        "probeId": value.get("probeId"),
        "verifiedAt": value.get("verifiedAt"),
        "verificationExpiresAt": value.get("verificationExpiresAt"),
        "adapterId": adapter.get("id"),
        "adapterVersion": adapter.get("version"),
        "testOnly": value.get("testOnly"),
        "productionEligible": value.get("productionEligible"),
    }


def _participant(identity_resolution: Mapping[str, Any] | None) -> dict[str, Any]:
    resolution = None
    if identity_resolution is not None:
        resolution = validate_resolved_actor_document(identity_resolution)
    if resolution is None:
        disposition = "provider-model-only-no-registry-seat"
    elif resolution["resolved"]:
        disposition = "registry-eligible-not-invoked"
    else:
        disposition = "registry-unresolved-not-participating"
    return {
        "participantType": "provider-model",
        "advocateId": CARD_EXECUTOR_ID,
        "avatarParticipation": "not-invoked",
        "registryResolution": resolution,
        "identityDisposition": disposition,
        "executorProof": None,
        "truthBoundary": (
            "The provider-model executed this Card seat. Registry identity, when present, remains discovery-only; "
            "no hardened Hermes Avatar executor proof was supplied."
        ),
    }


def _failure(error: BaseException) -> dict[str, Any]:
    if isinstance(error, ProviderRuntimeError):
        return {
            "code": error.code,
            "message": str(error)[:500],
            "retryable": bool(error.retryable),
        }
    if isinstance(error, CardProtocolError):
        return {"code": error.code, "message": str(error)[:500], "retryable": False}
    return {
        "code": "advocate_execution_failed",
        "message": "The Card Advocate failed before producing a valid sealed protocol record.",
        "retryable": False,
    }


def _seal_basis(report: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "schemaVersion": PARALLEL_ADVOCATE_SEAL_VERSION,
        "councilId": report["councilId"],
        "analysisRunId": report["analysisRunId"],
        "requestDigest": report["requestDigest"],
        "providerVerificationDigest": report["request"]["providerVerificationDigest"],
        "selectionDigest": report["request"]["selectionDigest"],
        "peerBlindnessVersion": PEER_BLINDNESS_VERSION,
        "seatInputDigests": [seat["peerBlindness"]["inputDigest"] for seat in report["seats"]],
        "orderedProtocolRunIds": [record["protocolRunId"] for record in report["cardRuns"]],
        "orderedRecordDigests": [record["recordDigest"] for record in report["cardRuns"]],
        "allSeatsCompleted": True,
        "partialResultsAccepted": False,
        "avatarParticipation": "not-invoked",
    }


def validate_parallel_advocate_request(value: Mapping[str, Any]) -> dict[str, Any]:
    request = copy.deepcopy(dict(value))
    fields = {
        "schemaVersion", "councilId", "analysisRunId", "mode", "projectId", "evaluationUnitId",
        "manuscriptVersionId", "contextPacketDigest", "sourceDigest", "requesterActorId",
        "timeoutSeconds", "maxCards", "seatCount", "seats", "selectionDigest",
        "providerVerification", "providerVerificationDigest", "peerBlindnessVersion",
        "authority", "requestDigest",
    }
    item = _exact(request, "parallelAdvocateRequest", fields)
    if item["schemaVersion"] != PARALLEL_ADVOCATE_REQUEST_VERSION:
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateRequest.schemaVersion is unsupported")
    if item["mode"] != "evaluate":
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateRequest.mode must be evaluate")
    for key in ("councilId", "analysisRunId", "evaluationUnitId", "requesterActorId"):
        _require_text(item[key], f"parallelAdvocateRequest.{key}", maximum=300)
    if item["projectId"] is not None:
        _require_text(item["projectId"], "parallelAdvocateRequest.projectId", maximum=300)
    if item["manuscriptVersionId"] is not None:
        _require_text(item["manuscriptVersionId"], "parallelAdvocateRequest.manuscriptVersionId", maximum=300)
    for key in ("contextPacketDigest", "sourceDigest", "selectionDigest", "providerVerificationDigest"):
        _require_digest(item[key], f"parallelAdvocateRequest.{key}")
    if isinstance(item["timeoutSeconds"], bool) or not isinstance(item["timeoutSeconds"], (int, float)) or not 0.01 <= float(item["timeoutSeconds"]) <= 600:
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateRequest.timeoutSeconds must be between 0.01 and 600")
    if item["maxCards"] != MAX_CARD_ADVOCATES:
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateRequest.maxCards must be three")
    seats = item["seats"]
    if not isinstance(seats, list) or not 1 <= len(seats) <= MAX_CARD_ADVOCATES or item["seatCount"] != len(seats):
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateRequest must contain one to three seats")
    card_ids: list[str] = []
    roles: list[str] = []
    for index, raw in enumerate(seats, start=1):
        seat = _exact(
            raw,
            f"parallelAdvocateRequest.seats[{index - 1}]",
            {"seatId", "ordinal", "cardId", "cardRevisionId", "role", "identityResolution", "inputDigest"},
        )
        if seat["ordinal"] != index:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat ordinals must be contiguous")
        for key in ("seatId", "cardId", "cardRevisionId"):
            _require_text(seat[key], f"parallelAdvocateRequest.seats[{index - 1}].{key}", maximum=300)
        if seat["role"] not in {"primary", "companion", "sentinel"}:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat role is unsupported")
        if seat["identityResolution"] is not None:
            validate_resolved_actor_document(seat["identityResolution"])
        _require_digest(seat["inputDigest"], f"parallelAdvocateRequest.seats[{index - 1}].inputDigest")
        seat_basis = {key: child for key, child in seat.items() if key != "inputDigest"}
        if seat["inputDigest"] != _digest(seat_basis):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat input digest mismatch")
        card_ids.append(seat["cardId"])
        roles.append(seat["role"])
    if len(card_ids) != len(set(card_ids)):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate Card IDs must be unique")
    if roles[0] != "primary" or len(roles) != len(set(roles)):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate roles require one primary followed by unique optional roles")
    if item["selectionDigest"] != _digest([
        {key: seat[key] for key in ("ordinal", "cardId", "cardRevisionId", "role")}
        for seat in seats
    ]):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate selection digest mismatch")
    provider = _exact(
        item["providerVerification"],
        "parallelAdvocateRequest.providerVerification",
        {
            "providerId", "providerVersion", "modelId", "modelVersion", "probeId", "verifiedAt",
            "verificationExpiresAt", "adapterId", "adapterVersion", "testOnly", "productionEligible",
        },
    )
    for key in (
        "providerId", "providerVersion", "modelId", "modelVersion", "probeId", "verifiedAt",
        "verificationExpiresAt", "adapterId", "adapterVersion",
    ):
        _require_text(provider[key], f"parallelAdvocateRequest.providerVerification.{key}", maximum=300)
    if not isinstance(provider["testOnly"], bool) or not isinstance(provider["productionEligible"], bool):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate provider eligibility fields must be booleans")
    if item["providerVerificationDigest"] != _digest(provider):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate provider verification digest mismatch")
    if item["peerBlindnessVersion"] != PEER_BLINDNESS_VERSION:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate peer-blindness version is unsupported")
    if item["authority"] != "proposal-only-no-writes-until-atomic-council-seal":
        raise ParallelAdvocateCouncilConfigError("parallel Advocate request authority is invalid")
    expected = _digest({key: child for key, child in item.items() if key != "requestDigest"})
    if item["requestDigest"] != expected:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate request digest mismatch")
    return request


def validate_parallel_advocate_council(value: Mapping[str, Any]) -> dict[str, Any]:
    report = copy.deepcopy(dict(value))
    fields = {
        "schemaVersion", "councilId", "analysisRunId", "state", "request", "requestDigest",
        "startedAt", "completedAt", "durationMs", "seatCount", "completion", "concurrency",
        "seats", "cardRuns", "seal", "councilFailure", "cancellation", "truthStatus",
        "truthBoundary", "recordDigest",
    }
    item = _exact(report, "parallelAdvocateCouncil", fields)
    if item["schemaVersion"] != PARALLEL_ADVOCATE_COUNCIL_VERSION:
        raise ParallelAdvocateCouncilConfigError("parallelAdvocateCouncil.schemaVersion is unsupported")
    request = validate_parallel_advocate_request(item["request"])
    if item["councilId"] != request["councilId"] or item["analysisRunId"] != request["analysisRunId"]:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council identity differs from its request")
    if item["requestDigest"] != request["requestDigest"]:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council request digest mismatch")
    if item["state"] not in {"completed", "failed", "timed-out", "cancelled"}:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council state is unsupported")
    _require_datetime(item["startedAt"], "parallelAdvocateCouncil.startedAt")
    _require_datetime(item["completedAt"], "parallelAdvocateCouncil.completedAt")
    if isinstance(item["durationMs"], bool) or not isinstance(item["durationMs"], int) or item["durationMs"] < 0:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council duration is invalid")
    seats = item["seats"]
    if not isinstance(seats, list) or len(seats) != request["seatCount"] or item["seatCount"] != len(seats):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council seat count mismatch")
    status_counts = {state: 0 for state in TERMINAL_SEAT_STATES}
    seat_fields = {
        "seatId", "ordinal", "cardId", "cardRevisionId", "role", "status", "startedAt", "completedAt",
        "durationMs", "provider", "participant", "peerBlindness", "protocolRunId", "recordDigest",
        "providerProvenanceDigest", "failure",
    }
    for index, raw in enumerate(seats):
        seat = _exact(raw, f"parallelAdvocateCouncil.seats[{index}]", seat_fields)
        request_seat = request["seats"][index]
        for key in ("seatId", "ordinal", "cardId", "cardRevisionId", "role"):
            if seat[key] != request_seat[key]:
                raise ParallelAdvocateCouncilConfigError("parallel Advocate outcome seat differs from request")
        if seat["status"] not in TERMINAL_SEAT_STATES:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat is not terminal")
        status_counts[seat["status"]] += 1
        _require_datetime(seat["startedAt"], f"parallelAdvocateCouncil.seats[{index}].startedAt", nullable=True)
        _require_datetime(seat["completedAt"], f"parallelAdvocateCouncil.seats[{index}].completedAt")
        if isinstance(seat["durationMs"], bool) or not isinstance(seat["durationMs"], int) or seat["durationMs"] < 0:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat duration is invalid")
        if seat["provider"] != request["providerVerification"]:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate seat provider differs from verified request")
        participant = _exact(
            seat["participant"],
            f"parallelAdvocateCouncil.seats[{index}].participant",
            {
                "participantType", "advocateId", "avatarParticipation", "registryResolution",
                "identityDisposition", "executorProof", "truthBoundary",
            },
        )
        if (
            participant["participantType"] != "provider-model"
            or participant["advocateId"] != CARD_EXECUTOR_ID
            or participant["avatarParticipation"] != "not-invoked"
            or participant["executorProof"] is not None
        ):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate participant falsely claims Avatar execution")
        expected_participant = _participant(request_seat["identityResolution"])
        if participant != expected_participant:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate participant identity boundary mismatch")
        blindness = _exact(
            seat["peerBlindness"],
            f"parallelAdvocateCouncil.seats[{index}].peerBlindness",
            {"schemaVersion", "visibleCardIds", "peerOutputDigestsVisible", "inputDigest", "disclosure"},
        )
        if (
            blindness["schemaVersion"] != PEER_BLINDNESS_VERSION
            or blindness["visibleCardIds"] != [seat["cardId"]]
            or blindness["peerOutputDigestsVisible"] != []
            or blindness["inputDigest"] != request_seat["inputDigest"]
            or blindness["disclosure"] != "one-card-input-only-no-peer-output-before-council-seal"
        ):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate peer blindness proof is invalid")
        if seat["status"] == "completed":
            for key in ("protocolRunId", "recordDigest", "providerProvenanceDigest"):
                _require_digest(seat[key], f"parallelAdvocateCouncil.seats[{index}].{key}") if key != "protocolRunId" else _require_text(seat[key], f"parallelAdvocateCouncil.seats[{index}].{key}")
            if seat["failure"] is not None:
                raise ParallelAdvocateCouncilConfigError("completed parallel Advocate seat cannot contain failure")
        else:
            if any(seat[key] is not None for key in ("protocolRunId", "recordDigest", "providerProvenanceDigest")):
                raise ParallelAdvocateCouncilConfigError("incomplete parallel Advocate seat cannot publish a sealed record")
            failure = _exact(seat["failure"], f"parallelAdvocateCouncil.seats[{index}].failure", {"code", "message", "retryable"})
            _require_text(failure["code"], "parallel Advocate failure code", maximum=120)
            _require_text(failure["message"], "parallel Advocate failure message", maximum=500)
            if not isinstance(failure["retryable"], bool):
                raise ParallelAdvocateCouncilConfigError("parallel Advocate failure retryable must be boolean")
    completion = _exact(
        item["completion"],
        "parallelAdvocateCouncil.completion",
        {"requested", "completed", "failed", "timedOut", "cancelled", "allCompleted"},
    )
    expected_completion = {
        "requested": len(seats),
        "completed": status_counts["completed"],
        "failed": status_counts["failed"],
        "timedOut": status_counts["timed-out"],
        "cancelled": status_counts["cancelled"],
        "allCompleted": status_counts["completed"] == len(seats),
    }
    if completion != expected_completion:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate completion counts are invalid")
    concurrency = _exact(
        item["concurrency"],
        "parallelAdvocateCouncil.concurrency",
        {
            "mode", "maxParallelism", "observedMaximumConcurrentSeats",
            "allSeatsDispatchedBeforeRelease", "peerOutputsSharedPreSeal",
        },
    )
    if (
        concurrency["mode"] != "thread-pool-start-barrier"
        or concurrency["maxParallelism"] != len(seats)
        or isinstance(concurrency["observedMaximumConcurrentSeats"], bool)
        or not isinstance(concurrency["observedMaximumConcurrentSeats"], int)
        or not 1 <= concurrency["observedMaximumConcurrentSeats"] <= len(seats)
        or concurrency["allSeatsDispatchedBeforeRelease"] is not True
        or concurrency["peerOutputsSharedPreSeal"] is not False
    ):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate concurrency proof is invalid")
    if len(seats) > 1 and concurrency["observedMaximumConcurrentSeats"] != len(seats):
        raise ParallelAdvocateCouncilConfigError("parallel Advocate seats were not concurrently dispatched")
    if item["cancellation"] is not None:
        cancellation = _exact(item["cancellation"], "parallelAdvocateCouncil.cancellation", {"actorId", "reason", "requestedAt"})
        _require_text(cancellation["actorId"], "parallelAdvocateCouncil.cancellation.actorId", maximum=160)
        _require_text(cancellation["reason"], "parallelAdvocateCouncil.cancellation.reason", maximum=500)
        _require_datetime(cancellation["requestedAt"], "parallelAdvocateCouncil.cancellation.requestedAt")
    if item["state"] == "completed":
        if not completion["allCompleted"] or item["councilFailure"] is not None or item["cancellation"] is not None:
            raise ParallelAdvocateCouncilConfigError("completed parallel Advocate council has incomplete state")
        if not isinstance(item["cardRuns"], list) or len(item["cardRuns"]) != len(seats):
            raise ParallelAdvocateCouncilConfigError("completed parallel Advocate council must publish every Card run")
        records = [validate_card_protocol_run(record) for record in item["cardRuns"]]
        for seat, record in zip(seats, records):
            if (
                (record["cardId"], record["cardRevisionId"], record["role"])
                != (seat["cardId"], seat["cardRevisionId"], seat["role"])
                or record["protocolRunId"] != seat["protocolRunId"]
                or record["recordDigest"] != seat["recordDigest"]
                or _digest(record["providerProvenance"]) != seat["providerProvenanceDigest"]
            ):
                raise ParallelAdvocateCouncilConfigError("parallel Advocate Card run differs from seat seal")
        seal = _exact(
            item["seal"],
            "parallelAdvocateCouncil.seal",
            {
                "schemaVersion", "councilId", "analysisRunId", "sealed", "sealedAt", "seatCount",
                "allSeatsCompleted", "partialResultsAccepted", "peerBlindnessAttested",
                "orderedProtocolRunIds", "orderedRecordDigests", "sealDigest",
            },
        )
        if (
            seal["schemaVersion"] != PARALLEL_ADVOCATE_SEAL_VERSION
            or seal["councilId"] != item["councilId"]
            or seal["analysisRunId"] != item["analysisRunId"]
            or seal["sealed"] is not True
            or seal["seatCount"] != len(seats)
            or seal["allSeatsCompleted"] is not True
            or seal["partialResultsAccepted"] is not False
            or seal["peerBlindnessAttested"] is not True
            or seal["orderedProtocolRunIds"] != [record["protocolRunId"] for record in records]
            or seal["orderedRecordDigests"] != [record["recordDigest"] for record in records]
        ):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate council seal is invalid")
        _require_datetime(seal["sealedAt"], "parallelAdvocateCouncil.seal.sealedAt")
        expected_seal_digest = _digest(_seal_basis(item))
        if seal["sealDigest"] != expected_seal_digest:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate council seal digest mismatch")
        if item["truthStatus"] not in {"agent-hypothesis", "synthetic-test", "mixed-provider-hypotheses"}:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate completed truth status is invalid")
    else:
        if item["seal"] is not None or item["cardRuns"] != []:
            raise ParallelAdvocateCouncilConfigError("incomplete parallel Advocate council cannot publish partial Card runs or a seal")
        failure = _exact(item["councilFailure"], "parallelAdvocateCouncil.councilFailure", {"code", "message", "seatIds"})
        _require_text(failure["code"], "parallelAdvocateCouncil.councilFailure.code", maximum=120)
        _require_text(failure["message"], "parallelAdvocateCouncil.councilFailure.message", maximum=500)
        if not isinstance(failure["seatIds"], list) or any(seat_id not in {seat["seatId"] for seat in seats} for seat_id in failure["seatIds"]):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate council failure seat IDs are invalid")
        if item["truthStatus"] != "attempt-only-no-council-verdict":
            raise ParallelAdvocateCouncilConfigError("incomplete parallel Advocate council truth status is invalid")
    if item["truthBoundary"] != COUNCIL_TRUTH_BOUNDARY:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council truth boundary is invalid")
    expected_record_digest = _digest({key: child for key, child in item.items() if key != "recordDigest"})
    if item["recordDigest"] != expected_record_digest:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council record digest mismatch")
    serialized = json_dump(item)
    if "/Users/" in serialized or "file://" in serialized:
        raise ParallelAdvocateCouncilConfigError("parallel Advocate council leaks a private custody path")
    return report


class ParallelCardAdvocateCouncil:
    """Execute one to three independent Card seats against a frozen provider truth boundary.

    The shared ProviderRegistry is used concurrently only for its verified,
    read/inference-only Card path. No worker probes, selects, or mutates provider
    configuration. The coordinator snapshots verification before dispatch and
    rejects the entire council if that snapshot changes before sealing.
    """

    def __init__(
        self,
        db: Database,
        providers: ProviderRegistry,
        *,
        allow_test_provider: bool = False,
    ) -> None:
        self.db = db
        self.providers = providers
        self.allow_test_provider = allow_test_provider
        self._execution_state = threading.local()

    def _prepare_request(
        self,
        *,
        context_packet: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
        analysis_run_id: str,
        project_id: str | None,
        requester_actor_id: str,
        mode: str,
        timeout_seconds: float,
        council_id: str,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if isinstance(selections, (str, bytes)) or not isinstance(selections, Sequence):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate selections must be an array")
        if not 1 <= len(selections) <= MAX_CARD_ADVOCATES:
            raise ParallelAdvocateCouncilConfigError("parallel Advocate council requires one to three Cards")
        _require_text(analysis_run_id, "analysisRunId", maximum=300)
        _require_text(requester_actor_id, "requesterActorId", maximum=300)
        if mode != "evaluate":
            raise CardProtocolError(
                "card_protocol_mode_unsupported",
                "Card protocol execution currently supports evaluate only",
            )
        if isinstance(timeout_seconds, bool) or not isinstance(timeout_seconds, (int, float)) or not 0.01 <= float(timeout_seconds) <= 600:
            raise ParallelAdvocateCouncilConfigError("timeoutSeconds must be between 0.01 and 600")
        context = copy.deepcopy(dict(context_packet))
        executor = CardProtocolExecutor(self.db, self.providers)
        base = executor._context_base(context, project_id)
        verification = self.providers.verified_selection(allow_test=self.allow_test_provider)
        provider = _provider_snapshot(verification)
        provider_digest = _digest(provider)
        catalog = CardCatalog(self.db)
        prepared_seats: list[dict[str, Any]] = []
        card_ids: list[str] = []
        roles: list[str] = []
        for index, raw in enumerate(selections, start=1):
            if not isinstance(raw, Mapping) or set(raw) - {"cardId", "role", "registryResolution"}:
                raise ParallelAdvocateCouncilConfigError("parallel Advocate selections use a closed Card/role/identity shape")
            card_id = _require_text(raw.get("cardId"), f"selections[{index - 1}].cardId", maximum=300)
            role = _require_text(raw.get("role"), f"selections[{index - 1}].role", maximum=40)
            if role not in {"primary", "companion", "sentinel"}:
                raise ParallelAdvocateCouncilConfigError("parallel Advocate role must be primary, companion, or sentinel")
            card = catalog.get(card_id)
            if not card:
                raise ParallelAdvocateCouncilConfigError(f"Wisdom Card {card_id} does not exist")
            identity = raw.get("registryResolution")
            if identity is not None:
                identity = validate_resolved_actor_document(identity)
            seat = {
                "seatId": f"{council_id}:seat-{index}",
                "ordinal": index,
                "cardId": card_id,
                "cardRevisionId": card["revision"]["revisionId"],
                "role": role,
                "identityResolution": identity,
            }
            seat["inputDigest"] = _digest(seat)
            prepared_seats.append(seat)
            card_ids.append(card_id)
            roles.append(role)
        if len(card_ids) != len(set(card_ids)):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate Card IDs must be unique")
        if roles[0] != "primary" or len(roles) != len(set(roles)):
            raise ParallelAdvocateCouncilConfigError("parallel Advocate council requires one primary and unique optional roles")
        request = {
            "schemaVersion": PARALLEL_ADVOCATE_REQUEST_VERSION,
            "councilId": council_id,
            "analysisRunId": analysis_run_id,
            "mode": mode,
            "projectId": project_id,
            "evaluationUnitId": base["evaluationUnitId"],
            "manuscriptVersionId": base["versionId"],
            "contextPacketDigest": _digest(context),
            "sourceDigest": base["evaluationUnitDigest"],
            "requesterActorId": requester_actor_id,
            "timeoutSeconds": float(timeout_seconds),
            "maxCards": MAX_CARD_ADVOCATES,
            "seatCount": len(prepared_seats),
            "seats": prepared_seats,
            "selectionDigest": _digest([
                {key: seat[key] for key in ("ordinal", "cardId", "cardRevisionId", "role")}
                for seat in prepared_seats
            ]),
            "providerVerification": provider,
            "providerVerificationDigest": provider_digest,
            "peerBlindnessVersion": PEER_BLINDNESS_VERSION,
            "authority": "proposal-only-no-writes-until-atomic-council-seal",
        }
        request["requestDigest"] = _digest(request)
        return validate_parallel_advocate_request(request), base

    def execute(
        self,
        *,
        context_packet: Mapping[str, Any],
        selections: Sequence[Mapping[str, Any]],
        analysis_run_id: str,
        project_id: str | None = None,
        requester_actor_id: str = "human:operator",
        mode: str = "evaluate",
        timeout_seconds: float = 125.0,
        cancel_token: CouncilCancelToken | None = None,
    ) -> dict[str, Any]:
        token = cancel_token or CouncilCancelToken()
        council_id = f"advocate-council:{analysis_run_id}"
        request, base = self._prepare_request(
            context_packet=context_packet,
            selections=selections,
            analysis_run_id=analysis_run_id,
            project_id=project_id,
            requester_actor_id=requester_actor_id,
            mode=mode,
            timeout_seconds=timeout_seconds,
            council_id=council_id,
        )
        started_at = utc_now()
        started_monotonic = time.monotonic()
        lock = threading.Lock()
        barrier = threading.Barrier(request["seatCount"])
        seat_started: dict[int, float] = {}
        records: dict[int, dict[str, Any]] = {}
        causes: dict[int, BaseException] = {}
        active = 0
        observed_maximum = 0
        seats: list[dict[str, Any]] = []
        for request_seat in request["seats"]:
            seats.append({
                "seatId": request_seat["seatId"],
                "ordinal": request_seat["ordinal"],
                "cardId": request_seat["cardId"],
                "cardRevisionId": request_seat["cardRevisionId"],
                "role": request_seat["role"],
                "status": "queued",
                "startedAt": None,
                "completedAt": None,
                "durationMs": 0,
                "provider": copy.deepcopy(request["providerVerification"]),
                "participant": _participant(request_seat["identityResolution"]),
                "peerBlindness": {
                    "schemaVersion": PEER_BLINDNESS_VERSION,
                    "visibleCardIds": [request_seat["cardId"]],
                    "peerOutputDigestsVisible": [],
                    "inputDigest": request_seat["inputDigest"],
                    "disclosure": "one-card-input-only-no-peer-output-before-council-seal",
                },
                "protocolRunId": None,
                "recordDigest": None,
                "providerProvenanceDigest": None,
                "failure": None,
            })

        def mark_terminal(index: int, status: str, failure: dict[str, Any] | None = None) -> bool:
            now = time.monotonic()
            with lock:
                seat = seats[index]
                if seat["status"] in TERMINAL_SEAT_STATES:
                    return False
                seat["status"] = status
                seat["completedAt"] = utc_now()
                seat["durationMs"] = max(0, round((now - seat_started.get(index, started_monotonic)) * 1000))
                seat["failure"] = failure
                return True

        def worker(index: int, request_seat: Mapping[str, Any]) -> None:
            nonlocal active, observed_maximum
            with lock:
                seats[index]["status"] = "running"
                seats[index]["startedAt"] = utc_now()
                seat_started[index] = time.monotonic()
                active += 1
                observed_maximum = max(observed_maximum, active)
            worker_db: _ReadOnlyWorkerDatabase | None = None
            try:
                barrier.wait(timeout=max(0.05, min(float(timeout_seconds), 5.0)))
                if token.requested:
                    mark_terminal(index, "cancelled", {
                        "code": "advocate_cancelled",
                        "message": "The local council rejected this seat after cancellation; remote stop is not claimed.",
                        "retryable": False,
                    })
                    return
                worker_db = _ReadOnlyWorkerDatabase(self.db.path)
                record = CardProtocolExecutor(worker_db, self.providers).execute(
                    context_packet=context_packet,
                    project_id=project_id,
                    card_id=str(request_seat["cardId"]),
                    role=str(request_seat["role"]),
                    mode=mode,
                    requester_actor_id=requester_actor_id,
                    allow_test=self.allow_test_provider,
                    analysis_run_id=analysis_run_id,
                )
                checked = validate_card_protocol_run(record)
                if (
                    checked["cardRevisionId"] != request_seat["cardRevisionId"]
                    or checked["analysisRunId"] != analysis_run_id
                ):
                    raise CardProtocolError(
                        "advocate_input_drift",
                        "The Card or analysis binding changed while the independent Advocate was running.",
                    )
                if token.requested:
                    mark_terminal(index, "cancelled", {
                        "code": "advocate_cancelled",
                        "message": "The local council rejected this late provider output after cancellation.",
                        "retryable": False,
                    })
                    return
                with lock:
                    if seats[index]["status"] not in TERMINAL_SEAT_STATES:
                        records[index] = checked
                        seats[index]["status"] = "completed"
                        seats[index]["completedAt"] = utc_now()
                        seats[index]["durationMs"] = max(0, round((time.monotonic() - seat_started[index]) * 1000))
                        seats[index]["protocolRunId"] = checked["protocolRunId"]
                        seats[index]["recordDigest"] = checked["recordDigest"]
                        seats[index]["providerProvenanceDigest"] = _digest(checked["providerProvenance"])
            except Exception as error:  # worker errors become closed seat outcomes
                with lock:
                    causes[index] = error
                state = "timed-out" if isinstance(error, ProviderRuntimeError) and error.code == "provider_timeout" else "failed"
                mark_terminal(index, state, _failure(error))
            finally:
                if worker_db is not None:
                    worker_db.close()
                with lock:
                    active = max(0, active - 1)

        executor = ThreadPoolExecutor(
            max_workers=request["seatCount"],
            thread_name_prefix="hapa-card-advocate",
        )
        futures: dict[Future[None], int] = {
            executor.submit(worker, index, request_seat): index
            for index, request_seat in enumerate(request["seats"])
        }
        pending = set(futures)
        deadline = started_monotonic + float(timeout_seconds)
        interrupted = False
        interrupt_reason: str | None = None
        while pending:
            if token.requested:
                failure = {
                    "code": "advocate_cancelled",
                    "message": "The local council rejected this seat after cancellation; remote stop is not claimed.",
                    "retryable": False,
                }
                for future in pending:
                    mark_terminal(futures[future], "cancelled", failure)
                    future.cancel()
                interrupted = True
                interrupt_reason = "cancelled"
                break
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                failure = {
                    "code": "advocate_timeout",
                    "message": "The Card Advocate did not complete within the bounded council timeout.",
                    "retryable": True,
                }
                for future in pending:
                    mark_terminal(futures[future], "timed-out", failure)
                    future.cancel()
                interrupted = True
                interrupt_reason = "timed-out"
                break
            done, pending = wait(pending, timeout=min(0.02, remaining), return_when=FIRST_COMPLETED)
            for future in done:
                future.result()
        executor.shutdown(wait=not interrupted, cancel_futures=True)

        council_failure: dict[str, Any] | None = None
        all_completed = all(seat["status"] == "completed" for seat in seats)
        if all_completed and (token.requested or interrupt_reason == "cancelled"):
            council_failure = {
                "code": "advocate_council_cancelled",
                "message": "Cancellation arrived before atomic council sealing, so every late output was rejected.",
                "seatIds": [seat["seatId"] for seat in seats],
            }
        elif all_completed and interrupt_reason == "timed-out":
            council_failure = {
                "code": "advocate_council_timeout",
                "message": "The council deadline elapsed before atomic sealing, so all outputs were rejected.",
                "seatIds": [seat["seatId"] for seat in seats],
            }
        elif all_completed:
            try:
                current_base = CardProtocolExecutor(self.db, self.providers)._context_base(context_packet, project_id)
                if current_base != base:
                    raise CardProtocolError(
                        "advocate_council_context_drift",
                        "The accepted writing context changed before atomic council sealing.",
                    )
                current_verification = self.providers.verified_selection(allow_test=self.allow_test_provider)
                if _provider_snapshot(current_verification) != request["providerVerification"]:
                    raise ProviderRuntimeError(
                        "advocate_council_provider_drift",
                        "Provider verification changed before atomic council sealing.",
                        status=409,
                    )
                catalog = CardCatalog(self.db)
                ordered_records = [records[index] for index in range(len(seats))]
                for seat, record in zip(seats, ordered_records):
                    current_card = catalog.get(seat["cardId"])
                    if not current_card or current_card["revision"]["revisionId"] != seat["cardRevisionId"]:
                        raise CardProtocolError(
                            "advocate_council_card_drift",
                            "A selected Card revision changed before atomic council sealing.",
                        )
                    validate_card_protocol_run(record)
                invocation_ids = [record["providerProvenance"]["invocationId"] for record in ordered_records]
                session_ids = [record["providerProvenance"]["identity"]["executorSessionId"] for record in ordered_records]
                protocol_ids = [record["protocolRunId"] for record in ordered_records]
                if any(len(values) != len(set(values)) for values in (invocation_ids, session_ids, protocol_ids)):
                    raise CardProtocolError(
                        "advocate_council_independence_invalid",
                        "Independent Advocate seats must have distinct invocation, session, and protocol-run identities.",
                    )
            except (CardProtocolError, ProviderRuntimeError) as error:
                council_failure = {
                    "code": error.code,
                    "message": str(error)[:500],
                    "seatIds": [seat["seatId"] for seat in seats],
                }
        if not all_completed and council_failure is None:
            if token.requested or any(seat["status"] == "cancelled" for seat in seats):
                code = "advocate_council_cancelled"
                message = "One or more Advocate seats were cancelled; no partial council output was sealed."
            elif any(seat["status"] == "timed-out" for seat in seats):
                code = "advocate_council_timeout"
                message = "One or more Advocate seats timed out; no partial council output was sealed."
            else:
                code = "advocate_council_seat_failed"
                message = "One or more Advocate seats failed; no partial council output was sealed."
            council_failure = {
                "code": code,
                "message": message,
                "seatIds": [seat["seatId"] for seat in seats if seat["status"] != "completed"],
            }

        if council_failure is None:
            state = "completed"
            card_runs = [records[index] for index in range(len(seats))]
        elif token.requested or interrupt_reason == "cancelled" or any(seat["status"] == "cancelled" for seat in seats):
            state = "cancelled"
            card_runs = []
        elif interrupt_reason == "timed-out" or any(seat["status"] == "timed-out" for seat in seats):
            state = "timed-out"
            card_runs = []
        else:
            state = "failed"
            card_runs = []
        counts = {status: sum(seat["status"] == status for seat in seats) for status in TERMINAL_SEAT_STATES}
        completed_at = utc_now()
        report: dict[str, Any] = {
            "schemaVersion": PARALLEL_ADVOCATE_COUNCIL_VERSION,
            "councilId": council_id,
            "analysisRunId": analysis_run_id,
            "state": state,
            "request": request,
            "requestDigest": request["requestDigest"],
            "startedAt": started_at,
            "completedAt": completed_at,
            "durationMs": max(0, round((time.monotonic() - started_monotonic) * 1000)),
            "seatCount": len(seats),
            "completion": {
                "requested": len(seats),
                "completed": counts["completed"],
                "failed": counts["failed"],
                "timedOut": counts["timed-out"],
                "cancelled": counts["cancelled"],
                "allCompleted": counts["completed"] == len(seats),
            },
            "concurrency": {
                "mode": "thread-pool-start-barrier",
                "maxParallelism": len(seats),
                "observedMaximumConcurrentSeats": max(1, observed_maximum),
                "allSeatsDispatchedBeforeRelease": True,
                "peerOutputsSharedPreSeal": False,
            },
            "seats": copy.deepcopy(seats),
            "cardRuns": copy.deepcopy(card_runs),
            "seal": None,
            "councilFailure": council_failure,
            "cancellation": token.document(),
            "truthStatus": (
                next(iter({record["truthStatus"] for record in card_runs}))
                if card_runs and len({record["truthStatus"] for record in card_runs}) == 1
                else "mixed-provider-hypotheses" if card_runs else "attempt-only-no-council-verdict"
            ),
            "truthBoundary": COUNCIL_TRUTH_BOUNDARY,
        }
        if state == "completed":
            seal_basis = _seal_basis(report)
            report["seal"] = {
                "schemaVersion": PARALLEL_ADVOCATE_SEAL_VERSION,
                "councilId": council_id,
                "analysisRunId": analysis_run_id,
                "sealed": True,
                "sealedAt": completed_at,
                "seatCount": len(seats),
                "allSeatsCompleted": True,
                "partialResultsAccepted": False,
                "peerBlindnessAttested": True,
                "orderedProtocolRunIds": seal_basis["orderedProtocolRunIds"],
                "orderedRecordDigests": seal_basis["orderedRecordDigests"],
                "sealDigest": _digest(seal_basis),
            }
        report["recordDigest"] = _digest(report)
        validated = validate_parallel_advocate_council(report)
        self._execution_state.last_causes = causes
        return validated

    def execute_or_raise(self, **kwargs: Any) -> dict[str, Any]:
        report = self.execute(**kwargs)
        if report["state"] == "completed":
            return report
        causes = getattr(self._execution_state, "last_causes", {})
        if report["seatCount"] == 1 and 0 in causes and isinstance(
            causes[0], (ProviderRuntimeError, CardProtocolError)
        ):
            raise ParallelAdvocateCouncilError(report, cause=causes[0]) from causes[0]
        raise ParallelAdvocateCouncilError(report)
