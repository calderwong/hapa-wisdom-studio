from __future__ import annotations

import hashlib
import json
import re
import subprocess
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class PartialMergeAcceptanceUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "partial-acceptance.js").read_text(
            encoding="utf-8"
        )
        cls.styles = (ROOT / "web" / "partial-acceptance.css").read_text(
            encoding="utf-8"
        )

    def test_changes_workbench_registers_one_accessible_three_stage_surface(self) -> None:
        self.assertEqual(1, self.html.count('href="/partial-acceptance.css"'))
        self.assertEqual(1, self.html.count('src="/partial-acceptance.js"'))
        for identifier in (
            "partial-acceptance-panel",
            "partial-acceptance-title",
            "partial-acceptance-recover",
            "partial-acceptance-refresh",
            "partial-acceptance-status",
            "partial-acceptance-list",
            "partial-acceptance-workbench",
            "partial-orphan-status",
            "partial-orphan-list",
        ):
            self.assertIn(f'id="{identifier}"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn('aria-busy="false"', self.html)
        self.assertIn('tabindex="-1"', self.html)
        for copy in (
            "First: materialize the exact subset as an inert derived candidate.",
            "Second: independently reassess that derived candidate",
            "Third: explicitly retry the already sealed human head decision.",
            "No stage inherits authority from the previous stage.",
        ):
            self.assertIn(copy, self.html)

    def test_reassessment_has_all_domains_and_no_implicit_pass(self) -> None:
        domains = (
            "character",
            "relationship",
            "world",
            "timeline",
            "inventory",
            "injury",
            "ability",
            "knowledge",
            "promise-open-loop",
            "causality",
            "canon-constraint",
        )
        declaration = re.search(
            r"const partialAcceptanceDomains = \[(.*?)\];",
            self.javascript,
            re.DOTALL,
        )
        self.assertIsNotNone(declaration)
        self.assertEqual(list(domains), re.findall(r"'([^']+)'", declaration.group(1)))
        for fragment in (
            "No issue observed",
            "Unresolved",
            "Conflict",
            "Preserved",
            "Unknown",
            "Violated",
            "NO DEFAULT PASS",
            "requires one explicit result; nothing defaults to pass",
            "Independent reassessment confirmation is required",
            "evidence-based rationale",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotRegex(
            self.javascript,
            re.compile(r"<input[^>]*\schecked(?:\s|=|>)", re.IGNORECASE),
        )
        self.assertIn("severity:'high'", self.javascript)
        self.assertIn("canonConstraints.every(item => item.status === 'preserved')", self.javascript)

    def test_materialization_template_and_retry_use_exact_closed_identities(self) -> None:
        for fragment in (
            "aggregate.projectId !== projectId",
            "aggregate.acceptanceId !== acceptanceId",
            "request.partialMergeRevisionId !== materialization.partialMerge.revisionId",
            "request.expectedRewriteRevisionRecordDigest !== materialization.rewrite.recordDigest",
            "request.expectedWriterVariantRecordDigest !== materialization.writer.recordDigest",
            "request.expectedSentinelRecordDigest !== materialization.sentinel.recordDigest",
            "request.derivedDiffId !== materialization.derivedCandidate.diffId",
            "request.expectedHeadDigest !== materialization.expectedHead.manuscriptDigest",
            "requestDigest !== materialization.request.requestDigest",
            "Recovered acceptance request does not reproduce the exact sealed request digest.",
            "exact already sealed accept decision",
        ):
            self.assertIn(fragment, self.javascript)
        for schema_version in (
            "hapa.partial-merge-acceptance-request.v1",
            "hapa.partial-merge-materialization.v1",
            "hapa.partial-merge-acceptance-view.v2",
            "hapa.partial-merge-acceptance.v2",
            "hapa.partial-merge-derived-sentinel-template.v1",
            "hapa.partial-merge-derived-sentinel-command.v1",
            "hapa.partial-merge-derived-sentinel-revision.v1",
        ):
            self.assertIn(schema_version, self.javascript)
        self.assertIn("human:authenticated-operator", self.javascript)

    def test_authority_and_tool_audit_replays_are_exact_and_fail_closed(self) -> None:
        for fragment in (
            "partialAcceptanceExact(materialization.authority, partialMaterializationAuthority",
            "partialAcceptanceExact(revision.authority, partialDerivedSentinelAuthority",
            "partialAcceptanceExact(acceptance.authority, partialAcceptedHeadAuthority",
            "partialAcceptanceExact(disposition.authority, partialOrphanDispositionAuthority",
            "scope:'revision-branch', action:'branch'",
            "scope:'revision-branch', action:'propose'",
            "scope:'accepted-head', action:'merge'",
            "record.exactTarget?.projectId !== expected.projectId",
            "record.exactTarget.expectedStateDigest !== expected.expectedStateDigest",
            "record.bodyPersisted !== false",
            "record.externalMutationPerformed !== false",
            "failed browser-side digest verification",
        ):
            self.assertIn(fragment, self.javascript)
        for authority_fact in (
            "derivedCandidateSentinelClaimed: false",
            "producerSelfCertificationAllowed: false",
            "acceptedHeadMutationPerformed: true",
            "cardExperienceMutationPerformed: false",
            "providerInvocationPerformed: false",
            "avatarParticipation: 'not-invoked'",
            "cleanupPerformed: false",
            "artifactDeletionPerformed: false",
            "branchDeletionPerformed: false",
        ):
            self.assertIn(authority_fact, self.javascript)

    def test_evidence_replays_exact_unicode_spans_and_derived_artifact(self) -> None:
        for fragment in (
            "?revision=${encodeURIComponent(materialization.partialMerge.revisionId)}",
            "/content?representation=text",
            "artifact.referenceId !== materialization.derivedCandidate.targetSnapshotReferenceId",
            "artifact.artifactDigest !== materialization.derivedCandidate.targetDigest",
            "artifact.content !== partial.projectedCandidate.projectedTargetText",
            "[...String(value || '')].length",
            "const targetStart = item.baseStartOffset + delta",
            "item.beforeDigest",
            "item.afterDigest",
            "sourceOperationIds:evidence.operationIds",
            "anchorEnd - anchorStart > 2048",
        ):
            self.assertIn(fragment, self.javascript)

    def test_recovery_replay_and_orphan_disposition_are_read_only_or_preserve_only(self) -> None:
        for route in (
            "/partial-merge-acceptances/recovery",
            "/partial-merge-acceptances/orphans",
            "/partial-merge-acceptances/orphans/dispositions",
            "/derived-sentinel-replay",
            "/replay",
        ):
            self.assertIn(route, self.javascript)
        for fragment in (
            "recovery.repairPerformed !== false",
            "recovery.writePerformed !== false",
            "scan.writePerformed !== false",
            "action:'preserve-inert'",
            "orphan.acceptedHeadMutationObserved !== false",
            "No cleanup, deletion, adoption",
            "Perform no cleanup, deletion, adoption, accepted-head, Story-state, canon, or external mutation.",
        ):
            self.assertIn(fragment, self.javascript)
        post_lines = [
            line for line in self.javascript.splitlines() if "method:'POST'" in line
        ]
        self.assertEqual(3, len(post_lines))
        self.assertTrue(any("/acceptances" in line for line in post_lines))
        self.assertTrue(any("/derived-sentinels" in line for line in post_lines))
        self.assertTrue(any("/orphans/dispositions" in line for line in post_lines))
        for forbidden in (
            "/providers",
            "/avatar-executor",
            "/story-objects/",
            "method:'DELETE'",
            "method:'PUT'",
            "method:'PATCH'",
        ):
            self.assertNotIn(forbidden, self.javascript)

    def test_neoblade_surface_is_responsive_reduced_motion_and_truth_redundant(self) -> None:
        for selector in (
            ".partial-acceptance-panel",
            ".partial-acceptance-row",
            ".partial-acceptance-workbench",
            ".partial-acceptance-source-card",
            ".partial-acceptance-stage",
            ".partial-derived-choice",
            ".partial-orphan-card",
        ):
            self.assertIn(selector, self.styles)
        self.assertIn("@media (max-width:1050px)", self.styles)
        self.assertIn("@media (max-width:720px)", self.styles)
        self.assertIn("@media (prefers-reduced-motion: reduce)", self.styles)
        self.assertIn("font-family:var(--mono)", self.styles)
        self.assertIn("data-variant=\"notch\"", self.styles)
        completed = subprocess.run(
            ["node", "--check", str(ROOT / "web" / "partial-acceptance.js")],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)

    def test_browser_canonical_digest_and_exact_comparison_are_adversarial(self) -> None:
        fixture = {"z": "café 🧋", "a": {"ok": True, "values": [1, None, "é"]}}
        fixture_json = json.dumps(fixture, ensure_ascii=False, separators=(",", ":"))
        harness = f"""
const fs = require('fs');
const vm = require('vm');
const {{TextEncoder}} = require('util');
const context = {{
  document: {{addEventListener() {{}}}},
  console,
  TextEncoder,
  crypto: require('crypto').webcrypto,
}};
vm.createContext(context);
vm.runInContext(fs.readFileSync({json.dumps(str(ROOT / 'web' / 'partial-acceptance.js'))}, 'utf8'), context);
vm.runInContext(`(async () => {{
  partialAcceptanceExact({{b:2,a:1}}, {{a:1,b:2}}, 'order');
  let mismatchBlocked = false;
  let authoritySupersetBlocked = false;
  try {{ partialAcceptanceExact({{projectId:'wrong'}}, {{projectId:'right'}}, 'project'); }}
  catch (error) {{ mismatchBlocked = /exact closed contract/.test(error.message); }}
  try {{ partialAcceptanceExact({{proposalOnly:true, extra:true}}, {{proposalOnly:true}}, 'authority'); }}
  catch (error) {{ authoritySupersetBlocked = /exact closed contract/.test(error.message); }}
  return {{
    mismatchBlocked,
    authoritySupersetBlocked,
    digest: await partialAcceptanceDocumentDigest({fixture_json}),
    domainCount: partialAcceptanceDomains.length,
  }};
}})()`, context).then(result => process.stdout.write(JSON.stringify(result)));
"""
        completed = subprocess.run(
            ["node", "-e", harness],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(0, completed.returncode, completed.stderr)
        result = json.loads(completed.stdout)
        self.assertTrue(result["mismatchBlocked"])
        self.assertTrue(result["authoritySupersetBlocked"])
        self.assertEqual(11, result["domainCount"])
        canonical = json.dumps(
            fixture, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )
        self.assertEqual(
            hashlib.sha256(canonical.encode("utf-8")).hexdigest(), result["digest"]
        )

    def test_manifest_and_docs_register_ui_api_cli_parity(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        plane = manifest["partialMergeAcceptancePlane"]
        self.assertIn("Changes workbench", plane["surfaceParity"])
        self.assertIn("all eleven domains", plane["surfaceParity"])
        self.assertIn("fail closed", plane["surfaceParity"])
        self.assertIn("UI/API/CLI parity", plane["service"])
        for document in ("docs/API_CLI_UI.md", "docs/PARTIAL_MERGE.md"):
            text = (ROOT / document).read_text(encoding="utf-8")
            for phrase in (
                "Materialize exact subset",
                "independent reassessment",
                "preserve-inert",
                "eleven",
            ):
                self.assertIn(phrase.lower(), text.lower(), document)


if __name__ == "__main__":
    unittest.main()
