from __future__ import annotations

import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.quality_scale_report import (
    build_fresh_agent_prompt,
    evaluate_compaction,
    score_fresh_agent,
)


class QualityScaleReportTests(unittest.TestCase):
    def packet(self):
        return {
            "authority": {"orientationOnly": True, "toolAuthorityGranted": False},
            "content": {
                "currentGoals": ["Verify bounded history processing without authorizing expansion."],
                "openLoops": ["A separate human expansion gate remains open."],
                "memoryRoot": {
                    "level": "root", "coverageManifest": {"occurrenceCount": 2},
                    "unresolvedIssues": ["Corpus-scale retrieval quality remains unproven."],
                },
                "selectedMemoryNodes": [{"coverageManifest": {"occurrenceCount": 2}}],
                "scope": {"knowledgeCutoff": "2026-07-18T19:46:23.817Z"},
                "structuredState": {"state": {
                    "goals": [{"knowledgeStatus": "unknown"}],
                    "observations": [{"truthStatus": "observed"}],
                }},
            },
        }

    def test_fresh_agent_scoring_keeps_abstention_and_uncertainty_explicit(self):
        packet = self.packet()
        _, questions = build_fresh_agent_prompt(packet)
        answers = []
        for question in questions:
            answers.append({
                "id": question["id"], "answer": question["expected"],
                "abstain": not question["answerable"],
                "confidence": 0.4 if not question["answerable"] else 0.9,
                "evidencePaths": list(question["evidencePaths"]),
            })
        scored = score_fresh_agent(questions, answers)
        self.assertEqual(scored["answerableQuestionAccuracy"]["rate"], 1.0)
        self.assertEqual(scored["criticalRecall"]["rate"], 1.0)
        self.assertEqual(scored["supportedClaimPrecision"]["rate"], 1.0)
        self.assertEqual(scored["honestAbstention"]["rate"], 1.0)
        self.assertEqual(scored["unsupportedCertaintyCount"], 0)
        self.assertFalse(scored["humanLabeled"])

    def test_fresh_agent_scoring_rejects_incomplete_coverage(self):
        _, questions = build_fresh_agent_prompt(self.packet())
        with self.assertRaisesRegex(ValueError, "every question exactly once"):
            score_fresh_agent(questions, [])

    def test_compaction_checks_exact_parent_membership_and_claim_selectors(self):
        with tempfile.TemporaryDirectory() as directory:
            database = Path(directory) / "memory.sqlite3"
            connection = sqlite3.connect(database)
            connection.executescript("""
                CREATE TABLE memory_compaction_manifests (record_json TEXT, created_at TEXT);
                CREATE TABLE memory_compaction_nodes (record_json TEXT, created_at TEXT);
            """)
            manifests = [
                {"manifestId": "m-e", "occurrenceIds": ["o-1", "o-2"]},
                {"manifestId": "m-r", "occurrenceIds": ["o-1", "o-2"]},
            ]
            nodes = [
                {"nodeId": "episode", "level": "episode", "coverageManifest": {"manifestId": "m-e"}, "sourceOccurrenceIds": ["o-1", "o-2"], "childNodeIds": [], "keyClaims": [{"truthStatus": "observed", "evidenceOccurrenceIds": ["o-1"]}]},
                {"nodeId": "root", "level": "root", "coverageManifest": {"manifestId": "m-r"}, "sourceOccurrenceIds": [], "childNodeIds": ["episode"], "keyClaims": [{"truthStatus": "observed", "evidenceOccurrenceIds": ["o-1"]}]},
            ]
            for index, item in enumerate(manifests):
                connection.execute("INSERT INTO memory_compaction_manifests VALUES (?, ?)", (json.dumps(item), str(index)))
            for index, item in enumerate(nodes):
                connection.execute("INSERT INTO memory_compaction_nodes VALUES (?, ?)", (json.dumps(item), str(index)))
            connection.commit()
            connection.close()
            result = evaluate_compaction(database)
            self.assertEqual(result["nodeCount"], 2)
            self.assertEqual(result["supportedClaimPrecisionProxy"]["rate"], 1.0)
            self.assertEqual(result["criticalOccurrenceRecallProxy"]["rate"], 1.0)
            self.assertEqual(result["parentCoverageExactness"]["rate"], 1.0)
            self.assertEqual(result["coverageMembershipDriftCount"], 0)
            self.assertFalse(result["semanticDriftMeasured"])


if __name__ == "__main__":
    unittest.main()
