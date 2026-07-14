import copy
import io
import importlib.util
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.server import WisdomHTTPServer


ROOT = Path(__file__).resolve().parent / "fixtures" / "golden_narratives"
SPEC = importlib.util.spec_from_file_location("golden_narrative_loader", ROOT / "loader.py")
loader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader
SPEC.loader.exec_module(loader)
CATALOG = Path.home() / "Desktop" / "boba-tea-strum-set" / "hapa_card_catalog.csv"


class GoldenNarrativeFixtureTests(unittest.TestCase):
    def test_manifest_and_every_fixture_validate(self):
        manifest = loader.manifest()
        self.assertEqual("hapa.golden-narrative-fixture-set.v1", manifest["schemaVersion"])
        self.assertEqual("SYNTHETIC_PUBLIC", manifest["classification"])
        self.assertEqual("approved-test-oracle", manifest["review"]["status"])
        self.assertEqual(3, len(manifest["fixtures"]))
        results = [loader.validate_fixture(item["fixtureId"], card_catalog=CATALOG) for item in manifest["fixtures"]]
        self.assertEqual({"short-scene", "multi-chapter", "novel-scale-synthetic"}, {item["scale"] for item in results})
        self.assertTrue(all(item["anchors"] and item["cardEvidence"] and item["storyboardBeats"] and item["rewriteExpectations"] for item in results))

    def test_novel_recipe_is_deterministic_and_novel_scale(self):
        first = loader.load_fixture("glass-orchard-novel-scale")
        second = loader.load_fixture("glass-orchard-novel-scale")
        self.assertEqual(first["text"], second["text"])
        self.assertEqual(66663, len(first["text"].split()))
        self.assertEqual("c499c9ff9738aab87957673fb71376baea1bd4b71c2d6b3b653675c7f0f58f0f", loader.digest_text(first["text"]))
        self.assertNotIn("/Users/", first["text"])

    def test_fabricated_or_off_by_one_anchor_fails_closed(self):
        loaded = loader.load_fixture("third-bell-short-scene")
        original = loader.load_fixture
        tampered = copy.deepcopy(loaded)
        tampered["expected"]["anchors"]["opening-key"]["start"] += 1
        loader.load_fixture = lambda fixture_id: tampered
        try:
            with self.assertRaisesRegex(loader.GoldenFixtureError, "offsets"):
                loader.validate_fixture("third-bell-short-scene")
        finally:
            loader.load_fixture = original

    def test_browser_loader_validates_the_same_oracle(self):
        script = """
          import fs from 'node:fs/promises';
          import {validateExpected} from './tests/fixtures/golden_narratives/loader.mjs';
          const text = await fs.readFile('./tests/fixtures/golden_narratives/short_scene/source.md', 'utf8');
          const expected = JSON.parse(await fs.readFile('./tests/fixtures/golden_narratives/short_scene/expected.json', 'utf8'));
          process.stdout.write(JSON.stringify(validateExpected(text, expected)));
        """
        result = subprocess.run(["node", "--input-type=module", "--eval", script], cwd=Path(__file__).resolve().parent.parent, check=True, text=True, capture_output=True)
        value = json.loads(result.stdout)
        self.assertEqual("third-bell-short-scene", value["fixtureId"])
        self.assertEqual(6, value["anchors"])

    def test_same_fixture_serves_cli_and_api_ingestion_tests(self):
        loaded = loader.load_fixture("third-bell-short-scene")
        source_path = ROOT / loaded["entry"]["sourcePath"]
        with tempfile.TemporaryDirectory() as directory:
            cli_db = str(Path(directory) / "cli.sqlite3")
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, cli.main(["--db", cli_db, "project", "create", "Golden CLI"]))
            project = json.loads(output.getvalue())
            output = io.StringIO()
            with redirect_stdout(output):
                self.assertEqual(0, cli.main(["--db", cli_db, "ingest", project["id"], str(source_path)]))
            cli_ingest = json.loads(output.getvalue())

            server = WisdomHTTPServer(("127.0.0.1", 0), db_path=Path(directory) / "api.sqlite3", token="golden-token")
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            base = f"http://127.0.0.1:{server.server_address[1]}"
            headers = {"Authorization": "Bearer golden-token", "Content-Type": "application/json"}
            try:
                create = urllib.request.Request(base + "/v1/projects", data=json.dumps({"name": "Golden API"}).encode(), method="POST", headers=headers)
                with urllib.request.urlopen(create, timeout=4) as response:
                    api_project = json.loads(response.read())
                ingest = urllib.request.Request(
                    base + f"/v1/projects/{api_project['id']}/ingest",
                    data=json.dumps({"content": loaded["text"], "sourceName": "third-bell.md"}).encode(),
                    method="POST",
                    headers=headers,
                )
                with urllib.request.urlopen(ingest, timeout=4) as response:
                    api_ingest = json.loads(response.read())
            finally:
                server.shutdown(); server.server_close(); thread.join(timeout=2)
        self.assertEqual(loaded["expected"]["source"]["sha256"], cli_ingest["contentDigest"])
        self.assertEqual(cli_ingest["contentDigest"], api_ingest["contentDigest"])


if __name__ == "__main__":
    unittest.main()
