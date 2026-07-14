from __future__ import annotations

import copy
import unittest

from hapa_wisdom_studio.rewrite_variant_store import RewriteVariantError
from hapa_wisdom_studio.rewrite_variant_surfaces import (
    handle_rewrite_variant_get,
    handle_rewrite_variant_post,
)
from tests import test_rewrite_variant_store as rewrite_fixture


class RewriteVariantSurfaceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.fixture = rewrite_fixture.RewriteVariantStoreTests(methodName="runTest")
        self.fixture.setUp()
        self.store = self.fixture.store
        self.project = self.fixture.project_id
        self.base = f"/v1/projects/{self.project}"

    def tearDown(self) -> None:
        self.fixture.tearDown()

    def test_template_capture_list_inspect_revision_and_replay_share_exact_documents(self) -> None:
        template = handle_rewrite_variant_get(
            self.store, f"{self.base}/rewrite-variant-template", {}
        )
        self.assertIsNotNone(template)
        source = template.document["sources"][0]
        captured = handle_rewrite_variant_post(
            self.store,
            f"{self.base}/rewrite-variants",
            {},
            source["createRequest"],
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(201, captured.status)
        root_id = captured.document["rewriteVariant"]["rewriteVariantId"]
        listed = handle_rewrite_variant_get(
            self.store, f"{self.base}/rewrite-variants", {}
        )
        inspected = handle_rewrite_variant_get(
            self.store, f"{self.base}/rewrite-variants/{root_id}", {}
        )
        self.assertEqual(root_id, listed.document["items"][0]["rewriteVariantId"])
        self.assertEqual(captured.document["rewriteVariant"], inspected.document["rewriteVariant"])

        request = self.fixture.edit_request(
            captured.document["currentRevision"], suffix="surface-edit"
        )
        revised = handle_rewrite_variant_post(
            self.store,
            f"{self.base}/rewrite-variants/{root_id}/revisions",
            {},
            request,
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(201, revised.status)
        revision_id = revised.document["currentRevision"]["revisionId"]
        exact = handle_rewrite_variant_get(
            self.store,
            f"{self.base}/rewrite-variants/{root_id}/revisions/{revision_id}",
            {},
        )
        self.assertEqual(revised.document["currentRevision"], exact.document)
        replay = handle_rewrite_variant_get(
            self.store, f"{self.base}/rewrite-variants/{root_id}/replay", {}
        )
        self.assertTrue(replay.document["valid"], replay.document["failures"])

    def test_idempotent_capture_and_revision_return_200_without_head_or_canon_authority(self) -> None:
        request = self.fixture.capture_request()
        first = handle_rewrite_variant_post(
            self.store,
            f"{self.base}/rewrite-variants",
            {},
            request,
            actor_id="requester:authenticated-api",
        )
        repeated = handle_rewrite_variant_post(
            self.store,
            f"{self.base}/rewrite-variants",
            {},
            request,
            actor_id="requester:authenticated-api",
        )
        self.assertEqual(200, repeated.status)
        self.assertTrue(repeated.document["idempotentReplay"])
        authority = first.document["authority"]
        self.assertFalse(authority["mergeAllowed"])
        self.assertFalse(authority["applyAllowed"])
        self.assertFalse(authority["acceptedHeadMutationPerformed"])
        self.assertFalse(authority["canonMutationPerformed"])
        self.assertFalse(authority["externalMutationPerformed"])

    def test_queries_routes_actor_spoof_and_mutation_contracts_fail_closed(self) -> None:
        with self.assertRaises(RewriteVariantError) as query:
            handle_rewrite_variant_get(
                self.store,
                f"{self.base}/rewrite-variants",
                {"apply": ["true"]},
            )
        self.assertEqual("rewrite_variant_contract_invalid", query.exception.code)

        spoofed = copy.deepcopy(self.fixture.capture_request())
        spoofed["actorId"] = "system:spoofed"
        with self.assertRaises(RewriteVariantError) as spoof:
            handle_rewrite_variant_post(
                self.store,
                f"{self.base}/rewrite-variants",
                {},
                spoofed,
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("rewrite_variant_actor_truth_invalid", spoof.exception.code)
        self.assertEqual(403, spoof.exception.status)

        with self.assertRaises(RewriteVariantError) as route:
            handle_rewrite_variant_post(
                self.store,
                f"{self.base}/rewrite-variants/recover",
                {},
                {},
                actor_id="requester:authenticated-api",
            )
        self.assertEqual("rewrite_variant_route_unknown", route.exception.code)


if __name__ == "__main__":
    unittest.main()
