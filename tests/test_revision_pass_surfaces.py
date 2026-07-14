from __future__ import annotations

import copy
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from datetime import datetime, timedelta, timezone
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.revision_passes import EXCEPTION_SCHEMA_VERSION
from hapa_wisdom_studio.server import WisdomHTTPServer


SOURCE = """# The Harbor

Mara reaches the sealed gate before dawn. The captain recognizes her obsolete token.

Mara runs toward the old wall, making Ivo visible to the watch.
"""


class RevisionPassSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "revision-pass-surfaces.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="revision-pass-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Revision pass surface fixture"},
        )
        self.ingest = self.request(
            f"/v1/projects/{self.project['id']}/ingest",
            "POST",
            {"content": SOURCE, "sourceName": "harbor.md"},
        )
        self.original_head = self.head_snapshot()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer revision-pass-token"
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=6) as response:
            return json.loads(response.read())

    def error(
        self,
        path: str,
        method: str = "GET",
        body: dict | None = None,
        *,
        authenticated: bool = True,
    ) -> tuple[int, dict]:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                path,
                method,
                body,
                authenticated=authenticated,
            )
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *command: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def head_snapshot(self) -> dict:
        with sqlite3.connect(self.db_path, timeout=5) as connection:
            connection.row_factory = sqlite3.Row
            row = connection.execute(
                """SELECT p.current_manuscript_version_id AS version_id,
                          m.content,m.content_digest,m.branch_name,m.accepted,
                          (SELECT COUNT(*) FROM manuscript_versions mv
                           WHERE mv.project_id=p.id) AS version_count
                   FROM projects p JOIN manuscript_versions m
                     ON m.id=p.current_manuscript_version_id
                   WHERE p.id=?""",
                (self.project["id"],),
            ).fetchone()
        self.assertIsNotNone(row)
        return dict(row)

    def target(self, pass_id: str, target_type: str) -> dict:
        catalog = self.request(
            f"/v1/projects/{self.project['id']}/revision-passes/targets?passId={pass_id}"
        )
        return next(item for item in catalog["items"] if item["targetType"] == target_type)

    @staticmethod
    def bound_target(item: dict) -> dict:
        return {
            key: item[key]
            for key in ("targetType", "targetId", "targetDigest")
        }

    def evaluation_payload(
        self,
        projection: dict,
        suggestions: list[dict],
        *,
        evaluation_id: str,
        transaction_id: str,
    ) -> dict:
        return {
            "evaluationId": evaluation_id,
            "transactionId": transaction_id,
            "expectedTransitionId": projection["currentTransition"]["transitionId"],
            "expectedDecisionDigest": projection["decisionTailDigest"],
            "boundedAction": "Evaluate bounded revision proposals without applying prose.",
            "allowedOperations": sorted({item["operation"] for item in suggestions}),
            "protectedInvariants": [
                "Mara protects Ivo",
                "The accepted manuscript head and prose stay immutable",
            ],
            "rollbackReference": self.ingest["manuscriptVersionId"],
            "owner": "human:surface-test",
            "suggestions": suggestions,
        }

    @staticmethod
    def suggestion(
        action_id: str,
        target: dict,
        operation: str,
        summary: str,
        exception: dict | None = None,
    ) -> dict:
        return {
            "actionId": action_id,
            "target": RevisionPassSurfaceTests.bound_target(target),
            "operation": operation,
            "summary": summary,
            "exception": exception,
        }

    def test_authenticated_api_lifecycle_is_proposal_only_and_replayable(self) -> None:
        path = f"/v1/projects/{self.project['id']}/revision-passes"
        code, _ = self.error(path, authenticated=False)
        self.assertEqual(401, code)

        status = self.request(path)
        self.assertFalse(status["configured"])
        self.assertEqual(self.original_head["version_id"], status["acceptedHead"]["versionId"])
        self.assertFalse(status["authority"]["acceptedHeadMutationPerformed"])

        started = self.request(path + "/start", "POST", {"actorId": "human:api-test"})
        projection = started["projection"]
        self.assertEqual("macro-architecture", projection["currentPassId"])

        book = self.target("macro-architecture", "Book")
        sentence = self.target("line-proof", "Sentence")
        scene = self.target("scene-design", "Scene")
        now = datetime.now(timezone.utc)
        exception = {
            "schemaVersion": EXCEPTION_SCHEMA_VERSION,
            "exceptionId": "api-bounded-scene-experiment",
            "experimentId": "api-scene-pressure-hypothesis",
            "hypothesis": "One scene proposal can expose whether the macro premise is testable.",
            "boundedTarget": self.bound_target(scene),
            "operation": "scene-proposal",
            "expiresAt": (now + timedelta(hours=1)).isoformat().replace("+00:00", "Z"),
            "stopRule": "Stop after one proposal or any protected-invariant regression.",
            "authorizedBy": {"actorId": "calder-wong", "actorType": "human"},
            "authorizedAt": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
        }
        payload = self.evaluation_payload(
            projection,
            [
                self.suggestion(
                    "api-book-architecture",
                    book,
                    "propose",
                    "Clarify the story-wide cost of protective concealment.",
                ),
                self.suggestion(
                    "api-line-shape",
                    sentence,
                    "modular-patch",
                    "Tighten this sentence only after structural work is settled.",
                ),
                self.suggestion(
                    "api-scene-experiment",
                    scene,
                    "scene-proposal",
                    "Test gate-scene pressure in one explicitly bounded proposal.",
                    exception,
                ),
            ],
            evaluation_id="api-current-finer-experiment",
            transaction_id="api-current-finer-experiment-transaction",
        )
        evaluated = self.request(path + "/evaluations", "POST", payload)
        self.assertEqual(
            ["eligible-proposal", "deferred", "exception-proposal"],
            [item["status"] for item in evaluated["decisions"]],
        )
        self.assertEqual("line-proof", evaluated["decisions"][1]["scheduledPassId"])
        self.assertEqual(
            "api-bounded-scene-experiment",
            evaluated["decisions"][2]["exceptionId"],
        )
        self.assertFalse(evaluated["authority"]["manuscriptMutationPerformed"])

        code, error = self.error(
            path + "/transition",
            "POST",
            {
                "toPassId": "scene-design",
                "expectedTransitionId": projection["currentTransition"]["transitionId"],
                "reason": "This intentionally tries to skip the sequence pass.",
            },
        )
        self.assertEqual(409, code)
        self.assertEqual("revision_pass_transition_skip", error["code"])

        moved = self.request(
            path + "/transition",
            "POST",
            {
                "actorId": "human:api-test",
                "toPassId": "story-sequence",
                "expectedTransitionId": projection["currentTransition"]["transitionId"],
                "reason": "Macro proposals are recorded; inspect story sequence next.",
            },
        )
        self.assertEqual("story-sequence", moved["projection"]["currentPassId"])

        history = self.request(path + "/history?decisions=true")
        self.assertEqual(
            {"tracks": 1, "transitions": 2, "evaluations": 1, "decisions": 3},
            history["counts"],
        )
        self.assertEqual(3, len(history["tracks"][0]["evaluations"][0]["decisions"]))
        replay = self.request(
            path + "/evaluations/api-current-finer-experiment/replay",
            "POST",
            {},
        )
        self.assertTrue(replay["ok"])
        self.assertEqual(evaluated["resultDigest"], replay["resultDigest"])
        recovery = self.request(path + "/recover", "POST", {})
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["replayedEvaluationCount"])
        self.assertFalse(recovery["writePerformed"])
        self.assertEqual(self.original_head, self.head_snapshot())

    def test_cli_has_status_start_evaluate_transition_history_replay_recover_parity(self) -> None:
        project_id = self.project["id"]
        initial = self.invoke_cli("revision-pass", "status", project_id)
        self.assertFalse(initial["configured"])

        started = self.invoke_cli("revision-pass", "start", project_id)
        projection = started["projection"]
        self.assertTrue(started["configured"])
        book = next(
            item for item in started["eligibleTargets"] if item["targetType"] == "Book"
        )
        sentence = self.target("line-proof", "Sentence")
        payload = self.evaluation_payload(
            projection,
            [
                self.suggestion(
                    "cli-book-architecture",
                    book,
                    "propose",
                    "Clarify the story-wide cost before changing any prose.",
                ),
                self.suggestion(
                    "cli-line-shape",
                    sentence,
                    "modular-patch",
                    "Hold this sentence-level option for line proof.",
                ),
            ],
            evaluation_id="cli-current-and-finer",
            transaction_id="cli-current-and-finer-transaction",
        )
        evaluated = self.invoke_cli(
            "revision-pass",
            "evaluate",
            project_id,
            json.dumps(payload),
        )
        self.assertEqual(
            ["eligible-proposal", "deferred"],
            [item["status"] for item in evaluated["decisions"]],
        )

        moved = self.invoke_cli(
            "revision-pass",
            "transition",
            project_id,
            "story-sequence",
            "--expected-transition",
            projection["currentTransition"]["transitionId"],
            "--reason",
            "Macro proposals are sealed; move exactly one pass.",
        )
        self.assertEqual("story-sequence", moved["projection"]["currentPassId"])

        status = self.invoke_cli("revision-pass", "status", project_id)
        api_status = self.request(f"/v1/projects/{project_id}/revision-passes")
        self.assertEqual(api_status["acceptedHead"], status["acceptedHead"])
        self.assertEqual(api_status["projection"], status["projection"])

        history = self.invoke_cli("revision-pass", "history", project_id)
        self.assertEqual(1, history["counts"]["evaluations"])
        self.assertEqual(2, history["counts"]["decisions"])
        replay = self.invoke_cli(
            "revision-pass",
            "replay",
            project_id,
            "cli-current-and-finer",
        )
        self.assertTrue(replay["ok"])
        self.assertEqual(evaluated["resultDigest"], replay["resultDigest"])
        recovery = self.invoke_cli("revision-pass", "recover", project_id)
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["replayedEvaluationCount"])
        self.assertEqual(self.original_head, self.head_snapshot())

    def test_closed_fields_stale_target_and_concurrent_append_fail_closed(self) -> None:
        path = f"/v1/projects/{self.project['id']}/revision-passes"
        code, error = self.error(
            path + "/start",
            "POST",
            {"claimAcceptanceAuthority": True},
        )
        self.assertEqual(400, code)
        self.assertEqual("revision_pass_service_input_invalid", error["code"])

        started = self.request(path + "/start", "POST", {})
        projection = started["projection"]
        book = self.target("macro-architecture", "Book")
        suggestion = self.suggestion(
            "closed-contract-book-proposal",
            book,
            "propose",
            "Record one bounded structure proposal.",
        )
        closed = self.evaluation_payload(
            projection,
            [suggestion],
            evaluation_id="closed-evaluation",
            transaction_id="closed-evaluation-transaction",
        )
        closed["applyNow"] = True
        code, error = self.error(path + "/evaluations", "POST", closed)
        self.assertEqual(400, code)
        self.assertEqual("revision_pass_service_input_invalid", error["code"])

        stale = self.evaluation_payload(
            projection,
            [copy.deepcopy(suggestion)],
            evaluation_id="stale-target-evaluation",
            transaction_id="stale-target-transaction",
        )
        stale["suggestions"][0]["target"]["targetDigest"] = "0" * 64
        code, error = self.error(path + "/evaluations", "POST", stale)
        self.assertEqual(409, code)
        self.assertEqual("revision_pass_target_stale", error["code"])
        self.assertEqual(0, self.request(path + "/history")["counts"]["evaluations"])

        barrier = threading.Barrier(2)
        outcomes: list[tuple[int, dict]] = []
        lock = threading.Lock()

        def append(index: int) -> None:
            proposal = self.suggestion(
                f"concurrent-book-{index}",
                book,
                "propose",
                f"Bounded concurrent structure proposal {index}.",
            )
            body = self.evaluation_payload(
                projection,
                [proposal],
                evaluation_id=f"concurrent-evaluation-{index}",
                transaction_id=f"concurrent-transaction-{index}",
            )
            barrier.wait(timeout=3)
            try:
                result = self.request(path + "/evaluations", "POST", body)
                outcome = (200, result)
            except urllib.error.HTTPError as caught:
                outcome = (caught.code, json.loads(caught.read()))
            with lock:
                outcomes.append(outcome)

        workers = [threading.Thread(target=append, args=(index,)) for index in (1, 2)]
        for worker in workers:
            worker.start()
        for worker in workers:
            worker.join(timeout=8)
            self.assertFalse(worker.is_alive())

        self.assertEqual([200, 409], sorted(code for code, _ in outcomes))
        rejected = next(item for code, item in outcomes if code == 409)
        self.assertEqual("revision_pass_decision_tail_stale", rejected["code"])
        history = self.request(path + "/history")
        self.assertEqual(1, history["counts"]["evaluations"])
        self.assertEqual(1, history["counts"]["decisions"])
        self.assertEqual(self.original_head, self.head_snapshot())


if __name__ == "__main__":
    unittest.main()
