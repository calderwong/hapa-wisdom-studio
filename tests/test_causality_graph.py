from __future__ import annotations

import copy
import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.cards import digest_text
from hapa_wisdom_studio.causality_graph import (
    ANCHOR_REF_SCHEMA_VERSION,
    AUTHORITY,
    EDGE_SCHEMA_VERSION,
    EDGE_TYPES,
    GRAPH_SCHEMA_VERSION,
    NODE_SCHEMA_VERSION,
    NODE_TYPES,
    RECOVERY_SCHEMA_VERSION,
    REPLAY_SCHEMA_VERSION,
    REQUEST_SCHEMA_VERSION,
    SELECTION_SCHEMA_VERSION,
    SOURCE_SCHEMA_VERSION,
    CausalityGraphError,
    CausalityGraphStore,
    StaleCausalityGraphError,
    build_append_request,
    seal_causality_edge,
    seal_causality_node,
    seal_evidence_anchor_reference,
    seal_selection_sync,
    seal_source_record,
    validate_append_request,
)
from hapa_wisdom_studio.db import Database, json_dump, utc_now
from hapa_wisdom_studio.hierarchy import HierarchyStore
from hapa_wisdom_studio.story import StoryStudio


BASE = "# Chapter One\n\nMara chooses to open the gate. The warning light turns red.\n"
SCHEMA_DIR = Path(__file__).resolve().parents[1] / "schemas"


class CausalityGraphStoreTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.db = Database(self.root / "causality.sqlite3")
        self.studio = StoryStudio(self.db)
        self.project = self.studio.create_project("Causality Fixture")
        self.project_id = self.project["id"]
        self.ingest = self.studio.ingest_text(self.project_id, BASE, "base.md")
        self.version_id = self.ingest["manuscriptVersionId"]
        self.manuscript_digest = self.ingest["contentDigest"]
        self.hierarchy = HierarchyStore(self.db).inspect(self.project_id, self.version_id)
        self.unit = next(item for item in self.hierarchy["units"] if item["type"] == "scene")
        self.now = utc_now()

        self.story_ids = [f"story-causal-{index:02d}" for index in range(8)]
        for index, story_id in enumerate(self.story_ids):
            self.db.connection.execute(
                """INSERT INTO story_objects(
                   id,project_id,object_type,stable_key,created_at,updated_at)
                   VALUES(?,?,?,?,?,?)""",
                (story_id, self.project_id, "scene", f"causal-object-{index:02d}", self.now, self.now),
            )

        payload = {"fixture": "sealed-semantic-assertion"}
        self.semantic_payload_digest = digest_text(json_dump(payload))
        self.db.connection.execute(
            """INSERT INTO semantic_batches(
               id,project_id,manuscript_version_id,run_id,payload_digest,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?)""",
            (
                "sembatch-causal", self.project_id, self.version_id, None,
                digest_text("causal-batch"), "provider:test", self.now,
            ),
        )
        self.db.connection.execute(
            """INSERT INTO semantic_assertions(
               id,project_id,assertion_type,current_revision_id,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            (
                "sem-causal", self.project_id, "claim", "semrev-causal",
                self.now, self.now,
            ),
        )
        self.db.connection.execute(
            """INSERT INTO semantic_assertion_revisions(
               id,semantic_id,revision_number,parent_revision_id,batch_id,
               manuscript_version_id,payload_json,payload_digest,truth_status,
               confidence,provider_invocation_id,actor_id,created_at)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                "semrev-causal", "sem-causal", 1, None, "sembatch-causal",
                self.version_id, json_dump(payload), self.semantic_payload_digest,
                "supported", 1.0, "inv-causal", "provider:test", self.now,
            ),
        )
        self.db.connection.commit()
        self.store = CausalityGraphStore(self.db)

    def tearDown(self) -> None:
        self.db.close()
        self.temp.cleanup()

    def source(self, *, candidate: bool = False, binding_id: str = "source-causal") -> dict:
        if candidate:
            return seal_source_record({
                "schemaVersion": SOURCE_SCHEMA_VERSION,
                "sourceBindingId": binding_id,
                "sourceType": "semantic-distillation-candidate",
                "recordId": "missing-candidate",
                "revisionId": "missing-candidate-revision",
                "recordDigest": digest_text("missing-candidate"),
                "projectId": self.project_id,
                "manuscriptVersionId": self.version_id,
                "hierarchyUnitId": self.unit["unitId"],
                "reviewStatus": "validated-candidate-not-canon",
                "truthStatus": "supported",
                "sealStatus": "sealed",
                "sealedBy": "system:test",
                "sealedAt": self.now,
            })
        return seal_source_record({
            "schemaVersion": SOURCE_SCHEMA_VERSION,
            "sourceBindingId": binding_id,
            "sourceType": "semantic-assertion",
            "recordId": "sem-causal",
            "revisionId": "semrev-causal",
            "recordDigest": self.semantic_payload_digest,
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "hierarchyUnitId": self.unit["unitId"],
            "reviewStatus": "validated-assertion-not-canon",
            "truthStatus": "supported",
            "sealStatus": "sealed",
            "sealedBy": "system:test",
            "sealedAt": self.now,
        })

    def anchor(self, suffix: str, role: str = "context") -> dict:
        return seal_evidence_anchor_reference({
            "schemaVersion": ANCHOR_REF_SCHEMA_VERSION,
            "anchorId": f"causal-anchor-{suffix}",
            "anchorDigest": digest_text(f"causal-anchor-material-{suffix}"),
            "anchorOrigin": "explicit-sealed-anchor-reference",
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "manuscriptDigest": self.manuscript_digest,
            "hierarchyManifestId": self.hierarchy["manifestId"],
            "hierarchyProjectionDigest": self.hierarchy["projectionDigest"],
            "hierarchyUnitId": self.unit["unitId"],
            "unitDigest": self.unit["contentDigest"],
            "truthStatus": "source-text",
            "role": role,
            "sealStatus": "sealed",
            "sealedBy": "system:test",
            "sealedAt": self.now,
        })

    def selection(self, story_ids: list[str]) -> dict:
        return seal_selection_sync({
            "schemaVersion": SELECTION_SCHEMA_VERSION,
            "projectId": self.project_id,
            "manuscriptVersionId": self.version_id,
            "hierarchyManifestId": self.hierarchy["manifestId"],
            "hierarchyProjectionDigest": self.hierarchy["projectionDigest"],
            "hierarchyUnitIds": [self.unit["unitId"]],
            "storyObjectIds": story_ids,
        })

    def node(self, index: int, node_type: str, source_id: str = "source-causal") -> dict:
        return seal_causality_node({
            "schemaVersion": NODE_SCHEMA_VERSION,
            "nodeId": f"causal-node-{index:02d}",
            "stableKey": f"causal/node-{index:02d}",
            "nodeType": node_type,
            "sourceBindingIds": [source_id],
            "evidenceAnchors": [self.anchor(f"node-{index:02d}")],
            "selectionSync": self.selection([self.story_ids[index]]),
            "truthStatus": "source-supported",
        })

    def edge(
        self,
        index: int,
        source_index: int,
        target_index: int,
        relation_type: str,
        *,
        strength: str = "strong",
        support_status: str = "supported",
        truth_status: str = "source-supported",
        role: str = "support",
        source_id: str = "source-causal",
    ) -> dict:
        return seal_causality_edge({
            "schemaVersion": EDGE_SCHEMA_VERSION,
            "edgeId": f"causal-edge-{index:02d}",
            "stableKey": f"causal/edge-{index:02d}",
            "sourceNodeId": f"causal-node-{source_index:02d}",
            "targetNodeId": f"causal-node-{target_index:02d}",
            "relationType": relation_type,
            "strength": strength,
            "supportStatus": support_status,
            "sourceBindingIds": [source_id],
            "evidenceAnchors": [self.anchor(f"edge-{index:02d}", role)],
            "selectionSync": self.selection(
                [self.story_ids[source_index], self.story_ids[target_index]]
            ),
            "truthStatus": truth_status,
        })

    def full_graph(self) -> tuple[list[dict], list[dict]]:
        nodes = [self.node(index, node_type) for index, node_type in enumerate(NODE_TYPES)]
        edges = [
            self.edge(0, 0, 1, "causes"),
            self.edge(1, 1, 2, "decides", strength="qualified"),
            self.edge(
                2, 2, 3, "constrains", strength="weak", support_status="unsupported",
                truth_status="unsupported-causal-hypothesis", role="context",
            ),
            self.edge(3, 3, 0, "produces-consequence"),
            self.edge(4, 4, 6, "enables"),
            self.edge(5, 5, 6, "prevents"),
            self.edge(
                6, 6, 7, "and-then", strength="weak", support_status="adjacency-only",
                truth_status="explicit-adjacency-only", role="adjacency",
            ),
            self.edge(7, 5, 6, "causes"),
        ]
        return nodes, edges

    def request(
        self,
        *,
        suffix: str = "root",
        graph_id: str = "causal-graph-main",
        parent_id: str | None = None,
        parent_digest: str | None = None,
        source: dict | None = None,
        nodes: list[dict] | None = None,
        edges: list[dict] | None = None,
        idempotency_key: str | None = None,
        authority: dict | None = None,
    ) -> dict:
        default_nodes, default_edges = self.full_graph()
        return build_append_request(
            request_id=f"causal-request-{suffix}",
            idempotency_key=idempotency_key or f"causal-idempotency-{suffix}",
            graph_id=graph_id,
            revision_id=f"causal-revision-{suffix}",
            project_id=self.project_id,
            manuscript_version_id=self.version_id,
            manuscript_digest=self.manuscript_digest,
            hierarchy_manifest_id=self.hierarchy["manifestId"],
            hierarchy_projection_digest=self.hierarchy["projectionDigest"],
            expected_parent_revision_id=parent_id,
            expected_parent_record_digest=parent_digest,
            source_records=[source or self.source()],
            nodes=default_nodes if nodes is None else nodes,
            edges=default_edges if edges is None else edges,
            authority=authority,
            actor_id="avatar:causal-analyst",
            created_at=self.now,
        )

    def test_typed_graph_preserves_cycles_contradictions_and_deterministic_propagation(self) -> None:
        request = self.request()
        result = self.store.append(request)
        graph = result["graph"]

        self.assertEqual(GRAPH_SCHEMA_VERSION, graph["schemaVersion"])
        self.assertEqual(set(NODE_TYPES), {item["nodeType"] for item in graph["nodes"]})
        self.assertEqual(set(EDGE_TYPES), {item["relationType"] for item in graph["edges"]})
        self.assertEqual(8, len(graph["edges"]))
        self.assertGreaterEqual(graph["diagnostics"]["cycleCount"], 1)
        self.assertGreaterEqual(graph["diagnostics"]["contradictionCount"], 1)
        self.assertGreater(graph["diagnostics"]["propagationPathCount"], 0)
        self.assertEqual(
            "causal-edge-02",
            graph["diagnostics"]["firstWeakOrUnsupportedLink"]["edgeId"],
        )
        self.assertEqual(
            "preserve-cycles-contradictions-and-gaps-no-silent-deletion",
            graph["diagnostics"]["diagnosticDisposition"],
        )
        self.assertEqual(16, len(graph["selectionIndex"]["items"]))
        self.assertEqual(AUTHORITY, graph["authority"])
        self.assertFalse(result["idempotentReplay"])

        retry = self.store.append(request)
        self.assertTrue(retry["idempotentReplay"])
        self.assertEqual(graph["recordDigest"], retry["graph"]["recordDigest"])
        self.assertEqual(graph, self.store.get(self.project_id, graph["graphId"]))

        replay = self.store.replay(self.project_id, graph["graphId"])
        self.assertEqual(REPLAY_SCHEMA_VERSION, replay["schemaVersion"])
        self.assertTrue(replay["deterministic"])
        self.assertTrue(replay["appendOnlyChainValid"])
        self.assertFalse(replay["canonMutationPerformed"])

        stored = self.db.one(
            "SELECT record_json FROM causality_graph_revisions WHERE revision_id=?",
            (graph["revisionId"],),
        )["record_json"]
        event = self.db.one("SELECT payload_json FROM events WHERE id=?", (result["eventId"],))["payload_json"]
        self.assertNotIn("Mara chooses", stored)
        self.assertNotIn("Mara chooses", event)
        self.assertNotIn("content", json.loads(event))

    def test_append_only_chain_stale_parent_idempotency_and_recovery(self) -> None:
        first = self.store.append(self.request())["graph"]
        second_request = self.request(
            suffix="second",
            parent_id=first["revisionId"],
            parent_digest=first["recordDigest"],
        )
        second = self.store.append(second_request)["graph"]
        self.assertEqual(2, second["sequence"])
        self.assertEqual(first["revisionId"], second["parentRevisionId"])

        with self.assertRaises(StaleCausalityGraphError):
            self.store.append(self.request(suffix="stale", parent_id=first["revisionId"], parent_digest=first["recordDigest"]))

        conflict = self.request(
            suffix="conflict",
            parent_id=second["revisionId"],
            parent_digest=second["recordDigest"],
            idempotency_key="causal-idempotency-second",
        )
        with self.assertRaises(CausalityGraphError) as raised:
            self.store.append(conflict)
        self.assertEqual("causality_graph_idempotency_conflict", raised.exception.code)

        replay = self.store.replay(self.project_id, first["graphId"])
        self.assertEqual(2, replay["revisionCount"])
        self.assertEqual(second["recordDigest"], replay["headRecordDigest"])
        recovery = self.store.recover(self.project_id, first["graphId"])
        self.assertEqual(RECOVERY_SCHEMA_VERSION, recovery["schemaVersion"])
        self.assertTrue(recovery["valid"])
        self.assertFalse(recovery["mutationPerformed"])

        with self.assertRaises(sqlite3.DatabaseError):
            self.db.connection.execute(
                "UPDATE causality_graph_revisions SET actor_id='tampered' WHERE revision_id=?",
                (first["revisionId"],),
            )
        self.db.connection.rollback()

    def test_no_lexical_or_sequence_inference_creates_edges(self) -> None:
        nodes = [self.node(0, "event"), self.node(1, "event")]
        graph = self.store.append(self.request(suffix="no-edges", nodes=nodes, edges=[]))["graph"]
        self.assertEqual([], graph["edges"])
        self.assertEqual(0, graph["diagnostics"]["propagationPathCount"])
        self.assertEqual(0, graph["diagnostics"]["cycleCount"])
        self.assertIsNone(graph["diagnostics"]["firstWeakOrUnsupportedLink"])

    def test_unsealed_cross_bound_duplicate_drift_raw_prose_and_canon_attempts_fail_closed(self) -> None:
        candidate = self.source(candidate=True, binding_id="source-missing-candidate")
        candidate_node = self.node(0, "cause", source_id="source-missing-candidate")
        with self.assertRaises(CausalityGraphError) as unsealed:
            self.store.append(self.request(suffix="candidate", source=candidate, nodes=[candidate_node], edges=[]))
        self.assertEqual("causality_graph_source_unsealed", unsealed.exception.code)

        duplicate_nodes = [self.node(0, "cause"), self.node(0, "decision")]
        with self.assertRaises(CausalityGraphError) as duplicate:
            self.request(suffix="duplicates", nodes=duplicate_nodes, edges=[])
        self.assertEqual("causality_graph_duplicate_id", duplicate.exception.code)

        drifted = copy.deepcopy(self.request(suffix="drift"))
        drifted["nodes"][0]["stableKey"] = "causal/drifted"
        with self.assertRaises(CausalityGraphError) as drift:
            validate_append_request(drifted)
        self.assertEqual("causality_graph_digest_drift", drift.exception.code)

        prose = copy.deepcopy(self.request(suffix="prose"))
        prose["nodes"][0]["description"] = "Raw narrative prose must not enter the graph."
        with self.assertRaises(CausalityGraphError) as raw:
            validate_append_request(prose)
        self.assertEqual("causality_graph_raw_prose_forbidden", raw.exception.code)

        promotion = copy.deepcopy(AUTHORITY)
        promotion["promotionAllowed"] = True
        with self.assertRaises(CausalityGraphError) as canon:
            self.request(suffix="canon", authority=promotion)
        self.assertEqual("causality_graph_canon_promotion_forbidden", canon.exception.code)

        unsealed_source = copy.deepcopy(self.source())
        del unsealed_source["bindingDigest"]
        unsealed_source["sealStatus"] = "unsealed"
        with self.assertRaises(CausalityGraphError) as source_status:
            seal_source_record(unsealed_source)
        self.assertEqual("causality_graph_source_unsealed", source_status.exception.code)

    def test_selection_cross_project_and_adjacency_misrepresentation_fail_closed(self) -> None:
        other = self.studio.create_project("Other Causality")
        other_ingest = self.studio.ingest_text(other["id"], "# Other\n\nOther text.\n", "other.md")
        other_hierarchy = HierarchyStore(self.db).inspect(other["id"], other_ingest["manuscriptVersionId"])
        other_unit = next(item for item in other_hierarchy["units"] if item["type"] == "scene")
        self.db.connection.execute(
            """INSERT INTO story_objects(
               id,project_id,object_type,stable_key,created_at,updated_at)
               VALUES(?,?,?,?,?,?)""",
            ("story-other-causal", other["id"], "scene", "other-causal", self.now, self.now),
        )
        self.db.connection.commit()
        foreign_selection = seal_selection_sync({
            "schemaVersion": SELECTION_SCHEMA_VERSION,
            "projectId": other["id"],
            "manuscriptVersionId": other_ingest["manuscriptVersionId"],
            "hierarchyManifestId": other_hierarchy["manifestId"],
            "hierarchyProjectionDigest": other_hierarchy["projectionDigest"],
            "hierarchyUnitIds": [other_unit["unitId"]],
            "storyObjectIds": ["story-other-causal"],
        })
        foreign_node = seal_causality_node({
            "schemaVersion": NODE_SCHEMA_VERSION,
            "nodeId": "causal-node-foreign",
            "stableKey": "causal/node-foreign",
            "nodeType": "cause",
            "sourceBindingIds": ["source-causal"],
            "evidenceAnchors": [self.anchor("foreign-node")],
            "selectionSync": foreign_selection,
            "truthStatus": "source-supported",
        })
        with self.assertRaises(CausalityGraphError) as cross:
            self.store.append(self.request(suffix="foreign", nodes=[foreign_node], edges=[]))
        self.assertEqual("causality_graph_cross_project_reference", cross.exception.code)

        bad_edge = {
            "schemaVersion": EDGE_SCHEMA_VERSION,
            "edgeId": "causal-edge-bad-adjacency",
            "stableKey": "causal/bad-adjacency",
            "sourceNodeId": "causal-node-00",
            "targetNodeId": "causal-node-01",
            "relationType": "and-then",
            "strength": "strong",
            "supportStatus": "adjacency-only",
            "sourceBindingIds": ["source-causal"],
            "evidenceAnchors": [self.anchor("bad-adjacency", "adjacency")],
            "selectionSync": self.selection([self.story_ids[0], self.story_ids[1]]),
            "truthStatus": "explicit-adjacency-only",
        }
        with self.assertRaises(CausalityGraphError) as adjacency:
            seal_causality_edge(bad_edge)
        self.assertEqual("causality_graph_adjacency_misrepresented", adjacency.exception.code)

    def test_tampered_revision_is_reported_by_read_only_recovery(self) -> None:
        graph = self.store.append(self.request())["graph"]
        self.db.connection.execute("DROP TRIGGER causality_graph_revisions_no_update")
        self.db.connection.execute(
            "UPDATE causality_graph_revisions SET record_json='{}' WHERE revision_id=?",
            (graph["revisionId"],),
        )
        self.db.connection.commit()
        recovery = self.store.recover(self.project_id, graph["graphId"])
        self.assertFalse(recovery["valid"])
        self.assertEqual("causality_graph_store_tampered", recovery["failureCode"])
        self.assertFalse(recovery["mutationPerformed"])

    def test_portable_schemas_are_closed_and_pin_types_authority_and_weak_adjacency(self) -> None:
        names = (
            "causality-graph-append-request.schema.json",
            "causality-graph.schema.json",
            "causality-graph-replay.schema.json",
            "causality-graph-recovery.schema.json",
        )
        schemas = {
            name: json.loads((SCHEMA_DIR / name).read_text(encoding="utf-8"))
            for name in names
        }

        def assert_closed(value: object, path: str) -> None:
            if isinstance(value, dict):
                if value.get("type") == "object":
                    self.assertIs(
                        False,
                        value.get("additionalProperties"),
                        f"open object schema at {path}",
                    )
                for key, child in value.items():
                    assert_closed(child, f"{path}.{key}")
            elif isinstance(value, list):
                for index, child in enumerate(value):
                    assert_closed(child, f"{path}[{index}]")

        for name, schema in schemas.items():
            assert_closed(schema, name)

        append = schemas["causality-graph-append-request.schema.json"]
        self.assertEqual(set(NODE_TYPES), set(append["$defs"]["node"]["properties"]["nodeType"]["enum"]))
        self.assertEqual(set(EDGE_TYPES), set(append["$defs"]["edge"]["properties"]["relationType"]["enum"]))
        authority = append["$defs"]["authority"]["properties"]
        self.assertFalse(authority["promotionAllowed"]["const"])
        self.assertFalse(authority["canonMutationPerformed"]["const"])
        adjacency_rule = append["$defs"]["edge"]["allOf"][0]
        self.assertEqual("and-then", adjacency_rule["if"]["properties"]["relationType"]["const"])
        self.assertEqual("weak", adjacency_rule["then"]["properties"]["strength"]["const"])
        self.assertEqual(
            "adjacency-only",
            adjacency_rule["then"]["properties"]["supportStatus"]["const"],
        )


if __name__ == "__main__":
    unittest.main()
