# Story Foundry Kindle delivery

Contract: `hapa.story-delivery.v1`. Status: local prototype.
Owner: Wisdom Studio's `kindle_delivery.py`; transport: a separately configured
Codex heartbeat using the signed-in Gmail connector.

## Operator flow

Story Foundry has **Download EPUB**, **Send to Kindle**, and **Kindle settings**.
Save the sender and Kindle destinations, then use Send to Kindle to queue the
current saved chapters. Enable **Automatically send completed drafts** to queue
future complete book packages. Delivery status and refresh are in the same panel.
The send button queues mail; the configured Codex heartbeat drains that queue.
The Studio server does not contain SMTP credentials or a hidden mail worker.

The heartbeat must be configured and able to run, with access to Studio's local
database and the correct Gmail account. Its cadence is managed in Codex; Studio
does not claim scheduler health. A saved checkbox alone cannot establish a
scheduler. Disable the checkbox to stop future automatic discovery and cancel
still-queued automatic deliveries. Remove destinations to cancel their queued
mail. A message already accepted by Gmail cannot be recalled through this UI.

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

Automatic discovery starts at the current Foundry event cursor when enabled;
historical drafts are not mailed as a side effect of enabling the setting.
Only a later full-book `package-imported` event qualifies: all current chapter
heads must exactly match that package, the draft must be complete, and its
prerequisites must be current. Individual chapter saves, notes, critiques,
partial checkpoints and reads do not trigger mail. Authors must import a final
complete package after the draft is finished. Manual sending snapshots the
current saved book independently of this completion gate.

Every queued item freezes the EPUB bytes and binds project, book snapshot and
recipient. Repeated clicks/discovery cannot enqueue that same combination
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

Authenticated base route:
`/v1/projects/PROJECT/story-delivery`. Browser writes retain same-origin session
and CSRF checks. CLI uses the local operator boundary. Every mutation requires
an idempotency key; a conflicting reuse fails closed.

| Operation | API | CLI |
| --- | --- | --- |
| Settings, queue and history | `GET` base | `status` |
| Save exact preferences | `POST /config` | `config --file command.json` |
| Queue current saved book | `POST /enqueue` | `enqueue --file command.json` |
| Discover a new complete package | `POST /discover` | `discover --file command.json` |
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

Backend, CLI and relay do not create processes, workers, threads or network
requests. Tests use synthetic books, temporary databases, bounded concurrent
claim threads and a bounded loopback HTTP fixture with cleanup. UI tests mock
transport; they do not send email. Real provider acceptance and Kindle device
receipt require separately observed evidence and are never inferred from tests.
