# Named-Entity and Story-Object Identity Review

`entity_review.py` is an isolated append-only human review ledger for semantic named-entity candidates. Accept, reject, merge, and split are decisions over preserved candidates; they do not create or mutate Story Objects, coreference, manuscript heads, or canon.

Every candidate pins an immutable semantic assertion revision by semantic ID, revision ID, payload digest, and the exact digests of every source evidence anchor in that revision. Optional Character candidates also pin a coreference alias, alias digest, head resolution ID/digest, and projection digest. History replay rejects missing, cross-project, or changed bindings.

Bulk review is fail-closed. Every supplied candidate must occur exactly once in an explicitly enumerated per-item decision. Mixed-confidence or any low-confidence batch requires `explicit-per-item` mode. Accept, merge, or split of a candidate below `0.8` additionally requires that candidate's ID in `lowConfidenceOverrideIds`; rejection never removes the candidate from the projection. Merge and split create non-canon identity projections only.

Canon promotion uses a separate command, table, parent chain, event, and `consul-human-approval` authorization. The authorization scope digest must exactly cover the named review records and identity IDs. Ordinary review records always assert `canonMutationPerformed: false`; promotion records cannot be produced through the review command.

Closed portable contracts are under `schemas/entity-review-*.schema.json` and `schemas/entity-canon-promotion-command.schema.json`. Focused tests are in `tests/test_entity_review.py`.

Integration still required in release-frozen owners: instantiate the store with Character Coreference, add authenticated API/CLI/UI parity, construct human/Consul authority from trusted sessions, register tables and schemas in backups/node metadata, and display all rejected/uncertain candidates with their exact source evidence. No automatic semantic-distillation path should call accept, merge, split, or canon promotion.
