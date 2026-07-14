import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.cookies import SimpleCookie
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import CANONICAL_CARD_CATALOG_ID, WisdomHTTPServer


CATALOG = "/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv"


class WisdomStudioAPITests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "api.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="test-token",
            canonical_catalog_path=CATALOG,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path, method="GET", body=None, headers=None):
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers or {})
        with urllib.request.urlopen(request, timeout=4) as response:
            return response, json.loads(response.read()) if "json" in response.headers.get("Content-Type", "") else response.read()

    def test_health_public_and_capabilities_authenticated(self):
        _, health = self.request("/health")
        self.assertTrue(health["ok"])
        self.assertIn(health["readiness"]["state"], health["readiness"]["knownStates"])
        self.assertEqual(
            self.server.provider_registry.storyboard_timeout,
            health["runtimeSettings"]["storyboardTimeoutSeconds"],
        )
        self.assertFalse(health["runtimeSettings"]["credentialValue"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/capabilities")
        self.assertEqual(401, caught.exception.code)
        _, capabilities = self.request("/capabilities", headers={"Authorization": "Bearer test-token"})
        self.assertEqual("hapa-wisdom-studio", capabilities["nodeId"])
        self.assertEqual(
            capabilities["readiness"]["state"],
            health["readiness"]["state"],
        )
        self.assertEqual(health["runtimeSettings"], capabilities["runtimeSettings"])

    def test_readiness_requires_authentication_and_matches_capabilities(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/v1/readiness")
        self.assertEqual(401, caught.exception.code)

        headers = {"Authorization": "Bearer test-token"}
        _, readiness = self.request("/v1/readiness", headers=headers)
        _, capabilities = self.request("/capabilities", headers=headers)
        self.assertEqual("hapa.ai-readiness.v1", readiness["schemaVersion"])
        self.assertEqual(readiness["state"], capabilities["readiness"]["state"])
        self.assertEqual(
            {mode: item["available"] for mode, item in readiness["modes"].items()},
            {mode: item["available"] for mode, item in capabilities["readiness"]["modes"].items()},
        )

    def test_provider_only_mode_is_409_and_writes_no_run_or_experience(self):
        headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
        _, before = self.request("/health")

        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/v1/runs",
                "POST",
                {
                    "mode": "generate",
                    "writing": "Mara crossed the harbor before dawn.",
                    "actorId": "human:test",
                },
                headers,
            )
        self.assertEqual(409, caught.exception.code)
        error = json.loads(caught.exception.read())
        self.assertEqual("mode_unavailable", error["code"])
        self.assertEqual("generate", error["mode"])
        self.assertFalse(error["modeReadiness"]["available"])

        _, after = self.request("/health")
        self.assertEqual(before["counts"]["analysis_runs"], after["counts"]["analysis_runs"])
        self.assertEqual(before["counts"]["card_experiences"], after["counts"]["card_experiences"])
        self.assertEqual(before["counts"]["revision_transactions"], after["counts"]["revision_transactions"])
        self.assertEqual(before["counts"]["proposals"], after["counts"]["proposals"])

    def test_provider_contract_is_authenticated_and_truthful(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/v1/provider-contract")
        self.assertEqual(401, caught.exception.code)
        _, contract = self.request(
            "/v1/provider-contract",
            headers={"Authorization": "Bearer test-token"},
        )
        self.assertEqual("hapa.avatar-provider-contract.v1", contract["schemaVersion"])
        self.assertEqual("adapter-runtime-available", contract["runtimeState"])
        self.assertFalse(contract["authority"]["providerMayMutateAcceptedHead"])

    def test_same_origin_session_can_create_project(self):
        request = urllib.request.Request(self.base + "/")
        with urllib.request.urlopen(request, timeout=4) as response:
            cookie_headers = response.headers.get_all("Set-Cookie")
        self.assertTrue(any("hapa_wisdom_session" in item for item in cookie_headers))
        cookies = SimpleCookie()
        for item in cookie_headers:
            cookies.load(item)
        cookie = "; ".join(f"{key}={morsel.value}" for key, morsel in cookies.items())
        headers = {
            "Content-Type": "application/json",
            "Cookie": cookie,
            "Origin": self.base,
            "X-Hapa-CSRF": cookies["hapa_wisdom_csrf"].value,
        }
        _, project = self.request("/v1/projects", "POST", {"name": "API Novel"}, headers)
        self.assertEqual("API Novel", project["name"])

    def test_hierarchy_manifest_and_append_only_correction_api(self):
        headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
        _, project = self.request("/v1/projects", "POST", {"name": "Hierarchy API"}, headers)
        text = "# Chapter One\n\nFirst paragraph. Another sentence.\n\nSecond paragraph. Final sentence."
        _, ingest = self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": text, "sourceName": "hierarchy.md"},
            headers,
        )
        self.assertIn("hierarchyManifestId", ingest)
        _, manifest = self.request(
            f"/v1/projects/{project['id']}/hierarchy?history=1", headers=headers
        )
        self.assertTrue(manifest["replay"]["verified"])
        scene = next(unit for unit in manifest["units"] if unit["type"] == "scene")
        beats = sorted(
            [unit for unit in manifest["units"] if unit["parentUnitId"] == scene["unitId"] and unit["type"] == "beat"],
            key=lambda unit: unit["startOffset"],
        )
        _, revised = self.request(
            f"/v1/projects/{project['id']}/hierarchy-corrections",
            "POST",
            {
                "operation": "split",
                "unitId": scene["unitId"],
                "offset": beats[1]["startOffset"],
                "offsetBasis": "manuscript",
                "reason": "API boundary review",
                "expectedProjectionDigest": manifest["projectionDigest"],
            },
            headers,
        )
        self.assertEqual("split", revised["appendedCorrection"]["operation"])
        self.assertEqual(1, revised["replay"]["correctionCount"])
        _, replayed = self.request(
            f"/v1/projects/{project['id']}/hierarchy?history=true", headers=headers
        )
        self.assertEqual(revised["projectionDigest"], replayed["projectionDigest"])
        self.assertEqual(1, len(replayed["corrections"]))

    def test_session_endpoint_refreshes_cookie(self):
        response, payload = self.request("/session")
        cookie = response.headers.get("Set-Cookie")
        self.assertTrue(payload["ok"])
        headers = {"Cookie": cookie.split(";", 1)[0]}
        _, projects = self.request("/v1/projects", headers=headers)
        self.assertEqual([], projects["items"])

    def test_signed_session_survives_server_restart(self):
        request = urllib.request.Request(self.base + "/")
        with urllib.request.urlopen(request, timeout=4) as response:
            cookie = response.headers.get("Set-Cookie").split(";", 1)[0]
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="test-token",
            canonical_catalog_path=CATALOG,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        _, projects = self.request("/v1/projects", headers={"Cookie": cookie})
        self.assertEqual([], projects["items"])

    def test_tampered_session_is_rejected(self):
        response, _ = self.request("/session")
        cookie = response.headers.get("Set-Cookie").split(";", 1)[0]
        name, value = cookie.split("=", 1)
        tampered = f"{name}={value[:-1]}{'A' if value[-1] != 'A' else 'B'}"
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/v1/projects", headers={"Cookie": tampered})
        self.assertEqual(401, caught.exception.code)

    def test_activation_bundle_and_card_relationship_api_parity(self):
        headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
        _, imported = self.request(
            "/v1/cards/import",
            "POST",
            {"catalogId": CANONICAL_CARD_CATALOG_ID},
            headers,
        )
        self.assertEqual(CANONICAL_CARD_CATALOG_ID, imported["catalogId"])
        self.assertEqual(278, imported["relationshipClassification"]["relationshipCount"])

        _, relationships = self.request("/v1/card-relationships", headers=headers)
        self.assertEqual(278, relationships["relationshipCount"])
        self.assertEqual(58, relationships["hardGateCount"])
        _, protects = self.request("/v1/card-relationships?relation=protects", headers=headers)
        self.assertEqual(20, protects["filteredCount"])
        self.assertTrue(all(item["relation"] == "protects" for item in protects["items"]))
        _, gate = self.request("/v1/card-dependency-gate?cardId=REV-007", headers=headers)
        self.assertEqual(["REV-002", "REV-004", "REV-006", "REV-007"], gate["requiresClosureCardIds"])
        self.assertFalse(gate["deadlock"])

        _, bundles = self.request("/v1/activation-bundles", headers=headers)
        self.assertEqual(26, bundles["countAudit"]["sourceClaimedBundles"])
        self.assertEqual(0, bundles["countAudit"]["verifiedBundles"])
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/v1/activation-bundles/retrieve",
                "POST",
                {"bundleIds": ["scene-chapter-review"]},
                headers,
            )
        self.assertEqual(409, caught.exception.code)
        retrieval = json.loads(caught.exception.read())
        self.assertEqual("bundle_not_operational", retrieval["code"])
        self.assertEqual([], retrieval["cards"])

    def test_ingest_is_content_only_closed_and_transport_attributed(self):
        headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
        _, project = self.request("/v1/projects", "POST", {"name": "Boundary API"}, headers)
        private = Path(self.temp.name) / "private.md"
        private.write_text("PRIVATE-FILE-SENTINEL", encoding="utf-8")
        link = Path(self.temp.name) / "private-link.md"
        link.symlink_to(private)
        rejected = [
            {"path": str(private)},
            {"path": "../private.md"},
            {"path": str(link)},
            {"path": "file:///private.md"},
            {"content": "safe", "sourceName": str(private)},
            {"content": "safe", "sourceName": "../private.md"},
            {"content": "safe", "sourceName": "private\u202emd"},
            {"content": "safe", "sourceName": 42},
            {"content": 42, "sourceName": "safe.md"},
            {"content": "safe", "sourceName": "safe.md", "actorId": "provider:spoof"},
        ]
        for body in rejected:
            with self.subTest(fields=sorted(body)):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    self.request(
                        f"/v1/projects/{project['id']}/ingest",
                        "POST",
                        body,
                        headers,
                    )
                self.assertEqual(400, caught.exception.code)
                public_error = caught.exception.read().decode("utf-8")
                self.assertIn(json.loads(public_error)["code"], {"ingest_request_invalid", "ingest_source_invalid"})
                self.assertNotIn(str(private), public_error)
                self.assertNotIn("PRIVATE-FILE-SENTINEL", public_error)

        with Database(self.db_path) as db:
            self.assertEqual(0, db.connection.execute("SELECT COUNT(*) FROM source_documents").fetchone()[0])

        _, imported = self.request(
            f"/v1/projects/{project['id']}/ingest",
            "POST",
            {"content": "# Uploaded\n\nBounded browser content.", "sourceName": "upload.md"},
            headers,
        )
        self.assertGreater(imported["wordCount"], 0)
        with Database(self.db_path) as db:
            source = db.one("SELECT source_name,source_path,imported_by FROM source_documents")
        self.assertEqual("upload.md", source["source_name"])
        self.assertIsNone(source["source_path"])
        self.assertEqual("requester:authenticated-api", source["imported_by"])

    def test_card_import_rejects_paths_and_noncanonical_identities(self):
        headers = {"Authorization": "Bearer test-token", "Content-Type": "application/json"}
        attempts = [
            {"path": CATALOG},
            {"catalogId": CATALOG},
            {"catalogId": "../hapa-wisdom-card-catalog"},
            {"catalogId": "file:///hapa-wisdom-card-catalog"},
            {"catalogId": CANONICAL_CARD_CATALOG_ID, "actorId": "provider:spoof"},
        ]
        for body in attempts:
            with self.subTest(body=body):
                with self.assertRaises(urllib.error.HTTPError) as caught:
                    self.request("/v1/cards/import", "POST", body, headers)
                self.assertEqual(400, caught.exception.code)
                self.assertNotIn(CATALOG, caught.exception.read().decode("utf-8"))
        with Database(self.db_path) as db:
            self.assertEqual(0, db.connection.execute("SELECT COUNT(*) FROM cards").fetchone()[0])

        catalog_link = Path(self.temp.name) / "catalog-link.csv"
        catalog_link.symlink_to(CATALOG)
        with self.assertRaisesRegex(ValueError, "symlink"):
            WisdomHTTPServer(
                ("127.0.0.1", 0),
                db_path=Path(self.temp.name) / "rejected.sqlite3",
                token="test-token",
                canonical_catalog_path=catalog_link,
            )


if __name__ == "__main__":
    unittest.main()
