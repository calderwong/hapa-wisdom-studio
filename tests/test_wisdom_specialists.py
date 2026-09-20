from __future__ import annotations

import io
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.card_governance import CASE_APPEND_SCHEMA_VERSION, CardGovernanceService
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.wisdom_candidates import PROPOSAL_REQUEST_SCHEMA_VERSION, WisdomCandidateStore
from hapa_wisdom_studio.wisdom_specialists import WisdomSpecialistWorkbench
from tests import test_temporal_model as temporal_test


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
TOKEN = "wisdom-specialist-test-token"
NOW = "2026-09-20T12:00:00Z"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64


class WisdomSpecialistTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        with Database(self.db_path) as db:
            CardCatalog(db).import_csv(CATALOG)
            studio = StoryStudio(db)
            project = studio.create_project("Wisdom specialist fixture")
            self.project_id = project["id"]
            studio.ingest_text(
                self.project_id,
                "# Cause\nA warning sounds.\n\n# Effect\nThe crew closes the gate.",
                "specialist.md",
            )
            card = CardCatalog(db).get("NAR-007")
            self.revision_id = card["revision"]["revisionId"]
            governance = CardGovernanceService(db)
            support = governance.record_case({
                "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
                "caseId": "case-specialist-support",
                "cardId": "NAR-007",
                "cardRevisionId": self.revision_id,
                "caseType": "quality-case",
                "summary": "The sealed run preserved an explicit cause-to-consequence chain.",
                "sourceRefs": [{"recordType": "external-artifact", "recordId": "cardrun-support", "recordDigest": DIGEST_A}],
                "truthStatus": "synthetic-quality-case",
                "actorId": "system:specialist-fixture",
                "observedAt": NOW,
            })
            counter = governance.record_case({
                "schemaVersion": CASE_APPEND_SCHEMA_VERSION,
                "caseId": "case-specialist-counter",
                "cardId": "NAR-007",
                "cardRevisionId": self.revision_id,
                "caseType": "quality-case",
                "summary": "A plausible causal link remained fairly inferable and should not be over-explained.",
                "sourceRefs": [{"recordType": "external-artifact", "recordId": "cardrun-counter", "recordDigest": DIGEST_B}],
                "truthStatus": "synthetic-quality-case",
                "actorId": "system:specialist-fixture",
                "observedAt": NOW,
            })
            WisdomCandidateStore(db).propose({
                "schemaVersion": PROPOSAL_REQUEST_SCHEMA_VERSION,
                "candidateId": "wisdom-candidate-specialist",
                "candidateType": "definition-change",
                "sourceCardId": "NAR-007",
                "sourceCardRevisionId": self.revision_id,
                "title": "Bound causal repair to the first unsupported link",
                "rationale": "The support case rewards propagation while the counterexample protects fair inferability.",
                "proposedChange": "Name the first unsupported causal link before recommending a repair.",
                "preserve": "Preserve causal links already supported or fairly inferable from exact evidence.",
                "successTest": "The support case identifies the broken link and the counterexample receives no unnecessary explanation.",
                "caseRefs": [
                    {"caseId": support["caseId"], "caseDigest": support["caseDigest"], "evidenceRole": "supporting"},
                    {"caseId": counter["caseId"], "caseDigest": counter["caseDigest"], "evidenceRole": "counterexample"},
                ],
                "miner": {"actorId": "system:specialist-miner", "actorKind": "deterministic-extractor", "providerId": None, "modelId": None, "invocationId": None},
                "observedAt": NOW,
            })
        self.server = None
        self.thread = None
        self.base = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=3)
        self.temp.cleanup()

    def start_server(self) -> None:
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def request(self, path: str, authenticated: bool = True) -> tuple[int, dict]:
        self.assertIsNotNone(self.base)
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, json.loads(response.read())

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_source_linked_mining_curriculum_and_read_only_recovery(self) -> None:
        with Database(self.db_path) as db:
            before = db.connection.total_changes
            first = WisdomSpecialistWorkbench(db).overview(self.project_id, ["NAR-007"])
            second = WisdomSpecialistWorkbench(db).overview(self.project_id, ["NAR-007"])
            self.assertEqual(before, db.connection.total_changes)
        self.assertEqual(first["projectionDigest"], second["projectionDigest"])
        self.assertEqual(1, first["wisdomMining"]["proposalCount"])
        proposal = first["wisdomMining"]["proposals"][0]
        self.assertTrue(proposal["caseDiversityGate"]["passed"])
        fields = proposal["requiredProposalFields"]
        for key in (
            "scopedClaim", "activationConditions", "procedure", "evidenceRequirements",
            "boundedAdvice", "preserveInstruction", "falsifiableSuccessTest",
            "misuseGuardrail", "counterexamples", "sourceCasesOutcomes", "provenance",
            "authority", "confidenceBasis",
        ):
            self.assertIn(key, fields)
        self.assertEqual("candidate-curriculum-not-promoted", first["curriculumProposal"]["status"])
        self.assertEqual(1, first["curriculumProposal"]["cardCount"])
        self.assertEqual("not-executed-no-temporal-model", first["timelineCanonReview"]["status"])
        self.assertFalse(first["authority"]["canonMutationPerformed"])
        self.assertEqual(0, first["recovery"]["databaseRowsChanged"])

    def test_authenticated_api_cli_and_closed_query_share_projection(self) -> None:
        self.start_server()
        path = f"/v1/memory/wisdom-specialists?projectId={self.project_id}&cardIds=NAR-007"
        status, api_value = self.request(path)
        self.assertEqual(200, status)
        cli_value = self.invoke_cli(
            "memory", "wisdom-specialists", "--project-id", self.project_id,
            "--card-id", "NAR-007",
        )
        self.assertEqual(api_value["projectionDigest"], cli_value["projectionDigest"])
        status, error = self.request(path, authenticated=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", error["code"])
        status, error = self.request("/v1/memory/wisdom-specialists?surprise=1")
        self.assertEqual(400, status)
        self.assertEqual("memory_surface_contract_invalid", error["code"])
        status, error = self.request("/v1/memory/wisdom-specialists?cardIds=NAR-007,NAR-019,NAR-024,REV-017")
        self.assertEqual(400, status)
        self.assertEqual("wisdom_specialist_contract_invalid", error["code"])

    def test_executed_temporal_review_reuses_temporal_owner_and_replay(self) -> None:
        fixture = temporal_test.TemporalModelStoreTests(methodName="test_story_and_discourse_order_coexist_with_explicit_temporal_features")
        fixture.setUp()
        try:
            CardCatalog(fixture.db).import_csv(CATALOG)
            fixture.service.append(fixture._request())
            result = WisdomSpecialistWorkbench(fixture.db).overview(
                fixture.project_id, ["NAR-007"]
            )
            review = result["timelineCanonReview"]
            self.assertEqual("executed-candidate-review-not-canon-promotion", review["status"])
            self.assertEqual(1, review["modelCount"])
            self.assertTrue(review["models"][0]["replayDeterministic"])
            self.assertFalse(review["authority"]["canonMutationPerformed"])
            self.assertTrue(review["authority"]["humanCanonPromotionRequired"])
        finally:
            fixture.tearDown()


class WisdomSpecialistUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "wisdom-specialists.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "wisdom-specialists.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_existing_wisdom_space_exposes_all_specialist_evidence_classes(self) -> None:
        for value in (
            "wisdom-specialists-panel", "wisdom-specialists-status",
            "wisdom-specialists-mining", "wisdom-specialists-temporal",
            "wisdom-specialists-curriculum", "wisdom-specialists-verify",
        ):
            self.assertIn(f'id="{value}"', self.html)
        for phrase in (
            "supporting and counterexample cases", "timeline review cannot promote canon",
            "curriculum generation uses one to three exact card revisions",
        ):
            self.assertIn(phrase, self.html.lower())

    def test_browser_uses_read_only_authenticated_contract(self) -> None:
        for fragment in (
            "/v1/memory/wisdom-specialists", "sourceMutationPerformed !== false",
            "catalogMutationPerformed !== false", "canonMutationPerformed !== false",
            "acceptedHeadMutationPerformed !== false", "humanPromotionRequired !== true",
            "projectionDigest", "caseDiversityGate", "timelineCanonReview", "curriculumProposal",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotIn("method:'POST'", self.javascript)

    def test_assets_schema_manifest_and_javascript_are_valid(self) -> None:
        self.assertIn("@media(max-width:650px)", self.css)
        self.assertIn("@media(prefers-reduced-motion:reduce)", self.css)
        subprocess.run(
            ["node", "--check", str(ROOT / "web" / "wisdom-specialists.js")],
            check=True, capture_output=True, text=True,
        )
        schema = json.loads(
            (ROOT / "schemas" / "wisdom-specialist-overview.schema.json").read_text(encoding="utf-8")
        )
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            "schemas/wisdom-specialist-overview.schema.json",
            self.manifest["interfaces"]["wisdomSpecialistOverviewSchema"],
        )
        self.assertEqual(
            "GET /v1/memory/wisdom-specialists?projectId={projectId}&cardIds={commaSeparatedCardIds}",
            self.manifest["memoryOperationsPlane"]["studioApi"]["wisdomSpecialists"],
        )
        self.assertIn(
            "requires supporting and counterexample cases",
            self.manifest["memoryOperationsPlane"]["wisdomSpecialistBoundary"],
        )


if __name__ == "__main__":
    unittest.main()
