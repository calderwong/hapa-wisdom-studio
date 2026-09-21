from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "reports" / "stack-parity" / "2026-09-20" / "stack-parity.json"


class StackParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_report_digest_counts_and_followups_are_closed(self) -> None:
        material = {key: value for key, value in self.report.items() if key != "reportDigest"}
        digest = hashlib.sha256(
            json.dumps(material, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        self.assertEqual(digest, self.report["reportDigest"])
        surfaces = self.report["surfaces"]
        applicable = [item for item in surfaces if item["applicable"]]
        self.assertEqual(len(applicable), self.report["summary"]["applicable"])
        self.assertEqual(sum(item["status"] == "shipped" for item in surfaces), self.report["summary"]["shipped"])
        self.assertEqual(sum(item["status"] == "partial" for item in surfaces), self.report["summary"]["partial"])
        self.assertEqual(sum(item["status"] == "non-applicable" for item in surfaces), self.report["summary"]["nonApplicable"])
        followups = {item["taskId"] for item in self.report["followUps"]}
        self.assertEqual(
            followups,
            {task_id for item in surfaces for task_id in item["followUpTaskIds"]},
        )
        self.assertEqual(0, self.report["summary"]["missingUntracked"])

    def test_manifest_names_real_surfaces_and_rejects_unity_false_positive(self) -> None:
        self.assertEqual("python", self.manifest["runtime"]["language"])
        self.assertIn("ui", self.manifest["interfaces"])
        self.assertIn("apiBase", self.manifest["interfaces"])
        self.assertIn("cli", self.manifest["interfaces"])
        self.assertIn("desktopLifecyclePlane", self.manifest)
        self.assertIn("omlx-local", (ROOT / "hapa_wisdom_studio" / "providers.py").read_text(encoding="utf-8"))
        declared_stack = json.dumps(
            {
                "interfaces": self.manifest["interfaces"],
                "runtime": self.manifest["runtime"],
                "dependencies": self.manifest["dependencies"],
            }
        ).lower()
        self.assertNotIn("unity", declared_stack)
        self.assertFalse(any(path.suffix in {".unity", ".csproj", ".sln"} for path in ROOT.rglob("*")))

    def test_audit_followups_are_now_shipped_capabilities(self) -> None:
        planned = set(self.manifest["plannedCapabilities"])
        current = set(self.manifest["capabilities"])
        self.assertNotIn("in-app-documentation-viewer", planned)
        self.assertIn("in-app-documentation-viewer", current)
        self.assertIn("standard-smoke-receipt", current)
        self.assertEqual(
            "schemas/stack-parity-report.schema.json",
            self.manifest["interfaces"]["stackParityReportSchema"],
        )
        docs = (ROOT / "docs" / "STACK_PARITY.md").read_text(encoding="utf-8")
        self.assertIn("Both\nsuccessors are now implemented", docs)
        self.assertIn("Required · shipped after audit", docs)


if __name__ == "__main__":
    unittest.main()
