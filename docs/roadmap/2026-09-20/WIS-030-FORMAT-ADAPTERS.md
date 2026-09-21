# WIS-030 — local manuscript format adapters

Date: 2026-09-20 PDT  
Truth class: implemented and fixture-executed; automated synthetic source/API/CLI/package evidence  
Human boundary: no genuine human manuscript, literary judgment, or format-fidelity evaluation was used

## Result

The explicit local CLI file boundary now imports TXT, Markdown, DOCX, EPUB,
Fountain, Final Draft FDX, and Scrivener `.scriv` / `.scrivx` sources through
one bounded adapter module. Each adapter normalizes writing to Markdown and then
uses the existing immutable `StoryStudio.ingest_text` path, so chunk IDs,
hierarchy IDs, accepted versions, digests, events, and downstream evidence
anchors are created by the same trusted pipeline.

Every local import returns and appends `hapa.wisdom-manuscript-import.v1` with
the original source name, format, media type, SHA-256, byte/file count,
normalized digest, heading count, unsupported-construct counts/dispositions,
and explicit false source-mutation/external-write authority. Absolute custody
paths are absent from the portable receipt.

## Format evidence

| Adapter | Fixture evidence | Explicit limitation evidence |
| --- | --- | --- |
| DOCX | Heading style became `# Chapter One`; paragraphs and flattened table text survived | Embedded media was counted as `omitted-with-count`; table layout as `preserved-as-text` |
| EPUB | Spine-order H1 and paragraph became Markdown | Image content was counted as `omitted-with-count` |
| Fountain | Title and scene heading became Markdown headings; screenplay text remained | Note marker remained literal and was counted as `preserved-as-text` |
| FDX | Scene heading, action, character and dialogue survived in order | Unknown Lyrics paragraph remained text and was counted |
| Scrivener | Binder order/nesting produced Draft and Chapter headings; RTF prose survived | RTF picture destination was omitted and counted |

One end-to-end DOCX fixture was imported into SQLite. The resulting manuscript
contained the expected heading, the import event contained the exact receipt,
and the source bytes were identical before and after. Unit coverage applies the
same no-write check and structured receipt path to the shared adapter contract.

## Security and recovery boundary

Archive imports reject encryption, symlinks, path traversal, excessive entry
counts, excessive expanded size, and oversized members. XML sources reject
entities and unsafe document types. Scrivener resolves only exact binder-owned
files beneath one non-symlink project root and rejects a binder content symlink
to an outside file. Normalization fails before any database transaction when a
source is unreadable, unsafe, empty, unsupported, or oversized.

The browser/API contract deliberately remains `{content, sourceName}` with
TXT/Markdown names. It accepts no server path and does not pretend a binary
adapter ran. This card therefore has no new browser interaction state: the
relevant UI_SPEC security/provenance rule is the visible content-only browser
boundary, while local file format selection, structured success/error output,
and exact source authority remain in the CLI. Existing browser loading, draft
retention, error, and recovery behavior is unchanged and covered by API/UI
regressions.

## Verification

```text
python3 -m unittest \
  tests.test_format_adapters tests.test_cli tests.test_core tests.test_api \
  tests.test_desktop_package tests.test_stack_parity

Ran 34 tests in 13.488s — OK

python3 -m py_compile \
  hapa_wisdom_studio/format_adapters.py hapa_wisdom_studio/story.py \
  hapa_wisdom_studio/cli.py hapa_wisdom_studio/server.py
python3 -m json.tool schemas/manuscript-import.schema.json
python3 -m json.tool hapa-node.json
git diff --check
```

All static checks passed. The evidence is synthetic fixture and operational-
proxy verification. It measures contract fidelity, heading preservation,
custody, and failure behavior—not literary quality, universal fidelity to every
vendor extension, production readiness, provider availability, or Avatar
participation.
