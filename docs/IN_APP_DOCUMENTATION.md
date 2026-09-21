# In-app public documentation

Status: shipped as a read-only, authenticated release surface.

The top-bar **Guide** button opens a keyboard-accessible reader for a small,
explicit allowlist of public repository Markdown. The index and document
routes are:

- `GET /v1/public-docs`
- `GET /v1/public-docs/{documentId}`

Both routes use the Studio's existing bearer-or-same-origin-session
authentication. They reject query fields. The detail route accepts only an
opaque document ID from `hapa_wisdom_studio.public_docs.PUBLIC_DOCUMENTS`; it
does not accept a path. Unknown, encoded path-shaped, missing, symlinked,
non-UTF-8, and oversized inputs fail closed.

The same allowlist drives desktop packaging, so source and extracted releases
cannot silently disagree about which docs are public. Responses expose a
repository-relative source ID, byte count, and SHA-256 digest, never an
absolute custody path. The index is body-free. The detail body is rendered by
the browser with `textContent` as plain Markdown, not executable HTML.

The reader has explicit loading, empty, error, and retry states; native dialog
Escape behavior; focus return to the Guide button; a focusable scroll region;
44-pixel navigation targets; a single-column narrow layout; and a reduced-
motion rule. It grants no write, publication, canon, manuscript, credential,
private-custody, or arbitrary filesystem authority.

Portable detail payloads conform to `schemas/public-doc.schema.json`.
