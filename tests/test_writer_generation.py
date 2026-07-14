from __future__ import annotations

import copy
import io
import json
import sqlite3
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio import cli
from hapa_wisdom_studio.artifact_store import ContentArtifactStore
from hapa_wisdom_studio.branch_diff import BranchDiffStore, SEMANTIC_SUMMARY_SCHEMA_VERSION, canonical_unified_diff
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.patch_preview import CREATE_REQUEST_SCHEMA_VERSION, PatchPreviewStore
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.writer_generation import (
    CAPABILITY,
    COMMAND_VERSION,
    INVOCATION_VERSION,
    PROVIDER_RESULT_VERSION,
    WriterGenerationError,
    WriterGenerationStore,
    writer_generation_prompt_template,
)


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
BASE = (
    "# Chapter One\n\n"
    "Mara wears a red scarf. At harbor, Mara waits. Mara listens without answering.\n"
)
TARGET = BASE.replace("Mara waits.", "Mara waits until dawn.")


class FixtureWriterProvider:
    def __init__(self, *, behavior: str = "valid"):
        self.behavior = behavior
        self.calls = 0

    def writer_generation_provenance(self, *, invocation_id, requested_at, allow_test=False):
        return {
            "invocationId": invocation_id,
            "providerId": "fake-test",
            "providerVersion": "fixture-runtime-1",
            "adapterId": "fixture-writer",
            "adapterVersion": "1.0.0",
            "modelId": "fixture-writer-model",
            "modelVersion": "sha256:" + "a" * 64,
            "promptTemplate": writer_generation_prompt_template(),
            "requestedAt": requested_at,
        }
    def invoke_writer_generation(self, request, *, allow_test=False):
        self.calls += 1
        variants = []
        replacements = [" under a hard dawn", " while the tide erases the last light"]
        for index in range(request["constraints"]["variantCount"]):
            edits = []
            for span in request["allowedSpans"]:
                replacement = replacements[index]
                if self.behavior == "unchanged":
                    replacement = span["baseText"]
                edits.append({
                    "spanOrdinal": span["spanOrdinal"],
                    "replacementText": replacement,
                    "rationale": "Sharpen pressure through a bounded sensory deadline.",
                })
            invariants = [{
                "guardOrdinal": item["guardOrdinal"],
                "status": "claimed-preserved",
                "evidenceQuote": (
                    "fabricated invariant evidence"
                    if self.behavior == "fabricated-guard"
                    else item["anchors"][0]["exactText"]
                ),
            } for item in request["constraints"]["invariants"]]
            ambiguities = [{
                "guardOrdinal": item["guardOrdinal"],
                "status": "claimed-preserved",
                "evidenceQuote": item["anchors"][0]["exactText"],
            } for item in request["constraints"]["intentionalAmbiguities"]]
            variants.append({
                "variantKey": f"alternative-{index + 1}",
                "title": f"Dawn pressure {index + 1}",
                "summary": "Adds a bounded external pressure without resolving Mara's silence.",
                "spanEdits": edits,
                "invariantAssessments": invariants,
                "ambiguityAssessments": ambiguities,
            })
        if self.behavior == "duplicate" and len(variants) > 1:
            variants[1]["spanEdits"] = copy.deepcopy(variants[0]["spanEdits"])
        completed = request["execution"]["requestedAt"]
        expires = "2000-01-01T00:00:00Z" if self.behavior == "stale-verification" else "2099-01-01T00:00:00Z"
        result = {
            "schemaVersion": PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "variants": variants,
        }
        return {
            "schemaVersion": INVOCATION_VERSION,
            "providerResult": result,
            "providerResultDigest": digest_text(__import__("json").dumps(result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            "executionProvenance": {
                **{key: request["execution"][key] for key in (
                    "invocationId", "providerId", "providerVersion", "adapterId", "adapterVersion",
                    "modelId", "modelVersion", "promptTemplate",
                )},
                "tools": [],
                "startedAt": completed,
                "completedAt": completed,
            },
            "verification": {
                "verified": True,
                "probeId": "probe-fixture-writer",
                "providerId": request["execution"]["providerId"],
                "providerVersion": request["execution"]["providerVersion"],
                "adapterId": request["execution"]["adapterId"],
                "adapterVersion": request["execution"]["adapterVersion"],
                "modelId": request["execution"]["modelId"],
                "modelVersion": request["execution"]["modelVersion"],
                "capability": dict(CAPABILITY),
                "verifiedAt": completed,
                "expiresAt": expires,
                "verificationDigest": "b" * 64,
                "testOnly": True,
                "productionEligible": False,
            },
            "authority": {
                "outputDisposition": "bounded-prose-proposal",
                "acceptedHeadMutationPerformed": False,
                "canonMutationPerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }


class ProductionFixtureWriterProvider(FixtureWriterProvider):
    def invoke_writer_generation(self, request, *, allow_test=False):
        invocation = super().invoke_writer_generation(request, allow_test=allow_test)
        invocation["verification"]["testOnly"] = False
        invocation["verification"]["productionEligible"] = True
        return invocation


class WriterGenerationTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "writer.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "test:writer-generation")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Bounded Writer")
        self.project_id = self.project["id"]
        self.ingest = self.story.ingest_text(self.project_id, BASE, "base.md")
        self.story.distill(self.project_id)
        self.scene = next(item for item in self.story.story_objects(self.project_id) if item["object_type"] == "scene")

        engine = WisdomEngine(self.db)
        analysis = engine.run({
            "projectId": self.project_id,
            "mode": "evaluate",
            "executionPath": "deterministic",
            "cardIds": ["NAR-009"],
            "intentStatement": "Increase waiting pressure without changing Mara's visual identity or resolving her silence.",
            "protectedInvariants": ["Mara keeps the red scarf."],
        }, actor_id="human:requester")
        self.transaction_id = analysis["revisionTransaction"]["transactionId"]
        self.accepted_proposal_id = analysis["proposalId"]
        engine.decide_proposal(
            analysis["proposalId"],
            "accept",
            "Accept the bounded Card-guided editorial action for branch-only implementation.",
            actor_id="human:creative-director",
        )

        self.artifacts = ContentArtifactStore(self.db, root / "artifacts")
        self.branches = BranchDiffStore(self.db, self.artifacts)
        self.previews = PatchPreviewStore(self.db, self.branches)
        self.base_ref = self._snapshot(BASE, "aref-writer-base", "branch-baseline")
        self.target_ref = self._snapshot(TARGET, "aref-writer-reference", "branch-candidate")
        patch_text = canonical_unified_diff(
            BASE, TARGET, self.ingest["contentDigest"], self.target_ref["artifact"]["digest"]
        )
        diff_ref = self.artifacts.put_text(
            self.project_id,
            patch_text,
            artifact_kind="manuscript-diff",
            media_type="text/x-diff",
            owner_type="project",
            owner_id=self.project_id,
            relation="branch-diff",
            reference_id="aref-writer-reference-diff",
            attributes={
                "baseArtifactDigest": self.ingest["contentDigest"],
                "targetArtifactDigest": self.target_ref["artifact"]["digest"],
                "changeSummary": "Add waiting pressure.",
            },
        )["reference"]
        self.branches.create_branch(
            self.project_id,
            "branch-writer-reference",
            "writer-reference",
            baseline_snapshot_reference_id=self.base_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
        )
        self.source_diff = self.branches.propose_diff(
            self.project_id,
            "branch-writer-reference",
            "diff-writer-reference",
            target_snapshot_reference_id=self.target_ref["referenceId"],
            diff_reference_id=diff_ref["referenceId"],
            expected_head_version_id=self.ingest["manuscriptVersionId"],
            expected_head_digest=self.ingest["contentDigest"],
            expected_parent_diff_id=None,
            scope=[{
                "scopeId": "scope-writer-scene",
                "baseStartOffset": 0,
                "baseEndOffset": len(BASE),
                "storyObjectIds": [self.scene["id"]],
            }],
            affected_story_object_ids=[self.scene["id"]],
            semantic_summary={
                "schemaVersion": SEMANTIC_SUMMARY_SCHEMA_VERSION,
                "summary": "Add waiting pressure.",
                "intent": "Give the wait a deadline.",
                "narrativeEffects": ["Waiting gains temporal pressure."],
                "continuityRisks": ["Preserve scarf and unanswered silence."],
            },
        )["diff"]
        preview_request = {
            "schemaVersion": CREATE_REQUEST_SCHEMA_VERSION,
            "proposalId": "preview-writer",
            "revisionId": "preview-writer-r1",
            "requestId": "preview-writer-request-r1",
            "idempotencyKey": "preview-writer-idempotency-r1",
            "branchId": self.source_diff["branchId"],
            "diffId": self.source_diff["diffId"],
            "expectedDiffRecordDigest": self.source_diff["recordDigest"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "title": "Bounded waiting pressure",
            "rationale": "Authorize only the exact inserted pressure span for writer alternatives.",
            "operations": self.previews.template(self.project_id, self.source_diff["diffId"])["operations"],
        }
        self.preview = self.previews.create(
            self.project_id, preview_request, actor_id="human:creative-director"
        )["preview"]

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def _snapshot(self, text, reference_id, relation):
        return self.artifacts.put_text(
            self.project_id,
            text,
            artifact_kind="manuscript-snapshot",
            media_type="text/markdown",
            owner_type="project",
            owner_id=self.project_id,
            relation=relation,
            reference_id=reference_id,
        )["reference"]

    def command(self, suffix="one", *, variants=2):
        scarf = "Mara wears a red scarf."
        scarf_start = BASE.index(scarf)
        silence = "Mara listens without answering."
        silence_start = BASE.index(silence)
        return {
            "schemaVersion": COMMAND_VERSION,
            "generationId": f"writer-generation-{suffix}",
            "requestId": f"writer-generation-request-{suffix}",
            "idempotencyKey": f"writer-generation-idempotency-{suffix}",
            "revisionTransactionId": self.transaction_id,
            "acceptedProposalId": self.accepted_proposal_id,
            "patchPreviewProposalId": self.preview["proposalId"],
            "patchPreviewRevisionId": self.preview["revision"]["revisionId"],
            "expectedPatchPreviewRecordDigest": self.preview["revision"]["recordDigest"],
            "expectedHeadVersionId": self.ingest["manuscriptVersionId"],
            "expectedHeadDigest": self.ingest["contentDigest"],
            "generationOperation": "modular-patch",
            "variantCount": variants,
            "intent": "Increase temporal pressure while preserving visual identity and unanswered silence.",
            "invariantBindings": [{
                "guardId": "invariant-red-scarf",
                "statement": "Mara keeps the red scarf.",
                "anchors": [{
                    "startOffset": scarf_start,
                    "endOffset": scarf_start + len(scarf),
                    "exactText": scarf,
                    "textDigest": digest_text(scarf),
                }],
            }],
            "intentionalAmbiguities": [{
                "guardId": "ambiguity-unanswered-silence",
                "description": "Why Mara refuses to answer remains intentionally unresolved.",
                "anchors": [{
                    "startOffset": silence_start,
                    "endOffset": silence_start + len(silence),
                    "exactText": silence,
                    "textDigest": digest_text(silence),
                }],
            }],
        }

    def store(self, behavior="valid"):
        provider = FixtureWriterProvider(behavior=behavior)
        return WriterGenerationStore(
            self.db,
            provider,
            artifact_store=self.artifacts,
            branch_store=self.branches,
            preview_store=self.previews,
        ), provider

    def test_verified_generation_creates_distinct_inert_branches_and_replays(self):
        store, provider = self.store()
        head_before = self.story.get_project(self.project_id)["current_manuscript_version_id"]
        result = store.generate(
            self.project_id, self.command(), actor_id="agent:writer-requester", allow_test=True
        )
        self.assertEqual("complete", result["state"])
        self.assertTrue(result["providerInvoked"])
        self.assertEqual(1, provider.calls)
        self.assertEqual(2, len(result["variants"]))
        self.assertEqual(2, len({item["branch"]["branchId"] for item in result["variants"]}))
        self.assertEqual(head_before, self.story.get_project(self.project_id)["current_manuscript_version_id"])
        for variant in result["variants"]:
            self.assertEqual("provider-model", variant["implementationParticipant"]["participantType"])
            self.assertEqual("not-invoked", variant["implementationParticipant"]["avatarParticipation"])
            self.assertTrue(variant["mechanicalValidation"]["outsideAllowedSpansUnchanged"])
            self.assertEqual("pending-independent-evaluation", variant["evaluation"]["state"])
            self.assertFalse(variant["authority"]["mergeAllowed"])
            candidate = self.artifacts.read_text(
                self.project_id, variant["branch"]["targetSnapshotReferenceId"]
            )
            self.assertIn("Mara wears a red scarf.", candidate)
            self.assertIn("Mara listens without answering.", candidate)
            self.assertNotEqual(BASE, candidate)
        replay = store.replay(self.project_id, self.command()["generationId"])
        self.assertTrue(replay["valid"], replay["failures"])
        repeated = store.generate(
            self.project_id, self.command(), actor_id="agent:writer-requester", allow_test=True
        )
        self.assertTrue(repeated["idempotentReplay"])
        self.assertFalse(repeated["providerInvoked"])
        self.assertEqual(1, provider.calls)

    def test_invalid_provider_guard_duplicate_and_stale_verification_append_nothing(self):
        for index, (behavior, code) in enumerate((
            ("fabricated-guard", "writer_generation_guard_evidence_invalid"),
            ("duplicate", "writer_generation_duplicate_variant"),
            ("unchanged", "writer_generation_no_change"),
            ("stale-verification", "writer_generation_verification_required"),
        ), start=1):
            with self.subTest(behavior=behavior):
                store, _ = self.store(behavior)
                with self.assertRaises(WriterGenerationError) as caught:
                    store.generate(
                        self.project_id,
                        self.command(f"adversarial-{index}"),
                        actor_id="agent:writer-requester",
                        allow_test=True,
                    )
                self.assertEqual(code, caught.exception.code)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM writer_generation_runs")["count"])
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM writer_generation_variants")["count"])

    def test_guard_coverage_overlap_unaccepted_and_stale_head_fail_closed(self):
        store, _ = self.store()
        missing = self.command("missing")
        missing["invariantBindings"] = []
        with self.assertRaises(WriterGenerationError) as caught:
            store.generate(self.project_id, missing, allow_test=True)
        self.assertEqual("writer_generation_guard_coverage_incomplete", caught.exception.code)

        overlap = self.command("overlap")
        selected = self.preview["exactDiff"]["changedSpans"][0]
        # The source edit is an insertion. An anchor that straddles its insertion point is forbidden.
        point = selected["baseStartOffset"]
        text = BASE[point - 2:point + 2]
        overlap["intentionalAmbiguities"][0]["anchors"] = [{
            "startOffset": point - 2,
            "endOffset": point + 2,
            "exactText": text,
            "textDigest": digest_text(text),
        }]
        with self.assertRaises(WriterGenerationError) as caught:
            store.generate(self.project_id, overlap, allow_test=True)
        self.assertEqual("writer_generation_guard_inside_editable_span", caught.exception.code)

        self.db.connection.execute(
            "UPDATE revision_transactions SET status='rejected' WHERE id=?", (self.transaction_id,)
        )
        self.db.connection.commit()
        with self.assertRaises(WriterGenerationError) as caught:
            store.generate(self.project_id, self.command("rejected"), allow_test=True)
        self.assertEqual("writer_generation_transaction_not_accepted", caught.exception.code)
        self.db.connection.execute(
            "UPDATE revision_transactions SET status='accepted' WHERE id=?", (self.transaction_id,)
        )
        self.db.connection.commit()
        self.story.ingest_text(self.project_id, BASE + "A later accepted coda.\n", "later.md")
        with self.assertRaises(WriterGenerationError) as caught:
            store.generate(self.project_id, self.command("stale"), allow_test=True)
        self.assertEqual("writer_generation_accepted_head_stale", caught.exception.code)

    def test_interrupted_materialization_is_visible_and_resumes_without_provider_reinvoke(self):
        store, provider = self.store()
        command = self.command("resume", variants=1)
        with patch.object(store, "_materialize_variants", side_effect=RuntimeError("simulated interruption")):
            with self.assertRaisesRegex(RuntimeError, "simulated interruption"):
                store.generate(self.project_id, command, allow_test=True)
        self.assertEqual(1, provider.calls)
        recovery = store.recover(self.project_id)
        self.assertEqual(1, recovery["incompleteOrInvalidCount"])
        resumed = store.generate(self.project_id, command, allow_test=True)
        self.assertEqual("complete", resumed["state"])
        self.assertFalse(resumed["providerInvoked"])
        self.assertEqual(1, provider.calls)
        self.assertTrue(store.replay(self.project_id, command["generationId"])["valid"])

    def test_append_only_rows_and_events_do_not_leak_prose(self):
        store, _ = self.store()
        result = store.generate(self.project_id, self.command("immutable", variants=1), allow_test=True)
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE writer_generation_variants SET variant_key='tampered' WHERE generation_id=?",
                (result["run"]["generationId"],),
            )
        self.db.connection.rollback()
        events = self.db.all(
            "SELECT payload_json FROM events WHERE correlation_id=?",
            (result["run"]["generationId"],),
        )
        self.assertTrue(events)
        for event in events:
            self.assertNotIn("red scarf", event["payload_json"])
            self.assertNotIn("hard dawn", event["payload_json"])
            self.assertNotIn("listens without answering", event["payload_json"])

    def test_api_cli_parity_auth_closed_queries_and_requester_truth(self):
        token = "writer-generation-surface-token"
        provider = ProductionFixtureWriterProvider()
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db.path,
            token=token,
            provider_registry=provider,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"

        def request(path, method="GET", body=None, *, auth=True):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            if auth:
                headers["Authorization"] = f"Bearer {token}"
            value = urllib.request.Request(base_url + path, data=data, method=method, headers=headers)
            with urllib.request.urlopen(value, timeout=10) as response:
                return json.loads(response.read())

        def error(path, method="GET", body=None, *, auth=True):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                request(path, method, body, auth=auth)
            return caught.exception.code, json.loads(caught.exception.read())

        def invoke_cli(*arguments):
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(["--db", str(self.db.path), *arguments])
            self.assertEqual(0, status)
            return json.loads(output.getvalue())

        try:
            project = self.project_id
            preview_id = self.preview["proposalId"]
            revision_id = self.preview["revision"]["revisionId"]
            query = urllib.parse.urlencode({
                "revisionTransactionId": self.transaction_id,
                "acceptedProposalId": self.accepted_proposal_id,
                "patchPreviewProposalId": preview_id,
                "patchPreviewRevisionId": revision_id,
            })
            api_template = request(f"/v1/projects/{project}/writer-generation-template?{query}")
            cli_template = invoke_cli(
                "writer-generation", "template", project, self.transaction_id,
                self.accepted_proposal_id, preview_id, revision_id,
            )
            self.assertEqual(api_template, cli_template)

            status, payload = error(f"/v1/projects/{project}/writer-generations", auth=False)
            self.assertEqual(401, status)
            self.assertEqual("authentication_required", payload["code"])
            status, payload = error(f"/v1/projects/{project}/writer-generations?leak=1")
            self.assertEqual(400, status)
            self.assertEqual("writer_generation_contract_invalid", payload["code"])
            status, payload = error(
                f"/v1/projects/{project}/writer-generations",
                "POST",
                {**self.command("spoofed"), "actorId": "avatar:spoofed"},
            )
            self.assertEqual(403, status)
            self.assertEqual("writer_generation_actor_truth_invalid", payload["code"])
            status, payload = error(f"/v1/projects/{project}/writer-generations/missing-generation")
            self.assertEqual(404, status)
            self.assertEqual("writer_generation_unknown", payload["code"])

            command = self.command("surface")
            generated = request(
                f"/v1/projects/{project}/writer-generations", "POST", command
            )
            self.assertEqual(1, provider.calls)
            self.assertEqual("requester:authenticated-api", generated["run"]["requester"]["actorId"])
            self.assertEqual("not-invoked", generated["run"]["implementationParticipant"]["avatarParticipation"])
            self.assertFalse(generated["authority"]["acceptedHeadMutationPerformed"])
            stored = {key: value for key, value in generated.items() if key not in {"idempotentReplay", "providerInvoked"}}
            self.assertEqual(
                stored,
                request(f"/v1/projects/{project}/writer-generations/{command['generationId']}"),
            )
            self.assertEqual(
                stored,
                invoke_cli("writer-generation", "show", project, command["generationId"]),
            )
            self.assertEqual(
                request(f"/v1/projects/{project}/writer-generations"),
                invoke_cli("writer-generation", "list", project),
            )
            self.assertEqual(
                request(f"/v1/projects/{project}/writer-generations/{command['generationId']}/replay"),
                invoke_cli("writer-generation", "replay", project, command["generationId"]),
            )
            self.assertEqual(
                request(f"/v1/projects/{project}/writer-generations/recover"),
                invoke_cli("writer-generation", "recover", project),
            )
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
