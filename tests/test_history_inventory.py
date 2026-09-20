from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.history_inventory import (
    HistoryInventoryError,
    build_report,
    inventory_chatgpt_curated,
    inventory_codex,
    inventory_gemini_antigravity,
    inventory_grok_export,
    inventory_hermes,
    inventory_windsurf,
    measure_codex_sample,
    unavailable_provider,
    validate_report,
)


class HistoryInventoryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory(prefix="hapa-history-inventory-test-")
        self.root = Path(self.temporary.name)
        self.secret = "PRIVATE-STORY-BODY-SHOULD-NEVER-APPEAR"
        self.codex = self.root / "codex"
        self.codex.mkdir()
        self.rollout = self.codex / "rollout.jsonl"
        rows = [{
            "timestamp": "2026-09-20T01:00:00Z",
            "type": "session_meta",
            "payload": {"id": "private-session", "source": "cli"},
        }]
        for index, role in enumerate(("user", "assistant", "user", "assistant"), start=1):
            rows.append({
                "timestamp": f"2026-09-20T01:00:0{index}Z",
                "type": "response_item",
                "payload": {
                    "type": "message", "id": f"m-{index}", "role": role,
                    "content": [{"type": "input_text" if role == "user" else "output_text", "text": f"Hapa {self.secret} {index}"}],
                },
            })
        self.rollout.write_text("\n".join(json.dumps(item) for item in rows) + "\n", encoding="utf-8")

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_inventory_sources_are_structural_and_truth_labeled(self) -> None:
        chatgpt = self.root / "chatgpt"
        chatgpt.mkdir()
        (chatgpt / "export_ingest_manifest.json").write_text(json.dumps({
            "matched_conversations": 2, "asset_file_count": 7, "source_size_bytes": 900,
        }), encoding="utf-8")
        (chatgpt / "hapa_relevant_conversations.json").write_text(
            json.dumps([{"title": self.secret}, {"title": self.secret}]), encoding="utf-8"
        )
        grok = self.root / "grok.json"
        grok.write_text(json.dumps({
            "message_count": 6, "user_count": 3, "assistant_count": 3,
            "messages": [{"body": self.secret}],
        }), encoding="utf-8")
        windsurf = self.root / "windsurf"
        windsurf.mkdir()
        (windsurf / "_windsurf_transcript_api_index.json").write_text(json.dumps({
            "total_trajectory_summaries": 4, "exported_markdown": 3,
            "skipped_existing_markdown": 1, "records": [{"body": self.secret}],
        }), encoding="utf-8")
        (windsurf / "one.md").write_text(self.secret, encoding="utf-8")
        gemini = self.root / "gemini"
        (gemini / "conversations").mkdir(parents=True)
        (gemini / "implicit").mkdir()
        (gemini / "brain" / "a" / ".system_generated" / "logs").mkdir(parents=True)
        (gemini / "conversations" / "a.db").write_bytes(b"database-placeholder")
        (gemini / "conversations" / "a.pb").write_bytes(b"protobuf-placeholder")
        (gemini / "implicit" / "b.pb").write_bytes(b"protobuf-placeholder")
        (gemini / "brain" / "a" / ".system_generated" / "logs" / "transcript.jsonl").write_text(self.secret, encoding="utf-8")

        providers = [
            inventory_codex(self.codex), inventory_chatgpt_curated(chatgpt),
            inventory_grok_export(grok), inventory_windsurf(windsurf),
            inventory_gemini_antigravity(gemini), unavailable_provider("claude", "not supplied"),
        ]
        encoded = json.dumps(providers)
        self.assertNotIn(self.secret, encoded)
        self.assertNotIn(str(self.root), encoded)
        by_id = {item["providerId"]: item for item in providers}
        self.assertEqual("supported-import", by_id["codex"]["availability"])
        self.assertEqual("accessible-unsupported", by_id["chatgpt"]["availability"])
        self.assertEqual(2, by_id["chatgpt"]["metrics"]["conversationCount"])
        self.assertEqual(7, by_id["chatgpt"]["metrics"]["attachmentReferenceCount"])
        self.assertEqual(6, by_id["grok"]["metrics"]["messageCount"])
        self.assertEqual(4, by_id["windsurf"]["metrics"]["conversationCount"])
        self.assertEqual(1, by_id["gemini-antigravity"]["metrics"]["databaseCount"])
        self.assertEqual("unavailable", by_id["claude"]["availability"])
        self.assertTrue(all(item["completeClaim"] is False for item in providers))

    def test_hermes_counts_read_only_rows_without_bodies(self) -> None:
        hermes = self.root / "hermes"
        hermes.mkdir()
        state = hermes / "state.db"
        with sqlite3.connect(state) as connection:
            connection.execute("CREATE TABLE sessions(id TEXT, title TEXT)")
            connection.execute("CREATE TABLE messages(id TEXT, body TEXT)")
            connection.execute("INSERT INTO sessions VALUES ('s1', ?)", (self.secret,))
            connection.execute("INSERT INTO messages VALUES ('m1', ?)", (self.secret,))
        result = inventory_hermes(hermes)
        self.assertEqual(1, result["metrics"]["sessionCount"])
        self.assertEqual(1, result["metrics"]["messageCount"])
        self.assertNotIn(self.secret, json.dumps(result))
        self.assertEqual("accessible-unsupported", result["availability"])

    def test_bounded_sample_measures_import_replay_memory_and_disk(self) -> None:
        sample = measure_codex_sample(self.rollout)
        self.assertTrue(sample["validImport"])
        self.assertTrue(sample["temporaryDatabaseDeleted"])
        self.assertEqual(5, sample["sourceEvents"])
        self.assertEqual(4, sample["actualMessages"])
        self.assertGreater(sample["databaseBytesAfter"], 0)
        self.assertEqual(
            ["codex-structural-inspection", "temporary-database-setup", "codex-append-only-import", "memory-replay"],
            [item["stage"] for item in sample["stages"]],
        )
        for stage in sample["stages"]:
            self.assertEqual("not-applicable", stage["tokens"]["state"])
            self.assertEqual(1, stage["attemptCount"])
            self.assertEqual(0, stage["failureCount"])

    def test_report_is_digest_bound_body_free_and_refuses_complete_claim(self) -> None:
        sample = measure_codex_sample(self.rollout)
        providers = [inventory_codex(self.codex), unavailable_provider("chatgpt", "not supplied")]
        report = build_report(providers, sample)
        self.assertEqual(report, validate_report(report))
        encoded = json.dumps(report)
        self.assertNotIn(self.secret, encoded)
        self.assertNotIn(str(self.root), encoded)
        self.assertFalse(report["scope"]["completeHistoryClaim"])
        self.assertFalse(report["workload"]["largerRunAuthorized"])
        self.assertFalse(report["authority"]["unsupportedProviderImportPerformed"])
        estimate = next(item for item in report["workload"]["estimates"] if item["providerId"] == "codex")
        self.assertTrue(estimate["estimateAvailable"])
        self.assertFalse(estimate["p95Claim"])
        tampered = json.loads(json.dumps(report))
        tampered["scope"]["completeHistoryClaim"] = True
        with self.assertRaises(HistoryInventoryError):
            validate_report(tampered)

    def test_closed_schema_is_registered(self) -> None:
        repository = Path(__file__).resolve().parents[1]
        schema = json.loads(
            (repository / "schemas" / "provider-history-workload-report.schema.json").read_text(encoding="utf-8")
        )
        node = json.loads((repository / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertFalse(schema["additionalProperties"])
        for definition in ("scope", "metrics", "parser", "provider", "tokens", "stage", "sample", "estimate", "workload", "authority"):
            self.assertFalse(schema["$defs"][definition]["additionalProperties"])
        expected = "schemas/provider-history-workload-report.schema.json"
        self.assertEqual(expected, node["interfaces"]["providerHistoryWorkloadReportSchema"])
        self.assertEqual(expected, node["memoryOperationsPlane"]["schemas"]["providerHistoryWorkloadReport"])


if __name__ == "__main__":
    unittest.main()
