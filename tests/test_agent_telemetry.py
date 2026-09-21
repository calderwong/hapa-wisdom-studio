from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.agent_telemetry import AgentTelemetryError, project_agent_telemetry
from hapa_wisdom_studio.db import Database, json_dump


ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-09-20T12:00:00Z"
DIGEST = "a" * 64


class AgentTelemetryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        with self.db.transaction() as cx:
            for project_id in ("project-a", "project-b", "project-empty"):
                cx.execute(
                    """INSERT INTO projects(id,name,kind,status,constitution_json,current_manuscript_version_id,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?)""",
                    (project_id, project_id, "novel", "active", "{}", None, NOW, NOW),
                )
            cx.execute(
                "INSERT INTO cards(id,name,kind,deck,subdeck,current_revision_id,source_digest,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
                ("NAR-007", "Causal Chain Integrity", "wisdom", "Narrative", "", "rev-1", DIGEST, NOW, NOW),
            )
            cx.execute(
                "INSERT INTO card_revisions(id,card_id,revision_number,parent_revision_id,payload_json,reason,actor_id,created_at) VALUES(?,?,?,?,?,?,?,?)",
                ("rev-1", "NAR-007", 1, None, "{}", "fixture", "test", NOW),
            )
            cx.execute(
                """INSERT INTO analysis_runs(id,project_id,mode,status,context_packet_json,selected_cards_json,agent_roster_json,output_json,created_by,created_at,completed_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?)""",
                ("run-a", "project-a", "evaluate", "completed", json_dump({"sourceProse": "PRIVATE SOURCE"}), "[]", "[]", "{}", "test", NOW, NOW),
            )
            record = {
                "providerId": "omlx",
                "modelId": "local-model-revision",
                "truthStatus": "synthetic-test",
                "promptBody": "PRIVATE PROMPT",
                "providerProvenance": {
                    "executionProvenance": {
                        "startedAt": "2026-09-20T12:00:00Z",
                        "completedAt": "2026-09-20T12:00:07.250000Z",
                    }
                },
            }
            cx.execute(
                "INSERT INTO card_run_records(id,run_id,card_id,card_revision_id,role,advocate_id,record_json,sealed_at) VALUES(?,?,?,?,?,?,?,?)",
                ("cardrun-a", "run-a", "NAR-007", "rev-1", "primary", "system:card", json_dump(record), NOW),
            )
            for index in range(8):
                data = {
                    "cost": 2.0,
                    "realizedGain": 1.0,
                    "confidence": 0.8,
                    "interventionSucceeded": index != 7,
                    "regression": index == 7,
                }
                cx.execute(
                    """INSERT INTO card_experiences(id,card_id,card_revision_id,project_id,run_id,event_type,context_fingerprint,actor_id,avatar_role,confidence,evidence_json,outcome_json,parent_event_ids_json,created_at)
                       VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (f"experience-{index}", "NAR-007", "rev-1", "project-a", "run-a", "experience-note", None, "human:test", None, 0.8, "[]", json_dump(data), "[]", NOW),
                )
            cx.execute(
                """INSERT INTO card_experiences(id,card_id,card_revision_id,project_id,run_id,event_type,context_fingerprint,actor_id,avatar_role,confidence,evidence_json,outcome_json,parent_event_ids_json,created_at)
                   VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                ("experience-other", "NAR-007", "rev-1", "project-b", None, "experience-note", None, "human:test", None, 1.0, "[]", json_dump({"cost": 999, "realizedGain": 999}), "[]", NOW),
            )

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def test_projection_is_project_scoped_body_free_and_explicit_about_unknown_tokens(self) -> None:
        report = project_agent_telemetry(
            self.db,
            "project-a",
            {
                "state": "provider-ready",
                "message": "Verified local capabilities are available.",
                "operations": {"cardReasoning": {"available": True}},
            },
        )
        self.assertEqual("slow", report["runtime"]["state"])
        self.assertEqual(1, report["runtime"]["slowExecutionCount"])
        self.assertEqual(7250, report["executions"]["duration"]["meanMs"])
        self.assertEqual("unavailable", report["executions"]["tokens"]["state"])
        self.assertIsNone(report["executions"]["tokens"]["totalTokens"])
        self.assertEqual(8, report["costToGain"]["pairedObservationCount"])
        self.assertEqual(16.0, report["costToGain"]["totalRecordedCost"])
        self.assertEqual(2.0, report["costToGain"]["costPerPositiveGain"])
        self.assertEqual("observed", report["calibration"]["state"])
        self.assertEqual(1, report["regression"]["regressionCount"])
        self.assertEqual(0.125, report["regression"]["rate"])
        serialized = json.dumps(report)
        self.assertNotIn("PRIVATE PROMPT", serialized)
        self.assertNotIn("PRIVATE SOURCE", serialized)
        self.assertNotIn("999", serialized)
        self.assertTrue(report["privacy"]["bodyFree"])
        self.assertFalse(report["authority"]["modelInvocationPerformed"])

        schema = json.loads((ROOT / "schemas" / "agent-telemetry-report.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(report["schemaVersion"], schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(set(report), set(schema["required"]))

    def test_empty_project_preserves_unavailable_measurements(self) -> None:
        report = project_agent_telemetry(self.db, "project-empty", {"state": "degraded", "operations": {}})
        self.assertEqual(0, report["executions"]["sealedCardRunCount"])
        self.assertEqual("unavailable", report["costToGain"]["state"])
        self.assertEqual("insufficient-sample", report["calibration"]["state"])
        self.assertEqual("degraded", report["runtime"]["state"])

    def test_unknown_project_fails_closed(self) -> None:
        with self.assertRaises(AgentTelemetryError) as caught:
            project_agent_telemetry(self.db, "missing", {})
        self.assertEqual(404, caught.exception.status)


if __name__ == "__main__":
    unittest.main()
