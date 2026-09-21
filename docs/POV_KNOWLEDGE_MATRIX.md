# POV and Knowledge Matrix

The Story World **POV / knowledge** tab is a read-only view over the append-only knowledge/belief ledger. It answers one bounded question: what attributed state is recorded for each perspective at this exact temporal point?

## Reading the matrix

- Rows are sealed claims with truth status, evidence status, confidence, sources, and provenance.
- Columns are narrator, focalizer, character, and reader. They are never merged.
- Cells contain only explicit latest access records at the selected occurrence or hierarchy unit.
- **No recorded state** means absence of a record. It does not mean unaware.
- Character cutoff uses story order. Narrator, focalizer, and reader cutoff use discourse order.

Select a claim to inspect access IDs, perspective identities, state kinds, assertion status, confidence, temporal receipts, source bindings, provenance, and digests. An exact source jump succeeds only after the temporal binding and current hierarchy/manuscript digests revalidate; the interface never substitutes an approximate span.

## Attention without overclaiming

A narrator/focalizer access-gap candidate requires an explicit narrator `knows` or `remembers` record and an explicit focalizer `unaware`, `forgotten`, or `denies` record for the same claim at the selected point. It is a structural attention candidate, not proof of a POV slip or literary defect.

The dramatic-irony panel uses one explicit reader and focalizer identity and preserves the backend boundary: literary effect is not asserted, empathy is not inferred, and lie detection is not performed.

An explicit `secret / withholds` state is displayed as **Protected withholding**. It is never silently converted into an error. A `lie / communicates-as-true` state appears only when the ledger carries explicit human-authored deception attestation; the Studio does not detect lies.

## States and recovery

Loading, empty, no-match, unavailable, stale-binding, and replay outcomes are distinct. Filters never change the ledger. Conflict tickets show deterministic contradictions and review lineage but cannot be auto-resolved or edited in this surface. **Verify replay** checks the append-only revision chain, exact head digest, and zero-write boundary without changing canon, Story Objects, source, or the accepted manuscript head.
