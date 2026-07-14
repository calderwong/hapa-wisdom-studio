from __future__ import annotations

import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    BranchDiffStore,
    canonical_unified_diff,
)
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.evidence_anchor_surfaces import (
    EVIDENCE_ANCHOR_SYSTEM_ACTOR,
    EVIDENCE_REBASE_SYSTEM_ACTOR,
    EVIDENCE_REVIEW_HUMAN_ACTOR,
)
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nMara waits at the sealed gate. 🧋 The moon rises.\n"
QUOTE = "Mara waits at the sealed gate."
TARGET = BASE.replace(QUOTE, "Mara lingers at the sealed gate.")
TOKEN = "evidence-anchor-surface-token"


class EvidenceAnchorSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "evidence-surfaces.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request("/v1/projects", "POST", {"name": "Evidence Surface"})
        self.other = self.request("/v1/projects", "POST", {"name": "Other Evidence"})

        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            ingest = studio.ingest_text(self.project["id"], BASE, "unicode.md")
            self.version_id = ingest["manuscriptVersionId"]
            self.version_digest = ingest["contentDigest"]
            now = utc_now()
            db.connection.execute(
                """INSERT INTO story_objects(
                   id,project_id,object_type,stable_key,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                ("story-surface-scene", self.project["id"], "scene", "surface-scene", now, now),
            )
            db.connection.execute(
                """INSERT INTO semantic_batches(
                   id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (
                    "sembatch-surface",
                    self.project["id"],
                    self.version_id,
                    None,
                    digest_text("surface batch"),
                    "provider:test",
                    now,
                ),
            )
            db.connection.execute(
                """INSERT INTO semantic_assertions(
                   id,project_id,assertion_type,current_revision_id,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (
                    "sem-surface-owner",
                    self.project["id"],
                    "claim",
                    "semrev-surface-owner",
                    now,
                    now,
                ),
            )
            db.connection.execute(
                """INSERT INTO semantic_assertion_revisions(
                   id,semantic_id,revision_number,parent_revision_id,batch_id,
                   manuscript_version_id,payload_json,payload_digest,truth_status,
                   confidence,provider_invocation_id,actor_id,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    "semrev-surface-owner",
                    "sem-surface-owner",
                    1,
                    None,
                    "sembatch-surface",
                    self.version_id,
                    json_dump({"fixture": "owner"}),
                    digest_text(json_dump({"fixture": "owner"})),
                    "supported",
                    1.0,
                    "invocation-surface",
                    "provider:test",
                    now,
                ),
            )
            db.connection.commit()
            artifacts = ContentArtifactStore(db)
            self.base_reference = artifacts.put_text(
                self.project["id"],
                BASE,
                artifact_kind="manuscript-snapshot",
                media_type="text/markdown",
                owner_type="project",
                owner_id=self.project["id"],
                relation="evidence-baseline",
                reference_id="aref-surface-base",
            )["reference"]
            hierarchy = HierarchyStore(db).inspect(self.project["id"], self.version_id)
            self.scene = next(item for item in hierarchy["units"] if item["type"] == "scene")

            branches = BranchDiffStore(db, artifacts)
            branches.create_branch(
                self.project["id"],
                "branch-surface",
                "surface-rewrite",
                baseline_snapshot_reference_id=self.base_reference["referenceId"],
                expected_head_version_id=self.version_id,
                expected_head_digest=self.version_digest,
                actor_id="avatar:fixture",
            )
            target_reference = artifacts.put_text(
                self.project["id"],
                TARGET,
                artifact_kind="manuscript-snapshot",
                media_type="text/markdown",
                owner_type="project",
                owner_id=self.project["id"],
                relation="branch-candidate",
                reference_id="aref-surface-target",
            )["reference"]
            diff_reference = artifacts.put_text(
                self.project["id"],
                canonical_unified_diff(
                    BASE,
                    TARGET,
                    self.base_reference["artifact"]["digest"],
                    target_reference["artifact"]["digest"],
                ),
                artifact_kind="manuscript-diff",
                media_type="text/x-diff",
                owner_type="project",
                owner_id=self.project["id"],
                relation="branch-diff",
                reference_id="aref-surface-diff",
                attributes={
                    "baseArtifactDigest": self.base_reference["artifact"]["digest"],
                    "targetArtifactDigest": target_reference["artifact"]["digest"],
                    "changeSummary": "Surface evidence fixture.",
                },
            )["reference"]
            self.diff = branches.propose_diff(
                self.project["id"],
                "branch-surface",
                "diff-surface",
                target_snapshot_reference_id=target_reference["referenceId"],
                diff_reference_id=diff_reference["referenceId"],
                expected_head_version_id=self.version_id,
                expected_head_digest=self.version_digest,
                expected_parent_diff_id=None,
                scope=[{
                    "scopeId": "scope-surface",
                    "baseStartOffset": 0,
                    "baseEndOffset": len(BASE),
                    "storyObjectIds": ["story-surface-scene"],
                }],
                affected_story_object_ids=["story-surface-scene"],
                semantic_summary={
                    "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                    "summary": "Exercise an exact evidence surface transition.",
                    "intent": "Preserve owner authority while testing a changed phrase.",
                    "narrativeEffects": ["One phrase changes inside one scene."],
                    "continuityRisks": [],
                },
                actor_id="avatar:fixture",
            )["diff"]
            self.owner_before = dict(db.one(
                "SELECT * FROM semantic_assertions WHERE id='sem-surface-owner'"
            ))
            self.head_before = db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )["current_manuscript_version_id"]

        self.anchor_id = "eanchor-surface"
        self.rebase_id = "erebase-surface"
        self.review_id = "ereview-surface"
        self.base_path = f"/v1/projects/{self.project['id']}/evidence-anchors"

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
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = f"Bearer {TOKEN}"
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

    def invoke_cli(self, *args: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "evidence-anchor", *args])
        return code, json.loads(output.getvalue())

    def anchor_request(self) -> dict:
        start = BASE.index(QUOTE)
        return {
            "anchorId": self.anchor_id,
            "anchorKey": "surface-evidence",
            "ownerType": "semantic-assertion",
            "ownerId": "sem-surface-owner",
            "ownerRevisionId": "semrev-surface-owner",
            "manuscriptVersionId": self.version_id,
            "expectedManuscriptDigest": self.version_digest,
            "hierarchyUnitId": self.scene["unitId"],
            "expectedUnitDigest": self.scene["contentDigest"],
            "sourceSnapshotReferenceId": self.base_reference["referenceId"],
            "expectedSnapshotDigest": self.base_reference["artifact"]["digest"],
            "manuscriptStartOffset": start,
            "manuscriptEndOffset": start + len(QUOTE),
            "quote": QUOTE,
            "expectedQuoteDigest": digest_text(QUOTE),
        }

    def rebase_request(self, anchor: dict) -> dict:
        return {
            "rebaseId": self.rebase_id,
            "transitionKind": "branch-diff",
            "transitionId": self.diff["diffId"],
            "transitionRecordDigest": self.diff["recordDigest"],
            "expectedParentRebaseId": None,
            "expectedSourceAnchorDigest": anchor["recordDigest"],
        }

    def review_request(self, rebase: dict) -> dict:
        return {
            "reviewId": self.review_id,
            "decision": "accept-candidate",
            "expectedRebaseRecordDigest": rebase["recordDigest"],
            "expectedParentReviewId": None,
            "selectedCandidateId": rebase["candidateMatches"][0]["candidateMatchId"],
            "correction": None,
            "rationale": "The authenticated author confirms the intended changed phrase.",
        }

    def create_lifecycle(self) -> tuple[dict, dict, dict]:
        anchor_result = self.request(self.base_path, "POST", self.anchor_request())
        anchor = anchor_result["anchor"]
        rebase_result = self.request(
            f"{self.base_path}/{self.anchor_id}/rebases",
            "POST",
            self.rebase_request(anchor),
        )
        rebase = rebase_result["rebase"]
        review_result = self.request(
            f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/reviews",
            "POST",
            self.review_request(rebase),
        )
        return anchor, rebase, review_result["review"]

    def test_authenticated_api_cli_lifecycle_unicode_privacy_and_authority(self) -> None:
        anchor, rebase, review = self.create_lifecycle()
        self.assertEqual(QUOTE, anchor["quote"]["text"])
        self.assertEqual("unicode-code-point", anchor["offsetUnit"])
        self.assertEqual(EVIDENCE_ANCHOR_SYSTEM_ACTOR, anchor["actorId"])
        self.assertEqual(EVIDENCE_REBASE_SYSTEM_ACTOR, rebase["actorId"])
        self.assertEqual(EVIDENCE_REVIEW_HUMAN_ACTOR, review["actorId"])
        self.assertNotIn(QUOTE, json.dumps(rebase, ensure_ascii=False))
        self.assertNotIn(TARGET, json.dumps(review, ensure_ascii=False))

        read_cases = [
            (f"{self.base_path}/{self.anchor_id}", ("get", self.project["id"], self.anchor_id)),
            (f"{self.base_path}/{self.anchor_id}/current", ("current", self.project["id"], self.anchor_id)),
            (f"{self.base_path}/{self.anchor_id}/replay", ("replay", self.project["id"], self.anchor_id)),
            (f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}", ("rebase-get", self.project["id"], self.anchor_id, self.rebase_id)),
            (f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/replay", ("rebase-replay", self.project["id"], self.anchor_id, self.rebase_id)),
            (f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/reviews/{self.review_id}", ("review-get", self.project["id"], self.anchor_id, self.rebase_id, self.review_id)),
            (f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/reviews/{self.review_id}/replay", ("review-replay", self.project["id"], self.anchor_id, self.rebase_id, self.review_id)),
            (f"{self.base_path}/recover", ("recover", self.project["id"])),
        ]
        for path, command in read_cases:
            with self.subTest(path=path):
                api = self.request(path)
                code, cli_result = self.invoke_cli(*command)
                self.assertEqual(0, code)
                self.assertEqual(api, cli_result)

        code, retry = self.invoke_cli(
            "create",
            self.project["id"],
            json.dumps(self.anchor_request(), ensure_ascii=False),
        )
        self.assertEqual(0, code)
        self.assertTrue(retry["idempotentReplay"])
        self.assertEqual(anchor, retry["anchor"])

        with Database(self.db_path) as db:
            self.assertEqual(self.head_before, db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )["current_manuscript_version_id"])
            self.assertEqual(self.owner_before, dict(db.one(
                "SELECT * FROM semantic_assertions WHERE id='sem-surface-owner'"
            )))
            payloads = "\n".join(
                row["payload_json"]
                for row in db.all(
                    "SELECT payload_json FROM events WHERE event_type LIKE 'evidence-anchor.%'"
                )
            )
            self.assertNotIn(BASE, payloads)
            self.assertNotIn(TARGET, payloads)
            self.assertNotIn(QUOTE, payloads)
            self.assertIn('"contentInline":false', payloads)

    def test_closed_auth_scope_actor_query_body_and_tamper_failures(self) -> None:
        status, _ = self.error(f"{self.base_path}/recover", authenticated=False)
        self.assertEqual(401, status)
        status, error = self.error(f"{self.base_path}/recover?extra=1")
        self.assertEqual((400, "evidence_anchor_input_invalid"), (status, error["code"]))
        status, error = self.error(f"{self.base_path}/recover", body={})
        self.assertEqual((400, "evidence_anchor_input_invalid"), (status, error["code"]))
        status, error = self.error(
            f"{self.base_path}?extra=1", "POST", self.anchor_request()
        )
        self.assertEqual((400, "evidence_anchor_input_invalid"), (status, error["code"]))
        status, error = self.error(self.base_path, "POST", [])  # type: ignore[arg-type]
        self.assertEqual((400, "evidence_anchor_input_invalid"), (status, error["code"]))
        code, cli_error = self.invoke_cli("create", self.project["id"], "[]")
        self.assertEqual((2, error["code"]), (code, cli_error["code"]))

        spoofed = self.anchor_request()
        spoofed["actorId"] = "avatar:claimed"
        status, error = self.error(self.base_path, "POST", spoofed)
        self.assertEqual((403, "evidence_anchor_actor_spoofed"), (status, error["code"]))
        unknown = self.anchor_request()
        unknown["extra"] = True
        status, error = self.error(self.base_path, "POST", unknown)
        self.assertEqual((400, "evidence_anchor_input_invalid"), (status, error["code"]))

        anchor = self.request(self.base_path, "POST", self.anchor_request())["anchor"]
        rebase_spoof = self.rebase_request(anchor)
        rebase_spoof["actorId"] = "system:caller-claimed"
        status, error = self.error(
            f"{self.base_path}/{self.anchor_id}/rebases", "POST", rebase_spoof
        )
        self.assertEqual((403, "evidence_anchor_actor_spoofed"), (status, error["code"]))
        rebase = self.request(
            f"{self.base_path}/{self.anchor_id}/rebases",
            "POST",
            self.rebase_request(anchor),
        )["rebase"]
        review_spoof = self.review_request(rebase)
        review_spoof["actorId"] = "human:caller-claimed"
        status, error = self.error(
            f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/reviews",
            "POST",
            review_spoof,
        )
        self.assertEqual((403, "evidence_anchor_actor_spoofed"), (status, error["code"]))

        cross = f"/v1/projects/{self.other['id']}/evidence-anchors/{self.anchor_id}"
        status, error = self.error(cross)
        self.assertEqual((404, "evidence_anchor_unknown"), (status, error["code"]))
        status, error = self.error(
            f"{cross}/rebases/{self.rebase_id}"
        )
        self.assertEqual(404, status)
        self.assertIn(error["code"], {"evidence_anchor_unknown", "evidence_anchor_rebase_unknown"})

        code, error = self.invoke_cli(
            "create",
            self.project["id"],
            json.dumps(spoofed, ensure_ascii=False),
        )
        self.assertEqual((2, "evidence_anchor_actor_spoofed"), (code, error["code"]))

        with Database(self.db_path) as db:
            db.connection.execute("DROP TRIGGER evidence_anchor_rebases_no_update")
            db.connection.execute(
                "UPDATE evidence_anchor_rebases SET record_json='{}' WHERE id=?",
                (self.rebase_id,),
            )
            db.connection.commit()
        status, error = self.error(
            f"{self.base_path}/{self.anchor_id}/rebases/{self.rebase_id}/replay"
        )
        self.assertEqual((409, "evidence_anchor_store_tampered"), (status, error["code"]))

    def test_recovery_is_read_only_and_quote_free(self) -> None:
        self.create_lifecycle()
        with Database(self.db_path) as db:
            event_count = db.one("SELECT COUNT(*) AS n FROM events")["n"]
            counts = {
                table: db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                for table in (
                    "evidence_anchors",
                    "evidence_anchor_rebases",
                    "evidence_anchor_rebase_reviews",
                )
            }
        recovery = self.request(f"{self.base_path}/recover")
        self.assertTrue(recovery["valid"])
        self.assertFalse(recovery["writePerformed"])
        self.assertNotIn(BASE, json.dumps(recovery, ensure_ascii=False))
        self.assertNotIn(TARGET, json.dumps(recovery, ensure_ascii=False))
        with Database(self.db_path) as db:
            self.assertEqual(event_count, db.one("SELECT COUNT(*) AS n FROM events")["n"])
            self.assertEqual(counts, {
                table: db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                for table in counts
            })


if __name__ == "__main__":
    unittest.main()
