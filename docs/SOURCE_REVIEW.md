# Source Review: `boba-tea-strum-set`

## Review scope

Every file in `/Users/calderwong/Desktop/boba-tea-strum-set` was read and
reviewed. The folder contains nine files: seven research reports, one Wisdom
Card catalog, and the HAPA Spiral continuous-improvement framework.

| Source | SHA-256 | Role in this design |
| --- | --- | --- |
| `deep-research-report.md` | `4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009` | Advanced narrative architecture |
| `deep-research-report (1).md` | `147c2f05fbacc3e1cc498d69668f845b7238c7e7736bf3207f87bf340516cac6` | Character and reader psychology |
| `deep-research-report (2).md` | `066ffee61b12036b0cca9b8a38a8f1905d8b1fb935299a7a548ddadb3a2ea01c` | Foundation-level field survey |
| `deep-research-report (3).md` | `4861c1310066fb85ae54520aefabca261d091601a66e576c16df5ea182707009` | Byte-identical duplicate of the base advanced narrative report |
| `deep-research-report (4).md` | `aeb4c83f33333acef1b4ceb2da545b14cd79a3b3dfd42c0dfbeda91de6d387e4` | Worldbuilding as systems thinking |
| `deep-research-report (5).md` | `a47e581bf2501b8e03478ac48ce114cc27a35790b0cbadf3611dc66dc358daf1` | Machine-readable/versioned world models |
| `deep-research-report (6).md` | `231d04de7711e90bbf573bfff6c81a8bd1e191a89fe12210178240152f71ae1d` | Long-form revision and diagnostics |
| `hapa_card_catalog.csv` | `ee629749684d290889165e2fcda94b96ac0a904b8b7882a8cc4a0147c445dd08` | 160 operational Wisdom Cards |
| `hapa_continuous_improvement_framework.md` | `1604e159ffaeb50fc3c5140189a7c2f7559486e8bb39120e6d270d47b272ea87` | HAPA Spiral orchestration and governance |

The base report and `(3)` are byte-identical. The other reports are coordinated
but materially distinct, not simple revisions.

## Product conclusions from the research

The sources consistently describe writing as a linked, inspectable system—not
a flat document. The app therefore treats the manuscript as one projection of
a larger narrative model containing:

- stable book/part/chapter/scene/beat/span units;
- character goals, needs, fears, identity commitments, coping strategies,
  beliefs, knowledge, relationships, and changing self-narratives;
- scene entry/exit states, goal, conflict, change, residue, and reader yield;
- causal plot turns, promises, M.I.C.E. threads, subplots, closure order, and
  genre contracts;
- chronology, story/discourse time, focal access, and knowledge matrices;
- world systems, stocks, flows, constraints, institutions, cultures, feedback,
  delays, leverage points, shocks, and ethical/source dossiers;
- reader operations such as inference, curiosity, orientation, empathy,
  suspense, attachment, cognitive load, and moral judgment;
- revision passes gated macro-to-micro, with voice and continuity protected;
- human/Avatar authority, exact evidence, confidence, caveats, and preserved
  AI contribution history.

Those needs drive the synchronized Manuscript, Scene Board, Character,
Relationship, Plot/Causality, Timeline, Promise/Thread, World System, Card,
Council, Change, Diagnostic, and Experience views in the product design.

## Catalog audit

The CSV is mechanically sound:

- 160 cards, 19 columns, no blank cells, malformed IDs, duplicate IDs/names,
  duplicate claims/protocols/lineages, or broken dependency references.
- IDs are contiguous: `NAR-001..028`, `CHR-001..030`, `WLD-001..042`,
  `GEN-001..024`, and `REV-001..036`.
- Deck counts: Narrative 28; Character & Reader Psychology 30;
  Worldbuilding as Systems Thinking 42; Genre Logic 24; Revision & Diagnostics
  36.
- Every card contains ordered 0/2/4 anchors and version `0.1`.
- Every row carries claim, trigger, evaluation protocol, evidence request,
  comparison, bounded advice, guardrail, lineage, source report/section, tags,
  relationships, and output-artifact prose.

Important normalization work remains:

- 140 subdecks exist for 160 cards; 123 are singletons.
- 387 unique tags exist across 906 mentions; 247 occur once, with plural and
  slug/casing variants that need a canonical registry.
- `S1..S6` report tokens lack a source registry with URI, version, date, hash,
  and bibliography.
- Opaque `cite/turn` markers in the research reports are not resolvable source
  citations. The app truth-labels this limitation.
- All cards repeat one generic Output Artifact string. A future migration should
  replace it with a versioned machine-readable output contract plus explicit
  per-card `preserve` and `success_test` templates.
- The framework claims 26 activation bundles, but a pinned nine-file audit
  recovers zero defined bundles, three label-only references, zero membership
  mappings, and zero bundle-specific role mappings. The source-audited registry
  exposes that corrected count and fails closed; it never substitutes graph
  components, label similarity, or the example's three Cards for membership.

### Critical dependency finding

The catalog has 278 dependency links. A graph audit found 26 cyclic strongly
connected components containing 80 of 160 cards. Treating the source
`Dependencies` field as a strict prerequisite graph would deadlock the
framework's dependency gate.

The classification registry preserves the raw source assertion separately from
an explicit curator classification. The frozen v1 mapping is:

- 58 `requires` hard gates;
- 10 nonblocking `recommended_precheck` links;
- 72 `informs` links;
- 20 `protects`/Sentinel couplings;
- 6 retrieval-only `related` links;
- 112 `reciprocal_system` links internal to the 26 reviewed components.

The source itself does not contain those types; every record is truth-labeled
`curator-classified` with its raw edge, pinned catalog/edge-set hashes,
classification manifest, rationale code and sentence, curator identity,
review time, Card revision endpoint, SCC disposition, and optional Sentinel.
The 58-edge `requires` subset is an audited DAG over 160 Cards (75 involved,
maximum dependency depth 3). All other relationship types remain retrievable
and cannot block execution. Classification corrections append Card revisions
and lineage events; prior relationship records cannot be edited or deleted.

The exact equality between the framework's unsupported 26-bundle claim and the
26 dependency SCCs is recorded only as a possible curator inference. SCCs are
explicitly ineligible for activation-bundle retrieval.

## HAPA Spiral contract adopted

The app directly implements the framework's durable MVP artifacts:

1. Project Constitution.
2. Versioned Context Packet.
3. Wisdom Card registry and relationship graph.
4. Sealed Card Run Records.
5. Atomic Revision Transaction plus proposal/branch reference.
6. Outcome and Card Case Memory log.

It also preserves the framework's central rules:

- Hold → Activate → Patch → Assess.
- one Primary, optional Companion, optional Sentinel; never more than three;
- evidence before scoring, with counterevidence and “not enough evidence”;
- logically separate Router, Advocate, Architect, Implementer, Blind Reader,
  Librarian, and final Creative Director roles;
- one intervention hypothesis and one active transaction per unit;
- immutable baseline, reversible branch, explicit change budget;
- blind comparison and Sentinel regression gates before merge;
- macro-to-micro pass ordering;
- preserved rejected experiments and explicit human overrides;
- card maintenance based on accumulated comparable cases, not one anecdote.

The framework calls one deployment a “four-seat” team while describing six
actor instances. The app models roles independently from actors and can enforce
separation of duties without assuming a fixed headcount.

## Source limitations

The reports are rich design evidence but are not complete external
bibliographies. Their citation placeholders cannot be resolved from this
folder, so the app does not represent every research claim as independently
verified fact. The board includes a provenance-repair task for the `S1..S6`
source registry and exact locators.
