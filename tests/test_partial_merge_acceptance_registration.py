from __future__ import annotations

import json
import unittest
from pathlib import Path

from hapa_wisdom_studio.cli import parser
from hapa_wisdom_studio.server import CAPABILITIES
from tests import test_partial_merge_acceptance as acceptance_fixture
from tests.test_revision_acceptance_gate import assert_schema_instance


ROOT = Path(__file__).resolve().parents[1]
SCHEMAS = (
    "partial-merge-acceptance-request.schema.json",
    "partial-merge-materialization.schema.json",
    "partial-merge-acceptance.schema.json",
    "partial-merge-acceptance-aggregate.schema.json",
    "partial-merge-acceptance-replay.schema.json",
    "partial-merge-acceptance-recovery.schema.json",
    "partial-merge-derived-sentinel-command.schema.json",
    "partial-merge-derived-sentinel-revision.schema.json",
    "partial-merge-derived-sentinel-template.schema.json",
    "partial-merge-derived-sentinel-replay.schema.json",
    "partial-merge-acceptance-v2.schema.json",
    "partial-merge-acceptance-aggregate-v2.schema.json",
    "partial-merge-acceptance-replay-v2.schema.json",
    "partial-merge-acceptance-recovery-v2.schema.json",
    "partial-merge-acceptance-orphan-disposition-request.schema.json",
    "partial-merge-acceptance-orphan-disposition.schema.json",
    "partial-merge-acceptance-orphan-scan.schema.json",
)


class PartialMergeAcceptanceRegistrationTests(unittest.TestCase):
    def test_portable_contracts_are_draft_2020_12_and_recursively_closed(self) -> None:
        for name in SCHEMAS:
            path = ROOT / "schemas" / name
            document = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(
                "https://json-schema.org/draft/2020-12/schema", document["$schema"]
            )
            self.assertIn("$id", document)
            stack = [(document, "$")]
            while stack:
                value, pointer = stack.pop()
                if isinstance(value, dict):
                    if value.get("type") == "object":
                        self.assertIs(
                            value.get("additionalProperties"),
                            False,
                            f"open object at {name}:{pointer}",
                        )
                    reference = value.get("$ref")
                    if isinstance(reference, str) and not reference.startswith(
                        ("#", "http://", "https://")
                    ):
                        self.assertTrue(
                            (path.parent / reference.split("#", 1)[0]).is_file(),
                            f"missing portable reference {reference} from {name}",
                        )
                    stack.extend(
                        (child, f"{pointer}/{key}") for key, child in value.items()
                    )
                elif isinstance(value, list):
                    stack.extend(
                        (child, f"{pointer}/{index}")
                        for index, child in enumerate(value)
                    )

    def test_runtime_request_aggregate_replay_and_recovery_match_contracts(self) -> None:
        fixture = acceptance_fixture.PartialMergeAcceptanceTests(methodName="runTest")
        fixture.setUp()
        try:
            request = fixture.request()
            aggregate = fixture.store.accept(
                fixture.project_id,
                fixture.partial["partialMergeId"],
                request,
                actor_id="human:creative-director",
            )
            template = fixture.store.derived_sentinel_template(
                fixture.project_id, aggregate["acceptanceId"]
            )
            command = fixture.derived_sentinel_command("schema")
            appended = fixture.store.append_derived_sentinel(
                fixture.project_id,
                aggregate["acceptanceId"],
                command,
                actor_id="agent:derived-continuity-reviewer",
            )
            derived_replay = fixture.store.replay_derived_sentinel(
                fixture.project_id, aggregate["acceptanceId"]
            )
            aggregate = fixture.store.accept(
                fixture.project_id,
                fixture.partial["partialMergeId"],
                request,
                actor_id="human:creative-director",
            )
            instances = {
                "partial-merge-acceptance-request.schema.json": request,
                "partial-merge-materialization.schema.json": aggregate["materialization"],
                "partial-merge-derived-sentinel-command.schema.json": command,
                "partial-merge-derived-sentinel-revision.schema.json": appended["revision"],
                "partial-merge-derived-sentinel-template.schema.json": template,
                "partial-merge-derived-sentinel-replay.schema.json": derived_replay,
                "partial-merge-acceptance-v2.schema.json": aggregate["acceptance"],
                "partial-merge-acceptance-aggregate-v2.schema.json": aggregate,
                "partial-merge-acceptance-replay-v2.schema.json": fixture.store.replay(
                    fixture.project_id, aggregate["acceptanceId"]
                ),
                "partial-merge-acceptance-recovery-v2.schema.json": fixture.store.recover(
                    fixture.project_id
                ),
                "partial-merge-acceptance-orphan-scan.schema.json": fixture.store.scan_orphans(
                    fixture.project_id
                ),
            }
            for name, instance in instances.items():
                with self.subTest(schema=name):
                    assert_schema_instance(
                        testcase=self,
                        schema_path=ROOT / "schemas" / name,
                        instance=instance,
                    )
            assert_schema_instance(
                testcase=self,
                schema_path=ROOT / "schemas" / "partial-merge-acceptance-aggregate-v2.schema.json",
                instance=fixture.store.get(fixture.project_id, aggregate["acceptanceId"]),
            )
        finally:
            fixture.tearDown()

    def test_manifest_capabilities_routes_cli_docs_and_package_inputs_are_registered(self) -> None:
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        routes = {
            "partialMergeAcceptances": "/partial-merges/{partialMergeId}/acceptances",
            "partialMergeAcceptance": "/partial-merge-acceptances/{acceptanceId}",
            "partialMergeAcceptanceReplay": "/partial-merge-acceptances/{acceptanceId}/replay",
            "partialMergeAcceptanceRecovery": "/partial-merge-acceptances/recovery",
            "partialMergeDerivedSentinelTemplate": "/partial-merge-acceptances/{acceptanceId}/derived-sentinel-template",
            "partialMergeDerivedSentinels": "/partial-merge-acceptances/{acceptanceId}/derived-sentinels",
            "partialMergeDerivedSentinelReplay": "/partial-merge-acceptances/{acceptanceId}/derived-sentinel-replay",
            "partialMergeAcceptanceOrphans": "/partial-merge-acceptances/orphans",
            "partialMergeAcceptanceOrphanDispositions": "/partial-merge-acceptances/orphans/dispositions",
        }
        for key, suffix in routes.items():
            self.assertTrue(manifest["interfaces"][key].endswith(suffix), key)
        plane = manifest["partialMergeAcceptancePlane"]
        self.assertEqual("hapa-partial-merge-acceptance/1.0.0", plane["storeVersion"])
        schema_keys = (
            "requestSchema", "materializationSchema", "acceptanceSchema",
            "aggregateSchema", "replaySchema", "recoverySchema",
            "derivedSentinelCommandSchema", "derivedSentinelRevisionSchema",
            "derivedSentinelTemplateSchema", "derivedSentinelReplaySchema",
            "acceptanceV2Schema", "aggregateV2Schema", "replayV2Schema",
            "recoveryV2Schema", "orphanDispositionRequestSchema",
            "orphanDispositionSchema", "orphanScanSchema",
        )
        self.assertEqual(set(SCHEMAS), {Path(plane[key]).name for key in schema_keys})
        for key in schema_keys:
            self.assertTrue((ROOT / plane[key]).is_file(), key)
        features = {
            "trusted-partial-derived-materialization",
            "explicit-partial-derived-accepted-head-decision",
            "partial-merge-acceptance-api-cli-parity",
            "post-materialization-derived-continuity-reassessment",
            "deterministic-inert-partial-materialization-orphan-disposition",
        }
        self.assertTrue(features.issubset(set(manifest["capabilities"])))
        self.assertTrue(features.issubset(set(CAPABILITIES["features"])))
        for phrase in (
            "latest exact passing derived Sentinel tail",
            "authenticated human actor, rationale",
            "accepted-head-recorded-awaiting-result",
            "Story state, canon, Card Experience",
            "exact post-materialization derived candidate",
            "preserve-inert",
        ):
            self.assertIn(phrase, json.dumps(plane))

        parsed = parser().parse_args(
            ["partial-merge", "acceptance-replay", "project-one", "acceptance-one"]
        )
        self.assertEqual("partial-merge", parsed.command)
        self.assertEqual("acceptance-replay", parsed.partial_merge_command)
        parsed = parser().parse_args(
            ["partial-merge", "acceptance-sentinel-template", "project-one", "acceptance-one"]
        )
        self.assertEqual("acceptance-sentinel-template", parsed.partial_merge_command)
        readme = (ROOT / "README.md").read_text(encoding="utf-8")
        api = (ROOT / "docs" / "API_CLI_UI.md").read_text(encoding="utf-8")
        focused = (ROOT / "docs" / "PARTIAL_MERGE.md").read_text(encoding="utf-8")
        self.assertIn("partial-merge acceptance-recover", readme)
        self.assertIn("/partial-merge-acceptances/{acceptanceId}/replay", readme)
        self.assertIn("accepted-head-recorded-awaiting-result", api)
        self.assertIn("Trusted materialization and acceptance adapter", focused)
        self.assertTrue((ROOT / "hapa_wisdom_studio" / "partial_merge_acceptance.py").is_file())


if __name__ == "__main__":
    unittest.main()
