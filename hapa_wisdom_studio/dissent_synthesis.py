from __future__ import annotations

import copy
import hashlib
import itertools
import sqlite3
from typing import Any, Mapping

from .db import Database, json_dump, json_load
from .parallel_advocates import validate_parallel_advocate_council


SYNTHESIS_SCHEMA_VERSION = "hapa.card-council-dissent-synthesis.v1"
STORE_VERSION = "hapa-card-council-dissent-store/1.0.0"
CATEGORIES = ("scope", "goal", "evidence", "mechanism", "true-tradeoff")
CREATIVE_DIRECTOR_ROUTE = "human:creative-director"

NO_VERDICT_AUTHORITY = {
    "proposalOnly": True,
    "conflictsClassifiedNotAveraged": True,
    "preferredActionSelected": False,
    "acceptanceAuthority": False,
    "acceptedHeadMutationPerformed": False,
    "manuscriptMutationPerformed": False,
    "canonMutationPerformed": False,
    "externalMutationPerformed": False,
}

TRUTH_BOUNDARY = (
    "This deterministic synthesis compares sealed provider-model Card records. It classifies structural dissent "
    "without averaging scores or selecting a winner. Text from Card records remains provider hypothesis. An "
    "explicit guardrail risk is routed to the human Creative Director; only a bounded proposed experiment may "
    "collect more evidence, and no experiment or synthesis can accept a revision or mutate canon."
)


class DissentSynthesisError(ValueError):
    def __init__(self, code: str, message: str, *, status: int = 409):
        self.code = code
        self.status = status
        super().__init__(message)

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _copy(value: Any) -> Any:
    return copy.deepcopy(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(json_dump(value).encode("utf-8")).hexdigest()


def _exact(value: Any, fields: set[str], label: str) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != fields:
        raise DissentSynthesisError(
            "dissent_synthesis_invalid",
            f"{label} must use its closed schema",
            status=400,
        )
    return _copy(dict(value))


def _text(value: Any, label: str, maximum: int = 8_000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise DissentSynthesisError(
            "dissent_synthesis_invalid",
            f"{label} must be bounded non-empty text",
            status=400,
        )
    return value.strip()


def _seat(run: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "protocolRunId": run["protocolRunId"],
        "cardId": run["cardId"],
        "cardRevisionId": run["cardRevisionId"],
        "role": run["role"],
        "recordDigest": run["recordDigest"],
    }


def _evidence_digests(run: Mapping[str, Any]) -> dict[str, list[str]]:
    return {
        "evidence": sorted({item["quoteDigest"] for item in run["evidence"]}),
        "counterevidence": sorted({item["quoteDigest"] for item in run["counterevidence"]}),
    }


def _risk_guardrails(run: Mapping[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "guardrail": item["guardrail"],
            "rationale": item["rationale"],
        }
        for item in run["guardrailChecks"]
        if item["status"] == "risk"
    ]


def _experiment(category: str, a: Mapping[str, Any], b: Mapping[str, Any]) -> dict[str, Any]:
    cards = f"{a['cardId']} and {b['cardId']}"
    if category == "scope":
        kind, rank = "inspect-scope", 1
        question = f"Do {cards} actually address the same bounded story unit?"
        procedure = [
            "Show both action targets beside the stable hierarchy path.",
            "If the targets differ, keep both findings instead of forcing a single local verdict.",
        ]
        signal = "The stable unit IDs either coincide or establish that the findings operate at different scopes."
    elif category == "evidence":
        kind, rank = "collect-counterevidence", 1
        question = f"Which exact source span discriminates the evidence claims made by {cards}?"
        procedure = [
            "Inspect only the symmetric difference of the sealed evidence and counterevidence anchors.",
            "Collect one exact quote that would support one explanation while weakening the other.",
        ]
        signal = "A new exact anchor supports one mechanism, supports both, or leaves the disagreement unresolved."
    elif category == "goal":
        kind, rank = "success-test-trial", 2
        question = f"Which success criterion better matches the author-pinned reader goal for {cards}?"
        procedure = [
            "Keep the two success criteria separate and bind each to the same reader-profile revision.",
            "Run the cheaper criterion first; do not reinterpret one score as the other goal.",
        ]
        signal = "The author confirms one criterion, retains both as separate goals, or rejects both."
    elif category == "mechanism":
        kind, rank = "bounded-variant-blind-test", 3
        question = f"Which proposed mechanism from {cards} changes the intended reader effect with less regression?"
        procedure = [
            "Create the smallest reversible variant for each mechanism without changing protected invariants.",
            "Compare the variants through a randomized, audience-matched blind evaluation.",
        ]
        signal = "Blind results distinguish the mechanisms, expose a tie, or reveal a new regression risk."
    else:
        kind, rank = "creative-director-decision", 1
        question = f"Which protected value should govern the explicit guardrail tradeoff between {cards}?"
        procedure = [
            "Present the at-risk guardrail, expected gain, and reversible alternatives without a synthetic average.",
            "Ask the human Creative Director to choose, defer, or request one narrower experiment.",
        ]
        signal = "A human records the governing value; evidence may inform but cannot decide that value choice."
    basis = {
        "kind": kind,
        "estimatedCostRank": rank,
        "question": question,
        "procedure": procedure,
        "decisionSignal": signal,
        "proposalOnly": True,
    }
    basis["experimentId"] = f"experiment-{_digest(basis)[:16]}"
    return basis


def _disagreement(
    category: str,
    a: Mapping[str, Any],
    b: Mapping[str, Any],
    observations: list[dict[str, Any]],
    truth_status: str,
) -> dict[str, Any]:
    seat_a, seat_b = _seat(a), _seat(b)
    route = CREATIVE_DIRECTOR_ROUTE if category == "true-tradeoff" else "bounded-discriminating-experiment"
    basis = {
        "category": category,
        "seatA": seat_a,
        "seatB": seat_b,
        "observations": observations,
        "classificationRationale": {
            "scope": "The Advocates bind their actions to different targets; scope must be reconciled before comparing recommendations.",
            "goal": "The Advocates define different success criteria; those goals cannot be collapsed into one mean score.",
            "evidence": "The Advocates rely on different exact source anchors or counteranchors; the missing discriminating evidence remains visible.",
            "mechanism": "The Advocates explain or intervene in the narrative through different mechanisms; a bounded test can compare consequences.",
            "true-tradeoff": "At least one sealed Advocate explicitly marked a guardrail risk; the value choice belongs to the human Creative Director.",
        }[category],
        "resolutionRoute": route,
        "averagingForbidden": True,
        "experiment": _experiment(category, seat_a, seat_b),
        "truthStatus": truth_status,
    }
    basis["disagreementId"] = f"dissent-{_digest(basis)[:20]}"
    return basis


def _pair_disagreements(
    a: Mapping[str, Any],
    b: Mapping[str, Any],
    truth_status: str,
) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    if a["action"]["target"] != b["action"]["target"]:
        result.append(_disagreement(
            "scope", a, b,
            [{"field": "action.target", "seatA": a["action"]["target"], "seatB": b["action"]["target"]}],
            truth_status,
        ))
    goal_a = {
        "resultSuccessTest": a["successTest"],
        "cardSuccessTest": a["protocolSnapshot"]["successTest"],
    }
    goal_b = {
        "resultSuccessTest": b["successTest"],
        "cardSuccessTest": b["protocolSnapshot"]["successTest"],
    }
    if goal_a != goal_b:
        result.append(_disagreement(
            "goal", a, b,
            [{"field": "successTest", "seatA": goal_a, "seatB": goal_b}],
            truth_status,
        ))
    evidence_a, evidence_b = _evidence_digests(a), _evidence_digests(b)
    evidence_a["requestedKinds"] = _copy(a["protocolSnapshot"]["evidenceToExtract"])
    evidence_b["requestedKinds"] = _copy(b["protocolSnapshot"]["evidenceToExtract"])
    if evidence_a != evidence_b:
        result.append(_disagreement(
            "evidence", a, b,
            [{"field": "sourceAnchorDigests", "seatA": evidence_a, "seatB": evidence_b}],
            truth_status,
        ))
    mechanism_observations: list[dict[str, Any]] = []
    for field, left, right in (
        ("anchoredScore.value", a["anchoredScore"]["value"], b["anchoredScore"]["value"]),
        ("action.kind", a["action"]["kind"], b["action"]["kind"]),
        ("diagnosis", a["diagnosis"], b["diagnosis"]),
        ("oneBoundedAction", a["oneBoundedAction"], b["oneBoundedAction"]),
        ("card.claim", a["protocolSnapshot"]["claim"], b["protocolSnapshot"]["claim"]),
        ("card.evaluationProtocol", a["protocolSnapshot"]["evaluationProtocol"], b["protocolSnapshot"]["evaluationProtocol"]),
        ("card.compareAgainst", a["protocolSnapshot"]["compareAgainst"], b["protocolSnapshot"]["compareAgainst"]),
    ):
        if left != right:
            mechanism_observations.append({"field": field, "seatA": _copy(left), "seatB": _copy(right)})
    if mechanism_observations:
        result.append(_disagreement("mechanism", a, b, mechanism_observations, truth_status))
    risks_a, risks_b = _risk_guardrails(a), _risk_guardrails(b)
    if risks_a or risks_b:
        result.append(_disagreement(
            "true-tradeoff", a, b,
            [{"field": "guardrailRisks", "seatA": risks_a, "seatB": risks_b}],
            truth_status,
        ))
    return result


def synthesize_council_dissent(council: Mapping[str, Any]) -> dict[str, Any]:
    try:
        checked = validate_parallel_advocate_council(council)
    except Exception as error:
        raise DissentSynthesisError(
            "dissent_synthesis_council_invalid",
            "dissent synthesis requires one valid sealed Card Advocate council",
            status=400,
        ) from error
    if checked["state"] != "completed" or checked["seal"] is None or not checked["cardRuns"]:
        raise DissentSynthesisError(
            "dissent_synthesis_council_incomplete",
            "failed, timed-out, cancelled, or partial councils cannot produce a dissent synthesis",
            status=409,
        )
    runs = checked["cardRuns"]
    truth_status = {
        "synthetic-test": "synthetic-test-structure",
        "mixed-provider-hypotheses": "mixed-provider-hypothesis-structure",
    }.get(checked["truthStatus"], "provider-hypothesis-structure")
    disagreements = [
        disagreement
        for a, b in itertools.combinations(runs, 2)
        for disagreement in _pair_disagreements(a, b, truth_status)
    ]
    counts = {category: 0 for category in CATEGORIES}
    for item in disagreements:
        counts[item["category"]] += 1
    creative_queue = [
        {
            "disagreementId": item["disagreementId"],
            "route": CREATIVE_DIRECTOR_ROUTE,
            "reason": item["classificationRationale"],
            "requiredDecision": "choose-protected-value-or-defer",
        }
        for item in disagreements
        if item["category"] == "true-tradeoff"
    ]
    created_at = checked["completedAt"]
    synthesis = {
        "schemaVersion": SYNTHESIS_SCHEMA_VERSION,
        "storeVersion": STORE_VERSION,
        "synthesisId": f"dissent-synthesis-{checked['recordDigest'][:20]}",
        "councilId": checked["councilId"],
        "analysisRunId": checked["analysisRunId"],
        "projectId": checked["request"]["projectId"],
        "evaluationUnitId": checked["request"]["evaluationUnitId"],
        "councilRecordDigest": checked["recordDigest"],
        "councilSealDigest": checked["seal"]["sealDigest"],
        "disagreements": disagreements,
        "summary": {
            "pairCount": len(list(itertools.combinations(runs, 2))),
            "disagreementCount": len(disagreements),
            "countsByCategory": counts,
            "unresolvedCount": len(disagreements),
            "averagedVerdictProduced": False,
            "preferredActionSelected": False,
        },
        "creativeDirectorQueue": creative_queue,
        "authority": _copy(NO_VERDICT_AUTHORITY),
        "truthStatus": truth_status,
        "truthBoundary": TRUTH_BOUNDARY,
        "createdAt": created_at,
    }
    synthesis["recordDigest"] = _digest(synthesis)
    return validate_dissent_synthesis(synthesis)


def validate_dissent_synthesis(value: Mapping[str, Any]) -> dict[str, Any]:
    item = _exact(
        value,
        {
            "schemaVersion", "storeVersion", "synthesisId", "councilId", "analysisRunId",
            "projectId", "evaluationUnitId", "councilRecordDigest", "councilSealDigest",
            "disagreements", "summary", "creativeDirectorQueue", "authority", "truthStatus",
            "truthBoundary", "createdAt", "recordDigest",
        },
        "dissentSynthesis",
    )
    if item["schemaVersion"] != SYNTHESIS_SCHEMA_VERSION or item["storeVersion"] != STORE_VERSION:
        raise DissentSynthesisError("dissent_synthesis_invalid", "dissent synthesis version is unsupported", status=400)
    for key in ("synthesisId", "councilId", "analysisRunId", "evaluationUnitId"):
        _text(item[key], f"dissentSynthesis.{key}", 300)
    if item["projectId"] is not None:
        _text(item["projectId"], "dissentSynthesis.projectId", 300)
    for key in ("councilRecordDigest", "councilSealDigest", "recordDigest"):
        if not isinstance(item[key], str) or len(item[key]) != 64 or any(character not in "0123456789abcdef" for character in item[key]):
            raise DissentSynthesisError("dissent_synthesis_invalid", f"{key} must be a SHA-256 digest", status=400)
    if not isinstance(item["disagreements"], list):
        raise DissentSynthesisError("dissent_synthesis_invalid", "disagreements must be an array", status=400)
    disagreement_ids: set[str] = set()
    counts = {category: 0 for category in CATEGORIES}
    for index, raw in enumerate(item["disagreements"]):
        disagreement = _exact(
            raw,
            {
                "category", "seatA", "seatB", "observations", "classificationRationale",
                "resolutionRoute", "averagingForbidden", "experiment", "truthStatus", "disagreementId",
            },
            f"dissentSynthesis.disagreements[{index}]",
        )
        if disagreement["category"] not in CATEGORIES:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreement category is unsupported", status=400)
        if disagreement["disagreementId"] in disagreement_ids:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreement IDs must be unique", status=400)
        if disagreement["averagingForbidden"] is not True:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreements cannot be averaged", status=400)
        expected_route = CREATIVE_DIRECTOR_ROUTE if disagreement["category"] == "true-tradeoff" else "bounded-discriminating-experiment"
        if disagreement["resolutionRoute"] != expected_route:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreement resolution route is invalid", status=400)
        if disagreement["truthStatus"] != item["truthStatus"]:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreement truth status differs from its Council synthesis", status=400)
        for seat_key in ("seatA", "seatB"):
            seat = _exact(
                disagreement[seat_key],
                {"protocolRunId", "cardId", "cardRevisionId", "role", "recordDigest"},
                f"dissentSynthesis.disagreements[{index}].{seat_key}",
            )
            for key in ("protocolRunId", "cardId", "cardRevisionId", "role", "recordDigest"):
                _text(seat[key], f"dissentSynthesis.disagreements[{index}].{seat_key}.{key}", 300)
        if not isinstance(disagreement["observations"], list) or not disagreement["observations"]:
            raise DissentSynthesisError("dissent_synthesis_invalid", "disagreement observations cannot be empty", status=400)
        experiment = _exact(
            disagreement["experiment"],
            {"kind", "estimatedCostRank", "question", "procedure", "decisionSignal", "proposalOnly", "experimentId"},
            f"dissentSynthesis.disagreements[{index}].experiment",
        )
        if experiment["proposalOnly"] is not True or not 1 <= experiment["estimatedCostRank"] <= 5:
            raise DissentSynthesisError("dissent_synthesis_invalid", "experiment authority or cost rank is invalid", status=400)
        if not isinstance(experiment["procedure"], list) or not experiment["procedure"]:
            raise DissentSynthesisError("dissent_synthesis_invalid", "experiment procedure is required", status=400)
        disagreement_ids.add(disagreement["disagreementId"])
        counts[disagreement["category"]] += 1
    summary = _exact(
        item["summary"],
        {"pairCount", "disagreementCount", "countsByCategory", "unresolvedCount", "averagedVerdictProduced", "preferredActionSelected"},
        "dissentSynthesis.summary",
    )
    if (
        summary["disagreementCount"] != len(item["disagreements"])
        or summary["unresolvedCount"] != len(item["disagreements"])
        or summary["countsByCategory"] != counts
        or summary["averagedVerdictProduced"] is not False
        or summary["preferredActionSelected"] is not False
    ):
        raise DissentSynthesisError("dissent_synthesis_invalid", "dissent summary does not match classified records", status=400)
    true_tradeoff_ids = {record["disagreementId"] for record in item["disagreements"] if record["category"] == "true-tradeoff"}
    queue_ids = set()
    for raw in item["creativeDirectorQueue"]:
        queue = _exact(raw, {"disagreementId", "route", "reason", "requiredDecision"}, "creativeDirectorQueue[]")
        if queue["route"] != CREATIVE_DIRECTOR_ROUTE or queue["requiredDecision"] != "choose-protected-value-or-defer":
            raise DissentSynthesisError("dissent_synthesis_invalid", "Creative Director queue is invalid", status=400)
        queue_ids.add(queue["disagreementId"])
    if queue_ids != true_tradeoff_ids:
        raise DissentSynthesisError("dissent_synthesis_invalid", "every and only true tradeoffs must route to the Creative Director", status=400)
    if item["truthStatus"] not in {
        "provider-hypothesis-structure",
        "mixed-provider-hypothesis-structure",
        "synthetic-test-structure",
    }:
        raise DissentSynthesisError("dissent_synthesis_invalid", "dissent synthesis truth status is unsupported", status=400)
    if item["authority"] != NO_VERDICT_AUTHORITY or item["truthBoundary"] != TRUTH_BOUNDARY:
        raise DissentSynthesisError("dissent_synthesis_invalid", "dissent synthesis truth boundary is invalid", status=400)
    expected_digest = _digest({key: child for key, child in item.items() if key != "recordDigest"})
    if item["recordDigest"] != expected_digest:
        raise DissentSynthesisError("dissent_synthesis_invalid", "dissent synthesis record digest mismatch", status=400)
    return item


class DissentSynthesisStore:
    def __init__(self, db: Database):
        self.db = db
        self._init_schema()

    def _init_schema(self) -> None:
        self.db.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS council_dissent_syntheses (
              id TEXT PRIMARY KEY,
              council_id TEXT NOT NULL,
              analysis_run_id TEXT NOT NULL,
              project_id TEXT REFERENCES projects(id),
              council_record_digest TEXT NOT NULL CHECK(length(council_record_digest)=64),
              payload_json TEXT NOT NULL,
              payload_digest TEXT NOT NULL CHECK(length(payload_digest)=64),
              actor_id TEXT NOT NULL,
              created_at TEXT NOT NULL,
              UNIQUE(council_id, council_record_digest)
            );
            CREATE INDEX IF NOT EXISTS idx_council_dissent_project
              ON council_dissent_syntheses(project_id, created_at);
            CREATE TRIGGER IF NOT EXISTS council_dissent_syntheses_no_update
            BEFORE UPDATE ON council_dissent_syntheses
            BEGIN SELECT RAISE(ABORT, 'Council dissent syntheses are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS council_dissent_syntheses_no_delete
            BEFORE DELETE ON council_dissent_syntheses
            BEGIN SELECT RAISE(ABORT, 'Council dissent syntheses are append-only'); END;
            """
        )
        self.db.connection.commit()

    def append(
        self,
        council: Mapping[str, Any],
        *,
        actor_id: str = "system:dissent-synthesizer",
    ) -> dict[str, Any]:
        actor = _text(actor_id, "actorId", 240)
        synthesis = synthesize_council_dissent(council)
        existing = self.db.one(
            "SELECT payload_json FROM council_dissent_syntheses WHERE council_id=? AND council_record_digest=?",
            (synthesis["councilId"], synthesis["councilRecordDigest"]),
        )
        if existing:
            return json_load(existing["payload_json"], {})
        try:
            with self.db.transaction() as cx:
                cx.execute(
                    """INSERT INTO council_dissent_syntheses(
                       id,council_id,analysis_run_id,project_id,council_record_digest,payload_json,
                       payload_digest,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?,?)""",
                    (
                        synthesis["synthesisId"], synthesis["councilId"], synthesis["analysisRunId"],
                        synthesis["projectId"], synthesis["councilRecordDigest"], json_dump(synthesis),
                        synthesis["recordDigest"], actor, synthesis["createdAt"],
                    ),
                )
                self.db.append_event(
                    "card-council.dissent-synthesized",
                    "card-council",
                    synthesis["councilId"],
                    {
                        "synthesisId": synthesis["synthesisId"],
                        "recordDigest": synthesis["recordDigest"],
                        "countsByCategory": synthesis["summary"]["countsByCategory"],
                        "creativeDirectorQueueCount": len(synthesis["creativeDirectorQueue"]),
                    },
                    actor_id=actor,
                    connection=cx,
                )
        except sqlite3.IntegrityError as error:
            existing = self.db.one(
                "SELECT payload_json FROM council_dissent_syntheses WHERE council_id=? AND council_record_digest=?",
                (synthesis["councilId"], synthesis["councilRecordDigest"]),
            )
            if existing:
                return json_load(existing["payload_json"], {})
            raise DissentSynthesisError("dissent_synthesis_append_failed", "dissent synthesis could not be appended") from error
        return synthesis

    def get(self, synthesis_id: str) -> dict[str, Any] | None:
        row = self.db.one("SELECT payload_json FROM council_dissent_syntheses WHERE id=?", (synthesis_id,))
        return json_load(row["payload_json"], {}) if row else None

    def list(self, project_id: str) -> list[dict[str, Any]]:
        return [
            json_load(row["payload_json"], {})
            for row in self.db.all(
                "SELECT payload_json FROM council_dissent_syntheses WHERE project_id=? ORDER BY created_at DESC,id DESC",
                (project_id,),
            )
        ]

    def replay(self, synthesis_id: str) -> dict[str, Any]:
        item = self.get(synthesis_id)
        if not item:
            raise DissentSynthesisError("dissent_synthesis_missing", "dissent synthesis does not exist", status=404)
        try:
            checked = validate_dissent_synthesis(item)
            healthy = True
            observations = [{"code": "record-digest", "passed": True, "detail": "The immutable synthesis record replays."}]
        except DissentSynthesisError as error:
            checked = item
            healthy = False
            observations = [{"code": "record-digest", "passed": False, "detail": str(error)}]
        replay = {
            "schemaVersion": "hapa.card-council-dissent-replay.v1",
            "synthesisId": synthesis_id,
            "healthy": healthy,
            "recordDigest": checked.get("recordDigest"),
            "observations": observations,
            "authority": _copy(NO_VERDICT_AUTHORITY),
        }
        replay["replayDigest"] = _digest(replay)
        return replay
