from __future__ import annotations

import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli


ROOT = Path(__file__).resolve().parents[1]
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


class SmokeReceiptTests(unittest.TestCase):
    def test_success_has_canonical_envelope_and_preserves_eight_checks(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            first = cli.smoke(str(Path(directory) / "first.sqlite3"), str(CATALOG))
            second = cli.smoke(str(Path(directory) / "second.sqlite3"), str(CATALOG))
        self.assertTrue(first["ok"])
        self.assertEqual(first["run_id"], second["run_id"])
        self.assertEqual(8, len(first["steps_results"]))
        self.assertTrue(all(step["ok"] for step in first["steps_results"]))
        self.assertTrue(all(step["error"] is None for step in first["steps_results"]))
        self.assertEqual([], first["errors"])
        self.assertEqual(2, len(first["tasks"]))
        self.assertEqual(2, len(first["artifacts"]))
        self.assertEqual(160, first["catalogImport"]["imported"])
        self.assertEqual("none", first["provenance"]["providerParticipation"])
        self.assertEqual("not-invoked", first["provenance"]["avatarParticipation"])
        self.assertFalse(first["provenance"]["acceptedHeadMutationPerformed"])
        self.assertNotIn(str(ROOT), json.dumps(first))

        schema = json.loads((ROOT / "schemas" / "smoke-receipt.schema.json").read_text(encoding="utf-8"))
        self.assertEqual(first["schemaVersion"], schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(set(first), set(schema["required"]))

    def test_failure_is_nonzero_machine_readable_and_names_exact_step(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = io.StringIO()
            missing = Path(directory) / "missing.csv"
            with redirect_stdout(output):
                code = cli.main(
                    [
                        "--db",
                        str(Path(directory) / "failure.sqlite3"),
                        "smoke",
                        "--catalog",
                        str(missing),
                    ]
                )
        receipt = json.loads(output.getvalue())
        self.assertEqual(1, code)
        self.assertFalse(receipt["ok"])
        self.assertEqual(1, len(receipt["steps_results"]))
        self.assertEqual("catalog has 160 cards", receipt["errors"][0]["step"])
        self.assertEqual([], receipt["tasks"])
        self.assertEqual([], receipt["artifacts"])
        self.assertIsNone(receipt["catalogImport"])
        self.assertNotIn(str(missing), json.dumps(receipt))


if __name__ == "__main__":
    unittest.main()
