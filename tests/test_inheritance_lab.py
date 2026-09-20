from __future__ import annotations

import hashlib
import io
import json
import subprocess
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.memory import MemoryStore
from hapa_wisdom_studio.memory_operations import MemoryOperations
from hapa_wisdom_studio.server import WisdomHTTPServer


ROOT = Path(__file__).resolve().parents[1]
TOKEN = "inheritance-lab-test-token"


def digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


class InheritanceLabTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        with Database(self.db_path) as db:
            MemoryStore(db)
            created = "2026-09-20T00:00:00Z"
            db.connection.execute(
                "INSERT INTO memory_compaction_manifests VALUES (?,?,?,?)",
                ("manifest-fixture", "{}", digest("manifest"), created),
            )
            db.connection.execute(
                "INSERT INTO memory_compaction_nodes VALUES (?,?,?,?,?,?,?,?)",
                (
                    "root-fixture", "manifest-fixture", "root", "real-interaction", None,
                    "{}", digest("root"), created,
                ),
            )
            packet = {
                "packetId": "packet-fixture",
                "content": {
                    "identity": {
                        "agentIdentityId": "agent-fixture",
                        "characterInstanceId": "character-fixture",
                    },
                    "scope": {
                        "realm": "real-interaction", "timeline": None,
                        "knowledgeCutoff": "2026-09-20T00:00:00Z",
                        "canonSnapshotRef": "canon:none",
                    },
                },
                "tokenAccounting": {"budget": 4096, "totalCommitted": 2048, "remaining": 2048},
                "provenance": {"rootNodeId": "root-fixture", "structuredStateId": "state-fixture"},
                "authority": {"orientationOnly": True},
            }
            db.connection.execute(
                "INSERT INTO memory_inheritance_packets VALUES (?,?,?,?,?)",
                ("packet-fixture", "root-fixture", json_dump(packet), digest("packet"), created),
            )
            for index, model in enumerate(("model-alpha", "model-beta"), 1):
                qualification = {
                    "qualificationId": f"qualification-{index}",
                    "qualificationRunId": f"qualification-run-{index}",
                    "provider": {
                        "providerId": f"provider-{index}", "modelId": model,
                        "modelRevision": f"revision-{index}",
                    },
                    "status": "qualified-for-candidate-memory-role-use",
                    "trustedChecks": {
                        "allRolesLiveExecuted": True,
                        "sameFrozenInputSnapshot": True,
                        "modelSelfCertificationAccepted": False,
                    },
                }
                db.connection.execute(
                    "INSERT INTO memory_role_qualifications VALUES (?,?,?,?,?,?)",
                    (
                        f"qualification-{index}", f"qualification-run-{index}",
                        qualification["status"], json_dump(qualification),
                        digest(f"qualification-{index}"), f"2026-09-20T00:0{index}:00Z",
                    ),
                )
                artifact = {
                    "artifactId": f"artifact-{index}", "lens": "generated-recollection",
                    "status": "candidate",
                }
                db.connection.execute(
                    "INSERT INTO memory_artifacts VALUES (?,?,?,?,?,?)",
                    (
                        f"artifact-{index}", "generated-recollection", digest(f"snapshot-{index}"),
                        json_dump(artifact), digest(f"artifact-{index}"), f"2026-09-20T00:1{index}:00Z",
                    ),
                )
                result = {
                    "sourcePacketId": "packet-fixture", "disposition": "generated",
                    "firstPersonText": f"Blind candidate output {index}.",
                    "claims": [{
                        "content": f"Claim {index}", "epistemicStatus": "remembered",
                        "truthStatus": "supported", "evidenceCapsuleIds": ["capsule-fixture"],
                        "constraintRefs": [], "beliefRef": None,
                    }],
                    "constraintAcknowledgements": [], "unavailableMediaRefs": [], "omissions": [],
                }
                record = {
                    "inheritancePacketId": "packet-fixture", "artifactId": f"artifact-{index}",
                    "result": result,
                    "invocation": {
                        "sourcePacketId": "packet-fixture", "executionId": f"execution-{index}",
                        "resultDigest": digest(f"result-{index}"),
                        "executionProvenance": {
                            "providerId": f"provider-{index}", "modelVersion": f"revision-{index}",
                            "liveExecuted": True,
                        },
                    },
                    "authority": {
                        "candidateOnly": True, "stateMutation": False, "canonMutation": False,
                        "manuscriptMutation": False, "externalPublication": False,
                    },
                }
                db.connection.execute(
                    "INSERT INTO memory_generated_recollections VALUES (?,?,?,?,?,?)",
                    (
                        f"generation-{index}", "packet-fixture", f"artifact-{index}",
                        json_dump(record), digest(f"generation-{index}"), f"2026-09-20T00:2{index}:00Z",
                    ),
                )
            db.connection.commit()
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path: str, authenticated: bool = True) -> tuple[int, dict]:
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        request = urllib.request.Request(self.base + path, headers=headers)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, json.loads(response.read())

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_ui_api_cli_projection_preserves_blind_mapping_and_reload(self) -> None:
        with Database(self.db_path) as db:
            before = {
                table: db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                for table in (
                    "memory_inheritance_packets", "memory_role_qualifications",
                    "memory_generated_recollections", "memory_artifacts", "events",
                )
            }
            direct = MemoryOperations(db).inheritance_lab_overview("packet-fixture")
            again = MemoryOperations(db).inheritance_lab_overview("packet-fixture")
        cli_value = self.invoke_cli("memory", "inheritance-lab", "--packet-id", "packet-fixture")
        status, api_value = self.request("/v1/memory/inheritance-lab?packetId=packet-fixture")

        self.assertEqual(200, status)
        self.assertEqual(2, direct["counts"]["blindSamples"])
        self.assertEqual(2, direct["counts"]["distinctHiddenModelRevisions"])
        self.assertEqual(2, direct["counts"]["correctnessPassed"])
        self.assertEqual(direct["projectionDigest"], again["projectionDigest"])
        self.assertEqual(direct["projectionDigest"], cli_value["projectionDigest"])
        self.assertEqual(direct["projectionDigest"], api_value["projectionDigest"])
        self.assertTrue(direct["recovery"]["reloadStable"])
        self.assertFalse(direct["authority"]["blindMappingDisclosed"])
        sample_text = json.dumps(direct["blindSamples"], sort_keys=True)
        self.assertNotIn("provider-1", sample_text)
        self.assertNotIn("provider-2", sample_text)
        self.assertNotIn("model-alpha", sample_text)
        self.assertNotIn("model-beta", sample_text)
        self.assertNotIn("generation-1", sample_text)
        self.assertNotIn("generation-2", sample_text)
        self.assertNotIn("execution-1", sample_text)
        self.assertNotIn("artifact-1", sample_text)
        model_text = json.dumps(direct["qualifiedModels"], sort_keys=True)
        for sample in direct["blindSamples"]:
            self.assertNotIn(sample["blindSampleId"], model_text)
        self.assertNotIn(
            "qualified-model switch over one frozen packet",
            [item["configuration"] for item in direct["notTested"]],
        )
        self.assertIn(
            "genuine human literary preference and voice preservation",
            [item["configuration"] for item in direct["notTested"]],
        )
        with Database(self.db_path) as db:
            after = {
                table: db.one(f"SELECT COUNT(*) AS n FROM {table}")["n"]
                for table in before
            }
            self.assertEqual(before, after)

    def test_authentication_closed_query_and_unknown_packet_fail_closed(self) -> None:
        status, error = self.request("/v1/memory/inheritance-lab", authenticated=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", error["code"])
        status, error = self.request("/v1/memory/inheritance-lab?surprise=1")
        self.assertEqual(400, status)
        self.assertEqual("memory_surface_contract_invalid", error["code"])
        status, error = self.request("/v1/memory/inheritance-lab?packetId=missing")
        self.assertEqual(404, status)
        self.assertEqual("memory_inheritance_packet_unknown", error["code"])


class InheritanceLabUIContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        cls.javascript = (ROOT / "web" / "inheritance-lab.js").read_text(encoding="utf-8")
        cls.css = (ROOT / "web" / "inheritance-lab.css").read_text(encoding="utf-8")
        cls.manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))

    def test_accessible_lab_exposes_all_required_evidence_classes(self) -> None:
        for value in (
            "view-inheritance-lab", "inheritance-lab-status", "inheritance-packet-select",
            "inheritance-qualified-models", "inheritance-sample-list", "inheritance-not-tested",
            "inheritance-lab-verify",
        ):
            self.assertIn(f'id="{value}"', self.html)
        for phrase in (
            "same frozen input", "available model receipts", "blind samples",
            "output · correctness · literary status · provenance", "not tested and recovery",
        ):
            self.assertIn(phrase, self.html.lower())

    def test_browser_uses_one_read_only_contract_and_checks_truth_boundary(self) -> None:
        for fragment in (
            "/v1/memory/inheritance-lab", "modelInvocationPerformed !== false",
            "blindMappingDisclosed !== false", "sourceMutationPerformed !== false",
            "projectionDigest", "qualifiedModels", "blindSamples", "literaryReview",
            "notTested", "evidenceCapsuleIds",
        ):
            self.assertIn(fragment, self.javascript)
        self.assertNotIn("method:'POST'", self.javascript)
        self.assertNotIn("/v1/memory/recollections", self.javascript)

    def test_assets_manifest_and_javascript_are_valid(self) -> None:
        self.assertIn("@media(max-width:650px)", self.css)
        self.assertIn("@media(prefers-reduced-motion:reduce)", self.css)
        subprocess.run(
            ["node", "--check", str(ROOT / "web" / "inheritance-lab.js")],
            check=True, capture_output=True, text=True,
        )
        schema = json.loads(
            (ROOT / "schemas" / "inheritance-lab-overview.schema.json").read_text(encoding="utf-8")
        )
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(
            "schemas/inheritance-lab-overview.schema.json",
            self.manifest["interfaces"]["inheritanceLabOverviewSchema"],
        )
        self.assertEqual(
            "GET /v1/memory/inheritance-lab?packetId={packetId}",
            self.manifest["memoryOperationsPlane"]["studioApi"]["inheritanceLab"],
        )
        self.assertIn("Sample-to-model mappings are absent", self.manifest["memoryOperationsPlane"]["inheritanceLabBoundary"])


if __name__ == "__main__":
    unittest.main()
