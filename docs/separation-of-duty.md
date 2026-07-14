# Writer Separation of Duty

Status: implemented for analysis-run duty planning, Card-Council diagnosis, transaction architecture, and human plan decisions. Branch implementation and blind-evaluation execution remain separate future producers.

## Design audit

The Studio already described Router, Advocate, Architect, Implementer, Blind Reader, Librarian, and Creative Director as logical roles. It also kept legacy editorial proposals proposal-only and forced the shipped API/CLI decision surface through a human operator identity. Before this change, however, an analysis record did not expose a closed, replayable account of which duties actually ran, which identities performed them, whether one actor combined duties, or why the output was ineligible for independent certification.

`hapa.writer-duty-chain.v1` supplies that account without adding a database migration. It is embedded in the immutable analysis output and its digest is copied into the analysis completion event.

## Four required duties

Every persisted analysis run records these lanes in this order:

| Duty | Responsibility | Current analysis state |
| --- | --- | --- |
| `diagnose` | Apply selected Cards to source evidence and produce hypotheses | Executed by the sealed parallel Card Council, or by disclosed deterministic candidate extraction |
| `architect` | Package diagnoses into one reversible revision transaction | Executed by the deterministic Studio transaction packager |
| `implement` | Create a bounded branch proposal | `planned-not-invoked`; analysis creates no prose |
| `evaluate` | Blindly compare implementation and independently certify it | `planned-not-invoked`; analysis creates no certification |

An uninvoked lane still has an explicit assignment. A role-template handle or Registry discovery record may describe eligibility, but its actor and execution identities remain null until a real execution exists.

## Three different identity facts

Each assignment stores three independent fields:

- `assignedRole` is the logical duty (`diagnose`, `architect`, `implement`, or `evaluate`). It is not an actor name.
- `actorIdentity` identifies the stable subject, or records that the seat is only a role template/unbound discovery candidate.
- `executionIdentity` identifies this concrete provider invocation, protocol run, deterministic operation, hardened Avatar job, or human action.

An executed assignment must have an actor identity and a distinct execution ID. A provider-model Card executor remains `provider-model` with `avatarParticipation: not-invoked`, even when its seat carries a resolved Agent Registry discovery document. A Registry actor can be recorded as executed only with a hardened Avatar job and executor-proof digest.

## Compact combined-role execution

Different duties should normally have different actors. Compact operation is allowed only when the sealed record contains one exact `hapa.compact-duty-disclosure.v1` matching:

- the shared actor identity;
- every combined duty in canonical order;
- every concrete execution identity;
- the reason for combination; and
- the authority that combination does not grant.

The built-in deterministic path truthfully discloses that one system actor performs both candidate diagnosis scaffolding and transaction architecture. Those are distinct executions, not invented actors. The disclosure expressly denies implementation, independent evaluation, certification, acceptance, and mutation authority. Removing or mismatching the disclosure fails validation even if every digest is recomputed.

The verified-provider path is separated: the provider-model Card executor performs diagnosis through the atomic peer-blind Council, while the deterministic Studio engine packages architecture. Implementation and evaluation remain uninvoked.

## Independent certification

`hapa.writer-duty-certification.v1` separates:

- the subject role and exact output digest;
- the certifier role;
- the certifier actor identity; and
- the certifier execution identity.

A role cannot certify itself. A different role also cannot certify an output when it reuses the producer's actor identity or execution identity—even when that actor's combined-role work was properly disclosed. Compact disclosure is transparency, not a waiver. The current policy reserves implementation certification for the `evaluate` lane and keeps uncertified outputs proposal-only.

The initial analysis chain contains no certifications because neither implementation nor blind evaluation ran. A future branch/evaluation service must append a separately sealed certification-bearing chain revision or equivalent immutable artifact; it must not rewrite the original analysis chain.

## Human acceptance

Every analysis chain records:

- acceptance authority `human-creative-director-only`;
- required actor type `human`;
- no independent certification yet;
- no accepted-head or canon mutation; and
- state `not-eligible-pending-implementation-and-independent-evaluation`.

The legacy editorial-plan decision path now revalidates the stored chain. An `accept` call from an agent/system actor fails before any proposal, Experience, transaction, or event write. A human may accept the editorial plan, but that decision still creates no manuscript version and grants no accepted-head authority. Macro manuscript acceptance remains exclusively on the explicit human revision-head path after implementation and independent evaluation.

## Contracts

- `schemas/writer-duty-chain.schema.json` — closed four-lane assignment, compact disclosure, certification policy, and human-acceptance envelope.
- `schemas/writer-duty-certification.schema.json` — closed independent-certification record with a static same-role prohibition and stronger runtime identity/execution checks.
- `hapa_wisdom_studio/separation_of_duty.py` — builder, fail-closed validators, and human acceptance-authority gate.

## Remaining limitations

- There is no in-flight UI/API/CLI duty editor or certification endpoint yet; the existing run and run-show surfaces expose the embedded chain automatically.
- Writer/Implementer and Blind Evaluator execution are not implemented by this task and are therefore never marked executed.
- Failed analysis attempts are not persisted, so they do not receive a durable duty-chain row.
- Older analysis rows created before this contract have no duty chain. Shipped API/CLI proposal decisions still use the human operator identity, but direct legacy internal calls cannot be retroactively bound to a chain.
- Hardened Hermes execution proof is understood by the validator, but this task does not connect Hermes jobs to implement/evaluate assignments.
