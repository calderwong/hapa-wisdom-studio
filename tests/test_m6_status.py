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
from hapa_wisdom_studio.m6_status import m6_status_document
from hapa_wisdom_studio.server import WisdomHTTPServer


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "m6-status-test-token"


class M6StatusDocumentTests(unittest.TestCase):
    def test_truth_axes_evidence_and_authority_are_closed(self) -> None:
        first = m6_status_document()
        second = m6_status_document()
        self.assertEqual(first["projectionDigest"], second["projectionDigest"])
        self.assertTrue(first["summary"]["allEvidenceDigestsMatch"])
        self.assertEqual(3, first["summary"]["blockedLiveCapabilityCount"])
        self.assertEqual(0, first["recovery"]["databaseRowsChanged"])
        self.assertTrue(all(item["verificationStatus"] == "digest-match" for item in first["evidence"]))

        by_id = {item["capabilityId"]: item for item in first["capabilities"]}
        self.assertEqual("implemented", by_id["m6-image-handoff"]["implementationStatus"])
        self.assertEqual("blocked-owner-unreachable", by_id["m6-image-handoff"]["liveReceiptStatus"])
        self.assertEqual("scaffolded", by_id["m6-video-handoff"]["implementationStatus"])
        self.assertEqual("future-proposal", by_id["m6-proposed-media-generation-node"]["implementationStatus"])
        self.assertEqual("not-tested-live-no-temporal-model", by_id["m6-timeline-canon-review"]["liveReceiptStatus"])

        authority = first["authority"]
        self.assertTrue(authority["operationalReviewProxyUsed"])
        for key in (
            "genuineHumanLiteraryAcceptanceClaimed", "humanCanonJudgmentClaimed",
            "crossNodeAcknowledgementClaimed", "mediaQualityClaimed",
            "creativeBenefitClaimed", "cardPromotionPerformed", "canonPromotionPerformed",
            "generatedMediaPromotionPerformed",
        ):
            self.assertFalse(authority[key])

    def test_public_projection_uses_portable_paths_and_reviewed_pattern_scope(self) -> None:
        value = m6_status_document()
        serialized = json.dumps(value, sort_keys=True)
        self.assertNotIn(str(ROOT), serialized)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn("rawPrompt", serialized)
        self.assertGreaterEqual(len(value["reviewedProtocolPatterns"]), 4)
        for pattern in value["reviewedProtocolPatterns"]:
            self.assertEqual("operational-proxy-reviewed", pattern["reviewStatus"])
            self.assertEqual("codex:operational-review-proxy", pattern["reviewedBy"])


class M6StatusSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, authenticated: bool = True) -> tuple[int, dict]:
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, json.loads(response.read())

    def test_authenticated_api_cli_parity_and_closed_query(self) -> None:
        status, api_value = self.request("/v1/memory/m6-status")
        self.assertEqual(200, status)
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "memory", "m6-status"])
        self.assertEqual(0, code)
        cli_value = json.loads(output.getvalue())
        self.assertEqual(api_value["projectionDigest"], cli_value["projectionDigest"])

        status, error = self.request("/v1/memory/m6-status", authenticated=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", error["code"])
        status, error = self.request("/v1/memory/m6-status?surprise=1")
        self.assertEqual(400, status)
        self.assertEqual("memory_surface_contract_invalid", error["code"])


class M6StatusUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "m6-status.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "m6-status.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_ui_exposes_every_truth_axis_and_denial(self) -> None:
        for value in (
            "m6-status-panel", "m6-status-state", "m6-status-summary",
            "m6-status-list", "m6-status-verify", "m6-status-receipt",
        ):
            self.assertIn(f'id="{value}"', self.html)
        for phrase in (
            "contract ≠ live execution ≠ quality", "human literary acceptance",
            "canon judgment", "media quality", "creative benefit",
        ):
            self.assertIn(phrase, self.html.lower())
        for fragment in (
            "/v1/memory/m6-status", "contractStatus", "runnableIntegrationStatus",
            "liveReceiptStatus", "qualityEvidenceStatus",
            "crossNodeAcknowledgementStatus", "projectionDigest",
            "genuineHumanLiteraryAcceptanceClaimed", "mediaQualityClaimed",
            "creativeBenefitClaimed",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotIn("method:'POST'", self.javascript)

    def test_assets_schema_manifest_and_javascript_are_valid(self) -> None:
        subprocess.run(
            ["node", "--check", str(ROOT / "web" / "m6-status.js")],
            check=True, capture_output=True, text=True,
        )
        schema = json.loads(
            (ROOT / "schemas" / "m6-implementation-status.schema.json").read_text(encoding="utf-8")
        )
        self.assertFalse(schema["additionalProperties"])
        self.assertIn("@media(max-width:650px)", self.css)
        self.assertIn("@media(prefers-reduced-motion:reduce)", self.css)
        self.assertEqual(
            "schemas/m6-implementation-status.schema.json",
            self.manifest["interfaces"]["m6ImplementationStatusSchema"],
        )
        self.assertEqual(
            "GET /v1/memory/m6-status",
            self.manifest["memoryOperationsPlane"]["studioApi"]["m6Status"],
        )
        self.assertIn("Operational proxy review", self.manifest["memoryOperationsPlane"]["m6StatusBoundary"])


if __name__ == "__main__":
    unittest.main()
