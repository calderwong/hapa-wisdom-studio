from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.story import StoryStudio
from hapa_wisdom_studio.storyboard_workbench import (
    COMMAND_REQUEST_VERSION,
    StoryboardWorkbenchError,
    StoryboardWorkbenchStore,
)


MANUSCRIPT = """# Chapter One

Mara reaches the sealed harbor gate before dawn. The captain recognizes her.

Mara chooses the old wall. The bell rings and Ivo loses the safe route.
"""


def beat_payload(title: str, turn: str) -> dict:
    return {
        "title": title,
        "goal": "Cross the gate without exposing Ivo.",
        "pressure": "The watch changes at dawn.",
        "conflict": "The captain recognizes Mara.",
        "purpose": "Close one safe route.",
        "characterIntent": "Mara wants the captain to look away.",
        "action": "Mara offers an obsolete harbor token.",
        "obstacle": "The captain remembers who carried it.",
        "turn": turn,
        "decision": "Mara runs for the old wall.",
        "stateChange": "Concealment becomes pursuit.",
        "residue": "Ivo is now implicated.",
        "readerYield": "A recognition payoff and a sharper question.",
        "causalLinks": [],
        "involvedCharacterIds": [],
    }


def storyboard_payload(title: str) -> dict:
    return {
        "title": title,
        "logline": "Mara must cross the harbor before the bell closes every route.",
        "dramaticQuestion": "Can Mara protect Ivo without exposing herself?",
        "thematicThroughline": "Recognition turns concealment into obligation.",
        "sequenceStrategy": "Token, recognition, bell, pursuit.",
        "endingPromise": "The old wall becomes the only route.",
        "notes": "Planning-only test scaffold.",
    }


class StoryboardWorkbenchTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "storyboard-workbench.sqlite3"
        self.db = Database(self.db_path)
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Durable storyboard workbench")
        self.studio.ingest_text(self.project["id"], MANUSCRIPT, "workbench.md")
        self.store = StoryboardWorkbenchStore(self.db)

    def tearDown(self) -> None:
        try:
            self.db.close()
        finally:
            self.temp.cleanup()

    def source(self, stable_key: str = "recognition", title: str = "Recognition") -> dict:
        return self.studio.create_beat(
            self.project["id"],
            stable_key,
            beat_payload(title, "The captain says Ivo's name."),
            decision_state="accepted",
        )

    def request(self, command_id: str, operation: str, payload: dict) -> dict:
        template = self.store.template(self.project["id"])
        return {
            "schemaVersion": COMMAND_REQUEST_VERSION,
            "commandId": command_id,
            "operation": operation,
            "rationale": "Keep this architecture change modular and inspectable.",
            "expectedManuscriptVersionId": template["expectedManuscriptVersionId"],
            "expectedManuscriptDigest": template["expectedManuscriptDigest"],
            "expectedStoryboardProjectionDigest": template[
                "expectedStoryboardProjectionDigest"
            ],
            "operationPayload": payload,
        }

    def accepted_head_state(self) -> tuple[str, int, int]:
        project_id = self.project["id"]
        return (
            self.db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (project_id,),
            )["current_manuscript_version_id"],
            self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (project_id,),
            )["count"],
            self.db.one(
                "SELECT COUNT(*) AS count FROM hierarchy_corrections hc "
                "JOIN hierarchy_manifests hm ON hm.id=hc.manifest_id WHERE hm.project_id=?",
                (project_id,),
            )["count"],
        )

    def test_edit_appends_one_proposed_revision_and_replays_without_canon_mutation(self) -> None:
        source = self.source()
        source_revision_id = source["currentRevisionId"]
        source_revision_digest = source["revision"]["recordDigest"]
        head_before = self.accepted_head_state()
        payload = beat_payload("Recognition tightens", "The captain names Ivo and rings the bell.")
        result = self.store.submit(
            self.project["id"],
            self.request(
                "storywork-edit-recognition",
                "edit",
                {
                    "artifactId": source["artifactId"],
                    "expectedRevisionId": source_revision_id,
                    "payload": payload,
                },
            ),
            actor_id="human:editor",
        )

        self.assertEqual("completed", result["state"]["status"])
        self.assertEqual(1, result["state"]["materializedStepCount"])
        self.assertTrue(result["authority"]["proposalOnly"])
        self.assertEqual("not-invoked", result["authority"]["providerInvocation"])
        self.assertEqual("not-invoked", result["authority"]["avatarParticipation"])
        revised = self.studio.get_story_artifact(
            self.project["id"], source["artifactId"], include_history=True
        )
        self.assertEqual("proposed", revised["revision"]["decisionState"])
        self.assertEqual(payload, revised["revision"]["payload"])
        self.assertEqual(source_revision_id, revised["revision"]["parentRevisionId"])
        self.assertEqual(2, len(revised["history"]))
        self.assertEqual(source_revision_digest, revised["history"][0]["recordDigest"])
        manifest_id = result["command"]["materializationManifest"]["manifestId"]
        self.assertEqual(
            "storyboard-workbench:storywork-edit-recognition:"
            f"manifest:{manifest_id}:step:1",
            revised["revision"]["provenance"]["method"],
        )
        self.assertEqual("deterministic", revised["revision"]["provenance"]["origin"])
        self.assertIsNone(revised["revision"]["provenance"]["providerId"])
        self.assertIsNone(revised["revision"]["provenance"]["modelId"])
        self.assertIsNone(
            revised["revision"]["provenance"]["providerInvocationId"]
        )
        self.assertEqual(head_before, self.accepted_head_state())

        replay = self.store.replay(self.project["id"], "storywork-edit-recognition")
        self.assertTrue(replay["appendOnlyChainValid"])
        self.assertTrue(replay["outputsValid"])
        self.assertFalse(replay["manuscriptMutationPerformed"])
        self.assertFalse(replay["acceptedHeadMutationPerformed"])
        self.assertFalse(replay["canonMutationPerformed"])

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE storyboard_workbench_commands SET actor_id='tampered' WHERE id=?",
                ("storywork-edit-recognition",),
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM storyboard_workbench_checkpoints WHERE command_id=?",
                ("storywork-edit-recognition",),
            )
        self.db.connection.rollback()

    def test_split_recovers_exact_materialized_prefix_after_process_interruption(self) -> None:
        source = self.source()
        source_revision_id = source["currentRevisionId"]
        head_before = self.accepted_head_state()
        request = self.request(
            "storywork-split-recognition",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source_revision_id,
                "outputs": [
                    {
                        "stableKey": "recognition-offers-token",
                        "payload": beat_payload(
                            "Offer the token", "The captain studies the obsolete token."
                        ),
                    },
                    {
                        "stableKey": "recognition-names-ivo",
                        "payload": beat_payload(
                            "Name Ivo", "The captain says Ivo's name and rings the bell."
                        ),
                    },
                ],
            },
        )

        original_append = self.store._append_checkpoint
        interrupted = {"raised": False}

        def interrupt_after_materialization(*args, **kwargs):
            if kwargs.get("step_ordinal") == 1 and not interrupted["raised"]:
                interrupted["raised"] = True
                raise RuntimeError("simulated process interruption")
            return original_append(*args, **kwargs)

        self.store._append_checkpoint = interrupt_after_materialization  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "simulated process interruption"):
            self.store.submit(
                self.project["id"], request, actor_id="human:editor"
            )
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM storyboard_workbench_checkpoints "
                "WHERE command_id=?",
                ("storywork-split-recognition",),
            )["count"],
        )
        self.assertEqual(
            1,
            self.db.one(
                "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=? AND stable_key LIKE 'recognition-%'",
                (self.project["id"],),
            )["count"],
        )

        self.db.close()
        self.db = Database(self.db_path)
        self.studio = StoryStudio(self.db)
        recovered_store = StoryboardWorkbenchStore(self.db)
        recovery = recovered_store.recover(self.project["id"])
        self.assertTrue(recovery["ok"])
        self.assertEqual(["storywork-split-recognition"], recovery["recoveredCommandIds"])
        self.assertEqual(["storywork-split-recognition"], recovery["completedCommandIds"])
        self.assertEqual(3, recovery["checkpointWritesPerformed"])
        recovered = recovered_store.get(
            self.project["id"], "storywork-split-recognition"
        )
        self.assertEqual("completed", recovered["state"]["status"])
        self.assertEqual(2, recovered["state"]["materializedStepCount"])
        self.assertTrue(recovered["materializations"][0]["discoveredAfterRestart"])
        self.assertFalse(recovered["materializations"][1]["discoveredAfterRestart"])
        self.assertEqual(
            2,
            self.db.one(
                "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=? AND stable_key LIKE 'recognition-%'",
                (self.project["id"],),
            )["count"],
        )
        self.assertEqual(
            2,
            self.db.one(
                "SELECT COUNT(*) AS count FROM story_artifact_revisions r "
                "JOIN story_artifacts a ON a.id=r.artifact_id "
                "WHERE a.project_id=? AND a.stable_key LIKE 'recognition-%'",
                (self.project["id"],),
            )["count"],
        )
        unchanged_source = self.studio.get_story_artifact(
            self.project["id"], source["artifactId"], include_history=True
        )
        self.assertEqual(source_revision_id, unchanged_source["currentRevisionId"])
        self.assertEqual(1, len(unchanged_source["history"]))
        self.assertEqual(head_before, self.accepted_head_state())

    def test_merge_seals_all_source_revisions_and_creates_one_planning_proposal(self) -> None:
        first = self.source("gate-recognition", "Gate recognition")
        second = self.source("bell-consequence", "Bell consequence")
        sources = sorted(
            [
                {
                    "artifactId": first["artifactId"],
                    "expectedRevisionId": first["currentRevisionId"],
                },
                {
                    "artifactId": second["artifactId"],
                    "expectedRevisionId": second["currentRevisionId"],
                },
            ],
            key=lambda item: item["artifactId"],
        )
        head_before = self.accepted_head_state()
        result = self.store.submit(
            self.project["id"],
            self.request(
                "storywork-merge-gate-bell",
                "merge",
                {
                    "sources": sources,
                    "output": {
                        "stableKey": "gate-recognition-and-bell",
                        "payload": beat_payload(
                            "Recognition rings", "The captain recognizes Mara and rings for Ivo."
                        ),
                    },
                },
            ),
            actor_id="human:editor",
        )
        self.assertEqual("completed", result["state"]["status"])
        self.assertEqual(2, len(result["command"]["materializationManifest"]["source"]["artifactRevisions"]))
        output = self.studio.get_story_artifact(
            self.project["id"], result["materializations"][0]["artifactId"]
        )
        self.assertEqual("proposed", output["revision"]["decisionState"])
        self.assertEqual([], output["revision"]["links"]["hierarchy"]["sourceUnitIds"])
        self.assertEqual(first["currentRevisionId"], self.studio.get_story_artifact(
            self.project["id"], first["artifactId"]
        )["currentRevisionId"])
        self.assertEqual(second["currentRevisionId"], self.studio.get_story_artifact(
            self.project["id"], second["artifactId"]
        )["currentRevisionId"])
        self.assertEqual(head_before, self.accepted_head_state())

    def test_recovery_resumes_after_a_persisted_materialized_prefix_checkpoint(self) -> None:
        source = self.source("checkpoint-prefix", "Checkpoint prefix")
        request = self.request(
            "storywork-checkpoint-prefix",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {
                        "stableKey": "checkpoint-prefix-one",
                        "payload": beat_payload("Prefix one", "The captain sees the token."),
                    },
                    {
                        "stableKey": "checkpoint-prefix-two",
                        "payload": beat_payload("Prefix two", "The captain names Ivo."),
                    },
                ],
            },
        )
        original_materialize = self.store._materialize_step

        def stop_before_second(command, step, actor_id):
            if step["ordinal"] == 2:
                raise RuntimeError("simulated restart after prefix checkpoint")
            return original_materialize(command, step, actor_id)

        self.store._materialize_step = stop_before_second  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "after prefix checkpoint"):
            self.store.submit(self.project["id"], request, actor_id="human:editor")
        pending = self.store.get(self.project["id"], "storywork-checkpoint-prefix")
        self.assertEqual("step-materialized", pending["state"]["status"])
        self.assertTrue(pending["state"]["restartRecoverable"])
        self.assertEqual(1, pending["state"]["materializedStepCount"])

        self.db.close()
        self.db = Database(self.db_path)
        self.studio = StoryStudio(self.db)
        recovered_store = StoryboardWorkbenchStore(self.db)
        recovery = recovered_store.recover(self.project["id"])
        self.assertEqual(["storywork-checkpoint-prefix"], recovery["recoveredCommandIds"])
        self.assertEqual(2, recovery["checkpointWritesPerformed"])
        completed = recovered_store.get(self.project["id"], "storywork-checkpoint-prefix")
        self.assertEqual("completed", completed["state"]["status"])
        self.assertEqual(2, completed["state"]["materializedStepCount"])

    def test_recovery_blocks_unrelated_storyboard_projection_drift_before_writing(self) -> None:
        source = self.source("projection-source", "Projection source")
        request = self.request(
            "storywork-projection-cas",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {
                        "stableKey": "projection-cas-one",
                        "payload": beat_payload("CAS one", "The captain studies the token."),
                    },
                    {
                        "stableKey": "projection-cas-two",
                        "payload": beat_payload("CAS two", "The captain names Ivo."),
                    },
                ],
            },
        )

        def stop_before_first_step(*_args, **_kwargs):
            raise RuntimeError("simulated pause before first proposal")

        self.store._materialize_step = stop_before_first_step  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "before first proposal"):
            self.store.submit(self.project["id"], request, actor_id="human:editor")
        self.source("unrelated-projection-change", "Unrelated projection change")
        artifact_count_before = self.db.one(
            "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=?",
            (self.project["id"],),
        )["count"]

        recovered_store = StoryboardWorkbenchStore(self.db)
        recovery = recovered_store.recover(self.project["id"])
        self.assertEqual([], recovery["completedCommandIds"])
        self.assertEqual(["storywork-projection-cas"], recovery["blockedCommandIds"])
        blocked = recovered_store.get(self.project["id"], "storywork-projection-cas")
        self.assertEqual("blocked", blocked["state"]["status"])
        self.assertEqual(0, blocked["state"]["materializedStepCount"])
        self.assertEqual(
            artifact_count_before,
            self.db.one(
                "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=?",
                (self.project["id"],),
            )["count"],
        )

    def test_checkpoint_cas_blocks_projection_change_after_materialization(self) -> None:
        source = self.source("checkpoint-cas-source", "Checkpoint CAS source")
        request = self.request(
            "storywork-checkpoint-cas",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {"stableKey": "checkpoint-cas-one", "payload": beat_payload("One", "One.")},
                    {"stableKey": "checkpoint-cas-two", "payload": beat_payload("Two", "Two.")},
                ],
            },
        )
        head_before = self.accepted_head_state()
        original_append = self.store._append_checkpoint
        injected = {"done": False}

        def race_before_checkpoint(*args, **kwargs):
            if args[2] == "step-materialized" and not injected["done"]:
                injected["done"] = True
                self.source("checkpoint-race", "Concurrent planning change")
            return original_append(*args, **kwargs)

        self.store._append_checkpoint = race_before_checkpoint  # type: ignore[method-assign]
        result = self.store.submit(
            self.project["id"], request, actor_id="human:editor"
        )
        self.assertEqual("blocked", result["state"]["status"])
        self.assertEqual(0, result["state"]["materializedStepCount"])
        first, second = result["command"]["materializationManifest"]["steps"]
        self.assertIsNotNone(
            self.studio.get_story_artifact(self.project["id"], first["artifactId"])
        )
        self.assertIsNone(
            self.studio.get_story_artifact(self.project["id"], second["artifactId"])
        )
        self.assertEqual(head_before, self.accepted_head_state())

    def test_checkpoint_cas_blocks_manuscript_head_change_after_materialization(self) -> None:
        source = self.source("head-cas-source", "Head CAS source")
        request = self.request(
            "storywork-head-cas",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {"stableKey": "head-cas-one", "payload": beat_payload("One", "One.")},
                    {"stableKey": "head-cas-two", "payload": beat_payload("Two", "Two.")},
                ],
            },
        )
        original_append = self.store._append_checkpoint
        injected = {"done": False}

        def race_before_checkpoint(*args, **kwargs):
            if args[2] == "step-materialized" and not injected["done"]:
                injected["done"] = True
                self.studio.ingest_text(
                    self.project["id"], MANUSCRIPT + "\nThe old wall opens.\n", "new-head.md"
                )
            return original_append(*args, **kwargs)

        self.store._append_checkpoint = race_before_checkpoint  # type: ignore[method-assign]
        result = self.store.submit(
            self.project["id"], request, actor_id="human:editor"
        )
        self.assertEqual("blocked", result["state"]["status"])
        self.assertEqual(0, result["state"]["materializedStepCount"])
        self.assertFalse(result["state"]["sourceStillCurrent"])
        second = result["command"]["materializationManifest"]["steps"][1]
        self.assertIsNone(
            self.studio.get_story_artifact(self.project["id"], second["artifactId"])
        )

    def test_recovery_rejects_discovered_revision_that_is_no_longer_current(self) -> None:
        source = self.source("advanced-output-source", "Advanced output source")
        request = self.request(
            "storywork-advanced-output",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {
                        "stableKey": "advanced-output-one",
                        "payload": beat_payload("First output", "The token catches the light."),
                    },
                    {
                        "stableKey": "advanced-output-two",
                        "payload": beat_payload("Second output", "The captain names Ivo."),
                    },
                ],
            },
        )
        original_append = self.store._append_checkpoint

        def stop_before_first_checkpoint(*args, **kwargs):
            if kwargs.get("step_ordinal") == 1:
                raise RuntimeError("simulated pause before first checkpoint")
            return original_append(*args, **kwargs)

        self.store._append_checkpoint = stop_before_first_checkpoint  # type: ignore[method-assign]
        with self.assertRaisesRegex(RuntimeError, "before first checkpoint"):
            self.store.submit(self.project["id"], request, actor_id="human:editor")
        pending = StoryboardWorkbenchStore(self.db).get(
            self.project["id"], "storywork-advanced-output"
        )
        first_step = pending["command"]["materializationManifest"]["steps"][0]
        first = self.studio.get_story_artifact(self.project["id"], first_step["artifactId"])
        advanced_payload = beat_payload("Advanced output", "A human changes the turn.")
        advanced = self.studio.revise_story_artifact(
            self.project["id"],
            first["artifactId"],
            first["currentRevisionId"],
            payload=advanced_payload,
            decision_state="proposed",
            provenance={"origin": "human", "method": "manual-storyboarding"},
            actor_id="human:other-editor",
        )

        recovered_store = StoryboardWorkbenchStore(self.db)
        recovery = recovered_store.recover(self.project["id"])
        self.assertEqual(["storywork-advanced-output"], recovery["blockedCommandIds"])
        blocked = recovered_store.get(self.project["id"], "storywork-advanced-output")
        self.assertEqual("blocked", blocked["state"]["status"])
        self.assertEqual(0, blocked["state"]["materializedStepCount"])
        self.assertEqual(2, advanced["revision"]["revisionNumber"])
        self.assertIsNone(
            self.studio.get_story_artifact(
                self.project["id"],
                pending["command"]["materializationManifest"]["steps"][1]["artifactId"],
            )
        )

    def test_recovery_rejects_discovered_output_with_different_exact_links(self) -> None:
        parent = self.studio.create_storyboard(
            self.project["id"],
            "forged-parent",
            storyboard_payload("Forged parent"),
            decision_state="accepted",
        )
        source = self.source("link-source", "Link source")
        request = self.request(
            "storywork-link-binding",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {"stableKey": "link-one", "payload": beat_payload("Link one", "One.")},
                    {"stableKey": "link-two", "payload": beat_payload("Link two", "Two.")},
                ],
            },
        )
        self.store._materialize_step = (  # type: ignore[method-assign]
            lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("pause for link forge"))
        )
        with self.assertRaisesRegex(RuntimeError, "link forge"):
            self.store.submit(self.project["id"], request, actor_id="human:editor")
        pending_store = StoryboardWorkbenchStore(self.db)
        pending = pending_store.get(self.project["id"], "storywork-link-binding")
        manifest = pending["command"]["materializationManifest"]
        step = manifest["steps"][0]
        method = (
            "storyboard-workbench:storywork-link-binding:"
            f"manifest:{manifest['manifestId']}:step:1"
        )
        pending_store.storyboards.create(
            self.project["id"],
            step["artifactType"],
            step["stableKey"],
            step["payload"],
            decision_state="proposed",
            parent_artifact_id=parent["artifactId"],
            provenance={
                "origin": "deterministic",
                "method": method,
                "notes": "Proposal-only split materialization; no source prose, accepted head, canon, provider, or Avatar mutation.",
            },
            actor_id="human:editor",
        )

        recovery = StoryboardWorkbenchStore(self.db).recover(self.project["id"])
        self.assertEqual(["storywork-link-binding"], recovery["blockedCommandIds"])
        blocked = StoryboardWorkbenchStore(self.db).get(
            self.project["id"], "storywork-link-binding"
        )
        self.assertEqual(0, blocked["state"]["materializedStepCount"])

    def test_recovery_rejects_unproven_provider_or_avatar_provenance(self) -> None:
        source = self.source("provenance-source", "Provenance source")
        request = self.request(
            "storywork-provenance-binding",
            "split",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "outputs": [
                    {
                        "stableKey": "provenance-one",
                        "payload": beat_payload("Provenance one", "One."),
                    },
                    {
                        "stableKey": "provenance-two",
                        "payload": beat_payload("Provenance two", "Two."),
                    },
                ],
            },
        )
        self.store._materialize_step = (  # type: ignore[method-assign]
            lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("pause for provenance forge"))
        )
        with self.assertRaisesRegex(RuntimeError, "provenance forge"):
            self.store.submit(self.project["id"], request, actor_id="human:editor")
        pending_store = StoryboardWorkbenchStore(self.db)
        pending = pending_store.get(self.project["id"], "storywork-provenance-binding")
        manifest = pending["command"]["materializationManifest"]
        step = manifest["steps"][0]
        pending_store.storyboards.create(
            self.project["id"],
            step["artifactType"],
            step["stableKey"],
            step["payload"],
            decision_state="proposed",
            provenance={
                "origin": "verified-provider",
                "method": (
                    "storyboard-workbench:storywork-provenance-binding:"
                    f"manifest:{manifest['manifestId']}:step:1"
                ),
                "notes": "A provider and Avatar allegedly participated.",
                "providerId": "unverified-provider",
                "modelId": "unverified-model",
                "providerInvocationId": "unverified-invocation",
            },
            actor_id="human:editor",
        )

        recovery = StoryboardWorkbenchStore(self.db).recover(self.project["id"])
        self.assertEqual(["storywork-provenance-binding"], recovery["blockedCommandIds"])
        blocked = StoryboardWorkbenchStore(self.db).get(
            self.project["id"], "storywork-provenance-binding"
        )
        self.assertEqual(0, blocked["state"]["materializedStepCount"])
        self.assertEqual("not-invoked", blocked["authority"]["providerInvocation"])
        self.assertEqual("not-invoked", blocked["authority"]["avatarParticipation"])

    def test_nested_operation_contracts_reject_authority_and_provenance_fields(self) -> None:
        first = self.source("closed-first", "Closed first")
        second = self.source("closed-second", "Closed second")
        invalid_requests = [
            self.request(
                "storywork-closed-edit",
                "edit",
                {
                    "artifactId": first["artifactId"],
                    "expectedRevisionId": first["currentRevisionId"],
                    "payload": beat_payload("Edited", "Edited."),
                    "decisionState": "accepted",
                },
            ),
            self.request(
                "storywork-closed-split",
                "split",
                {
                    "artifactId": first["artifactId"],
                    "expectedRevisionId": first["currentRevisionId"],
                    "outputs": [
                        {
                            "stableKey": "closed-one",
                            "payload": beat_payload("One", "One."),
                            "provenance": {"origin": "verified-provider"},
                        },
                        {"stableKey": "closed-two", "payload": beat_payload("Two", "Two.")},
                    ],
                },
            ),
            self.request(
                "storywork-closed-merge",
                "merge",
                {
                    "sources": sorted(
                        [
                            {"artifactId": first["artifactId"], "expectedRevisionId": first["currentRevisionId"]},
                            {"artifactId": second["artifactId"], "expectedRevisionId": second["currentRevisionId"]},
                        ],
                        key=lambda item: item["artifactId"],
                    ),
                    "output": {
                        "stableKey": "closed-merge",
                        "payload": beat_payload("Merge", "Merge."),
                        "links": {},
                    },
                },
            ),
        ]
        for request in invalid_requests:
            with self.subTest(command=request["commandId"]):
                with self.assertRaises(StoryboardWorkbenchError) as caught:
                    self.store.submit(self.project["id"], request)
                self.assertEqual(
                    "storyboard_workbench_contract_invalid", caught.exception.code
                )
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS count FROM storyboard_workbench_commands"
            )["count"],
        )

    def test_cross_project_stale_head_and_duplicate_command_ids_fail_closed(self) -> None:
        source = self.source("cas-source", "CAS source")
        other = self.studio.create_project("Other project")
        self.studio.ingest_text(other["id"], MANUSCRIPT, "other.md")
        other_template = self.store.template(other["id"])
        foreign_request = {
            "schemaVersion": COMMAND_REQUEST_VERSION,
            "commandId": "storywork-cross-project",
            "operation": "edit",
            "rationale": "This must not cross project custody.",
            "expectedManuscriptVersionId": other_template["expectedManuscriptVersionId"],
            "expectedManuscriptDigest": other_template["expectedManuscriptDigest"],
            "expectedStoryboardProjectionDigest": other_template[
                "expectedStoryboardProjectionDigest"
            ],
            "operationPayload": {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "payload": beat_payload("Foreign", "Foreign."),
            },
        }
        with self.assertRaises(StoryboardWorkbenchError) as cross:
            self.store.submit(other["id"], foreign_request)
        self.assertEqual("storyboard_workbench_artifact_unknown", cross.exception.code)

        stale_request = self.request(
            "storywork-stale-head",
            "edit",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "payload": beat_payload("Stale", "Stale."),
            },
        )
        self.studio.ingest_text(
            self.project["id"], MANUSCRIPT + "\nA new accepted ending.\n", "stale.md"
        )
        with self.assertRaises(StoryboardWorkbenchError) as stale:
            self.store.submit(self.project["id"], stale_request)
        self.assertEqual("storyboard_workbench_source_stale", stale.exception.code)

        fresh_source = self.source("duplicate-source", "Duplicate source")
        first_request = self.request(
            "storywork-duplicate-id",
            "split",
            {
                "artifactId": fresh_source["artifactId"],
                "expectedRevisionId": fresh_source["currentRevisionId"],
                "outputs": [
                    {"stableKey": "duplicate-one", "payload": beat_payload("One", "One.")},
                    {"stableKey": "duplicate-two", "payload": beat_payload("Two", "Two.")},
                ],
            },
        )
        self.store.submit(self.project["id"], first_request)
        artifact_count = self.db.one(
            "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=?",
            (self.project["id"],),
        )["count"]
        duplicate_request = self.request(
            "storywork-duplicate-id",
            "split",
            {
                "artifactId": fresh_source["artifactId"],
                "expectedRevisionId": fresh_source["currentRevisionId"],
                "outputs": [
                    {"stableKey": "duplicate-three", "payload": beat_payload("Three", "Three.")},
                    {"stableKey": "duplicate-four", "payload": beat_payload("Four", "Four.")},
                ],
            },
        )
        with self.assertRaises(StoryboardWorkbenchError) as duplicate:
            self.store.submit(self.project["id"], duplicate_request)
        self.assertEqual("storyboard_workbench_command_exists", duplicate.exception.code)
        self.assertEqual(
            artifact_count,
            self.db.one(
                "SELECT COUNT(*) AS count FROM story_artifacts WHERE project_id=?",
                (self.project["id"],),
            )["count"],
        )

    def test_invalid_or_stale_commands_fail_before_a_command_record_is_written(self) -> None:
        source = self.source()
        request = self.request(
            "storywork-invalid",
            "edit",
            {
                "artifactId": source["artifactId"],
                "expectedRevisionId": source["currentRevisionId"],
                "payload": source["revision"]["payload"],
            },
        )
        request["unexpected"] = True
        with self.assertRaises(StoryboardWorkbenchError) as caught:
            self.store.submit(self.project["id"], request)
        self.assertEqual("storyboard_workbench_contract_invalid", caught.exception.code)
        self.assertEqual(
            0,
            self.db.one(
                "SELECT COUNT(*) AS count FROM storyboard_workbench_commands"
            )["count"],
        )


if __name__ == "__main__":
    unittest.main()
