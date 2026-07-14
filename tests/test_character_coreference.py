from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.character_coreference import (
    AUTHORITY,
    COMMAND_VERSION,
    PROJECTION_VERSION,
    REPLAY_VERSION,
    RESOLUTION_VERSION,
    CharacterCoreferenceError,
    CharacterCoreferenceStore,
    validate_coreference_command,
    validate_coreference_projection,
    validate_coreference_replay,
    validate_coreference_resolution,
)
from hapa_wisdom_studio.db import Database, json_dump, json_load, utc_now
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
TEXT = (
    "# Chapter One\n\n"
    "Mara Vale entered the quay. Captain Vale raised the lantern. "
    "Mara Vale answered the bell.\n\n"
    "Jon Gray watched from the bridge. John Grey watched from the market.\n"
)


class CharacterCoreferenceStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db = Database(Path(self.temp.name) / "coreference.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Coreference Harbor")
        self.project_id = self.project["id"]
        imported = self.studio.ingest_text(self.project_id, TEXT, "coreference.md")
        self.version = self.db.one(
            "SELECT * FROM manuscript_versions WHERE id=?",
            (imported["manuscriptVersionId"],),
        )
        self.source = self.db.one(
            "SELECT * FROM source_documents WHERE id=?",
            (self.version["source_document_id"],),
        )
        now = utc_now()
        self.character_ids = {
            "Mara Vale": "character-mara-vale",
            "Captain Vale": "character-captain-vale",
            "Jon Gray": "character-jon-gray",
            "John Grey": "character-john-grey",
        }
        with self.db.transaction() as cx:
            for index, (surface, object_id) in enumerate(self.character_ids.items()):
                cx.execute(
                    "INSERT INTO story_objects(id,project_id,object_type,stable_key,created_at,updated_at) "
                    "VALUES(?,?,?,?,?,?)",
                    (object_id, self.project_id, "character", f"character-{index}", now, now),
                )
        self.store = CharacterCoreferenceStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    @staticmethod
    def human_provenance() -> dict:
        return {
            "actorId": "human:test-author",
            "actorType": "human",
            "executionId": None,
            "runId": None,
            "providerId": None,
            "modelId": None,
            "invocationId": None,
            "method": "author-coreference-review",
            "methodVersion": "1.0.0",
            "truthStatus": "human-decision",
        }

    @staticmethod
    def provider_provenance() -> dict:
        return {
            "actorId": "avatar:identity-reader",
            "actorType": "provider-model",
            "executionId": "execution:coreference-1",
            "runId": "run:coreference-1",
            "providerId": "provider:test-fixture",
            "modelId": "model:test-coreference",
            "invocationId": "invocation:coreference-1",
            "method": "provider-coreference-candidate",
            "methodVersion": "1.0.0",
            "truthStatus": "provider-hypothesis",
        }

    @staticmethod
    def deterministic_provenance() -> dict:
        return {
            "actorId": "system:alias-collision-detector",
            "actorType": "deterministic-extractor",
            "executionId": "execution:detector-1",
            "runId": None,
            "providerId": None,
            "modelId": None,
            "invocationId": None,
            "method": "surface-similarity",
            "methodVersion": "1.0.0",
            "truthStatus": "deterministic-candidate",
        }

    def aliases(self, *surfaces: str, object_override: dict[str, str | None] | None = None) -> list[dict]:
        object_override = object_override or {}
        result = []
        for surface in surfaces:
            alias_id = "alias:" + surface.lower().replace(" ", "-").replace(".", "")
            result.append({
                "aliasId": alias_id,
                "surfaceForm": surface,
                "characterObjectId": object_override.get(surface, self.character_ids.get(surface)),
            })
        return sorted(result, key=lambda item: item["aliasId"])

    def evidence(self, resolution_id: str, alias: dict, role: str, occurrence: int = 0) -> dict:
        starts = []
        cursor = 0
        while True:
            found = TEXT.find(alias["surfaceForm"], cursor)
            if found < 0:
                break
            starts.append(found)
            cursor = found + 1
        start = starts[occurrence]
        end = start + len(alias["surfaceForm"])
        chunk = next(
            item
            for item in self.db.all(
                "SELECT * FROM chunks WHERE manuscript_version_id=? ORDER BY ordinal",
                (self.version["id"],),
            )
            if int(item["start_offset"]) <= start and end <= int(item["end_offset"])
        )
        document = {
            "evidenceId": f"evidence:{resolution_id}:{alias['aliasId'].split(':', 1)[-1]}",
            "aliasId": alias["aliasId"],
            "sourceType": "manuscript-span",
            "projectId": self.project_id,
            "sourceDocumentId": self.source["id"],
            "sourceDocumentDigest": self.source["content_digest"],
            "manuscriptVersionId": self.version["id"],
            "manuscriptDigest": self.version["content_digest"],
            "chunkId": chunk["id"],
            "chunkDigest": chunk["content_digest"],
            "spanStartOffset": start,
            "spanEndOffset": end,
            "quote": TEXT[start:end],
            "quoteDigest": digest_text(TEXT[start:end]),
            "mentionStartOffset": start,
            "mentionEndOffset": end,
            "mentionText": alias["surfaceForm"],
            "mentionDigest": digest_text(alias["surfaceForm"]),
            "evidenceRole": role,
            "truthStatus": "source-text",
        }
        document["recordDigest"] = digest_text(json_dump(document))
        return document

    def command(
        self,
        resolution_id: str,
        operation: str,
        aliases: list[dict],
        role: str,
        *,
        provenance: dict | None = None,
        collision_key: str | None = None,
        supersedes: list[str] | None = None,
        reverses: str | None = None,
        expected_parent: tuple[str | None, str | None] | None = None,
        confidence: float | None = None,
    ) -> dict:
        if expected_parent is None:
            projection = self.store.projection(self.project_id)
            expected_parent = (
                projection["headResolutionId"],
                projection["headRecordDigest"],
            )
        certainty = "uncertain" if operation == "defer" else "confirmed"
        if confidence is None:
            confidence = 0.62 if operation == "defer" else 0.96
        return {
            "schemaVersion": COMMAND_VERSION,
            "resolutionId": resolution_id,
            "expectedParentResolutionId": expected_parent[0],
            "expectedParentRecordDigest": expected_parent[1],
            "operation": operation,
            "aliases": copy.deepcopy(aliases),
            "canonicalAliasId": aliases[0]["aliasId"] if operation == "merge" else None,
            "certainty": certainty,
            "confidence": confidence,
            "collisionKey": collision_key,
            "supersedesResolutionIds": sorted(supersedes or []),
            "reversesResolutionId": reverses,
            "evidence": [self.evidence(resolution_id, alias, role) for alias in aliases],
            "rationale": f"Fixture decision for {operation}.",
            "provenance": copy.deepcopy(provenance or self.human_provenance()),
        }

    def test_confirmed_merge_is_source_bound_non_mutating_and_reversible(self) -> None:
        aliases = self.aliases("Mara Vale", "Captain Vale")
        head_before = self.db.one(
            "SELECT current_manuscript_version_id FROM projects WHERE id=?",
            (self.project_id,),
        )["current_manuscript_version_id"]
        versions_before = self.db.one(
            "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
            (self.project_id,),
        )["count"]
        objects_before = self.db.all(
            "SELECT * FROM story_objects WHERE project_id=? ORDER BY id",
            (self.project_id,),
        )

        merged = self.store.append(
            self.project_id,
            self.command(
                "coref:merge:vale",
                "merge",
                aliases,
                "supports-same-character",
            ),
        )
        self.assertFalse(merged["idempotent"])
        self.assertEqual(RESOLUTION_VERSION, merged["resolution"]["schemaVersion"])
        self.assertEqual(PROJECTION_VERSION, merged["projection"]["schemaVersion"])
        self.assertEqual([item["aliasId"] for item in aliases], merged["projection"]["clusters"][0]["aliasIds"])
        self.assertEqual(AUTHORITY, merged["resolution"]["authority"])
        sealed_merge = self.db.one(
            "SELECT record_json FROM character_coreference_resolutions WHERE id='coref:merge:vale'"
        )["record_json"]

        reversed_result = self.store.append(
            self.project_id,
            self.command(
                "coref:reverse:vale",
                "reverse",
                aliases,
                "reversal",
                reverses="coref:merge:vale",
            ),
        )
        projection = reversed_result["projection"]
        self.assertEqual([], projection["clusters"])
        self.assertEqual([item["aliasId"] for item in aliases], projection["singletonAliasIds"])
        self.assertEqual("coref:merge:vale", projection["reversedMerges"][0]["mergeResolutionId"])
        self.assertEqual(2, len(self.store.history(self.project_id)))
        self.assertEqual(
            sealed_merge,
            self.db.one(
                "SELECT record_json FROM character_coreference_resolutions WHERE id='coref:merge:vale'"
            )["record_json"],
        )
        self.assertEqual(
            head_before,
            self.db.one(
                "SELECT current_manuscript_version_id FROM projects WHERE id=?",
                (self.project_id,),
            )["current_manuscript_version_id"],
        )
        self.assertEqual(
            versions_before,
            self.db.one(
                "SELECT COUNT(*) AS count FROM manuscript_versions WHERE project_id=?",
                (self.project_id,),
            )["count"],
        )
        self.assertEqual(
            objects_before,
            self.db.all("SELECT * FROM story_objects WHERE project_id=? ORDER BY id", (self.project_id,)),
        )
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='character-coreference.resolution-appended' "
            "ORDER BY created_at DESC LIMIT 1"
        )
        payload = json_load(event["payload_json"], {})
        self.assertNotIn("quote", payload)
        self.assertNotIn("mentionText", payload)

    def test_uncertain_provider_collision_stays_separate_until_human_supersession(self) -> None:
        aliases = self.aliases("Jon Gray", "John Grey")
        deferred = self.store.append(
            self.project_id,
            self.command(
                "coref:defer:gray-grey",
                "defer",
                aliases,
                "ambiguous",
                provenance=self.provider_provenance(),
                collision_key="collision:gray-grey",
            ),
        )
        self.assertEqual([], deferred["projection"]["clusters"])
        self.assertEqual(1, len(deferred["projection"]["uncertainCollisions"]))
        self.assertEqual(
            [item["aliasId"] for item in aliases],
            deferred["projection"]["singletonAliasIds"],
        )
        rows_before = self.db.one("SELECT COUNT(*) AS count FROM character_coreference_resolutions")["count"]
        events_before = self.db.one(
            "SELECT COUNT(*) AS count FROM events WHERE event_type='character-coreference.resolution-appended'"
        )["count"]
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(
                self.project_id,
                self.command(
                    "coref:merge:gray-grey:missing-supersession",
                    "merge",
                    aliases,
                    "supports-same-character",
                ),
            )
        self.assertEqual("coreference_uncertain_collision_active", raised.exception.code)
        self.assertEqual(rows_before, self.db.one("SELECT COUNT(*) AS count FROM character_coreference_resolutions")["count"])
        self.assertEqual(
            events_before,
            self.db.one(
                "SELECT COUNT(*) AS count FROM events WHERE event_type='character-coreference.resolution-appended'"
            )["count"],
        )

        merged = self.store.append(
            self.project_id,
            self.command(
                "coref:merge:gray-grey",
                "merge",
                aliases,
                "supports-same-character",
                supersedes=["coref:defer:gray-grey"],
            ),
        )
        self.assertEqual([], merged["projection"]["uncertainCollisions"])
        self.assertEqual(1, len(merged["projection"]["clusters"]))
        self.assertEqual(
            "provider-hypothesis",
            self.store.get_resolution(self.project_id, "coref:defer:gray-grey")["provenance"]["truthStatus"],
        )

    def test_confirmed_separation_blocks_merge_and_requires_explicit_supersession(self) -> None:
        aliases = self.aliases("Jon Gray", "John Grey")
        self.store.append(
            self.project_id,
            self.command(
                "coref:defer:before-separation",
                "defer",
                aliases,
                "ambiguous",
                provenance=self.provider_provenance(),
                collision_key="collision:gray-grey",
            ),
        )
        separated = self.store.append(
            self.project_id,
            self.command(
                "coref:separate:gray-grey",
                "keep-separate",
                aliases,
                "supports-distinct-character",
                collision_key="collision:gray-grey",
                supersedes=["coref:defer:before-separation"],
            ),
        )
        self.assertEqual(1, len(separated["projection"]["separationConstraints"]))
        self.assertEqual([], separated["projection"]["uncertainCollisions"])
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(
                self.project_id,
                self.command(
                    "coref:defer:cannot-reopen",
                    "defer",
                    aliases,
                    "ambiguous",
                    provenance=self.provider_provenance(),
                    collision_key="collision:gray-grey-reopened",
                ),
            )
        self.assertEqual("coreference_collision_already_resolved", raised.exception.code)
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(
                self.project_id,
                self.command(
                    "coref:merge:gray-grey:blocked",
                    "merge",
                    aliases,
                    "supports-same-character",
                ),
            )
        self.assertEqual("coreference_uncertain_collision_active", raised.exception.code)

        larger = self.aliases("Mara Vale", "Captain Vale", "Jon Gray", "John Grey")
        merged = self.store.append(
            self.project_id,
            self.command(
                "coref:merge:larger-scope",
                "merge",
                larger,
                "supports-same-character",
                supersedes=["coref:separate:gray-grey"],
            ),
        )
        self.assertEqual(4, len(merged["projection"]["clusters"][0]["aliasIds"]))

    def test_evidence_and_character_bindings_fail_closed_without_partial_writes(self) -> None:
        aliases = self.aliases("Mara Vale", "Captain Vale")
        invalid = self.command(
            "coref:merge:bad-quote",
            "merge",
            aliases,
            "supports-same-character",
        )
        invalid["evidence"][0]["quote"] = "not source text"
        invalid["evidence"][0]["quoteDigest"] = digest_text("not source text")
        evidence_without_digest = {
            key: value for key, value in invalid["evidence"][0].items() if key != "recordDigest"
        }
        invalid["evidence"][0]["recordDigest"] = digest_text(json_dump(evidence_without_digest))
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(self.project_id, invalid)
        self.assertEqual("coreference_evidence_quote_mismatch", raised.exception.code)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM character_coreference_resolutions")["count"])

        unbound = self.aliases(
            "Mara Vale",
            "Captain Vale",
            object_override={"Captain Vale": "character:does-not-exist"},
        )
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(
                self.project_id,
                self.command(
                    "coref:merge:bad-character",
                    "merge",
                    unbound,
                    "supports-same-character",
                ),
            )
        self.assertEqual("coreference_character_binding_invalid", raised.exception.code)
        self.assertEqual(0, self.db.one("SELECT COUNT(*) AS count FROM character_coreference_resolutions")["count"])

    def test_actor_authority_parent_idempotency_and_append_only_storage(self) -> None:
        aliases = self.aliases("Jon Gray", "John Grey")
        provider_merge = self.command(
            "coref:merge:provider-forbidden",
            "merge",
            aliases,
            "supports-same-character",
            provenance=self.provider_provenance(),
        )
        with self.assertRaises(CharacterCoreferenceError) as raised:
            validate_coreference_command(provider_merge)
        self.assertEqual("coreference_merge_not_confirmed", raised.exception.code)

        deterministic = self.command(
            "coref:defer:deterministic",
            "defer",
            aliases,
            "ambiguous",
            provenance=self.deterministic_provenance(),
            collision_key="collision:deterministic",
        )
        first = self.store.append(self.project_id, deterministic)
        retry = self.store.append(self.project_id, deterministic)
        self.assertFalse(first["idempotent"])
        self.assertTrue(retry["idempotent"])
        self.assertEqual(first["resolution"]["recordDigest"], retry["resolution"]["recordDigest"])

        drifted_aliases = self.aliases("Mara Vale", "Captain Vale")
        next(item for item in drifted_aliases if item["surfaceForm"] == "Mara Vale")["aliasId"] = "alias:jon-gray"
        drifted_aliases.sort(key=lambda item: item["aliasId"])
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(
                self.project_id,
                self.command(
                    "coref:defer:alias-drift",
                    "defer",
                    drifted_aliases,
                    "ambiguous",
                    provenance=self.provider_provenance(),
                    collision_key="collision:alias-drift",
                ),
            )
        self.assertEqual("coreference_alias_identity_drift", raised.exception.code)

        conflicting_retry = copy.deepcopy(deterministic)
        conflicting_retry["rationale"] = "A different command under the same resolution identity."
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(self.project_id, conflicting_retry)
        self.assertEqual("coreference_idempotency_conflict", raised.exception.code)

        stale = self.command(
            "coref:separate:stale",
            "keep-separate",
            aliases,
            "supports-distinct-character",
            collision_key="collision:stale",
            expected_parent=(None, None),
        )
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.append(self.project_id, stale)
        self.assertEqual("coreference_parent_conflict", raised.exception.code)

        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "UPDATE character_coreference_resolutions SET actor_id='human:tamper' "
                "WHERE id='coref:defer:deterministic'"
            )
        self.db.connection.rollback()
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.connection.execute(
                "DELETE FROM character_coreference_resolutions WHERE id='coref:defer:deterministic'"
            )
        self.db.connection.rollback()
        self.assertEqual(1, len(self.store.history(self.project_id)))

    def test_replay_detects_projection_head_drift(self) -> None:
        aliases = self.aliases("Mara Vale", "Captain Vale")
        self.store.append(
            self.project_id,
            self.command(
                "coref:merge:replay",
                "merge",
                aliases,
                "supports-same-character",
            ),
        )
        healthy = self.store.replay(self.project_id)
        self.assertEqual(REPLAY_VERSION, healthy["schemaVersion"])
        self.assertTrue(healthy["healthy"])
        self.assertTrue(all(item["passed"] for item in healthy["observations"]))

        self.db.connection.execute(
            "UPDATE character_coreference_streams SET head_record_digest=? WHERE project_id=?",
            ("f" * 64, self.project_id),
        )
        self.db.connection.commit()
        with self.assertRaises(CharacterCoreferenceError) as raised:
            self.store.projection(self.project_id)
        self.assertEqual("coreference_projection_head_drift", raised.exception.code)
        replay = self.store.replay(self.project_id)
        self.assertFalse(replay["healthy"])
        self.assertIsNotNone(replay["projection"])
        self.assertIn("projection-head", [item["code"] for item in replay["observations"] if not item["passed"]])

    def test_closed_schemas_and_runtime_validators_cover_all_artifacts(self) -> None:
        schema_names = [
            "character-coreference-command.schema.json",
            "character-coreference-resolution.schema.json",
            "character-coreference-projection.schema.json",
            "character-coreference-replay.schema.json",
        ]
        for name in schema_names:
            schema = json.loads((ROOT / "schemas" / name).read_text(encoding="utf-8"))
            self.assertFalse(schema["additionalProperties"], name)
            self.assertEqual("https://json-schema.org/draft/2020-12/schema", schema["$schema"])

        aliases = self.aliases("Mara Vale", "Captain Vale")
        result = self.store.append(
            self.project_id,
            self.command(
                "coref:merge:validator",
                "merge",
                aliases,
                "supports-same-character",
            ),
        )
        validate_coreference_resolution(result["resolution"])
        validate_coreference_projection(result["projection"])
        validate_coreference_replay(self.store.replay(self.project_id))
        widened = copy.deepcopy(result["projection"])
        widened["authority"]["canonMutationPerformed"] = True
        widened["projectionDigest"] = digest_text(
            json_dump({key: value for key, value in widened.items() if key != "projectionDigest"})
        )
        with self.assertRaises(CharacterCoreferenceError) as raised:
            validate_coreference_projection(widened)
        self.assertEqual("coreference_authority_invalid", raised.exception.code)


if __name__ == "__main__":
    unittest.main()
