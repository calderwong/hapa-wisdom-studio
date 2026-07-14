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
from hapa_wisdom_studio.blind_evaluation import PROFILE_SCHEMA_VERSION
from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]


def profile_payload(name: str = "Character-led suspense reader") -> dict:
    return {
        "schemaVersion": PROFILE_SCHEMA_VERSION,
        "name": name,
        "description": "Reads for momentum without sacrificing a spare narrative voice.",
        "audienceSignals": ["adult suspense", "character-led"],
        "intendedReaderExperience": ["curiosity", "mounting unease"],
        "genreExpectations": ["clear local stakes", "earned escalation"],
        "sensitivities": ["avoid flattening ambiguity"],
        "priorities": [
            {"id": "momentum", "label": "Forward momentum", "weight": 1.0},
            {"id": "voice", "label": "Voice preservation", "weight": 0.9},
        ],
    }


class BlindEvaluationSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "blind-surfaces.sqlite3"
        with Database(self.db_path) as db:
            studio = StoryStudio(db)
            self.project = studio.create_project("Blind Surface", actor_id="human:author")
            self.other = studio.create_project("Other Project", actor_id="human:author")
            self.baseline = studio.ingest_text(
                self.project["id"],
                "# Chapter One\nMara crossed the square. The clock struck three.\n",
                actor_id="human:author",
                branch_name="baseline-secret-name",
                change_summary="Baseline secret summary",
            )
            self.candidate = studio.ingest_text(
                self.project["id"],
                "# Chapter One\nMara crossed the flooded square. The clock struck three.\n",
                actor_id="provider:writer",
                branch_name="proposal-secret-branch",
                change_summary="Advocate preferred secret rewrite",
            )
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="blind-token",
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def api(
        self,
        path: str,
        *,
        method: str = "GET",
        body: dict | str | None = None,
        authenticated: bool = True,
    ) -> dict:
        data = None
        if body is not None:
            data = (body if isinstance(body, str) else json.dumps(body)).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if authenticated:
            headers["Authorization"] = "Bearer blind-token"
        request = urllib.request.Request(
            self.base + path,
            data=data,
            headers=headers,
            method=method,
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def cli(self, *args: str, expected: int = 0) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "blind-evaluation", *args])
        self.assertEqual(expected, code)
        return json.loads(output.getvalue())

    def create_profile(self) -> dict:
        return self.api(
            f"/v1/projects/{self.project['id']}/reader-profiles",
            method="POST",
            body={
                "profile": profile_payload(),
                "reason": "Pin the intended reader before comparison.",
                "actorId": "human:author",
            },
        )

    def create_session(self, profile: dict) -> dict:
        return self.api(
            f"/v1/projects/{self.project['id']}/blind-evaluations",
            method="POST",
            body={
                "baselineVersionId": self.baseline["manuscriptVersionId"],
                "candidateVersionId": self.candidate["manuscriptVersionId"],
                "audienceProfileRevisionId": profile["revisionId"],
                "scope": None,
                "actorId": "human:author",
            },
        )

    @staticmethod
    def result_body(packet: dict, profile: dict, role: str, actor: str) -> dict:
        assessments = []
        for sample, score in zip(packet["samples"], (2.0, 3.0)):
            assessments.append(
                {
                    "slot": sample["slot"],
                    "sampleId": sample["sampleId"],
                    "scores": {
                        dimension: score for dimension in packet["scoreDimensions"]
                    },
                    "notes": f"Opaque sample {sample['slot']} assessment.",
                }
            )
        sample = packet["samples"][0]
        quote = "Mara crossed"
        start = sample["content"].index(quote)
        return {
            "role": role,
            "participant": {
                "actorId": actor,
                "participantType": "human",
                "audienceProfileRevisionId": profile["revisionId"],
                "audienceMatchRationale": "I regularly read the pinned genre and audience.",
                "executionProvenance": None,
            },
            "preferredSample": "A",
            "confidence": 0.8,
            "assessments": assessments,
            "rationale": "One opaque sample increases spatial pressure without flattening voice.",
            "tradeoffs": ["The image becomes more explicit."],
            "evidence": [
                {
                    "slot": "A",
                    "quote": quote,
                    "startOffset": start,
                    "endOffset": start + len(quote),
                    "quoteDigest": digest_text(quote),
                    "sampleDigest": sample["contentDigest"],
                }
            ],
        }

    def test_api_cli_profile_session_packet_result_seal_and_replay_parity(self) -> None:
        profile = self.create_profile()
        profile_path = (
            f"/v1/projects/{self.project['id']}/reader-profiles/{profile['profileId']}"
        )
        self.assertEqual(
            self.api(profile_path),
            self.cli("profile-show", self.project["id"], profile["profileId"]),
        )
        profile_list = self.api(f"/v1/projects/{self.project['id']}/reader-profiles")
        self.assertEqual(
            profile_list,
            self.cli("profile-list", self.project["id"]),
        )

        revised_payload = profile_payload("Revised suspense reader")
        revised = self.cli(
            "profile-revise",
            self.project["id"],
            profile["profileId"],
            json.dumps(
                {
                    "expectedParentRevisionId": profile["revisionId"],
                    "profile": revised_payload,
                    "reason": "Clarify the audience before a new comparison.",
                    "actorId": "human:author",
                }
            ),
        )
        self.assertEqual(revised["revisionNumber"], 2)
        profile = revised

        session = self.create_session(profile)
        packet_path = (
            f"/v1/projects/{self.project['id']}/blind-evaluations/"
            f"{session['sessionId']}/packet"
        )
        packet = self.api(packet_path)
        encoded = json.dumps({"session": session, "packet": packet}, sort_keys=True)
        for secret in (
            self.baseline["manuscriptVersionId"],
            self.candidate["manuscriptVersionId"],
            "baseline-secret-name",
            "proposal-secret-branch",
            "Baseline secret summary",
            "Advocate preferred secret rewrite",
            "roleBySlot",
        ):
            self.assertNotIn(secret, encoded)
        self.assertEqual(
            packet,
            self.cli("packet", self.project["id"], session["sessionId"]),
        )

        result_path = (
            f"/v1/projects/{self.project['id']}/blind-evaluations/"
            f"{session['sessionId']}/results"
        )
        roles = ("primary", "companion", "sentinel", "holistic")
        for index, role in enumerate(roles):
            body = self.result_body(
                packet,
                profile,
                role,
                f"human:reader-{index + 1}",
            )
            if index % 2 == 0:
                self.api(result_path, method="POST", body=body)
            else:
                self.cli(
                    "result-submit",
                    self.project["id"],
                    session["sessionId"],
                    json.dumps(body),
                )

        session_path = (
            f"/v1/projects/{self.project['id']}/blind-evaluations/{session['sessionId']}"
        )
        before_seal = self.api(session_path)
        self.assertEqual("ready-to-seal", before_seal["state"])
        self.assertIsNone(before_seal["seal"])
        self.assertEqual(
            before_seal,
            self.cli("session-show", self.project["id"], session["sessionId"]),
        )
        with Database(self.db_path) as db:
            project_before = db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )
            head_before = project_before["current_manuscript_version_id"]
            version_count_before = db.one(
                "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
                (self.project["id"],),
            )["n"]

        seal = self.cli(
            "seal",
            self.project["id"],
            session["sessionId"],
            json.dumps({"actorId": "human:author"}),
        )
        preferred_version_role = seal["revealedMapping"]["A"]["versionRole"]
        self.assertIn(preferred_version_role, {"baseline", "candidate"})
        self.assertEqual(
            f"{preferred_version_role}-preferred",
            seal["outcome"],
        )
        self.assertEqual(4, seal["voteCounts"][preferred_version_role])
        self.assertFalse(seal["authority"]["acceptedHeadMutationPerformed"])
        after_seal = self.api(session_path)
        self.assertEqual("sealed", after_seal["state"])
        with Database(self.db_path) as db:
            accepted_head_after = db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project["id"],),
            )["current_manuscript_version_id"]
            version_count_after = db.one(
                "SELECT COUNT(*) AS n FROM manuscript_versions WHERE project_id=?",
                (self.project["id"],),
            )["n"]
        self.assertEqual(self.candidate["manuscriptVersionId"], head_before)
        self.assertEqual(head_before, accepted_head_after)
        self.assertEqual(version_count_before, version_count_after)

        replay_path = session_path + "/replay"
        api_replay = self.api(replay_path, method="POST", body={})
        cli_replay = self.cli(
            "replay",
            self.project["id"],
            session["sessionId"],
        )
        self.assertEqual(api_replay, cli_replay)
        self.assertTrue(api_replay["healthy"])
        self.assertFalse(api_replay["authority"]["acceptedHeadMutationPerformed"])

    def test_closed_auth_project_scope_and_verified_provider_truth(self) -> None:
        profile = self.create_profile()
        session = self.create_session(profile)
        base = f"/v1/projects/{self.project['id']}/blind-evaluations"
        with self.assertRaises(urllib.error.HTTPError) as unauthorized:
            self.api(base, authenticated=False)
        self.assertEqual(401, unauthorized.exception.code)

        for path in (
            f"/v1/projects/{self.project['id']}/reader-profiles?extra=1",
            base + "?extra=1",
            base + f"/{session['sessionId']}?view=all&view=all",
        ):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path)
            self.assertEqual(400, caught.exception.code)
            payload = json.loads(caught.exception.read())
            self.assertEqual("blind_evaluation_input_invalid", payload["code"])

        with self.assertRaises(urllib.error.HTTPError) as closed_body:
            self.api(
                f"/v1/projects/{self.project['id']}/reader-profiles",
                method="POST",
                body={
                    "profile": profile_payload(),
                    "reason": "Unknown fields fail closed.",
                    "actorId": "human:author",
                    "unexpected": True,
                },
            )
        self.assertEqual(400, closed_body.exception.code)
        self.assertEqual(
            "blind_evaluation_input_invalid",
            json.loads(closed_body.exception.read())["code"],
        )

        cross_paths = (
            f"/v1/projects/{self.other['id']}/reader-profiles/{profile['profileId']}",
            f"/v1/projects/{self.other['id']}/blind-evaluations/{session['sessionId']}",
            f"/v1/projects/{self.other['id']}/blind-evaluations/{session['sessionId']}/packet",
        )
        for path in cross_paths:
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(path)
            self.assertEqual(404, caught.exception.code)
            self.assertIn("blind_evaluation_", json.loads(caught.exception.read())["code"])

        packet = self.api(
            f"/v1/projects/{self.project['id']}/blind-evaluations/"
            f"{session['sessionId']}/packet"
        )
        body = self.result_body(packet, profile, "primary", "provider:reader")
        body["participant"] = {
            "actorId": "provider:reader",
            "participantType": "provider-model",
            "audienceProfileRevisionId": profile["revisionId"],
            "audienceMatchRationale": "Configured for the pinned audience.",
            "executionProvenance": {
                "providerId": "ollama-local",
                "providerVersion": "0.24.0",
                "modelId": "reader-model",
                "modelVersion": "1.0",
                "invocationId": "blind-invocation-1",
                "verificationStatus": "unverified",
            },
        }
        result_path = (
            f"/v1/projects/{self.project['id']}/blind-evaluations/"
            f"{session['sessionId']}/results"
        )
        with self.assertRaises(urllib.error.HTTPError) as unverified:
            self.api(result_path, method="POST", body=body)
        self.assertEqual(409, unverified.exception.code)
        self.assertEqual(
            "blind_evaluation_provider_unverified",
            json.loads(unverified.exception.read())["code"],
        )
        body["participant"]["executionProvenance"]["verificationStatus"] = "verified"
        with self.assertRaises(urllib.error.HTTPError) as self_attested:
            self.api(result_path, method="POST", body=body)
        self.assertEqual(409, self_attested.exception.code)
        self.assertEqual(
            "blind_evaluation_provider_verification_unavailable",
            json.loads(self_attested.exception.read())["code"],
        )
        with Database(self.db_path) as db:
            self.assertEqual(
                0,
                db.one("SELECT COUNT(*) AS n FROM blind_evaluation_results")["n"],
            )

        cli_error = self.cli(
            "session-show",
            self.other["id"],
            session["sessionId"],
            expected=2,
        )
        self.assertEqual("blind_evaluation_session_missing", cli_error["code"])


class BlindEvaluationUIContractTests(unittest.TestCase):
    def test_manifest_docs_and_accessible_workbench_publish_the_truth_boundary(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        blind_docs = (ROOT / "docs" / "BLIND_EVALUATION.md").read_text(encoding="utf-8")
        surface_docs = (ROOT / "docs" / "API_CLI_UI.md").read_text(encoding="utf-8")
        readme = (ROOT / "README.md").read_text(encoding="utf-8")

        self.assertIn("blind-evaluation-ui-api-cli-parity", manifest["capabilities"])
        self.assertEqual(
            "schemas/blind-evaluation-packet.schema.json",
            manifest["interfaces"]["blindEvaluationPacketSchema"],
        )
        self.assertEqual(
            "human:creative-director",
            manifest["dissentPlane"]["trueTradeoffRoute"],
        )
        self.assertFalse(manifest["blindEvaluationPlane"].get("acceptedHeadMutationAllowed", False))
        self.assertIn(
            "typed IDs and verificationStatus are never trusted",
            manifest["blindEvaluationPlane"]["participationBoundary"],
        )
        route_interfaces = {
            "readerProfiles": "/reader-profiles",
            "readerProfileRevisions": "/reader-profiles/{profileId}/revisions",
            "blindEvaluations": "/blind-evaluations",
            "blindEvaluationPacket": "/blind-evaluations/{sessionId}/packet",
            "blindEvaluationResults": "/blind-evaluations/{sessionId}/results",
            "blindEvaluationSeal": "/blind-evaluations/{sessionId}/seal",
            "blindEvaluationReplay": "/blind-evaluations/{sessionId}/replay",
        }
        for interface, suffix in route_interfaces.items():
            self.assertTrue(manifest["interfaces"][interface].endswith(suffix))
        for identifier in (
            "view-blind-review",
            "blind-profile-form",
            "blind-session-form",
            "blind-session-list",
            "blind-reader-workbench",
            "blind-samples",
            "blind-result-form",
            "blind-seal-confirm",
            "blind-seal",
            "blind-replay",
        ):
            self.assertIn(f'id="{identifier}"', html)
        for fragment in (
            "Evaluation is not acceptance",
            "version IDs, branch names, change summaries, Advocate preferences, Card recommendations",
            "Primary · intended reader",
            "Companion · adjacent reader",
            "Sentinel · continuity & preserve",
            "Holistic · whole experience",
            "Provider-model submissions are unavailable",
            "Typed provider/model IDs cannot create a participation claim",
            "provider-model is never Avatar identity",
            "/reader-profiles",
            "/blind-evaluations",
            "accepted manuscript head remains unchanged",
        ):
            self.assertIn(fragment, html + javascript)
        self.assertIn(".blind-setup-grid", styles)
        self.assertIn(".blind-samples", styles)
        self.assertIn("@media (max-width: 720px) { .blind-reader-heading", styles)

        for fragment in (
            "and CLI surfaces currently accept human readers only",
            "Provider-model submissions therefore fail closed",
            "Version IDs necessarily appear in the author-only session-creation request",
            "no manuscript version",
            "accepted head",
        ):
            self.assertIn(fragment, blind_docs)
        for fragment in (
            "## Audience-matched blind revision evaluation",
            "/reader-profiles/{profileId}/revisions",
            "/blind-evaluations/{sessionId}/results",
            "/blind-evaluations/{sessionId}/seal",
            "/blind-evaluations/{sessionId}/replay",
            "verificationStatus",
        ):
            self.assertIn(fragment, surface_docs)
        self.assertIn("blind-evaluation profile-create", readme)
        self.assertIn("blind-evaluation result-submit", readme)
        self.assertIn("Blind Review", readme)

        for schema_name in (
            "reader-profile.schema.json",
            "blind-evaluation-session.schema.json",
            "blind-evaluation-packet.schema.json",
            "blind-evaluation-result.schema.json",
            "blind-evaluation-seal.schema.json",
            "blind-evaluation-replay.schema.json",
        ):
            schema = json.loads((ROOT / "schemas" / schema_name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], schema_name)

    def test_council_dissent_renderer_preserves_coequal_unresolved_truth(self) -> None:
        javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        for fragment in (
            "function renderCouncilDissent",
            "countsByCategory",
            "scope','goal','evidence','mechanism','true-tradeoff",
            "Co-equal Card seats",
            "Cheapest bounded discriminating experiment proposed",
            "human:creative-director",
            "No averaged verdict. No preferred action.",
            "cannot write prose, accept a revision, or mutate the accepted manuscript head",
            "result.dissentSynthesis",
        ):
            self.assertIn(fragment, javascript)
        self.assertIn(".council-dissent", styles)
        self.assertIn(".dissent-record.is-true-tradeoff", styles)


if __name__ == "__main__":
    unittest.main()
