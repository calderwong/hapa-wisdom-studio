from __future__ import annotations

import copy
import hashlib
import importlib.util
import io
import json
import sqlite3
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio.branch_diff import BranchDiffError
from hapa_wisdom_studio import cli
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.continuity_sentinel import (
    COMMAND_VERSION,
    DOMAINS,
    ContinuitySentinelError,
    ContinuitySentinelStore,
    validate_continuity_sentinel_command,
)
from hapa_wisdom_studio.db import json_dump
from hapa_wisdom_studio.rewrite_variant_store import (
    CREATE_VERSION as REWRITE_CREATE_VERSION,
    REVISION_REQUEST_VERSION as REWRITE_REVISION_REQUEST_VERSION,
    RewriteVariantStore,
)
from hapa_wisdom_studio.server import WisdomHTTPServer


def _writer_fixture_module():
    path = Path(__file__).with_name("test_writer_generation.py")
    spec = importlib.util.spec_from_file_location("continuity_sentinel_writer_fixture", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class ContinuitySentinelTests(unittest.TestCase):
    def setUp(self) -> None:
        module = _writer_fixture_module()
        self.fixture = module.WriterGenerationTests(
            "test_verified_generation_creates_distinct_inert_branches_and_replays"
        )
        self.fixture.setUp()
        writer, _ = self.fixture.store()
        generated = writer.generate(
            self.fixture.project_id,
            self.fixture.command("continuity-sentinel", variants=1),
            actor_id="agent:writer-requester",
            allow_test=True,
        )
        self.variant = generated["variants"][0]
        self.store = ContinuitySentinelStore(
            self.fixture.db,
            self.fixture.artifacts,
            self.fixture.branches,
            self.fixture.previews,
        )
        self.template = self.store.template(
            self.fixture.project_id, self.variant["variantId"]
        )

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def command(
        self,
        suffix: str = "one",
        *,
        critical_unknown: bool = False,
        parent: dict | None = None,
    ) -> dict:
        base = self.fixture.db.one(
            "SELECT content FROM manuscript_versions WHERE id=?",
            (self.fixture.ingest["manuscriptVersionId"],),
        )["content"]
        candidate = self.fixture.artifacts.read_text(
            self.fixture.project_id,
            self.variant["branch"]["targetSnapshotReferenceId"],
        )
        operation = self.variant["allowedChanges"][0]
        base_point = operation["permission"]["baseStartOffset"]
        candidate_point = operation["result"]["targetStartOffset"]
        base_start = max(0, base_point - 48)
        base_end = min(len(base), max(base_start + 1, base_point + 48))
        candidate_start = max(0, candidate_point - 48)
        candidate_end = min(
            len(candidate), max(candidate_start + 1, candidate_point + 48)
        )
        base_exact = base[base_start:base_end]
        candidate_exact = candidate[candidate_start:candidate_end]
        evidence = [
            {
                "evidenceId": "evidence-accepted-scarf",
                "sourceKind": "accepted-base",
                "startOffset": base_start,
                "endOffset": base_end,
                "exactText": base_exact,
                "textDigest": digest_text(base_exact),
                "role": "before-state",
            },
            {
                "evidenceId": "evidence-candidate-scarf",
                "sourceKind": "writer-variant",
                "startOffset": candidate_start,
                "endOffset": candidate_end,
                "exactText": candidate_exact,
                "textDigest": digest_text(candidate_exact),
                "role": "after-state",
            },
        ]
        unknowns = []
        if critical_unknown:
            unknowns.append({
                "unknownId": "unknown-causal-consequence",
                "domain": "causality",
                "stateKey": "causality:waiting-pressure:consequence",
                "question": "Does the new deadline alter the cause of Mara's refusal?",
                "severity": "critical",
                "evidenceIds": ["evidence-accepted-scarf", "evidence-candidate-scarf"],
                "sourceOperationIds": self.template["sourceOperationIds"],
                "dependentStateKeys": [],
                "rationale": "The exact candidate raises pressure but does not settle the causal dependency.",
            })
        constraints = [
            {
                "constraintId": item["constraintId"],
                "statement": item["statement"],
                "criticality": item["criticality"],
                "status": "preserved",
                "authority": item["authority"],
                "evidenceIds": ["evidence-accepted-scarf", "evidence-candidate-scarf"],
                "changeIds": [],
                "rationale": "The exact red-scarf statement is unchanged in the candidate.",
            }
            for item in self.template["requiredCanonConstraints"]
        ]
        assessments = []
        for domain in DOMAINS:
            domain_unknowns = [
                item["unknownId"] for item in unknowns if item["domain"] == domain
            ]
            assessments.append({
                "domain": domain,
                "state": "unknown" if domain_unknowns else "no-change-observed",
                "changeIds": [],
                "unknownIds": domain_unknowns,
                "conflictIds": [],
                "evidenceIds": ["evidence-accepted-scarf", "evidence-candidate-scarf"],
                "sourceOperationIds": self.template["sourceOperationIds"],
                "rationale": (
                    "A critical causal consequence remains unresolved."
                    if domain_unknowns
                    else f"Compared exact bound evidence for {domain}; no state transition was observed."
                ),
            })
        return {
            "schemaVersion": COMMAND_VERSION,
            "sentinelId": "continuity-sentinel-main",
            "revisionId": f"continuity-sentinel-main-{suffix}",
            "requestId": f"continuity-sentinel-request-{suffix}",
            "idempotencyKey": f"continuity-sentinel-idempotency-{suffix}",
            "writerVariantId": self.variant["variantId"],
            "expectedWriterVariantRecordDigest": self.variant["recordDigest"],
            "expectedConstitutionDigest": self.template["expectedConstitutionDigest"],
            "expectedParentRevisionId": parent["revisionId"] if parent else None,
            "expectedParentRevisionDigest": parent["recordDigest"] if parent else None,
            "analysis": {
                "summary": "Explicit post-generation comparison across all Sentinel state domains.",
                "evidenceAnchors": evidence,
                "candidateChanges": [],
                "unknowns": unknowns,
                "conflicts": [],
                "canonConstraints": constraints,
                "propagationEdges": [],
                "domainAssessments": assessments,
            },
        }

    def test_template_binds_exact_writer_preview_transaction_cards_and_base(self) -> None:
        source = self.template["sourceBinding"]
        self.assertEqual(self.variant["variantId"], source["writerVariant"]["variantId"])
        self.assertEqual(self.variant["recordDigest"], source["writerVariant"]["recordDigest"])
        self.assertEqual(self.variant["branch"]["diffId"], source["branchDiff"]["diffId"])
        self.assertEqual(
            self.variant["sourceBinding"]["patchPreviewRevisionId"],
            source["patchPreview"]["revisionId"],
        )
        self.assertEqual(self.fixture.transaction_id, source["revisionTransaction"]["transactionId"])
        self.assertEqual(self.fixture.ingest["manuscriptVersionId"], source["acceptedBase"]["manuscriptVersionId"])
        self.assertEqual(1, len(source["cardRuns"]))
        self.assertEqual("not-invoked", self.template["authority"]["avatarParticipation"])
        self.assertEqual(list(DOMAINS), self.template["requiredDomains"])
        self.assertEqual(1, len(self.template["requiredCanonConstraints"]))

    def test_pass_is_append_only_replayable_and_unlocks_only_separate_human_acceptance(self) -> None:
        command = self.command()
        before_head = self.fixture.story.get_project(self.fixture.project_id)[
            "current_manuscript_version_id"
        ]
        result = self.store.append(
            self.fixture.project_id, command, actor_id="agent:continuity-reviewer"
        )
        revision = result["revision"]
        self.assertTrue(revision["verdict"]["mergeEligible"])
        self.assertEqual(
            "eligible-for-separate-human-merge-review",
            revision["verdict"]["mergeEligibility"],
        )
        self.assertEqual(before_head, self.fixture.story.get_project(self.fixture.project_id)["current_manuscript_version_id"])
        self.assertFalse(revision["authority"]["acceptedHeadMutationPerformed"])
        self.assertFalse(revision["authority"]["storyStateMutationPerformed"])
        self.assertEqual("not-invoked", revision["reasoningParticipant"]["avatarParticipation"])
        replay = self.store.replay(self.fixture.project_id, command["sentinelId"])
        self.assertTrue(replay["valid"], replay["failures"])
        listed = self.store.list(self.fixture.project_id)
        self.assertTrue(listed["bodyFree"])
        self.assertNotIn("analysis", listed["items"][0])
        repeated = self.store.append(
            self.fixture.project_id, command, actor_id="agent:continuity-reviewer"
        )
        self.assertTrue(repeated["idempotentReplay"])
        accepted = self.fixture.branches.decide_head(
            self.fixture.project_id,
            "decision-after-sentinel",
            "branch-diff",
            self.variant["branch"]["diffId"],
            "accept",
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            rationale="A human accepts only after the independent Sentinel pass.",
            actor_id="human:creative-director",
        )
        self.assertTrue(accepted["decision"]["authority"]["acceptedHeadMutationPerformed"])

    def test_original_writer_diff_stays_eligible_after_rollback_pointer_returns_to_it(self) -> None:
        self.store.append(
            self.fixture.project_id,
            self.command("rewrite-rollback-control"),
            actor_id="agent:continuity-reviewer",
        )
        writer, _ = self.fixture.store()
        rewrite = RewriteVariantStore(self.fixture.db, writer)
        generation = self.fixture.db.one(
            "SELECT record_digest FROM writer_generation_runs WHERE generation_id=?",
            (self.variant["generationId"],),
        )
        captured = rewrite.capture(
            self.fixture.project_id,
            {
                "schemaVersion": REWRITE_CREATE_VERSION,
                "rewriteVariantId": "rewrite-variant-sentinel-positive-control",
                "sourceWriterVariantId": self.variant["variantId"],
                "expectedWriterVariantRecordDigest": self.variant["recordDigest"],
                "expectedGenerationRecordDigest": generation["record_digest"],
                "modeReceipt": None,
                "idempotencyKey": "rewrite-sentinel-positive-control",
            },
            actor_id="requester:editor",
        )
        initial = captured["currentRevision"]
        edited = rewrite.revise(
            self.fixture.project_id,
            captured["rewriteVariant"]["rewriteVariantId"],
            {
                "schemaVersion": REWRITE_REVISION_REQUEST_VERSION,
                "revisionId": "rewrite-revision-sentinel-positive-edit",
                "parentRevisionId": initial["revisionId"],
                "expectedParentRecordDigest": initial["recordDigest"],
                "idempotencyKey": "rewrite-sentinel-positive-edit",
                "action": "edit",
                "title": "An inert requester alternative",
                "summary": "Create a distinct editorial diff before returning to the source Writer candidate.",
                "slotEdits": [{
                    "spanOrdinal": item["spanOrdinal"],
                    "operationId": item["operationId"],
                    "replacementText": item["replacementText"] + " under watch",
                    "rationale": "Keep the edit within the exact source slot.",
                } for item in initial["slotEdits"]],
                "rollbackTarget": None,
            },
            actor_id="requester:editor",
        )["currentRevision"]
        rolled_back = rewrite.revise(
            self.fixture.project_id,
            captured["rewriteVariant"]["rewriteVariantId"],
            {
                "schemaVersion": REWRITE_REVISION_REQUEST_VERSION,
                "revisionId": "rewrite-revision-sentinel-positive-rollback",
                "parentRevisionId": edited["revisionId"],
                "expectedParentRecordDigest": edited["recordDigest"],
                "idempotencyKey": "rewrite-sentinel-positive-rollback",
                "action": "rollback",
                "title": "Return to the original Writer candidate",
                "summary": "Append only a pointer to the already reviewed Writer diff.",
                "slotEdits": [],
                "rollbackTarget": {
                    "revisionId": initial["revisionId"],
                    "recordDigest": initial["recordDigest"],
                },
            },
            actor_id="requester:editor",
        )["currentRevision"]
        self.assertEqual(initial["candidate"], rolled_back["candidate"])
        accepted = self.fixture.branches.decide_head(
            self.fixture.project_id,
            "decision-original-writer-after-rollback-pointer",
            "branch-diff",
            self.variant["branch"]["diffId"],
            "accept",
            expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
            expected_head_digest=self.fixture.ingest["contentDigest"],
            rationale="Accept the exact Writer candidate after its current Sentinel pass.",
            actor_id="human:creative-director",
        )
        decision = accepted["decision"]
        self.assertTrue(decision["authority"]["acceptedHeadMutationPerformed"])
        authority = self.fixture.branches.tool_authority.replay(
            decision["toolAuthority"]["recordId"],
            project_id=self.fixture.project_id,
        )
        self.assertTrue(authority["valid"])
        self.assertEqual("allow", authority["record"]["decision"])
        self.assertEqual(
            decision["toolAuthority"]["targetDigest"],
            authority["record"]["targetDigest"],
        )
        lineage = self.fixture.db.one(
            """SELECT payload_json FROM revision_branch_lineage_events
               WHERE aggregate_id=? AND event_type='head-decision'""",
            (decision["decisionId"],),
        )
        self.assertEqual(
            decision["toolAuthority"]["recordId"],
            json.loads(lineage["payload_json"])["toolAuthorityRecordId"],
        )
        self.assertTrue(
            self.fixture.branches.replay_decision(
                self.fixture.project_id, decision["decisionId"]
            )["valid"]
        )

    def test_critical_unknown_blocks_then_full_revision_can_resolve(self) -> None:
        blocked = self.store.append(
            self.fixture.project_id,
            self.command("r1", critical_unknown=True),
            actor_id="agent:continuity-reviewer",
        )["revision"]
        self.assertFalse(blocked["verdict"]["mergeEligible"])
        self.assertIn(
            "critical-unknown", [item["code"] for item in blocked["verdict"]["blockers"]]
        )
        with self.assertRaises(BranchDiffError) as caught:
            self.fixture.branches.decide_head(
                self.fixture.project_id,
                "decision-blocked-sentinel",
                "branch-diff",
                self.variant["branch"]["diffId"],
                "accept",
                expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
                expected_head_digest=self.fixture.ingest["contentDigest"],
                rationale="This must remain blocked.",
                actor_id="human:creative-director",
            )
        self.assertEqual("branch_diff_continuity_sentinel_invalid", caught.exception.code)
        resolved = self.store.append(
            self.fixture.project_id,
            self.command("r2", parent=blocked),
            actor_id="agent:continuity-reviewer",
        )["revision"]
        self.assertTrue(resolved["verdict"]["mergeEligible"])
        self.assertEqual(2, resolved["revisionNumber"])
        item = self.store.get(self.fixture.project_id, resolved["sentinelId"])
        self.assertEqual(2, len(item["history"]))
        with self.assertRaises(sqlite3.IntegrityError):
            self.fixture.db.connection.execute(
                "UPDATE continuity_sentinel_revisions SET merge_eligible=0 WHERE revision_id=?",
                (resolved["revisionId"],),
            )

    def test_acceptance_replays_derived_verdict_instead_of_trusting_a_resealed_pass_flag(self) -> None:
        blocked = self.store.append(
            self.fixture.project_id,
            self.command("resealed", critical_unknown=True),
            actor_id="agent:continuity-reviewer",
        )["revision"]
        corrupted = copy.deepcopy(blocked)
        corrupted["verdict"]["blockers"] = []
        corrupted["verdict"]["mergeEligibility"] = (
            "eligible-for-separate-human-merge-review"
        )
        corrupted["verdict"]["mergeEligible"] = True
        corrupted["recordDigest"] = hashlib.sha256(
            json_dump({
                key: value
                for key, value in corrupted.items()
                if key != "recordDigest"
            }).encode("utf-8")
        ).hexdigest()
        self.fixture.db.connection.execute(
            "DROP TRIGGER continuity_sentinel_revisions_no_update"
        )
        self.fixture.db.connection.execute(
            """UPDATE continuity_sentinel_revisions
               SET record_json=?,record_digest=?,merge_eligible=1
               WHERE revision_id=?""",
            (
                json_dump(corrupted),
                corrupted["recordDigest"],
                corrupted["revisionId"],
            ),
        )
        self.fixture.db.connection.commit()
        with self.assertRaises(BranchDiffError) as caught:
            self.fixture.branches.decide_head(
                self.fixture.project_id,
                "decision-resealed-sentinel",
                "branch-diff",
                self.variant["branch"]["diffId"],
                "accept",
                expected_head_version_id=self.fixture.ingest["manuscriptVersionId"],
                expected_head_digest=self.fixture.ingest["contentDigest"],
                rationale="A re-sealed pass flag must not bypass trusted replay.",
                actor_id="human:creative-director",
            )
        self.assertEqual(
            "branch_diff_continuity_sentinel_invalid",
            caught.exception.code,
        )

    def test_closed_contract_rejects_missing_domain_fabricated_evidence_and_operation_gap(self) -> None:
        missing_domain = self.command("missing-domain")
        missing_domain["analysis"]["domainAssessments"].pop()
        with self.assertRaises(ContinuitySentinelError) as caught:
            validate_continuity_sentinel_command(missing_domain)
        self.assertEqual("continuity_sentinel_contract_invalid", caught.exception.code)

        fabricated = self.command("fabricated")
        fabricated["analysis"]["evidenceAnchors"][1]["startOffset"] += 1
        fabricated["analysis"]["evidenceAnchors"][1]["endOffset"] += 1
        with self.assertRaises(ContinuitySentinelError) as caught:
            self.store.append(self.fixture.project_id, fabricated)
        self.assertEqual("continuity_sentinel_evidence_invalid", caught.exception.code)

        operation_gap = self.command("operation-gap")
        for assessment in operation_gap["analysis"]["domainAssessments"]:
            assessment["sourceOperationIds"] = []
        with self.assertRaises(ContinuitySentinelError) as caught:
            self.store.append(self.fixture.project_id, operation_gap)
        self.assertEqual("continuity_sentinel_operation_coverage_incomplete", caught.exception.code)

        operation_evidence_gap = self.command("operation-evidence-gap")
        base = self.fixture.db.one(
            "SELECT content FROM manuscript_versions WHERE id=?",
            (self.fixture.ingest["manuscriptVersionId"],),
        )["content"]
        candidate = self.fixture.artifacts.read_text(
            self.fixture.project_id,
            self.variant["branch"]["targetSnapshotReferenceId"],
        )
        stable = "Mara wears a red scarf."
        for anchor, text in zip(
            operation_evidence_gap["analysis"]["evidenceAnchors"],
            (base, candidate),
        ):
            start = text.index(stable)
            anchor.update({
                "startOffset": start,
                "endOffset": start + len(stable),
                "exactText": stable,
                "textDigest": digest_text(stable),
            })
        with self.assertRaises(ContinuitySentinelError) as caught:
            self.store.append(self.fixture.project_id, operation_evidence_gap)
        self.assertEqual(
            "continuity_sentinel_operation_evidence_incomplete",
            caught.exception.code,
        )
        self.assertEqual(
            0,
            self.fixture.db.one("SELECT COUNT(*) AS count FROM continuity_sentinel_revisions")["count"],
        )

    def test_all_domains_support_explicit_candidate_state_propagation(self) -> None:
        command = self.command("propagation")
        evidence_ids = ["evidence-accepted-scarf", "evidence-candidate-scarf"]
        changes = []
        edges = []
        keys = [f"{domain}:mara:observed-state" for domain in DOMAINS]
        for index, (domain, state_key) in enumerate(zip(DOMAINS, keys), start=1):
            dependent = [keys[index]] if index < len(keys) else []
            change_id = f"change-{index:02d}-{domain}"
            changes.append({
                "changeId": change_id,
                "domain": domain,
                "stateKey": state_key,
                "subjectIds": ["character:mara"],
                "changeType": "modify",
                "intentionality": "inferred",
                "before": {"kind": "unknown"},
                "after": {"kind": "status", "status": "candidate-observed"},
                "evidenceIds": evidence_ids,
                "sourceOperationIds": self.template["sourceOperationIds"],
                "dependentStateKeys": dependent,
                "confidence": 0.7,
                "rationale": f"The exact Writer operation proposes a modular {domain} state implication.",
            })
            if dependent:
                edges.append({
                    "edgeId": f"edge-{index:02d}",
                    "fromStateKey": state_key,
                    "toStateKey": dependent[0],
                    "relation": "causes",
                    "changeIds": [change_id],
                    "evidenceIds": evidence_ids,
                    "rationale": "The downstream proposal is explicit and remains non-canon.",
                })
        command["analysis"]["candidateChanges"] = changes
        command["analysis"]["propagationEdges"] = edges
        for assessment, change in zip(command["analysis"]["domainAssessments"], changes):
            assessment["state"] = "candidate-change"
            assessment["changeIds"] = [change["changeId"]]
            assessment["rationale"] = "This domain has one explicit candidate-state transition."
        revision = self.store.append(
            self.fixture.project_id,
            command,
            actor_id="agent:continuity-reviewer",
        )["revision"]
        self.assertTrue(revision["verdict"]["mergeEligible"])
        self.assertEqual(11, len(revision["analysis"]["candidateChanges"]))
        self.assertEqual(10, len(revision["analysis"]["propagationEdges"]))
        self.assertEqual(0, revision["verdict"]["counts"]["orphanPropagation"])
        self.assertEqual(list(DOMAINS), [item["domain"] for item in revision["analysis"]["candidateChanges"]])

    def test_historical_replay_survives_constitution_change_but_new_append_is_stale(self) -> None:
        revision = self.store.append(
            self.fixture.project_id, self.command("history"), actor_id="human:editor"
        )["revision"]
        self.fixture.story.update_constitution(
            self.fixture.project_id,
            {"canonConstraints": ["Mara cannot leave the harbor before dawn."]},
            actor_id="human:author",
        )
        historical = self.store.get(self.fixture.project_id, revision["sentinelId"])
        self.assertTrue(historical["sourceStale"])
        replay = self.store.replay(self.fixture.project_id, revision["sentinelId"])
        self.assertTrue(replay["valid"], replay["failures"])
        recovery = self.store.recover(self.fixture.project_id)
        self.assertEqual(1, recovery["validCount"])
        stale_append = self.command("stale", parent=revision)
        with self.assertRaises(ContinuitySentinelError) as caught:
            self.store.append(self.fixture.project_id, stale_append)
        self.assertEqual("continuity_sentinel_constitution_stale", caught.exception.code)
        with self.assertRaises(ContinuitySentinelError) as caught:
            self.store.recover("project-does-not-exist")
        self.assertEqual("continuity_sentinel_project_unknown", caught.exception.code)
        self.assertEqual(404, caught.exception.status)

    def test_api_cli_parity_auth_closed_queries_and_actor_truth(self) -> None:
        token = "continuity-sentinel-surface-token"
        server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.fixture.db.path,
            token=token,
        )
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        base_url = f"http://127.0.0.1:{server.server_address[1]}"

        def request(path, method="GET", body=None, *, auth=True):
            data = json.dumps(body).encode("utf-8") if body is not None else None
            headers = {"Content-Type": "application/json"}
            if auth:
                headers["Authorization"] = f"Bearer {token}"
            value = urllib.request.Request(
                base_url + path, data=data, method=method, headers=headers
            )
            with urllib.request.urlopen(value, timeout=10) as response:
                return json.loads(response.read())

        def error(path, method="GET", body=None, *, auth=True):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                request(path, method, body, auth=auth)
            return caught.exception.code, json.loads(caught.exception.read())

        def invoke_cli(*arguments):
            output = io.StringIO()
            with redirect_stdout(output):
                status = cli.main(["--db", str(self.fixture.db.path), *arguments])
            self.assertEqual(0, status)
            return json.loads(output.getvalue())

        try:
            project = self.fixture.project_id
            variant_id = self.variant["variantId"]
            query = urllib.parse.urlencode({"writerVariantId": variant_id})
            api_template = request(
                f"/v1/projects/{project}/continuity-sentinel-template?{query}"
            )
            cli_template = invoke_cli(
                "continuity-sentinel", "template", project, variant_id
            )
            self.assertEqual(api_template, cli_template)

            status, payload = error(
                f"/v1/projects/{project}/continuity-sentinels", auth=False
            )
            self.assertEqual(401, status)
            self.assertEqual("authentication_required", payload["code"])
            status, payload = error(
                f"/v1/projects/{project}/continuity-sentinels?unsupported=1"
            )
            self.assertEqual(400, status)
            self.assertEqual("continuity_sentinel_contract_invalid", payload["code"])
            status, payload = error(
                f"/v1/projects/{project}/continuity-sentinel-template"
            )
            self.assertEqual(400, status)
            self.assertEqual("continuity_sentinel_contract_invalid", payload["code"])

            command = self.command("surface")
            appended = request(
                f"/v1/projects/{project}/continuity-sentinels",
                "POST",
                command,
            )
            revision = appended["revision"]
            self.assertEqual(
                "requester:authenticated-api",
                revision["reasoningParticipant"]["actorId"],
            )
            self.assertEqual(
                "not-invoked", revision["reasoningParticipant"]["avatarParticipation"]
            )
            self.assertFalse(revision["authority"]["storyStateMutationPerformed"])
            sentinel_id = command["sentinelId"]
            self.assertEqual(
                request(f"/v1/projects/{project}/continuity-sentinels/{sentinel_id}"),
                invoke_cli("continuity-sentinel", "show", project, sentinel_id),
            )
            self.assertEqual(
                request(f"/v1/projects/{project}/continuity-sentinels"),
                invoke_cli("continuity-sentinel", "list", project),
            )
            self.assertEqual(
                request(
                    f"/v1/projects/{project}/continuity-sentinels/{sentinel_id}/replay"
                ),
                invoke_cli("continuity-sentinel", "replay", project, sentinel_id),
            )
            self.assertEqual(
                request(f"/v1/projects/{project}/continuity-sentinels/recover"),
                invoke_cli("continuity-sentinel", "recover", project),
            )
            historical = request(
                f"/v1/projects/{project}/continuity-sentinels/{sentinel_id}?"
                + urllib.parse.urlencode({"revisionId": revision["revisionId"]})
            )
            self.assertEqual(revision["revisionId"], historical["revision"]["revisionId"])
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
