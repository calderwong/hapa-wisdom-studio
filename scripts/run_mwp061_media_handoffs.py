from __future__ import annotations

import argparse
import hashlib
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.media_handoffs import (
    CANCEL_REQUEST_VERSION,
    RECEIPT_REQUEST_VERSION,
    REQUEST_VERSION,
    ROLLBACK_REQUEST_VERSION,
    MediaHandoffStore,
    media_owner_catalog,
    probe_media_owners,
)
from hapa_wisdom_studio.story import StoryStudio


def digest(label: str) -> str:
    return hashlib.sha256(label.encode("utf-8")).hexdigest()


def request(kind: str, owner: str) -> dict:
    return {
        "schemaVersion": REQUEST_VERSION,
        "handoffId": f"mwp061-{kind}-fixture",
        "mediaKind": kind,
        "ownerNodeId": owner,
        "scene": {
            "sceneId": "mwp061-scene",
            "sceneRevisionId": "mwp061-scene-revision",
            "sceneDigest": digest("scene"),
            "sourceRefs": [{
                "sourceType": "deterministic-fixture",
                "sourceId": "mwp061-source",
                "recordDigest": digest("source"),
            }],
        },
        "cardRefs": [{
            "cardId": "NAR-007",
            "cardRevisionId": "mwp061-card-revision",
            "recordDigest": digest("card"),
        }],
        "styleRefs": [{
            "styleId": "mwp061-style",
            "styleRevisionId": "mwp061-style-revision",
            "recordDigest": digest("style"),
        }],
        "identityRefs": [{
            "identityId": "mwp061-nonperson-fixture",
            "identityRevisionId": "mwp061-identity-revision",
            "consentStatus": "not-applicable",
            "recordDigest": digest("identity"),
        }],
        "timeline": {
            "timelineModelId": "mwp061-timeline",
            "timelineRevisionId": "mwp061-timeline-revision",
            "recordDigest": digest("timeline"),
        },
        "canonSnapshot": {
            "snapshotId": "mwp061-canon-snapshot",
            "status": "not-canon",
            "recordDigest": digest("canon"),
        },
        "generation": {
            "promptReferenceId": "mwp061-body-free-prompt-ref",
            "promptDigest": digest("prompt"),
            "parametersDigest": digest("parameters"),
        },
    }


def receipt(owner: str, receipt_id: str, receipt_type: str, **values: object) -> dict:
    return {
        "schemaVersion": RECEIPT_REQUEST_VERSION,
        "receiptId": receipt_id,
        "receiptType": receipt_type,
        "ownerNodeId": owner,
        "observedAt": "2026-09-20T14:00:00Z",
        "remoteJobId": values.get("remoteJobId"),
        "progressPercent": values.get("progressPercent"),
        "assetRefs": values.get("assetRefs", []),
        "errorCode": values.get("errorCode"),
        "sourceReceiptDigest": digest(receipt_id),
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    output = Path(args.output).expanduser().resolve()
    output.parent.mkdir(parents=True, exist_ok=True)
    catalog = media_owner_catalog()
    owner_by_kind = {item["mediaKind"]: item["ownerNodeId"] for item in catalog["owners"]}

    with tempfile.TemporaryDirectory(prefix="mwp061-") as temporary:
        with Database(Path(temporary) / "fixture.sqlite3") as db:
            project_id = StoryStudio(db).create_project("MWP-061 deterministic fixture")["id"]
            store = MediaHandoffStore(db)

            image = store.create(project_id, request("image", owner_by_kind["image"]))
            image = store.append_receipt(
                project_id,
                image["handoffId"],
                receipt(
                    image["ownerNodeId"],
                    "mwp061-image-unavailable",
                    "owner-unavailable",
                    errorCode="fixture-owner-unavailable",
                ),
            )
            image = store.rollback(
                project_id,
                image["handoffId"],
                {
                    "schemaVersion": ROLLBACK_REQUEST_VERSION,
                    "rollbackId": "mwp061-image-rollback",
                    "reasonCode": "owner-unavailable",
                    "expectedEventDigest": image["eventTailDigest"],
                },
            )

            audio = store.create(project_id, request("audio", owner_by_kind["audio"]))
            for item in (
                receipt(audio["ownerNodeId"], "mwp061-audio-ready", "owner-ready"),
                receipt(audio["ownerNodeId"], "mwp061-audio-submit", "submission-acknowledged", remoteJobId="fixture-audio-job"),
                receipt(audio["ownerNodeId"], "mwp061-audio-partial", "progress-observed", remoteJobId="fixture-audio-job", progressPercent=50),
                receipt(
                    audio["ownerNodeId"],
                    "mwp061-audio-draft",
                    "draft-artifact-received",
                    remoteJobId="fixture-audio-job",
                    progressPercent=100,
                    assetRefs=[{
                        "assetId": "fixture-audio-asset",
                        "assetDigest": digest("audio-asset"),
                        "mediaType": "audio/wav",
                        "custodyRef": "fixture-vault:audio-asset",
                        "decisionState": "draft",
                    }],
                ),
            ):
                audio = store.append_receipt(project_id, audio["handoffId"], item)
            audio = store.request_cancel(
                project_id,
                audio["handoffId"],
                {
                    "schemaVersion": CANCEL_REQUEST_VERSION,
                    "requestId": "mwp061-audio-cancel",
                    "reasonCode": "fixture-cancel",
                    "expectedEventDigest": audio["eventTailDigest"],
                },
            )
            cancellation_request_status = audio["status"]
            audio = store.append_receipt(
                project_id,
                audio["handoffId"],
                receipt(
                    audio["ownerNodeId"],
                    "mwp061-audio-cancel-ack",
                    "cancellation-acknowledged",
                    remoteJobId="fixture-audio-job",
                ),
            )

            video = store.create(project_id, request("video", owner_by_kind["video"]))
            video = store.append_receipt(
                project_id,
                video["handoffId"],
                receipt(
                    video["ownerNodeId"],
                    "mwp061-video-unavailable",
                    "owner-unavailable",
                    errorCode="fixture-owner-unavailable",
                ),
            )
            recovery = store.recover(project_id)
            fixture = {
                "image": {"status": image["status"], "eventCount": image["eventCount"]},
                "audio": {
                    "cancellationRequestStatus": cancellation_request_status,
                    "status": audio["status"],
                    "eventCount": audio["eventCount"],
                    "draftAssetCount": len(audio["draftAssetRefs"]),
                },
                "video": {"status": video["status"], "eventCount": video["eventCount"]},
                "replays": {
                    kind: store.replay(project_id, f"mwp061-{kind}-fixture")["ok"]
                    for kind in ("image", "audio", "video")
                },
                "recovery": {
                    "ok": recovery["ok"],
                    "handoffCount": recovery["handoffCount"],
                    "invalidHandoffIds": recovery["invalidHandoffIds"],
                    "databaseRowsChanged": recovery["databaseRowsChanged"],
                    "projectionRebuildable": recovery["projectionRebuildable"],
                },
            }

    report = {
        "schemaVersion": "hapa.mwp061-media-handoff-evidence.v1",
        "fixtureTruthStatus": "deterministic-contract-fixture-not-model-generation",
        "liveOwnerReadiness": probe_media_owners(),
        "fixture": fixture,
        "authority": catalog["authority"],
        "claims": {
            "externalGenerationInvoked": False,
            "stubReportedAsModelGeneration": False,
            "generatedMediaPromoted": False,
            "humanCanonReviewPerformed": False,
            "operationalProxyBoundary": "machine-verifiable transport and lineage checks only",
        },
    }
    report["reportDigest"] = digest(json.dumps(report, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(json.dumps({"ok": True, "output": str(output), "reportDigest": report["reportDigest"]}, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
