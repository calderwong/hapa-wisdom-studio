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
from hapa_wisdom_studio.card_quality import default_card_reasoning_quality_suite
from hapa_wisdom_studio.server import WisdomHTTPServer


class CardQualitySurfaceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "quality.sqlite3"
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token="quality-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, path, method="GET", body=None, *, authenticated=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer quality-token"
        request = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        with urllib.request.urlopen(request, timeout=4) as response:
            return json.loads(response.read())

    @staticmethod
    def failing_suite():
        suite = copy.deepcopy(default_card_reasoning_quality_suite())
        run = suite["cases"][0]["observation"]["protocolRuns"][0]
        run["successTest"] = {"method": "Review it.", "criterion": "It is better."}
        return suite

    def invoke_cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(list(args))
        return code, json.loads(output.getvalue())

    def test_reference_report_is_authenticated_and_passes_the_claim_gate(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request("/v1/quality/card-reasoning", authenticated=False)
        self.assertEqual(401, caught.exception.code)

        report = self.request("/v1/quality/card-reasoning")
        self.assertEqual("hapa.card-reasoning-quality-report.v1", report["schemaVersion"])
        self.assertTrue(report["gate"]["passed"])
        self.assertTrue(report["gate"]["genuineCardReasoningClaimAllowed"])
        self.assertEqual(8, len(report["aggregate"]["metrics"]))
        self.assertEqual(2, report["aggregate"]["adversarialCaseCount"])

    def test_api_and_cli_apply_the_same_fail_closed_evaluation(self):
        suite = self.failing_suite()
        api_report = self.request(
            "/v1/quality/card-reasoning/evaluate",
            "POST",
            {"suite": suite},
        )
        code, cli_report = self.invoke_cli("card-quality", "--suite", json.dumps(suite))

        self.assertEqual(2, code)
        self.assertFalse(api_report["gate"]["passed"])
        self.assertFalse(cli_report["gate"]["passed"])
        self.assertIn("successTestQuality", api_report["cases"][0]["failures"])
        self.assertTrue(any(item["metric"] == "successTestQuality" for item in api_report["regressions"]))
        self.assertEqual(
            {key: value for key, value in api_report.items() if key != "generatedAt"},
            {key: value for key, value in cli_report.items() if key != "generatedAt"},
        )

    def test_evaluation_request_rejects_uncontracted_fields(self):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(
                "/v1/quality/card-reasoning/evaluate",
                "POST",
                {"suite": default_card_reasoning_quality_suite(), "claimPassed": True},
            )
        self.assertEqual(400, caught.exception.code)


if __name__ == "__main__":
    unittest.main()
