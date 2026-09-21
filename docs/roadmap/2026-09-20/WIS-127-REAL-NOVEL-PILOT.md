# wis-127 — approved real-novel Card pilot

Status: implemented and verified to operational-proxy evidence  
Evidence date: 2026-09-20 America/Los_Angeles / 2026-09-21 UTC  
Quality truth: live mechanics measured; genuine human literary, reader-effect,
and canon quality not measured

## Acceptance mapping

1. **Scope and privacy authority — verified.** The operator granted authority in
   `calder-thread-2026-09-20-operational-proxy-v1` to transfer the relevant
   evidence, remove blocking human-review steps, and act as the operational
   human proxy. The run stayed local, private, and confined to an isolated
   snapshot; no external transmission or live-source write occurred.
2. **Ten comparable Card cycles — verified.** Current `NAR-007` revision
   `cardrev-410bb41f4fde409b` ran over ten ordered, non-overlapping,
   word-balanced spans from one accepted real-novel manuscript version. All ten
   runs completed, produced proposal-only transactions and Card Experience
   receipts, and retained body-free per-span digests.
3. **Outcome and friction review — accepted at the authorized operational
   boundary.** The report records aggregate timings, applicability, evidence
   gaps, and four concrete friction observations. The authorized proxy accepted
   mechanics and the friction report. This is not relabeled as a genuine author
   literary review.
4. **Original acceptance and recovery — verified.** The accepted manuscript
   head, manuscript-version count, source digest, Story Objects, and head
   decisions were unchanged. A private project bundle verified and restored to
   a fresh database with equivalent custody, healthy SQLite integrity, and no
   foreign-key findings.
5. **Evidence classes and truth boundaries — verified.** The body-free receipt
   distinguishes implemented harness, synthetic fixture proof, private live
   execution, operational proxy review, and absent genuine literary/canon
   evidence. No provider or Avatar was invoked and no quality claim was made.

## Authorized private source

- Project ID: `project-811910ca830441db` (`novel`; private name omitted)
- Accepted manuscript version: `msv-99d16e946e02409e`
- Accepted manuscript digest:
  `dd4b0be67be6ae56b24fd08af78c2d66102a8057212e4956218990d848e38f45`
- Source snapshot digest:
  `8f3ee621f4c7915287f2c0d0dbc4314ee35011e2b09289a6db767247e9902891`
- Source size: 964 words; body and absolute source path omitted

## Ten-cycle outcome

The final receipt is
`wis127-real-novel-pilot-report.json`, SHA-256
`f4b37e5b9d8b7feb4ae44a27cb955d34e64b6d37aa804c24a8ad8d452e5f7e62`,
with receipt digest
`81df39d412c9d2a55b7f24e5199ce15a8fe8ee209504203ce0191456b93d1fd7`.
It binds the run to source revision
`8d12d6d5ee43061ee3a3923e94cbb342c3cedcfe`.

| Measure | Result |
| --- | ---: |
| Completed / applicable cycles | 10 / 10 |
| Evidence-free cycles | 4 |
| Analysis runs added | 10 |
| Card run records added | 10 |
| Card Experience events added | 10 |
| Proposal-only transactions / proposals added | 10 / 10 |
| Opportunity tickets added | 6 |
| Lineage events added | 20 |
| Manuscript versions / head decisions / Story Objects added | 0 / 0 / 0 |
| Provider / Avatar invocations | 0 / 0 |
| Total elapsed / mean / maximum cycle | 0.794344 s / 77.295 ms / 88.638 ms |

The working clone digest after the run was
`9352fc554cbebd20162cfa379d8d1116a53927b0cbbed4186e76734d33448dd4`.
The source snapshot remained unchanged.

## Recovery and custody proof

The final private project-bundle drill produced a 618,112-byte archive with
SHA-256
`5bc7cd196a3fc02ff1f5be99db4b3195a0d827b38e395e2baca5f48171b170be`
and manifest digest
`98dbf8bd8fa267274a0bd15b531e626080cbc57a5b138d09a983747d449060cc`.
Create, verify, and fresh restore all returned verified; custody was equivalent.
The scoped database had `integrity_check=ok` and zero foreign-key findings. It
preserved one project, two sources, two manuscript versions, 160 Cards, 11 Card
revisions, 15 Card Experience events, 43 story-state records, five content
artifacts, two decision cases, and 859 lineage events.

The real drill also exposed a prior cross-project traversal defect in WIS-117:
a shared Card could pull a projectless run owned by another project. Commit
`bf81114` now permits projectless descendants only through a project-owned
lineage. The adversarial regression proves the target retains the shared Card
without importing the other project's run.

## Automated evidence

- `66` focused and integration tests passed in `18.015s` across the pilot,
  project-bundle core/API/UI, workspace backup, release and public docs,
  desktop package, Card protocol, Card Experience, and separation of duty.
- The isolated synthetic pilot fixture proves ten-cycle creation, source/head
  immutability, body-free output, and refusal to operate on the live default
  database.
- JSON parsing, report-schema structure checks in the harness tests, restored
  SQLite integrity/foreign-key checks, privacy-string search, and
  `git diff --check` passed.
- `memory doctor` returned SQLite integrity `ok`, replay `ok`, all append-only
  triggers present, and body-free diagnostics. `memory audit` returned replay
  `ok` and no source, accepted-state, canon, or external-write mutation.

## Evidence and authority matrix

| Evidence class | Result |
| --- | --- |
| Harness implemented | Yes |
| Synthetic fixture exercised | Yes |
| Operator-owned private novel exercised | Yes |
| Ten comparable cycles completed | Yes |
| Calder-authorized operational proxy review | Yes |
| Genuine human author literary review | No — not fabricated |
| Literary benefit / reader-effect quality | Not measured |
| Canon judgment or mutation | Not performed |

The card closes under its explicit operational-proxy allowance. Any stronger
claim about usefulness to the author, literary benefit, reader effect, or canon
requires separately supplied genuine-human evidence and belongs in the later
efficacy/quality gate rather than this mechanics pilot.
