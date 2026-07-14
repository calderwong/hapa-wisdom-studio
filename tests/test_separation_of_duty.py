import copy
import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.analysis import DETERMINISTIC_ACTOR_ID, WisdomEngine
from hapa_wisdom_studio.card_protocol import CARD_EXECUTOR_ID
from hapa_wisdom_studio.cards import CardCatalog, digest_text
from hapa_wisdom_studio.db import Database, json_dump, json_load
from hapa_wisdom_studio.providers import ProviderRegistry
from hapa_wisdom_studio.separation_of_duty import (
    DUTY_ROLES,
    SeparationOfDutyError,
    validate_duty_certification,
    validate_separation_of_duty_chain,
)
from hapa_wisdom_studio.story import StoryStudio


ROOT = Path(__file__).resolve().parent.parent
CATALOG = Path("/Users/calderwong/Desktop/boba-tea-strum-set/hapa_card_catalog.csv")


def digest(value):
    return digest_text(json_dump(value))


def reseal_assignment(assignment):
    assignment["recordDigest"] = digest({key: value for key, value in assignment.items() if key != "recordDigest"})


def reseal_role(role):
    for assignment in role["assignments"]:
        reseal_assignment(assignment)
    role["recordDigest"] = digest({key: value for key, value in role.items() if key != "recordDigest"})


def reseal_chain(chain):
    for role in chain["roles"]:
        reseal_role(role)
    for disclosure in chain["compactDisclosures"]:
        disclosure["recordDigest"] = digest({
            key: value for key, value in disclosure.items() if key != "recordDigest"
        })
    for certification in chain["certifications"]:
        certification["recordDigest"] = digest({
            key: value for key, value in certification.items() if key != "recordDigest"
        })
    chain["recordDigest"] = digest({key: value for key, value in chain.items() if key != "recordDigest"})
    return chain


class SeparationOfDutyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        root = Path(self.temp.name)
        self.db_path = root / "separation.sqlite3"
        self.db = Database(self.db_path)
        CardCatalog(self.db).import_csv(CATALOG, "test")
        self.story = StoryStudio(self.db)
        self.project = self.story.create_project("Four Duties Harbor")
        self.story.ingest_text(
            self.project["id"],
            "# Chapter One\n\nMara promised to wait. The gate opened without cause. Ivo kept a spare voice.\n",
            "harbor.md",
        )

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def request(self, **overrides):
        request = {
            "projectId": self.project["id"],
            "mode": "evaluate",
            "executionPath": "deterministic",
            "cardIds": ["NAR-009", "REV-023", "NAR-007"],
            "intentStatement": "Clarify causal movement without losing the spare voice.",
            "protectedInvariants": ["spare voice"],
        }
        request.update(overrides)
        return request

    def test_deterministic_run_discloses_compact_diagnose_architect_actor(self):
        result = WisdomEngine(self.db).run(self.request(), actor_id="human:test")
        chain = result["separationOfDuty"]

        self.assertEqual(list(DUTY_ROLES), [role["assignedRole"] for role in chain["roles"]])
        self.assertEqual("compact-disclosed", chain["executionMode"])
        self.assertEqual(1, len(chain["compactDisclosures"]))
        disclosure = chain["compactDisclosures"][0]
        self.assertEqual(["diagnose", "architect"], disclosure["assignedRoles"])
        self.assertIn("may not implement", disclosure["limitations"])
        diagnose, architect, implement, evaluate = chain["roles"]
        self.assertEqual("executed", diagnose["state"])
        self.assertEqual("executed", architect["state"])
        self.assertEqual("planned-not-invoked", implement["state"])
        self.assertEqual("planned-not-invoked", evaluate["state"])
        self.assertEqual(
            DETERMINISTIC_ACTOR_ID,
            diagnose["assignments"][0]["actorIdentity"]["identityId"],
        )
        self.assertEqual(
            DETERMINISTIC_ACTOR_ID,
            architect["assignments"][0]["actorIdentity"]["identityId"],
        )
        self.assertNotEqual(
            diagnose["assignments"][0]["executionIdentity"]["executionId"],
            architect["assignments"][0]["executionIdentity"]["executionId"],
        )
        for role in chain["roles"]:
            for assignment in role["assignments"]:
                self.assertEqual(role["assignedRole"], assignment["assignedRole"])
        self.assertIsNone(implement["assignments"][0]["actorIdentity"]["identityId"])
        self.assertEqual("role-template", implement["assignments"][0]["actorIdentity"]["identityType"])
        self.assertIsNone(evaluate["assignments"][0]["executionIdentity"]["executionId"])
        self.assertFalse(chain["certificationPolicy"]["selfCertificationAllowed"])
        self.assertEqual([], chain["certifications"])
        self.assertEqual("human-creative-director-only", chain["acceptance"]["authority"])
        self.assertFalse(chain["acceptance"]["acceptedHeadMutationPerformed"])
        self.assertEqual(chain, validate_separation_of_duty_chain(chain))

        stored = WisdomEngine(self.db).get_run(result["runId"])
        self.assertEqual(chain, stored["output"]["separationOfDuty"])
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='analysis-run.completed' AND aggregate_id=?",
            (result["runId"],),
        )
        payload = json_load(event["payload_json"], {})
        self.assertEqual(chain["chainId"], payload["dutyChainId"])
        self.assertEqual(chain["recordDigest"], payload["dutyChainDigest"])

    def test_combined_actor_without_exact_disclosure_fails_closed(self):
        chain = WisdomEngine(self.db).run(self.request(), actor_id="human:test")["separationOfDuty"]
        changed = copy.deepcopy(chain)
        changed["compactDisclosures"] = []
        changed["executionMode"] = "separated"
        for role in changed["roles"][:2]:
            for assignment in role["assignments"]:
                assignment["combinedRoleDisclosureId"] = None
        reseal_chain(changed)
        with self.assertRaises(SeparationOfDutyError) as caught:
            validate_separation_of_duty_chain(changed)
        self.assertEqual("duty_compact_disclosure_required", caught.exception.code)

        mismatched = copy.deepcopy(chain)
        mismatched["compactDisclosures"][0]["executionIdentityIds"].pop()
        reseal_chain(mismatched)
        with self.assertRaises(SeparationOfDutyError):
            validate_separation_of_duty_chain(mismatched)

    def test_no_role_or_compact_actor_can_certify_its_own_output(self):
        same_role = {
            "schemaVersion": "hapa.writer-duty-certification.v1",
            "certificationId": "cert-self-role",
            "subjectRole": "diagnose",
            "subjectOutputDigest": "1" * 64,
            "certifierRole": "diagnose",
            "certifierActorIdentityId": DETERMINISTIC_ACTOR_ID,
            "certifierExecutionId": "run-self",
            "verdict": "pass",
            "sealedAt": "2026-07-13T12:00:00Z",
        }
        same_role["recordDigest"] = digest(same_role)
        with self.assertRaises(SeparationOfDutyError) as caught:
            validate_duty_certification(same_role)
        self.assertEqual("duty_self_certification_forbidden", caught.exception.code)

        chain = WisdomEngine(self.db).run(self.request(), actor_id="human:test")["separationOfDuty"]
        diagnose = chain["roles"][0]
        architect = chain["roles"][1]
        certification = {
            "schemaVersion": "hapa.writer-duty-certification.v1",
            "certificationId": "cert-compact-actor",
            "subjectRole": "diagnose",
            "subjectOutputDigest": diagnose["outputArtifacts"][0]["recordDigest"],
            "certifierRole": "architect",
            "certifierActorIdentityId": architect["assignments"][0]["actorIdentity"]["identityId"],
            "certifierExecutionId": architect["assignments"][0]["executionIdentity"]["executionId"],
            "verdict": "pass",
            "sealedAt": "2026-07-13T12:00:00Z",
        }
        certification["recordDigest"] = digest(certification)
        changed = copy.deepcopy(chain)
        changed["certifications"] = [certification]
        reseal_chain(changed)
        with self.assertRaises(SeparationOfDutyError) as caught:
            validate_separation_of_duty_chain(changed)
        self.assertEqual("duty_self_certification_forbidden", caught.exception.code)

    def test_macro_plan_acceptance_rejects_agent_and_stays_human_non_mutating(self):
        engine = WisdomEngine(self.db)
        result = engine.run(self.request(changeBudget="macro"), actor_id="human:test")
        chain = result["separationOfDuty"]
        self.assertTrue(chain["acceptance"]["macroChange"])
        self.assertEqual("human", chain["acceptance"]["requiredActorType"])
        head_before = self.story.manuscript(self.project["id"])["version"]["id"]
        versions_before = self.db.one("SELECT COUNT(*) AS count FROM manuscript_versions")["count"]

        with self.assertRaises(SeparationOfDutyError) as caught:
            engine.decide_proposal(
                result["proposalId"],
                "accept",
                "Agent attempts to certify and accept its own macro work.",
                actor_id="agent:architect",
            )
        self.assertEqual("duty_human_acceptance_required", caught.exception.code)
        self.assertEqual("proposed", self.db.one("SELECT status FROM proposals WHERE id=?", (result["proposalId"],))["status"])

        decision = engine.decide_proposal(
            result["proposalId"],
            "accept",
            "Human accepts the editorial plan only.",
            actor_id="human:creative-director",
        )
        self.assertEqual("accepted", decision["status"])
        self.assertEqual(versions_before, self.db.one("SELECT COUNT(*) AS count FROM manuscript_versions")["count"])
        self.assertEqual(head_before, self.story.manuscript(self.project["id"])["version"]["id"])
        event = self.db.one(
            "SELECT payload_json FROM events WHERE event_type='revision-proposal.accepted' AND aggregate_id=?",
            (result["proposalId"],),
        )
        authority = json_load(event["payload_json"], {})["dutyAuthority"]
        self.assertTrue(authority["humanAuthorityVerified"])
        self.assertFalse(authority["acceptedHeadMutationAuthorized"])
        self.assertEqual(chain["recordDigest"], authority["chainDigest"])

    def test_provider_council_is_diagnosis_and_not_avatar_or_architect_identity(self):
        registry = ProviderRegistry(
            config_path=Path(self.temp.name) / "providers.json",
            env={"HAPA_WISDOM_STUDIO_ENABLE_FAKE_PROVIDER": "1"},
            enable_fake=True,
        )
        registry.config["selection"] = {"providerId": "fake-test", "modelId": "fake-structured-v1"}
        registry.probe("fake-test", depth="canary", model_id="fake-structured-v1")
        result = WisdomEngine(self.db, registry, allow_test_provider=True).run(
            self.request(executionPath="verified-provider"),
            actor_id="human:test",
        )
        chain = result["separationOfDuty"]
        self.assertEqual("separated", chain["executionMode"])
        self.assertEqual([], chain["compactDisclosures"])
        diagnose, architect = chain["roles"][:2]
        self.assertEqual(3, len(diagnose["assignments"]))
        self.assertEqual(
            result["advocateCouncil"]["recordDigest"],
            diagnose["outputArtifacts"][0]["recordDigest"],
        )
        self.assertEqual({CARD_EXECUTOR_ID}, {
            assignment["actorIdentity"]["identityId"] for assignment in diagnose["assignments"]
        })
        self.assertEqual({"provider-model"}, {
            assignment["actorIdentity"]["participantType"] for assignment in diagnose["assignments"]
        })
        self.assertEqual({"not-invoked"}, {
            assignment["actorIdentity"]["avatarParticipation"] for assignment in diagnose["assignments"]
        })
        self.assertEqual(3, len({
            assignment["executionIdentity"]["executionId"] for assignment in diagnose["assignments"]
        }))
        self.assertEqual("diagnose", diagnose["assignments"][0]["assignedRole"])
        self.assertEqual(DETERMINISTIC_ACTOR_ID, architect["assignments"][0]["actorIdentity"]["identityId"])
        self.assertNotEqual(
            diagnose["assignments"][0]["actorIdentity"]["identityId"],
            architect["assignments"][0]["actorIdentity"]["identityId"],
        )
        self.assertEqual(chain, validate_separation_of_duty_chain(chain))

    def test_tamper_and_false_identity_conflation_fail_even_after_reseal(self):
        chain = WisdomEngine(self.db).run(self.request(), actor_id="human:test")["separationOfDuty"]
        mutations = {
            "role-as-actor": lambda item: item["roles"][0]["assignments"][0]["actorIdentity"].update({
                "identityId": "diagnose"
            }),
            "actor-as-execution": lambda item: item["roles"][0]["assignments"][0]["executionIdentity"].update({
                "executionId": DETERMINISTIC_ACTOR_ID
            }),
            "other-role-as-execution": lambda item: item["roles"][0]["assignments"][0]["executionIdentity"].update({
                "executionId": "architect"
            }),
            "role-order": lambda item: item["roles"].reverse(),
            "self-cert-policy": lambda item: item["certificationPolicy"].update({"selfCertificationAllowed": True}),
            "false-acceptance": lambda item: item["acceptance"].update({
                "state": "accepted", "acceptedHeadMutationPerformed": True
            }),
            "false-avatar": lambda item: item["roles"][0]["assignments"][0]["actorIdentity"].update({
                "participantType": "avatar", "avatarParticipation": "verified-executed"
            }),
        }
        for name, mutate in mutations.items():
            with self.subTest(name=name):
                changed = copy.deepcopy(chain)
                mutate(changed)
                reseal_chain(changed)
                with self.assertRaises(SeparationOfDutyError):
                    validate_separation_of_duty_chain(changed)

    def test_published_schemas_are_closed_and_manifest_ready(self):
        chain_schema = json.loads((ROOT / "schemas" / "writer-duty-chain.schema.json").read_text())
        certification_schema = json.loads((ROOT / "schemas" / "writer-duty-certification.schema.json").read_text())
        self.assertFalse(chain_schema["additionalProperties"])
        for name in ("actorIdentity", "executionIdentity", "assignment", "role", "compactDisclosure", "acceptance"):
            self.assertFalse(chain_schema["$defs"][name]["additionalProperties"])
        self.assertEqual(4, chain_schema["properties"]["roles"]["minItems"])
        self.assertFalse(certification_schema["additionalProperties"])
        self.assertIn("not", certification_schema)


if __name__ == "__main__":
    unittest.main()
