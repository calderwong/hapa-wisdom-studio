# Causality map UI

The Story workspace renders one validated, body-free causality graph through four
views: Plot chain, Character arcs, Subplot braid, and Records. These views are
alternate projections of the same sealed graph revision; none creates graph
records, changes canon, or mutates the accepted manuscript head.

## Evidence class and truth boundary

- Evidence class: `sealed candidate causal analysis`, with exact evidence-anchor,
  hierarchy-unit, Story Object, graph-revision, and digest references.
- Strong and qualified causal edges are visually and textually distinct from
  weak or unsupported edges. `and-then` is always labeled `SEQUENCE ONLY` and
  uses a dashed treatment; it is never presented as causation.
- Character lanes require an explicit Character Story Object in the sealed
  selection index. Braid lanes are exact shared Story Object reference lanes,
  not inferred subplot identities.
- “Linked Story Cards” means versioned Storyboard, Scene Card, and Beat records
  joined by exact source-unit or Story Object references. It does not claim that
  a Wisdom Card ID exists in the causality graph.

## Interaction and state contract

- Loading disables map controls and states that an authenticated sealed graph is
  being loaded. Success restores every control. Failure shows an inline retry and
  synthesizes no graph or prose-derived fallback.
- Search matches stable IDs, stable keys, object types, relation types, strength,
  support state, and exact Story Object labels. Focus can show all matches, a
  deterministic one-hop selected neighborhood, or attention/sequence-only edges.
- The initial window is 32 stable objects. “Show more” adds 32 while retaining a
  selected node even when it falls outside the initial order. Counts always state
  shown, matching, and total.
- Selecting any node or edge updates the shared inspector. Exact source actions
  revalidate manuscript version, hierarchy manifest, projection digest, Unicode
  offsets, and content digest before opening a span. Linked Story Card actions
  open the exact versioned artifact. Neither action changes source or canon.
- On narrow screens, views become a single column, controls remain labeled, lane
  tracks scroll horizontally, and the inspector remains in document order.

## Recovery

Refresh reloads the authenticated graph head. Deterministic replay verifies the
stored revision chain. If source or hierarchy bindings drift, exact-source open
fails closed and asks the user to refresh both projections. The Records view
retains the pre-existing body-free diagnostics and retry path.

## Verification

Run:

```sh
python3 -m unittest tests.test_causality_map_ui tests.test_author_ui tests.test_causality_graph tests.test_causality_graph_surfaces
```

Browser verification must cover all four views, an exact source jump, a linked
Story Card jump, keyboard selection, attention focus, search, and a 390 × 844
viewport without document-level horizontal overflow.
