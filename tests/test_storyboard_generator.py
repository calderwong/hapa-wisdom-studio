from __future__ import annotations

import copy
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from hapa_wisdom_studio.analysis import WisdomEngine
from hapa_wisdom_studio.cards import CardCatalog
from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.distillation_store import SemanticDistillationStore
from hapa_wisdom_studio.providers import ProviderRegistry, normalize_storyboard_model_result
from hapa_wisdom_studio.semantic_distiller import (
    DISTILLATION_PROVIDER_RESULT_VERSION,
    build_distillation_request,
    seal_distillation_candidates,
)
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.storyboard_generator import (
    INVOCATION_VERSION,
    PROVIDER_RESULT_VERSION,
    CardGuidedStoryboardGenerator,
    StoryboardGenerationError,
    _digest,
    storyboard_prompt_template,
    validate_storyboard_invocation,
    validate_storyboard_provider_result,
)


CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")
SOURCE = """# Chapter One

Mara reaches the sealed harbor gate before dawn. Mara needs to enter without exposing Ivo.

Mara offers the obsolete harbor token. The captain says Ivo's name, forcing Mara toward the old wall.

Because the captain recognizes the token, Mara runs for the wall. Her escape makes Ivo visible to the watch.
"""
QUOTE_ONE = "Mara offers the obsolete harbor token."
QUOTE_TWO = "The captain says Ivo's name, forcing Mara toward the old wall."


def known(text: str) -> dict[str, object]:
    return {"status": "grounded-proposal", "text": text, "evidenceGap": None}


def unknown(gap: str) -> dict[str, object]:
    return {"status": "unknown", "text": None, "evidenceGap": gap}


class FixtureStoryboardProvider:
    def __init__(self):
        self.mutate = None

    def storyboard_provenance(self, *, invocation_id, requested_at, allow_test=False):
        return {
            "invocationId": invocation_id,
            "providerId": "fixture-storyboard-provider",
            "providerVersion": "1.2.0",
            "adapterId": "fixture-storyboard-adapter",
            "adapterVersion": "1.0.0",
            "modelId": "fixture-narrative-model",
            "modelVersion": "2026.07.13",
            "promptTemplate": storyboard_prompt_template(),
            "requestedAt": requested_at,
        }

    @staticmethod
    def _result(request):
        unit_id = request["sourceUnits"][0]["unitId"]
        candidate_id = request["semanticCandidates"][0]["revisionId"]
        card_run_id = request["cardFindings"][0]["protocolRunId"]
        characters = [item["storyObjectId"] for item in request["characters"]]
        character_ids = characters[:1]
        provenance_one = {
            "sourceCitations": [{"unitId": unit_id, "quote": QUOTE_ONE}],
            "semanticCandidateRevisionIds": [candidate_id],
            "cardProtocolRunIds": [card_run_id],
        }
        provenance_two = {
            "sourceCitations": [{"unitId": unit_id, "quote": QUOTE_TWO}],
            "semanticCandidateRevisionIds": [candidate_id],
            "cardProtocolRunIds": [card_run_id],
        }
        board = {
            "title": "The Harbor Recognition",
            "logline": known("Mara's covert return becomes a public pursuit when an old token exposes Ivo."),
            "dramaticQuestion": known("Can Mara enter the city without making Ivo the price of her return?"),
            "thematicThroughline": known("Avoided truth transfers danger to the person being protected."),
            "sequenceStrategy": known("Recognition closes the safe route; flight converts secrecy into evidence."),
            "endingPromise": known("Mara must eventually choose public truth over protective concealment."),
            "notes": known("A causal proposal grounded in the selected scene; no manuscript prose is changed."),
        }
        scene_values = {
            "goal": known("Mara wants to enter without exposing Ivo."),
            "pressure": known("Dawn and the captain's recognition close the safe route."),
            "conflict": known("The token meant to secure entry instead proves Mara's identity."),
            "decision": known("Mara abandons the gate and runs for the old wall."),
            "stateChange": known("A covert arrival becomes a witnessed pursuit."),
            "residue": known("The watch can now connect Ivo to Mara's return."),
            "readerYield": known("Recognition pays off the token and sharpens the cost of concealment."),
        }
        values_one = {
            "goal": known("Mara wants the captain to accept the token without asking about Ivo."),
            "pressure": known("The captain has only moments before the watch changes at dawn."),
            "conflict": known("The obsolete token identifies Mara instead of granting anonymous passage."),
            "purpose": known("Remove the apparently safe route through the gate."),
            "characterIntent": known("Mara tries to redirect the captain from Ivo."),
            "action": known("Mara offers the obsolete harbor token."),
            "obstacle": known("The captain remembers who carried that token."),
            "turn": known("The captain says Ivo's name."),
            "decision": known("Mara runs for the old wall rather than answer."),
            "stateChange": known("Concealment becomes pursuit."),
            "residue": known("Ivo is now implicated in a witnessed return."),
            "readerYield": known("The token becomes a recognition payoff instead of a key."),
        }
        values_two = {
            "goal": known("Mara wants to escape before the captain can summon the watch."),
            "pressure": known("Recognition gives the captain a specific accusation to raise."),
            "conflict": known("Every route away from the gate makes Mara's guilt more visible."),
            "purpose": known("Convert the recognition into a consequential state change."),
            "characterIntent": known("Mara tries to keep the watch from reaching Ivo."),
            "action": known("Mara turns from the gate toward the old wall."),
            "obstacle": known("The captain can identify both Mara and Ivo."),
            "turn": known("Flight itself becomes evidence of the hidden connection."),
            "decision": unknown("The source establishes flight but not Mara's next choice after she reaches the wall."),
            "stateChange": known("A private risk becomes a public pursuit."),
            "residue": known("The watch now has a reason to search for Ivo."),
            "readerYield": known("The reader sees that avoidance has transferred danger to Ivo."),
        }
        return {
            "schemaVersion": PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "proposals": [{
                "proposalKey": "causal-return",
                "alternativeGroupKey": "harbor-return-options",
                "storyboard": board,
                "scenes": [{
                    "sceneKey": "sealed-gate",
                    "title": "The Token Recognized",
                    "sourceUnitIds": [unit_id],
                    "values": scene_values,
                    "involvedCharacterIds": character_ids,
                    "causalLinks": [],
                    "provenance": provenance_one,
                    "beats": [
                        {
                            "beatKey": "token-offered",
                            "title": "The Wrong Key",
                            "sourceUnitIds": [unit_id],
                            "values": values_one,
                            "involvedCharacterIds": character_ids,
                            "causalLinks": [{
                                "relation": "causes",
                                "targetBeatKey": "flight-exposes-ivo",
                                "description": "Recognition of the token causes Mara's flight, which makes the hidden connection visible.",
                            }],
                            "provenance": provenance_one,
                        },
                        {
                            "beatKey": "flight-exposes-ivo",
                            "title": "Protection Becomes Exposure",
                            "sourceUnitIds": [unit_id],
                            "values": values_two,
                            "involvedCharacterIds": character_ids,
                            "causalLinks": [],
                            "provenance": provenance_two,
                        },
                    ],
                }],
            }],
        }

    def invoke_storyboard(self, request, *, allow_test=False):
        result = self._result(request)
        if self.mutate:
            self.mutate(result, request)
        now = datetime.now(timezone.utc)
        execution = request["execution"]
        return {
            "schemaVersion": INVOCATION_VERSION,
            "providerResult": result,
            "providerResultDigest": _digest(result),
            "executionProvenance": {
                "invocationId": execution["invocationId"],
                "providerId": execution["providerId"],
                "providerVersion": execution["providerVersion"],
                "adapterId": execution["adapterId"],
                "adapterVersion": execution["adapterVersion"],
                "modelId": execution["modelId"],
                "modelVersion": execution["modelVersion"],
                "promptTemplate": execution["promptTemplate"],
                "startedAt": (now - timedelta(seconds=1)).isoformat().replace("+00:00", "Z"),
                "completedAt": now.isoformat().replace("+00:00", "Z"),
            },
            "verification": {
                "verified": True,
                "providerId": execution["providerId"],
                "providerVersion": execution["providerVersion"],
                "adapterId": execution["adapterId"],
                "adapterVersion": execution["adapterVersion"],
                "modelId": execution["modelId"],
                "modelVersion": execution["modelVersion"],
                "capability": {"id": "wisdom.storyboard.generate", "version": "1.0.1"},
                "verifiedAt": (now - timedelta(minutes=1)).isoformat().replace("+00:00", "Z"),
                "expiresAt": (now + timedelta(minutes=10)).isoformat().replace("+00:00", "Z"),
                "testOnly": True,
                "productionEligible": False,
            },
            "authority": {
                "outputDisposition": "proposed-story-artifacts",
                "canonMutationPerformed": False,
                "acceptedHeadWritePerformed": False,
                "externalMutationPerformed": False,
                "avatarParticipation": "not-invoked",
            },
        }


class CardGuidedStoryboardGeneratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db = Database(root / "storyboard-generator.sqlite3")
        CardCatalog(self.db).import_csv(CATALOG, "storyboard-generator-test")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Card Guided Harbor")
        ingest = self.studio.ingest_text(self.project["id"], SOURCE, "harbor.md")
        self.version_id = ingest["manuscriptVersionId"]
        self.studio.distill(self.project["id"])
        hierarchy = self.studio.hierarchy_manifest(self.project["id"])
        self.unit = next(item for item in hierarchy["units"] if item["unitId"] == hierarchy["rootUnitId"])

        request = build_distillation_request(
            {
                "projectId": self.project["id"],
                "manuscriptVersionId": self.version_id,
                "manuscriptDigest": hierarchy["manuscriptDigest"],
                "hierarchyManifestId": hierarchy["manifestId"],
                "hierarchyProjectionDigest": hierarchy["projectionDigest"],
                "unitId": self.unit["unitId"],
                "unitType": self.unit["type"],
                "startOffset": self.unit["startOffset"],
                "endOffset": self.unit["endOffset"],
                "unitDigest": self.unit["contentDigest"],
                "sourceChunkIds": self.unit["sourceChunkIds"],
            },
            SOURCE,
            {
                "invocationId": "storyboard-semantic-fixture",
                "providerId": "fixture-semantic-provider",
                "providerVersion": "1.0.0",
                "adapterId": "fixture-semantic-adapter",
                "adapterVersion": "1.0.0",
                "modelId": "fixture-semantic-model",
                "modelVersion": "2026.07.13",
                "promptTemplate": {"id": "fixture-semantic-prompt", "version": "1.0.0", "digest": "a" * 64},
                "requestedAt": "2026-07-13T00:00:00Z",
            },
        )
        provider_result = {
            "schemaVersion": DISTILLATION_PROVIDER_RESULT_VERSION,
            "requestId": request["requestId"],
            "candidates": [{
                "candidateKey": "causal:token-recognition-flight",
                "semanticKind": "causal",
                "statement": "Recognition of the obsolete token causes Mara to flee toward the wall.",
                "status": "supported",
                "confidence": 0.96,
                "subject": {"kind": "event", "label": "captain recognizes token"},
                "predicate": "causes",
                "object": {"kind": "event", "label": "Mara flees toward wall"},
                "scopeQuote": QUOTE_ONE,
                "evidenceQuotes": [QUOTE_TWO],
                "counterevidenceQuotes": [],
                "evidenceGap": None,
                "alternatives": [],
            }],
        }
        batch = seal_distillation_candidates(request, provider_result)
        SemanticDistillationStore(self.db).append_batch(batch)
        self.candidate_revision_id = batch["candidateLayer"]["candidates"][0]["revisionId"]

        registry = ProviderRegistry(
            config_path=root / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        run = WisdomEngine(self.db, registry, allow_test_provider=True).run({
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "verified-provider",
            "cardIds": ["NAR-009"],
            "intentStatement": "Make the gate sequence causal without changing manuscript prose.",
        }, actor_id="human:test")
        self.protocol_run_id = run["cardRuns"][0]["protocolRunId"]
        self.head = self.studio.get_project(self.project["id"])["current_manuscript_version_id"]
        self.provider = FixtureStoryboardProvider()
        self.generator = CardGuidedStoryboardGenerator(self.db, self.provider)

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def generate(self, key="harbor-golden"):
        return self.generator.generate(
            self.project["id"],
            generation_key=key,
            source_unit_ids=[self.unit["unitId"]],
            semantic_candidate_revision_ids=[self.candidate_revision_id],
            card_protocol_run_ids=[self.protocol_run_id],
            allow_test=True,
        )

    def test_golden_storyboard_has_meaningful_beats_and_exact_provider_card_source_provenance(self):
        result = self.generate()
        self.assertEqual(4, len(result["artifacts"]))
        self.assertEqual("provider-model", result["authority"]["participantType"])
        self.assertEqual("not-invoked", result["authority"]["avatarParticipation"])
        beats = [item for item in result["artifacts"] if item["artifactType"] == "beat"]
        self.assertEqual(2, len(beats))
        for beat in beats:
            payload = beat["revision"]["payload"]
            for field in ("goal", "pressure", "conflict", "decision", "stateChange", "residue", "readerYield"):
                self.assertTrue(payload[field], field)
            self.assertNotEqual(payload["goal"], SOURCE.split(".", 1)[0])
            provenance = json.loads(beat["revision"]["provenance"]["notes"])
            self.assertEqual("hapa.card-guided-storyboard-artifact-provenance.v1", provenance["schemaVersion"])
            self.assertEqual("not-invoked", provenance["authority"]["avatarParticipation"])
            self.assertEqual(self.protocol_run_id, provenance["cardFindings"][0]["protocolRunId"])
            self.assertEqual(self.candidate_revision_id, provenance["semanticCandidateRevisionIds"][0])
            anchor = provenance["sourceAnchors"][0]
            self.assertIn(anchor["quote"], SOURCE)
            self.assertEqual(SOURCE[anchor["manuscriptStartOffset"]:anchor["manuscriptEndOffset"]], anchor["quote"])
            self.assertEqual("fixture-storyboard-provider", provenance["provider"]["providerId"])
        causal = next(item for item in beats if item["revision"]["payload"]["causalLinks"])
        target = causal["revision"]["payload"]["causalLinks"][0]["artifactId"]
        self.assertIn(target, {beat["artifactId"] for beat in beats})
        self.assertEqual(self.head, self.studio.get_project(self.project["id"])["current_manuscript_version_id"])

    def test_unrelated_legacy_card_record_does_not_block_requested_sealed_finding(self):
        run_id = self.db.one(
            "SELECT run_id FROM card_run_records WHERE id=?",
            (self.protocol_run_id,),
        )["run_id"]
        legacy_revision_id = self.db.one(
            "SELECT current_revision_id FROM cards WHERE id='WLD-001'",
        )["current_revision_id"]
        self.db.connection.execute(
            """INSERT INTO card_run_records(
                   id,run_id,card_id,card_revision_id,role,advocate_id,record_json,sealed_at
               ) VALUES(?,?,?,?,?,?,?,?)""",
            (
                "cardrun-unrelated-legacy",
                run_id,
                "WLD-001",
                legacy_revision_id,
                "primary",
                "system:legacy-fixture",
                "{}",
                "2026-07-13T00:00:00Z",
            ),
        )
        self.db.connection.commit()

        result = self.generate("unrelated-legacy-does-not-block")
        self.assertEqual(4, len(result["artifacts"]))

        with self.assertRaisesRegex(
            StoryboardGenerationError,
            "stored Card protocol record failed replay",
        ):
            self.generator.generate(
                self.project["id"],
                generation_key="requested-legacy-fails-closed",
                source_unit_ids=[self.unit["unitId"]],
                semantic_candidate_revision_ids=[self.candidate_revision_id],
                card_protocol_run_ids=["cardrun-unrelated-legacy"],
                allow_test=True,
            )

    def test_production_adapter_normalization_only_removes_unsafe_claims_and_edges(self):
        request = self.generator.build_request(
            self.project["id"],
            generation_key="adapter-normalization",
            source_unit_ids=[self.unit["unitId"]],
            semantic_candidate_revision_ids=[self.candidate_revision_id],
            card_protocol_run_ids=[self.protocol_run_id],
            allow_test=True,
        )
        self.assertEqual(1, request["constraints"]["maximumScenesPerProposal"])
        self.assertEqual(4, request["constraints"]["maximumBeatsPerProposal"])
        raw = FixtureStoryboardProvider._result(request)
        first, second = raw["proposals"][0]["scenes"][0]["beats"]
        for field in ("purpose", "characterIntent", "action", "obstacle", "turn"):
            first["values"].pop(field)
        raw["proposals"][0]["storyboard"]["notes"]["evidenceGap"] = (
            "The provider contradicted its own grounded status."
        )
        second["causalLinks"] = [{
            "relation": "causes",
            "targetBeatKey": first["beatKey"],
            "description": "This backward edge would create a cycle.",
        }]

        normalized = normalize_storyboard_model_result(raw, request)
        normalized_first, normalized_second = normalized["proposals"][0]["scenes"][0]["beats"]
        for field in ("purpose", "characterIntent", "action", "obstacle", "turn"):
            self.assertEqual("unknown", normalized_first["values"][field]["status"])
            self.assertIsNone(normalized_first["values"][field]["text"])
        self.assertEqual("unknown", normalized["proposals"][0]["storyboard"]["notes"]["status"])
        self.assertIsNone(normalized["proposals"][0]["storyboard"]["notes"]["text"])
        self.assertEqual([], normalized_second["causalLinks"])
        self.assertEqual(
            "hapa.card-guided-storyboard-provider-result.v1",
            validate_storyboard_provider_result(normalized, request)["schemaVersion"],
        )

    def test_action_setup_beat_is_meaningful_with_two_core_and_three_total_grounded_values(self):
        request = self.generator.build_request(
            self.project["id"],
            generation_key="meaningful-action-setup",
            source_unit_ids=[self.unit["unitId"]],
            semantic_candidate_revision_ids=[self.candidate_revision_id],
            card_protocol_run_ids=[self.protocol_run_id],
            allow_test=True,
        )
        result = FixtureStoryboardProvider._result(request)
        values = result["proposals"][0]["scenes"][0]["beats"][0]["values"]
        for field in ("pressure", "conflict", "decision", "stateChange", "residue"):
            values[field] = unknown(f"The bounded setup beat does not yet establish {field}.")

        sealed = validate_storyboard_provider_result(result, request)
        beat = sealed["proposals"][0]["scenes"][0]["beats"][0]
        grounded_core = [
            field
            for field in ("goal", "pressure", "conflict", "decision", "stateChange", "residue", "readerYield")
            if beat["values"][field]["status"] == "grounded-proposal"
        ]
        self.assertEqual(["goal", "readerYield"], grounded_core)
        self.assertEqual("grounded-proposal", beat["values"]["action"]["status"])

    def test_generator_request_and_provider_result_schemas_are_closed(self):
        schema_root = Path(__file__).resolve().parents[1] / "schemas"
        for name in (
            "card-guided-storyboard-request.schema.json",
            "card-guided-storyboard-provider-result.schema.json",
        ):
            document = json.loads((schema_root / name).read_text(encoding="utf-8"))
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", document["$schema"])
            self.assertFalse(document["additionalProperties"])

    def test_trusted_invocation_validation_is_idempotent_and_rejects_tampered_seal(self):
        request = self.generator.build_request(
            self.project["id"],
            generation_key="idempotent-validation",
            source_unit_ids=[self.unit["unitId"]],
            semantic_candidate_revision_ids=[self.candidate_revision_id],
            card_protocol_run_ids=[self.protocol_run_id],
            allow_test=True,
        )
        invocation = self.provider.invoke_storyboard(request, allow_test=True)
        sealed = validate_storyboard_invocation(invocation, request, allow_test=True)
        self.assertEqual(sealed, validate_storyboard_invocation(sealed, request, allow_test=True))

        tampered = copy.deepcopy(sealed)
        tampered["sealedProviderResult"]["proposals"][0]["storyboard"]["title"] = "Tampered"
        with self.assertRaisesRegex(StoryboardGenerationError, "does not match trusted sealing"):
            validate_storyboard_invocation(tampered, request, allow_test=True)

    def test_materialize_resumes_an_exact_artifact_prefix_without_reinvoking_provider(self):
        request = self.generator.build_request(
            self.project["id"],
            generation_key="restart-safe-materialization",
            source_unit_ids=[self.unit["unitId"]],
            semantic_candidate_revision_ids=[self.candidate_revision_id],
            card_protocol_run_ids=[self.protocol_run_id],
            allow_test=True,
        )
        invocation = validate_storyboard_invocation(
            self.provider.invoke_storyboard(request, allow_test=True),
            request,
            allow_test=True,
        )
        real_create = self.generator.storyboards.create
        calls = 0

        def interrupt_after_first(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError("simulated process interruption")
            return real_create(*args, **kwargs)

        with patch.object(self.generator.storyboards, "create", side_effect=interrupt_after_first):
            with self.assertRaisesRegex(RuntimeError, "simulated process interruption"):
                self.generator.materialize(request, invocation, allow_test=True)

        self.assertEqual(1, self.generator.storyboards.list(self.project["id"])["count"])
        completed = self.generator.materialize(request, invocation, allow_test=True)
        replay = self.generator.materialize(request, invocation, allow_test=True)
        self.assertEqual(4, len(completed["artifacts"]))
        self.assertEqual(
            [item["artifactId"] for item in completed["artifacts"]],
            [item["artifactId"] for item in replay["artifacts"]],
        )
        self.assertEqual(completed["eventId"], replay["eventId"])
        event_count = self.db.one(
            "SELECT COUNT(*) AS count FROM events WHERE event_type='storyboard-generation.completed'"
        )
        self.assertEqual(1, event_count["count"])

    def test_unknown_is_structured_by_provider_and_stays_explicit_in_durable_beat(self):
        result = self.generate("harbor-unknown")
        beat = next(
            item for item in result["artifacts"]
            if item["artifactType"] == "beat" and item["revision"]["payload"]["decision"].startswith("Unknown")
        )
        self.assertEqual(
            "Unknown — The source establishes flight but not Mara's next choice after she reaches the wall.",
            beat["revision"]["payload"]["decision"],
        )
        provider_beat = result["proposals"][0]["scenes"][0]["beats"][1]
        self.assertEqual("unknown", provider_beat["values"]["decision"]["status"])
        self.assertIsNone(provider_beat["values"]["decision"]["text"])

    def test_first_sentence_summary_placeholder_is_rejected_before_any_story_artifact_write(self):
        def placeholder(result, request):
            beat = result["proposals"][0]["scenes"][0]["beats"][0]
            first = request["sourceUnits"][0]["text"].split(".", 1)[0] + "."
            for field in ("goal", "pressure", "conflict", "decision", "stateChange", "residue", "readerYield"):
                beat["values"][field] = known(first)

        self.provider.mutate = placeholder
        before = self.db.counts()["story_artifacts"]
        with self.assertRaises(StoryboardGenerationError) as caught:
            self.generate("placeholder-rejected")
        self.assertEqual("storyboard_placeholder_rejected", caught.exception.code)
        self.assertEqual(before, self.db.counts()["story_artifacts"])

    def test_unknown_or_cross_proposal_causal_target_is_rejected_before_write(self):
        def invalid_target(result, _request):
            result["proposals"][0]["scenes"][0]["beats"][0]["causalLinks"][0]["targetBeatKey"] = "missing-alternative-beat"

        self.provider.mutate = invalid_target
        before = self.db.counts()["story_artifacts"]
        with self.assertRaisesRegex(StoryboardGenerationError, "unknown target"):
            self.generate("causal-rejected")
        self.assertEqual(before, self.db.counts()["story_artifacts"])

    def test_alternatives_are_separate_proposals_and_artifact_identities(self):
        def add_alternative(result, _request):
            alternative = copy.deepcopy(result["proposals"][0])
            alternative["proposalKey"] = "truth-at-gate"
            alternative["storyboard"]["title"] = "The Harbor Confession"
            alternative["scenes"][0]["sceneKey"] = "gate-confession"
            alternative["scenes"][0]["beats"][0]["beatKey"] = "token-withheld"
            alternative["scenes"][0]["beats"][1]["beatKey"] = "truth-names-ivo"
            alternative["scenes"][0]["beats"][0]["causalLinks"][0]["targetBeatKey"] = "truth-names-ivo"
            result["proposals"].append(alternative)

        self.provider.mutate = add_alternative
        generated = self.generate("separate-alternatives")
        self.assertEqual(2, len(generated["proposals"]))
        boards = [item for item in generated["artifacts"] if item["artifactType"] == "storyboard"]
        self.assertEqual(2, len(boards))
        self.assertEqual(2, len({item["artifactId"] for item in boards}))
        self.assertEqual(1, len({item["alternativeGroupId"] for item in boards}))
        self.assertTrue(all(item["revision"]["decisionState"] == "proposed" for item in generated["artifacts"]))


if __name__ == "__main__":
    unittest.main()
