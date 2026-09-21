from __future__ import annotations

import hashlib
import json
from datetime import datetime
from typing import Any, Mapping

from .db import Database, json_load, utc_now


REPORT_VERSION = "hapa.wisdom-agent-telemetry.v1"
CALIBRATION_METHOD = "absolute-confidence-vs-intervention-outcome.v1"
SLOW_THRESHOLD_MS = 5_000


class AgentTelemetryError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 400):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _digest(value: Any) -> str:
    material = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _duration_ms(started_at: Any, completed_at: Any) -> int | None:
    if not isinstance(started_at, str) or not isinstance(completed_at, str):
        return None
    try:
        start = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
        end = datetime.fromisoformat(completed_at.replace("Z", "+00:00"))
    except ValueError:
        return None
    if start.tzinfo is None or end.tzinfo is None or end < start:
        return None
    return max(0, round((end - start).total_seconds() * 1000))


def _mean(values: list[float | int]) -> float | None:
    return round(sum(float(value) for value in values) / len(values), 6) if values else None


def _current_experience_data(db: Database, project_id: str) -> list[dict[str, Any]]:
    rows = db.all(
        "SELECT id,card_id,outcome_json,ledger_version FROM card_experiences WHERE project_id=? ORDER BY created_at,id",
        (project_id,),
    )
    by_id = {row["id"]: row for row in rows}
    current_ids: set[str] = set()
    projections = db.all(
        "SELECT projection_json FROM card_experience_projections WHERE project_id=?",
        (project_id,),
    )
    for row in projections:
        projection = json_load(row["projection_json"], {})
        if isinstance(projection, dict):
            current_ids.update(
                value for value in projection.get("currentEventIds", []) if isinstance(value, str)
            )
    selected = [by_id[event_id] for event_id in current_ids if event_id in by_id]
    projected_cards = {row["card_id"] for row in selected}
    selected.extend(
        row for row in rows
        if row["card_id"] not in projected_cards and not row.get("ledger_version")
    )
    result = []
    for row in selected:
        data = json_load(row["outcome_json"], {})
        if isinstance(data, dict):
            result.append(data)
    return result


def project_agent_telemetry(
    db: Database,
    project_id: str,
    readiness: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if db.one("SELECT id FROM projects WHERE id=?", (project_id,)) is None:
        raise AgentTelemetryError(
            "agent_telemetry_project_unknown",
            "Agent telemetry project does not exist",
            status=404,
        )

    run_rows = db.all(
        """SELECT r.id AS analysis_run_id,c.id AS card_run_record_id,c.role,c.record_json
           FROM card_run_records c JOIN analysis_runs r ON r.id=c.run_id
           WHERE r.project_id=? ORDER BY r.created_at,c.sealed_at,c.id""",
        (project_id,),
    )
    executions: list[dict[str, Any]] = []
    for row in run_rows:
        record = json_load(row["record_json"], {})
        if not isinstance(record, dict):
            continue
        provider = record.get("providerProvenance")
        execution = provider.get("executionProvenance") if isinstance(provider, dict) else None
        if not isinstance(execution, dict):
            execution = {}
        duration = _duration_ms(execution.get("startedAt"), execution.get("completedAt"))
        executions.append({
            "analysisRunId": row["analysis_run_id"],
            "cardRunRecordId": row["card_run_record_id"],
            "role": row["role"],
            "providerId": record.get("providerId"),
            "modelId": record.get("modelId"),
            "durationMs": duration,
            "truthStatus": record.get("truthStatus"),
        })

    duration_values = [item["durationMs"] for item in executions if item["durationMs"] is not None]
    identities: dict[tuple[str, str], dict[str, Any]] = {}
    for item in executions:
        provider_id = item["providerId"] if isinstance(item["providerId"], str) else "unavailable"
        model_id = item["modelId"] if isinstance(item["modelId"], str) else "unavailable"
        key = (provider_id, model_id)
        bucket = identities.setdefault(key, {
            "providerId": provider_id,
            "modelId": model_id,
            "executionCount": 0,
            "durationObservedCount": 0,
            "meanDurationMs": None,
        })
        bucket["executionCount"] += 1
    for key, bucket in identities.items():
        observed = [
            item["durationMs"] for item in executions
            if (item["providerId"] or "unavailable", item["modelId"] or "unavailable") == key
            and item["durationMs"] is not None
        ]
        bucket["durationObservedCount"] = len(observed)
        bucket["meanDurationMs"] = _mean(observed)

    experience = _current_experience_data(db, project_id)
    costs = [float(item["cost"]) for item in experience if isinstance(item.get("cost"), (int, float)) and not isinstance(item.get("cost"), bool)]
    gains = [float(item["realizedGain"]) for item in experience if isinstance(item.get("realizedGain"), (int, float)) and not isinstance(item.get("realizedGain"), bool)]
    paired = [
        (float(item["cost"]), float(item["realizedGain"])) for item in experience
        if isinstance(item.get("cost"), (int, float)) and not isinstance(item.get("cost"), bool)
        and isinstance(item.get("realizedGain"), (int, float)) and not isinstance(item.get("realizedGain"), bool)
    ]
    positive_gain = sum(gain for _, gain in paired if gain > 0)
    positive_cost = sum(cost for cost, gain in paired if gain > 0)
    calibration = [
        abs(float(item["confidence"]) - (1.0 if item["interventionSucceeded"] else 0.0))
        for item in experience
        if isinstance(item.get("confidence"), (int, float)) and not isinstance(item.get("confidence"), bool)
        and isinstance(item.get("interventionSucceeded"), bool)
    ]
    regression_values = [item["regression"] for item in experience if isinstance(item.get("regression"), bool)]
    regression_count = sum(value is True for value in regression_values)

    readiness_doc = dict(readiness or {})
    operations = readiness_doc.get("operations") if isinstance(readiness_doc.get("operations"), dict) else {}
    available_operations = sum(
        item.get("available") is True for item in operations.values() if isinstance(item, dict)
    )
    runtime_state = readiness_doc.get("state") if isinstance(readiness_doc.get("state"), str) else "unavailable"
    slow_count = sum(value >= SLOW_THRESHOLD_MS for value in duration_values)
    observed_state = (
        "offline" if runtime_state in {"deterministic", "unavailable"}
        else "degraded" if runtime_state == "degraded"
        else "slow" if slow_count
        else "ready" if runtime_state == "provider-ready"
        else "unavailable"
    )

    report: dict[str, Any] = {
        "schemaVersion": REPORT_VERSION,
        "projectId": project_id,
        "generatedAt": utc_now(),
        "runtime": {
            "state": observed_state,
            "providerReadinessState": runtime_state,
            "availableOperationCount": available_operations,
            "operationCount": len(operations),
            "slowThresholdMs": SLOW_THRESHOLD_MS,
            "slowExecutionCount": slow_count,
            "message": readiness_doc.get("message") if isinstance(readiness_doc.get("message"), str) else "Runtime readiness was unavailable.",
        },
        "executions": {
            "sealedCardRunCount": len(executions),
            "identities": sorted(identities.values(), key=lambda item: (item["providerId"], item["modelId"])),
            "duration": {
                "state": "observed" if duration_values else "unavailable",
                "observedCount": len(duration_values),
                "totalCount": len(executions),
                "meanMs": _mean(duration_values),
                "maximumMs": max(duration_values) if duration_values else None,
            },
            "tokens": {
                "state": "unavailable",
                "observedCount": 0,
                "totalCount": len(executions),
                "promptTokens": None,
                "completionTokens": None,
                "totalTokens": None,
                "reason": "Sealed Card-run provenance does not persist runtime token usage; no count is inferred.",
            },
        },
        "costToGain": {
            "scope": "project",
            "unit": "experience-recorded-cost-units",
            "currency": None,
            "state": "observed" if paired else "unavailable",
            "pairedObservationCount": len(paired),
            "costObservationCount": len(costs),
            "gainObservationCount": len(gains),
            "totalRecordedCost": round(sum(costs), 6) if costs else None,
            "meanRealizedGain": _mean(gains),
            "costPerPositiveGain": round(positive_cost / positive_gain, 6) if positive_gain > 0 else None,
            "reason": None if paired else "No current project Experience event records both cost and realized gain.",
        },
        "calibration": {
            "method": CALIBRATION_METHOD,
            "state": "observed" if len(calibration) >= 8 else "insufficient-sample",
            "sampleCount": len(calibration),
            "meanAbsoluteError": _mean(calibration),
            "minimumRecommendedSampleCount": 8,
        },
        "regression": {
            "state": "observed" if regression_values else "unavailable",
            "assessedCount": len(regression_values),
            "regressionCount": regression_count,
            "rate": round(regression_count / len(regression_values), 6) if regression_values else None,
        },
        "privacy": {
            "bodyFree": True,
            "omitted": ["prompt bodies", "source prose", "provider responses", "credentials", "absolute custody paths"],
            "exposed": ["opaque run identifiers", "provider/model identifiers", "counts", "durations", "Experience aggregates", "runtime readiness"],
        },
        "owner": {
            "recordOwner": "hapa-wisdom-studio",
            "ecosystemTelemetryOwner": "hapa-telemetry-node",
            "subscription": "optional-body-free-projection",
            "runtimeDependency": False,
        },
        "authority": {
            "readOnly": True,
            "modelInvocationPerformed": False,
            "acceptedHeadMutationPerformed": False,
            "canonMutationPerformed": False,
            "externalWritePerformed": False,
            "qualityClaim": "unmeasured-without-qualified-human-evidence",
        },
    }
    report["reportDigest"] = _digest({key: value for key, value in report.items() if key not in {"generatedAt", "reportDigest"}})
    return report


__all__ = ["AgentTelemetryError", "project_agent_telemetry"]
