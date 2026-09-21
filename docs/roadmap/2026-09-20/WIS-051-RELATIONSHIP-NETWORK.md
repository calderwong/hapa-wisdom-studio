# WIS-051 — relationship, status, obligation, and attachment network

Status: scoped implementation and live UI verification passed  
Implementation revision: `823bed866028b3d94e68d4a441834a7906280a8e`  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC

## Result

The Character workspace now exposes a read-only, project-wide relationship
network through the authenticated
`GET /v1/projects/{projectId}/character-network` route and a native modal.
The primary surface is an accessible table rather than a decorative canvas.
Every row keeps the exact Story Edge ID, source and target Character revision
IDs, stored relationship label, status, actor, creation time, supersession
lineage, evidence references, and extracted time references.

The projection distinguishes current from historical edges and treats missing
time as not recorded rather than timeless. Status, obligation, attachment, and
other-label facets are deterministic navigation aids derived from the stored
label; they are explicitly not new narrative truth. Perspective-specific
knowledge-model beliefs are rendered in a separate overlay and are never
silently attached to a relationship edge.

The focused Character/API/UI/accessibility/documentation/parity suite passed
**35 tests in 4.824 seconds**. JSON parsing, Node syntax checks, and
`git diff --check` also passed before the implementation commit.

## Acceptance matrix

| Requirement | Result | Exact evidence |
| --- | --- | --- |
| Edges are time/version aware | Passed. Current and superseded edges retain endpoint revision IDs, creation time, status, supersession, evidence, and extracted time references. | `CharacterWorkspace.relationship_network`; `CharacterWorkspaceTests.test_relationship_network_is_versioned_timed_and_perspective_specific`; live fixture showed `edge-5fd0826756424e00` as historical and `edge-131a442008814c2b` as current with `event-gate-night`. |
| Perspective-specific beliefs are supported | Passed without collapsing belief into edge truth. | The live Mara Vale overlay showed the exact `disbelieves` entry, claim text, `character:mara`, `event-gate-night`, model revision `knowledge-relationship-proof-r1`, and evidence digest. |
| Graph remains keyboard navigable | Passed through a table-first native-controls design. Search and all filters are labeled native controls; endpoint names are native buttons; dialog close and focus behavior are native. | `CharacterEngineUIContractTests.test_relationship_network_is_table_first_keyboard_native_and_truth_labeled`; shared accessibility suite; live endpoint navigation returned to Jon Gray's exact dossier. |
| UI_SPEC states, provenance, recovery, and evidence | Passed for the scoped surface. Loading, error, empty, filtered-empty, current/history, perspective, provenance, truth-boundary, and retry states are implemented. | `web/character-engine.js`, `web/character-engine.css`, `docs/CHARACTER_ENGINE.md`, and UI contract tests. |

## Live runtime verification

The exact committed implementation was launched at
`http://127.0.0.1:8830/#view-story` against a disposable synthetic database.
The browser session loaded the Relationship Network Proof project and verified:

- one current `distrusts` edge and its superseded `owes safe passage to` edge;
- exact Character revision IDs and edge IDs in both rows;
- separate current, historical, facet, search, and perspective controls;
- Mara Vale's exact knowledge-model belief overlay;
- endpoint navigation from the network back to Jon Gray's dossier;
- a 390 by 844 responsive viewport where the dialog stayed exactly within the
  390-pixel viewport and the 770-pixel table overflow remained inside its
  375-pixel scroll container with `overflow-x: auto`.

The server log recorded successful authenticated network requests. A separate
unauthenticated request returned `401 authentication_required`, confirming the
route remains closed. The disposable fixture intentionally did not populate
unrelated Memory Inspector data; that subsystem's unavailable state is not
evidence for or against this card.

## Interface and authority boundary

The endpoint and UI are read-only. They do not create or revise Story Edges,
knowledge models, Character records, manuscript text, accepted heads, or canon.
The feature is registered in the node manifest and capability list, and the
same backend projection serves the browser and authenticated API.

All live data in this verification is synthetic fixture evidence. No claim is
made about literary quality, genuine human judgment, production relationship
truth, or canon acceptance. No external service or live evaluation database
was mutated.

Machine-readable receipt: `wis051-relationship-network-verification.json`.
