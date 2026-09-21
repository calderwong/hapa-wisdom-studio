# Local manuscript format adapters

Status: shipped for the explicit local CLI file boundary.

`hapa-wisdom ingest PROJECT PATH` accepts bounded TXT, Markdown, DOCX, EPUB,
Fountain, Final Draft FDX, and Scrivener `.scriv` / `.scrivx` sources. Each
adapter produces normalized Markdown for the existing immutable manuscript,
hierarchy, chunk, and evidence pipeline while leaving the operator's source
unchanged.

Every successful local file import returns and appends a
`hapa.wisdom-manuscript-import.v1` receipt containing:

- original source name, format, media type, SHA-256, byte and file counts;
- normalized Markdown SHA-256 and heading count;
- structured unsupported-construct counts and their disposition; and
- explicit false source-mutation and external-write authority.

## Format behavior

| Format | Preserved structure | Explicit limitations |
| --- | --- | --- |
| DOCX | Heading styles, paragraphs, line breaks, flattened table text | Embedded media, comments, footnotes/endnotes, table layout, and tracked-change semantics are counted rather than silently claimed. |
| EPUB | Spine order, H1–H6, paragraphs, lists, block text | Images, audio/video, SVG/math/object/form/iframe content are omitted with counts. Navigation/script/style content is not manuscript prose. |
| Fountain | Title and scene headings plus original screenplay text | Notes, boneyards, synopses, and dual-dialogue markers remain literal text and are counted. |
| FDX | Acts/sections, scene headings, shots, action, character, dialogue, parentheticals, transitions | Unknown paragraph types are preserved as text and counted; notes/boards/header-footer structures are counted as omitted. |
| Scrivener | Binder order and nesting, binder titles, UTF-8 text, bounded RTF text | RTF fonts/colors/styles/info/images/objects/headers/footers are omitted with counts; missing binder content is reported. |

ZIP-based imports reject encrypted, symlinked, traversal-shaped, oversized, or
over-expanded members. XML inputs reject entities and unsafe document types.
Scrivener follows only exact binder-owned content beneath the selected project
root and rejects symlink escapes. Source paths remain local custody and are not
included in the portable receipt.

The authenticated browser/API ingest remains deliberately content-only:
`{content, sourceName}` with TXT/Markdown names. It never accepts a server path
or impersonates binary conversion. Local format selection is therefore an
operator CLI action rather than a new remote filesystem authority.
