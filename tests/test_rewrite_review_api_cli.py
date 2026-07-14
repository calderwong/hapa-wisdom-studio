from __future__ import annotations

import io
import json
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from unittest import mock

from hapa_wisdom_studio import cli
from hapa_wisdom_studio import server as server_module
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.rewrite_review import build_rewrite_review_service
from hapa_wisdom_studio.server import WisdomHTTPServer
from tests import test_rewrite_variant_store as rewrite_fixture


def _database_state(db: Database) -> dict:
    tables = [
        row["name"]
        for row in db.all(
            """SELECT name FROM sqlite_master
               WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name"""
        )
    ]
    counts: dict[str, int] = {}
    for table in tables:
        safe = table.replace('"', '""')
        counts[table] = db.one(
            f'SELECT COUNT(*) AS count FROM "{safe}"'
        )["count"]
    return {
        "counts": counts,
        "schemaVersion": db.one("PRAGMA schema_version")["schema_version"],
        "totalChanges": db.connection.total_changes,
    }


class _TrackingDatabase(Database):
    observations: list[dict] = []

    def __enter__(self):
        self._surface_state_before = _database_state(self)
        return self

    def __exit__(self, *args: object) -> None:
        self.__class__.observations.append(
            {
                "before": self._surface_state_before,
                "after": _database_state(self),
            }
        )
        super().__exit__(*args)


class RewriteReviewAPICLIParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = rewrite_fixture.RewriteVariantStoreTests(methodName="runTest")
        self.fixture.setUp()
        self.project_id = self.fixture.project_id
        captured = self.fixture.capture("review-surface")
        self.rewrite_variant_id = captured["rewriteVariant"]["rewriteVariantId"]
        self.initial_revision_id = captured["currentRevision"]["revisionId"]
        revised = self.fixture.store.revise(
            self.project_id,
            self.rewrite_variant_id,
            self.fixture.edit_request(
                captured["currentRevision"], suffix="review-surface-edit"
            ),
            actor_id="requester:test",
        )
        self.current_revision_id = revised["currentRevision"]["revisionId"]

        # Runtime initialization happens before the read-only assertions. Every
        # HTTP/CLI review thereafter rebuilds this same graph over existing
        # schemas and calls only RewriteReviewService.get.
        build_rewrite_review_service(self.fixture.db, self.fixture.provider)

        self.token = "rewrite-review-surface-token"
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.fixture.db.path,
            token=self.token,
            provider_registry=self.fixture.provider,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        # Warm ordinary request infrastructure before asserting that the
        # review route itself is a strict zero-write operation.
        status, _ = self.request(f"/v1/projects/{self.project_id}")
        self.assertEqual(200, status)

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.fixture.tearDown()

    @property
    def review_path(self) -> str:
        return (
            f"/v1/projects/{self.project_id}/rewrite-variants/"
            f"{self.rewrite_variant_id}/review"
        )

    def request(self, path: str, *, body: dict | None = None, auth: bool = True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {"Content-Type": "application/json"}
        if auth:
            headers["Authorization"] = f"Bearer {self.token}"
        request = urllib.request.Request(
            self.base_url + path,
            data=data,
            method="GET",
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, json.loads(response.read())

    def error(self, path: str, *, body: dict | None = None, auth: bool = True):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, body=body, auth=auth)
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *arguments: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            status = cli.main(["--db", str(self.fixture.db.path), *arguments])
        self.assertEqual(0, status)
        return json.loads(output.getvalue())

    def tracked_api_review(self, path: str) -> dict:
        _TrackingDatabase.observations = []
        outside_before = _database_state(self.fixture.db)
        with mock.patch.object(server_module, "Database", _TrackingDatabase):
            status, result = self.request(path)
        self.assertEqual(200, status)
        self.assertEqual(outside_before, _database_state(self.fixture.db))
        self.assertEqual(1, len(_TrackingDatabase.observations))
        observation = _TrackingDatabase.observations[0]
        self.assertEqual(observation["before"], observation["after"])
        return result

    def tracked_cli_review(self, *arguments: str) -> dict:
        _TrackingDatabase.observations = []
        outside_before = _database_state(self.fixture.db)
        with mock.patch.object(cli, "Database", _TrackingDatabase):
            result = self.invoke_cli(*arguments)
        self.assertEqual(outside_before, _database_state(self.fixture.db))
        self.assertEqual(1, len(_TrackingDatabase.observations))
        observation = _TrackingDatabase.observations[0]
        self.assertEqual(observation["before"], observation["after"])
        return result

    def test_authenticated_api_and_cli_return_the_same_current_and_historical_aggregate(self) -> None:
        before = self.fixture.acceptance_state()

        current_api = self.tracked_api_review(self.review_path)
        current_cli = self.tracked_cli_review(
            "rewrite-variant",
            "review",
            self.project_id,
            self.rewrite_variant_id,
        )
        self.assertEqual(current_api, current_cli)
        self.assertEqual(self.current_revision_id, current_api["selectedRevisionId"])
        self.assertTrue(current_api["selectedRevisionIsCurrent"])

        query = urllib.parse.urlencode({"revisionId": self.initial_revision_id})
        historical_api = self.tracked_api_review(f"{self.review_path}?{query}")
        historical_cli = self.tracked_cli_review(
            "rewrite-variant",
            "review",
            self.project_id,
            self.rewrite_variant_id,
            "--revision",
            self.initial_revision_id,
        )
        self.assertEqual(historical_api, historical_cli)
        self.assertEqual(self.initial_revision_id, historical_api["selectedRevisionId"])
        self.assertFalse(historical_api["selectedRevisionIsCurrent"])
        self.assertFalse(historical_api["mutationPerformed"])
        self.assertFalse(historical_api["authority"]["mergeAllowed"])
        self.assertFalse(historical_api["authority"]["applyAllowed"])

        self.assertEqual(before, self.fixture.acceptance_state())

    def test_review_auth_body_query_route_and_project_scope_fail_closed(self) -> None:
        status, payload = self.error(self.review_path, auth=False)
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", payload["code"])

        cases = [
            (self.review_path + "?apply=true", "rewrite_review_contract_invalid"),
            (
                self.review_path + "?revisionId=one&revisionId=two",
                "rewrite_review_contract_invalid",
            ),
            (self.review_path + "?revisionId=", "rewrite_review_contract_invalid"),
        ]
        for path, code in cases:
            with self.subTest(path=path):
                status, payload = self.error(path)
                self.assertEqual(400, status)
                self.assertEqual(code, payload["code"])

        status, payload = self.error(self.review_path, body={"merge": True})
        self.assertEqual(400, status)
        self.assertEqual("rewrite_review_contract_invalid", payload["code"])

        status, payload = self.error(self.review_path + "/apply")
        self.assertEqual(404, status)
        self.assertEqual("rewrite_review_route_unknown", payload["code"])

        cross_project = self.review_path.replace(
            f"/projects/{self.project_id}/", "/projects/project-out-of-scope/"
        )
        status, payload = self.error(cross_project)
        self.assertEqual(404, status)
        self.assertEqual("rewrite_review_unknown", payload["code"])

        status, payload = self.error(
            self.review_path + "?" + urllib.parse.urlencode({"revisionId": "missing"})
        )
        self.assertEqual(404, status)
        self.assertEqual("rewrite_review_revision_unknown", payload["code"])

    def test_http_review_rejects_a_tampered_sealed_revision_with_stable_stage(self) -> None:
        self.fixture.db.connection.execute(
            "DROP TRIGGER rewrite_variant_revisions_no_update"
        )
        self.fixture.db.connection.execute(
            """UPDATE rewrite_variant_revisions SET record_json='{}'
               WHERE project_id=? AND revision_id=?""",
            (self.project_id, self.current_revision_id),
        )
        self.fixture.db.connection.commit()

        status, payload = self.error(self.review_path)
        self.assertEqual(409, status)
        self.assertEqual("rewrite_review_lineage_invalid", payload["code"])
        self.assertEqual("rewrite-variant", payload["details"]["stage"])


if __name__ == "__main__":
    unittest.main()
