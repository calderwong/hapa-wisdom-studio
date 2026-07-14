from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.db import Database


class LegacyProposalDecisionSafetyTests(unittest.TestCase):
    def test_direct_replacement_text_is_rejected_before_any_ingest_or_lookup(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            db = Database(Path(directory) / "proposal-safety.sqlite3")
            try:
                engine = WisdomEngine(db)
                with patch.object(
                    engine.story,
                    "ingest_text",
                    side_effect=AssertionError("legacy manuscript ingest must never run"),
                ) as ingest:
                    with self.assertRaisesRegex(
                        ValueError,
                        "content-addressed branch diff",
                    ):
                        engine.decide_proposal(
                            "proposal-does-not-matter",
                            "accept",
                            "Attempt an unsafe direct replacement.",
                            replacement_text="Unreviewed replacement prose.",
                        )
                ingest.assert_not_called()
                self.assertEqual(
                    0,
                    db.one("SELECT COUNT(*) AS count FROM manuscript_versions")["count"],
                )
            finally:
                db.close()


if __name__ == "__main__":
    unittest.main()
