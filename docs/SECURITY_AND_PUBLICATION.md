# Security and Publication Boundary

The complete MWP-070 privacy, untrusted-data, custody, retention, revocation,
and deletion-limit statement is in
[`SECURITY_PRIVACY_RELEASE_GATES_2026-09-20.md`](SECURITY_PRIVACY_RELEASE_GATES_2026-09-20.md).

- The service binds to loopback unless a complete non-loopback TLS
  configuration is explicitly supplied. `HAPA_WISDOM_STUDIO_ALLOW_NON_LOOPBACK=1`
  alone is insufficient: the Studio token must contain at least 32 UTF-8
  bytes, `HAPA_WISDOM_STUDIO_PUBLIC_ORIGIN` must be one credential-free HTTPS
  origin on the bound port, and readable `HAPA_WISDOM_STUDIO_TLS_CERT_FILE`
  and `HAPA_WISDOM_STUDIO_TLS_KEY_FILE` values must be present. Invalid or
  partial configuration prevents startup; there is no HTTP downgrade.
- `/health` and static UI assets are public; `/capabilities` and `/v1/*` require
  bearer auth or a same-origin session.
- Browser sessions are signed, time-bounded, HttpOnly, SameSite=Strict cookies.
  A second SameSite cookie carries a session-bound CSRF proof. Every browser
  mutation requires the exact configured Origin plus the same proof in
  `X-Hapa-CSRF`; cross-site Fetch metadata and referrers fail closed. Bearer
  clients authenticate only with `Authorization: Bearer ...` and do not need
  CSRF proof. An invalid Authorization header never falls back to cookies.
- The request boundary rejects unconfigured Host authorities, absolute request
  targets, URL credential fields, transfer encoding, unsupported JSON media
  types, oversized Content-Length values, and incomplete request bodies.
  Default JSON bodies are limited to 1 MiB; explicitly large ingest/content
  routes are limited to 16 MiB. Header and body reads have absolute bounded
  deadlines (default 15 seconds, configurable with
  `HAPA_WISDOM_STUDIO_REQUEST_TIMEOUT_SECONDS` from 0.1 through 120 seconds),
  so a slow drip cannot keep a worker open indefinitely.
- Process-local fixed-window limits are keyed from the connected client IP,
  not caller-controlled forwarding headers, and apply globally plus by route
  class: public, session, static, authenticated read, mutation, expensive
  mutation, and authentication failure. A rejection is HTTP 429 with bounded
  rate metadata and `Retry-After`. Restarting the single-node process resets
  these counters; an approved distributed deployment must provide an
  equivalent trusted edge limit rather than weakening this boundary.
- JSON, static, SSE, and handled error responses carry `Cache-Control:
  no-store`, a deny-by-default CSP, no-referrer policy, clickjacking and MIME
  protections, cross-origin isolation/resource policy, and a restrictive
  permissions policy. TLS mode additionally sends HSTS. The UI uses external
  scripts/styles and fixed CSS classes so strict CSP does not require inline
  script or style exceptions.
- Tokens, SQLite files, imported manuscripts, generated branches, and runtime
  artifacts remain under `~/.hapa-wisdom-studio/` and are ignored by Git.
- Patch-preview list rows and global events are body-free metadata. Exact
  before/after prose is revalidated and returned only by an authenticated,
  project-scoped detail read. Mutation bodies cannot choose actor identity and
  remain protected by the same exact-origin CSRF, request-size, timeout, and
  route-rate boundaries as other Studio writes.
- Manuscripts, private source research, agent prompts/responses, and human
  feedback are private by default. Publication/export requires an explicit
  operator action and content review.
- Never put bearer tokens in query strings, referrers, logs, screenshots, or
  published examples. Studio credentials are accepted only in protected
  headers or cookies; startup/status documents, sanitized public errors, and
  request logs omit credential values and query strings.
- Source files under `boba-tea-strum-set` remain external import evidence. This
  repo documents their hashes and does not silently republish or alter them.
- Overwind publication must use an origin outbox and durable acknowledgement.
  Redis/Elasticsearch cannot be the sole lineage store.
- The memory ownership bridge accepts reference-only payloads. It rejects raw
  body/content/prompt/response fields, secret-bearing values, and absolute
  paths. Enqueueing is never delivery. Only an exact owner receipt bound to the
  receiver node and payload digest advances a contiguous acknowledgement
  cursor; operator-attested receipts are labeled as such and are not
  cryptographic proof.
- Bridge revocation is append-only and changes only the local projection. It
  never claims to retract a prior remote effect without a separate owner
  receipt. Replay and cursor rebuild perform no external mutation.
- Hapa Lore promotion is opt-in and should carry project/privacy scope,
  provenance, and a human approval event.
- Before public release: scan for secrets/private absolute paths, replace local
  roots with Hapa path tokens in publication docs, confirm third-party source
  rights, and exclude private databases/manuscripts.
- The desktop `.hwsbundle` contains only manifest-sealed code, tested web
  assets, schemas, public node metadata/docs, and credential-free runners. It
  explicitly excludes databases, tokens, manuscripts, source research, logs,
  backups, and tests. Installation rejects traversal, symlinks, duplicate or
  unmanifested archive entries, digest drift, and unrelated LaunchAgent/control
  files.
- The LaunchAgent passes only the Python executable, stable service runner, and
  private config path. The Studio bearer value and token-file path are absent
  from process arguments and the plist; the runner reads the private file into
  memory after ownership/mode checks. Status, paths, desktop menu, renderer,
  startup output, and request logs expose neither the bearer value nor its file
  path.
- Upgrade and rollback preserve the live database and append-only stores. They
  require an integrity-checked SQLite backup but never restore it automatically;
  failed release health reactivates earlier code without discarding newer data.
- Current desktop packages are truthfully `unsigned-local`, not code-signed or
  notarized, and require explicit unsigned-local approval. Public distribution
  remains blocked on separately authorized Apple Developer ID signing-key,
  team/bundle/entitlement, and notarization credentials; this repository does
  not request, store, or use them.
