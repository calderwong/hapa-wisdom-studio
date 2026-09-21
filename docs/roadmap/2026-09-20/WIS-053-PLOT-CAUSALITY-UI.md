# WIS-053 — Plot causality, character arc, and subplot braid views

Date: 2026-09-20 PDT  
Truth class: implemented, fixture-executed, and live-browser-executed  
Evidence class: sealed candidate causal analysis plus synthetic operational-proxy fixture  
Human boundary: no genuine human literary, canon, causality-quality, or audience evidence was used

## Result

The Story World causality workspace now projects one validated body-free graph
revision as Plot chain, Character arcs, Subplot braid, and Records. The views do
not maintain parallel graph state. Plot ordering is deterministic over causal
edges, with cycles retained in stable graph order. Solid causal, double
qualified, amber weak/unsupported, and dashed violet sequence-only links carry
explicit relation and support labels, so color is never the only distinction.

Character lanes require exact Character Story Object IDs in the sealed selection
index. Braid lanes show exact shared Story Object references and explicitly say
that they are not inferred subplot identities. Search, deterministic one-hop
focus, attention/sequence-only focus, shown/matching/total counts, a 32-object
initial window, focus-safe selection retention, and incremental reveal keep
large bounded graphs usable.

The shared inspector now includes exact source jumps and exact linked Storyboard,
Scene Card, and Beat revisions. Source open revalidates manuscript version,
hierarchy manifest, projection digest, Unicode offsets, and content digest before
showing the passage. “Linked Story Cards” is intentionally not a Wisdom Card
claim: it names versioned story-architecture artifacts joined by exact source or
Story Object IDs. Loading, unavailable, retry, replay, empty, no-inference, and
successful states remain explicit. The workspace is candidate-only, read-only,
and cannot change canon or the accepted manuscript head.

## Live browser evidence

A loopback Studio served the exact working tree over the existing Character
Engine evaluation project. An append-only synthetic fixture provided five nodes,
four edges, two exact Character bindings, four shared Story Object bindings, six
source beats, and one proposed Scene Card. Browser execution established:

- Plot chain displayed qualified `ENABLES`, strong `CONSEQUENCE`, dashed
  `SEQUENCE ONLY`, and weak unsupported `BECAUSE` links with text labels;
- Character arcs rendered separate Mara Vale and Jon Gray tracks from exact
  Character Story Object references only;
- Subplot braid rendered Character, Scene, and Plot Point lanes labeled as exact
  references, not inferred subplots, with shared records visibly marked;
- Records retained the searchable body-free table and deterministic diagnostics;
- searching `unsupported` returned exactly two endpoints and their weak edge;
- replay verified one append-only revision with zero canon, manuscript, or
  accepted-head writes;
- exact source navigation opened Beat 2 at Unicode offsets 19–137 with matching
  unit and content digests;
- Linked Story Card navigation opened the exact proposed Scene Card revision and
  its source/lineage receipt; and
- at 390×844, `innerWidth` was 390, document client/scroll width were both 375,
  the causality workspace was 341px, and its canvas client/scroll width were both
  326px. The chain became one column without document-level overflow.

The browser console contained no warnings or errors. The fixture retained one
source document and one manuscript version with unchanged content digest
`f24eab9d4f010887323bd22448bc224bfdcab817a3b582760b8b6241c7ca524d`.
The sealed graph revision digest is
`a682741787fe868c77e869c065f59867d2e38be666017f1c4d8f894e8755ca2c`.

## Verification

```text
python3 -m unittest \
  tests.test_causality_map_ui tests.test_author_ui \
  tests.test_causality_graph tests.test_causality_graph_surfaces \
  tests.test_web_accessibility tests.test_desktop_package \
  tests.test_stack_parity tests.test_release_documentation

Ran 54 tests in 6.143s — OK

node --check web/app.js
node --check web/causality-map.js
python3 -m json.tool hapa-node.json
git diff --check
```

This evidence verifies storage authority, source/story-artifact linkage,
rendering, responsive behavior, selection, filtering, replay, and recovery. It
does not establish literary causality quality, subplot quality, accepted canon,
production-scale graph performance beyond the closed 64-node/256-edge contract,
provider availability, or Avatar participation.
