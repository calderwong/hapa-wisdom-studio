# Story Foundry Kindle delivery

Contract: `hapa.story-delivery.v1`. Status: local prototype.
Owner: Wisdom Studio's Foundry completion event and `kindle_delivery.py` outbox.
Transport: one bounded handoff to the active writing workflow's authorized Gmail
connector. No recurring Codex chat job, timer or polling loop is used.

## Operator flow

Story Foundry has **Download EPUB**, **Send to Kindle**, explicit draft completion,
and **Kindle settings**.
Save the sender and Kindle destinations, then use Send to Kindle to queue the
current saved chapters. Enable automatic completed-draft queuing to freeze the
EPUB when an explicit completion event is committed. Delivery status and refresh
are in the same panel. The active writer/integrator handles the authorized Gmail
handoff once after completing the draft, as part of that work. Studio does not
contain SMTP credentials or call the Codex connector independently.

The 2026-10-02 chat heartbeat was removed at Calder's request. Do not restore it
or replace it with another poller. Native completion records and the outbox are
durable; they do not wake this chat. Queued manual or completion deliveries wait
for an active authorized mail handoff. Unattended Studio-only sending would
require a separate app-accessible mail transport and is not claimed here.
Disable the checkbox to stop completion-triggered queuing and cancel still-
queued automatic deliveries. Remove destinations to cancel their queued mail.
A message already accepted by Gmail cannot be recalled through this UI.

**Sent** means Gmail returned a message ID. It does not assert Amazon conversion
or appearance on a Kindle. Amazon may require approval of the sender or an
individual document-verification email. Keep those states separate.

## Scope and authorization

This named capability was requested by the operator for both manual sends and
automatic delivery of completed drafts. It is a narrow, project-specific
recurring grant, separate from the generic one-time grants in
[Tool Authority](TOOL_AUTHORITY.md). It authorizes only saved-book EPUBs to the
configured Kindle destinations from the configured account. The transport must
also respect its original human-authorized project/account/recipient scope;
an unexpected new address requires an actual human instruction before sending.
Settings are runtime records, not secrets or addresses embedded in source code.
No publication, canon acceptance, manuscript rewrite, account-security change,
arbitrary attachment, or unrelated email is included.

The attachment uses the shared [Foundry EPUB exporter](STORY_FOUNDRY.md): saved
chapter prose and referenced part headings, with no critique, notes, questions,
planning records, private source paths or external resources. The mailer accepts
at most ten distinct `@kindle.com` destinations and a 16 MiB EPUB. Address identity
comparison is case-insensitive while display spelling is preserved.

## Completion and duplicate handling

An explicit `draft-completed` Foundry command binds the exact current history
tail, book snapshot and full chapter-head digest map. It checks that the saved
book is complete and its prerequisites are current. The completion event and
eligible frozen delivery records commit atomically. Package imports, chapter
saves, notes, critiques, partial checkpoints and reads do not declare completion.
The former `discover` inference is retired. Enabling a setting never catches up
historical editions. Manual sending snapshots the saved book independently of
the completion gate.

At the end of an authorized writing pass: import the final book, verify the
saved chapter heads and human edits, submit the explicit completion, then handle
the newly queued destinations through claim/payload/Gmail/result once. Report
the actual provider result before the author's final handoff. Do not create a
schedule to finish that step later. If no authorized connector is available,
preserve queued status and name the missing transport instead of claiming sent.

Every queued item freezes the EPUB bytes and binds project, book snapshot and
recipient. Repeated clicks/completion requests cannot enqueue that same combination
again. Each destination has its own attempt and receipt so one success does not
hide another failure. Neither a later chapter edit nor a later export can alter
the frozen attachment. The first externally sent edition can be recorded with
`import-sent`, preserving its real Gmail message ID and historical attachment
digest without inventing a prior queue attempt.

Claim is atomic and records `sending` **before** the connector call. A repeated
claim key returns no new claim. No lease expiry reclaims an interrupted attempt.
After a timeout or ambiguous connector result, record `unknown` and reconcile
Gmail before any further action. An existing `sending`, `unknown`, or `sent`
item is never automatically retried. Explicit safe-state requeue is only for
definitively `failed` or `cancelled` items after current
settings are checked; it is never part of the automatic loop.

## Shared API and CLI

Completion uses the existing authenticated Foundry owner:

- `GET /v1/projects/PROJECT/story-foundry/completion-template` returns a consistent
  preview with `data: {label, expectedTailDigest, snapshotDigest, chapterDigests}`,
  `chapterCount` and `wordCount`.
- `POST /v1/projects/PROJECT/story-foundry/complete` takes
  `{idempotencyKey, data: preview.data}`. It rejects a stale preview and atomically
  records completion plus eligible delivery rows. The response includes current
  `completion` and a `delivery` receipt; `transportDispatched: false` truthfully
  identifies the remaining active-workflow email step.
- CLI prefix `python -B -m hapa_wisdom_studio.story_foundry_cli --db DB` supports
  `completion-template --project PROJECT` and
  `complete --project PROJECT --file request.json`. Global `--dry-run` rehearses
  against a consistent temporary copy. Do not submit the template after another
  actor has changed the saved book or discussion tail; refresh deliberately.

Authenticated base route:
`/v1/projects/PROJECT/story-delivery`. Browser writes retain same-origin session
and CSRF checks. CLI uses the local operator boundary. Every mutation requires
an idempotency key; a conflicting reuse fails closed.

| Operation | API | CLI |
| --- | --- | --- |
| Settings, queue and history | `GET` base | `status` |
| Save exact preferences | `POST /config` | `config --file command.json` |
| Queue current saved book | `POST /enqueue` | `enqueue --file command.json` |
| Legacy discovery (retired; never queues) | `POST /discover` | `discover --file command.json` |
| Claim one queued delivery | `POST /claim` | `claim --file command.json` |
| Record transport outcome | `POST /result` | `result --file command.json` |
| Explicit safe-state retry | `POST /requeue` | `requeue --file command.json` |
| Reconcile a confirmed interrupted send | `POST /reconcile` | `reconcile --file command.json` |
| Import a verified earlier send | `POST /import-sent` | `import-sent --file command.json` |
| Verify event and attachment integrity | `GET /replay` | `replay` |
| Claimed payload metadata | `GET /deliveries/ID/payload` | `payload --delivery ID` |
| One attachment chunk | same, `?offset=N` | same, `--offset N` |

CLI prefix:
`python -B -m hapa_wisdom_studio.kindle_delivery_cli --db DB`.
Every operation takes `--project PROJECT`; `--dry-run` before the operation uses
a consistent temporary database backup. Mutation files contain JSON. Config
requires `expectedSettingsDigest` (null initially), `recipients`, `senderEmail`,
and `automaticCompletedDrafts`. Result binds `deliveryId`, `attemptId`, and
`status`; sent requires `messageId`, failed/unknown require a safe `error`.
Requeue requires `deliveryId` and `reason`; reconcile requires `deliveryId`,
the exact `attemptId`, verified `messageId`, and an evidence-bearing `reason`.
These recovery operations are available through the API/CLI; the panel displays
their resulting state. They must not be treated as an unattended retry policy.

Payload access requires a current `sending` claim and rechecks current settings.
Metadata includes sender, recipient, subject, body, filename, MIME type, byte
count and SHA-256. Chunks are 16 KiB raw bytes, independently Base64URL encoded;
decode before joining, then validate the complete byte count and digest. Do not
concatenate their padded encodings. Relay bytes directly between tools; do not
print manuscript/base64 into model-visible logs. Use exactly those verified
frozen bytes in the Gmail attachment, and persist the resulting message ID.

## Custody, recovery and verification

`story_delivery_events` is an append-only hash-linked stream in the existing
owner database. `story_delivery_books` stores immutable frozen attachments.
General Studio events contain only delivery event identity and digests. This
domain does not revise Foundry records, accepted manuscript heads or Card work.
Replay verifies chain, mirror and attachment integrity. Native settings and
delivery receipts survive server and model-context restarts.

The completion event itself is an additional append-only Foundry record; it
does not change chapter prose, accepted manuscript heads or canon. Its chapter
digests make an earlier completion historical when the book is revised.

Backend, CLI and relay do not create processes, workers, threads or network
requests. Tests use synthetic books, temporary databases, bounded concurrent
claim threads and a bounded loopback HTTP fixture with cleanup. UI tests mock
transport; they do not send email. Real provider acceptance and Kindle device
receipt require separately observed evidence and are never inferred from tests.
