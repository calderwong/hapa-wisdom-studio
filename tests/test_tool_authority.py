from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from hapa_wisdom_studio.db import Database
from hapa_wisdom_studio.tool_authority import (
    AUDIT_RECORD_VERSION,
    IDENTITY_VERSION,
    POLICY_DIGEST,
    POLICY_VERSION,
    ToolAuthorityError,
    ToolAuthorityStore,
    authority_target,
    make_human_authorization,
    tool_authority_policy,
)


class ToolAuthorityTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = Database(Path(self.temp.name) / "studio.sqlite3")
        self.addCleanup(self.db.close)
        self.store = ToolAuthorityStore(self.db)

    @staticmethod
    def target(
        resource_id: str = "mode-one",
        *,
        operation: str = "evaluate",
        resource_type: str = "mode-run",
        project_id: str = "project-one",
        external: bool = False,
    ):
        return authority_target(
            project_id=project_id,
            resource_type=resource_type,
            resource_id=resource_id,
            operation=operation,
            request_binding={"resourceId": resource_id, "operation": operation},
            external_node_id="hermes-local" if external else None,
            external_origin_digest="a" * 64 if external else None,
        )

    def test_policy_is_closed_positive_only_and_digest_bound(self):
        policy = tool_authority_policy()
        self.assertEqual(POLICY_VERSION, policy["schemaVersion"])
        self.assertEqual(POLICY_DIGEST, policy["policyDigest"])
        self.assertEqual("deny", policy["defaultDecision"])
        self.assertEqual(
            ["read", "propose", "branch", "merge", "publish", "external-mutation"],
            policy["closedActions"],
        )
        unresolved = next(item for item in policy["rules"] if item["role"] == "unresolved")
        self.assertEqual([], unresolved["actions"])
        self.assertFalse(policy["authorityBoundary"]["auditStoresRequestBodies"])

    def test_published_schemas_are_closed_parseable_and_match_runtime_documents(self):
        root = Path(__file__).resolve().parents[1]
        names = [
            "tool-authority-policy",
            "tool-authority-target",
            "tool-authority-resolved-identity",
            "tool-authority-human-authorization",
            "tool-authority-audit-record",
            "tool-authority-audit-list",
            "tool-authority-audit-replay",
            "tool-authority-audit-recovery",
        ]
        schemas = {
            name: json.loads((root / "schemas" / f"{name}.schema.json").read_text())
            for name in names
        }
        for schema in schemas.values():
            self.assertEqual("object", schema["type"])
            self.assertFalse(schema["additionalProperties"])

        target = self.target("schema-runtime")
        authorization = make_human_authorization(
            authorization_id="schema-auth-runtime",
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=self.target(
                "schema-external",
                operation="start",
                resource_type="avatar-execution",
                external=True,
            ),
        )
        decision = self.store.authorize(
            actor_id="human:operator",
            action="propose",
            scope="mode-run",
            target=target,
            idempotency_key="schema-runtime-decision",
        )
        stored = self.store.get(decision["recordId"])
        documents = {
            "tool-authority-policy": tool_authority_policy(),
            "tool-authority-target": target,
            "tool-authority-resolved-identity": stored["resolvedIdentity"],
            "tool-authority-human-authorization": authorization,
            "tool-authority-audit-record": stored,
            "tool-authority-audit-list": self.store.list(project_id="project-one"),
            "tool-authority-audit-replay": self.store.replay(decision["recordId"]),
            "tool-authority-audit-recovery": self.store.recover(project_id="project-one"),
        }
        for name, document in documents.items():
            self.assertEqual(set(schemas[name]["required"]), set(document))

    def test_allow_and_deny_are_both_appended_with_exact_body_free_evidence(self):
        allowed = self.store.authorize(
            actor_id="human:author",
            role="human-operator",
            scope="mode-run",
            action="propose",
            target=self.target(),
            idempotency_key="authority-allow-one",
        )
        denied = self.store.decide(
            actor_id="agent:critic",
            role="critic",
            scope="accepted-head",
            action="merge",
            target=self.target(
                "decision-one",
                operation="accept",
                resource_type="accepted-head",
            ),
            idempotency_key="authority-deny-one",
        )
        self.assertEqual("allow", allowed["decision"])
        self.assertEqual("deny", denied["decision"])
        self.assertEqual(1, allowed["sequence"])
        self.assertEqual(2, denied["sequence"])
        self.assertEqual(allowed["recordDigest"], denied["previousRecordDigest"])
        self.assertFalse(allowed["bodyPersisted"])
        self.assertEqual(AUDIT_RECORD_VERSION, allowed["schemaVersion"])
        raw = self.db.one(
            "SELECT record_json,target_json FROM tool_authority_audit WHERE record_id=?",
            (allowed["recordId"],),
        )
        self.assertNotIn("manuscript prose", raw["record_json"])
        self.assertEqual(self.target(), json.loads(raw["target_json"]))

    def test_unknown_role_action_scope_and_incompatible_target_default_deny(self):
        cases = [
            ("unresolved", "propose", "mode-run", self.target(), "role-action-scope-not-granted"),
            ("human-operator", "execute-tools", "mode-run", self.target(), "unsupported-action"),
            ("human-operator", "propose", "everything", self.target(), "unsupported-scope"),
            (
                "human-operator",
                "merge",
                "accepted-head",
                self.target("head-one", operation="reject", resource_type="accepted-head"),
                "exact-target-incompatible",
            ),
        ]
        for index, (role, action, scope, target, reason) in enumerate(cases):
            result = self.store.decide(
                actor_id="human:author" if role != "unresolved" else "unknown-actor",
                role=role,
                action=action,
                scope=scope,
                target=target,
                idempotency_key=f"default-deny-{index}",
            )
            self.assertEqual("deny", result["decision"])
            self.assertEqual(reason, result["reasonCode"])

    def test_nonhuman_cannot_broaden_into_human_merge_role(self):
        result = self.store.decide(
            actor_id="agent:spoof",
            role="human-operator",
            action="merge",
            scope="accepted-head",
            target=self.target("head-spoof", operation="accept", resource_type="accepted-head"),
            idempotency_key="nonhuman-role-spoof",
        )
        self.assertEqual("deny", result["decision"])
        self.assertEqual("role-action-scope-not-granted", result["reasonCode"])
        self.assertEqual("unresolved", result["role"])

    def test_external_mutation_needs_exact_one_time_human_authorization(self):
        target = self.target(
            "invoke-one",
            operation="start",
            resource_type="avatar-execution",
            external=True,
        )
        without = self.store.decide(
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
            idempotency_key="external-without-auth",
        )
        self.assertEqual("deny", without["decision"])
        self.assertEqual("human-authorization-required", without["reasonCode"])

        authorization = make_human_authorization(
            authorization_id="human-auth-external-one",
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
        )
        allowed = self.store.authorize(
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
            human_authorization=authorization,
            idempotency_key="external-with-auth",
        )
        self.assertEqual("allow", allowed["decision"])
        self.assertEqual("human-auth-external-one", allowed["humanAuthorization"]["authorizationId"])
        self.assertFalse(allowed["externalMutationPerformed"])

        reused = self.store.decide(
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
            human_authorization=authorization,
            idempotency_key="external-reused-auth",
        )
        self.assertEqual("deny", reused["decision"])
        self.assertEqual("human-authorization-reused", reused["reasonCode"])

    def test_external_target_without_narrow_node_and_origin_is_denied_even_with_policy_role(self):
        target = self.target(
            "invoke-not-narrow",
            operation="start",
            resource_type="avatar-execution",
        )
        authorization = make_human_authorization(
            authorization_id="human-auth-not-narrow",
            actor_id="human:operator",
            role="human-operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
        )
        result = self.store.decide(
            actor_id="human:operator",
            action="external-mutation",
            scope="avatar-execution",
            target=target,
            human_authorization=authorization,
            idempotency_key="external-not-narrow",
        )
        self.assertEqual("deny", result["decision"])
        self.assertEqual("external-target-not-narrow", result["reasonCode"])

    def test_publish_is_separate_from_merge_and_needs_its_own_exact_human_authorization(self):
        target = self.target(
            "card-publication-one",
            operation="publish",
            resource_type="card-publication",
        )
        without = self.store.decide(
            actor_id="human:publisher",
            action="publish",
            scope="card-publication",
            target=target,
            idempotency_key="publish-without-human-auth",
        )
        self.assertEqual("human-authorization-required", without["reasonCode"])
        authorization = make_human_authorization(
            authorization_id="publish-human-auth-one",
            actor_id="human:publisher",
            role="human-operator",
            action="publish",
            scope="card-publication",
            target=target,
        )
        published = self.store.authorize(
            actor_id="human:publisher",
            action="publish",
            scope="card-publication",
            target=target,
            human_authorization=authorization,
            idempotency_key="publish-with-human-auth",
        )
        self.assertEqual("allow", published["decision"])
        self.assertEqual("publish", published["action"])
        self.assertNotEqual("merge", published["action"])

    def test_exact_retry_is_idempotent_and_key_reuse_with_different_target_appends_deny(self):
        kwargs = {
            "actor_id": "human:author",
            "scope": "mode-run",
            "action": "propose",
            "target": self.target("mode-idempotent"),
            "idempotency_key": "authority-idempotency-one",
        }
        first = self.store.authorize(**kwargs)
        replayed = self.store.authorize(**kwargs)
        self.assertFalse(first["idempotentReplay"])
        self.assertTrue(replayed["idempotentReplay"])
        self.assertEqual(first["recordId"], replayed["recordId"])
        conflict = self.store.decide(
            **{**kwargs, "target": self.target("mode-different")}
        )
        self.assertEqual("deny", conflict["decision"])
        self.assertEqual("authority-idempotency-conflict", conflict["reasonCode"])
        self.assertEqual(2, self.store.list()["count"])

    def test_resolved_registry_identity_is_bound_to_actor_role_and_record_digest(self):
        identity = {
            "schemaVersion": IDENTITY_VERSION,
            "actorId": "agent:card-advocate-one",
            "actorType": "registry-agent",
            "registryAgentId": "agent:card-advocate-one",
            "registryRecordDigest": "b" * 64,
            "role": "card-advocate",
            "resolutionState": "resolved",
        }
        allowed = self.store.authorize(
            actor_id="agent:card-advocate-one",
            role="card-advocate",
            resolved_identity=identity,
            action="propose",
            scope="mode-run",
            target=self.target("card-eval"),
            idempotency_key="resolved-card-advocate",
        )
        self.assertEqual("b" * 64, allowed["resolvedIdentity"]["registryRecordDigest"])
        with self.assertRaises(ToolAuthorityError) as raised:
            self.store.decide(
                actor_id="agent:different",
                role="card-advocate",
                resolved_identity=identity,
                action="propose",
                scope="mode-run",
                target=self.target("card-eval-two"),
                idempotency_key="resolved-card-mismatch",
            )
        self.assertEqual("tool_authority_identity_mismatch", raised.exception.code)

        mismatched_registry_id = {
            **identity,
            "actorId": "agent:registry-spoof",
            "registryAgentId": "agent:different-registry-record",
        }
        denied = self.store.decide(
            actor_id="agent:registry-spoof",
            role="card-advocate",
            resolved_identity=mismatched_registry_id,
            action="propose",
            scope="mode-run",
            target=self.target("card-eval-registry-spoof"),
            idempotency_key="resolved-registry-id-mismatch",
        )
        self.assertEqual("deny", denied["decision"])
        self.assertEqual(
            "resolved-registry-identity-incomplete", denied["reasonCode"]
        )

    def test_replay_recovery_filters_and_append_only_triggers(self):
        first = self.store.authorize(
            actor_id="human:author",
            action="propose",
            scope="mode-run",
            target=self.target("mode-project-one", project_id="project-one"),
            idempotency_key="replay-first",
        )
        self.store.authorize(
            actor_id="human:author",
            action="propose",
            scope="mode-run",
            target=self.target("mode-project-two", project_id="project-two"),
            idempotency_key="replay-second",
        )
        replay = self.store.replay(first["recordId"], project_id="project-one")
        recovery = self.store.recover(project_id="project-one")
        listing = self.store.list(project_id="project-one", decision="allow")
        self.assertTrue(replay["valid"])
        self.assertTrue(recovery["valid"])
        self.assertEqual(1, recovery["checkedCount"])
        self.assertEqual(1, listing["count"])
        with self.assertRaises(Exception):
            self.db.connection.execute(
                "UPDATE tool_authority_audit SET decision='deny' WHERE record_id=?",
                (first["recordId"],),
            )
        self.db.connection.rollback()
        with self.assertRaises(Exception):
            self.db.connection.execute(
                "DELETE FROM tool_authority_audit WHERE record_id=?",
                (first["recordId"],),
            )
        self.db.connection.rollback()

    def test_authorize_raises_with_body_free_audit_reference(self):
        with self.assertRaises(ToolAuthorityError) as raised:
            self.store.authorize(
                actor_id="agent:critic",
                role="critic",
                action="merge",
                scope="accepted-head",
                target=self.target("head-denied", operation="accept", resource_type="accepted-head"),
                idempotency_key="raise-denied",
            )
        self.assertEqual("tool_authority_denied", raised.exception.code)
        document = raised.exception.document()
        self.assertTrue(document["auditRecordId"].startswith("authaudit-"))
        self.assertNotIn("exactTarget", document)


if __name__ == "__main__":
    unittest.main()
