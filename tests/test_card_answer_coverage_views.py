from __future__ import annotations

import copy
import io
import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path

from hapa_wisdom_studio import cli
from hapa_wisdom_studio.card_answers import (
    CARD_ANSWER_COVERAGE_QUERY_VERSION,
    CARD_ANSWER_COVERAGE_VERSION,
    CardAnswerError,
    validate_card_answer_coverage_projection,
)
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, json_dump
from hapa_wisdom_studio.server import WisdomHTTPServer
from hapa_wisdom_studio.story import StoryStudio
from tests import test_card_answers as card_answer_tests


ROOT = Path(__file__).resolve().parents[1]
CATALOG = card_answer_tests.CATALOG
SOURCE = card_answer_tests.SOURCE


class CurrentRevisionCoverageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = card_answer_tests.CardAnswerEngineTests(
            methodName="test_exactly_160_current_answers_cover_all_first_class_statuses"
        )
        self.fixture.setUp()

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def seal(self, prefix: str = "coverage-views", *, quarantine_first: bool = False) -> dict:
        plan = self.fixture.plan(prefix)
        invocations = self.fixture.invocations(plan)
        if quarantine_first:
            first = invocations[0]["providerResult"]["answers"][0]
            first["evidenceQuotes"] = [{
                "hierarchyUnitId": plan["requests"][0]["scope"]["units"][0]["unitId"],
                "quote": "REJECTED PROVIDER TEXT THAT IS NOT IN THE SOURCE",
            }]
            first["answer"] = "REJECTED PROVIDER ANSWER BODY"
            invocations[0]["providerResultDigest"] = digest_text(json_dump(invocations[0]["providerResult"]))
        return self.fixture.engine.seal_and_append(plan, invocations, allow_test=True)

    def test_empty_projection_has_one_not_yet_evaluated_row_per_exact_current_revision(self) -> None:
        coverage = self.fixture.engine.coverage(self.fixture.project["id"])
        self.assertEqual(CARD_ANSWER_COVERAGE_VERSION, coverage["schemaVersion"])
        self.assertEqual(160, len(coverage["currentCardRevisions"]))
        self.assertEqual(160, len({item["cardId"] for item in coverage["currentCardRevisions"]}))
        self.assertEqual(160, coverage["coverageStatusCounts"]["not-yet-evaluated"])
        self.assertEqual(0, coverage["currentAnswerCount"])
        self.assertEqual(160, coverage["notYetEvaluatedCount"])
        self.assertEqual(160, coverage["coverageDebtCount"])
        self.assertEqual(160, coverage["filteredCount"])
        self.assertEqual([], coverage["items"])
        self.assertEqual(160, len(coverage["coverageItems"]))
        self.assertTrue(all(item["evaluationState"] == "missing" for item in coverage["coverageItems"]))
        self.assertTrue(all(item["providerProvenance"] is None for item in coverage["coverageItems"]))
        self.assertFalse(coverage["complete"])
        self.assertEqual([], coverage["participants"])
        self.assertEqual("not-invoked", coverage["avatarParticipation"])
        self.assertFalse(coverage["acceptedHeadMutationPerformed"])
        self.assertEqual(coverage, validate_card_answer_coverage_projection(coverage))

    def test_unknown_debt_and_exploration_views_keep_urgent_defects_first(self) -> None:
        result = self.seal()
        self.assertTrue(result["coverage"]["complete"])
        unknown = self.fixture.engine.coverage(self.fixture.project["id"], view="unknown")
        debt = self.fixture.engine.coverage(self.fixture.project["id"], view="coverage-debt")
        alias = self.fixture.engine.coverage(self.fixture.project["id"], status="unknown")
        exploration = self.fixture.engine.coverage(self.fixture.project["id"], view="exploration-priority")
        self.assertEqual(157, unknown["filteredCount"])
        self.assertEqual(157, debt["filteredCount"])
        self.assertEqual(
            [item["cardId"] for item in unknown["coverageItems"]],
            [item["cardId"] for item in alias["coverageItems"]],
        )
        self.assertTrue(all(item["coverageStatus"] == "insufficient-evidence" for item in unknown["coverageItems"]))
        self.assertEqual(158, exploration["filteredCount"])
        self.assertEqual("conflicting", exploration["coverageItems"][0]["coverageStatus"])
        self.assertTrue(exploration["coverageItems"][0]["explorationPriority"]["urgentDefect"])
        self.assertTrue(exploration["priorityPolicy"]["urgentDefectsFirst"])
        self.assertFalse(exploration["priorityPolicy"]["explorationMayDisplaceUrgentDefects"])

    def test_stale_answers_are_identified_and_project_as_not_yet_evaluated(self) -> None:
        self.seal("stale-coverage")
        next_version = self.fixture.studio.ingest_text(
            self.fixture.project["id"],
            SOURCE + "\nThe accepted source now has another sentence.\n",
            "harbor-v2.md",
        )
        coverage = self.fixture.engine.coverage(self.fixture.project["id"])
        self.assertEqual(next_version["manuscriptVersionId"], coverage["manuscriptVersionId"])
        self.assertEqual(0, coverage["currentAnswerCount"])
        self.assertEqual(160, coverage["notYetEvaluatedCount"])
        self.assertEqual(160, len(coverage["stale"]))
        self.assertEqual([], coverage["missingCardIds"])
        self.assertTrue(all(item["evaluationState"] == "stale" for item in coverage["coverageItems"]))
        self.assertTrue(all(item["coverageStatus"] == "not-yet-evaluated" for item in coverage["coverageItems"]))
        self.assertTrue(all("manuscript-version" in item["staleAnswer"]["reasonCodes"] for item in coverage["coverageItems"]))
        self.assertFalse(coverage["complete"])

    def test_exact_facets_and_source_incomplete_bundle_filter_never_guess(self) -> None:
        all_cards = self.fixture.engine.coverage(self.fixture.project["id"])
        first = all_cards["coverageItems"][0]
        deck = self.fixture.engine.coverage(self.fixture.project["id"], deck=first["deck"])
        subdeck = self.fixture.engine.coverage(self.fixture.project["id"], subdeck=first["subdeck"])
        tag = self.fixture.engine.coverage(
            self.fixture.project["id"],
            tag_id=first["canonicalTagIds"][0],
        )
        self.assertTrue(all(item["deck"] == first["deck"] for item in deck["coverageItems"]))
        self.assertTrue(all(item["subdeck"] == first["subdeck"] for item in subdeck["coverageItems"]))
        self.assertTrue(all(first["canonicalTagIds"][0] in item["canonicalTagIds"] for item in tag["coverageItems"]))
        bundle = self.fixture.engine.coverage(
            self.fixture.project["id"],
            activation_bundle_id="scene-chapter-review",
        )
        self.assertEqual(0, bundle["filteredCount"])
        self.assertEqual("bundle_not_operational", bundle["activationBundleDiagnostic"]["code"])
        self.assertFalse(bundle["activationBundleDiagnostic"]["fallbackUsed"])
        self.assertEqual("forbidden", bundle["activationBundleDiagnostic"]["membershipInference"])
        with self.assertRaises(CardAnswerError) as caught:
            self.fixture.engine.coverage(self.fixture.project["id"], tag_id="wtag-not-real")
        self.assertEqual("card_answer_coverage_query_invalid", caught.exception.code)

    def test_quarantine_keeps_body_free_audit_and_provider_provenance(self) -> None:
        result = self.seal("coverage-quarantine", quarantine_first=True)
        coverage = result["coverage"]
        quarantined = next(item for item in coverage["coverageItems"] if item["quarantined"])
        self.assertEqual("insufficient-evidence", quarantined["coverageStatus"])
        self.assertEqual([], quarantined["evidence"])
        self.assertEqual("quarantined", quarantined["evidenceValidation"]["disposition"])
        self.assertEqual("fake-card-answer-provider", quarantined["providerProvenance"]["providerId"])
        serialized = json.dumps(coverage, sort_keys=True)
        self.assertNotIn("REJECTED PROVIDER TEXT", serialized)
        self.assertNotIn("REJECTED PROVIDER ANSWER BODY", serialized)
        self.assertNotIn('"providerResult"', serialized)
        exploration = self.fixture.engine.coverage(self.fixture.project["id"], view="exploration-priority")
        self.assertTrue(exploration["coverageItems"][0]["quarantined"])
        self.assertEqual("urgent-defect", exploration["coverageItems"][0]["explorationPriority"]["lane"])

    def test_closed_validator_rejects_count_and_provider_body_tampering(self) -> None:
        coverage = self.seal("coverage-validator")["coverage"]
        bad_count = copy.deepcopy(coverage)
        bad_count["coverageStatusCounts"]["supported"] += 1
        with self.assertRaises(CardAnswerError):
            validate_card_answer_coverage_projection(bad_count)
        raw_body = copy.deepcopy(coverage)
        raw_body["coverageItems"][0]["providerProvenance"]["providerResult"] = {"text": "forbidden"}
        with self.assertRaises(CardAnswerError):
            validate_card_answer_coverage_projection(raw_body)


class CoverageSurfaceParityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.db_path = Path(self.temp.name) / "coverage-surfaces.sqlite3"
        with Database(self.db_path) as db:
            CardCatalog(db).import_csv(CATALOG)
            studio = StoryStudio(db)
            project = studio.create_project("Coverage Surface")
            studio.ingest_text(project["id"], SOURCE, "surface.md")
            self.project_id = project["id"]
            first = CardCatalog(db).list(limit=1)[0]
            self.deck = first["deck"]
            self.tag_id = first["activation"]["tagRegistry"]["canonicalTagIds"][0]
        self.server = WisdomHTTPServer(("127.0.0.1", 0), db_path=self.db_path, token="coverage-token")
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)
        self.temp.cleanup()

    def api(self, query: str) -> dict:
        request = urllib.request.Request(
            f"{self.base}/v1/projects/{self.project_id}/card-answers?{query}",
            headers={"Authorization": "Bearer coverage-token"},
        )
        with urllib.request.urlopen(request, timeout=10) as response:
            return json.loads(response.read())

    def invoke_cli(self, *args: str) -> dict:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main(["--db", str(self.db_path), "card-answer-coverage", self.project_id, *args])
        self.assertEqual(0, code)
        return json.loads(output.getvalue())

    def test_api_and_cli_share_the_exact_faceted_debt_contract(self) -> None:
        query = urllib.parse.urlencode({
            "view": "coverage-debt",
            "deck": self.deck,
            "tagId": self.tag_id,
        })
        api = self.api(query)
        cli_result = self.invoke_cli(
            "--view", "coverage-debt",
            "--deck", self.deck,
            "--tag", self.tag_id,
        )
        self.assertEqual(api, cli_result)
        self.assertEqual(CARD_ANSWER_COVERAGE_QUERY_VERSION, api["filter"]["schemaVersion"])
        self.assertTrue(all(item["coverageStatus"] == "not-yet-evaluated" for item in api["coverageItems"]))
        self.assertFalse(api["acceptedHeadMutationPerformed"])
        self.assertEqual("not-invoked", api["avatarParticipation"])

    def test_api_rejects_open_or_repeated_query_fields(self) -> None:
        for query in ("view=all&extra=1", "view=all&view=unknown"):
            with self.assertRaises(urllib.error.HTTPError) as caught:
                self.api(query)
            self.assertEqual(409, caught.exception.code)
            payload = json.loads(caught.exception.read())
            self.assertEqual("card_answer_coverage_query_invalid", payload["code"])

    def test_cli_emits_the_same_structured_error_for_an_unknown_exact_facet(self) -> None:
        output = io.StringIO()
        with redirect_stdout(output):
            code = cli.main([
                "--db", str(self.db_path),
                "card-answer-coverage", self.project_id,
                "--tag", "wtag-not-real",
            ])
        self.assertEqual(2, code)
        payload = json.loads(output.getvalue())
        self.assertFalse(payload["ok"])
        self.assertEqual("card_answer_coverage_query_invalid", payload["code"])


class CoverageContractArtifactTests(unittest.TestCase):
    def test_schemas_manifest_and_ui_publish_the_v2_contract(self) -> None:
        coverage_schema = json.loads((ROOT / "schemas" / "card-answer-coverage.schema.json").read_text(encoding="utf-8"))
        query_schema = json.loads((ROOT / "schemas" / "card-answer-coverage-query.schema.json").read_text(encoding="utf-8"))
        manifest = json.loads((ROOT / "hapa-node.json").read_text(encoding="utf-8"))
        self.assertFalse(coverage_schema["additionalProperties"])
        self.assertFalse(query_schema["additionalProperties"])
        self.assertFalse(coverage_schema["$defs"]["coverageItem"]["additionalProperties"])
        self.assertFalse(coverage_schema["$defs"]["providerProvenance"]["additionalProperties"])
        self.assertEqual(CARD_ANSWER_COVERAGE_VERSION, coverage_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(CARD_ANSWER_COVERAGE_QUERY_VERSION, query_schema["properties"]["schemaVersion"]["const"])
        self.assertEqual("schemas/card-answer-coverage.schema.json", manifest["interfaces"]["cardAnswerCoverageSchema"])
        self.assertIn("urgent-defect-first-card-answer-priority", manifest["capabilities"])

        html = (ROOT / "web" / "index.html").read_text(encoding="utf-8")
        javascript = (ROOT / "web" / "app.js").read_text(encoding="utf-8")
        styles = (ROOT / "web" / "styles.css").read_text(encoding="utf-8")
        for identifier in (
            "card-answer-view", "card-answer-bundle", "card-answer-deck",
            "card-answer-subdeck", "card-answer-tag", "card-answer-clear",
            "card-answer-coverage-note",
        ):
            self.assertIn(f'id="{identifier}"', html)
        for fragment in (
            "coverage-debt", "exploration-priority", "activationBundleId",
            "coverageStatusCounts", "providerProvenance", "Rejected provider text",
            "urgent defects first", "accepted manuscript head unchanged", "Avatar not invoked",
        ):
            self.assertIn(fragment, html + javascript)
        self.assertIn(".card-answer-explorer-controls", styles)
        self.assertIn(".card-answer-quarantine", styles)
        self.assertIn(".card-answer-stale", styles)


if __name__ == "__main__":
    unittest.main()
