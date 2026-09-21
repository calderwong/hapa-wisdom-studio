# WIS-STACK-001 — bounded in-app documentation

Date: 2026-09-20 PDT  
Truth class: verified implementation; automated API/package tests and isolated live browser evidence  
Authority boundary: authenticated read-only public docs; no arbitrary path, private custody, credential, manuscript, canon, or mutation access

## Result

Wisdom Studio now ships a top-bar **Guide** that reads seven focused Markdown
documents from one explicit allowlist shared by source code, authenticated API,
browser UI, and desktop packaging. It reuses repository Markdown instead of
creating a second documentation store.

The API exposes a body-free index at `GET /v1/public-docs` and exact detail at
`GET /v1/public-docs/{documentId}`. Calls require the ordinary Studio bearer or
same-origin session, reject query fields, and accept only opaque document IDs.
Unknown, encoded path-shaped, missing, symlinked, oversized, and invalid-UTF-8
sources fail closed. Responses publish repository-relative provenance, byte
count, and SHA-256—never an absolute custody path.

The desktop builder imports the same Python allowlist and packages every exact
source. An extracted release test imports the deployed application, loads the
index and default document, and proves that its IDs and content digest match the
source checkout.

## Browser behavior

The browser renders Markdown with `textContent` as inert plain text, not HTML.
The modal provides explicit loading, empty, error, and retry states, provenance,
digest evidence, native Escape behavior, focus return, and a focusable internal
scroll region.

The isolated live walkthrough loaded all seven document buttons, opened the
README overview, switched to Product design, and displayed
`repository:docs/PRODUCT_DESIGN.md` plus its byte count and digest. At 390×844:

- the dialog measured exactly 390×844;
- the content layout collapsed to one 390px column;
- document-level horizontal overflow was false;
- the navigation used bounded horizontal overflow;
- the minimum navigation-button height was 60.375px; and
- long Markdown scrolled vertically inside the reader without horizontal text overflow.

Escape closed the dialog and returned focus to Guide. The viewport override and
isolated browser tab were removed afterward. A reduced-motion rule disables
animation, transitions, and smooth scrolling within the dialog.

## Verification

```text
python3 -m unittest \
  tests.test_public_docs tests.test_public_docs_surfaces \
  tests.test_public_docs_ui tests.test_desktop_cli \
  tests.test_desktop_lifecycle tests.test_desktop_package \
  tests.test_mwp070_security_gates tests.test_web_security \
  tests.test_workspace_shell_ui tests.test_smoke_receipt \
  tests.test_rewrite_variant_manifest

Ran 56 tests in 15.655s — OK

node --check web/public-docs.js
python3 -m json.tool schemas/public-doc.schema.json
python3 -m json.tool hapa-node.json
```

The earlier focused source/API/UI/package run passed 15 tests, including
unauthenticated, unsupported-query, unknown-ID, encoded traversal-shaped, and
extracted-release cases. JSON and JavaScript syntax checks passed.

## Contracts

- `hapa_wisdom_studio/public_docs.py`
- `GET /v1/public-docs`
- `GET /v1/public-docs/{documentId}`
- `schemas/public-doc.schema.json`
- `web/public-docs.js` and `web/public-docs.css`
- `docs/IN_APP_DOCUMENTATION.md`

This proves the bounded documentation surface and its packaging parity. It does
not certify literary quality, production readiness, provider/model availability,
Avatar participation, or any authority beyond reading the named public docs.
