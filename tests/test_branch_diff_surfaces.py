from __future__ import annotations

import concurrent.futures
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from hapa_wisdom_studio.db import Database, utc_now
from hapa_wisdom_studio.server import REVISION_HUMAN_ACTOR, WisdomHTTPServer


BASE = "# Chapter One\n\nMara waits at the sealed gate. Ivo watches from the wall.\n"
TARGET = "# Chapter One\n\nMara waits at the sealed gate until dawn. Ivo watches from the wall.\n"
ALTERNATE = "# Chapter One\n\nMara waits at the sealed gate until dusk. Ivo watches from the wall.\n"


class BranchDiffSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "branch-diff-surfaces.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="branch-diff-surface-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Branch surface project"},
        )
        self.ingest = self.request(
            f"/v1/projects/{self.project['id']}/ingest",
            "POST",
            {"content": BASE, "sourceName": "base.md"},
        )
        self.other = self.request(
            "/v1/projects",
            "POST",
            {"name": "Other branch surface project"},
        )
        self.other_ingest = self.request(
            f"/v1/projects/{self.other['id']}/ingest",
            "POST",
            {"content": "Other project private prose.", "sourceName": "other.md"},
        )
        with Database(self.db_path) as db:
            now = utc_now()
            db.connection.execute(
                """INSERT INTO story_objects(
                   id,project_id,object_type,stable_key,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                ("surface-scene", self.project["id"], "scene", "surface-scene", now, now),
            )
            db.connection.execute(
                """INSERT INTO story_objects(
                   id,project_id,object_type,stable_key,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                ("other-scene", self.other["id"], "scene", "other-scene", now, now),
            )
            db.connection.commit()
        self.base_reference = self.snapshot(
            self.project["id"],
            BASE,
            "aref-surface-branch-base",
        )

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
            headers["Authorization"] = "Bearer branch-diff-surface-token"
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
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
            self.request(path, method, body, authenticated=authenticated)
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *command: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    def snapshot(self, project_id: str, content: str, reference_id: str) -> dict:
        return self.request(
            f"/v1/projects/{project_id}/content-artifacts/snapshots",
            "POST",
            {
                "contentText": content,
                "referenceId": reference_id,
                "attributes": {"label": reference_id},
            },
        )["reference"]

    def staged_diff(
        self,
        base_content: str,
        base_reference: dict,
        target_content: str,
        target_reference_id: str,
        diff_reference_id: str,
    ) -> tuple[dict, dict]:
        target = self.snapshot(
            self.project["id"],
            target_content,
            target_reference_id,
        )
        content = canonical_unified_diff(
            base_content,
            target_content,
            base_reference["artifact"]["digest"],
            target["artifact"]["digest"],
        )
        diff = self.request(
            f"/v1/projects/{self.project['id']}/content-artifacts/diffs",
            "POST",
            {
                "contentText": content,
                "referenceId": diff_reference_id,
                "attributes": {
                    "baseArtifactDigest": base_reference["artifact"]["digest"],
                    "targetArtifactDigest": target["artifact"]["digest"],
                    "changeSummary": "A bounded surface-test rewrite.",
                },
            },
        )["reference"]
        return target, diff

    @staticmethod
    def scope(content: str) -> list[dict]:
        return [{
            "scopeId": "surface-scope",
            "baseStartOffset": 0,
            "baseEndOffset": len(content),
            "storyObjectIds": ["surface-scene"],
        }]

    @staticmethod
    def summary(label: str = "Makes the waiting deadline explicit.") -> dict:
        return {
            "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
            "summary": label,
            "intent": "Clarify temporal pressure without changing the scene outcome.",
            "narrativeEffects": ["The gate scene now carries a visible deadline."],
            "continuityRisks": ["Later time references may require review."],
        }

    def branch_body(self, branch_id: str, branch_key: str) -> dict:
        return {
            "branchId": branch_id,
            "branchKey": branch_key,
            "baselineSnapshotReferenceId": self.base_reference["referenceId"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
        }

    def diff_body(
        self,
        diff_id: str,
        target: dict,
        diff: dict,
        *,
        expected_parent: str | None = None,
        base_content: str = BASE,
    ) -> dict:
        return {
            "diffId": diff_id,
            "targetSnapshotReferenceId": target["referenceId"],
            "diffReferenceId": diff["referenceId"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "expectedParentDiffId": expected_parent,
            "scope": self.scope(base_content),
            "affectedStoryObjectIds": ["surface-scene"],
            "semanticSummary": self.summary(),
        }

    def decision_body(
        self,
        decision_id: str,
        proposal_id: str,
        decision: str,
        *,
        proposal_type: str = "branch-diff",
        head: dict | None = None,
        tail: dict | None = None,
    ) -> dict:
        accepted = (head or self.request(
            f"/v1/projects/{self.project['id']}/revision-head"
        ))["acceptedHead"]
        return {
            "decisionId": decision_id,
            "proposalType": proposal_type,
            "proposalId": proposal_id,
            "decision": decision,
            "expectedHeadVersionId": accepted["manuscriptVersionId"],
            "expectedHeadDigest": accepted["manuscriptDigest"],
            "expectedDecisionId": tail["decisionId"] if tail else None,
            "expectedDecisionDigest": tail["decisionDigest"] if tail else None,
            "rationale": "An explicit bounded operator decision.",
        }

    def test_api_cli_lifecycle_is_metadata_only_and_legacy_apply_is_never_called(self) -> None:
        project_id = self.project["id"]
        head_before = self.request(f"/v1/projects/{project_id}/revision-head")
        self.assertEqual(REVISION_HUMAN_ACTOR, head_before["authority"]["decisionActor"])
        self.assertIsNone(head_before["decisionTail"])
        self.assertNotIn(BASE, json.dumps(head_before))

        branch_path = f"/v1/projects/{project_id}/revision-branches"
        branch = self.request(
            branch_path,
            "POST",
            self.branch_body("surface-branch", "surface-rewrite"),
        )
        self.assertFalse(branch["headMutationPerformed"])
        self.assertTrue(self.request(
            branch_path,
            "POST",
            self.branch_body("surface-branch", "surface-rewrite"),
        )["idempotentReplay"])
        self.assertEqual(
            self.request(branch_path),
            self.invoke_cli("revision-control", "branch-list", project_id),
        )

        target, diff = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-surface-target",
            "aref-surface-patch",
        )
        propose_command = (
            "revision-control", "diff-propose", project_id, "surface-branch", "surface-diff",
            "--target-snapshot", target["referenceId"],
            "--diff-reference", diff["referenceId"],
            "--expected-head-version", self.ingest["manuscriptVersionId"],
            "--expected-head-digest", self.ingest["contentDigest"],
            "--scope", json.dumps(self.scope(BASE)),
            "--affected-story-object", "surface-scene",
            "--semantic-summary", json.dumps(self.summary()),
        )
        proposed = self.invoke_cli(*propose_command)
        self.assertFalse(proposed["headMutationPerformed"])
        self.assertTrue(self.invoke_cli(*propose_command)["idempotentReplay"])
        self.assertEqual(head_before, self.request(f"/v1/projects/{project_id}/revision-head"))

        api_diff = self.request(f"/v1/projects/{project_id}/revision-diffs/surface-diff")
        cli_diff = self.invoke_cli(
            "revision-control", "diff-show", project_id, "surface-diff"
        )
        self.assertEqual(api_diff, cli_diff)
        self.assertNotIn(BASE, json.dumps(api_diff))
        self.assertNotIn(TARGET, json.dumps(api_diff))
        self.assertEqual(
            self.request(f"/v1/projects/{project_id}/revision-diffs/surface-diff/replay"),
            self.invoke_cli(
                "revision-control", "diff-replay", project_id, "surface-diff"
            ),
        )

        decision_request = self.decision_body(
            "surface-accept",
            "surface-diff",
            "accept",
            head=head_before,
        )
        with patch(
            "hapa_wisdom_studio.server.WisdomEngine.decide_proposal",
            side_effect=AssertionError("legacy proposal apply must not run"),
        ), patch(
            "hapa_wisdom_studio.server.StoryStudio.ingest_text",
            side_effect=AssertionError("legacy ingest must not run"),
        ):
            accepted = self.request(
                f"/v1/projects/{project_id}/revision-head/decisions",
                "POST",
                decision_request,
            )
            idempotent = self.request(
                f"/v1/projects/{project_id}/revision-head/decisions",
                "POST",
                decision_request,
            )
        self.assertEqual(REVISION_HUMAN_ACTOR, accepted["decision"]["actorId"])
        self.assertTrue(idempotent["idempotentReplay"])
        head_after = self.request(f"/v1/projects/{project_id}/revision-head")
        self.assertNotEqual(
            proposed["diff"]["target"]["manuscriptVersionId"],
            head_after["acceptedHead"]["manuscriptVersionId"],
        )
        self.assertEqual(TARGET, self.request(
            f"/v1/projects/{project_id}/manuscript"
        )["version"]["content"])

        rollback = self.invoke_cli(
            "revision-control", "rollback-propose", project_id, "surface-rollback",
            self.ingest["manuscriptVersionId"],
            "--target-snapshot", self.base_reference["referenceId"],
            "--expected-head-version", head_after["acceptedHead"]["manuscriptVersionId"],
            "--expected-head-digest", head_after["acceptedHead"]["manuscriptDigest"],
            "--reason", "Keep a sealed option to restore the prior wording.",
        )
        self.assertFalse(rollback["headMutationPerformed"])
        tail = head_after["decisionTail"]
        rejected = self.invoke_cli(
            "revision-control", "decide", project_id, "surface-reject-rollback",
            "rollback", "surface-rollback", "reject",
            "--expected-head-version", head_after["acceptedHead"]["manuscriptVersionId"],
            "--expected-head-digest", head_after["acceptedHead"]["manuscriptDigest"],
            "--expected-decision-id", tail["decisionId"],
            "--expected-decision-digest", tail["decisionDigest"],
            "--rationale", "Retain the current accepted wording.",
        )
        self.assertFalse(rejected["decision"]["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual(
            head_after["acceptedHead"],
            self.request(f"/v1/projects/{project_id}/revision-head")["acceptedHead"],
        )

        api_history = self.request(f"/v1/projects/{project_id}/revision-head/history")
        cli_history = self.invoke_cli("revision-control", "history", project_id)
        self.assertEqual(api_history, cli_history)
        self.assertEqual(2, api_history["count"])
        api_recovery = self.request(
            f"/v1/projects/{project_id}/revision-control/verify"
        )
        cli_recovery = self.invoke_cli("revision-control", "recover", project_id)
        self.assertEqual(api_recovery, cli_recovery)
        self.assertTrue(api_recovery["valid"])
        serialized_events = json.dumps(self.request("/v1/events?limit=1000"))
        self.assertNotIn(BASE, serialized_events)
        self.assertNotIn(TARGET, serialized_events)

    def test_auth_closed_scope_stale_authority_cross_project_and_tamper_fail_closed(self) -> None:
        project_id = self.project["id"]
        head_path = f"/v1/projects/{project_id}/revision-head"
        status, _ = self.error(head_path, authenticated=False)
        self.assertEqual(401, status)
        status, error = self.error(head_path + "?raw=true")
        self.assertEqual(400, status)
        self.assertEqual("branch_diff_input_invalid", error["code"])

        branch_path = f"/v1/projects/{project_id}/revision-branches"
        invalid = self.branch_body("invalid-branch", "invalid-rewrite")
        invalid["actorId"] = "avatar:forged"
        status, error = self.error(branch_path, "POST", invalid)
        self.assertEqual(400, status)
        self.assertEqual("branch_diff_input_invalid", error["code"])
        status, error = self.error(
            branch_path + "?raw=true",
            "POST",
            self.branch_body("query-branch", "query-rewrite"),
        )
        self.assertEqual(400, status)
        self.assertEqual("branch_diff_input_invalid", error["code"])
        self.request(
            branch_path,
            "POST",
            self.branch_body("secure-branch", "secure-rewrite"),
        )
        target, diff = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-secure-target",
            "aref-secure-patch",
        )
        diff_body = self.diff_body("secure-diff", target, diff)
        self.request(
            f"{branch_path}/secure-branch/diffs",
            "POST",
            diff_body,
        )

        status, error = self.error(
            f"/v1/projects/{self.other['id']}/revision-branches/secure-branch"
        )
        self.assertEqual(404, status)
        self.assertEqual("branch_diff_branch_unknown", error["code"])
        status, error = self.error(
            f"/v1/projects/{self.other['id']}/revision-diffs/secure-diff"
        )
        self.assertEqual(404, status)
        self.assertEqual("branch_diff_diff_unknown", error["code"])

        head_before = self.request(head_path)
        decision = self.decision_body(
            "forged-avatar-decision",
            "secure-diff",
            "accept",
            head=head_before,
        )
        decision["actorId"] = "avatar:editor"
        status, error = self.error(
            head_path + "/decisions",
            "POST",
            decision,
        )
        self.assertEqual(403, status)
        self.assertEqual("branch_diff_human_authority_required", error["code"])
        self.assertEqual(head_before, self.request(head_path))

        stale_tail = self.decision_body(
            "stale-tail-decision",
            "secure-diff",
            "accept",
            head=head_before,
            tail={"decisionId": "missing-tail", "decisionDigest": "f" * 64},
        )
        status, error = self.error(head_path + "/decisions", "POST", stale_tail)
        self.assertEqual(409, status)
        self.assertEqual("branch_diff_decision_tail_stale", error["code"])

        stale_head = self.decision_body(
            "stale-head-decision",
            "secure-diff",
            "accept",
            head=head_before,
        )
        stale_head["expectedHeadDigest"] = "0" * 64
        status, error = self.error(head_path + "/decisions", "POST", stale_head)
        self.assertEqual(409, status)
        self.assertEqual("branch_diff_accepted_head_stale", error["code"])
        self.assertEqual(head_before, self.request(head_path))

        other_target = self.snapshot(
            self.other["id"],
            "Other project candidate text.",
            "aref-other-private-target",
        )
        cross_body = dict(diff_body)
        cross_body.update({
            "diffId": "cross-project-diff",
            "targetSnapshotReferenceId": other_target["referenceId"],
            "expectedParentDiffId": "secure-diff",
        })
        status, error = self.error(
            f"{branch_path}/secure-branch/diffs",
            "POST",
            cross_body,
        )
        self.assertEqual(404, status)
        self.assertEqual("branch_diff_artifact_ownership_failed", error["code"])

        with Database(self.db_path) as db:
            db.connection.execute("DROP TRIGGER revision_branch_diffs_no_update")
            db.connection.execute(
                "UPDATE revision_branch_diffs SET record_json='{}' WHERE id='secure-diff'"
            )
            db.connection.commit()
        status, error = self.error(
            f"/v1/projects/{project_id}/revision-diffs/secure-diff/replay"
        )
        self.assertEqual(409, status)
        self.assertEqual("branch_diff_store_tampered", error["code"])
        self.assertEqual(head_before, self.request(head_path))

    def test_concurrent_accept_requests_move_the_head_once(self) -> None:
        project_id = self.project["id"]
        branches = f"/v1/projects/{project_id}/revision-branches"
        self.request(
            branches,
            "POST",
            self.branch_body("race-branch-a", "race-a"),
        )
        self.request(
            branches,
            "POST",
            self.branch_body("race-branch-b", "race-b"),
        )
        target_a, diff_a = self.staged_diff(
            BASE,
            self.base_reference,
            TARGET,
            "aref-race-target-a",
            "aref-race-patch-a",
        )
        target_b, diff_b = self.staged_diff(
            BASE,
            self.base_reference,
            ALTERNATE,
            "aref-race-target-b",
            "aref-race-patch-b",
        )
        self.request(
            branches + "/race-branch-a/diffs",
            "POST",
            self.diff_body("race-diff-a", target_a, diff_a),
        )
        self.request(
            branches + "/race-branch-b/diffs",
            "POST",
            self.diff_body("race-diff-b", target_b, diff_b),
        )
        head = self.request(f"/v1/projects/{project_id}/revision-head")
        requests = [
            self.decision_body("race-decision-a", "race-diff-a", "accept", head=head),
            self.decision_body("race-decision-b", "race-diff-b", "accept", head=head),
        ]

        def submit(body: dict) -> tuple[int, dict]:
            try:
                return 200, self.request(
                    f"/v1/projects/{project_id}/revision-head/decisions",
                    "POST",
                    body,
                )
            except urllib.error.HTTPError as error:
                return error.code, json.loads(error.read())

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(submit, requests))
        self.assertEqual([200, 409], sorted(status for status, _ in results))
        losing = next(payload for status, payload in results if status == 409)
        self.assertIn(
            losing["code"],
            {"branch_diff_decision_tail_stale", "branch_diff_accepted_head_stale"},
        )
        final_head = self.request(f"/v1/projects/{project_id}/revision-head")
        self.assertEqual(1, final_head["decisionTail"]["sequence"])
        with Database(self.db_path) as db:
            self.assertEqual(
                1,
                db.one("SELECT COUNT(*) AS n FROM revision_head_decisions")["n"],
            )
            self.assertEqual(
                1,
                db.one(
                    """SELECT COUNT(*) AS n FROM manuscript_versions
                       WHERE project_id=? AND parent_version_id=? AND accepted=1""",
                    (project_id, self.ingest["manuscriptVersionId"]),
                )["n"],
            )


if __name__ == "__main__":
    unittest.main()
