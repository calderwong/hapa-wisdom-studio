from __future__ import annotations

import copy
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.semantic_quality import (
    build_semantic_quality_observation,
    validate_semantic_quality_report,
)
from hapa_wisdom_studio.semantic_quality_reference import (
    EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
    EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST,
    SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION,
    SEMANTIC_QUALITY_REFERENCE_SCOPE,
    semantic_quality_reference_suite,
    validate_semantic_quality_reference_replay,
)
from hapa_wisdom_studio.server import WisdomHTTPServer


ROOT = Path(__file__).resolve().parent.parent


class SemanticQualitySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "semantic-quality.sqlite3"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="semantic-quality-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(
        self,
        path: str,
        method: str = "GET",
        body=None,
        *,
        authenticated: bool = True,
    ):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer semantic-quality-token"
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            return error.code, json.loads(error.read()), dict(error.headers)
        with response:
            return response.status, json.loads(response.read()), dict(response.headers)

    @staticmethod
    def invoke_cli(*args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(list(args))
        return code, json.loads(output.getvalue())

    @staticmethod
    def failing_suite():
        suite = semantic_quality_reference_suite()
        for case in suite["cases"]:
            case["observation"] = build_semantic_quality_observation(
                case["source"]["text"],
                anchors=[],
                objects=[],
                relationships=[],
                claims=[],
                artifact_id=f"empty-{case['caseId']}",
            )
        return suite

    def test_reference_is_authenticated_valid_body_free_and_not_model_certification(self):
        status, denied, _ = self.request(
            "/v1/quality/semantic-extraction/reference",
            authenticated=False,
        )
        self.assertEqual(401, status)
        self.assertFalse(denied["ok"])

        status, report, headers = self.request(
            "/v1/quality/semantic-extraction/reference"
        )
        self.assertEqual(200, status)
        self.assertEqual(report, validate_semantic_quality_report(report))
        self.assertTrue(report["passed"])
        self.assertEqual(
            EXPECTED_SEMANTIC_QUALITY_REFERENCE_SUITE_DIGEST,
            report["suite"]["suiteDigest"],
        )
        self.assertEqual(
            EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
            report["reportDigest"],
        )
        self.assertEqual("false", headers["X-Hapa-Active-Model-Certified"])
        self.assertEqual(SEMANTIC_QUALITY_REFERENCE_SCOPE, headers["X-Hapa-Quality-Scope"])
        self.assertFalse(report["harness"]["manuscriptBodiesIncluded"])
        encoded = json.dumps(report, ensure_ascii=False)
        suite = semantic_quality_reference_suite()
        for case in suite["cases"]:
            self.assertNotIn(case["source"]["text"], encoded)
            for anchor in case["oracle"]["anchors"]:
                self.assertNotIn(anchor["quote"], encoded)

    def test_api_cli_evaluation_parity_and_nonzero_failure(self):
        passing_suite = semantic_quality_reference_suite()
        status, api_passing, _ = self.request(
            "/v1/quality/semantic-extraction/evaluate",
            "POST",
            {"suite": passing_suite},
        )
        cli_code, cli_passing = self.invoke_cli(
            "semantic-quality",
            "evaluate",
            json.dumps(passing_suite),
        )
        self.assertEqual(200, status)
        self.assertEqual(0, cli_code)
        self.assertEqual(api_passing, cli_passing)
        self.assertTrue(api_passing["passed"])

        failing_suite = self.failing_suite()
        status, api_failing, _ = self.request(
            "/v1/quality/semantic-extraction/evaluate",
            "POST",
            {"suite": failing_suite},
        )
        cli_code, cli_failing = self.invoke_cli(
            "semantic-quality",
            "evaluate",
            json.dumps(failing_suite),
        )
        self.assertEqual(200, status)
        self.assertEqual(2, cli_code)
        self.assertEqual(api_failing, cli_failing)
        self.assertFalse(api_failing["passed"])
        self.assertTrue(any(gate["passed"] is False for gate in api_failing["gates"]))

    def test_reference_and_replay_have_cli_api_parity(self):
        status, api_report, _ = self.request(
            "/v1/quality/semantic-extraction/reference"
        )
        cli_code, cli_report = self.invoke_cli("semantic-quality", "reference")
        self.assertEqual(200, status)
        self.assertEqual(0, cli_code)
        self.assertEqual(api_report, cli_report)

        status, api_replay, _ = self.request(
            "/v1/quality/semantic-extraction/replay",
            "POST",
            {"report": api_report},
        )
        cli_code, cli_replay = self.invoke_cli(
            "semantic-quality",
            "replay",
            json.dumps(api_report),
        )
        self.assertEqual(200, status)
        self.assertEqual(0, cli_code)
        self.assertEqual(api_replay, cli_replay)
        self.assertEqual(
            api_replay,
            validate_semantic_quality_reference_replay(api_replay),
        )
        self.assertEqual(SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION, api_replay["schemaVersion"])
        self.assertTrue(api_replay["valid"])
        self.assertFalse(api_replay["activeModelCertified"])
        self.assertEqual(api_report["reportDigest"], api_replay["reportDigest"])
        self.assertEqual(api_replay["reportDigest"], api_replay["report"]["reportDigest"])

    def test_closed_requests_and_tampered_replay_fail_structured(self):
        suite = semantic_quality_reference_suite()
        cases = [
            (
                "/v1/quality/semantic-extraction/reference?fallback=true",
                "GET",
                None,
            ),
            (
                "/v1/quality/semantic-extraction/reference",
                "GET",
                {"fallback": True},
            ),
            (
                "/v1/quality/semantic-extraction/evaluate",
                "POST",
                {},
            ),
            (
                "/v1/quality/semantic-extraction/evaluate",
                "POST",
                {"suite": suite, "claimPassed": True},
            ),
            (
                "/v1/quality/semantic-extraction/replay",
                "POST",
                {},
            ),
            (
                "/v1/quality/semantic-extraction/replay",
                "POST",
                {"report": {}, "suite": suite},
            ),
        ]
        for path, method, body in cases:
            with self.subTest(path=path, body=body):
                status, payload, _ = self.request(path, method, body)
                self.assertEqual(400, status)
                self.assertFalse(payload["ok"])
                self.assertEqual("semantic_quality_request_invalid", payload["code"])

        _, report, _ = self.request("/v1/quality/semantic-extraction/reference")
        tampered = copy.deepcopy(report)
        tampered["passed"] = False
        status, payload, _ = self.request(
            "/v1/quality/semantic-extraction/replay",
            "POST",
            {"report": tampered},
        )
        self.assertEqual(409, status)
        self.assertFalse(payload["ok"])
        self.assertEqual("semantic_quality_tamper", payload["code"])

        cli_code, cli_payload = self.invoke_cli(
            "semantic-quality",
            "replay",
            json.dumps(tampered),
        )
        self.assertEqual(2, cli_code)
        self.assertFalse(cli_payload["ok"])
        self.assertEqual("semantic_quality_tamper", cli_payload["code"])

    def test_capabilities_manifest_and_replay_schema_publish_the_boundary(self):
        status, capabilities, _ = self.request("/capabilities")
        self.assertEqual(200, status)
        self.assertIn("semantic-extraction-quality-evaluation", capabilities["features"])
        self.assertIn("semanticQuality", capabilities["truthBoundary"])
        self.assertIn("never certifies", capabilities["truthBoundary"]["semanticQuality"])
        self.assertEqual(
            EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
            capabilities["frozenDigests"]["semanticQualityReferenceReportSha256"],
        )

        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        plane = manifest["semanticQualityPlane"]
        self.assertEqual("hapa-wisdom-studio", plane["owner"])
        self.assertEqual("hapa-anvil-node", plane["evaluationConsumer"])
        self.assertIn("activeModelCertified", plane["certificationBoundary"])
        self.assertEqual(
            EXPECTED_SEMANTIC_QUALITY_REFERENCE_REPORT_DIGEST,
            plane["referenceReportSha256"],
        )
        self.assertIn("semanticQualityEvaluate", manifest["interfaces"])

        schema = json.loads(
            (ROOT / "schemas" / "semantic-quality-reference-replay.schema.json").read_text(
                encoding="utf-8"
            )
        )
        self.assertEqual(SEMANTIC_QUALITY_REFERENCE_REPLAY_VERSION, schema["properties"]["schemaVersion"]["const"])
        self.assertFalse(schema["properties"]["activeModelCertified"]["const"])

        production = (
            ROOT / "hapa_wisdom_studio" / "semantic_quality_reference.py"
        ).read_text(encoding="utf-8")
        self.assertNotIn("from tests", production)
        self.assertNotIn("import tests", production)


if __name__ == "__main__":
    unittest.main()
