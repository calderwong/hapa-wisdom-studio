# Bounded writing discovery delivery

Owner: Wisdom/SB repair lane. Writer/Electron task owns its client and consumption receipts. No Writer source edits in this lane.

Base: `http://127.0.0.1:8800/v1/projects/{projectId}/story-foundry/continuity`. Existing authenticated owner session/API boundary only; do not assume file-origin or port-8795 CORS access. Use an owner-origin view or coordinate a reviewed narrow main-process adapter; never copy credentials into the renderer.

Existing `GET /writing-packet?editionId=...&chapterId=...` returns author-only current basis, recordPins and blockers. It will additionally return delivery receipts/status and source-staleness blockers. It never claims a writer consumed a packet.

Source-built callable contract (runtime availability requires its installation receipt):

- `POST /writing-commit`: `{commitId,basis,commands:[one coherent package-imported command],deliveries:[{transactionId,outboxId,transactionDigest,requestId}]}`. `basis` is required (below). Append the source package atomically first, then synchronously attempt only the listed saved outboxes. At most four requests and 32 total explicitly enumerated non-chapter discovery records. Response distinguishes `sourceCommitted:true` from delivery success/failure. A delivery failure never rolls back saved prose. Exact command retry uses existing owner idempotency.
- `POST /writing-delivery`: `{transactionId,outboxId,transactionDigest,requestId}`. Retry/reconcile one exact saved outbox; use the same requestId after ambiguity. No paths, commands, owner destination or grants supplied by browser.
- `GET /writing-delivery?transactionId=...&outboxId=...`: current source/receipt status. Optional `verifyDestination=true` performs bounded read-only owner index verification. No GET saves a receipt.
- CLI equivalents: `continuity-writing-commit --file`, `continuity-writing-delivery --file`; read status through `continuity-delivery-status --transaction-id --outbox-id [--verify-destination true]`.

Use existing `writing-transaction` under `fields.writing`, schema `hapa.write-time-knowledge.v1`, with outbox entry `{owner:"hapa-second-brain",recordIds:[...],status:"pending",idempotencyKey:"..."}`. recordIds must refer to explicit `changes` in that transaction, maximum 32. No chapter text is published to discovery. Actual prose remains in its owner.

Receipt contract will be `hapa.writing-discovery-delivery.v1`, stored as service-owned append-only Foundry plan revisions. State: pending/delivered/failed; freshness separately marks changed source or stale destination. A client cannot forge an owner acknowledgement by importing a receipt record.

Writer flow: retrieve exact basis → author prose/knowledge coverage → commit coherently with explicit delivery request → verify source commit, delivery and fresh readback → retrieve the next packet → record actual input consumption only when it happens. If transport is ambiguous reconcile stable command/request identities before retry; if source digests changed, retrieve/rebase rather than replay stale bytes.

No semantic acceptance, canon change or native identity binding occurs through this commit/delivery workflow. Pending proposals still require their separate review. Cross-origin/main-process transport needs parent coordination with the desktop owner; this lane does not expand CORS or grants.

## Exact authenticated desktop contract (October 5 continuation)

Run fetch only inside the isolated `http://127.0.0.1:8800` owner-origin Chromium view, with `credentials: "same-origin"`. Bootstrap empty `POST /session/first-party` and header `X-Hapa-Intent: first-party-session`; Chromium supplies exact Origin/Host and `Sec-Fetch-Site: same-origin`. The **session** cookie `hapa_wisdom_session` is HttpOnly and never read/copied. For a mutation, the fixed trusted owner-view script reads only its session-bound **CSRF** cookie `hapa_wisdom_csrf` and sends `X-Hapa-CSRF: <that cookie value>` with `Content-Type: application/json`. CSRF/session material stays in that view, never crosses IPC or enters logs, packets, receipts or the Writer renderer. The existing browser API uses this double-submit mechanism; no new credential bridge is needed.

One coalesced rebootstrap/retry is allowed only after typed pre-dispatch `csrf_validation_failed` or authentication rejection. Do not replay after timeout/server/transport ambiguity. Reconcile source command IDs and the delivery request ID first.

`basis` fields are exactly: `{editionId, chapterId, branchId, asOfSequence, packetDigest, recordIds, readerCut}`. `recordIds` contains the extra IDs used in the original packet query, not the returned closure; default `[]`. `readerCut` is `null` or `[book,chapter,scene]`; default `null`. `asOfSequence` and `packetDigest` come from that response. Omit neither explicit default. The server recreates the historical packet, verifies its digest and injects a tail-bound checkpoint in the same atomic append as the package. Changes after that basis reject the first commit. Exact retries use the same `commitId`, commands, basis and delivery request IDs.

Every submitted writing transaction must use that edition, chapter and branch; its `inputPins` contains **all** returned packet `recordPins`; its `changes` pins **all** resulting records in the package except the transaction itself (include the chapter and scene checkpoint). The transaction's own digest is computed from the normalized native record fields, not metadata: `status`, `order`, `fields`, `links`, `id`, `type`, `title`, `content`, using owner canonical sorted compact JSON SHA-256. Prefer existing validation/readback helpers instead of guessing serialization. A body can contain pending proposals but cannot accept/reject them or assert an owner delivery receipt.

Commit response: `{ok, sourceCommitted:true, commit:{appended,deduplicated,eventIds,...}, deliveries:[...], packetDigest,nextAction}`. `ok:false` with `sourceCommitted:true` means the exact owner source is saved but at least one delivery failed; show both facts. A pre-commit exception returns the ordinary `{ok:false,code,error}` and no sourceCommitted claim. Ambiguous transport needs readback, not inference.

Delivery status: `{schemaVersion,projectId,transactionId,outboxId,status,sourceFresh,destinationFresh,destinationVerification,receipt,lastVerifiedAt?}`. `status` is pending/delivered/failed. `sourceFresh:false` means a transaction or delivered record changed. `destinationFresh:null` / `not-checked-now` is the default: an old acknowledgement is not a current index check. Explicit `verifyDestination=true` returns `checked-now` with true/false and bounded check/error detail. GET never stores a receipt. `receipt.fields.delivery` binds the exact four request keys, sourcePins, attempt number, checkedAt, destination document revisions/body hashes and error.

Fresh packets include `deliveries`; missing/failed/stale-source receipts add `writing-delivery-incomplete` blockers. These are author-only packets and declarations, not evidence of character knowledge or actual cognition. The desktop lane should persist its actual consumption declaration only after it reads the returned next packet into the next writing request. No token or full private packet should appear in operational logs.


## Owner installation and bounded process boundary

Server configuration lives at `~/.hapa-wisdom-studio/writing-discovery/config.json`; it is never supplied by the browser. Exact fields: `schemaVersion` (`hapa.writing-discovery-delivery.v1`), `projectIds` (explicit allowlist), `cliPath` (existing Second Brain protocol_catalog.py), `cliSha256`, `database` (existing owner SQLite DB), `sourceRoot` (installed private directory). Missing configuration fails visibly after durable source commit. The fixed-root projection retains content-addressed history and moves derived current pointers only. Prior snapshot sources remain separate.

Only the pinned existing owner CLI writes Second Brain. It uses one child at a time, depth one, at most two sequential calls per delivery, 30-second deadlines, explicit -I/-B Python arguments, no shell, a two-key environment including a worker-role recursion sentinel, and bounded terminate/kill/wait cleanup. No automatic retries or daemon. A root lock prevents simultaneous projection mutations. The owner retains its 32-document, 256-KiB-per-document and 2-MiB-total limits. Prose chapters cannot be sent to discovery by this route.

Failure can occur after source commit or destination apply; reconcile the same request ID and verify destination before retry. Each attempt appends pending plus delivered/failed receipt revisions without repeating source changes or destination revisions. GET verification performs one read-only catalog check and never acknowledges delivery itself. Source files/manifest drift, stale indexed bodies/FTS, changed CLI hash, destination ownership conflict and unavailable configuration are visible failures. No deletion removes source history: a revised/retracted record is delivered as another attributed revision.

Validation: `tests/test_story_writing_delivery.py`, `tests/test_story_writing.py` and `tests/test_story_continuity_http.py`. Set `HAPA_TEST_PROTOCOL_CATALOG` only for the file-based synthetic integration test; every test destination is temporary. The runtime ignores this test variable. CLI delivery refuses --dry-run to prevent a copied source DB from writing a live destination.
