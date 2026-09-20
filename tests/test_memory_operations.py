from __future__ import annotations

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.memory import MemoryIntegrityError, MemoryStore
from hapa_wisdom_studio.memory_operations import MemoryOperations


ROOT = Path(__file__).resolve().parents[1]


class MemoryOperationsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db_path = self.root / "studio.sqlite3"
        self.db = Database(self.db_path)
        self.rollout = self.root / "private" / "rollout.jsonl"
        self.rollout.parent.mkdir()
        records = [
            {
                "timestamp": "2026-09-20T00:00:00Z",
                "type": "session_meta",
                "ordinal": 0,
                "payload": {"session_id": "portable-memory-fixture"},
            },
            {
                "timestamp": "2026-09-20T00:00:01Z",
                "type": "response_item",
                "ordinal": 1,
                "payload": {
                    "type": "message",
                    "id": "message-1",
                    "role": "user",
                    "content": [{"type": "input_text", "text": "password=super-secret brass key"}],
                },
            },
            {
                "timestamp": "2026-09-20T00:00:02Z",
                "type": "response_item",
                "ordinal": 2,
                "payload": {
                    "type": "message",
                    "id": "message-2",
                    "role": "assistant",
                    "content": [{"type": "output_text", "text": "The archived claim remains evidence, not authority."}],
                },
            },
        ]
        self.rollout.write_text(
            "\n".join(json.dumps(item) for item in records) + "\n",
            encoding="utf-8",
        )
        MemoryStore(self.db).import_codex_rollout(self.rollout, title="Portable fixture")
        self.operations = MemoryOperations(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_doctor_audit_export_rebuild_and_rollback_are_read_only(self) -> None:
        before = self.db.counts()
        doctor = self.operations.doctor()
        audit = self.operations.audit()
        manifest = self.operations.export_manifest()
        verified = self.operations.verify_export(manifest)
        rebuild = self.operations.rebuild_verification()
        rollback = self.operations.rollback_verification()
        overview = self.operations.experience_overview()

        self.assertEqual("ok", doctor["sqliteIntegrity"])
        self.assertTrue(doctor["memoryReplayOk"])
        self.assertTrue(doctor["appendOnlyTriggersOk"])
        self.assertFalse(audit["authority"]["externalWritebackPerformed"])
        self.assertTrue(verified["valid"])
        self.assertEqual(1, rebuild["importCount"])
        self.assertEqual(1, rebuild["sourceBlobCount"])
        self.assertTrue(rebuild["rebuildInputsAvailable"])
        self.assertFalse(rollback["destructiveDeleteRequired"])
        self.assertEqual(3, overview["root"]["occurrenceCount"])
        self.assertEqual(1, overview["root"]["phaseCount"])
        self.assertEqual(3, overview["phases"][0]["witnessCount"])
        self.assertEqual(3, overview["phases"][0]["witnessRepresentationBoundCount"])
        self.assertEqual(0, overview["phases"][0]["legacyOccurrenceFallbackCount"])
        self.assertEqual(1, len(overview["phases"][0]["episodes"]))
        self.assertFalse(overview["authority"]["modelInvocationPerformed"])
        self.assertNotIn("brass key", json.dumps(overview))
        self.assertEqual(before, self.db.counts())

    def test_portable_manifest_excludes_bodies_paths_and_credentials_and_fails_closed(self) -> None:
        manifest = self.operations.export_manifest()
        encoded = json.dumps(manifest, sort_keys=True)
        self.assertNotIn(str(self.root), encoded)
        self.assertNotIn("super-secret", encoded)
        self.assertNotIn("brass key", encoded)
        self.assertTrue(manifest["sourceBlobs"])
        self.assertEqual("portable-memory-fixture", manifest["originReferences"][0]["nativeConversationId"])
        self.assertTrue(all(item["contentIncluded"] is False for item in manifest["sourceBlobs"]))
        self.assertEqual(
            {
                "rawBodiesIncluded": False,
                "normalizedBodiesIncluded": False,
                "absolutePathsIncluded": False,
                "credentialsIncluded": False,
                "opaqueOriginReferencesPreserved": True,
            },
            manifest["custody"],
        )

        tampered = copy.deepcopy(manifest)
        tampered["custody"]["absolutePathsIncluded"] = True
        with self.assertRaises(MemoryIntegrityError):
            self.operations.verify_export(tampered)

    def test_cli_matches_the_operational_projection(self) -> None:
        direct_doctor = self.operations.doctor()
        cli_doctor = self.invoke_cli("memory", "doctor")
        self.assertEqual(direct_doctor["recordCounts"], cli_doctor["recordCounts"])
        self.assertEqual(direct_doctor["appendOnlyTriggersOk"], cli_doctor["appendOnlyTriggersOk"])

        direct_export = self.operations.export_manifest()
        cli_export = self.invoke_cli("memory", "export")
        self.assertEqual(direct_export["sourceBlobs"], cli_export["sourceBlobs"])
        self.assertEqual(
            [(item["collection"], item["count"]) for item in direct_export["collections"]],
            [(item["collection"], item["count"]) for item in cli_export["collections"]],
        )
        cli_verification = self.invoke_cli(
            "memory", "export-verify", json.dumps(cli_export)
        )
        self.assertTrue(cli_verification["valid"])

        inspector = self.invoke_cli("memory", "inspector", "--project-id", "project-fixture")
        self.assertEqual(3, inspector["counts"]["actual"])
        entry_request = {
            "targetType": "actual", "targetId": "memory-actual-root",
            "entryKind": "annotation", "note": "CLI parity fixture.",
            "rationale": "The inspector contract requires the same append-only primitive.",
            "clientRequestId": "memory-operations-cli-entry-1", "parentAnnotationId": None,
        }
        entry = self.invoke_cli("memory", "inspector-entry", json.dumps(entry_request))
        listed = self.invoke_cli(
            "memory", "inspector-entries", "--target-type", "actual",
            "--target-id", "memory-actual-root",
        )
        self.assertEqual(entry["annotationId"], listed["items"][0]["annotationId"])

    def test_operation_contract_schemas_are_closed_and_manifest_ready(self) -> None:
        names = (
            "memory-portable-manifest.schema.json",
            "memory-portable-manifest-verification.schema.json",
            "memory-doctor.schema.json",
            "memory-operations-audit.schema.json",
            "memory-rebuild-verification.schema.json",
            "memory-rollback-verification.schema.json",
            "memory-experience-overview.schema.json",
            "memory-inspector-overview.schema.json",
            "memory-inspector-annotation.schema.json",
        )
        for name in names:
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "schemas/memory-portable-manifest.schema.json",
            manifest["interfaces"]["memoryPortableManifestSchema"],
        )
        self.assertEqual(
            "GET /v1/memory/doctor",
            manifest["memoryOperationsPlane"]["studioApi"]["doctor"],
        )
        self.assertEqual(
            "GET /v1/memory/experience-overview",
            manifest["memoryOperationsPlane"]["studioApi"]["experienceOverview"],
        )
        self.assertEqual(
            "GET /v1/memory/inspector-overview?projectId={projectId}",
            manifest["memoryOperationsPlane"]["studioApi"]["inspectorOverview"],
        )


if __name__ == "__main__":
    unittest.main()
