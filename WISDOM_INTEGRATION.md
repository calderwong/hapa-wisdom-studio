# Wisdom Integration

The canonical 160-row Wisdom catalog remains external and read-only. Memory
records may cite a catalog snapshot digest or opaque Card IDs, but this module
does not rewrite Cards or infer that a Card was executed.

The first slice is exposed through `hapa-wisdom memory`:

- `import-codex`, `coverage`, `list`, `show`, and `query` manage or inspect
  append-only experience occurrences;
- `capsule` validates exact evidence selectors;
- `artifact` and `artifact-show` append or inspect RGB and recursive candidates;
- `packet` compiles an orientation packet; and
- `replay` verifies stored record digests.

HTTP and UI parity are not part of this slice. Existing `/health`, Card routes,
provider selection, accepted-head controls, and human approval gates are left
unchanged.
