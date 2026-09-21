from __future__ import annotations

import unittest
from pathlib import Path

from hapa_wisdom_studio.public_docs import (
    PUBLIC_DOCUMENTS,
    PUBLIC_DOC_INDEX_SCHEMA,
    PUBLIC_DOC_SCHEMA,
    PublicDocsError,
    list_public_docs,
    read_public_doc,
)


ROOT = Path(__file__).resolve().parents[1]


class PublicDocsTests(unittest.TestCase):
    def test_index_and_document_share_exact_allowlist_and_provenance(self) -> None:
        index = list_public_docs()
        self.assertEqual(PUBLIC_DOC_INDEX_SCHEMA, index["schemaVersion"])
        self.assertEqual([item.document_id for item in PUBLIC_DOCUMENTS], [item["documentId"] for item in index["documents"]])
        self.assertTrue(index["boundary"]["allowlisted"])
        self.assertFalse(index["boundary"]["arbitraryPathsAccepted"])
        for metadata in index["documents"]:
            document = read_public_doc(metadata["documentId"])
            self.assertEqual(PUBLIC_DOC_SCHEMA, document["schemaVersion"])
            self.assertEqual(metadata["sha256"], document["sha256"])
            self.assertEqual(metadata["byteCount"], len(document["body"].encode("utf-8")))
            self.assertEqual(metadata["provenance"], document["provenance"])
            self.assertFalse(document["authority"]["mutationAllowed"])
            self.assertNotIn(str(ROOT), str(document))

    def test_unknown_and_path_shaped_identifiers_fail_closed(self) -> None:
        for document_id in ("missing", "../README.md", "/etc/passwd", "docs/PRODUCT_DESIGN.md", ""):
            with self.subTest(document_id=document_id), self.assertRaises(PublicDocsError) as caught:
                read_public_doc(document_id)
            self.assertEqual(404, caught.exception.status)
            self.assertEqual("public_doc_unknown", caught.exception.code)


if __name__ == "__main__":
    unittest.main()
