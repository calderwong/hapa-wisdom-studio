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
from unittest.mock import patch

from hapa_wisdom_studio import cli
import hapa_wisdom_studio.server as server_module
from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.card_answer_service import CardAnswerService
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.distillation_store import SemanticDistillationStore
from hapa_wisdom_studio.providers import ProviderRegistry, ProviderRuntimeError
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.storyboard_generator import StoryboardGenerationError
from hapa_wisdom_studio.storyboard_service import StoryboardGenerationService


ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT.parent / "boba-tea-strum-set" / "hapa_card_catalog.csv"
SOURCE = """# Chapter One

Mara reaches the sealed harbor gate before dawn. Mara needs to enter without exposing Ivo.

Mara offers the obsolete harbor token. The captain says Ivo's name, forcing Mara toward the old wall.

Because the captain recognizes the token, Mara runs for the wall. Her escape makes Ivo visible to the watch.
"""
QUOTE_ONE = "Mara offers the obsolete harbor token."
QUOTE_TWO = "The captain says Ivo's name, forcing Mara toward the old wall."


class AllowTestCardAnswerService(CardAnswerService):
    """Test boundary: route public surfaces through the verified fake provider."""

    def plan(self, *args, **kwargs):
        kwargs["allow_test"] = True
        return super().plan(*args, **kwargs)

    def run(self, *args, **kwargs):
        kwargs["allow_test"] = True
        return super().run(*args, **kwargs)


class AllowTestStoryboardGenerationService(StoryboardGenerationService):
    """Test boundary: preserve production defaults while exercising the surface."""

    def generate(self, *args, **kwargs):
        kwargs["allow_test"] = True
        return super().generate(*args, **kwargs)


class CardAnswerStoryboardSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "surface.sqlite3"
        self.registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
            timeout=0.1,
        )
        self.registry.config["selection"] = {
            "providerId": "fake-test",
            "modelId": "fake-structured-v1",
        }
        probe = self.registry.probe(
            "fake-test",
            depth="canary",
            model_id="fake-structured-v1",
        )
        self.assertTrue(probe["cardAnswerVerified"])
        self.assertTrue(probe["storyboardVerified"])
        self._seed_fixture()

        self.surface_patchers = [
            patch.object(server_module, "CardAnswerService", AllowTestCardAnswerService),
            patch.object(
                server_module,
                "StoryboardGenerationService",
                AllowTestStoryboardGenerationService,
            ),
        ]
        for patcher in self.surface_patchers:
            patcher.start()
        self.server = WisdomHTTPServer(
            ("127.0.0.1", 0),
            db_path=self.db_path,
            token="surface-token",
            provider_registry=self.registry,
        )
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.headers = {
            "Authorization": "Bearer surface-token",
            "Content-Type": "application/json",
        }

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        for patcher in reversed(self.surface_patchers):
            patcher.stop()
        self.temp.cleanup()

    def _seed_fixture(self) -> None:
        with Database(self.db_path) as db:
            imported = CardCatalog(db).import_csv(CATALOG, "surface-fixture")
            self.assertEqual(160, imported["rows"])
            studio = StoryStudio(db)
            project = studio.create_project("Card and Storyboard Surface Harbor")
            ingest = studio.ingest_text(project["id"], SOURCE, "harbor.md")
            studio.distill(project["id"])
            hierarchy = studio.hierarchy_manifest(project["id"])
            unit = next(
                item
                for item in hierarchy["units"]
                if item["unitId"] == hierarchy["rootUnitId"]
            )
            request = build_distillation_request(
                {
                    "projectId": project["id"],
                    "manuscriptVersionId": ingest["manuscriptVersionId"],
                    "manuscriptDigest": hierarchy["manuscriptDigest"],
                    "hierarchyManifestId": hierarchy["manifestId"],
                    "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                    "unitId": unit["unitId"],
                    "unitType": unit["type"],
                    "startOffset": unit["startOffset"],
                    "endOffset": unit["endOffset"],
                    "unitDigest": unit["contentDigest"],
                    "sourceChunkIds": unit["sourceChunkIds"],
                },
                SOURCE,
                {
                    "invocationId": "surface-semantic-fixture",
                    "providerId": "fixture-semantic-provider",
                    "providerVersion": "1.0.0",
                    "adapterId": "fixture-semantic-adapter",
                    "adapterVersion": "1.0.0",
                    "modelId": "fixture-semantic-model",
                    "modelVersion": "2026.07.13",
                    "promptTemplate": {
                        "id": "surface-semantic-prompt",
                        "version": "1.0.0",
                        "digest": "a" * 64,
                    },
                    "requestedAt": "2026-07-13T00:00:00Z",
                },
            )
            provider_result = {
                "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
                "requestId": request["requestId"],
                "candidates": [
                    {
                        "candidateKey": "causal:token-recognition-flight",
                        "semanticKind": "causal",
                        "statement": (
                            "Recognition of the obsolete token causes Mara to flee "
                            "toward the wall."
                        ),
                        "status": "supported",
                        "confidence": 0.96,
                        "subject": {
                            "kind": "event",
                            "label": "captain recognizes token",
                        },
                        "predicate": "causes",
                        "object": {
                            "kind": "event",
                            "label": "Mara flees toward wall",
                        },
                        "scopeQuote": QUOTE_ONE,
                        "evidenceQuotes": [QUOTE_TWO],
                        "counterevidenceQuotes": [],
                        "evidenceGap": None,
                        "alternatives": [],
                    }
                ],
            }
            batch = seal_distillation_candidates(request, provider_result)
            SemanticDistillationStore(db).append_batch(batch)
            run = WisdomEngine(
                db,
                self.registry,
                allow_test_provider=True,
            ).run(
                {
                    "projectId": project["id"],
                    "mode": "evaluate",
                    "executionPath": "verified-provider",
                    "cardIds": ["NAR-009"],
                    "intentStatement": (
                        "Make the gate sequence causal without changing manuscript prose."
                    ),
                },
                actor_id="human:surface-test",
            )
            self.project_id = project["id"]
            self.version_id = ingest["manuscriptVersionId"]
            self.unit_id = unit["unitId"]
            self.candidate_revision_id = batch["candidateLayer"]["candidates"][0][
                "revisionId"
            ]
            self.protocol_run_id = run["cardRuns"][0]["protocolRunId"]
            self.accepted_head = studio.get_project(project["id"])[
                "current_manuscript_version_id"
            ]

    def request(self, path, method="GET", body=None, *, authenticated=True):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = self.headers if authenticated else {
            "Content-Type": "application/json"
        }
        request = urllib.request.Request(
            self.base + path,
            data=data,
            method=method,
            headers=headers,
        )
        with urllib.request.urlopen(request, timeout=8) as response:
            return json.loads(response.read())

    def request_error(self, path, method="GET", body=None, *, authenticated=True):
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.request(path, method, body, authenticated=authenticated)
        return caught.exception.code, json.loads(caught.exception.read())

    def invoke_cli(self, *command):
        output = io.StringIO()
        with (
            patch.object(cli, "ProviderRegistry", return_value=self.registry),
            patch.object(cli, "CardAnswerService", AllowTestCardAnswerService),
            patch.object(
                cli,
                "StoryboardGenerationService",
                AllowTestStoryboardGenerationService,
            ),
            redirect_stdout(output),
        ):
            exit_code = cli.main(["--db", str(self.db_path), *command])
        self.assertEqual(0, exit_code)
        return json.loads(output.getvalue())

    @staticmethod
    def artifact_signature(result):
        return sorted(
            (
                item["artifactType"],
                item["revision"]["decisionState"],
                item["revision"]["links"]["hierarchy"]["manuscriptVersionId"],
            )
            for item in result["artifacts"]
        )

    def test_commands_authentication_closed_requests_and_test_gate_are_visible(self):
        parser = cli.parser()
        commands = [
            ["card-answer-plan", self.project_id],
            ["card-answer-run", self.project_id],
            ["card-answer-coverage", self.project_id],
            ["storyboard-generation-inputs", self.project_id],
            [
                "storyboard-generate",
                self.project_id,
                "parser-visible",
                "--source-unit",
                self.unit_id,
                "--semantic-candidate",
                self.candidate_revision_id,
                "--card-run",
                self.protocol_run_id,
            ],
        ]
        self.assertEqual(
            [item[0] for item in commands],
            [parser.parse_args(item).command for item in commands],
        )

        with Database(self.db_path) as db:
            with self.assertRaises(ProviderRuntimeError) as rejected_card_answers:
                CardAnswerService(db, self.registry).plan(self.project_id)
            self.assertEqual(
                "provider_not_production_eligible",
                rejected_card_answers.exception.code,
            )
            before = db.counts()["story_artifacts"]
            with self.assertRaises((ProviderRuntimeError, StoryboardGenerationError)):
                StoryboardGenerationService(db, self.registry).generate(
                    self.project_id,
                    generation_key="production-gate",
                    source_unit_ids=[self.unit_id],
                    semantic_candidate_revision_ids=[self.candidate_revision_id],
                    card_protocol_run_ids=[self.protocol_run_id],
                )
            self.assertEqual(before, db.counts()["story_artifacts"])

        status, _ = self.request_error(
            f"/v1/projects/{self.project_id}/card-answers",
            authenticated=False,
        )
        self.assertEqual(401, status)
        status, _ = self.request_error(
            f"/v1/projects/{self.project_id}/storyboard-generations",
            "POST",
            {},
            authenticated=False,
        )
        self.assertEqual(401, status)

        status, error = self.request_error(
            f"/v1/projects/{self.project_id}/card-answer-plan",
            "POST",
            {"cardsPerRequest": 40, "untrustedOverride": True},
        )
        self.assertEqual(409, status)
        self.assertIn("unsupported fields", error["error"])
        status, error = self.request_error(
            f"/v1/projects/{self.project_id}/storyboard-generations",
            "POST",
            {
                "generationKey": "closed-request",
                "sourceUnitIds": [self.unit_id],
                "semanticCandidateRevisionIds": [self.candidate_revision_id],
                "cardProtocolRunIds": [self.protocol_run_id],
                "untrustedOverride": True,
            },
        )
        self.assertEqual(409, status)
        self.assertIn("unsupported fields", error["error"])

    def test_card_answer_api_and_cli_share_complete_filtered_160_card_projection(self):
        plan = self.request(
            f"/v1/projects/{self.project_id}/card-answer-plan",
            "POST",
            {"cardsPerRequest": 40},
        )
        self.assertEqual(160, plan["expectedCardCount"])
        self.assertEqual(4, plan["requestCount"])
        self.assertEqual(
            160,
            sum(len(request["cards"]) for request in plan["requests"]),
        )

        api_run = self.request(
            f"/v1/projects/{self.project_id}/card-answers",
            "POST",
            {"cardsPerRequest": 40},
        )
        self.assertEqual(160, api_run["answerCount"])
        self.assertTrue(api_run["coverage"]["complete"])
        self.assertFalse(api_run["acceptedHeadMutationPerformed"])
        self.assertEqual("not-invoked", api_run["avatarParticipation"])

        cli_plan = self.invoke_cli(
            "card-answer-plan",
            self.project_id,
            "--cards-per-request",
            "40",
        )
        self.assertEqual(plan["expectedCardCount"], cli_plan["expectedCardCount"])
        self.assertEqual(plan["requestCount"], cli_plan["requestCount"])
        self.assertEqual(
            sorted(
                card["cardId"]
                for request in plan["requests"]
                for card in request["cards"]
            ),
            sorted(
                card["cardId"]
                for request in cli_plan["requests"]
                for card in request["cards"]
            ),
        )

        cli_run = self.invoke_cli(
            "card-answer-run",
            self.project_id,
            "--cards-per-request",
            "40",
        )
        self.assertEqual(160, cli_run["answerCount"])
        self.assertTrue(cli_run["coverage"]["complete"])
        self.assertEqual(160, cli_run["evidenceValidation"]["trackedAnswerCount"])
        self.assertEqual(0, cli_run["evidenceValidation"]["quarantinedAnswerCount"])

        api_coverage = self.request(
            f"/v1/projects/{self.project_id}/card-answers"
        )
        cli_coverage = self.invoke_cli(
            "card-answer-coverage",
            self.project_id,
        )
        self.assertEqual(api_coverage, cli_coverage)
        self.assertEqual(160, api_coverage["currentAnswerCount"])
        self.assertEqual(160, api_coverage["filteredCount"])
        self.assertTrue(api_coverage["complete"])
        self.assertEqual(160, api_coverage["evidenceValidation"]["trackedAnswerCount"])
        self.assertEqual(0, api_coverage["evidenceValidation"]["rejectedEvidenceCount"])

        api_filtered = self.request(
            f"/v1/projects/{self.project_id}/card-answers"
            "?status=insufficient-evidence"
        )
        cli_filtered = self.invoke_cli(
            "card-answer-coverage",
            self.project_id,
            "--status",
            "insufficient-evidence",
        )
        self.assertEqual(api_filtered, cli_filtered)
        self.assertEqual(160, api_filtered["filteredCount"])
        self.assertTrue(
            all(
                item["details"]["status"] == "insufficient-evidence"
                for item in api_filtered["items"]
            )
        )
        with Database(self.db_path) as db:
            self.assertEqual(160, db.counts()["semantic_assertions"])
            self.assertEqual(320, db.counts()["semantic_assertion_revisions"])
            self.assertEqual(
                self.accepted_head,
                StoryStudio(db).get_project(self.project_id)[
                    "current_manuscript_version_id"
                ],
            )

    def test_storyboard_api_cli_generation_is_proposed_only_and_malformed_output_fails_closed(self):
        api_inputs = self.request(
            f"/v1/projects/{self.project_id}/storyboard-generation-inputs"
        )
        cli_inputs = self.invoke_cli(
            "storyboard-generation-inputs",
            self.project_id,
        )
        self.assertEqual(api_inputs, cli_inputs)
        self.assertEqual(self.version_id, api_inputs["manuscriptVersionId"])
        self.assertIn(
            self.candidate_revision_id,
            {item["revisionId"] for item in api_inputs["semanticCandidates"]},
        )
        self.assertIn(
            self.protocol_run_id,
            {item["protocolRunId"] for item in api_inputs["cardFindings"]},
        )

        api_result = self.request(
            f"/v1/projects/{self.project_id}/storyboard-generations",
            "POST",
            {
                "generationKey": "api-surface",
                "sourceUnitIds": [self.unit_id],
                "semanticCandidateRevisionIds": [self.candidate_revision_id],
                "cardProtocolRunIds": [self.protocol_run_id],
            },
        )
        cli_result = self.invoke_cli(
            "storyboard-generate",
            self.project_id,
            "cli-surface",
            "--source-unit",
            self.unit_id,
            "--semantic-candidate",
            self.candidate_revision_id,
            "--card-run",
            self.protocol_run_id,
        )
        expected_signature = [
            ("beat", "proposed", self.version_id),
            ("beat", "proposed", self.version_id),
            ("scene-card", "proposed", self.version_id),
            ("storyboard", "proposed", self.version_id),
        ]
        self.assertEqual(expected_signature, self.artifact_signature(api_result))
        self.assertEqual(expected_signature, self.artifact_signature(cli_result))
        for result in (api_result, cli_result):
            self.assertFalse(result["authority"]["canonMutationPerformed"])
            self.assertFalse(result["authority"]["acceptedHeadWritePerformed"])
            self.assertEqual("not-invoked", result["authority"]["avatarParticipation"])
            beats = result["proposals"][0]["scenes"][0]["beats"]
            self.assertEqual(2, len(beats))
            self.assertTrue(beats[0]["causalLinks"])
            self.assertTrue(
                all(
                    beat["provenance"]["sourceAnchors"]
                    and beat["provenance"]["semanticCandidateRevisionIds"]
                    and beat["provenance"]["cardProtocolRunIds"]
                    for beat in beats
                )
            )

        with Database(self.db_path) as db:
            self.assertEqual(8, db.counts()["story_artifacts"])
            self.assertEqual(
                self.accepted_head,
                StoryStudio(db).get_project(self.project_id)[
                    "current_manuscript_version_id"
                ],
            )
            baseline = db.counts()["story_artifacts"]

        adapter = self.registry.adapters["fake-test"]
        real_generate = adapter.generate_storyboard

        def malformed_unknown(request, model_id):
            result, runtime = real_generate(request, model_id)
            result = copy.deepcopy(result)
            value = result["proposals"][0]["scenes"][0]["beats"][0]["values"][
                "goal"
            ]
            value.update(
                {
                    "status": "unknown",
                    "text": "This must not survive as a supposedly unknown value.",
                    "evidenceGap": "The source does not establish this value.",
                }
            )
            return result, runtime

        with patch.object(adapter, "generate_storyboard", side_effect=malformed_unknown):
            status, error = self.request_error(
                f"/v1/projects/{self.project_id}/storyboard-generations",
                "POST",
                {
                    "generationKey": "invalid-unknown",
                    "sourceUnitIds": [self.unit_id],
                    "semanticCandidateRevisionIds": [self.candidate_revision_id],
                    "cardProtocolRunIds": [self.protocol_run_id],
                },
            )
        self.assertEqual(502, status)
        self.assertEqual("storyboard_contract_invalid", error["code"])

        def malformed_extra(request, model_id):
            result, runtime = real_generate(request, model_id)
            result = copy.deepcopy(result)
            result["proposals"][0]["scenes"][0]["beats"][0]["values"][
                "goal"
            ]["untrustedOverride"] = True
            return result, runtime

        with patch.object(adapter, "generate_storyboard", side_effect=malformed_extra):
            status, error = self.request_error(
                f"/v1/projects/{self.project_id}/storyboard-generations",
                "POST",
                {
                    "generationKey": "invalid-extra-field",
                    "sourceUnitIds": [self.unit_id],
                    "semanticCandidateRevisionIds": [self.candidate_revision_id],
                    "cardProtocolRunIds": [self.protocol_run_id],
                },
            )
        self.assertEqual(502, status)
        self.assertEqual("storyboard_contract_invalid", error["code"])
        with Database(self.db_path) as db:
            self.assertEqual(baseline, db.counts()["story_artifacts"])
            self.assertEqual(
                self.accepted_head,
                StoryStudio(db).get_project(self.project_id)[
                    "current_manuscript_version_id"
                ],
            )


if __name__ == "__main__":
    unittest.main()
