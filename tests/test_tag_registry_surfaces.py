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
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.tag_registry import (
    CATALOG_FILE_NAME,
    DEFAULT_SOURCE_ROOT,
    EXPECTED_REGISTRY_SHA256,
    TagRegistry,
)


TOKEN = "tag-registry-surface-token"


class TagRegistrySurfaceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = TagRegistry()
        cls.document = cls.registry.document()
        cls.locator_id = cls.registry.get("wtag-clue")["sourceForms"][0]["locators"][0]["locatorId"]

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db_path = self.root / "tag-reads-must-not-open.sqlite3"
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
        auth: bool = True,
        body: bytes | None = None,
    ) -> dict:
        headers = {"Authorization": f"Bearer {TOKEN}"} if auth else {}
        if body is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(
            self.base + path,
            data=body,
            method="GET",
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=6) as response:
            return json.loads(response.read())

    def invoke_cli(self, *command: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        return exit_code, json.loads(output.getvalue())

    @staticmethod
    def error(error: urllib.error.HTTPError) -> dict:
        return json.loads(error.read())

    def test_every_read_surface_requires_authentication(self):
        paths = [
            "/v1/tag-registry",
            "/v1/tag-registry/tags/wtag-pov",
            "/v1/tag-registry/categories/wtagcat-narrative",
            "/v1/tag-registry/families/wtagfam-voice",
            "/v1/tag-registry/aliases/wtagalias-point-of-view",
            f"/v1/tag-registry/locators/{self.locator_id}",
            "/v1/tag-registry/resolve?value=point%20of%20view",
            "/v1/tag-registry/search?q=voice&categoryId=wtagcat-narrative&familyId=wtagfam-voice",
            "/v1/tag-registry/cards/GEN-013",
            "/v1/tag-registry/replay",
            "/v1/tag-registry/audit",
        ]
        for path in paths:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path, auth=False)
            self.assertEqual(401, caught.exception.code)

    def test_api_cli_parity_covers_document_all_lookups_resolve_search_card_and_replay(self):
        document = self.api("/v1/tag-registry")
        code, cli_document = self.invoke_cli("tag-registry", "document")
        self.assertEqual(0, code)
        self.assertEqual(document, cli_document)
        self.assertEqual(EXPECTED_REGISTRY_SHA256, document["registrySha256"])

        lookups = [
            ("tags", "wtag-pov", ("tag", "wtag-pov")),
            ("categories", "wtagcat-narrative", ("category", "wtagcat-narrative")),
            ("families", "wtagfam-voice", ("family", "wtagfam-voice")),
            ("aliases", "wtagalias-point-of-view", ("alias", "wtagalias-point-of-view")),
            ("locators", self.locator_id, ("locator", self.locator_id)),
            ("cards", "GEN-013", ("card", "GEN-013")),
        ]
        for resource, identifier, command in lookups:
            with self.subTest(resource=resource):
                api_item = self.api(
                    f"/v1/tag-registry/{resource}/{urllib.parse.quote(identifier, safe='')}"
                )
                code, cli_item = self.invoke_cli("tag-registry", *command)
                self.assertEqual(0, code)
                self.assertEqual(api_item, cli_item)

        resolution = self.api("/v1/tag-registry/resolve?value=point%20of%20view")
        code, cli_resolution = self.invoke_cli("tag-registry", "resolve", "point of view")
        self.assertEqual(0, code)
        self.assertEqual(resolution, cli_resolution)
        self.assertEqual(("resolved", "wtag-pov", "alias-redirect"), (
            resolution["status"], resolution["canonicalTagId"], resolution["resolutionBasis"]
        ))

        search_path = (
            "/v1/tag-registry/search?q=voice&categoryId=wtagcat-narrative"
            "&familyId=wtagfam-voice&limit=50&offset=0"
        )
        search = self.api(search_path)
        code, cli_search = self.invoke_cli(
            "tag-registry", "search", "--query", "voice",
            "--category", "wtagcat-narrative", "--family", "wtagfam-voice",
            "--limit", "50", "--offset", "0",
        )
        self.assertEqual(0, code)
        self.assertEqual(search, cli_search)
        self.assertEqual(["wtag-voice"], [item["tagId"] for item in search["items"]])

        replay = self.api("/v1/tag-registry/replay")
        audit = self.api("/v1/tag-registry/audit")
        replay_code, cli_replay = self.invoke_cli("tag-registry", "replay")
        audit_code, cli_audit = self.invoke_cli("tag-registry", "audit")
        self.assertEqual((0, 0), (replay_code, audit_code))
        self.assertEqual(replay, audit)
        self.assertEqual(replay, cli_replay)
        self.assertEqual(replay, cli_audit)
        self.assertTrue(replay["deterministic"])
        self.assertFalse(self.db_path.exists(), "read-only registry surfaces must not open SQLite")

    def test_source_labels_singletons_acronyms_and_card_projection_remain_truthful_and_path_safe(self):
        document = self.api("/v1/tag-registry")
        audit = document["countAudit"]
        self.assertEqual((906, 387, 383), (
            audit["sourceMentionCount"],
            audit["sourceUniqueLabelCount"],
            audit["canonicalTagCount"],
        ))
        self.assertEqual((247, 242), (
            audit["sourceSingletonLabelCount"], audit["canonicalSingletonTagCount"]
        ))
        self.assertEqual((4, 12, 5, 140), (
            audit["sourceInflectionRedirectCount"],
            audit["curatorLongFormAliasCount"],
            audit["categoryCount"],
            audit["familyProjectionCount"],
        ))

        clue = self.api("/v1/tag-registry/tags/wtag-clue")
        self.assertEqual({"clue", "clues"}, {form["sourceText"] for form in clue["sourceForms"]})
        projection = self.api("/v1/tag-registry/cards/GEN-013")
        clue_reference = next(
            item for item in projection["references"] if item["sourceTagText"] == "clues"
        )
        self.assertEqual("wtag-clue", clue_reference["tagId"])
        locator = self.api(f"/v1/tag-registry/locators/{clue_reference['locatorId']}")
        self.assertEqual("clues", locator["sourceTagText"])
        self.assertEqual("exact-catalog-field-item", locator["truthStatus"])
        self.assertEqual(
            "exact-catalog-subdeck-projection-not-curated-family-taxonomy",
            self.api("/v1/tag-registry/families/wtagfam-voice")["truthStatus"],
        )
        self.assertEqual(
            "curator-supplied-query-alias-not-catalog-source-text",
            self.api("/v1/tag-registry/aliases/wtagalias-point-of-view")["truthStatus"],
        )

        public = json.dumps([document, projection, locator], ensure_ascii=False)
        self.assertNotIn("/Users/", public)
        self.assertNotIn("file://", public)
        self.assertNotIn(str(DEFAULT_SOURCE_ROOT), public)
        self.assertNotIn(str(self.root), public)

    def test_queries_and_get_bodies_are_closed_and_errors_stay_structured(self):
        bad_requests = [
            ("/v1/tag-registry?path=/private", None),
            ("/v1/tag-registry/tags/wtag-pov?extra=1", None),
            ("/v1/tag-registry/resolve", None),
            ("/v1/tag-registry/resolve?value=POV&value=NPC", None),
            ("/v1/tag-registry/search?limit=many", None),
            ("/v1/tag-registry", b"{}"),
        ]
        for path, body in bad_requests:
            with self.subTest(path=path), self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path, body=body)
            self.assertEqual(400, caught.exception.code)
            error = self.error(caught.exception)
            self.assertEqual("tag_registry_request_invalid", error["code"])
            self.assertIn("fields", error["details"])

        with self.assertRaises(urllib.error.HTTPError) as unknown:
            self.api("/v1/tag-registry/tags/wtag-does-not-exist")
        self.assertEqual(404, unknown.exception.code)
        unknown_error = self.error(unknown.exception)
        self.assertEqual("tag_registry_tag_unknown", unknown_error["code"])
        self.assertEqual({"tagId": "wtag-does-not-exist"}, unknown_error["details"])

        unresolved = self.api("/v1/tag-registry/resolve?value=not-a-source-tag")
        self.assertEqual("unknown", unresolved["status"])
        self.assertEqual([], unresolved["candidateTagIds"])

        cli_code, cli_error = self.invoke_cli("tag-registry", "family", "wtagfam-unknown")
        self.assertEqual(2, cli_code)
        self.assertEqual("tag_registry_family_unknown", cli_error["code"])
        self.assertEqual({"familyId": "wtagfam-unknown"}, cli_error["details"])

    def test_catalog_drift_fails_closed_in_api_and_cli_without_private_path(self):
        copied = self.root / "tag-custody"
        copied.mkdir()
        shutil.copy2(DEFAULT_SOURCE_ROOT / CATALOG_FILE_NAME, copied / CATALOG_FILE_NAME)
        registry = TagRegistry(copied)
        changed = copied / CATALOG_FILE_NAME
        changed.write_bytes(changed.read_bytes() + b"\n")

        with patch.object(server_module, "TagRegistry", return_value=registry):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api("/v1/tag-registry/replay")
        self.assertEqual(409, caught.exception.code)
        api_error = self.error(caught.exception)
        self.assertEqual("tag_registry_source_drift", api_error["code"])
        self.assertEqual(CATALOG_FILE_NAME, api_error["details"]["fileName"])

        with patch.object(cli, "TagRegistry", return_value=registry):
            cli_code, cli_error = self.invoke_cli("tag-registry", "replay")
        self.assertEqual(2, cli_code)
        self.assertEqual("tag_registry_source_drift", cli_error["code"])
        serialized = json.dumps([api_error, cli_error])
        self.assertNotIn(str(copied), serialized)
        self.assertNotIn("/Users/", serialized)


if __name__ == "__main__":
    unittest.main()
