from __future__ import annotations

import hashlib
from dataclasses import dataclass
from http import HTTPStatus
from pathlib import Path
from typing import Any


PUBLIC_DOC_SCHEMA = "hapa.wisdom-public-doc.v1"
PUBLIC_DOC_INDEX_SCHEMA = "hapa.wisdom-public-doc-index.v1"
MAX_PUBLIC_DOC_BYTES = 512 * 1024


@dataclass(frozen=True)
class PublicDocument:
    document_id: str
    title: str
    description: str
    source_path: str


PUBLIC_DOCUMENTS = (
    PublicDocument("studio-overview", "Studio overview", "What Wisdom Studio does, owns, and deliberately does not claim.", "README.md"),
    PublicDocument("release-index", "Release documentation", "Audience map, evidence vocabulary, UI state contract, and known gaps.", "docs/RELEASE_DOCUMENTATION_INDEX.md"),
    PublicDocument("operator-runbook", "Operator runbook", "Launch, inspect, recover, release, rollback, and clean up safely.", "RUNBOOK.md"),
    PublicDocument("author-guide", "Author guide", "Use Cards and proposals without confusing generated work with accepted prose.", "docs/AUTHOR_GUIDE.md"),
    PublicDocument("agent-guide", "Agent integration", "Authentication, contract, durable-job, provenance, and authority boundaries.", "docs/AGENT_INTEGRATION_GUIDE.md"),
    PublicDocument("schema-catalog", "Schema catalog", "Find and interpret the repository's JSON contracts.", "docs/SCHEMA_CATALOG.md"),
    PublicDocument("api-cli-ui", "API, CLI, and UI contract", "Executable surface parity, authentication, and subsystem route tables.", "docs/API_CLI_UI.md"),
    PublicDocument("recovery-guide", "Recovery guide", "Choose and verify job, project, workspace, projection, or code recovery.", "docs/RECOVERY_GUIDE.md"),
    PublicDocument("contributing", "Contributing", "Repository change, verification, evidence, and safety contract.", "CONTRIBUTING.md"),
    PublicDocument("product-design", "Product design", "Workspaces, user journeys, and interaction truth boundaries.", "docs/PRODUCT_DESIGN.md"),
    PublicDocument("character-engine", "Character engine", "Editable character profiles, linked evidence, and append-only authority boundaries.", "docs/CHARACTER_ENGINE.md"),
    PublicDocument("security-publication", "Security and publication", "Authentication, local custody, and publication boundaries.", "docs/SECURITY_AND_PUBLICATION.md"),
    PublicDocument("desktop-lifecycle", "Desktop lifecycle", "Package, install, upgrade, recovery, and rollback behavior.", "docs/DESKTOP_LIFECYCLE.md"),
    PublicDocument("agent-telemetry", "Agent telemetry", "Body-free model, cost, latency, calibration, and runtime telemetry.", "docs/AGENT_TELEMETRY.md"),
    PublicDocument("stack-parity", "Stack parity", "Applicable runtime surfaces and the explicit Unity non-applicability boundary.", "docs/STACK_PARITY.md"),
    PublicDocument("smoke-receipt", "Smoke receipt", "The deterministic end-to-end verification receipt contract.", "docs/SMOKE_RECEIPT.md"),
)
_DOCUMENTS_BY_ID = {document.document_id: document for document in PUBLIC_DOCUMENTS}


class PublicDocsError(Exception):
    def __init__(self, status: HTTPStatus, code: str, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.code = code

    def document(self) -> dict[str, Any]:
        return {"ok": False, "code": self.code, "error": str(self)}


def _digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _candidate_roots(document: PublicDocument) -> tuple[Path, ...]:
    module = Path(__file__).resolve()
    # Source checkout: <root>/hapa_wisdom_studio. Packaged release:
    # <release>/app/hapa_wisdom_studio with README at <release>/README.md.
    application_root = module.parents[1]
    if application_root.name == "app" and document.source_path == "README.md":
        return (module.parents[2],)
    return (application_root,)


def _read_source(document: PublicDocument) -> bytes:
    for root in _candidate_roots(document):
        candidate = root / document.source_path
        if not candidate.is_file() or candidate.is_symlink():
            continue
        resolved_root = root.resolve()
        resolved = candidate.resolve()
        if resolved_root != resolved and resolved_root not in resolved.parents:
            continue
        content = candidate.read_bytes()
        if len(content) > MAX_PUBLIC_DOC_BYTES:
            raise PublicDocsError(
                HTTPStatus.CONFLICT,
                "public_doc_too_large",
                "allowlisted public document exceeds the bounded reader limit",
            )
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as error:
            raise PublicDocsError(
                HTTPStatus.CONFLICT,
                "public_doc_encoding_invalid",
                "allowlisted public document is not valid UTF-8",
            ) from error
        return content
    raise PublicDocsError(
        HTTPStatus.NOT_FOUND,
        "public_doc_source_missing",
        "allowlisted public document is unavailable in this release",
    )


def _metadata(document: PublicDocument, content: bytes) -> dict[str, Any]:
    return {
        "documentId": document.document_id,
        "title": document.title,
        "description": document.description,
        "mediaType": "text/markdown; charset=utf-8",
        "byteCount": len(content),
        "sha256": _digest(content),
        "provenance": {
            "sourceId": f"repository:{document.source_path}",
            "sourcePath": document.source_path,
            "custody": "packaged-public-documentation",
            "readOnly": True,
        },
    }


def list_public_docs() -> dict[str, Any]:
    documents = [_metadata(document, _read_source(document)) for document in PUBLIC_DOCUMENTS]
    return {
        "schemaVersion": PUBLIC_DOC_INDEX_SCHEMA,
        "defaultDocumentId": PUBLIC_DOCUMENTS[0].document_id,
        "documents": documents,
        "boundary": {
            "allowlisted": True,
            "readOnly": True,
            "arbitraryPathsAccepted": False,
            "privateCustodyIncluded": False,
            "mutationAuthority": False,
        },
    }


def read_public_doc(document_id: str) -> dict[str, Any]:
    document = _DOCUMENTS_BY_ID.get(document_id)
    if document is None:
        raise PublicDocsError(
            HTTPStatus.NOT_FOUND,
            "public_doc_unknown",
            "public document is not in the release allowlist",
        )
    content = _read_source(document)
    return {
        "schemaVersion": PUBLIC_DOC_SCHEMA,
        **_metadata(document, content),
        "body": content.decode("utf-8"),
        "authority": {"readOnly": True, "mutationAllowed": False},
    }
