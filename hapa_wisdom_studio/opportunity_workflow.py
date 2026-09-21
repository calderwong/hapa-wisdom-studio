from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .cards import digest_text
from .db import Database, json_dump, json_load, new_id, utc_now


SCHEMA_VERSION = "hapa.opportunity-workflow.v1"
STATES = (
    "observed",
    "eligible",
    "queued",
    "active",
    "trial",
    "validated",
    "blocked",
    "deferred",
    "rejected",
)
WIP_STATES = {"active", "trial"}
TERMINAL_STATES = {"validated", "rejected"}
TRANSITIONS = {
    "observed": {"eligible", "blocked", "deferred", "rejected"},
    "eligible": {"queued", "observed", "blocked", "deferred", "rejected"},
    "queued": {"active", "eligible", "blocked", "deferred", "rejected"},
    "active": {"trial", "queued", "blocked", "deferred", "rejected"},
    "trial": {"validated", "active", "blocked", "deferred", "rejected"},
    "blocked": {"eligible", "deferred", "rejected"},
    "deferred": {"eligible", "rejected"},
    "validated": set(),
    "rejected": set(),
}


class OpportunityWorkflowError(RuntimeError):
    def __init__(self, code: str, message: str, *, status: int = 409, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = code
        self.status = status
        self.details = details or {}

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "error": str(self), "details": self.details}


def _record_digest(record: dict[str, Any]) -> str:
    return digest_text(json_dump(record))


def _bounded_text(value: Any, label: str, *, limit: int = 1200) -> str:
    if not isinstance(value, str):
        raise OpportunityWorkflowError(
            "opportunity_workflow_input_invalid",
            f"{label} must be text",
            status=400,
        )
    text = value.strip()
    if not text or text != value or len(text) > limit:
        raise OpportunityWorkflowError(
            "opportunity_workflow_input_invalid",
            f"{label} must be non-empty trimmed text no longer than {limit} characters",
            status=400,
        )
    return text


def _dependency_blocked(value: str) -> bool:
    lowered = value.lower()
    return any(token in lowered for token in ("blocked", "unmet", "failed", "missing"))


@dataclass(frozen=True)
class _Projected:
    row: dict[str, Any]
    item: dict[str, Any]


class OpportunityWorkflowStore:
    def __init__(self, db: Database):
        self.db = db

    def _ticket_rows(self, project_id: str) -> list[dict[str, Any]]:
        return self.db.all(
            """SELECT t.*, r.context_packet_json
               FROM opportunity_tickets t
               LEFT JOIN analysis_runs r ON r.id=t.run_id
               WHERE t.project_id=?
               ORDER BY t.created_at,t.id""",
            (project_id,),
        )

    def _events(self, project_id: str, ticket_id: str | None = None) -> list[dict[str, Any]]:
        if ticket_id is None:
            return self.db.all(
                """SELECT * FROM opportunity_ticket_events
                   WHERE project_id=? ORDER BY ticket_id,sequence""",
                (project_id,),
            )
        return self.db.all(
            """SELECT * FROM opportunity_ticket_events
               WHERE project_id=? AND ticket_id=? ORDER BY sequence""",
            (project_id, ticket_id),
        )

    @staticmethod
    def _unit(row: dict[str, Any]) -> tuple[str, str]:
        context = json_load(row.get("context_packet_json"), {}) or {}
        unit_id = str(context.get("evaluationUnitId") or row.get("run_id") or row["id"])
        return unit_id, f"{row['scope']}:{unit_id}"

    def _project(self, row: dict[str, Any], events: list[dict[str, Any]]) -> _Projected:
        unit_id, unit_key = self._unit(row)
        state = row["status"] if row["status"] in STATES else "observed"
        author_priority = float(row["priority"])
        tail_digest = None
        history = []
        healthy = True
        failures: list[str] = []
        for event in events:
            record = {
                "schemaVersion": SCHEMA_VERSION,
                "eventId": event["id"],
                "ticketId": event["ticket_id"],
                "projectId": event["project_id"],
                "sequence": event["sequence"],
                "eventType": event["event_type"],
                "fromState": event["from_state"],
                "toState": event["to_state"],
                "reason": event["reason"],
                "actorId": event["actor_id"],
                "authorPriority": event["author_priority"],
                "dependencyStatus": event["dependency_status"],
                "unitKey": event["unit_key"],
                "previousRecordDigest": event["previous_record_digest"],
                "createdAt": event["created_at"],
            }
            expected = _record_digest(record)
            if event["sequence"] != len(history) + 1:
                healthy = False
                failures.append(f"sequence:{event['id']}")
            if event["from_state"] != state:
                healthy = False
                failures.append(f"from-state:{event['id']}")
            if event["previous_record_digest"] != tail_digest:
                healthy = False
                failures.append(f"previous-digest:{event['id']}")
            if event["unit_key"] != unit_key:
                healthy = False
                failures.append(f"unit-key:{event['id']}")
            if event["record_digest"] != expected:
                healthy = False
                failures.append(f"record-digest:{event['id']}")
            state = event["to_state"]
            author_priority = float(event["author_priority"])
            tail_digest = event["record_digest"]
            history.append({**record, "recordDigest": event["record_digest"]})
        evidence = json_load(row["evidence_json"], [])
        dependency = row["dependency_status"]
        item = {
            "ticketId": row["id"],
            "projectId": row["project_id"],
            "cardId": row["card_id"],
            "runId": row["run_id"],
            "scope": row["scope"],
            "unitId": unit_id,
            "unitKey": unit_key,
            "title": row["title"],
            "evidence": evidence,
            "systemPriority": float(row["priority"]),
            "authorPriority": author_priority,
            "dependencyStatus": dependency,
            "dependencyBlocked": _dependency_blocked(dependency),
            "status": state,
            "expectedGain": row["expected_gain"],
            "regressionRisk": row["regression_risk"],
            "createdAt": row["created_at"],
            "updatedAt": history[-1]["createdAt"] if history else row["updated_at"],
            "tailEventDigest": tail_digest,
            "eventCount": len(history),
            "history": history,
            "replay": {"healthy": healthy, "failures": failures},
        }
        projection_basis = {key: value for key, value in item.items() if key not in {"history", "replay"}}
        item["projectionDigest"] = _record_digest(projection_basis)
        return _Projected(row=row, item=item)

    def _all(self, project_id: str) -> list[_Projected]:
        rows = self._ticket_rows(project_id)
        grouped: dict[str, list[dict[str, Any]]] = {}
        for event in self._events(project_id):
            grouped.setdefault(event["ticket_id"], []).append(event)
        return [self._project(row, grouped.get(row["id"], [])) for row in rows]

    @staticmethod
    def _next_action(items: list[dict[str, Any]]) -> dict[str, Any] | None:
        candidates = [
            item for item in items
            if item["status"] in {"eligible", "queued"} and not item["dependencyBlocked"]
        ]
        if not candidates:
            observed = [item for item in items if item["status"] == "observed"]
            if not observed:
                return None
            item = sorted(observed, key=lambda value: (-value["authorPriority"], value["createdAt"], value["ticketId"]))[0]
            return {
                "ticketId": item["ticketId"],
                "action": "review-eligibility",
                "reason": "Highest author-priority observed item requires an explicit eligibility decision.",
                "selectionBasis": ["state:observed", "authorPriority:descending", "createdAt:ascending"],
            }
        item = sorted(
            candidates,
            key=lambda value: (
                0 if value["status"] == "queued" else 1,
                -value["authorPriority"],
                value["createdAt"],
                value["ticketId"],
            ),
        )[0]
        return {
            "ticketId": item["ticketId"],
            "action": "start" if item["status"] == "queued" else "queue",
            "reason": "Dependencies are not blocked; queue state, author priority, and age select this item deterministically.",
            "selectionBasis": ["dependency:not-blocked", "queued:before-eligible", "authorPriority:descending", "createdAt:ascending"],
        }

    def projection(self, project_id: str) -> dict[str, Any]:
        projected = self._all(project_id)
        items = [value.item for value in projected]
        lanes = {state: [item["ticketId"] for item in items if item["status"] == state] for state in STATES}
        active_by_unit: dict[str, list[str]] = {}
        for item in items:
            if item["status"] in WIP_STATES:
                active_by_unit.setdefault(item["unitKey"], []).append(item["ticketId"])
        wip_violations = {key: values for key, values in active_by_unit.items() if len(values) > 1}
        healthy = not wip_violations and all(item["replay"]["healthy"] for item in items)
        document = {
            "schemaVersion": SCHEMA_VERSION,
            "projectId": project_id,
            "states": list(STATES),
            "items": items,
            "lanes": lanes,
            "nextAction": self._next_action(items),
            "wip": {
                "limitPerUnit": 1,
                "activeUnitCount": len(active_by_unit),
                "violations": wip_violations,
            },
            "recovery": {
                "healthy": healthy,
                "ticketCount": len(items),
                "eventCount": sum(item["eventCount"] for item in items),
                "mutationPerformed": False,
            },
            "truthBoundary": "This projection orders append-only opportunity decisions. It does not apply prose, move the accepted manuscript head, mutate canon, certify quality, or claim genuine human review.",
        }
        document["projectionDigest"] = _record_digest({key: value for key, value in document.items() if key != "projectionDigest"})
        return document

    def get(self, project_id: str, ticket_id: str) -> dict[str, Any] | None:
        return next((item for item in self.projection(project_id)["items"] if item["ticketId"] == ticket_id), None)

    def transition(self, project_id: str, ticket_id: str, request: dict[str, Any], *, actor_id: str) -> dict[str, Any]:
        allowed = {"toState", "reason", "authorPriority", "expectedTailEventDigest"}
        unknown = sorted(set(request) - allowed)
        missing = sorted({"toState", "reason", "expectedTailEventDigest"} - set(request))
        if unknown or missing:
            raise OpportunityWorkflowError(
                "opportunity_workflow_input_invalid",
                "transition request has unsupported or missing fields",
                status=400,
                details={"unsupportedFields": unknown, "missingFields": missing},
            )
        to_state = request["toState"]
        if to_state not in STATES:
            raise OpportunityWorkflowError("opportunity_workflow_state_invalid", "unknown opportunity state", status=400)
        reason = _bounded_text(request["reason"], "reason")
        actor = _bounded_text(actor_id, "actorId", limit=200)
        priority_raw = request.get("authorPriority")
        if priority_raw is not None and (isinstance(priority_raw, bool) or not isinstance(priority_raw, (int, float)) or not 0 <= float(priority_raw) <= 100):
            raise OpportunityWorkflowError("opportunity_workflow_priority_invalid", "authorPriority must be a number from 0 through 100", status=400)

        with self.db.transaction() as cx:
            row = cx.execute(
                """SELECT t.*,r.context_packet_json FROM opportunity_tickets t
                   LEFT JOIN analysis_runs r ON r.id=t.run_id
                   WHERE t.project_id=? AND t.id=?""",
                (project_id, ticket_id),
            ).fetchone()
            if row is None:
                raise OpportunityWorkflowError("opportunity_workflow_ticket_unknown", "opportunity ticket does not belong to this project", status=404)
            row_dict = dict(row)
            events = [dict(value) for value in cx.execute(
                "SELECT * FROM opportunity_ticket_events WHERE project_id=? AND ticket_id=? ORDER BY sequence",
                (project_id, ticket_id),
            ).fetchall()]
            current = self._project(row_dict, events).item
            if not current["replay"]["healthy"]:
                raise OpportunityWorkflowError(
                    "opportunity_workflow_integrity_failed",
                    "opportunity history failed replay and cannot accept another event",
                    details={"failures": current["replay"]["failures"]},
                )
            if request["expectedTailEventDigest"] != current["tailEventDigest"]:
                raise OpportunityWorkflowError(
                    "opportunity_workflow_stale",
                    "opportunity history changed; refresh before appending a decision",
                    details={"currentTailEventDigest": current["tailEventDigest"]},
                )
            same_state = to_state == current["status"]
            next_priority = float(priority_raw) if priority_raw is not None else current["authorPriority"]
            if same_state and next_priority == current["authorPriority"]:
                raise OpportunityWorkflowError("opportunity_workflow_no_change", "transition must change state or author priority", status=400)
            if not same_state and to_state not in TRANSITIONS[current["status"]]:
                raise OpportunityWorkflowError(
                    "opportunity_workflow_transition_invalid",
                    f"cannot move {current['status']} to {to_state}",
                    status=400,
                )
            if to_state in {"eligible", "queued", "active", "trial", "validated"} and current["dependencyBlocked"]:
                raise OpportunityWorkflowError("opportunity_workflow_dependency_blocked", "blocked dependencies prevent this transition")
            projection = self.projection(project_id)
            if to_state == "active":
                next_action = projection["nextAction"]
                if next_action is None or next_action["ticketId"] != ticket_id:
                    raise OpportunityWorkflowError(
                        "opportunity_workflow_not_next",
                        "another dependency-ready, higher author-priority item is next",
                        details={"nextAction": next_action},
                    )
            if to_state in WIP_STATES:
                conflict = next((
                    item for item in projection["items"]
                    if item["ticketId"] != ticket_id and item["unitKey"] == current["unitKey"] and item["status"] in WIP_STATES
                ), None)
                if conflict:
                    raise OpportunityWorkflowError(
                        "opportunity_workflow_wip_limit",
                        "one active or trial transaction already owns this narrative unit",
                        details={"conflictingTicketId": conflict["ticketId"], "unitKey": current["unitKey"]},
                    )
            sequence = len(events) + 1
            event_id = new_id("opportunity-event")
            created_at = utc_now()
            record = {
                "schemaVersion": SCHEMA_VERSION,
                "eventId": event_id,
                "ticketId": ticket_id,
                "projectId": project_id,
                "sequence": sequence,
                "eventType": "reprioritized" if same_state else "transitioned",
                "fromState": current["status"],
                "toState": to_state,
                "reason": reason,
                "actorId": actor,
                "authorPriority": next_priority,
                "dependencyStatus": current["dependencyStatus"],
                "unitKey": current["unitKey"],
                "previousRecordDigest": current["tailEventDigest"],
                "createdAt": created_at,
            }
            record_digest = _record_digest(record)
            cx.execute(
                """INSERT INTO opportunity_ticket_events(
                   id,ticket_id,project_id,sequence,event_type,from_state,to_state,reason,
                   actor_id,author_priority,dependency_status,unit_key,previous_record_digest,
                   record_digest,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    event_id, ticket_id, project_id, sequence, record["eventType"],
                    current["status"], to_state, reason, actor, next_priority,
                    current["dependencyStatus"], current["unitKey"], current["tailEventDigest"],
                    record_digest, created_at,
                ),
            )
            self.db.append_event(
                "opportunity-workflow.appended",
                "opportunity-ticket",
                ticket_id,
                {**record, "recordDigest": record_digest},
                actor_id=actor,
                correlation_id=ticket_id,
                connection=cx,
            )
        return self.get(project_id, ticket_id) or {}

    def recover(self, project_id: str) -> dict[str, Any]:
        projection = self.projection(project_id)
        return {
            "schemaVersion": SCHEMA_VERSION,
            "projectId": project_id,
            "healthy": projection["recovery"]["healthy"],
            "ticketCount": projection["recovery"]["ticketCount"],
            "eventCount": projection["recovery"]["eventCount"],
            "wipViolations": projection["wip"]["violations"],
            "ticketFailures": [
                {"ticketId": item["ticketId"], "failures": item["replay"]["failures"]}
                for item in projection["items"] if not item["replay"]["healthy"]
            ],
            "mutationPerformed": False,
            "projectionDigest": projection["projectionDigest"],
        }
