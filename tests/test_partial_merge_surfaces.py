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
from hapa_wisdom_studio.branch_diff import (
    SEMANTIC_SUMMARY_SCHEMA_VERSION,
    canonical_unified_diff,
)
from hapa_wisdom_studio.partial_merge import (
    CREATE_REQUEST_SCHEMA_VERSION,
    FOLLOW_UP_REQUEST_SCHEMA_VERSION,
    REVISION_REQUEST_SCHEMA_VERSION,
    SELECTION_REQUEST_SCHEMA_VERSION,
)
from hapa_wisdom_studio.patch_preview import (
    CREATE_REQUEST_SCHEMA_VERSION as PREVIEW_CREATE_SCHEMA_VERSION,
)
from hapa_wisdom_studio.server import WisdomHTTPServer


BASE = "# Chapter One\n\nAt harbor, Mara waits. Later, Mara listens.\n"
TARGET = (
    "# Chapter One\n\nAt harbor, Mara waits until dawn. "
    "Later, Mara listens for bells.\n"
)


class PartialMergeSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "partial-merge-surfaces.sqlite3"
        self.token = "partial-merge-surface-token"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=self.token,
        )
        self.thread = threading.Thread(
            target=self.server.serve_forever,
            daemon=True,
        )
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.project = self.request(
            "/v1/projects",
            "POST",
            {"name": "Partial Merge Surface"},
        )
        project_id = self.project["id"]
        self.ingest = self.request(
            f"/v1/projects/{project_id}/ingest",
            "POST",
            {"content": BASE, "sourceName": "base.md"},
        )
        self.request(f"/v1/projects/{project_id}/distill", "POST", {})
        objects = self.request(f"/v1/projects/{project_id}/story-objects")["items"]
        self.scene = next(item for item in objects if item["object_type"] == "scene")
        self.base_reference = self.snapshot(BASE, "aref-partial-surface-base")
        self.target_reference = self.snapshot(TARGET, "aref-partial-surface-target")
        exact_diff = canonical_unified_diff(
            BASE,
            TARGET,
            self.base_reference["artifact"]["digest"],
            self.target_reference["artifact"]["digest"],
        )
        self.diff_reference = self.request(
            f"/v1/projects/{project_id}/content-artifacts/diffs",
            "POST",
            {
                "contentText": exact_diff,
                "referenceId": "aref-partial-surface-diff",
                "attributes": {
                    "baseArtifactDigest": self.base_reference["artifact"]["digest"],
                    "targetArtifactDigest": self.target_reference["artifact"]["digest"],
                    "changeSummary": "Two exact changes for partial acceptance.",
                },
            },
        )["reference"]
        self.request(
            f"/v1/projects/{project_id}/revision-branches",
            "POST",
            {
                "branchId": "branch-partial-surface",
                "branchKey": "partial-surface",
                "baselineSnapshotReferenceId": self.base_reference["referenceId"],
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
            },
        )
        self.diff = self.request(
            f"/v1/projects/{project_id}/revision-branches/branch-partial-surface/diffs",
            "POST",
            {
                "diffId": "diff-partial-surface",
                "targetSnapshotReferenceId": self.target_reference["referenceId"],
                "diffReferenceId": self.diff_reference["referenceId"],
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
                "expectedParentDiffId": None,
                "scope": [{
                    "scopeId": "scope-partial-surface",
                    "baseStartOffset": 0,
                    "baseEndOffset": len(BASE),
                    "storyObjectIds": [self.scene["id"]],
                }],
                "affectedStoryObjectIds": [self.scene["id"]],
                "semanticSummary": {
                    "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                    "summary": "Clarify two separate moments of pressure.",
                    "intent": "Keep exact operations independently reviewable.",
                    "narrativeEffects": ["The scene gains two pressure cues."],
                    "continuityRisks": ["Either cue may be too explicit."],
                },
            },
        )["diff"]
        preview_template = self.request(
            f"/v1/projects/{project_id}/revision-diffs/{self.diff['diffId']}/patch-preview-template"
        )
        self.preview = self.request(
            f"/v1/projects/{project_id}/patch-previews",
            "POST",
            {
                "schemaVersion": PREVIEW_CREATE_SCHEMA_VERSION,
                "proposalId": "preview-partial-surface",
                "revisionId": "preview-partial-surface-revision-1",
                "requestId": "preview-partial-surface-request-1",
                "idempotencyKey": "preview-partial-surface-idempotency-1",
                "branchId": self.diff["branchId"],
                "diffId": self.diff["diffId"],
                "expectedDiffRecordDigest": self.diff["recordDigest"],
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
                "title": "Two exact partial-selection candidates",
                "rationale": "Expose both exact spans without applying them.",
                "operations": preview_template["operations"],
            },
        )["preview"]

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
        auth: bool = True,
    ) -> dict:
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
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
        auth: bool = True,
    ) -> tuple[int, dict]:
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, auth=auth)
        return caught.exception.code, json.loads(caught.exception.read())

    def snapshot(self, content: str, reference_id: str) -> dict:
        return self.request(
            f"/v1/projects/{self.project['id']}/content-artifacts/snapshots",
            "POST",
            {
                "contentText": content,
                "referenceId": reference_id,
                "attributes": {"label": reference_id},
            },
        )["reference"]

    def invoke_cli(self, *command: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            result = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, result)
        return json.loads(output.getvalue())

    def template(self) -> dict:
        return self.request(
            f"/v1/projects/{self.project['id']}/patch-previews/"
            f"{self.preview['proposalId']}/partial-merge-template"
        )

    @staticmethod
    def selections(template: dict, *, accept_index: int = 0) -> list[dict]:
        prose = [
            item for item in template["selectionItems"]
            if item["kind"] == "prose-span"
        ]
        prose.sort(
            key=lambda item: (
                item["sourceBinding"]["baseStartOffset"],
                item["operationId"],
            )
        )
        return [{
            "schemaVersion": SELECTION_REQUEST_SCHEMA_VERSION,
            "operationId": item["operationId"],
            "disposition": "accept" if index == accept_index else "discard",
            "rationale": (
                "Keep this exact cue in the inert projection."
                if index == accept_index
                else "Retain this exact cue for bounded reconsideration."
            ),
        } for index, item in enumerate(prose)]

    @staticmethod
    def tickets(selections: list[dict], suffix: str) -> list[dict]:
        discarded = [
            item["operationId"] for item in selections
            if item["disposition"] == "discard"
        ]
        return [{
            "schemaVersion": FOLLOW_UP_REQUEST_SCHEMA_VERSION,
            "ticketId": f"follow-up-{suffix}",
            "title": "Reconsider discarded exact changes",
            "action": "reconsider",
            "owner": "human:writer",
            "operationIds": discarded,
            "reason": "The authenticated human excluded these exact operations.",
            "completionCriteria": "Append a new explicit decision or retire each operation.",
        }]

    def create_request(self, suffix: str = "one") -> dict:
        template = self.template()
        bindings = template["sourceBindings"]
        selections = self.selections(template)
        return {
            "schemaVersion": CREATE_REQUEST_SCHEMA_VERSION,
            "partialMergeId": f"partial-merge-surface-{suffix}",
            "selectionRevisionId": f"partial-merge-surface-{suffix}-revision-1",
            "requestId": f"partial-merge-surface-{suffix}-request-1",
            "idempotencyKey": f"partial-merge-surface-{suffix}-idempotency-1",
            "branchId": bindings["branch"]["branchId"],
            "expectedBranchRecordDigest": bindings["branch"]["branchRecordDigest"],
            "diffId": bindings["diff"]["diffId"],
            "expectedDiffRecordDigest": bindings["diff"]["diffRecordDigest"],
            "previewProposalId": bindings["preview"]["proposalId"],
            "expectedPreviewRevisionId": bindings["preview"]["revisionId"],
            "expectedPreviewRecordDigest": bindings["preview"]["recordDigest"],
            "expectedPreviewImpactDigest": bindings["preview"]["impactDigest"],
            "expectedHeadVersionId": bindings["acceptedHead"]["manuscriptVersionId"],
            "expectedHeadDigest": bindings["acceptedHead"]["manuscriptDigest"],
            "title": "Explicit human partial decision",
            "rationale": "Advance one exact cue and retain the other.",
            "selections": selections,
            "followUpTickets": self.tickets(selections, suffix),
        }

    def revision_request(self, created: dict) -> dict:
        revision = created["revision"]
        bindings = revision["sourceBindings"]
        selections = self.selections(self.template(), accept_index=1)
        return {
            "schemaVersion": REVISION_REQUEST_SCHEMA_VERSION,
            "selectionRevisionId": "partial-merge-surface-revision-2",
            "requestId": "partial-merge-surface-request-2",
            "idempotencyKey": "merge-idem-2",
            "expectedParentRevisionId": revision["revisionId"],
            "expectedParentRecordDigest": revision["recordDigest"],
            "branchId": bindings["branch"]["branchId"],
            "expectedBranchRecordDigest": bindings["branch"]["branchRecordDigest"],
            "diffId": bindings["diff"]["diffId"],
            "expectedDiffRecordDigest": bindings["diff"]["diffRecordDigest"],
            "previewProposalId": bindings["preview"]["proposalId"],
            "expectedPreviewRevisionId": bindings["preview"]["revisionId"],
            "expectedPreviewRecordDigest": bindings["preview"]["recordDigest"],
            "expectedPreviewImpactDigest": bindings["preview"]["impactDigest"],
            "expectedHeadVersionId": bindings["acceptedHead"]["manuscriptVersionId"],
            "expectedHeadDigest": bindings["acceptedHead"]["manuscriptDigest"],
            "title": "Revised explicit human partial decision",
            "rationale": "Swap which exact cue advances to a future derived diff.",
            "selections": selections,
            "followUpTickets": self.tickets(selections, "two"),
        }

    def test_api_cli_parity_includes_revision_history_replay_and_recovery(self) -> None:
        project_id = self.project["id"]
        api_template = self.template()
        self.assertEqual(
            api_template,
            self.invoke_cli(
                "partial-merge",
                "template",
                project_id,
                self.preview["proposalId"],
            ),
        )
        created = self.request(
            f"/v1/projects/{project_id}/partial-merges",
            "POST",
            self.create_request(),
        )["partialMerge"]
        self.assertEqual(
            created,
            self.invoke_cli(
                "partial-merge",
                "show",
                project_id,
                created["partialMergeId"],
            ),
        )
        self.assertEqual(
            self.request(f"/v1/projects/{project_id}/partial-merges"),
            self.invoke_cli("partial-merge", "list", project_id),
        )
        revised = self.invoke_cli(
            "partial-merge",
            "revise",
            project_id,
            created["partialMergeId"],
            json.dumps(self.revision_request(created)),
        )["partialMerge"]
        historical_path = (
            f"/v1/projects/{project_id}/partial-merges/{created['partialMergeId']}"
            f"?revision={created['revision']['revisionId']}"
        )
        self.assertEqual(
            self.request(historical_path),
            self.invoke_cli(
                "partial-merge",
                "show",
                project_id,
                created["partialMergeId"],
                "--revision",
                created["revision"]["revisionId"],
            ),
        )
        self.assertEqual(2, revised["revision"]["revisionNumber"])
        self.assertEqual(
            self.request(
                f"/v1/projects/{project_id}/partial-merges/"
                f"{created['partialMergeId']}/replay"
            ),
            self.invoke_cli(
                "partial-merge",
                "replay",
                project_id,
                created["partialMergeId"],
            ),
        )
        recovery = self.request(f"/v1/projects/{project_id}/partial-merges/recovery")
        self.assertEqual(
            recovery,
            self.invoke_cli("partial-merge", "recover", project_id),
        )
        self.assertTrue(recovery["valid"])
        self.assertFalse(revised["authority"]["applyAllowed"])
        self.assertEqual("not-invoked", revised["authority"]["avatarParticipation"])

    def test_surfaces_fail_closed_and_full_source_diff_cannot_be_accepted(self) -> None:
        project_id = self.project["id"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/partial-merges",
            auth=False,
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])
        status, payload = self.error(
            f"/v1/projects/{project_id}/partial-merges?leak=1"
        )
        self.assertEqual(400, status)
        self.assertEqual("partial_merge_input_invalid", payload["code"])
        request = self.create_request()
        request["actorId"] = "human:spoofed"
        status, payload = self.error(
            f"/v1/projects/{project_id}/partial-merges",
            "POST",
            request,
        )
        self.assertEqual(400, status)
        self.assertEqual("partial_merge_input_invalid", payload["code"])
        request = self.create_request()
        request["selections"] = request["selections"][:-1]
        status, payload = self.error(
            f"/v1/projects/{project_id}/partial-merges",
            "POST",
            request,
        )
        self.assertEqual(409, status)
        self.assertEqual("partial_merge_implicit_selection_forbidden", payload["code"])
        created = self.request(
            f"/v1/projects/{project_id}/partial-merges",
            "POST",
            self.create_request(),
        )["partialMerge"]
        status, payload = self.error(
            f"/v1/projects/{project_id}/revision-head/decisions",
            "POST",
            {
                "decisionId": "decision-full-source-diff-forbidden",
                "proposalType": "branch-diff",
                "proposalId": self.diff["diffId"],
                "decision": "accept",
                "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
                "expectedHeadDigest": self.ingest["contentDigest"],
                "expectedDecisionId": None,
                "expectedDecisionDigest": None,
                "rationale": "This must not silently restore the discarded exact span.",
            },
        )
        self.assertEqual(409, status)
        self.assertEqual(
            "branch_diff_partial_merge_requires_derived_diff",
            payload["code"],
        )
        head = self.request(f"/v1/projects/{project_id}/revision-head")
        self.assertEqual(
            self.ingest["manuscriptVersionId"],
            head["acceptedHead"]["manuscriptVersionId"],
        )
        self.assertEqual(
            created["proseComparisons"][1]["operationId"],
            created["followUpTickets"][0]["operationIds"][0],
        )

    def test_list_replay_recovery_and_events_do_not_leak_novel_bodies(self) -> None:
        project_id = self.project["id"]
        created = self.request(
            f"/v1/projects/{project_id}/partial-merges",
            "POST",
            self.create_request(),
        )["partialMerge"]
        for payload in (
            self.request(f"/v1/projects/{project_id}/partial-merges"),
            self.request(
                f"/v1/projects/{project_id}/partial-merges/"
                f"{created['partialMergeId']}/replay"
            ),
            self.request(f"/v1/projects/{project_id}/partial-merges/recovery"),
            self.request("/v1/events"),
        ):
            serialized = json.dumps(payload)
            self.assertNotIn(BASE, serialized)
            self.assertNotIn(TARGET, serialized)
        detailed = self.request(
            f"/v1/projects/{project_id}/partial-merges/"
            f"{created['partialMergeId']}"
        )
        self.assertEqual(BASE, detailed["projectedCandidate"]["baselineText"])


if __name__ == "__main__":
    unittest.main()
