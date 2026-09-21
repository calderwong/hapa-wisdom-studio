from __future__ import annotations

import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.diagnostic_heatmaps import DiagnosticHeatmapProjection
from hapa_wisdom_studio.genre_contract import (
    EXPECTATION_SCHEMA_VERSION,
    GENRE_SCHEMA_VERSION,
    GenreContractStore,
    build_append_request,
)
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


TOKEN = "diagnostic-heatmaps-token"
NOW = "2026-09-21T07:00:00Z"
TEXT = """# One
Mara crossed the harbor. She stopped at the sealed gate!

***

Ivo waited in the rain? Then he lifted the lantern.
"""


class DiagnosticHeatmapProjectionTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "diagnostics.sqlite3")
        self.addCleanup(self.db.close)
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Diagnostic Harbor")
        self.version = self.story.ingest_text(
            self.project["id"], TEXT, "diagnostic.md", actor_id="human:test"
        )

    def test_unknowns_are_not_zero_and_source_proxies_keep_exact_spans(self) -> None:
        result = DiagnosticHeatmapProjection(self.db).project(self.project["id"])
        self.assertEqual("hapa.diagnostic-heatmaps.v1", result["schemaVersion"])
        self.assertEqual(
            ["pacing", "attention", "emotion", "cognitive-load", "voice", "continuity"],
            result["metricIds"],
        )
        self.assertGreaterEqual(len(result["cells"]), 2)
        for cell in result["cells"]:
            self.assertEqual(set(result["metricIds"]), set(cell["metrics"]))
            self.assertEqual("source-measured-proxy", cell["metrics"]["pacing"]["state"])
            self.assertEqual("mechanical-complexity-proxy", cell["metrics"]["cognitive-load"]["state"])
            for metric_id in ("attention", "emotion", "voice", "continuity"):
                self.assertEqual("not-measured", cell["metrics"][metric_id]["state"])
                self.assertIsNone(cell["metrics"][metric_id]["value"])
            span = cell["exactSpan"]
            self.assertEqual(self.version["manuscriptVersionId"], span["manuscriptVersionId"])
            self.assertEqual(self.version["contentDigest"], span["manuscriptDigest"])
            self.assertLess(span["startOffset"], span["endOffset"])
            self.assertEqual(64, len(span["contentDigest"]))
        self.assertEqual("not-performed", result["authority"]["qualityJudgment"])
        self.assertIn("Not measured is never rendered as zero", result["truthBoundary"])

    def test_exact_genre_contract_selects_labeled_navigation_baseline(self) -> None:
        contract = GenreContractStore(self.db).append(
            build_append_request(
                request_id="genre-request-diagnostics",
                idempotency_key="genre-idempotency-diagnostics",
                contract_id="genre-contract-diagnostics",
                revision_id="genre-revision-diagnostics",
                project_id=self.project["id"],
                manuscript_version_id=self.version["manuscriptVersionId"],
                manuscript_digest=self.version["contentDigest"],
                expected_parent_revision_id=None,
                expected_parent_record_digest=None,
                label="Suspense navigation contract",
                genres={
                    "primary": {
                        "schemaVersion": GENRE_SCHEMA_VERSION,
                        "genreId": "literary-suspense",
                        "label": "Literary suspense",
                    },
                    "secondary": [],
                    "blendRationale": "The fixture declares suspense as its explicit comparison context.",
                },
                reader_expectations=[{
                    "schemaVersion": EXPECTATION_SCHEMA_VERSION,
                    "expectationId": "expectation-diagnostics",
                    "category": "structural",
                    "statement": "Scene pressure remains legible.",
                    "importance": "core",
                    "treatment": "unknown",
                    "rationale": "The fixture records a comparison frame without claiming success.",
                    "evidenceState": "insufficient-evidence",
                    "evidenceIds": [],
                    "evidenceGap": "No independent genre research is claimed.",
                }],
                dangers=[],
                intentional_subversions=[],
                evidence=[],
                actor_id="human:test",
                created_at=NOW,
            )
        )["contract"]
        result = DiagnosticHeatmapProjection(self.db).project(self.project["id"])
        self.assertEqual("suspense", result["genreBaseline"]["family"])
        self.assertEqual(contract["revisionId"], result["genreBaseline"]["revisionId"])
        self.assertEqual([8.0, 18.0], result["cells"][0]["metrics"]["pacing"]["baseline"]["range"])
        self.assertIn("not-research-standard", result["genreBaseline"]["authority"])

    def test_reader_effect_cells_preserve_human_observation_truth_class(self) -> None:
        unit = {"unitId": "scene-1", "startOffset": 0, "endOffset": 50}
        analysis = {
            "analysisId": "analysis-1",
            "revisionId": "analysis-r1",
            "recordDigest": "a" * 64,
            "scope": {"startOffset": 0, "endOffset": 50},
            "authorIntentTargets": [{"targetId": "target-1", "effectKind": "emotion"}],
            "attributedReaderObservations": [{
                "observationId": "observation-1",
                "targetId": "target-1",
                "effectKind": "emotion",
                "truthStatus": "human-attributed-self-report-not-independently-verified",
                "confidence": 0.82,
                "participant": {"participantType": "human"},
            }],
        }
        cell = DiagnosticHeatmapProjection._reader_cell("emotion", {"emotion"}, unit, [analysis])
        self.assertEqual("attributed-human-observation", cell["state"])
        self.assertEqual(1, cell["value"])
        self.assertEqual(0.82, cell["confidence"])
        self.assertEqual(analysis["attributedReaderObservations"][0]["truthStatus"], cell["evidenceRefs"][0]["truthStatus"])
        self.assertIn("not proof of hidden reader state", cell["caveat"])


class DiagnosticHeatmapSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "surface.sqlite3"
        with Database(self.db_path) as db:
            story = StoryStudio(db)
            project = story.create_project("Diagnostic API")
            self.project_id = project["id"]
            story.ingest_text(self.project_id, TEXT, "api.md", actor_id="human:test")
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=3); self.temp.cleanup()

    def request(self, path: str, *, auth: bool = True) -> dict:
        headers = {"Authorization": f"Bearer {TOKEN}"} if auth else {}
        with urllib.request.urlopen(urllib.request.Request(self.base + path, headers=headers), timeout=8) as response:
            return json.loads(response.read())

    def test_route_is_authenticated_closed_and_read_only(self) -> None:
        result = self.request(f"/v1/projects/{self.project_id}/diagnostic-heatmaps")
        self.assertEqual("hapa.diagnostic-heatmaps.v1", result["schemaVersion"])
        self.assertEqual("read-only-diagnostic-projection", result["authority"]["mode"])
        with self.assertRaises(urllib.error.HTTPError) as unauthenticated:
            self.request(f"/v1/projects/{self.project_id}/diagnostic-heatmaps", auth=False)
        self.assertEqual(401, unauthenticated.exception.code)
        with self.assertRaises(urllib.error.HTTPError) as open_query:
            self.request(f"/v1/projects/{self.project_id}/diagnostic-heatmaps?score=quality")
        self.assertEqual(400, open_query.exception.code)


if __name__ == "__main__":
    unittest.main()
