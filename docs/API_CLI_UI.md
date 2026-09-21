# UI / API / CLI Contract

Agent telemetry is documented in [AGENT_TELEMETRY.md](AGENT_TELEMETRY.md). Its
API, CLI, and Activity UI are a shared read-only, project-scoped projection with
explicit unavailable values and no prompt/source bodies.

The deterministic CLI smoke emits the portable structured envelope documented
in [SMOKE_RECEIPT.md](SMOKE_RECEIPT.md), including per-step durations/errors,
task and artifact summaries, and explicit zero-inference authority provenance.

The top-bar Guide uses authenticated `GET /v1/public-docs` and
`GET /v1/public-docs/{documentId}`. This is intentionally UI/API parity rather
than a new durable CLI workflow: both surfaces read the same packaged public
allowlist, accept no paths or query fields, and grant no mutation authority.
See [IN_APP_DOCUMENTATION.md](IN_APP_DOCUMENTATION.md).

Local CLI file import additionally supports DOCX, EPUB, Fountain, FDX, and
Scrivener through one source-digest and unsupported-construct receipt. The
browser/API stays content-only and path-blind; it does not acquire server-file
authority. See [FORMAT_ADAPTERS.md](FORMAT_ADAPTERS.md).

## Parity rule

Every durable action belongs in `CardCatalog`, `StoryStudio`, or `WisdomEngine`.
The browser, HTTP routes, and CLI are adapters over that core. A feature is not
complete if it only exists inside one renderer.

## Editable Rewrite Variant custody

The Changes workbench, authenticated API, and JSON CLI all use the same
append-only `RewriteVariantStore`. Capture requires one exact sealed WIS096
Writer variant and its generation digest; a WIS137 Enhance or Generate receipt
is also exact and mandatory when that Mode path produced the variant.

| Operation | API | CLI |
| --- | --- | --- |
| Available exact Writer sources | `GET /v1/projects/{projectId}/rewrite-variant-template` | `rewrite-variant template PROJECT` |
| Capture one editable proposal | `POST /v1/projects/{projectId}/rewrite-variants` | `rewrite-variant capture PROJECT REQUEST` |
| List / inspect | `GET /v1/projects/{projectId}/rewrite-variants`, `GET /.../{rewriteVariantId}` | `rewrite-variant list`, `rewrite-variant show` |
| Inspect exact revision | `GET /.../{rewriteVariantId}/revisions/{revisionId}` | `rewrite-variant show ... --revision REVISION` |
| Trusted joined review | `GET /.../{rewriteVariantId}/review[?revisionId=REVISION]` | `rewrite-variant review PROJECT ID [--revision REVISION]` |
| Append bounded edit or rollback | `POST /.../{rewriteVariantId}/revisions` | `rewrite-variant revise PROJECT ID REQUEST` |
| Replay / audit recovery | `GET /.../{rewriteVariantId}/replay`, `GET /.../rewrite-variants/recover` | `rewrite-variant replay`, `rewrite-variant recover` |

Mutation bodies and every query are closed. Actor identity comes from the
authenticated surface. Edits must cover every original exact source slot once;
trusted reconstruction preserves every outside byte and creates a distinct
peer branch. Edited projections remain explicitly ineligible for Continuity
Sentinel and cannot impersonate provider output. All responses deny merge,
apply, accepted-head, manuscript-version, canon, Story state, Card Experience,
external-write, and Avatar authority. See `REWRITE_VARIANT_STORE.md`.

Joined review is a zero-write `RewriteReviewService` projection, not another
mutation path. The API, CLI, and Changes pane expose the same server-derived
prose diff, current acceptance gate, Sentinel result, semantic impact, affected
Story Objects, supersession, provenance, and Tool Authority state. The browser
does not infer eligibility, and only the existing authenticated accepted-head
decision route can merge prose.

## HTTP authentication and request boundary

The browser and bearer API are deliberately separate authentication paths.
Loading `/` or `/session` issues a signed HttpOnly SameSite session and a
session-bound CSRF cookie. Every non-GET/HEAD/OPTIONS browser request must carry
the exact Studio Origin and copy that CSRF value into `X-Hapa-CSRF`. The UI
refreshes `/session` and retries once only after HTTP 401 or the structured HTTP
403 `csrf_validation_failed`; unrelated forbidden responses are never retried.
Bearer automation sends `Authorization: Bearer TOKEN`, is exempt from CSRF,
and must never put credentials in a query field. An invalid Authorization
header cannot fall back to a browser cookie.

All routes enforce the configured Host authority, per-connected-IP global and
route-class rate limits, bounded Content-Length, accepted JSON media type, no
transfer encoding, and absolute header/body read deadlines. Oversize, timeout,
rate, Host, URL-credential, and CSRF failures retain stable structured codes.
Every JSON, static, SSE, and handled-error response uses no-store and the common
security-header envelope. Loopback is the default deployment; non-loopback
binding requires the complete TLS configuration documented in
`SECURITY_AND_PUBLICATION.md` and fails closed before serving.

## Immutable source Registry

The source Registry is read-only and authenticated on every HTTP surface. The
API and CLI return the same frozen document, S1–S6 entries, opaque locator
records, and deterministic replay report:

| Read | API | CLI |
| --- | --- | --- |
| Registry document | `GET /v1/source-registry` | `source-registry document` |
| One S1–S6 entry | `GET /v1/source-registry/entries/{sourceId}` | `source-registry entry SOURCE_ID` |
| One opaque locator | `GET /v1/source-registry/citations/{locatorId}` | `source-registry citation LOCATOR_ID` |
| Deterministic read-only replay/audit | `GET /v1/source-registry/replay` or `/audit` | `source-registry replay` or `audit` |

Public payloads contain `hapa-source://` and `hapa-cite://` identifiers, pinned
SHA-256 digests, bounded line/column spans, and safe custody basenames. They
never contain an absolute custody root or `file://` URI. Report-local opaque
markers preserve their exact text and token list while remaining truth-labeled
as unresolved external references; lookup does not fabricate a bibliography.

All four operations perform zero database writes. Unknown source IDs and
locators return structured `source_registry_source_unknown` or
`source_registry_locator_unknown` errors. Missing/drifted custody, frozen-v1
projection drift, and failed replay return a structured conflict and no partial
document. Unsupported query fields return `source_registry_request_invalid`.

Catalog import performs the same audit before its transaction. Re-importing the
identical live catalog produces 160 `unchanged` Cards and no new Card revision
or event. If a deliberately appended Registry version, audited catalog, or
relationship classification changes a Card source digest, re-import appends a
new Card revision and advances that Card's current pointer; prior revisions and
sealed runs remain immutable. Subsequent provider canaries, all-Card coverage,
and new Card protocol work must bind the new current revisions. Direct drift of
the pinned v1 files or projection blocks import and replay rather than silently
rewriting current Cards.

## Wisdom Tag Registry

The Tag Registry is authenticated and read-only. Every surface uses the same
replay-verified document and keeps the exact CSV label/order beside the
canonical ID:

| Read | API | CLI | Wisdom Library |
| --- | --- | --- | --- |
| Registry document | `GET /v1/tag-registry` | `tag-registry document` | Loads counts, truth boundary, and facet indexes |
| Canonical tag | `GET /v1/tag-registry/tags/{tagId}` | `tag-registry tag TAG_ID` | Canonical tag chip/inspector |
| Deck category projection | `GET /v1/tag-registry/categories/{categoryId}` | `tag-registry category CATEGORY_ID` | Category facet/inspector |
| Subdeck family projection | `GET /v1/tag-registry/families/{familyId}` | `tag-registry family FAMILY_ID` | Family facet/inspector |
| Alias | `GET /v1/tag-registry/aliases/{aliasId}` | `tag-registry alias ALIAS_ID` | Resolution audit/inspector |
| Opaque source locator | `GET /v1/tag-registry/locators/{locatorId}` | `tag-registry locator LOCATOR_ID` | Per-Card source-label inspector |
| Exact resolution | `GET /v1/tag-registry/resolve?value=...` | `tag-registry resolve VALUE` | Resolve field; displays match kind/candidates |
| Bounded search/facets | `GET /v1/tag-registry/search?q=...&categoryId=...&familyId=...&limit=...&offset=...` | `tag-registry search [--query/-q] [--category] [--family] [--limit] [--offset]` | Category, family, and canonical-tag filters |
| Card projection | `GET /v1/tag-registry/cards/{cardId}` | `tag-registry card CARD_ID` | Dossier maps original labels to canonical facets |
| Deterministic replay/audit | `GET /v1/tag-registry/replay` or `/audit` | `tag-registry replay` or `audit` | Replay badge and digest audit |

The source proves 906 tag mentions and 387 exact labels. Four reviewed source
inflection redirects yield 383 canonical tags and 242 canonical singleton
tags. The 12 long-form acronym aliases are curator query aids rather than
recovered source text. Five categories project Deck labels; 140 families
project Subdeck labels and are not presented as a consolidated taxonomy.

Document and direct lookup routes accept no query fields; resolution requires
exactly one `value`; search accepts only the fields shown above. Repeated query
values, non-integer bounds, or a GET body return structured HTTP `400`
`tag_registry_request_invalid`. Unknown resource IDs return structured `404`
codes. Integrity, projection, or replay failures return structured `409`
codes. API and CLI retain `{ "ok": false, "code", "message", "details" }`
without absolute paths or `file://` URIs. Every Tag Registry read completes
without opening or writing the Studio database.

There is no fuzzy, stemming, or silent synonym fallback. Exact source labels,
canonical labels/IDs, and reviewed aliases resolve; ambiguity exposes candidate
IDs; unknown text remains unknown. The Card Library can browse/filter by the
canonical category, family, and tag while Card tiles and dossiers continue to
show the original tag strings and source order.

Catalog import binds the Tag Registry digest and each Card's tag-projection
digest into the Card source digest. Repeating an import after that projection
is current leaves all 160 Cards unchanged. The first import into a database
whose Cards predate this projection, or a later deliberately versioned
Registry/catalog change, appends revisions and advances current pointers while
retaining old revisions and runs. New current-revision-bound provider canaries
and Card operations must bind those new revisions.

## Subdeck learning taxonomy

The learning taxonomy is an authenticated, read-only projection over the pinned
Wisdom Card catalog. API and JSON CLI return the same frozen documents:

| Read | API | CLI |
| --- | --- | --- |
| Full taxonomy | `GET /v1/subdeck-taxonomy` | `learning-taxonomy document` |
| Learning track | `GET /v1/subdeck-taxonomy/tracks/{trackId}` | `learning-taxonomy track TRACK_ID` |
| Primary family | `GET /v1/subdeck-taxonomy/families/{familyId}` | `learning-taxonomy family FAMILY_ID` |
| Secondary facet | `GET /v1/subdeck-taxonomy/facets/{facetId}` | `learning-taxonomy facet FACET_ID` |
| Exact Subdeck assignment | `GET /v1/subdeck-taxonomy/assignments/{urlencodedExactSubdeckLabel}` | `learning-taxonomy subdeck "EXACT LABEL"` |
| Card mapping | `GET /v1/subdeck-taxonomy/cards/{cardId}` | `learning-taxonomy card CARD_ID` |
| Deterministic replay | `GET /v1/subdeck-taxonomy/replay` | `learning-taxonomy replay` |

All 140 exact CSV `Subdeck` labels and all 160 Card mappings remain in source
order. The five tracks, twenty primary learning families, twelve secondary
facets, placement rationales, and navigation order are explicitly
`agent-assisted-origin-writer-curation`. They never relabel, merge, normalize,
or replace a source Subdeck label. Exact lookup has no case normalization,
stemming, fuzzy matching, or inferred-family fallback.

The frozen v1 digest is
`ffaaaee56c2d0578c8a28df51df959974be319dab46516e08cfefa2eb9b6f55b`.
Every read rejects query fields and GET bodies. Unknown IDs and exact labels
return structured `404` errors; malformed routes/requests return structured
`400`/`404` errors; source, projection, and replay drift return structured
`409` conflicts. Public payloads expose only safe source metadata and pinned
digests—never the default custody root, another absolute path, or `file://`.
Reads do not open the Studio database.

Hapa Wisdom Studio is the origin writer and retains authoring custody. Hapa
Anvil is an allowed immutable-envelope consumer/evaluator, not the source or
curation authority.

## Semantic extraction quality

The Card Reasoning Lab quality panel, API, and CLI use the same deterministic
semantic quality harness. These surfaces perform no Studio database writes and
do not implicitly read a project, manuscript, selected provider, active model,
or Avatar binding.

| Operation | API | CLI | UI |
| --- | --- | --- | --- |
| Evaluate a synthetic suite | `POST /v1/quality/semantic-extraction/evaluate` with exactly `{ "suite", "thresholds"? }` | `semantic-quality evaluate SUITE [--thresholds THRESHOLDS]` | External/test tooling |
| Load the pinned self-check | `GET /v1/quality/semantic-extraction/reference` | `semantic-quality reference` | Card Reasoning Lab quality panel |
| Replay the pinned report | `POST /v1/quality/semantic-extraction/replay` with exactly `{ "report" }` | `semantic-quality replay REPORT` | Verify replay button |

The reference GET accepts no query fields or body. Evaluation requires a
closed `hapa.semantic-quality-suite.v1` classified `SYNTHETIC_PUBLIC`; an
optional threshold profile must be the closed v1 schema. The reference is a
repository-owned three-case self-check pinned to suite digest
`fe3563a7832bdcc5a7cf8e6dedf989990b2fa3cf67e0a0a9822d7cf9dae8d51d`
and report digest
`081d3f6c30ff831e22e9c09de34db07cf73183ae37eb2b1d3db4eb7544dc5a9f`.
Replay recomputes only that built-in suite; callers cannot substitute a suite
in the replay request.

Reports validate as `hapa.semantic-quality-report.v1`, include no manuscript
bodies or exact quotes, and expose deterministic metrics, coverage, issue
codes, gates, digests, and a separately labeled heuristic non-semantic
baseline. CLI evaluation exits nonzero when any gate fails. The replay envelope
must match the loaded report digest and always states
`activeModelCertified: false`. Reference PASS proves harness/fixture replay
only; it does not certify the selected provider, active model, manuscript,
production semantic reasoning, or Avatar participation. Hapa Wisdom Studio is
the origin writer of this evidence; Hapa Anvil is an optional evaluator and
consumer.

## Card Experience integrity surfaces

Every Experience operation is scoped by both project and Card. Authenticated
HTTP and local CLI adapters return the same `ExperienceStore` documents:

| Operation | API under `/v1/projects/{projectId}/cards/{cardId}/experience` | CLI |
| --- | --- | --- |
| Tail / history | `GET /tail`, `GET /` | `experience tail`, `experience list` |
| One event | `GET /events/{eventId}` | `experience get` |
| Current projection / Card health | `GET /projection`, `GET /health` | `experience projection`, `experience health` |
| Append | `POST /events` | `experience append` |
| Correct / supersede | `POST /events/{eventId}/correct`, `/supersede` | `experience correct`, `experience supersede` |
| Checkpoint | `POST /checkpoints` | `experience checkpoint` |
| Replay / recover projection | `POST /replay`, `POST /recover` | `experience replay`, `experience recover` |

Append, correct, and supersede accept the exact closed
`hapa.card-experience-append.v1` request. Route `projectId`, `cardId`, operation,
and correction target must match that request. Public mutations bind actor truth
to `human:authenticated-operator`; they cannot claim provider, model, or Avatar
participation. Provider and deterministic events are written only by their
verified internal execution paths.

Checkpoint bodies are empty. Replay and recovery accept only optional
`{"cursor": <validated checkpoint>}`. Reads reject request bodies, unknown or
repeated query fields, and cross-scope event IDs. Responses contain sealed
digests, opaque references, and provenance—not raw manuscript prose. Recovery
may replace only the derived projection; it reports `ledgerRowsChanged: 0`.

## Evidence anchor and rebase surfaces

Evidence anchors bind one exact Unicode code-point quote to a project-owned
record revision, manuscript version and snapshot, hierarchy unit, offsets, and
intersecting source chunks. The authenticated API and local JSON CLI share one
closed adapter:

| Operation | API under `/v1/projects/{projectId}/evidence-anchors` | CLI `evidence-anchor ...` |
| --- | --- | --- |
| Create / get anchor | `POST /`, `GET /{anchorId}` | `create`, `get` |
| Current projection / anchor replay | `GET /{anchorId}/current`, `/replay` | `current`, `replay` |
| Propose / get / replay rebase | `POST /{anchorId}/rebases`, `GET /{anchorId}/rebases/{rebaseId}[/replay]` | `rebase-propose`, `rebase-get`, `rebase-replay` |
| Append / get / replay review | `POST /{anchorId}/rebases/{rebaseId}/reviews`, `GET /{anchorId}/rebases/{rebaseId}/reviews/{reviewId}[/replay]` | `review-append`, `review-get`, `review-replay` |
| Verify project recovery | `GET /recover` | `recover` |

Creation, rebase, and review bodies are exact closed JSON documents; unknown or
missing fields fail before a write. Caller-supplied `actorId` is forbidden.
Creation and deterministic rebase use the internal actors
`system:evidence-anchor` and `system:evidence-anchor-rebase`; review uses the
authenticated authority `human:authenticated-operator`. Every ID is checked
against the complete project/anchor/rebase path, so cross-project or
cross-lineage identifiers return `404` without disclosing their owner.

Only anchor create/get returns its sealed exact quote. Rebase, current, and
review documents are quote-redacted public projections with `contentInline: false`;
their sealed record/projection digests remain available. Events,
replays, and recovery contain identifiers, states, counts, and digests only.
All reads reject bodies and query fields. Replay and project recovery are
read-only, and no operation mutates the evidence owner or accepted manuscript
head.

## Card topology and activation-bundle truth

The Wisdom Library displays the same two audited registries exposed to agents:

| Contract | API | CLI |
| --- | --- | --- |
| Typed 278-edge Card graph | `GET /v1/card-relationships` with optional `relation`, `sourceCardId`, and `targetCardId` filters | `card-relationships` with `--relation`, `--source-card`, and `--target-card` |
| Deadlock-free hard-gate plan | `GET /v1/card-dependency-gate?cardId=...&satisfiedCardId=...` | `card-dependency-gate id[,id] [--satisfied id,...]` |
| Source-audited activation labels | `GET /v1/activation-bundles` with optional `q` and `status` filters | `activation-bundles` with `--query` and `--status` |
| Explicit bundle retrieval | `POST /v1/activation-bundles/retrieve` | `activation-bundles --retrieve id[,id] [--role ...]` |

The current bundle result is intentionally `26 claimed / 0 verified / 3
label-only`. Asking any label-only bundle for Cards returns
`bundle_not_operational`, HTTP `409`, and an empty `cards` array. The router may
not fall back to lexical matching, dependency SCCs, or example adjacency.

Every relationship response exposes both the original untyped CSV assertion
and its provenance-bearing curator classification. Only `requires` has
`hardGate: true`; the API and CLI expose the verified depth-three DAG and all
26 reviewed reciprocal components. The Card dossier shows relation, gate,
rationale, truth label, and curator rather than presenting inferred semantics
as recovered source fact.

The dependency gate expands every request to its transitive hard-prerequisite
closure, emits prerequisite-first execution order, reports which Cards are
runnable now and which requested Cards are waiting, and keeps all five soft
relationship types retrievable but nonblocking. A cycle fails scheduling;
against the audited graph, every nonempty pending plan has a runnable leaf and
`deadlock` is always false.

## Context + Writing request

`POST /v1/runs` accepts:

```json
{
  "projectId": "project-...",
  "manuscriptVersionId": "msv-...",
  "evaluationUnitId": "chunk-...",
  "mode": "evaluate",
  "unitType": "scene",
  "developmentStage": "draft",
  "context": "Boundary context and known constraints",
  "writing": "The bounded source passage",
  "intentStatement": "Make the reader feel awe mixed with claustrophobia",
  "genreContract": "Progression fantasy",
  "protectedInvariants": ["lyrical sensory voice", "illegal skill mystery"],
  "changeBudget": "local",
  "observedSymptoms": ["The chapter does not start"],
  "cardIds": ["WLD-042", "NAR-009", "REV-023"]
}
```

If `writing` is omitted, the engine uses the requested project unit or the
first stable manuscript unit. In the current release, deterministic
`mode: "evaluate"` produces Card evidence records and a proposed Revision
Transaction only for explicit human `cardIds` that survive the Card gates. With
no explicit candidates it returns `status: "no-card"` and makes no durable
writes. In that deterministic `evaluate` response, `storyboard` is `null`; no
model or Avatar participates, no semantic verdict is claimed, and no prose is
generated or changed. Card-guided Storyboard generation is a separate verified
project operation described below.

The origin node owns two explicit semantic custody planes. The general
`schemas/semantic-output-batch.schema.json` ledger validates candidate claims,
relationships, and Card answers. The provider-backed semantic-distillation
workflow adds a bounded hierarchy-unit request, raw provider-result contract,
trusted exact-source candidate seal, and public append-only human review queue.
Neither plane can by itself prove a candidate true, accepted, canon, or produced
by an Avatar. Distillation review exposes only candidate decisions; no generic
append route can smuggle `human-asserted` or `canon-fact` status.

CLI equivalent:

```bash
python3 -m hapa_wisdom_studio run \
  --project project-... \
  --mode evaluate \
  --cards WLD-042,NAR-009,REV-023 \
  --intent "Awe mixed with claustrophobia" \
  --symptom "The chapter does not start"
```

## Semantic Card route preview

Automatic keyword or word-overlap routing is removed. The two routing paths
have deliberately different truth boundaries:

- `executionPath: "deterministic"` with one to three `cardIds` validates those
  explicit human candidates. It does not discover Cards, supply semantic
  evidence, or claim that a Card activated. Without `cardIds`, it returns
  `outcome: "no-card"` with `reasonCode: "verified-provider-required"`.
- `executionPath: "verified-provider"` without `cardIds` requires the currently
  selected provider/model to have matching, unexpired Card-protocol and
  semantic-router-v2 canaries. It sends the bounded Context + Writing snapshot
  and all 160 Card revisions to the provider, then allows zero to three semantic
  nominations.

The provider must return one exact source quote for every nominated Card. Each
quote must occur exactly once in the routed source; the trusted
adapter, not the provider, derives offsets, hashes, and source bindings. It then
accounts for the entire catalog: the sealed route always has 160 decisions,
split between zero to three `selected` and 157 to 160 `rejected` Cards.

Every nomination passes evidence, source-declared scope and development-stage,
typed `requires`, Sentinel eligibility, operational activation-bundle
membership, and proposal-only authority gates. Empty Card `unitTypes` or
`stages` are `undetermined` and nonblocking, not inferred from tags or treated
as universal declarations. A failed hard gate demotes the nomination to a
rejection. An unresolved bundle fails closed to `No Card` with no fallback.

The same read-only preview is available everywhere:

| UI | API | CLI |
| --- | --- | --- |
| Card Lab **Preview Card route** action and full selected/rejected/gate inspector | Authenticated `POST /v1/card-routes/preview` | `route-preview` |

Verified-provider request:

```json
{
  "projectId": "project-...",
  "manuscriptVersionId": "msv-...",
  "evaluationUnitId": "chunk-...",
  "executionPath": "verified-provider",
  "unitType": "scene",
  "developmentStage": "draft",
  "context": "Boundary context and known constraints",
  "writing": "The bounded source passage",
  "intentStatement": "Make the reader feel awe mixed with claustrophobia",
  "protectedInvariants": ["lyrical sensory voice"],
  "observedSymptoms": ["The chapter does not start"],
  "satisfiedCardIds": [],
  "activationBundleIds": []
}
```

CLI equivalent:

```bash
python3 -m hapa_wisdom_studio route-preview \
  --project project-... \
  --writing "The bounded source passage" \
  --context "Boundary context and known constraints" \
  --unit-type scene \
  --stage draft \
  --protected-invariant "lyrical sensory voice" \
  --execution-path verified-provider \
  --verify-provider
```

The provider-facing request, trusted expanded result, and sealed public route
are respectively defined by:

- `schemas/semantic-card-router-request.schema.json`
  (`hapa.semantic-card-router-request.v1`);
- `schemas/semantic-card-router-result.schema.json`
  (`hapa.semantic-card-router-result.v1`);
- `schemas/semantic-card-route.schema.json`
  (`hapa.semantic-card-route.v1`).

The route is proposal-only. `participantType: "provider-model"` records model
participation but never Avatar identity; `avatarParticipation` remains
`"not-invoked"`. Preview creates no database records, even when Cards are
selected. Any `No Card` result also creates no run, Card Experience, Revision
Transaction, Proposal, accepted-head update, or external mutation.

## Readiness and run modes

The server is authoritative for execution readiness. It reports
`deterministic`, `provider-ready`, `degraded`, or `unavailable` and describes
availability per operation and per mode. A provider is `provider-ready` only
after a compatible adapter passes a bounded structured-inference canary. Merely
configuring a provider URL, finding an open port, or receiving a health response
does not satisfy that gate.

Readiness is available through all three interfaces:

| UI | API | CLI |
| --- | --- | --- |
| Persistent AI readiness banner and disabled mode controls | Authenticated `GET /v1/readiness`; also embedded in `GET /health` and authenticated `GET /capabilities` | `status`, `readiness`, and `capabilities` |

The current built-in execution matrix remains:

| Operation or mode | Current availability | Truth boundary |
| --- | --- | --- |
| Semantic Card route preview | Verified-provider path is available only with a current canary; deterministic path only validates explicit candidates or returns `No Card` | Provider sees all 160 Cards; route selects zero to three, accounts for every Card, and writes nothing |
| `evaluate` | Available | Explicit deterministic candidates produce an evidence brief; a current verified-provider choice can execute and seal the real Card protocol |
| Semantic distillation | Available only when the selected production provider/model also passes the distinct current `hapa.semantic-distillation-canary.v1` contract | One bounded hierarchy unit becomes exact-source sealed candidates in a human review queue; provider participation is recorded, Avatar and canon participation are not |
| All-Card answer coverage | Available only when `operations.cardAnswerCoverage` passes its distinct current canary | Exactly 160 current Card revisions receive evidence-conditioned provider hypotheses in one atomic append; no canon, manuscript, external, or Avatar mutation |
| Card-guided `storyboard` | Available only when `operations.storyboardGeneration` passes its distinct current canary | Provider-model output becomes proposed Storyboard, Scene Card, and Beat artifacts with exact provenance, explicit unknowns, causal structure, and separate alternatives |
| Bounded Writer generation | Available only when `operations.writerGeneration` passes its distinct current canary and the request binds an accepted Card transaction plus exact current prose-only Patch Preview | Provider-model replacements are trusted only inside numbered spans; host reconstruction proves scope and verbatim guards, then appends inert peer branches with no Avatar, state, canon, merge, or accepted-head authority |
| Durable Storyboard workspace | Available | Human-authored and verified-provider-generated artifacts share sealed append-only revisions and never move accepted prose by themselves |
| Agent Registry identity discovery | Available when enabled and locally authenticated; otherwise reports disabled/offline | Resolves public identity and eligibility only; never execution or mutation authority |
| Hermes Avatar executor | Available only for explicit bindings that pass the current hardened-profile probe | Registry identity plus role binds to one dedicated no-MCP profile; only a completed, provider-contract-validated, sealed result becomes verified participation |
| Card Lab `enhance`, `recommend`, `generate`, `update`, `comparative`, `retrospective` | Unavailable | These generic run modes remain distinct from bounded Writer generation; unconstrained generation, broader rewriting, blind comparison, and Experience synthesis are not unlocked by another canary |

Unavailable HTTP run requests are rejected before creating a run, Revision
Transaction, Proposal, or Card Experience record:

```json
{
  "ok": false,
  "code": "mode_unavailable",
  "mode": "generate",
  "modeReadiness": {
    "available": false,
    "state": "unavailable"
  },
  "readiness": {
    "schemaVersion": "hapa.ai-readiness.v1"
  }
}
```

The HTTP status is `409 Conflict`. The CLI emits a JSON error and exits nonzero
for the same unsupported request.

## Agent Registry identity discovery

The Studio implements a read-only client for the owning
`hapa-agent-registry-node` contract. Its public surfaces are:

| Purpose | Authenticated Studio API | CLI |
| --- | --- | --- |
| Inspect configured/online/offline/disabled state | `GET /v1/agent-registry` | `agent-registry status` |
| List normalized public Registry records | `GET /v1/agent-registry/agents` | `agent-registry list` |
| Resolve one exact actor for one logical seat | `POST /v1/agent-registry/resolve` | `agent-registry resolve AGENT_ID --role ROLE [--capability ID ...]` |

Resolution accepts a closed request:

```json
{
  "agentId": "agent-wisdom-editor",
  "role": "continuity-sentinel",
  "requiredCapabilities": ["capability-id-from-registry"]
}
```

`agentId` and `role` are deliberately separate. The Registry proves the stable
actor record; the Studio assigns the logical role for this run. A role template
without an explicit Registry ID remains unresolved, and one Registry actor may
be considered for different roles without conflating identity with function.

An exact active record that advertises every required public capability returns
`hapa.resolved-actor.v1` with `resolved: true`, the matching `actorId`, the
separately requested `role`, public capability/action/artifact types, Avatar
status, and Registry `endpoint`, `service`, `version`, `contract`, `checkedAt`,
and `recordDigest`. `allowedAuthorities` is exactly `["discovery"]`,
`authorityBoundary` is `capability-advertisement-only`, and
`participationStatus` is `eligible-not-invoked`. This is eligibility evidence,
not an invocation, provider session, literary judgment, or permission to mutate
the manuscript, Cards, canon, filesystem, terminal, or another service.

Runs may include a roster binding such as:

```json
{
  "actorId": "role-template:continuity-seat",
  "registryAgentId": "agent-wisdom-editor",
  "role": "continuity-sentinel",
  "requiredCapabilities": ["capability-id-from-registry"]
}
```

The stored Analysis Run keeps that `roleBinding` beside its immutable
`registryResolution`. It may record a resolved actor as eligible while the
execution record still has `participants: []` and
`avatarParticipation: "not-invoked"`. Deterministic Card Experience remains
attributed to the deterministic engine; discovery never impersonates the
Registry actor.

Configuration is local and server-side:

```bash
export HAPA_WISDOM_STUDIO_AGENT_REGISTRY_URL=http://127.0.0.1:8737
export HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN_FILE="$HOME/.hapa/agent-registry.token"
```

The token file is operator-controlled local state and should be readable only
by that operator. The client also accepts `HAPA_AGENT_REGISTRY_TOKEN` or
`HAPA_WISDOM_STUDIO_AGENT_REGISTRY_TOKEN` from the process environment and can
be intentionally disabled with
`HAPA_WISDOM_STUDIO_AGENT_REGISTRY_ENABLED=0`. Credentials are never accepted
in URLs or returned in public documents/errors. The endpoint must be a
credential-free loopback HTTP(S) origin without a path, query, or fragment.

When disabled, missing credentials, offline, authentication-failed,
incompatible, malformed/private, inactive, identity-substituted, or missing a
required capability, the client fails closed. Status remains explicitly
`disabled` or `offline`; lists are empty; resolution has `resolved: false`,
`actorId: null`, no execution authority, `not-participating`, and a stable safe
reason. It never silently substitutes a role template or claims Avatar
participation. The machine documents are
`schemas/agent-registry-client.schema.json`,
`schemas/agent-registry-list.schema.json`, and
`schemas/resolved-actor.schema.json`.

## Hermes Avatar executor

The executor is a separate authority boundary after Registry discovery. An
exact `hapa.resolved-actor.v1` result establishes eligibility only. Before any
Avatar invocation, the operator must append a binding from that stable Registry
identity plus one logical Studio role to one dedicated Hermes API-server
profile, expected model, and concrete provider/model versions. The Card Lab
shows the same unprobed/available/unavailable status and offers an explicit
runtime check; it does not infer a binding from a role template.

All routes below are authenticated Studio routes:

| Purpose | Studio API | CLI |
| --- | --- | --- |
| Inspect bindings without network work, or explicitly probe them | `GET /v1/avatar-executor`; add `?probe=true` to contact Hermes | `avatar-executor status [--probe]` |
| List current binding revisions | `GET /v1/avatar-executor/bindings` | `avatar-executor bindings` |
| Resolve the Registry actor and append a binding | `POST /v1/avatar-executor/bindings` | `avatar-executor bind AGENT_ID --role ROLE --profile PROFILE --capability ID --provider-version VERSION --model-version VERSION --profile-attestation JSON_OR_PATH` |
| Disable without deleting history | — | `avatar-executor disable AGENT_ID --role ROLE` |
| Start one bounded job | `POST /v1/avatar-executor/jobs` | `avatar-executor start REQUEST_JSON_OR_PATH [--timeout SECONDS] [--fallback-policy none|explicit-only]` |
| Inspect status or full stored history | `GET /v1/avatar-executor/jobs/{jobId}[?history=true]` | `avatar-executor show JOB_ID [--history]` |
| Read stored events as JSON or SSE | `GET /v1/avatar-executor/jobs/{jobId}/events[?after=N][&format=sse]` | `avatar-executor events JOB_ID [--after N]` |
| Ingest the remote Hermes SSE stream | `POST /v1/avatar-executor/jobs/{jobId}/sync-events` | `avatar-executor sync-events JOB_ID [--timeout SECONDS]` |
| Refresh remote status, enforce timeout, and seal completed output | `POST /v1/avatar-executor/jobs/{jobId}/refresh` | `avatar-executor refresh JOB_ID` |
| Resolve a pending human approval | `POST /v1/avatar-executor/jobs/{jobId}/approval` with `choice: "once"|"deny"` | `avatar-executor approve JOB_ID once|deny` |
| Stop a confirmed remote run | `POST /v1/avatar-executor/jobs/{jobId}/cancel` | `avatar-executor cancel JOB_ID` |
| Verify event/output digest continuity without writing | `GET /v1/avatar-executor/jobs/{jobId}/replay` | `avatar-executor replay JOB_ID` |

A binding request uses the Registry's public capability as an exact eligibility
gate:

```json
{
  "agentId": "agent-wisdom-editor",
  "role": "continuity-sentinel",
  "capabilityId": "capability-id-from-registry",
  "profileId": "wisdom-continuity",
  "endpoint": "http://127.0.0.1:8642",
  "expectedModelId": "model-id",
  "providerVersion": "0.17.0",
  "modelVersion": "model-artifact-version",
  "allowedToolsets": [],
  "profileAttestation": {
    "dedicatedProfile": true,
    "noMcp": true,
    "pluginSuppression": "verified",
    "configurationDigest": "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
  }
}
```

The example digest is only shape-valid; replace it with the SHA-256 digest of
the actual hardened profile configuration.

The endpoint must be a credential-free HTTP loopback origin and redirects are
disabled. Hermes bearer authentication stays server-side in
`HAPA_WISDOM_STUDIO_HERMES_TOKEN` or the operator-controlled file named by
`HAPA_WISDOM_STUDIO_HERMES_TOKEN_FILE`; public results expose only whether auth
is configured. A probe requires Hermes health plus authenticated capabilities,
models, and effective toolsets. It verifies the complete run/status/SSE/stop/
approval lifecycle, exact bound profile/model identity, and that every enabled
toolset is allowed by the binding.

Authority is deny-by-default. Every built-in writing role starts with an empty
toolset allowlist. The only opt-in toolsets accepted by the Studio are the
read-only `clarify` and `session_search`; terminal, filesystem, file, browser,
web, code execution, delegation, MCP, image, speech, and external mutation are
forbidden. A profile attestation must have exactly the four fields shown above.
Missing credentials, an offline endpoint, a disabled/unattested profile, a
profile/model mismatch, absent lifecycle features, or excess effective toolsets
fails closed before remote submission.

`POST /v1/avatar-executor/jobs` wraps a complete
`hapa.avatar-provider-request.v1` as `request`, with optional `timeoutSeconds`,
`fallbackPolicy`, and `actorId`. The request identity must match the active
Registry-ID-and-role binding and its executor profile. The Studio submits one
Hermes `/v1/runs` request with a stable project/base-version/mode/role session
identity, then projects job state exclusively from append-only events:
`queued`, `running`, `waiting-for-approval`, `cancel-requested`, `completed`,
`failed`, `cancelled`, or `timed-out`.

Remote SSE events must match a closed, bounded public event contract before any
part of the batch enters the digest-linked job ledger. For
`reasoning.available`, only run/time/availability metadata and
`contentPersisted: false` are retained; chain-of-thought content is discarded.
Unknown, malformed, oversized, secret-keyed, cross-run, or unauthorized-tool
events append only a body-free digest receipt, fail the job, and request an
authority-gated stop. The receipt explicitly leaves prior remote side effects
`unknown` because the remote run had already started.
Approval is deliberately human-bounded: only `once` and `deny` are accepted,
and persistent/session-wide approval is rejected. Cancellation calls the
confirmed remote run's stop endpoint. A refresh after `timeoutAt` attempts the
same stop and appends a terminal timeout even when Hermes is no longer
reachable.

When Hermes reports completion, the Studio still does not claim Avatar
participation. Trusted code rechecks the accepted manuscript head, normalizes
and proves exact source anchors, compares reported tool use with the request
allowlist, stamps concrete execution provenance and proposal-only authority,
and validates the closed `hapa.avatar-provider-response.v1` contract. Only
after one immutable output and its digest are written does the completion event
record `avatarParticipation: "verified-executed"`. Malformed, fabricated,
stale, mutation-claiming, or policy-violating output records
`invoked-output-rejected` and a failed job instead. Running, failed, cancelled,
and timed-out jobs never count as participation.

Bindings, jobs, events, and sealed outputs cannot be updated or deleted. Events
form a parent-digest chain and the output has its own response digest; replay is
read-only. `fallbackPolicy` is recorded as `none` or `explicit-only`, but the
executor never launches a silent substitute. An operator may choose another
path only through a separate explicit action.

The machine contracts are `schemas/avatar-executor-binding.schema.json` and
`schemas/avatar-executor-job.schema.json`; the sealed nested request/response
contracts remain `schemas/avatar-provider-request.schema.json` and
`schemas/avatar-provider-response.schema.json`.

## Observable Avatar Councils

The Council plane groups one to three already-recorded executor jobs without
performing any runtime action. Its UI, API, and CLI all consume the same durable
projection, so failed and incomplete seats, provider identity, observed
duration, exact Tool Authority decisions, independent output seals, and literal
Card-position dissent stay visible everywhere.

| Purpose | Studio API | CLI |
| --- | --- | --- |
| List observable Councils | `GET /v1/avatar-councils[?projectId=...&limit=...]` | `avatar-council list [--project-id ID] [--limit N]` |
| Create a Council over existing jobs | `POST /v1/avatar-councils` with only `jobIds` | `avatar-council create JOB_ID [JOB_ID ...]` |
| Inspect the ordered roster | `GET /v1/avatar-councils/{councilId}` | `avatar-council show COUNCIL_ID` |
| Seal independently verified results | `POST /v1/avatar-councils/{councilId}/seal` with `{}` | `avatar-council seal COUNCIL_ID` |
| Verify the Council/event/result digests | `GET /v1/avatar-councils/{councilId}/replay` | `avatar-council replay COUNCIL_ID` |
| Inspect fail-closed recovery choices and attempt lineage | `GET /v1/avatar-councils/{councilId}/recovery` | `avatar-council recovery COUNCIL_ID` |
| Link already-recorded replacement jobs | `POST /v1/avatar-councils/{councilId}/recovery/retry` | `avatar-council retry COUNCIL_ID --expected-parent-projection-digest DIGEST --idempotency-key KEY --replacement SEAT_ID=JOB_ID` |
| Replay recovery integrity without writing | `GET /v1/avatar-councils/{councilId}/recovery/replay` | `avatar-council recovery-replay COUNCIL_ID` |
| Finish interrupted local successor materialization | `POST /v1/avatar-councils/{councilId}/recovery/recover` with `{}` | `avatar-council recover COUNCIL_ID` |

Creation enforces an ordered three-Card maximum and separation of Registry
actor, logical writing role, Card role, job, invocation, and result. Creation
and sealing each require a separate default-deny `propose/avatar-execution`
Tool Authority decision. Sealing fails unless every seat independently
revalidates as `verified-executed`, every result digest is unique, and the
accepted head is stable. No partial result is accepted or silently preferred.

The Card Lab Council roster is read-only. It has no control for binding,
probing, starting, approving, cancelling, applying, merging, or promoting
results. The machine contracts are `schemas/avatar-council-create-request.schema.json`,
`schemas/avatar-council-seal-request.schema.json`,
`schemas/avatar-council.schema.json`, `schemas/avatar-council-list.schema.json`,
and `schemas/avatar-council-replay.schema.json`. Synthetic lifecycle tests
prove only the contract; real Avatar participation remains operator-gated and
unverified until live authorization and evidence exist.

Recovery is a separate local append-only plane. It is available only after all
original seats are terminal and accepts one exact existing replacement job for
every incomplete seat. It preserves the original Card, actor, capability,
Context, mode, and accepted base, rejects prior-attempt reuse and successor
forks, and creates a separate Council that still needs its own complete seal.
The UI exposes wait, audit-only preservation, separate cancellation, retry, and
successor choices without contacting Hermes. Replay is read-only; restart
recovery can only complete a previously persisted local successor command.
Neither path writes Experience, Story state, canon, or the accepted head. See
`docs/AVATAR_COUNCIL_RECOVERY.md` and the four
`schemas/avatar-council-recovery*.schema.json` / retry-request contracts.

## Provider-neutral Avatar contract

The authenticated `GET /v1/provider-contract` endpoint and the CLI
`provider-contract` command expose `hapa.avatar-provider-contract.v1`. The
machine schemas are `schemas/avatar-provider-request.schema.json` and
`schemas/avatar-provider-response.schema.json`.

The request keeps three concerns separate:

- `identity.registryAgentId` is a resolved stable identity owned by Hapa Agent
  Registry. `identity.registryBinding` seals the registry node, event sequence,
  record digest, and advertised capability/version. A `role-template:*` value
  is rejected.
- `identity.executorProfileId` selects a constrained provider/Hermes execution
  profile; it does not grant identity or authority.
- `authority` is always `proposal-only`, with accepted-head writes, canon
  promotion, and external mutation forbidden.

A completed sealed response must contain source-anchored `evidence`, explicit
`counterevidence`, applicability rationale, one literal Card `score` anchor,
bounded `confidence`, alternatives, one unit-bounded `action`, `preserve`
invariants plus a preserve note, a `successTest`, and a one-to-one check of every
Card guardrail. The model-facing result contains semantic judgments and exact
quotes only. The trusted adapter proves each quote occurs uniquely in the
immutable source and mechanically stamps its offsets/digests, the selected Card
anchor text, exact guardrail text, unit target, boundedness, and protected
invariants. The adapter also stamps `executionProvenance`: provider, adapter,
model and concrete versions, prompt-template version/digest, tool-policy
version/digest, and every read-only tool/version/invocation count. Validation
fails closed if a quote is absent or ambiguous, the model attempts to supply
mechanical fields, identities or base-head digests drift, an unallowlisted tool
is reported, provenance versions change, mutation is claimed, or extra fields
try to bypass the proposal boundary.

Immediately after inference, the executor re-reads the current canary and binds
its provider, model, adapter, versions, probe identity, response digest,
eligibility flags, and expiry to the invocation. Runtime drift or canary expiry
is a zero-write `provider_verification_mismatch`. A sealed record is accepted
only after an independent closed-shape replay validates source digests/counts,
Card and unit identities, no-Avatar constants, the reconstructed provider
response digest, and the final record digest.

The contract is now enforced by the provider runtime. Model output supplies only
the semantic portion of the reasoning result and verbatim quotes; the trusted
adapter derives mechanical source/policy fields and stamps identity bindings,
provider, adapter, model, prompt and tool versions, timestamps, and no-mutation
authority before validating the complete response. A valid standalone provider
response is still only a proposal hypothesis; the writing engine claims model
participation only when that response is embedded in a sealed Card protocol
run. Neither path converts Agent Registry eligibility into an Avatar
participation claim.

## Provider runtime

All provider status documents are sanitized and server-owned. `GET
/v1/providers` performs no network work; it returns configured, reachable,
compatible, and verified as separate facts. The browser exposes the same
registry as staged status plus provider/model selectors. “Check connection”
runs compatibility discovery. “Verify for Studio” is an explicit canary because
local model loading can consume substantial compute.

| UI | API | CLI |
| --- | --- | --- |
| Provider and model selectors, four-stage status, explicit check and verify actions | `GET /v1/providers`, `GET /v1/providers/{id}`, `POST /v1/providers/{id}/probe`, `PUT /v1/provider-selection` | `providers list`, `providers show`, `providers probe`, `providers select` |

Probe bodies use `depth: "reachability"`, `"compatibility"`, or `"canary"`
and may include `modelId`. Failed probes return a completed probe document with
a stable safe `reasonCode`; they never return raw provider bodies, headers,
credentials, or exceptions. Invocation uses the full
`hapa.avatar-provider-request.v1` request and seals a validated
`hapa.avatar-provider-response.v1` plus configuration and response digests.

A `canary` probe checks distinct capabilities against the same concrete
provider/adapter/model artifacts. Card-protocol and semantic-router verification
may succeed independently of semantic distillation. Distillation is marked
ready only when `hapa.semantic-distillation-canary.v1` also returns the required
supported causal finding from its fixed bounded fixture, passes the closed raw
provider-result schema, survives trusted exact-quote sealing, and replays to a
stable digest. The probe retains separate distillation request, prompt,
response, sealed-batch, and verification digests. If that sub-canary fails,
Card routing/evaluation may remain verified while semantic distillation reports
its own safe reason code and remains unavailable.

The same probe records two more independent gates. `cardAnswerCoverage` uses
`hapa.card-answer-canary.v1` and must demonstrate `supported`, `conflicting`,
`insufficient-evidence`, and `not-applicable` against a fixed four-Card fixture,
with exact unique citations, no tools, and complete current-revision bindings.
`storyboardGeneration` uses `hapa.card-guided-storyboard-canary.v1` and must
produce at least two meaningful causally connected Beats, exact unique source
citations, semantic-candidate and Card-protocol provenance, and separate
alternatives. Each gate retains its own request, prompt, response, sealed-result,
and aggregate verification digests. A valid routing, Card-protocol, distillation,
Card-answer, or Storyboard result never substitutes for another gate, and drift
or TTL expiry disables only the affected capability.

Built-in providers:

- `ollama-local`: loopback native `/api/version`, `/api/tags`, and `/api/chat`
  with JSON-schema structured output. Provider and model versions come from the
  runtime version and full model digest.
- `hapa-llada-local`: loopback Hapa LLaDA health/capabilities/models/completions.
  Because that API does not expose build or artifact digests, the operator must
  supply `HAPA_WISDOM_STUDIO_LLADA_PROVIDER_VERSION` and
  `HAPA_WISDOM_STUDIO_LLADA_MODEL_VERSION`; credentials remain server-side in
  `HAPA_LLADA_NODE_TOKEN`.
- `fake-test`: disabled by default, test-only, synthetic, and never eligible to
  become the production selection or unlock semantic modes.

Provider endpoints reject embedded credentials, query strings, fragments,
redirects, and non-loopback origins unless the operator explicitly enables a
remote allowlist. Transport calls use bounded timeouts and response sizes and
fail closed on malformed JSON, model/version drift, secret echo, fabricated
source anchors, or contract mismatch. No adapter receives the Studio database,
browser session, or Studio write credential.

## Sealed Card protocol execution

The Card Lab exposes an explicit Reasoning choice. `deterministic` validates
only explicit human Card candidates and prepares the existing handoff for those
that pass; it never auto-routes from words. `verified-provider` requires the
selected provider/model to have a current matching canary, then runs each routed
Card independently and atomically seals the Council only after all results pass.

| UI | API | CLI |
| --- | --- | --- |
| Reasoning selector and full score/evidence/action/preserve/success/guardrail record | `POST /v1/runs` with `executionPath: "verified-provider"`; `GET /v1/runs/{id}` | `run --execution-path verified-provider --verify-provider`; `run-show` |

`--verify-provider` is explicit because CLI invocations do not trust a canary
from another process. API/browser verification is kept in the running server
and expires after its bounded TTL. The canonical sealed record is
`hapa.card-protocol-run.v1` in `schemas/card-protocol-run.schema.json`.

The trusted executor rechecks exact evidence and counterevidence quotes, current
accepted head, literal Card score anchor, action target, guardrail coverage,
provider/model/prompt/tool provenance, and proposal-only authority. Provider or
Card 2/3 failure creates no partial run, Card Experience, Revision Transaction,
or Proposal. `participantType: provider-model` and
`avatarParticipation: not-invoked` preserve the Avatar boundary.

## Project and manuscript operations

| UI | API | CLI |
| --- | --- | --- |
| Create studio | `POST /v1/projects` | `project create` |
| List studios | `GET /v1/projects` | `project list` |
| Amend Constitution | `POST /v1/projects/{id}/constitution` | planned explicit command |
| Import writing | `POST /v1/projects/{id}/ingest` | `ingest` |
| Inspect source boundaries | `GET /v1/projects/{id}/hierarchy?version=&history=1` | `hierarchy --version ... --history` |
| Append split/merge correction | `POST /v1/projects/{id}/hierarchy-corrections` | `hierarchy-correct split\|merge` |
| Extract heuristic source-labeled baseline | `POST /v1/projects/{id}/distill` | `distill` |
| Plan bounded semantic units | `GET /v1/projects/{id}/semantic-distillation-plan?unitType=scene` | `semantic-distill-plan --unit-type scene` |
| Run verified semantic extraction | `POST /v1/projects/{id}/semantic-distillations` | `semantic-distill-run [--unit ID] [--verify-provider]` |
| List/filter semantic review queue | `GET /v1/projects/{id}/semantic-candidates` | `semantic-candidates` |
| Inspect one candidate | `GET /v1/projects/{id}/semantic-candidates/{revisionId}` | `semantic-candidate-show` |
| Append candidate review | `POST /v1/projects/{id}/semantic-candidates/{revisionId}/review` | `semantic-candidate-review` |
| Inspect/replay a sealed batch | `GET /v1/projects/{id}/semantic-distillation-batches/{batchId}` / `POST .../{batchId}/replay` | `semantic-distillation-replay` |
| Verify semantic store lineage | `POST /v1/projects/{id}/semantic-distillations/recover` | `semantic-distillation-recover` |
| Review all Story Object, relationship, and Card-answer candidates | `GET\|POST /v1/projects/{id}/semantic-review` | `semantic-review queue\|append` |
| Replay/recover cross-object review lineage | `GET /v1/projects/{id}/semantic-review/{reviewId}/replay` / `GET .../semantic-review/recover` | `semantic-review replay\|recover` |
| Plan exact 160-Card coverage | `POST /v1/projects/{id}/card-answer-plan` | `card-answer-plan` |
| Run/read exact 160-Card coverage | `POST /v1/projects/{id}/card-answers`; `GET /v1/projects/{id}/card-answers` | `card-answer-run` / `card-answer-coverage` |
| Discover Storyboard-generation inputs | `GET /v1/projects/{id}/storyboard-generation-inputs` | `storyboard-generation-inputs` |
| Generate proposed Card-guided artifacts | `POST /v1/projects/{id}/storyboard-generations` | `storyboard-generate` |
| Manuscript view | `GET /v1/projects/{id}/manuscript` | `workspace` plus planned `manuscript` |
| Story projections | `GET /v1/projects/{id}/story-objects` | `story-objects` |
| Create durable Storyboard/Scene Card/Beat | `POST /v1/projects/{id}/story-artifacts` | `story-artifact-create` |
| List/filter planning artifacts | `GET /v1/projects/{id}/story-artifacts` | `story-artifact-list` |
| Inspect an artifact/revision chain | `GET /v1/projects/{id}/story-artifacts/{artifactId}?revision=&history=1` | `story-artifact-show` |
| Append a guarded planning revision | `POST /v1/projects/{id}/story-artifacts/{artifactId}/revisions` | `story-artifact-revise` |
| Verify/rebuild planning heads | `POST /v1/projects/{id}/story-artifacts/recover` | `story-artifact-recover` / `story-artifact-rebuild` |
| Heuristic baseline Wisdom answers | `GET /v1/projects/{id}/answers` | `answers` |

The hierarchy manifest parses every import into book, part, chapter, scene,
beat, and sentence-span boundaries. Unit IDs are content/ancestry derived and
survive an unchanged re-import even when the source filename changes. A split
or merge never edits the base manifest: it appends a correction with a strict
parent, before/after projection digests, superseded IDs, and replacement units.
Inspection replays and verifies the complete correction chain. Existing
pre-hierarchy manuscripts receive one idempotent append-only base manifest the
first time this resource is inspected.

## Semantic distillation and review

The Semantic Distillation UI is a separate author-facing workspace. **Plan at**
chooses book, part, chapter, scene, beat, or span scale. **Bounded manuscript
unit** displays the stable eligible units and word counts. **Distill selected
unit with verified provider** runs one real provider invocation; **Show
candidates** filters the queue across entity, relationship, causal, chronology,
reader-effect, and world-system findings. **Refresh review queue**, **Verify
batch replay**, and **Verify stored lineage** are explicit controls. Every
candidate shows its evidence state, confidence, subject/predicate/object, exact
scope/evidence/counterevidence quotations and manuscript offsets, evidence gap,
runtime versions, and review history.

Planning never calls a provider and never writes. The request is:

```text
GET /v1/projects/{projectId}/semantic-distillation-plan
  ?unitType=scene&version={optionalManuscriptVersionId}
```

The response contains the hierarchy manifest/projection identity, the
24,000-character limit, and eligible units. If a preferred scene does not exist,
scene planning may consider chapter/book units. When any preferred unit exceeds
the limit, planning substitutes its bounded Beat descendants, or bounded Span
descendants when it has no Beats. This is structural decomposition only: there
is no semantic, deterministic, or heuristic result fallback.

Running one selected unit accepts a closed body:

```json
{
  "hierarchyUnitId": "hierarchy-unit-...",
  "manuscriptVersionId": "manuscript-version-...",
  "unitType": "scene"
}
```

The server requires a still-current distinct semantic-distillation canary,
builds a closed `hapa.semantic-distillation-request.v1`, invokes exactly the
verified provider/model, rechecks the canary and concrete runtime versions after
inference, seals raw quotes, and atomically appends the resulting candidate
batch. The response names the participating provider, model, adapter,
invocation, provider candidate count, sealed candidate count, quarantined
candidate count, and `avatarParticipation: "not-invoked"`; its
review queue and canon fields remain separate.

Quote grounding is fail-closed per candidate. If a structurally valid provider
candidate contains an absent or multiply occurring quote, the service does not
normalize, fuzzy-match, repair, or retry that text into evidence. It seals exact
peers and appends them atomically with a body-free `candidateAudit`; if every
candidate fails, it appends an audit-only batch with zero review candidates.
The audit retains candidate/quote digests, field roles, `fabricated_quote` or
`ambiguous_quote`, counts, and explicit `rawQuotePromoted: false` /
`trustedAnchorCreated: false` facts. The untrusted raw provider result remains
inside the immutable batch input for deterministic replay, never in a trusted
anchor or review candidate. The strict canary sealer does not use quarantine,
so an invalid canary still revokes semantic-distillation readiness.

CLI parity:

```bash
python3 -m hapa_wisdom_studio semantic-distill-plan project-... \
  --unit-type scene
python3 -m hapa_wisdom_studio semantic-distill-run project-... \
  --unit hierarchy-unit-... --verify-provider
```

`--verify-provider` runs the selected provider's full canary probe in that CLI
process. Card/routing success alone is insufficient; the command still fails
closed unless the semantic-distillation sub-canary passes.

The review queue accepts `kind`, `reviewStatus`, `version`, `unitId`,
`allVersions`, `history`, and `limit` query filters. CLI equivalents are
`--kind`, `--review-status`, `--version`, `--unit`, `--all-versions`,
`--history`, and `--limit`. Each review request supplies one of
`confirm-candidate`, `reject`, `defer`, or `needs-revision`, a nonempty rationale,
and the current parent decision (or `null` for the first decision):

```json
{
  "decision": "confirm-candidate",
  "rationale": "The sealed causal quotation directly supports this reading.",
  "expectedDecisionId": null
}
```

The UI labels the first choice **Confirm as candidate**, never “make canon.” A
confirmation projects `confirmed-candidate-not-canon`. Later decisions must
name the latest `expectedDecisionId`; a stale reviewer receives HTTP `409` and
`code: "stale_semantic_candidate_review"`, and nothing is appended. Every
decision creates a lineage event while leaving the canon and accepted
manuscript unchanged.

`POST .../semantic-distillation-batches/{batchId}/replay` revalidates one sealed
batch against its stored hierarchy unit and source. `POST
.../semantic-distillations/recover` verifies all batch digests, candidate
projections, exact source bindings, and linear review chains. Both are read-only;
semantic recovery reports `repairAvailable: false` and `writePerformed: false`.

The contracts are
`schemas/semantic-distillation-request.schema.json`,
`schemas/semantic-distillation-provider-result.schema.json`, and
`schemas/semantic-distillation-candidate-batch.schema.json`.

### Incremental semantic distillation and UI handoff contract

The incremental surface updates the semantic projection for one immutable
target manuscript version without re-running unchanged, replay-verified units.
It uses these authenticated, closed routes:

| Purpose | Method and path | Exact input |
| --- | --- | --- |
| Preview bounded work | `GET /v1/projects/{projectId}/semantic-distillation-incremental-plan` | Empty body; query allows only `version`, `baseVersion`, `unitType` |
| Append one atomic run | `POST /v1/projects/{projectId}/semantic-distillation-incremental-runs` | `{ "manuscriptVersionId"?, "baseManuscriptVersionId"?, "unitType"?, "actorId"? }` |
| Read body-free run status | `GET /v1/projects/{projectId}/semantic-distillation-incremental-runs/{runId}` | Empty body and no query |
| Replay one sealed run | `POST /v1/projects/{projectId}/semantic-distillation-incremental-runs/{runId}/replay` | `{ "actorId"? }` only |
| Recover all project runs | `POST /v1/projects/{projectId}/semantic-distillation-incremental-runs/recover` | `{ "actorId"? }` only |

The browser Distill view implements this route set as one labelled Incremental
Distillation panel. **Preview incremental work** is a read-only GET and displays
the complete response-ordered plan. **Run explicit incremental distillation**
is a separate disabled-by-default action that becomes available only for the
active project, a displayed valid plan, and a current semantic-distillation
provider verification. The current session's sealed run ID enables body-free
status and replay actions; project recovery is independently available as a
read-only integrity check. No page load, refresh, filter change, or plan preview
invokes the run POST.

`unitType` is exactly one of `book`, `part`, `chapter`, `scene`, `beat`, or
`span`; it defaults to `scene`. If `version`/`manuscriptVersionId` is omitted,
the current immutable manuscript version is the target. If the base is omitted,
the target's parent is used. An explicit base must be an ancestor. Unknown or
repeated fields and nonempty GET bodies return HTTP 400. All routes use normal
API authentication; browser POSTs also require the settled same-origin session
and CSRF proof. Run POSTs are in the expensive-mutation rate class. Status,
plan, replay, and recovery return IDs, offsets, counts, digests, and lineage but
never manuscript text or a raw provider result.

The plan response is `hapa.semantic-distillation-incremental-plan.v1`. The UI
must bind these exact fields:

- identity: `planId`, `planDigest`, `baseManuscriptVersionId`,
  `targetManuscriptVersionId`, and `requestedUnitType`;
- summary tiles: `summary.eligibleUnitCount`, `reusedUnitCount`,
  `recomputedUnitCount`, `providerInvocationUpperBound`,
  `recomputedCharacterCount`, `totalCharacterCount`, and
  `boundedWorkFraction`;
- unit rows, in response order: `targetUnit.unitId`, `title`, `unitType`,
  `wordCount`, `unitDigest`, `neighborhoodDigest`, plus `action` and
  `reasonCode`;
- read-only preview truth: `authority.writePerformed`,
  `providerInvocationPerformed`, `acceptedHeadMutation`, and `canonLayer`.

The run response is `hapa.semantic-distillation-incremental-run.v1`. Add run
summary fields `providerInvocationCount`, `candidateCount`, and
`quarantinedCandidateCount`. Each unit row adds `batchId`, `candidateCount`,
`quarantinedCandidateCount`, `providerInvocationPerformed`,
`semanticRecomputePerformed`, and `reuseLineage`. For a reused unit, the detail
drawer should show `sourceBatchId`, source/target manuscript and unit IDs,
source/target unit and neighborhood digests, `priorBatchReplayVerified`, the
three exact/no-invocation booleans, `candidateMappings`, and
`quarantinedCandidateKeys`. For recomputation, `reuseLineage` is `null` and both
participation booleans are true.

The UI wording is normative:

- use **Reuse sealed result** and **Recompute semantics**, never “cached AI”;
- display **Provider calls avoided** as `reusedUnitCount` and **Provider calls
  required** as `providerInvocationUpperBound` before execution;
- label every result **Candidate layer · canon unchanged**;
- never imply Avatar participation: this flow reports
  `avatarParticipation: not-invoked`;
- do not transfer prior human review decisions to resealed current-version
  candidates. New candidate revisions return to pending human review;
- after completion, refresh the current semantic-candidate queue and dependent
  Card Answer, Storyboard, and causality views by target version/unit IDs.

CLI parity is exact:

```bash
python3 -m hapa_wisdom_studio semantic-distill-incremental-plan PROJECT \
  --version TARGET --base-version BASE --unit-type scene
python3 -m hapa_wisdom_studio semantic-distill-incremental-run PROJECT \
  --version TARGET --base-version BASE --unit-type scene --verify-provider
python3 -m hapa_wisdom_studio semantic-distill-incremental-show RUN
python3 -m hapa_wisdom_studio semantic-distill-incremental-replay RUN
python3 -m hapa_wisdom_studio semantic-distill-incremental-recover PROJECT
```

The two closed machine contracts are
`schemas/semantic-distillation-incremental-plan.schema.json` and
`schemas/semantic-distillation-incremental-run.schema.json`.

### Cross-object Semantic Review Workbench

The Semantic Review Workbench is the single human decision surface over every
immutable candidate class the Studio already owns. It projects all Story Object
revision types, semantic claim and relationship revisions, provider-backed
semantic-distillation candidates, Card-answer revisions, and candidates derived
by an earlier review. It does not copy those records into a mutable review
table. Every queue item retains its exact source kind, revision ID and digest,
manuscript-version and hierarchy bindings, evidence-anchor digests, truth state,
and complete recoverable review history.

The UI, API, and CLI invoke the same `SemanticReviewWorkbench` command path:

| Purpose | Authenticated API | JSON CLI | Distill UI |
| --- | --- | --- | --- |
| List/filter the verified projection | `GET /v1/projects/{projectId}/semantic-review` | `semantic-review queue PROJECT [filters]` | Class, exact type, status, and current-version filters |
| Append one or more human operations | `POST /v1/projects/{projectId}/semantic-review` | `semantic-review append PROJECT COMMAND_JSON_OR_PATH [--actor human:…]` | Compose review and append human decision |
| Replay one review record | `GET /v1/projects/{projectId}/semantic-review/{reviewId}/replay` | `semantic-review replay PROJECT REVIEW` | Verify latest review replay on a reviewed candidate |
| Recover the full project chain | `GET /v1/projects/{projectId}/semantic-review/recover` | `semantic-review recover PROJECT` | Verify all lineage |

GET query fields are closed: `candidateClass`, `storyObjectType`,
`relationshipType`, `reviewStatus`, `sourceKind`, and
`currentVersionOnly=true|false`. Unknown, repeated, malformed, or incompatible
filters fail closed. The browser queue is a multiselect listbox: Enter or Space
toggles the focused exact revision; arrows, Home, and End move among candidates.
Selection, focus, exact bindings, review history, and read-only replay status
remain visible. A refresh after append restores focus to the decided source
revision.

Operations are exactly `accept`, `reject`, `correct`, `merge`, `split`, and
`supersede`. Accept and reject take one source and no output. Correct and
supersede take one source and one derived output. Merge takes two or more sources
of the same candidate class and one output. Split takes one source and two or
more outputs. Derived candidates cannot change class, combine different
manuscript versions, cite a Card revision that does not exist, or introduce an
evidence-anchor digest absent from their sources. Their source/version bindings
are inherited and they remain `human-reviewed-candidate-non-canon`.

A minimal accept command is:

```json
{
  "schemaVersion": "hapa.semantic-review-command.v1",
  "reviewId": "semantic-review-2026-07-13-001",
  "expectedParentReviewId": null,
  "expectedParentRecordDigest": null,
  "operations": [{
    "operationId": "semantic-operation-001",
    "operation": "accept",
    "sourceCandidates": [{
      "sourceKind": "story-object-revision",
      "revisionId": "story-object-revision-001",
      "revisionDigest": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"
    }],
    "outputs": [],
    "rationale": "The exact revision is useful as a non-canon candidate."
  }],
  "rationale": "Human cross-object semantic review."
}
```

The API does not accept an actor override; it stamps the authenticated Studio
human actor. The CLI accepts only a `human:` actor. Every successful command
appends one immutable, hash-linked record against an optimistic parent review
ID and digest. Reuse of a review ID is idempotent only when command, project,
and actor are identical. Rejected, corrected, merged, split, and superseded
sources and every derived output remain recoverable and may be reviewed again.

Projection rebuild verifies every stored record digest, parent, source revision
and digest, source/version binding, Card binding, evidence-anchor inheritance,
human attribution, and no-mutation authority flag. Individual replay and full
recovery are read-only. No operation mutates a Story Object, semantic assertion,
provider candidate, Card answer, canon record, accepted manuscript head, or
external system. The closed contracts are
`schemas/semantic-review-command.schema.json`,
`schemas/semantic-review-record.schema.json`,
`schemas/semantic-review-projection.schema.json`, and
`schemas/semantic-review-recovery.schema.json`.

## Causality graphs

The causality surface stores body-free, candidate-only causal architecture over
sealed semantic assertions, sealed semantic-distillation candidates, or
explicitly sealed graph inputs. It never derives causation from lexical order.
The special `and-then` edge is forced to `weak`, `adjacency-only`, and
`explicit-adjacency-only`; it is displayed separately from causal evidence.

| Purpose | Authenticated API | JSON CLI |
| --- | --- | --- |
| Append an immutable graph revision | `POST /v1/projects/{projectId}/causality-graphs` | `causality append PROJECT_ID REQUEST_JSON_OR_PATH` |
| List validated current graph heads | `GET /v1/projects/{projectId}/causality-graphs` | `causality list PROJECT_ID` |
| Inspect one current graph | `GET /v1/projects/{projectId}/causality-graphs/{graphId}` | `causality get PROJECT_ID GRAPH_ID` |
| Deterministically replay the full chain | `GET /v1/projects/{projectId}/causality-graphs/{graphId}/replay` | `causality replay PROJECT_ID GRAPH_ID` |
| Produce a read-only recovery report | — | `causality recover PROJECT_ID GRAPH_ID` |

Append material uses the fields from
`hapa.causality-graph-append-request.v1` except the server-owned `projectId`,
`actorId`, `authority`, and `requestDigest`. The project comes from the API path
or CLI positional argument; both surfaces stamp
`human:authenticated-operator`, the fixed candidate-only authority envelope,
and a newly computed request digest. Supplying any server-owned or canon/head
authority field fails with `causality_graph_authority_spoof_forbidden`.

Nodes and edges must include exact sealed source, evidence-anchor, manuscript
version, hierarchy, and Story Object selection references. Cycles and
contradictions remain visible rather than being deleted. Propagation chooses a
deterministic path and marks its first weak or unsupported link. Append uses an
idempotency key and exact optimistic parent ID/digest; stale, cross-project,
unsealed, drifted, duplicated, or canon-promoting inputs fail before a write.

The portable closed contracts are
`schemas/causality-graph-append-request.schema.json`,
`schemas/causality-graph.schema.json`,
`schemas/causality-graph-replay.schema.json`, and
`schemas/causality-graph-recovery.schema.json`. Graph/event records hold IDs,
digests, truth states, and selection references—not manuscript prose. Append,
replay, and recovery never change canon or the accepted manuscript head and do
not claim provider or Avatar participation.

## Temporal model reads and Timeline workspace

The authenticated Studio API exposes the already append-only temporal model as
a body-free, project-scoped read surface. It intentionally does not expose model
append or ticket-review mutations: the Timeline workspace inspects chronology,
discourse order, exact Story Object overlays, deterministic conflicts, and replay
without simulating literary resolution.

| Purpose | Authenticated API |
| --- | --- |
| List current temporal heads | `GET /v1/projects/{projectId}/temporal-models` |
| Inspect one current model | `GET /v1/projects/{projectId}/temporal-models/{modelId}` |
| Inspect the immutable revision chain | `GET /v1/projects/{projectId}/temporal-models/{modelId}/history` |
| Inspect conflict tickets | `GET /v1/projects/{projectId}/temporal-models/{modelId}/tickets?revision={revisionId}&status={status}` |
| Deterministically replay the chain | `GET /v1/projects/{projectId}/temporal-models/{modelId}/replay` |

All reads require empty request bodies. Only ticket reads accept query fields,
with at most one `revision` and one `status`. Unknown, repeated, cross-project,
or unsupported inputs fail closed. Responses carry sealed IDs, digests,
positions, durations, frequencies, references, truth states, provenance, and
authority—never manuscript prose. See `docs/TIMELINE_WORKSPACE.md` for the UI,
state, source-navigation, and evidence-class contract.

## Narrative promise and M.I.C.E. thread reads

The authenticated Story World → Promise threads surface reads the existing
append-only narrative-thread ledger without exposing a browser mutation route.
It preserves human-confirmed interpretation versus provider hypothesis and keeps
source-text evidence separate from the interpretive state it supports.

| Purpose | Authenticated API |
| --- | --- |
| Read current thread projection and deterministic alerts | `GET /v1/projects/{projectId}/narrative-threads` |
| Read the immutable global/thread history and exact evidence | `GET /v1/projects/{projectId}/narrative-threads/history` |
| Replay source bindings, closure order, and projection head | `GET /v1/projects/{projectId}/narrative-threads/replay` |

All three routes require an empty body and reject every query field. Unknown
projects and paths fail closed; POST is intentionally unavailable. Projection,
history, and replay never update source, Story Objects, canon, an accepted head,
or an external system. See `docs/PROMISE_THREAD_WORKSPACE.md` for status language,
nested/braid rules, alert meaning, exact-source navigation, and recovery states.

## Knowledge-state reads and POV matrix

The authenticated Story World → POV / knowledge surface reads the append-only
knowledge/belief ledger at one exact occurrence or hierarchy unit. The browser
does not expose append or ticket-review mutations. Narrator, focalizer,
character, and reader remain distinct lanes, and an empty matrix cell is
reported as no recorded state rather than unaware.

| Purpose | Authenticated API |
| --- | --- |
| List current knowledge-model heads | `GET /v1/projects/{projectId}/knowledge-models` |
| Inspect one current model | `GET /v1/projects/{projectId}/knowledge-models/{modelId}` |
| Inspect the immutable revision chain | `GET /v1/projects/{projectId}/knowledge-models/{modelId}/history` |
| Project state at one exact point | `GET /v1/projects/{projectId}/knowledge-models/{modelId}/state?revision={revisionId}&occurrence={occurrenceId}&perspectiveKind={kind}` |
| Compare explicit reader/focalizer access | `GET /v1/projects/{projectId}/knowledge-models/{modelId}/dramatic-irony?revision={revisionId}&occurrence={occurrenceId}&readerPerspectiveId={readerId}&focalizerPerspectiveId={focalizerId}` |
| Inspect deterministic conflicts | `GET /v1/projects/{projectId}/knowledge-models/{modelId}/tickets?revision={revisionId}&status={status}` |
| Deterministically replay the chain | `GET /v1/projects/{projectId}/knowledge-models/{modelId}/replay` |

All reads require an empty body and a closed, single-valued query contract.
Cross-project, unknown, repeated, ambiguous, or unsupported identifiers fail
closed. POV access gaps and dramatic-irony results are structural attention
candidates, not literary verdicts. Explicit strategic withholding remains
protected, and deceptive intent appears only with human attestation; the Studio
does not infer empathy or detect lies. See `docs/POV_KNOWLEDGE_MATRIX.md` for UI
states, exact-source validation, evidence classes, and zero-write recovery.

## All-Card answer coverage

The Card Reasoning Lab includes a separate all-Card coverage dashboard. Its v2
read model publishes one exact current-revision row for every Card, even when no
current answer exists. It shows the independent readiness state, source-unit
scope, the exact 160-Card revision-set digest, current/stale/missing counts,
first-class Unknown and Coverage debt views, accepted exact evidence and
counterevidence, body-free quarantine audit, and concrete provider provenance.
The heuristic 160-row extraction created during basic `distill` remains labeled
as scaffolding; it is not this provider-backed coverage.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Build a zero-write plan | `POST /v1/projects/{projectId}/card-answer-plan` | `card-answer-plan PROJECT_ID [--version ID] [--unit ID ...] [--cards-per-request N] [--verify-provider]` |
| Invoke every planned request and atomically append coverage | `POST /v1/projects/{projectId}/card-answers` | `card-answer-run PROJECT_ID [--version ID] [--unit ID ...] [--cards-per-request N] [--verify-provider]` |
| Read current coverage, optionally filtered | `GET /v1/projects/{projectId}/card-answers[?version=ID][&status=STATUS][&view=VIEW][&activationBundleId=ID][&deck=EXACT][&subdeck=EXACT][&tagId=ID]` | `card-answer-coverage PROJECT_ID [--version ID] [--status STATUS] [--view VIEW] [--activation-bundle ID] [--deck EXACT] [--subdeck EXACT] [--tag ID]` |

The GET query is closed and each field may appear once. `status=unknown` is an
exact alias for `insufficient-evidence`; it does not include absent or stale
answers. `status=not-yet-evaluated` selects Cards with no answer bound to both
the requested manuscript version and current Card revision. Views are `all`,
`unknown`, `coverage-debt`, and `exploration-priority`. Coverage debt contains
Unknown plus not-yet-evaluated Cards. Exploration priority places conflicting
evidence and evidence quarantine first, then Unknown, then not-yet-evaluated;
exploration work cannot displace those urgent defects.

Deck and Subdeck filters use exact current Card source labels. Tag filtering
uses exact frozen canonical tag IDs. Activation-bundle filtering uses only
explicit current-revision membership from the source-audited Registry. The
current source has three label-only bundles and no membership mappings, so a
known bundle filter returns zero Cards plus `bundle_not_operational`; it never
falls back to tag, lexical, dependency-component, or example adjacency.

Plan/run request bodies accept only `manuscriptVersionId`,
`hierarchyUnitIds`, `cardsPerRequest`, and optional `actorId`. A short manuscript
may use its Book root. Novel-scale work must explicitly select one to sixteen
non-overlapping stable units that remain inside the bounded source limit. The
plan binds the current accepted-head digest, hierarchy manifest/projection,
source/unit digests, candidate-only semantic context, shared catalog digest,
and exactly 160 current Card-revision IDs. It partitions Cards into requests of
one to forty Cards; the default is twenty.

Planning requires the current `cardAnswerCoverage` provider verification but
performs no inference and no durable write. `--verify-provider` first runs the
selected provider's complete canary probe in that CLI process. API/browser
operations use the running server's current verification artifact.

Each provider answer must include Card and Card-revision identity, one exact
status, answer, applicability rationale, bounded confidence, at least one
alternative, and the status-conditioned evidence fields:

| Status | Exact evidence | Exact counterevidence | Evidence gap |
| --- | --- | --- | --- |
| `supported` | one or more | none | null |
| `conflicting` | one or more | one or more | null |
| `insufficient-evidence` | none | none | required |
| `not-applicable` | none | none | null |

The provider supplies only verbatim quotes and semantic judgments. Trusted code
proves every cited quote occurs exactly once in the selected hierarchy unit and
derives manuscript/chunk offsets and digests. Before any append, the engine also
rechecks request/result shape, every invocation and verification digest, all 160
unique current Card revisions, accepted-head and hierarchy identity, and the
complete no-tools/no-mutation authority envelope.

Coverage writes are atomic across all requests. A missing/repeated Card, incomplete
request set, stale Card/manuscript/hierarchy, provider drift, or invalid
identity/provenance appends zero answer revisions. Malformed, fabricated,
ambiguous, or otherwise unsealable evidence is handled per answer: trusted code
discards every quote and every piece of provider prose for that Card, substitutes
a zero-confidence `insufficient-evidence` record, and preserves valid answers in
the same exactly-160 append. The invocation carries a body-free
`hapa.card-answer-evidence-quarantine.v1` audit of digests, reason codes, and
counts; immutable Semantic Ledger events carry only the per-Card disposition and
digest/count summary. Raw rejected quotes and provider prose are never stored.
Later coverage supersedes each Card's current answer through a linear parent
revision; it never edits history. Coverage exposes accepted, quarantined, and
rejected-evidence counts alongside the four status counts.

The read projection is separately strict. `currentCardRevisions` always lists
exactly 160 unique current Card/revision pairs and
`cardRevisionSetDigest` covers that ordered list. `coverageStatusCounts` must
sum to 160 across `supported`, `conflicting`, `insufficient-evidence`,
`not-applicable`, and projection-only `not-yet-evaluated`. A stored answer whose
manuscript or Card revision is stale is reported with body-free revision IDs and
reason codes, excluded from current answer counts, and projected as
not-yet-evaluated for the current binding. `complete` means every current Card
has been evaluated; it may remain true while first-class evidence debt exists.

`coverageItems` is the faceted v2 UI/API/CLI read model. Accepted evidence and
counterevidence may include exact source quotes. A quarantined row exposes only
trusted substitute text, reason/count/digest audit fields, and concrete
provider/model/adapter/invocation provenance; rejected quotes and provider prose
are neither stored nor returned. The legacy `items` array remains a compatibility
view of filtered current semantic assertions and never contains
not-yet-evaluated rows.

Accepted answers are provider hypotheses with `truthStatus: provider-inference`.
Quarantined Cards retain provider/model/invocation and Card-revision provenance
but declare `answerOrigin: trusted-evidence-quarantine`; their replacement text
is trusted policy text, not attributed provider prose. All answers remain
`canonStatus: not-canon`, empty Avatar participants, and
`avatarParticipation: not-invoked`. They do not change accepted prose, canon,
human decisions, or external state. The machine contracts are
`schemas/card-answer-coverage.schema.json`,
`schemas/card-answer-coverage-query.schema.json`,
`schemas/card-answer-coverage-plan.schema.json`,
`schemas/card-answer-request.schema.json`,
`schemas/card-answer-provider-result.schema.json`, and
`schemas/card-answer-provider-invocation.schema.json`.

## Durable Storyboard workspace

The durable Storyboard store accepts both explicit human-authored artifacts and
artifacts produced through the verified Card-guided generator. Create and
revision requests use strict type-specific payloads and may link current
hierarchy units, Story Objects, exact Card revisions, runs, parent/alternative
artifacts, and verified-provider provenance. `expectedParentRevisionId` is
mandatory for a revision; a stale value returns HTTP `409` with
`code: "stale_story_artifact_parent"` and appends nothing. Recovery validates
all immutable record digests. With `{"repair": true}` it may repair only
current-head pointers and returns a fresh projection digest. These operations
never move the accepted manuscript head.

The Storyboard UI exposes an artifact-kind and decision-state create form,
optional parent and current hierarchy-unit links, type filtering, a nested
artifact list, current typed fields, source/record digest, complete revision
history, one-click accepted/deferred/rejected decisions, an append-revision form,
and **Verify & recover**. Its generator panel shows independent Storyboard
readiness, eligible source units, semantic candidates, and sealed Card findings.
Storyboard payloads carry the dramatic/sequencing spine; Scene Cards carry goal,
pressure, conflict, decision, state change, residue, and reader yield; Beats add
goal, pressure, conflict, purpose, character intent, action, obstacle, turn,
decision, state change, residue, and reader yield. Each type may carry checked
causal links and involved Character IDs through the UI, API, or CLI.

Generation surfaces are:

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Discover current eligible inputs without inference or writes | `GET /v1/projects/{projectId}/storyboard-generation-inputs` | `storyboard-generation-inputs PROJECT_ID` |
| Generate and append proposed artifacts | `POST /v1/projects/{projectId}/storyboard-generations` | `storyboard-generate PROJECT_ID GENERATION_KEY --source-unit ID ... --semantic-candidate REVISION_ID ... --card-run PROTOCOL_RUN_ID ... [--verify-provider]` |

The inputs response binds the current accepted manuscript and hierarchy
projection and lists bounded source units, current semantic candidates with
eligibility, current sealed Card findings with eligibility, and current
Characters. A generation request must explicitly select source unit IDs,
non-rejected semantic-candidate revisions, and one to three Card protocol run
IDs. All selected inputs must belong to the project and accepted head; Card
findings must already be sealed provider-model runs with
`avatarParticipation: not-invoked`.

The distinct `storyboardGeneration` canary must be current. The provider may
return one to three separate proposals. Every grounded value needs exact
provenance; unsupported values remain structured `unknown` values with null
text and a non-empty evidence gap. Scenes and Beats carry explicit causal links,
and the trusted validator requires an acyclic connected Beat graph with
meaningful core values rather than a shallow first-sentence restatement. Source
quotes are sealed to exact offsets; semantic-candidate revisions, Card protocol
runs, Card revisions, Characters, provider/model/prompt versions, and
verification digests are checked before durable creation.

Each proposal becomes its own proposed Storyboard with child Scene Cards and
Beats. Alternative proposals remain separate but share explicit alternative
group lineage. Every generated artifact carries `origin: verified-provider`,
the provider invocation, exact source/Card/semantic provenance, and
`decisionState: proposed`. Generation records `participantType: provider-model`,
not an Avatar, and performs no accepted-head, canon, prose, or external mutation.
Human acceptance/rejection and later revisions remain separate explicit
Storyboard operations.

For example:

```bash
python3 -m hapa_wisdom_studio story-artifact-create project-... \
  scene-card arrival --payload scene-card.json --decision-state proposed \
  --source-unit hierarchy-unit-... --parent-artifact artifact-storyboard-...
python3 -m hapa_wisdom_studio story-artifact-show project-... \
  artifact-scene-card-... --history
python3 -m hapa_wisdom_studio story-artifact-revise project-... \
  artifact-scene-card-... revision-... --payload revised-scene-card.json
python3 -m hapa_wisdom_studio story-artifact-recover project-... --repair
python3 -m hapa_wisdom_studio storyboard-generation-inputs project-...
python3 -m hapa_wisdom_studio storyboard-generate project-... draft-one \
  --source-unit hierarchy-unit-... \
  --semantic-candidate candidate-revision-... \
  --card-run card-protocol-run-... --verify-provider
```

`story-artifact-rebuild` is the CLI shorthand for the same validated
current-head repair. The machine contracts are
`schemas/story-artifact.schema.json`,
`schemas/story-artifact-create.schema.json`,
`schemas/story-artifact-revision-request.schema.json`, and
`schemas/story-artifact-recovery.schema.json`. The generator contracts are
`schemas/card-guided-storyboard-request.schema.json` and
`schemas/card-guided-storyboard-provider-result.schema.json`.

## Source-synchronized reverse outline

The Storyboard view's reverse-outline board projects every active hierarchy
Scene and Beat into an ordered card. Goal, conflict/pressure, decision/change,
residue, and reader yield stay visible on every card; absent analysis is an
explicit Unknown. Exact manuscript version/digest, hierarchy projection,
stable unit, Unicode offsets, content digest, and current artifact lineage are
inspectable. Planning artifacts without exactly one current source unit remain
visible outside the reorder list.

| Purpose | Authenticated API | JSON CLI | UI |
| --- | --- | --- | --- |
| Current source projection | `GET /v1/projects/{projectId}/reverse-outline` | `reverse-outline show PROJECT_ID` | Scale/container selectors and ordered cards |
| List inert branch plans | `GET /v1/projects/{projectId}/reverse-outline/plans` | `reverse-outline plan-list PROJECT_ID` | Reorder proposals |
| Create a reversible plan | `POST /v1/projects/{projectId}/reverse-outline/plans` | `reverse-outline plan-create PROJECT_ID REQUEST_JSON_OR_PATH` | Drag, `Alt+Arrow`, or Move; add rationale; **Create reversible branch plan** |
| Inspect plan/events | `GET /v1/projects/{projectId}/reverse-outline/plans/{planId}` | `reverse-outline plan-show PROJECT_ID PLAN_ID` | Plan history card |
| Append undo/cancel | `POST /v1/projects/{projectId}/reverse-outline/plans/{planId}/events` | `reverse-outline plan-action PROJECT_ID PLAN_ID REQUEST_JSON_OR_PATH` | **Undo proposal** / **Cancel plan** |
| Verify immutable chain | `GET /v1/projects/{projectId}/reverse-outline/plans/{planId}/replay` | `reverse-outline plan-replay PROJECT_ID PLAN_ID` | **Verify replay** |

Drag, Up/Down buttons, and `Alt+Arrow Up/Down` first stage only an in-browser
order. **Undo staged move** and **Cancel staged order** are local and perform no
request. Plan creation sends the exact current source order and proposed order
under a parent/type scope; trusted code rejects changed membership, a stale
source version/projection, cross-scope IDs, and a no-op. The append-only plan's
branch application state remains `not-applied`.

Undo/cancel events use optimistic `expectedCurrentEventId` and
`expectedCurrentEventDigest` bindings. All reads reject query parameters and
GET bodies. All mutations reject query parameters and unsupported body fields.
Every surface is project-scoped and repeats that manuscript, hierarchy, canon,
accepted-head, provider, and Avatar mutation/participation did not occur.

The browser's **Open exact span in plain manuscript** action revalidates the
loaded version, projection, stable unit, offsets, and content digest and uses
Unicode-code-point-safe slicing. The full lifecycle, request examples, error
boundary, persistence design, and machine contracts are documented in
`REVERSE_OUTLINE.md`.

## Durable Storyboard Workbench proposals

The Storyboard Workbench adds restart-safe `edit`, `split`, and `merge`
commands over the append-only Story Artifact store. Reorder remains the
responsibility of the reverse-outline plan/event contract above. Every command
is sealed against the exact accepted manuscript and Storyboard projection plus
the exact current input revision records. Materialization can append only
`proposed` Story Artifact revisions or identities.

| Purpose | Authenticated API | JSON CLI |
| --- | --- | --- |
| Read exact command template bindings | `GET /v1/projects/{projectId}/storyboard-workbench/template` | `storyboard-workbench template PROJECT_ID` |
| Submit an edit/split/merge proposal | `POST /v1/projects/{projectId}/storyboard-workbench/commands` | `storyboard-workbench submit PROJECT_ID REQUEST_JSON_OR_PATH` |
| List commands | `GET /v1/projects/{projectId}/storyboard-workbench/commands` | `storyboard-workbench list PROJECT_ID` |
| Inspect manifest and checkpoints | `GET /v1/projects/{projectId}/storyboard-workbench/commands/{commandId}` | `storyboard-workbench show PROJECT_ID COMMAND_ID` |
| Verify command, checkpoints, and outputs | `GET /v1/projects/{projectId}/storyboard-workbench/commands/{commandId}/replay` | `storyboard-workbench replay PROJECT_ID COMMAND_ID` |
| Resume an exact incomplete suffix | `POST /v1/projects/{projectId}/storyboard-workbench/recover` | `storyboard-workbench recover PROJECT_ID` |

The immutable materialization manifest names every input revision and output
step. A command-specific provenance marker lets recovery discover a Story
Artifact write that completed immediately before a process interruption; it
appends the missing checkpoint instead of repeating the write. Each subsequent
step requires the exact source records and accepted head, and exact Storyboard
projection compare-and-append prevents unrelated concurrent planning changes
from being silently absorbed. Real conflicts append a terminal body-free
`blocked` checkpoint; digest or lineage failures are reported as corruption and
are never repaired.

Reads require an empty body. Every route rejects query fields and caller-
supplied actor identity. The API route determines project scope and authenticated
requester attribution. No workbench command edits manuscript text, hierarchy,
the accepted head, or canon, and none invokes a provider or claims Avatar
participation. The four machine contracts are
`schemas/storyboard-workbench-command-request.schema.json`,
`schemas/storyboard-workbench-command-aggregate.schema.json`,
`schemas/storyboard-workbench-replay.schema.json`, and
`schemas/storyboard-workbench-recovery.schema.json`.

The Storyboard browser view consumes these same contracts. Its Selected Beat
focus uses exact hierarchy, artifact, Story Object, causal-selection, semantic-
revision, protocol-run, and Card-revision IDs; missing links remain Unknown.
Edit/split/merge use an explicit local stage/review step before command
submission, local staged undo/cancel, immutable command history, replay, and
checkpoint recovery. Browser details and keyboard behavior are documented in
`STORYBOARD_WORKBENCH.md`.

## Changes workbench and revision-pass gates

The Changes view exposes the same `RevisionPassService` and append-only
`RevisionPassStore` used by HTTP and CLI clients. The workbench shows the six
ordered passes, the current accepted-head binding, exact eligible targets and
operations for a selected scale, the append-only decision history, previous and
next adjacent-pass controls, an explicit rebase control when the accepted head
has changed, and read-only lineage verification.

The pass order and native work are fixed:

| Ordinal | Pass | Native scope |
| --- | --- | --- |
| 1 | `macro-architecture` | Project constitution, manuscript/book, plot and Character arcs, genre contract, world system |
| 2 | `story-sequence` | Part, chapter, sequence, plot point, timeline event, promise thread |
| 3 | `scene-design` | Scene/Scene Card, Character, relationship, and knowledge state |
| 4 | `beat-dynamics` | Beat action, pressure, turn, decision, and residue |
| 5 | `prose-shaping` | Paragraph and bounded source-span flow, emphasis, clarity, and voice |
| 6 | `line-proof` | Sentence and phrase copyediting or proofing |

The deterministic gate appends one of four statuses for every suggestion:

| Status | Meaning |
| --- | --- |
| `eligible-proposal` | Target and operation belong to the current pass and the proposal-only Revision Transaction allows the operation. |
| `deferred` | Target belongs to a later, finer pass; the complete suggestion is preserved and `scheduledPassId` names that pass. |
| `blocked` | Target belongs to a closed coarser pass, the operation is outside the transaction/current pass, or the operation is never authorized. |
| `exception-proposal` | An explicit human authorized one time-bounded, target- and operation-specific safe experiment. It remains a proposal. |

The never-authorized set includes acceptance, partial acceptance, apply,
merge-to-accepted-head, overwrite, history deletion, canon promotion, external
mutation, and Avatar invocation. No exception can override that set or expand
the Revision Transaction's allowed operations. A bounded experiment must include
`schemaVersion: "hapa.revision-pass-exception.v1"`, an explicit human actor,
hypothesis, exact target and operation, stop rule, authorization timestamp, and
future expiration.

Revision-pass surfaces are:

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Inspect configuration, current pass, accepted-head binding, and decision tail | `GET /v1/projects/{projectId}/revision-passes` | `revision-pass status PROJECT_ID` |
| List exact current-head targets for one pass | `GET /v1/projects/{projectId}/revision-passes/targets?passId=PASS[&q=...&offset=0&limit=500]` | Included in `status`; the UI uses the paged target route |
| Start an append-only track | `POST /v1/projects/{projectId}/revision-passes/start` | `revision-pass start PROJECT_ID [--pass PASS]` |
| Append an adjacent transition or explicit rebase | `POST /v1/projects/{projectId}/revision-passes/transition` | `revision-pass transition PROJECT_ID PASS --expected-transition ID --reason TEXT [--rebase]` |
| Evaluate and atomically append proposal decisions | `POST /v1/projects/{projectId}/revision-passes/evaluations` | `revision-pass evaluate PROJECT_ID REQUEST_JSON_OR_PATH` |
| Inspect immutable transition/evaluation/decision history | `GET /v1/projects/{projectId}/revision-passes/history?decisions=1` | `revision-pass history PROJECT_ID [--without-decisions]` |
| Replay one stored evaluation without writing | `POST /v1/projects/{projectId}/revision-passes/evaluations/{evaluationId}/replay` | `revision-pass replay PROJECT_ID EVALUATION_ID` |
| Verify all tracks, policies, transitions, evaluations, and decision chains without writing | `POST /v1/projects/{projectId}/revision-passes/recover` | `revision-pass recover PROJECT_ID` |

Starting accepts optional `initialPassId` and defaults to
`macro-architecture`. A transition body is closed to `toPassId`,
`expectedTransitionId`, `reason`, optional `rebase`, and optional `actorId`.
Normal movement is exactly one adjacent step forward or backward. Rebase keeps
the current pass while appending a fresh policy snapshot bound to the newly
accepted manuscript head; evaluation remains unavailable until that explicit
rebase occurs.

An evaluation request at the service boundary contains
`expectedTransitionId`, nullable `expectedDecisionDigest`, `boundedAction`, one
or more `allowedOperations`, one or more `protectedInvariants`, optional
`rollbackReference`, optional `owner`, and one to one hundred suggestions. Each
suggestion is closed to `actionId`, an exact stored
`{targetType,targetId,targetDigest}`, `operation`, `summary`, and nullable
`exception`. Optional `evaluationId` and `transactionId` provide caller-stable
identity. At the store boundary an exact sealed-request replay is idempotent;
reusing an evaluation ID for different content fails.

Optimistic concurrency is mandatory. A stale transition ID, decision-tail
digest, target digest, branch, base manuscript version/digest, or policy digest
returns a conflict and appends nothing. The store writes the evaluation and all
its digest-linked decisions atomically. Replay rebuilds the result from the
stored request, policy snapshot, accepted-head binding, and preceding decision
chain, then requires the same result digest. Recovery validates immutable
tracks, policy snapshots, transitions, evaluations, decisions, and their current
projection; it has no repair or mutation mode.

Every response states the authority boundary: deterministic policy,
proposal-only, no acceptance or canon authority, and no manuscript,
accepted-head, external, provider, or Avatar mutation. The machine contracts
are `schemas/revision-pass-policy.schema.json`,
`schemas/revision-pass-transition.schema.json`,
`schemas/revision-pass-gate-request.schema.json`,
`schemas/revision-pass-decision.schema.json`, and
`schemas/revision-pass-gate-result.schema.json`.

## Exact patch impact preview

The Changes view, authenticated API, and JSON CLI use one `PatchPreviewStore`
to turn a sealed BranchDiff into a human-editable proposal before any future
trial. Every diff span remains visible exactly once with its exact Unicode
offsets, before/after text and digests, source scope, snapshots, canonical
unified diff, branch/diff bindings, and accepted-head binding. Characters,
Scenes, Threads, Timeline, Knowledge, World, and Continuity are always shown;
missing models stay explicit. BranchDiff-declared effects are labeled
`declared-only`, and candidate continuity validation is `not-performed`.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Build a create request from an exact diff | `GET /v1/projects/{projectId}/revision-diffs/{diffId}/patch-preview-template` | `patch-preview template PROJECT_ID DIFF_ID` |
| List body-free proposal metadata | `GET /v1/projects/{projectId}/patch-previews` | `patch-preview list PROJECT_ID` |
| Create proposal revision 1 | `POST /v1/projects/{projectId}/patch-previews` | `patch-preview create PROJECT_ID REQUEST_JSON_OR_PATH` |
| Inspect an exact current or historical revision | `GET /v1/projects/{projectId}/patch-previews/{proposalId}[?revision=REVISION_ID]` | `patch-preview show PROJECT_ID PROPOSAL_ID [--revision REVISION_ID]` |
| Append a human edit | `POST /v1/projects/{projectId}/patch-previews/{proposalId}/revisions` | `patch-preview revise PROJECT_ID PROPOSAL_ID REQUEST_JSON_OR_PATH` |
| Verify the append-only chain | `GET /v1/projects/{projectId}/patch-previews/{proposalId}/replay` | `patch-preview replay PROJECT_ID PROPOSAL_ID` |

Creation requires the closed create schema, including caller-stable proposal,
revision, request, and idempotency IDs plus exact branch, diff, head, rationale,
and complete bounded operations. Revision requires the closed revision schema,
including optimistic parent ID/digest and fresh caller-stable revision, request,
and idempotency IDs. HTTP actor identity is derived from authentication;
caller-supplied `actorId`, unknown fields, query parameters on mutations,
duplicate/hidden spans, stale head or Story Object bindings, overlapping state
paths, reserved `/payload/` identity/truth/canon/authority paths, and every
forbidden operation fail closed before any append.

Patch preview has no apply, accept, merge, trial, provider, Avatar, or Blind
Review creation endpoint. It never invokes Story Object revision code and never
mutates source, hierarchy, thread, timeline, knowledge, world, continuity,
canon, external state, or accepted head. Its seven machine contracts and full
truth boundary are documented in `PATCH_PREVIEW.md`.

## Explicit human partial acceptance

The Changes UI, authenticated API, and JSON CLI use the same
`PartialMergeStore` to record a human-final accept/discard decision over every
operation in one exact, current Patch Preview revision. A genuine partial
decision requires at least two exact prose spans, with at least one accepted and
one discarded. No operation is implicit: an omitted disposition, duplicate or
overlapping span, acceptance of a preview-excluded operation, non-human actor,
stale source, or unknown request field fails closed before an append.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Load exact source bindings and undecided operation rows | `GET /v1/projects/{projectId}/patch-previews/{proposalId}/partial-merge-template` | `partial-merge template PROJECT_ID PREVIEW_ID` |
| List body-free current transaction metadata | `GET /v1/projects/{projectId}/partial-merges` | `partial-merge list PROJECT_ID` |
| Record selection revision 1 | `POST /v1/projects/{projectId}/partial-merges` | `partial-merge create PROJECT_ID REQUEST_JSON_OR_PATH` |
| Inspect the current or one exact historical revision | `GET /v1/projects/{projectId}/partial-merges/{partialMergeId}[?revision=REVISION_ID]` | `partial-merge show PROJECT_ID PARTIAL_MERGE_ID [--revision REVISION_ID]` |
| Append a complete revised selection | `POST /v1/projects/{projectId}/partial-merges/{partialMergeId}/revisions` | `partial-merge revise PROJECT_ID PARTIAL_MERGE_ID REQUEST_JSON_OR_PATH` |
| Replay one append-only selection chain | `GET /v1/projects/{projectId}/partial-merges/{partialMergeId}/replay` | `partial-merge replay PROJECT_ID PARTIAL_MERGE_ID` |
| Audit every project transaction without writing | `GET /v1/projects/{projectId}/partial-merges/recovery` | `partial-merge recover PROJECT_ID` |
| Materialize and explicitly accept the exact selected Writer subset | `POST /v1/projects/{projectId}/partial-merges/{partialMergeId}/acceptances` | `partial-merge accept PROJECT_ID PARTIAL_MERGE_ID REQUEST_JSON_OR_PATH` |
| Inspect one durable acceptance aggregate | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}` | `partial-merge acceptance-show PROJECT_ID ACCEPTANCE_ID` |
| Replay source, derived, authority, and accepted-head lineage | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/replay` | `partial-merge acceptance-replay PROJECT_ID ACCEPTANCE_ID` |
| Audit complete and interrupted acceptances without writing | `GET /v1/projects/{projectId}/partial-merge-acceptances/recovery` | `partial-merge acceptance-recover PROJECT_ID` |
| Build a bound post-materialization Sentinel template | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-template` | `partial-merge acceptance-sentinel-template PROJECT_ID ACCEPTANCE_ID` |
| Append an independent derived-candidate reassessment | `POST /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinels` | `partial-merge acceptance-sentinel-append PROJECT_ID ACCEPTANCE_ID COMMAND_JSON_OR_PATH` |
| Replay the derived Sentinel chain | `GET /v1/projects/{projectId}/partial-merge-acceptances/{acceptanceId}/derived-sentinel-replay` | `partial-merge acceptance-sentinel-replay PROJECT_ID ACCEPTANCE_ID` |
| Discover inert pre-record orphans | `GET /v1/projects/{projectId}/partial-merge-acceptances/orphans` | `partial-merge acceptance-orphans PROJECT_ID` |
| Append a preserve-inert orphan disposition | `POST /v1/projects/{projectId}/partial-merge-acceptances/orphans/dispositions` | `partial-merge acceptance-orphan-dispose PROJECT_ID REQUEST_JSON_OR_PATH` |

The shared UI/API/CLI flow is deliberately staged: **Materialize exact subset** first,
then append an **independent reassessment** across all eleven domains, and only
then retry the already sealed human decision. Orphan handling remains
`preserve-inert`; no stage silently inherits authority from another.

The Changes workbench exposes this acceptance plane as three deliberately
separate stages. First, the human materializes only the exact accepted spans as
an inert derived candidate. Second, the workbench displays the server-derived
Sentinel template and requires one explicit, no-default result plus rationale
for all eleven continuity domains and every bound canon constraint. It rebuilds
evidence from the exact historical Partial Decision and exact derived artifact;
the source Writer Sentinel remains provenance and cannot certify the subset.
Only a current passing derived-Sentinel tail unlocks the third-stage retry of
the already sealed human accepted-head decision. The browser never invents a
new decision, diff, target, head, actor, or authority binding during retry.

Every visible success is fail-closed over the exact active project, acceptance,
Partial Decision, Rewrite, Writer, source Sentinel, materialization, derived
BranchDiff, target, accepted head, constitution, Tool Authority replay, record
digest, and closed authority object. Read-only replay and recovery are exposed
in the same workbench. Deterministically discovered pre-record orphans may only
receive an explicit append-only `preserve-inert` disposition; the UI offers no
cleanup, deletion, adoption, or head-mutation action.

Create and revision requests repeat the exact accepted-head version/digest,
immutable branch identity/digest, full BranchDiff identity/digest, and Patch
Preview proposal/revision/record/impact digests. Revisions additionally bind the
current parent revision and record digest. Request and idempotency IDs are
caller-stable; authenticated transport supplies the human actor and request
`actorId` is forbidden.

Every discarded operation must appear exactly once across at most 64 embedded
follow-up records, each containing no more than 64 operation IDs. Accepted
operations are forbidden from those records. Their status is always
`recorded-not-dispatched`; the Studio does not create or mutate an external
task. The server deterministically reconstructs the accepted subset from the
immutable baseline and exact accepted spans in one ordered pass. Full baseline,
projected, and original-target text is available only in the authenticated,
project-scoped detailed read; list, event, replay, and recovery envelopes remain
body-free for novel-scale use.

The browser presents side-by-side before/proposed comparisons, explicit radio
choices with no default on a new decision, required per-operation rationales,
discard follow-up fields, collapsed novel-length baseline/projected/original
views, the projected unified diff, and the seven-step causal chain. Keyboard
focus returns to the selected workbench after create, edit, replay, or cancel.

The selection plane never splices prose or mutates Story Objects. A database
guard and the revision-control service block direct acceptance of the original
full BranchDiff after the first partial decision. The read-only projection must
instead enter `PartialMergeAcceptanceStore`, which requires the current original
Writer-backed Rewrite revision, latest passing source Sentinel, exact current
Partial Merge tail, accepted-head CAS, and a separately sealed authenticated
human decision. The first call creates the exact projected snapshot and derived
BranchDiff but does not move the head. A separately appended Continuity Sentinel
revision must independently reassess that exact derived candidate against the
current constitution and pass; only then may an exact request retry create the
new linear manuscript version. It does not mutate Story state, canon, Card
Experience, providers, Avatars, or external systems.

Materialization and acceptance-result ledgers are immutable. Final transaction
checks repeat Partial Merge, Rewrite, Sentinel, Tool Authority, decision actor/
rationale, and accepted-head bindings; the SQLite trigger independently blocks
stale or handcrafted direct inserts. A Database-owned, default-deny,
thread-local exact permit exists only around the adapter's `decide_head` call;
direct BranchDiff calls and raw app/external SQLite writes cannot borrow it, and
cleanup is unconditional. This is a process boundary, not a claim against a
hostile database owner able to alter triggers or register functions. Recovery
distinguishes `materialized-awaiting-derived-sentinel`,
`derived-sentinel-blocked`, `derived-sentinel-recorded-awaiting-decision`, and
`accepted-head-recorded-awaiting-result`; exact retry converges without another
decision or manuscript version. Recursively closed portable contracts cover the
legacy records, v2 staged views/results, derived Sentinel chain, and inert-orphan
custody.
Detailed integrity rules are listed in `PARTIAL_MERGE.md`.

## Verified bounded Writer generation

The Changes UI, authenticated API, and JSON CLI use one
`WriterGenerationStore` to implement an explicitly accepted Card plan inside
the exact selected prose spans of a current Patch Preview. The provider/model
is the implementation participant; it is never relabeled as a Hapa Avatar.
Every result is an inert peer BranchDiff and remains pending independent
semantic, continuity, and literary evaluation.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Load authoritative bindings, permissions, invariants, and eligibility | `GET /v1/projects/{projectId}/writer-generation-template?revisionTransactionId=...&acceptedProposalId=...&patchPreviewProposalId=...&patchPreviewRevisionId=...` | `writer-generation template PROJECT_ID TRANSACTION_ID ACCEPTED_PROPOSAL_ID PREVIEW_ID PREVIEW_REVISION_ID` |
| Generate one to three sealed peer variants | `POST /v1/projects/{projectId}/writer-generations` | `writer-generation generate PROJECT_ID COMMAND_JSON_OR_PATH [--verify-provider]` |
| List project generations | `GET /v1/projects/{projectId}/writer-generations` | `writer-generation list PROJECT_ID` |
| Inspect one generation and its variants | `GET /v1/projects/{projectId}/writer-generations/{generationId}` | `writer-generation show PROJECT_ID GENERATION_ID` |
| Replay all seals, branches, artifacts, and scope proofs | `GET /v1/projects/{projectId}/writer-generations/{generationId}/replay` | `writer-generation replay PROJECT_ID GENERATION_ID` |
| Audit complete, incomplete, or invalid runs without writing | `GET /v1/projects/{projectId}/writer-generations/recover` | `writer-generation recover PROJECT_ID` |

The template requires four distinct bindings and accepts no other query fields.
Every read requires an empty body. Generation accepts exactly
`hapa.writer-generation-command.v1`; HTTP derives
`requester:authenticated-api` and rejects caller-supplied `actorId`. The CLI
derives `requester:cli`. Unknown/repeated query fields, unknown command fields,
stale head or preview tails, unaccepted transactions, incomplete separation of
duty, unresolved dissent, story-state selections, missing invariant coverage,
inside-span guard anchors, no-op output, duplicate variants, fabricated guard
evidence, provider artifact drift, expired verification, test-only providers,
and tool/authority expansion fail before an eligible completion.

The provider request contains sealed Card guidance, numbered editable slots,
bounded context, and exact guard anchors. It does not grant trusted IDs,
offsets, digests, destinations, tools, state updates, acceptance, or canon
authority. Trusted code reconstructs from the accepted base, proves outside
regions byte-for-byte unchanged, replays exact guards, and seals immutable
artifacts and BranchDiffs. The provider result is durably sealed before branch
materialization so an interruption can resume deterministically without a
second model call.

The seven recursively closed machine contracts are the
`schemas/writer-generation-*.schema.json` files. Full workflow and truth
boundaries are documented in `WRITER_GENERATION.md`.

## Post-generation Continuity Sentinel

The Changes UI, authenticated API, and JSON CLI use one
`ContinuitySentinelStore` after bounded Writer generation. Each full immutable
revision compares one exact Writer variant with its accepted base and requires
explicit evidence-backed coverage of Character, relationship, world, timeline,
inventory, injury, ability, knowledge, promises/open loops, causality, and
canon constraints.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Load exact lineage, domains, Card runs, Writer operations, and mandatory constraints | `GET /v1/projects/{projectId}/continuity-sentinel-template?writerVariantId=...` | `continuity-sentinel template PROJECT_ID WRITER_VARIANT_ID` |
| Append one full assessment revision | `POST /v1/projects/{projectId}/continuity-sentinels` | `continuity-sentinel append PROJECT_ID COMMAND_JSON_OR_PATH` |
| List body-free latest assessments | `GET /v1/projects/{projectId}/continuity-sentinels` | `continuity-sentinel list PROJECT_ID` |
| Inspect latest or historical revision | `GET /v1/projects/{projectId}/continuity-sentinels/{sentinelId}[?revisionId=...]` | `continuity-sentinel show PROJECT_ID SENTINEL_ID [--revision REVISION_ID]` |
| Replay source, evidence, chain, propagation, and verdict | `GET /v1/projects/{projectId}/continuity-sentinels/{sentinelId}/replay` | `continuity-sentinel replay PROJECT_ID SENTINEL_ID` |
| Audit project Sentinel records without writing | `GET /v1/projects/{projectId}/continuity-sentinels/recover` | `continuity-sentinel recover PROJECT_ID` |

The template accepts exactly one nonblank `writerVariantId`; every read requires
an empty body. Append accepts exactly
`hapa.continuity-sentinel-command.v1`. HTTP derives
`requester:authenticated-api`; CLI derives `requester:local-cli`. Neither is an
Avatar or verified provider claim.

Trusted code checks every exact base/candidate evidence span, Writer operation,
protected invariant, constitution authority, Card run, dependency edge, and
domain reference. It computes fixed thresholds independently; the caller
cannot submit or relax a pass flag. A pass means only
`eligible-for-separate-human-merge-review`. Generated Writer BranchDiffs fail
closed without a latest passing, current, integrity-valid Sentinel, and still
require a later authenticated human accepted-head decision. Sentinel append,
read, replay, and recovery never mutate prose, story state, canon, Card
Experience, external systems, provider state, or Avatar participation. The
closed schemas and full integrity model are documented in
`CONTINUITY_SENTINEL.md`.

## Restart-safe durable AI jobs

The Studio work queue coordinates novel-scale provider work without holding one
browser request open. It supports `semantic-distillation`, `card-answers`,
`card-council`, `storyboard-generation`, `rewrite-generation`, `memory-import`,
`memory-compaction`, `memory-role-inference`, `memory-benchmark`,
`creative-actor`, and `scene-work`. Each job
pins an immutable plan of exact units and records append-only attempts,
checkpoints, state events, and one sealed output.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Submit immutable work | `POST /v1/projects/{projectId}/ai-jobs` | `ai-job submit PROJECT_ID KIND INPUT_JSON_OR_PATH --idempotency-key KEY [--job-id ID]` |
| List or inspect | `GET /v1/projects/{projectId}/ai-jobs[?state=STATE][&kind=KIND]`; `GET .../{jobId}[?events=true]` | `ai-job list PROJECT_ID`; `ai-job show PROJECT_ID JOB_ID [--events]` |
| Wait without changing state | `GET .../{jobId}/wait[?timeout=30]` | `ai-job wait PROJECT_ID JOB_ID [--timeout 30]` |
| Cooperatively cancel | `POST .../{jobId}/cancel` | `ai-job cancel PROJECT_ID JOB_ID --reason TEXT` |
| Resume successful checkpoints | `POST .../{jobId}/resume` | `ai-job resume PROJECT_ID JOB_ID --reason TEXT` |
| Verify immutable lineage | `GET .../{jobId}/replay` | `ai-job replay PROJECT_ID JOB_ID` |
| Close interrupted attempts | `POST /v1/projects/{projectId}/ai-jobs/recover` | `ai-job recover PROJECT_ID` |

A submission body contains exactly `kind`, `idempotencyKey`, and closed
kind-specific `input`, plus optional `schemaVersion`, `jobId`, and matching
`projectId`. If `jobId` is omitted, the Studio derives a stable project-scoped
ID from the idempotency key. Retrying the exact body returns the existing job
without replanning or invoking a provider. Reusing the key for different work
fails closed.

Projected states are `queued`, `running`, `partial`, `failed`, `completed`,
`cancelled`, and `retry`. Cancellation is cooperative: a running job first
shows `cancelRequested`; no remote provider stop is claimed. Resume creates a
new linked attempt while successful checkpoints remain authoritative.
Every attempt exposes its append-only worker lease and heartbeat history.
Server and CLI recovery leave unexpired leases unchanged and close only expired
running attempts. Successful unit checkpoints remain authoritative across a
linked retry, including actor-before-narrator scene work and multi-node memory
compaction. An existing Studio database is inspected when the runtime starts.

The UI displays exact completed, failed, pending, and total unit counts,
attempt/checkpoint lineage, bounded affected-unit labels, and only public
handler results. Job completion does not accept prose, move the accepted head,
promote canon, append Card Experience, or establish provider/Avatar
participation. Those claims require the separately validated domain result.
The full contract and schemas are in `AI_JOB_ORCHESTRATOR.md` and
`schemas/ai-job-*.schema.json`.

## Audience-matched blind revision evaluation

The Blind Review UI, authenticated API, and JSON CLI expose one shared
delayed-unblinding workflow. A session pins two project-owned manuscript
versions and one immutable reader-profile revision, randomizes them into opaque
samples A/B, collects exact-quote-grounded results from the `primary`,
`companion`, `sentinel`, and `holistic` roles, and reveals the mapping only
after all four results exist and a human explicitly seals the session.

| Purpose | Authenticated API | CLI |
| --- | --- | --- |
| Create a reader profile | `POST /v1/projects/{projectId}/reader-profiles` | `blind-evaluation profile-create PROJECT_ID REQUEST_JSON_OR_PATH` |
| List project profiles | `GET /v1/projects/{projectId}/reader-profiles` | `blind-evaluation profile-list PROJECT_ID` |
| Show a profile and immutable history | `GET /v1/projects/{projectId}/reader-profiles/{profileId}` | `blind-evaluation profile-show PROJECT_ID PROFILE_ID` |
| Append a profile revision | `POST /v1/projects/{projectId}/reader-profiles/{profileId}/revisions` | `blind-evaluation profile-revise PROJECT_ID PROFILE_ID REQUEST_JSON_OR_PATH` |
| Create a randomized session | `POST /v1/projects/{projectId}/blind-evaluations` | `blind-evaluation session-create PROJECT_ID REQUEST_JSON_OR_PATH` |
| List/show project sessions | `GET /v1/projects/{projectId}/blind-evaluations[/{sessionId}]` | `blind-evaluation session-list PROJECT_ID` / `session-show PROJECT_ID SESSION_ID` |
| Read the opaque A/B packet | `GET /v1/projects/{projectId}/blind-evaluations/{sessionId}/packet` | `blind-evaluation packet PROJECT_ID SESSION_ID` |
| Submit one role result | `POST /v1/projects/{projectId}/blind-evaluations/{sessionId}/results` | `blind-evaluation result-submit PROJECT_ID SESSION_ID REQUEST_JSON_OR_PATH` |
| Seal and unblind | `POST /v1/projects/{projectId}/blind-evaluations/{sessionId}/seal` | `blind-evaluation seal PROJECT_ID SESSION_ID REQUEST_JSON_OR_PATH` |
| Replay the sealed chain | `POST /v1/projects/{projectId}/blind-evaluations/{sessionId}/replay` with `{}` | `blind-evaluation replay PROJECT_ID SESSION_ID` |

Profile creation is closed to `{profile,reason,actorId}`. Revision is closed to
`{expectedParentRevisionId,profile,reason,actorId}`. Session creation is closed
to `{baselineVersionId,candidateVersionId,audienceProfileRevisionId,scope,actorId}`;
`scope` is either null or a bounded baseline/candidate range. Result submission
is closed to `{role,participant,preferredSample,confidence,assessments,rationale,tradeoffs,evidence}`,
and seal is closed to `{actorId}`. Unknown query fields, GET bodies, unknown body
fields, malformed JSON, cross-project IDs, stale parents, and premature seals
return structured `blind_evaluation_*` errors.

Before seal, session/list/packet responses expose neither manuscript version
IDs, branch names, change summaries, Card or Advocate preferences, completed
result content, nor the A/B mapping. The author necessarily supplies the two
version IDs when creating a session, but those values are not echoed by any
pre-seal read. Evidence quotes must match the exact pinned sample bytes,
offsets, quote digest, and sample digest. A session samples at most 120,000
characters; novel-scale work uses explicit modular ranges.

The standard UI, API, and CLI accept human readers only. Typed provider/model
IDs and a caller-supplied `verificationStatus` are not trusted proof of a model
invocation. Provider-model results fail closed unless a future host injects a
server-side verifier that returns a sealed attestation bound exactly to the
blind-reader purpose, project, session, role, invocation, provider, and model.
Even a verified provider result would be provider-model participation, never
Avatar identity.

Every response preserves the evaluation-plane boundary: no result or seal
accepts a revision, creates a manuscript version, moves the accepted head,
writes canon, or applies prose. The six machine contracts are
`schemas/reader-profile.schema.json` and the five
`schemas/blind-evaluation-*.schema.json` files documented in
`BLIND_EVALUATION.md`.

## Card operations

| UI | API | CLI |
| --- | --- | --- |
| Load source set | `POST /v1/cards/import` | `import-cards` |
| Browse/search | `GET /v1/cards` | `cards` |
| Dossier/history | `GET /v1/cards/{id}` | `card` |
| Validate | planned UI badge | planned `/v1/cards/validate` | `validate-cards` |

The HTTP load action accepts exactly
`{"catalogId":"hapa-wisdom-card-catalog"}`. The server maps that stable ID to
one operator-configured regular non-symlink file; no request path is accepted.
The CLI remains the explicit local-file surface. Likewise, project manuscript
ingest accepts exactly `content` plus a bounded base-name `sourceName`; only the
local CLI may read an operator-supplied manuscript path.

## Proposal decisions

`POST /v1/proposals/{id}/decision` accepts only `decision` (`accept`, `reject`,
or `defer`) and optional `rationale`. Actor identity is derived from the
authenticated operator. `actorId`, `replacementText`, and every unknown field
are rejected. This legacy editorial-brief decision records plan disposition
only; it cannot change prose or the accepted manuscript head.

All accepted-head movement uses the content-addressed `revision-control`
workflow: propose an immutable bounded diff, then append an explicit human
accepted-head decision with optimistic head and decision-tail bindings.

CLI:

```bash
python3 -m hapa_wisdom_studio proposal-decide proposal-... accept \
  --rationale "Approved as an editorial plan"
```

## Six-contract Mode Orchestrator

Mode Studio, authenticated HTTP, and JSON CLI call the same
`ModeOrchestrator` and append the same immutable receipt:

| Action | API | CLI |
| --- | --- | --- |
| Execute | `POST /v1/projects/{projectId}/mode-runs` | `mode run PROJECT MODE IDEMPOTENCY_KEY INPUT` |
| List | `GET /v1/projects/{projectId}/mode-runs[?mode=MODE]` | `mode list PROJECT [--mode MODE]` |
| Inspect | `GET /v1/projects/{projectId}/mode-runs/{runId}` | `mode show PROJECT RUN_ID` |
| Replay | `GET /v1/projects/{projectId}/mode-runs/{runId}/replay` | `mode replay PROJECT RUN_ID` |
| Recover | `GET /v1/projects/{projectId}/mode-runs/recover` | `mode recover PROJECT` |

The POST body is the closed `hapa.mode-orchestration-command.v1` envelope, or
its ergonomic subset of `mode`, `idempotencyKey`, and mode-specific `input`.
The route supplies `projectId`; a deterministic `runId` is derived when it is
omitted. Actor identity comes from authenticated surface authority and is not
accepted in the JSON body. A new receipt returns HTTP 201; an exact idempotent
retry returns HTTP 200 without redispatch. Reusing an idempotency key for
different work fails closed.

The six input contracts are mutually exclusive:

- `evaluate` accepts only an allowlisted `analysisRequest`, forces its nested
  mode to Evaluate, and cannot invoke Writer Generation or produce prose.
- `recommend` accepts exactly one Evaluate analysis-run ID and projects its
  sealed Card actions without another provider call or prose rewrite.
- `enhance` accepts an exact Evaluate run plus a complete Writer Generation
  command; transaction and accepted-proposal lineage must match that run.
- `storyboard` accepts exact source units, candidate revisions, and Card
  protocol run IDs and produces proposal-only story artifacts.
- `generate` accepts a complete Writer Generation command and produces inert
  exact-span variants; `mergeAllowed`, `applyAllowed`, and accepted-head writes
  must remain false.
- `update` accepts one exact Patch Preview proposal ID, revision ID, record
  digest, and matching complete Partial Merge request. It records only an inert
  human selection and never applies it.

Mode receipts are atomic completed-dispatch records. Replay rechecks command,
result, and receipt digests; recovery audits all receipts without mutation.
Detailed resumability stays with the underlying Writer Generation, Storyboard,
Partial Merge, Card, and durable AI-job ledgers. Full schemas and examples are
in `MODE_ORCHESTRATOR.md`.

`GET /v1/readiness` and the `readiness` CLI expose the same independent map at
`operations.modeOrchestration.contracts`. Recommend and Update are deterministic
over exact sealed inputs. Enhance and Generate follow `writerGeneration`, and
Storyboard follows `storyboardGeneration`. The legacy generic analysis `modes`
map remains unchanged, preventing an old `run --mode` request from acquiring a
new writing or update authority by label alone.

## Closed Tool Authority

The Experience panel, authenticated HTTP reads, and JSON CLI inspect the same
`hapa.tool-authority-policy.v1` policy and append-only body-free audit:

| Action | API | CLI |
| --- | --- | --- |
| Policy | `GET /v1/tool-authority/policy` | `tool-authority policy` |
| List decisions | `GET /v1/projects/{projectId}/tool-authority/audit` | `tool-authority list PROJECT` |
| Inspect | `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}` | `tool-authority show PROJECT RECORD` |
| Replay | `GET /v1/projects/{projectId}/tool-authority/audit/{recordId}/replay` | `tool-authority replay PROJECT RECORD` |
| Recover | `GET /v1/projects/{projectId}/tool-authority/audit/recover` | `tool-authority recover PROJECT` |

List accepts only single-valued `actorId`, `role`, `action`, `decision`, and
`limit` filters. Project scope comes only from the path. Authenticated reads are
themselves `read` authority crossings and append their allow or deny. No generic
grant or dispatch endpoint exists.

The closed actions are `read`, `propose`, `branch`, `merge`, `publish`, and
`external-mutation`; missing role/action/scope rules default deny. Every reached
policy decision binds the authenticated actor, resolved identity, role, action,
scope, policy digest, expected state, and exact digest-only target. Request
bodies, manuscript prose, prompts, rationales, credentials, and private Avatar
reasoning are never persisted in this ledger. Publish and external mutation
also require a fresh, exact, one-time human authorization. An allow means only
that downstream domain checks may proceed; it never proves a branch, merge,
publication, or remote write completed.

Revision control applies that boundary separately to branch creation, bounded
diff proposal, rollback proposal, rejection, and accepted-head merge. Diff and
rollback records plus their lineage events retain the exact authority record ID;
a denial appends no candidate manuscript or proposal.

Replay verifies the record, request, identity, target, optional human
authorization, policy, mirrored storage columns, and hash-chain parent.
Recovery reports integrity without repairing or rewriting history. See
`TOOL_AUTHORITY.md` and the eight `tool-authority-*.schema.json` contracts.

## Response truth

- API errors use non-2xx responses with JSON `{ "ok": false, "error": "..." }`.
- Source Registry errors retain `{ "ok": false, "code", "message", "details" }`
  across API and CLI; details contain only path-safe identifiers, basenames, and
  digests.
- Unavailable AI modes use HTTP `409` with `code: "mode_unavailable"` and the
  mode/readiness documents; validation failures remain HTTP `400`.
- CLI emits JSON and uses nonzero exit codes for validation/input failures.
- Semantic quality input and replay-contract failures return structured
  `semantic_quality_*` errors. A valid evaluated report may still carry
  `passed: false`; the CLI then exits `2`, while the API returns the complete
  body-free report for inspection. The built-in PASS never certifies an active
  model.
- Every sealed model-backed output includes adapter-verified source/evidence IDs
  and a truth boundary; the raw model-facing result supplies exact quotes, not
  self-authored IDs or hashes.
- Semantic distillation requires its distinct current canary. Its candidates and
  append-only review decisions never promote canon; `confirm-candidate` means
  exactly `confirmed-candidate-not-canon`.
- All-Card answers require their distinct current canary and exactly 160 valid
  current Card revisions. Coverage is atomic, append-only provider inference;
  incomplete or invalid coverage writes no partial answers and never promotes
  canon or claims Avatar participation.
- Card-guided Storyboarding requires its distinct current canary and exact
  source, semantic-candidate, and sealed Card provenance. It preserves explicit
  unknowns and separate alternatives and appends only proposed artifacts; it
  never changes accepted prose, canon, or Avatar participation.
- Writer generation requires its own current exact provider/model/adapter/prompt
  canary plus a human-accepted Card transaction and current prose-only Patch
  Preview. Trusted reconstruction certifies scope and verbatim guards only;
  variants stay inert, provider-model attribution stays distinct from Avatar
  identity, and acceptance/canon remain separate human-authority operations.
- Generated Writer variants require a latest exact Continuity Sentinel revision
  before accepted-head review. The host—not the reasoning producer—computes the
  threshold verdict over explicit eleven-domain state propagation, unknowns,
  conflicts, canon findings, and dependency edges. Passing is eligibility for a
  separate human review only and performs no mutation or participation claim.
- Semantic replay and recovery are read-only integrity checks. Storyboard
  recovery may repair only a rebuildable current-head pointer and never accepted
  manuscript prose.
- Heuristic extraction is never labeled semantic, and role templates are never
  labeled participating Avatars. A provider or Avatar claim requires a verified
  runtime participant recorded on that run.
- A resolved Agent Registry actor is only `eligible-not-invoked`. Registry
  capability advertisements grant discovery authority only; actor identity,
  logical role, provider execution, and manuscript authority remain distinct.
- Deterministic routing never infers Card relevance from keywords: it validates
  explicit human candidates or returns `No Card`. A provider-model may perform
  semantic routing, but it is still not an Avatar.
- A Recommendation, Proposal, accepted plan, applied manuscript version, and
  validated outcome are distinct states.
- A Mode receipt proves dispatch and result lineage only. It does not broaden
  the selected mode's authority, accept prose, merge a generated variant, move
  the accepted head, promote canon, or prove Avatar participation.
- A Tool Authority allow is a necessary pre-dispatch decision only. Its audit
  always reports `externalMutationPerformed: false`; downstream receipts and
  Avatar events separately report what actually happened.

## Desktop package and service controls

The desktop lifecycle is intentionally outside `/v1/*`: a web page or bearer
client cannot install code, rewrite a LaunchAgent, restart the process that is
serving it, select a port, or roll back a release. Those owner-local operations
use the separate `hapa-wisdom-desktop` entry point and the double-clickable
`~/Applications/Hapa Wisdom Studio.command` menu.

| Human action | Desktop command | Durable effect |
|---|---|---|
| Build one release | `hapa-wisdom-desktop build [OUTPUT_DIRECTORY]` | Writes one deterministic `.hwsbundle`; performs no install/deploy |
| Verify package | `hapa-wisdom-desktop verify-package ARTIFACT --allow-unsigned-local` | Verifies closed manifest, paths, digests, web bundle, and unsigned declaration |
| Install | `hapa-wisdom-desktop install ARTIFACT --allow-unsigned-local [--port 8800]` | Installs immutable release, control menu, private config, and user LaunchAgent; verifies health |
| Start / stop | `hapa-wisdom-desktop start|stop` | Loads or unloads only the managed user LaunchAgent |
| Restart / reload | `hapa-wisdom-desktop restart|reload` | Restarts; reload additionally restores verified runtime assets and canonical plist |
| Status | `hapa-wisdom-desktop status` | Shows health, release integrity, port state, and non-secret paths |
| Repair | `hapa-wisdom-desktop repair [--choose-open-port]` | Repairs verified assets/config/plist; never rotates an existing token or kills an unknown listener |
| Upgrade | `hapa-wisdom-desktop upgrade ARTIFACT --allow-unsigned-local` | Backs up SQLite, atomically activates, health-gates, and reverts code on failure |
| Roll back | `hapa-wisdom-desktop rollback [--release ID]` | Backs up current SQLite, activates earlier code, never auto-restores old data |
| Show paths | `hapa-wisdom-desktop paths` | Shows data/database/backup/log/release/LaunchAgent/control paths; omits token path/value |
| Open UI | `hapa-wisdom-desktop open` | Starts if necessary and opens a credential-free loopback URL |

Every command also accepts global `--json` for agent or scripted inspection.
That document carries booleans for authentication-file presence/private mode
but no credential or credential-file path. The package/config/status/backup
contracts are `schemas/desktop-release-bundle.schema.json`,
`desktop-service-config.schema.json`, `desktop-service-status.schema.json`, and
`desktop-backup.schema.json`. Full behavior and explicit paths are in
`docs/DESKTOP_LIFECYCLE.md`.

## Portable project export

The authenticated project export contract has two explicit scopes. Read-only
`GET /v1/projects/{projectId}/project-bundles/preview?scope=private|public`
returns the sealed manifest and estimated archive size after constructing and
discarding a temporary export. `POST .../project-bundles/export` accepts only a
scope and returns the verified ZIP64 bytes as base64; paths are never accepted
from the browser. Private bundles preserve the full project/Card/story-state/
case/source/lineage projection and are offline-restorable. Public bundles are
redacted evidence summaries and cannot be restored. CLI `project-bundle`
supports `create`, `verify`, `restore`, and an end-to-end `drill`. Full custody,
failure, and authority semantics are in `docs/PORTABLE_PROJECT_BUNDLES.md`.

## Memory operations and Wisdom candidates

The authenticated memory surface, its CLI equivalents, durable-job routing,
portable export custody, and explicit no-authority boundaries are specified in
`docs/MEMORY_OPERATIONS_API_CLI_2026-09-20.md`. Memory/Wisdom routes reuse the
same global HTTP security envelope as every other `/v1/*` route. Long-running
import, compaction, role inference, benchmark, actor, and scene work use the
restart-safe AI-job plane; bounded inspection and compilation primitives use
the same origin stores directly.

The Experience pane adds a no-model semantic-zoom read path over that store.
`GET /v1/memory/experience-overview` returns the body-free root, provider and
phase projection. `GET /v1/memory/imports/{importId}/occurrences` returns one
bounded, witness-ordered phase episode with the exact representation captured
by that import. The virtualized keyboard table can then open exact source and
navigate sideways to decisions, Card cases, or character memory without a
provider call or write. See `docs/MEMORY_EXPERIENCE_BROWSER_2026-09-20.md`.

The separate owner-local history inventory is intentionally not an HTTP
endpoint. `python3 scripts/run_memory_history_inventory.py` accepts explicit
local source locations, returns only opaque locator digests and structural
counts, and writes the closed
`hapa.provider-history-workload-report.v1` contract. It never routes an
unsupported provider through the Codex parser. The bounded workload sample uses
a temporary database that is deleted after inspection/import/replay timing;
deterministic stages report token work as `not-applicable`, while previously
sealed live-provider receipts retain measured or unavailable token states. See
`docs/MEMORY_HISTORY_INVENTORY_2026-09-20.md`.

The owner-local full-history pilot is also intentionally outside the HTTP
surface. `python3 scripts/run_memory_history_pilot.py` requires a digest-bound
Codex rollout, explicit bounded-private consent, an exact provider/model
revision, and hard source, elapsed-time, database-growth, invocation, and
artifact-validity budgets. Its seven append-only job stages are import,
evidence, RGB, structured state, recursive compaction, inheritance packet, and
audit. The canonical run deliberately cancels after evidence, resumes from the
two committed checkpoints, and writes a body-free
`hapa.memory-history-pilot-report.v1` receipt. A successful pilot leaves
`expansionAuthorized` false; corpus expansion remains a separate human gate.
