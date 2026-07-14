from __future__ import annotations

import io
import json
import os
import shutil
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio import cli
from hapa_wisdom_studio import server as server_module
from hapa_wisdom_studio.server import CAPABILITIES, WisdomHTTPServer
from hapa_wisdom_studio.subdeck_taxonomy import (
    CATALOG_FILE_NAME,
    DEFAULT_SOURCE_ROOT,
    EXPECTED_TAXONOMY_SHA256,
    SubdeckTaxonomy,
)


TOKEN = "subdeck-taxonomy-surface-token"


class SubdeckTaxonomySurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.taxonomy = SubdeckTaxonomy()
        cls.document = cls.taxonomy.document()
        cls.track_id = cls.document["tracks"][0]["trackId"]
        cls.family_id = cls.document["families"][0]["familyId"]
        cls.facet_id = cls.document["secondaryFacets"][0]["facetId"]
        cls.exact_label = "Point of view"
        cls.card_id = "NAR-001"

    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "taxonomy-reads-must-not-open.sqlite3"
        self.environment = patch.dict(os.environ, {"HAPA_WISDOM_STUDIO_QUIET": "1"})
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token=TOKEN,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.addCleanup(self._stop_server)

    def _stop_server(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def api(
        self,
        path: str,
        *,
        authenticated: bool = True,
        body: bytes | None = None,
    ) -> dict:
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path,
            data=body,
            method="GET",
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())

    def invoke_cli(self, *command: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "learning-taxonomy", *command])
        return code, json.loads(output.getvalue())

    @staticmethod
    def error(error: urllib.error.HTTPError) -> dict:
        return json.loads(error.read())

    def test_every_taxonomy_read_requires_authentication(self) -> None:
        encoded_label = urllib.parse.quote(self.exact_label, safe="")
        paths = [
            "/v1/subdeck-taxonomy",
            f"/v1/subdeck-taxonomy/tracks/{self.track_id}",
            f"/v1/subdeck-taxonomy/families/{self.family_id}",
            f"/v1/subdeck-taxonomy/facets/{self.facet_id}",
            f"/v1/subdeck-taxonomy/assignments/{encoded_label}",
            f"/v1/subdeck-taxonomy/cards/{self.card_id}",
            "/v1/subdeck-taxonomy/replay",
        ]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path, authenticated=False)
            self.assertEqual(401, caught.exception.code)

    def test_capabilities_and_node_manifest_register_the_frozen_boundary(self) -> None:
        self.assertIn("frozen-subdeck-learning-taxonomy", CAPABILITIES["features"])
        self.assertIn("exact-subdeck-label-learning-navigation", CAPABILITIES["features"])
        self.assertEqual(
            EXPECTED_TAXONOMY_SHA256,
            CAPABILITIES["frozenDigests"]["subdeckLearningTaxonomySha256"],
        )
        boundary = CAPABILITIES["truthBoundary"]["subdeckLearningTaxonomy"]
        self.assertIn("Hapa Wisdom Studio curation", boundary)
        self.assertIn("Hapa Anvil", boundary)

        root = Path(__file__).resolve().parent.parent
        manifest = json.loads((root / "hapa-node.json").read_text(encoding="utf-8"))
        plane = manifest["subdeckLearningTaxonomyPlane"]
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, plane["taxonomySha256"])
        self.assertIn("Hapa Anvil", plane["consumerBoundary"])
        self.assertEqual(
            "http://127.0.0.1:8800/v1/subdeck-taxonomy",
            manifest["interfaces"]["subdeckLearningTaxonomy"],
        )
        for key in (
            "subdeckLearningTaxonomySchema",
            "subdeckLearningTaxonomyReplaySchema",
        ):
            self.assertTrue((root / manifest["interfaces"][key]).is_file())

    def test_api_cli_parity_exact_labels_frozen_digest_and_origin_boundary(self) -> None:
        api_document = self.api("/v1/subdeck-taxonomy")
        code, cli_document = self.invoke_cli("document")
        self.assertEqual(0, code)
        self.assertEqual(api_document, cli_document)
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, api_document["taxonomySha256"])
        self.assertEqual((5, 20, 12, 140, 160), (
            len(api_document["tracks"]),
            len(api_document["families"]),
            len(api_document["secondaryFacets"]),
            len(api_document["assignments"]),
            len(api_document["cardMappings"]),
        ))

        lookups = [
            ("tracks", self.track_id, ("track", self.track_id)),
            ("families", self.family_id, ("family", self.family_id)),
            ("facets", self.facet_id, ("facet", self.facet_id)),
            ("assignments", self.exact_label, ("subdeck", self.exact_label)),
            ("cards", self.card_id, ("card", self.card_id)),
        ]
        public: list[dict] = [api_document]
        for resource, identifier, command in lookups:
            with self.subTest(resource=resource):
                api_item = self.api(
                    "/v1/subdeck-taxonomy/"
                    + resource
                    + "/"
                    + urllib.parse.quote(identifier, safe="")
                )
                cli_code, cli_item = self.invoke_cli(*command)
                self.assertEqual(0, cli_code)
                self.assertEqual(api_item, cli_item)
                public.append(api_item)

        assignment = public[4]
        self.assertEqual(self.exact_label, assignment["exactSubdeckLabel"])
        self.assertEqual(
            "curator-classified-primary-family-preserving-exact-source-subdeck",
            assignment["truthStatus"],
        )
        self.assertIn(
            "explicit origin-writer curation",
            api_document["truthBoundary"]["curatedNavigation"],
        )
        self.assertIn(
            "Hapa Anvil",
            api_document["truthBoundary"]["consumerBoundary"],
        )
        self.assertIn(
            "retains authoring custody",
            api_document["truthBoundary"]["consumerBoundary"],
        )

        replay = self.api("/v1/subdeck-taxonomy/replay")
        replay_code, cli_replay = self.invoke_cli("replay")
        self.assertEqual(0, replay_code)
        self.assertEqual(replay, cli_replay)
        self.assertTrue(replay["deterministic"])
        self.assertEqual(EXPECTED_TAXONOMY_SHA256, replay["pinnedTaxonomySha256"])
        public.append(replay)

        serialized = json.dumps(public, ensure_ascii=False)
        self.assertNotIn("/Users/", serialized)
        self.assertNotIn("file://", serialized)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), serialized)
        self.assertNotIn(str(self.root), serialized)
        self.assertFalse(
            self.db_path.exists(),
            "read-only taxonomy surfaces must not open the Studio database",
        )

    def test_queries_get_bodies_unknown_ids_and_exact_lookup_fail_closed(self) -> None:
        bad_requests = [
            ("/v1/subdeck-taxonomy?sourceRoot=/private", None),
            (f"/v1/subdeck-taxonomy/tracks/{self.track_id}?extra=1", None),
            ("/v1/subdeck-taxonomy/replay?audit=true", None),
            ("/v1/subdeck-taxonomy", b"{}"),
        ]
        for path, body in bad_requests:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path, body=body)
            self.assertEqual(400, caught.exception.code)
            error = self.error(caught.exception)
            self.assertEqual("subdeck_taxonomy_request_invalid", error["code"])
            self.assertIn("fields", error["details"])

        unknowns = [
            ("/v1/subdeck-taxonomy/tracks/wlearntrack-unknown", "subdeck_taxonomy_track_unknown"),
            ("/v1/subdeck-taxonomy/families/wlearnfam-unknown", "subdeck_taxonomy_family_unknown"),
            ("/v1/subdeck-taxonomy/facets/wlearnfacet-unknown", "subdeck_taxonomy_facet_unknown"),
            ("/v1/subdeck-taxonomy/assignments/point%20of%20view", "subdeck_taxonomy_label_unknown"),
            ("/v1/subdeck-taxonomy/cards/NAR-999", "subdeck_taxonomy_card_unknown"),
            ("/v1/subdeck-taxonomy/search/guess", "subdeck_taxonomy_route_unknown"),
        ]
        for path, code in unknowns:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path)
            self.assertEqual(404, caught.exception.code)
            error = self.error(caught.exception)
            self.assertEqual(code, error["code"])
            self.assertEqual({"ok", "code", "message", "details"}, set(error))

        cli_code, cli_error = self.invoke_cli("subdeck", "point of view")
        self.assertEqual(2, cli_code)
        self.assertEqual("subdeck_taxonomy_label_unknown", cli_error["code"])
        self.assertEqual("point of view", cli_error["details"]["exactSubdeckLabel"])

    def test_source_drift_conflicts_in_api_and_cli_without_private_paths(self) -> None:
        copied = self.root / "taxonomy-custody"
        copied.mkdir()
        shutil.copy2(DEFAULT_SOURCE_ROOT / CATALOG_FILE_NAME, copied / CATALOG_FILE_NAME)
        taxonomy = SubdeckTaxonomy(copied)
        changed = copied / CATALOG_FILE_NAME
        changed.write_bytes(changed.read_bytes() + b"\n")

        with patch.object(server_module, "SubdeckTaxonomy", return_value=taxonomy):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api("/v1/subdeck-taxonomy/replay")
        self.assertEqual(409, caught.exception.code)
        api_error = self.error(caught.exception)
        self.assertEqual("subdeck_taxonomy_source_drift", api_error["code"])
        self.assertEqual(CATALOG_FILE_NAME, api_error["details"]["fileName"])

        with patch.object(cli, "SubdeckTaxonomy", return_value=taxonomy):
            cli_code, cli_error = self.invoke_cli("replay")
        self.assertEqual(2, cli_code)
        self.assertEqual("subdeck_taxonomy_source_drift", cli_error["code"])
        serialized = json.dumps([api_error, cli_error])
        self.assertNotIn(str(copied), serialized)
        self.assertNotIn("/Users/", serialized)


if __name__ == "__main__":
    unittest.main()
