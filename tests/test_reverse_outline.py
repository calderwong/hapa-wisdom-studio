from __future__ import annotations

import hashlib
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.reverse_outline import (
    PLAN_EVENT_REQUEST_SCHEMA_VERSION,
    PLAN_REQUEST_SCHEMA_VERSION,
    ReverseOutlineError,
    ReverseOutlineStore,
    StaleReverseOutlineError,
    plan_action_from_request,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parents[1]

MANUSCRIPT = """# Chapter One

Mara sees the sealed gate 😀. She chooses silence.

The guard raises a lantern. The bridge closes.

***

Ivo crosses the old wall. Rain follows him.

A bell rings. He hides below the parapet.
"""

SCENE_PAYLOAD = {
    "title": "The sealed gate",
    "goal": "Enter the city without exposing Ivo.",
    "pressure": "The bridge closes at dawn.",
    "conflict": "The watch captain recognizes Mara.",
    "decision": "Mara chooses the old wall.",
    "stateChange": "A returning citizen becomes a visible trespasser.",
    "residue": "The captain can prove that Mara returned.",
    "readerYield": "Avoidance gains a visible cost.",
    "causalLinks": [],
    "involvedCharacterIds": [],
}

BEAT_PAYLOAD = {
    "title": "The lantern rises",
    "goal": "Keep Mara's face outside the lantern light.",
    "pressure": "The guard raises the lantern.",
    "conflict": "The bridge is already closing.",
    "purpose": "Remove the safe route through the gate.",
    "characterIntent": "Mara wants the guard to look away.",
    "action": "She offers an obsolete harbor token.",
    "obstacle": "The guard remembers who carried it.",
    "turn": "He says Ivo's name.",
    "decision": "Mara runs for the wall.",
    "stateChange": "Concealment becomes pursuit.",
    "residue": "Ivo is implicated.",
    "readerYield": "Recognition sharpens the danger.",
    "causalLinks": [],
    "involvedCharacterIds": [],
}


class ReverseOutlineStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "reverse-outline.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Reverse Outline Novel")
        self.ingest = self.studio.ingest_text(
            self.project["id"], MANUSCRIPT, "reverse-outline.md"
        )
        self.hierarchy = self.studio.hierarchy_manifest(self.project["id"])
        self.store = ReverseOutlineStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def source_units(self, unit_type: str) -> list[dict]:
        return sorted(
            [item for item in self.hierarchy["units"] if item["type"] == unit_type],
            key=lambda item: item["startOffset"],
        )

    def exact_options(self, *unit_ids: str) -> dict:
        return {
            "source_unit_ids": list(unit_ids),
            "manuscript_version_id": self.hierarchy["manuscriptVersionId"],
            "hierarchy_projection_digest": self.hierarchy["projectionDigest"],
        }

    def request_for_group(self, group: dict, *, plan_id: str = "outline-plan-test") -> dict:
        source = self.store.projection(self.project["id"])["source"]
        original = list(group["sourceOrderUnitIds"])
        return {
            "schemaVersion": PLAN_REQUEST_SCHEMA_VERSION,
            "planId": plan_id,
            "rationale": "Test whether the later unit creates a stronger opening question.",
            "expectedManuscriptVersionId": source["manuscriptVersionId"],
            "expectedManuscriptDigest": source["manuscriptDigest"],
            "expectedHierarchyProjectionDigest": source[
                "hierarchyProjectionDigest"
            ],
            "groups": [
                {
                    "parentUnitId": group["parentUnitId"],
                    "unitType": group["unitType"],
                    "originalUnitIds": original,
                    "proposedUnitIds": list(reversed(original)),
                }
            ],
        }

    def test_projection_exposes_five_fields_and_exact_unicode_source_lineage(self) -> None:
        scenes = self.source_units("scene")
        beats = self.source_units("beat")
        exact_scene = self.studio.create_scene_card(
            self.project["id"],
            "exact sealed gate",
            SCENE_PAYLOAD,
            decision_state="accepted",
            **self.exact_options(scenes[0]["unitId"]),
        )
        self.studio.create_beat(
            self.project["id"],
            "multi beat planning card",
            BEAT_PAYLOAD,
            decision_state="proposed",
            **self.exact_options(beats[0]["unitId"], beats[1]["unitId"]),
        )

        projection = self.store.projection(self.project["id"])
        self.assertEqual("hapa.reverse-outline-projection.v1", projection["schemaVersion"])
        self.assertEqual(2, projection["counts"]["sceneCards"])
        self.assertEqual(4, projection["counts"]["beatCards"])
        self.assertEqual(1, projection["counts"]["artifactBackedCards"])
        self.assertEqual(1, projection["counts"]["planningOnlyCards"])
        self.assertEqual(
            "unicode-code-points-from-manuscript-start",
            projection["source"]["offsetBasis"],
        )
        self.assertEqual(self.ingest["manuscriptVersionId"], projection["source"]["manuscriptVersionId"])
        self.assertEqual(self.hierarchy["projectionDigest"], projection["source"]["hierarchyProjectionDigest"])

        expected_fields = {
            "goal",
            "conflictPressure",
            "decisionChange",
            "residue",
            "readerYield",
        }
        for card in projection["cards"]:
            with self.subTest(card=card["cardId"]):
                self.assertEqual(expected_fields, set(card["fields"]))
                self.assertTrue(all(card["fields"].values()))
                binding = card["sourceBinding"]
                self.assertEqual(projection["source"]["manuscriptVersionId"], binding["manuscriptVersionId"])
                self.assertEqual(projection["source"]["hierarchyProjectionDigest"], binding["hierarchyProjectionDigest"])
                source = MANUSCRIPT[binding["startOffset"] : binding["endOffset"]]
                self.assertEqual(
                    hashlib.sha256(source.encode("utf-8")).hexdigest(),
                    binding["contentDigest"],
                )

        backed = next(
            card
            for card in projection["cards"]
            if card["sourceBinding"]["unitId"] == scenes[0]["unitId"]
        )
        self.assertEqual("artifact-backed", backed["analysisStatus"])
        self.assertEqual(exact_scene["artifactId"], backed["artifactLineage"]["artifactId"])
        self.assertEqual(SCENE_PAYLOAD["goal"], backed["fields"]["goal"])
        self.assertIn("😀", MANUSCRIPT[backed["sourceBinding"]["startOffset"] : backed["sourceBinding"]["endOffset"]])

        unknown = next(
            card for card in projection["cards"] if card["analysisStatus"] == "explicit-unknowns"
        )
        self.assertTrue(all(value.startswith("Unknown —") for value in unknown["fields"].values()))
        planning = projection["planningOnlyCards"][0]
        self.assertFalse(planning["reorderEligible"])
        self.assertEqual("planning-artifact", planning["granularity"])
        self.assertEqual(expected_fields, set(planning["fields"]))

    def test_reorder_plan_is_explicit_append_only_reversible_and_never_applied(self) -> None:
        projection = self.store.projection(self.project["id"])
        group = next(
            item
            for item in projection["groups"]
            if item["unitType"] == "scene" and len(item["sourceOrderUnitIds"]) > 1
        )
        request = self.request_for_group(group)
        head_before = self.studio.get_project(self.project["id"])[
            "current_manuscript_version_id"
        ]
        version_count_before = self.db.one(
            "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
            (self.project["id"],),
        )["count"]

        created = self.store.create_plan(self.project["id"], request)
        self.assertEqual("proposed", created["state"]["status"])
        self.assertTrue(created["state"]["reversible"])
        self.assertEqual("not-applied", created["plan"]["branchPlan"]["applicationStatus"])
        self.assertEqual(request["groups"][0]["originalUnitIds"], created["plan"]["groups"][0]["originalUnitIds"])
        self.assertEqual(request["groups"][0]["proposedUnitIds"], created["plan"]["groups"][0]["proposedUnitIds"])
        self.assertTrue(created["plan"]["moves"])
        self.assertTrue(created["plan"]["groups"][0]["sourceBindings"])
        self.assertFalse(created["authority"]["manuscriptMutationPerformed"])
        self.assertFalse(created["authority"]["acceptedHeadMutationPerformed"])
        self.assertEqual(head_before, self.studio.get_project(self.project["id"])["current_manuscript_version_id"])
        self.assertEqual(
            version_count_before,
            self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (self.project["id"],),
            )["count"],
        )

        proposed_head = created["state"]
        undone = plan_action_from_request(
            self.store,
            self.project["id"],
            created["plan"]["planId"],
            {
                "schemaVersion": PLAN_EVENT_REQUEST_SCHEMA_VERSION,
                "action": "undo",
                "expectedCurrentEventId": proposed_head["currentEventId"],
                "expectedCurrentEventDigest": proposed_head["currentEventDigest"],
                "rationale": "Restore the unchanged source order in the planning view.",
            },
        )
        self.assertEqual("undone", undone["state"]["status"])
        self.assertEqual(2, undone["state"]["eventCount"])
        self.assertFalse(undone["state"]["reversible"])
        self.assertEqual(["proposed", "undone"], [item["eventType"] for item in undone["events"]])
        self.assertEqual(head_before, self.studio.get_project(self.project["id"])["current_manuscript_version_id"])

        with self.assertRaises(ReverseOutlineError) as stale:
            plan_action_from_request(
                self.store,
                self.project["id"],
                created["plan"]["planId"],
                {
                    "schemaVersion": PLAN_EVENT_REQUEST_SCHEMA_VERSION,
                    "action": "cancel",
                    "expectedCurrentEventId": proposed_head["currentEventId"],
                    "expectedCurrentEventDigest": proposed_head["currentEventDigest"],
                    "rationale": "A stale action must append nothing.",
                },
            )
        self.assertEqual("reverse_outline_event_stale", stale.exception.code)
        self.assertEqual(2, self.db.one(
            "SELECT COUNT(*) AS count FROM reverse_outline_plan_events WHERE plan_id=?",
            (created["plan"]["planId"],),
        )["count"])

        replay = self.store.replay_plan(self.project["id"], created["plan"]["planId"])
        self.assertTrue(replay["ok"])
        self.assertTrue(replay["appendOnlyChainValid"])
        self.assertTrue(replay["recordDigestsValid"])
        self.assertFalse(replay["manuscriptMutationPerformed"])
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE reverse_outline_plans SET actor_id='rewritten' WHERE id=?",
                (created["plan"]["planId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM reverse_outline_plan_events WHERE plan_id=?",
                (created["plan"]["planId"],),
            )
        self.db.connection.rollback()

    def test_membership_cross_scope_and_stale_sources_fail_closed(self) -> None:
        projection = self.store.projection(self.project["id"])
        group = next(
            item
            for item in projection["groups"]
            if item["unitType"] == "beat" and len(item["sourceOrderUnitIds"]) > 1
        )
        request = self.request_for_group(group)
        before = self.db.one("SELECT COUNT(*) AS count FROM reverse_outline_plans")["count"]

        changed_membership = {
            **request,
            "planId": "outline-plan-membership",
            "groups": [
                {
                    **request["groups"][0],
                    "proposedUnitIds": request["groups"][0]["proposedUnitIds"][:-1],
                }
            ],
        }
        with self.assertRaises(ReverseOutlineError) as membership:
            self.store.create_plan(self.project["id"], changed_membership)
        self.assertEqual("reverse_outline_membership_changed", membership.exception.code)

        wrong_source_order = {
            **request,
            "planId": "outline-plan-wrong-source-order",
            "groups": [
                {
                    **request["groups"][0],
                    "originalUnitIds": request["groups"][0]["proposedUnitIds"],
                    "proposedUnitIds": request["groups"][0]["originalUnitIds"],
                }
            ],
        }
        with self.assertRaises(StaleReverseOutlineError):
            self.store.create_plan(self.project["id"], wrong_source_order)

        stale_projection = {
            **request,
            "planId": "outline-plan-stale-projection",
            "expectedHierarchyProjectionDigest": "0" * 64,
        }
        with self.assertRaises(StaleReverseOutlineError):
            self.store.create_plan(self.project["id"], stale_projection)
        self.assertEqual(before, self.db.one("SELECT COUNT(*) AS count FROM reverse_outline_plans")["count"])

    def test_historical_plan_remains_readable_after_accepted_head_advances(self) -> None:
        projection = self.store.projection(self.project["id"])
        group = next(
            item
            for item in projection["groups"]
            if item["unitType"] == "scene" and len(item["sourceOrderUnitIds"]) > 1
        )
        created = self.store.create_plan(
            self.project["id"], self.request_for_group(group, plan_id="outline-plan-history")
        )
        old_version = created["plan"]["source"]["manuscriptVersionId"]
        self.studio.ingest_text(
            self.project["id"],
            MANUSCRIPT + "\nA gull lands on the empty watchtower.\n",
            "advanced.md",
        )
        replay = self.store.replay_plan(self.project["id"], "outline-plan-history")
        historical = self.store.get_plan(
            self.project["id"], "outline-plan-history", include_events=True
        )
        self.assertTrue(replay["ok"])
        self.assertFalse(replay["sourceStillCurrent"])
        self.assertTrue(replay["historicalPlansRemainReadableWhenSourceAdvances"])
        self.assertEqual(old_version, historical["plan"]["source"]["manuscriptVersionId"])

    def test_hierarchy_correction_alone_marks_a_plan_historical(self) -> None:
        projection = self.store.projection(self.project["id"])
        group = next(
            item
            for item in projection["groups"]
            if item["unitType"] == "scene" and len(item["sourceOrderUnitIds"]) > 1
        )
        created = self.store.create_plan(
            self.project["id"],
            self.request_for_group(group, plan_id="outline-plan-before-correction"),
        )
        head_before = self.studio.get_project(self.project["id"])[
            "current_manuscript_version_id"
        ]
        beat = next(
            unit
            for unit in self.hierarchy["units"]
            if unit["type"] == "beat"
            and len(
                [
                    child
                    for child in self.hierarchy["units"]
                    if child["type"] == "span"
                    and child["parentUnitId"] == unit["unitId"]
                ]
            )
            >= 2
        )
        spans = sorted(
            [
                child
                for child in self.hierarchy["units"]
                if child["type"] == "span"
                and child["parentUnitId"] == beat["unitId"]
            ],
            key=lambda item: item["startOffset"],
        )
        corrected = self.studio.correct_hierarchy(
            self.project["id"],
            {
                "operation": "split",
                "unitId": beat["unitId"],
                "offset": spans[1]["startOffset"],
                "offsetBasis": "manuscript",
                "reason": "Treat the second sentence as a separate reverse-outline Beat.",
                "expectedProjectionDigest": self.hierarchy["projectionDigest"],
            },
        )
        replay = self.store.replay_plan(
            self.project["id"], created["plan"]["planId"]
        )
        self.assertNotEqual(
            created["plan"]["source"]["hierarchyProjectionDigest"],
            corrected["projectionDigest"],
        )
        self.assertFalse(replay["sourceStillCurrent"])
        self.assertTrue(replay["appendOnlyChainValid"])
        self.assertEqual(
            head_before,
            self.studio.get_project(self.project["id"])[
                "current_manuscript_version_id"
            ],
        )

    def test_closed_schemas_and_node_manifest_publish_the_same_contract(self) -> None:
        expected = {
            "reverse-outline-projection.schema.json": "hapa.reverse-outline-projection.v1",
            "reverse-outline-plan-request.schema.json": PLAN_REQUEST_SCHEMA_VERSION,
            "reverse-outline-plan-event-request.schema.json": PLAN_EVENT_REQUEST_SCHEMA_VERSION,
            "reverse-outline-plan.schema.json": "hapa.reverse-outline-plan.v1",
            "reverse-outline-plan-replay.schema.json": "hapa.reverse-outline-plan-replay.v1",
        }
        schemas = {}
        for name, schema_version in expected.items():
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            schemas[name] = schema
            self.assertFalse(schema["additionalProperties"], name)
            self.assertEqual(
                schema_version,
                schema["properties"]["schemaVersion"]["const"],
                name,
            )
        projection = schemas["reverse-outline-projection.schema.json"]
        self.assertEqual(
            {
                "goal",
                "conflictPressure",
                "decisionChange",
                "residue",
                "readerYield",
            },
            set(projection["$defs"]["fields"]["required"]),
        )
        self.assertFalse(projection["$defs"]["sourceBinding"]["additionalProperties"])
        self.assertFalse(projection["$defs"]["authority"]["additionalProperties"])

        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertEqual(
            "schemas/reverse-outline-projection.schema.json",
            manifest["interfaces"]["reverseOutlineProjectionSchema"],
        )
        self.assertEqual(
            list(
                (
                    "goal",
                    "conflictPressure",
                    "decisionChange",
                    "residue",
                    "readerYield",
                )
            ),
            manifest["reverseOutlinePlane"]["cardFields"],
        )
        for capability in (
            "source-synchronized-reverse-outline",
            "append-only-reverse-outline-reorder-plans",
            "accessible-reverse-outline-reordering",
        ):
            self.assertIn(capability, manifest["capabilities"])


if __name__ == "__main__":
    unittest.main()
