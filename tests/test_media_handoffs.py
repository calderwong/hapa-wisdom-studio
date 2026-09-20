from __future__ import annotations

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
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.media_handoffs import (
    CANCEL_REQUEST_VERSION,
    RECEIPT_REQUEST_VERSION,
    REQUEST_VERSION,
    ROLLBACK_REQUEST_VERSION,
    MediaHandoffError,
    MediaHandoffStore,
    media_owner_catalog,
    probe_media_owners,
)
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


TOKEN = "media-handoff-test-token"
ROOT = Path(__file__).resolve().parents[1]
NOW = "2026-09-20T14:00:00Z"
DIGEST_A = "a" * 64
DIGEST_B = "b" * 64
DIGEST_C = "c" * 64
DIGEST_D = "d" * 64


class MediaHandoffTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "studio.sqlite3"
        with Database(self.db_path) as db:
            self.project_id = StoryStudio(db).create_project("Media handoff fixture")["id"]
        self.server = None
        self.thread = None
        self.base = None

    def tearDown(self) -> None:
        if self.server is not None:
            self.server.shutdown()
            self.server.server_close()
        if self.thread is not None:
            self.thread.join(timeout=3)
        self.temp.cleanup()

    def request(self, kind: str = "image", handoff_id: str | None = None) -> dict:
        owner = next(item for item in media_owner_catalog()["owners"] if item["mediaKind"] == kind)
        return {
            "schemaVersion": REQUEST_VERSION,
            "handoffId": handoff_id or f"handoff-{kind}-1",
            "mediaKind": kind,
            "ownerNodeId": owner["ownerNodeId"],
            "scene": {
                "sceneId": "scene-1",
                "sceneRevisionId": "scene-revision-7",
                "sceneDigest": DIGEST_A,
                "sourceRefs": [
                    {"sourceType": "story-artifact", "sourceId": "scene-card-1", "recordDigest": DIGEST_B}
                ],
            },
            "cardRefs": [
                {"cardId": "NAR-007", "cardRevisionId": "card-revision-7", "recordDigest": DIGEST_C}
            ],
            "styleRefs": [
                {"styleId": "style-neoblade", "styleRevisionId": "style-revision-2", "recordDigest": DIGEST_D}
            ],
            "identityRefs": [
                {
                    "identityId": "avatar-hapa",
                    "identityRevisionId": "identity-revision-4",
                    "consentStatus": "authorized",
                    "recordDigest": DIGEST_A,
                }
            ],
            "timeline": {
                "timelineModelId": "timeline-main",
                "timelineRevisionId": "timeline-revision-3",
                "recordDigest": DIGEST_B,
            },
            "canonSnapshot": {
                "snapshotId": "canon-snapshot-9",
                "status": "accepted-snapshot",
                "recordDigest": DIGEST_C,
            },
            "generation": {
                "promptReferenceId": "content-ref-prompt-1",
                "promptDigest": DIGEST_D,
                "parametersDigest": DIGEST_A,
            },
        }

    def receipt(
        self,
        owner: str,
        receipt_type: str,
        receipt_id: str,
        *,
        remote_job_id: str | None = "remote-job-1",
        progress: int | None = None,
        assets: list[dict] | None = None,
        error_code: str | None = None,
    ) -> dict:
        return {
            "schemaVersion": RECEIPT_REQUEST_VERSION,
            "receiptId": receipt_id,
            "receiptType": receipt_type,
            "ownerNodeId": owner,
            "observedAt": NOW,
            "remoteJobId": remote_job_id,
            "progressPercent": progress,
            "assetRefs": assets or [],
            "errorCode": error_code,
            "sourceReceiptDigest": DIGEST_D,
        }

    def start_server(self) -> None:
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token=TOKEN)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def api(self, method: str, path: str, body: dict | None = None, authenticated: bool = True) -> tuple[int, dict]:
        headers = {"Authorization": f"Bearer {TOKEN}"} if authenticated else {}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body).encode("utf-8")
        request = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            response = urllib.request.urlopen(request, timeout=5)
        except urllib.error.HTTPError as error:
            response = error
        return response.status, json.loads(response.read())

    def invoke_cli(self, *args: str) -> tuple[int, dict]:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), *args])
        return code, json.loads(output.getvalue())

    def test_complete_provenance_partial_draft_cancel_and_replay(self) -> None:
        with Database(self.db_path) as db:
            store = MediaHandoffStore(db)
            created = store.create(self.project_id, self.request())
            self.assertEqual("prepared-draft", created["status"])
            owner = created["ownerNodeId"]
            ready = store.append_receipt(
                self.project_id,
                created["handoffId"],
                self.receipt(owner, "owner-ready", "receipt-ready", remote_job_id=None),
            )
            self.assertEqual("owner-ready", ready["status"])
            submitted = store.append_receipt(
                self.project_id,
                created["handoffId"],
                self.receipt(owner, "submission-acknowledged", "receipt-submitted"),
            )
            self.assertEqual("submitted", submitted["status"])
            partial = store.append_receipt(
                self.project_id,
                created["handoffId"],
                self.receipt(owner, "progress-observed", "receipt-partial", progress=43),
            )
            self.assertEqual("partial", partial["status"])
            draft = store.append_receipt(
                self.project_id,
                created["handoffId"],
                self.receipt(
                    owner,
                    "draft-artifact-received",
                    "receipt-draft",
                    progress=100,
                    assets=[{
                        "assetId": "node-asset-1",
                        "assetDigest": DIGEST_A,
                        "mediaType": "image/png",
                        "custodyRef": "hapa-vault:media:asset-1",
                        "decisionState": "draft",
                    }],
                ),
            )
            self.assertEqual("draft-ready", draft["status"])
            self.assertEqual("draft", draft["draftAssetRefs"][0]["decisionState"])
            cancelled = store.request_cancel(
                self.project_id,
                draft["handoffId"],
                {
                    "schemaVersion": CANCEL_REQUEST_VERSION,
                    "requestId": "cancel-request-1",
                    "reasonCode": "operator-superseded",
                    "expectedEventDigest": draft["eventTailDigest"],
                },
            )
            self.assertEqual("cancellation-requested-unconfirmed", cancelled["status"])
            self.assertNotEqual("cancelled-confirmed", cancelled["status"])
            confirmed = store.append_receipt(
                self.project_id,
                draft["handoffId"],
                self.receipt(owner, "cancellation-acknowledged", "receipt-cancelled"),
            )
            self.assertEqual("cancelled-confirmed", confirmed["status"])
            self.assertTrue(store.replay(self.project_id, draft["handoffId"])["ok"])
            recovery = store.recover(self.project_id)
            self.assertTrue(recovery["ok"])
            self.assertEqual(0, recovery["databaseRowsChanged"])

    def test_unavailable_rollback_privacy_and_promotion_fail_closed(self) -> None:
        with Database(self.db_path) as db:
            store = MediaHandoffStore(db)
            created = store.create(self.project_id, self.request("video", "handoff-video-unavailable"))
            unavailable = store.append_receipt(
                self.project_id,
                created["handoffId"],
                self.receipt(
                    created["ownerNodeId"],
                    "owner-unavailable",
                    "receipt-unavailable",
                    remote_job_id=None,
                    error_code="connection-refused",
                ),
            )
            self.assertEqual("blocked-owner-unavailable", unavailable["status"])
            rolled_back = store.rollback(
                self.project_id,
                created["handoffId"],
                {
                    "schemaVersion": ROLLBACK_REQUEST_VERSION,
                    "rollbackId": "rollback-video-1",
                    "reasonCode": "owner-unavailable",
                    "expectedEventDigest": unavailable["eventTailDigest"],
                },
            )
            self.assertEqual("rolled-back-inert", rolled_back["status"])
            public = json.dumps(rolled_back, sort_keys=True)
            self.assertNotIn("/Users/", public)
            self.assertNotIn("Bearer ", public)
            self.assertNotIn("secret", public.lower())

            created_image = store.create(self.project_id, self.request("image", "handoff-image-promotion-denied"))
            bad = self.receipt(
                created_image["ownerNodeId"],
                "draft-artifact-received",
                "receipt-bad-promotion",
                assets=[{
                    "assetId": "asset-bad",
                    "assetDigest": DIGEST_A,
                    "mediaType": "image/png",
                    "custodyRef": "vault:asset-bad",
                    "decisionState": "accepted",
                }],
            )
            with self.assertRaises(MediaHandoffError) as caught:
                store.append_receipt(self.project_id, created_image["handoffId"], bad)
            self.assertEqual("media_handoff_promotion_forbidden", caught.exception.code)

    def test_owner_catalog_and_read_only_probe_are_explicit(self) -> None:
        catalog = media_owner_catalog()
        owners = {item["mediaKind"]: item for item in catalog["owners"]}
        self.assertEqual("hapa-media-node", owners["image"]["ownerNodeId"])
        self.assertEqual("hapa-media-node:h3", owners["audio"]["ownerNodeId"])
        self.assertEqual("hapa-video-generation-node", owners["video"]["ownerNodeId"])
        self.assertEqual("phase-1-scaffold", owners["video"]["maturity"])
        readiness = probe_media_owners(
            lambda owner: {"reachable": owner["mediaKind"] == "image", "httpStatus": 200 if owner["mediaKind"] == "image" else None}
        )
        self.assertEqual(3, readiness["count"])
        self.assertEqual(
            "read-only-health-probe-not-generation-proof",
            readiness["results"][0]["claim"],
        )

    def test_authenticated_api_cli_and_closed_routes_share_projection(self) -> None:
        self.start_server()
        request = self.request("audio", "handoff-audio-api")
        status, created = self.api("POST", f"/v1/projects/{self.project_id}/media-handoffs", request)
        self.assertEqual(200, status)
        code, shown = self.invoke_cli(
            "media-handoff", "show", self.project_id, request["handoffId"]
        )
        self.assertEqual(0, code)
        self.assertEqual(created["projectionDigest"], shown["projectionDigest"])
        status, replay = self.api(
            "GET", f"/v1/projects/{self.project_id}/media-handoffs/{request['handoffId']}/replay"
        )
        self.assertEqual(200, status)
        self.assertTrue(replay["ok"])
        status, error = self.api(
            "GET", f"/v1/projects/{self.project_id}/media-handoffs?surprise=1"
        )
        self.assertEqual(400, status)
        self.assertEqual("media_handoff_contract_invalid", error["code"])
        status, error = self.api(
            "GET", f"/v1/projects/{self.project_id}/media-handoffs", authenticated=False
        )
        self.assertEqual(401, status)
        self.assertEqual("authentication_required", error["code"])

    def test_schema_manifest_and_storyboard_ui_expose_truth_boundary(self) -> None:
        schema = json.loads((ROOT / "schemas" / "media-handoff.schema.json").read_text(encoding="utf-8"))
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        script = (ROOT / "web" / "media-handoffs.js").read_text(encoding="utf-8")
        self.assertEqual("hapa.media-handoff-projection.v1", schema["properties"]["schemaVersion"]["const"])
        self.assertEqual("schemas/media-handoff.schema.json", manifest["interfaces"]["mediaHandoffSchema"])
        self.assertIn('id="media-handoffs-panel"', html)
        self.assertIn("Every image, audio, and video artifact remains a draft", html)
        self.assertIn("remoteCancellationClaimRequiresOwnerAcknowledgement", script)
        self.assertIn("reachability is not generation proof", script)


if __name__ == "__main__":
    unittest.main()
