from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from scripts.run_mwp072_release_documentation import REQUIRED_DOCUMENTS, ROOT, build_release_receipt


class ReleaseDocumentationTests(unittest.TestCase):
    def test_required_documents_and_manifest_are_reconciled(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertEqual(list(REQUIRED_DOCUMENTS), manifest["releaseDocumentation"]["requiredDocuments"])
        for relative in REQUIRED_DOCUMENTS:
            self.assertTrue((ROOT / relative).is_file(), relative)
        self.assertEqual(
            "schemas/release-documentation.schema.json",
            manifest["memoryOperationsPlane"]["schemas"]["releaseDocumentation"],
        )

    def test_runbook_covers_required_operator_procedures(self) -> None:
        runbook = (ROOT / "RUNBOOK.md").read_text(encoding="utf-8").lower()
        rollback = (ROOT / "ROLLBACK.md").read_text(encoding="utf-8").lower()
        for phrase in ("launch", "doctor", "resume", "cancel", "audit", "export", "restore", "rollback", "cleanup"):
            self.assertIn(phrase, runbook)
        for phrase in ("code", "database", "memory", "workflow", "append-only"):
            self.assertIn(phrase, rollback)

    def test_receipt_is_read_only_path_safe_and_truth_labeled(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db_path = Path(directory) / "test.sqlite3"
            receipt = build_release_receipt(db_path, "http://127.0.0.1:1/health")
        serialized = json.dumps(receipt, sort_keys=True)
        self.assertNotIn(str(ROOT), serialized)
        self.assertNotIn("/Users/", serialized)
        self.assertEqual(0, receipt["memoryVerification"]["databaseRowsChanged"])
        self.assertTrue(receipt["memoryVerification"]["portableManifestValid"])
        self.assertEqual([], receipt["memoryVerification"]["unsafePortableValues"])
        self.assertTrue(receipt["review"]["operationalProxyAuthorized"])
        self.assertFalse(receipt["review"]["genuineHumanLiteraryAcceptanceClaimed"])
        self.assertFalse(receipt["review"]["humanCanonJudgmentClaimed"])

    def test_current_docs_do_not_reintroduce_legacy_primary(self) -> None:
        for relative in ("README.md", "MODEL_ROLE_QUALIFICATION.md", "RUNBOOK.md", "IMPLEMENTATION_STATUS.md"):
            text = (ROOT / relative).read_text(encoding="utf-8").lower()
            self.assertNotIn("providers select ollama-local qwen3.5", text, relative)


if __name__ == "__main__":
    unittest.main()
