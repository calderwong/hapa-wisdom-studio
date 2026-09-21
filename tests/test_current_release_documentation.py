from __future__ import annotations

import json
import unittest

from hapa_wisdom_studio.public_docs import PUBLIC_DOCUMENTS, read_public_doc
from scripts.verify_release_documentation import CONTRACT_PATH, ROOT, build_release_receipt


class CurrentReleaseDocumentationTests(unittest.TestCase):
    def test_contract_matches_executable_surfaces_and_is_body_free(self) -> None:
        receipt = build_release_receipt(source_revision="test-revision")
        self.assertEqual("test-revision", receipt["source"]["revision"])
        self.assertIsNone(receipt["source"]["dirty"])
        self.assertTrue(receipt["cli"]["matched"])
        self.assertTrue(receipt["interfaces"]["matched"])
        self.assertTrue(receipt["publicGuide"]["allowlistMatched"])
        self.assertEqual(8, len(receipt["documents"]))
        self.assertFalse(receipt["authority"]["documentBodiesIncluded"])
        self.assertFalse(receipt["evidenceClassification"]["genuineHumanReviewed"])
        self.assertFalse(receipt["evidenceClassification"]["qualityMeasured"])
        self.assertFalse(receipt["evidenceClassification"]["fixtureVerified"])
        self.assertFalse(receipt["evidenceClassification"]["proxyReviewed"])
        self.assertFalse(receipt["liveHealth"]["executed"])
        self.assertNotIn("/Users/", json.dumps(receipt, sort_keys=True))

    def test_all_audience_guides_are_readable_through_public_allowlist(self) -> None:
        contract = json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))
        expected = {entry["publicDocumentId"] for entry in contract["documents"]}
        actual = {document.document_id for document in PUBLIC_DOCUMENTS}
        self.assertLessEqual(expected, actual)
        for document_id in sorted(expected):
            with self.subTest(document_id=document_id):
                document = read_public_doc(document_id)
                self.assertTrue(document["body"].startswith("#"))
                self.assertTrue(document["provenance"]["readOnly"])
                self.assertFalse(document["authority"]["mutationAllowed"])

    def test_release_truth_does_not_claim_board_or_human_completion(self) -> None:
        status = (ROOT / "IMPLEMENTATION_STATUS.md").read_text(encoding="utf-8").lower()
        index = (ROOT / "docs" / "RELEASE_DOCUMENTATION_INDEX.md").read_text(encoding="utf-8").lower()
        self.assertIn("not complete", status)
        self.assertIn("not complete", index)
        self.assertIn("genuine human", status)
        self.assertIn("unmeasured", status)
        self.assertNotIn("the full prompt's operational engineering scope is complete", status)

    def test_recovery_docs_name_current_commands_and_custody(self) -> None:
        runbook = (ROOT / "RUNBOOK.md").read_text(encoding="utf-8")
        recovery = (ROOT / "docs" / "RECOVERY_GUIDE.md").read_text(encoding="utf-8")
        for phrase in (
            "workspace-backup create", "workspace-backup verify", "workspace-backup restore",
            "project-bundle create", "project-bundle verify", "project-bundle restore",
        ):
            self.assertIn(phrase, runbook)
            self.assertIn(phrase, recovery)
        self.assertIn("cannot be restored", runbook)
        self.assertIn("fresh", recovery.lower())


if __name__ == "__main__":
    unittest.main()
