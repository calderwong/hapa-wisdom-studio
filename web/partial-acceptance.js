const partialAcceptanceUIState = {
  projectId: null,
  recovery: null,
  orphans: null,
  selectedAcceptanceId: null,
  aggregate: null,
  template: null,
  replay: null,
  busy: false,
  loadToken: 0,
};

const partialAcceptanceStoreVersion = 'hapa-partial-merge-acceptance/1.0.0';
const partialAcceptanceActor = 'human:authenticated-operator';
const partialAcceptanceDomains = [
  'character', 'relationship', 'world', 'timeline', 'inventory', 'injury',
  'ability', 'knowledge', 'promise-open-loop', 'causality', 'canon-constraint',
];

const partialSelectionAuthority = {
  scope: 'human-partial-selection-and-derived-branch-handoff-only',
  humanSelectionRequired: true,
  humanSelectionVerified: true,
  selectionIsFinalForBoundPreview: true,
  selectionAppendOnly: true,
  separateDerivedBranchDiffRequired: true,
  separateAcceptedHeadDecisionRequired: true,
  originalDiffAcceptanceBlocked: true,
  applyAllowed: false,
  derivedBranchCreated: false,
  derivedDiffCreated: false,
  manuscriptMutationPerformed: false,
  storyStateMutationPerformed: false,
  canonMutationPerformed: false,
  acceptedHeadMutationPerformed: false,
  externalTicketMutationPerformed: false,
  externalMutationPerformed: false,
  providerInference: 'not-invoked',
  avatarParticipation: 'not-invoked',
};

const partialRewriteReviewAuthority = {
  scope: 'trusted-read-only-rewrite-review',
  readOnly: true,
  proposalOnly: true,
  humanDecisionRequired: true,
  mergeAllowed: false,
  applyAllowed: false,
  acceptedHeadMutationPerformed: false,
  manuscriptVersionCreated: false,
  storyStateMutationPerformed: false,
  canonMutationPerformed: false,
  cardExperienceMutationPerformed: false,
  externalMutationPerformed: false,
  providerInvocationPerformed: false,
  avatarParticipation: 'not-invoked',
};

const partialMaterializationAuthority = {
  state: 'sealed-partial-derived-candidate',
  proposalOnly: true,
  humanPartialSelectionVerified: true,
  sourceWriterSentinelVerified: true,
  derivedCandidateSentinelClaimed: false,
  separateAcceptedHeadDecisionRequired: true,
  acceptedHeadMutationPerformed: false,
  manuscriptVersionCreated: false,
  storyStateMutationPerformed: false,
  canonMutationPerformed: false,
  cardExperienceMutationPerformed: false,
  externalMutationPerformed: false,
  providerInvocationPerformed: false,
  avatarParticipation: 'not-invoked',
};

const partialDerivedSentinelAuthority = {
  outputDisposition: 'partial-derived-continuity-eligibility-gate',
  proposalOnly: true,
  independentDerivedCandidateAssessment: true,
  sourceWriterSentinelPreservedAsProvenance: true,
  mergePerformed: false,
  applyPerformed: false,
  acceptedHeadMutationPerformed: false,
  canonMutationPerformed: false,
  storyStateMutationPerformed: false,
  cardExperienceMutationPerformed: false,
  externalMutationPerformed: false,
  humanMergeDecisionRequired: true,
  producerSelfCertificationAllowed: false,
  providerInvocationPerformed: false,
  avatarParticipation: 'not-invoked',
};

const partialAcceptedHeadAuthority = {
  state: 'explicit-human-accepted-head-decision',
  proposalOnly: false,
  humanPartialSelectionVerified: true,
  humanAcceptedHeadDecisionVerified: true,
  acceptedHeadMutationPerformed: true,
  manuscriptVersionCreated: true,
  storyStateMutationPerformed: false,
  canonMutationPerformed: false,
  cardExperienceMutationPerformed: false,
  externalMutationPerformed: false,
  providerInvocationPerformed: false,
  avatarParticipation: 'not-invoked',
  derivedCandidateSentinelVerified: true,
};

const partialOrphanDispositionAuthority = {
  state: 'durably-disposed-as-inert-preserved',
  cleanupPerformed: false,
  artifactDeletionPerformed: false,
  branchDeletionPerformed: false,
  manuscriptVersionDeletionPerformed: false,
  acceptedHeadMutationPerformed: false,
  storyStateMutationPerformed: false,
  canonMutationPerformed: false,
  externalMutationPerformed: false,
};

function partialAcceptancePanel() {
  return $('#partial-acceptance-panel');
}

function partialAcceptanceCanonical(value) {
  if (value === null || typeof value !== 'object') return JSON.stringify(value);
  if (Array.isArray(value)) return `[${value.map(partialAcceptanceCanonical).join(',')}]`;
  const keys = Object.keys(value).filter(key => value[key] !== undefined).sort();
  return `{${keys.map(key => `${JSON.stringify(key)}:${partialAcceptanceCanonical(value[key])}`).join(',')}}`;
}

function partialAcceptanceExact(actual, expected, label) {
  if (partialAcceptanceCanonical(actual) !== partialAcceptanceCanonical(expected)) {
    throw new Error(`${label} did not match the exact closed contract.`);
  }
}

function partialAcceptanceId(value, label) {
  if (typeof value !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9._:-]{0,239}$/.test(value)) {
    throw new Error(`${label} is not one stable identifier.`);
  }
  return value;
}

function partialAcceptanceDigest(value, label) {
  if (typeof value !== 'string' || !/^[a-f0-9]{64}$/.test(value)) {
    throw new Error(`${label} is not one exact SHA-256 digest.`);
  }
  return value;
}

async function partialAcceptanceSha256(value) {
  const bytes = new TextEncoder().encode(String(value));
  const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map(item => item.toString(16).padStart(2, '0')).join('');
}

async function partialAcceptanceDocumentDigest(value) {
  return partialAcceptanceSha256(partialAcceptanceCanonical(value));
}

async function partialAcceptanceAssertSealed(record, label) {
  partialAcceptanceDigest(record?.recordDigest, `${label} record digest`);
  const body = Object.fromEntries(Object.entries(record).filter(([key]) => key !== 'recordDigest'));
  const expected = await partialAcceptanceDocumentDigest(body);
  if (record.recordDigest !== expected) throw new Error(`${label} failed browser-side digest verification.`);
}

function partialAcceptanceStamp(prefix) {
  const token = crypto.randomUUID
    ? crypto.randomUUID()
    : [...crypto.getRandomValues(new Uint8Array(16))].map(item => item.toString(16).padStart(2, '0')).join('');
  return `${prefix}-${token}`;
}

function partialAcceptanceShortDigest(value) {
  return partialAcceptanceDigest(value, 'displayed digest').slice(0, 16) + '…';
}

function partialAcceptanceStatusLabel(value) {
  return String(value || 'unknown').replaceAll('-', ' ').replaceAll('_', ' ').toUpperCase();
}

function partialAcceptanceSetBusy(busy, message = null) {
  partialAcceptanceUIState.busy = busy;
  const panel = partialAcceptancePanel();
  if (panel) panel.setAttribute('aria-busy', busy ? 'true' : 'false');
  if (message && $('#partial-acceptance-status')) $('#partial-acceptance-status').textContent = message;
}

function partialAcceptanceSetStatus(message, blocked = false) {
  const status = $('#partial-acceptance-status');
  if (!status) return;
  status.textContent = message;
  status.className = `mode-readiness${blocked ? ' blocked' : ''}`;
}

function partialAcceptanceSourceSnapshot() {
  const partial = state.partialMerge;
  const review = typeof rewriteVariantState === 'undefined' ? null : rewriteVariantState.review;
  if (!state.projectId) throw new Error('Create or choose a Studio first.');
  if (!partial) throw new Error('Select one current Partial Decision in the Changes view.');
  if (!review) throw new Error('Select one matching editable Rewrite proposal and wait for its trusted review.');
  if (partial.schemaVersion !== 'hapa.partial-merge.v1' || partial.projectId !== state.projectId) {
    throw new Error('The selected Partial Decision does not belong to the active Studio.');
  }
  partialAcceptanceExact(partial.authority, partialSelectionAuthority, 'Partial Decision authority');
  if (typeof assertRewriteReviewAuthority === 'function') {
    assertRewriteReviewAuthority(review, state.projectId, review.rewriteVariantId);
  }
  partialAcceptanceExact(review.authority, partialRewriteReviewAuthority, 'Rewrite review authority');
  if (review.projectId !== state.projectId
    || review.rewriteVariantId !== rewriteVariantState.selectedId
    || review.selectedRevisionIsCurrent !== true) {
    throw new Error('The trusted Rewrite review is not the exact current selected proposal.');
  }
  if (partial.sourceStatus?.current !== true || partial.derivedBranchReadiness?.eligible !== true) {
    throw new Error('The selected Partial Decision is historical because an exact source binding moved.');
  }
  if (partial.projectedCandidate?.materialization?.state !== 'inert-not-materialized'
    || partial.projectedCandidate.materialization.acceptedHeadDecisionPerformed !== false) {
    throw new Error('The selected Partial Decision did not return the inert pre-materialization contract.');
  }
  const acceptedProse = partial.proseComparisons.filter(item => item.disposition === 'accept');
  const discardedProse = partial.proseComparisons.filter(item => item.disposition === 'discard');
  const acceptedStoryState = partial.storyStateComparisons.filter(item => item.disposition === 'accept');
  if (!acceptedProse.length || !discardedProse.length || acceptedStoryState.length) {
    throw new Error('Trusted materialization requires accepted and discarded prose, with no accepted Story-state operation.');
  }
  const partialDiff = partial.revision?.sourceBindings?.diff;
  const rewriteRevision = review.rewrite?.selectedRevision;
  const rewriteDiff = review.proseDiff?.branchDiff;
  if (!partialDiff || !rewriteRevision?.candidate || !rewriteDiff
    || partialDiff.diffId !== rewriteRevision.candidate.diffId
    || partialDiff.diffRecordDigest !== rewriteRevision.candidate.diffRecordDigest
    || partialDiff.diffId !== rewriteDiff.diffId
    || partialDiff.diffRecordDigest !== rewriteDiff.recordDigest) {
    throw new Error('The Partial Decision and Rewrite review do not bind the same exact BranchDiff.');
  }
  const head = partial.revision?.sourceBindings?.acceptedHead;
  if (!head
    || partialAcceptanceCanonical(head) !== partialAcceptanceCanonical(review.eligibility?.expectedHead)
    || partialAcceptanceCanonical(head) !== partialAcceptanceCanonical(review.eligibility?.currentHead)) {
    throw new Error('The Partial Decision and Rewrite review do not bind the same exact current accepted head.');
  }
  const sentinel = review.continuitySentinel;
  if (review.eligibility?.eligible !== true
    || sentinel?.state !== 'assessed'
    || sentinel.appliesToSelectedCandidate !== true
    || sentinel.replayValid !== true
    || sentinel.sourceStale !== false
    || sentinel.mergeEligible !== true
    || sentinel.mergeEligibility !== 'eligible-for-separate-human-merge-review') {
    throw new Error('The matching source Writer candidate does not have a current passing Continuity Sentinel.');
  }
  const writer = review.provenance?.writer?.variant;
  partialAcceptanceId(writer?.variantId, 'Writer variant ID');
  partialAcceptanceDigest(writer?.recordDigest, 'Writer variant record digest');
  partialAcceptanceId(sentinel.revisionId, 'source Sentinel revision ID');
  partialAcceptanceDigest(sentinel.recordDigest, 'source Sentinel record digest');
  partialAcceptanceDigest(rewriteRevision.recordDigest, 'Rewrite revision record digest');
  partialAcceptanceDigest(partial.revision.recordDigest, 'Partial Decision record digest');
  partialAcceptanceDigest(head.manuscriptDigest, 'accepted head digest');
  return {partial, review, rewriteRevision, writer, sentinel, head, acceptedProse, discardedProse};
}

function partialAcceptanceRequestFromSource(source, rationale) {
  const stamp = partialAcceptanceStamp('ui-partial-acceptance');
  return {
    schemaVersion: 'hapa.partial-merge-acceptance-request.v1',
    acceptanceId: stamp,
    partialMergeRevisionId: source.partial.revision.revisionId,
    expectedPartialMergeRecordDigest: source.partial.revision.recordDigest,
    rewriteVariantId: source.review.rewriteVariantId,
    rewriteRevisionId: source.rewriteRevision.revisionId,
    expectedRewriteRevisionRecordDigest: source.rewriteRevision.recordDigest,
    expectedWriterVariantId: source.writer.variantId,
    expectedWriterVariantRecordDigest: source.writer.recordDigest,
    expectedSentinelRevisionId: source.sentinel.revisionId,
    expectedSentinelRecordDigest: source.sentinel.recordDigest,
    derivedBranchId: `branch-${stamp}`,
    derivedDiffId: `diff-${stamp}`,
    decisionId: `decision-${stamp}`,
    decision: 'accept',
    expectedHeadVersionId: source.head.manuscriptVersionId,
    expectedHeadDigest: source.head.manuscriptDigest,
    idempotencyKey: `materialize-${stamp}`,
    rationale,
  };
}

function partialAcceptanceRequestFromAggregate(aggregate) {
  const materialization = aggregate.materialization;
  return {
    schemaVersion: 'hapa.partial-merge-acceptance-request.v1',
    acceptanceId: aggregate.acceptanceId,
    partialMergeRevisionId: materialization.partialMerge.revisionId,
    expectedPartialMergeRecordDigest: materialization.partialMerge.recordDigest,
    rewriteVariantId: materialization.rewrite.rewriteVariantId,
    rewriteRevisionId: materialization.rewrite.revisionId,
    expectedRewriteRevisionRecordDigest: materialization.rewrite.recordDigest,
    expectedWriterVariantId: materialization.writer.variantId,
    expectedWriterVariantRecordDigest: materialization.writer.recordDigest,
    expectedSentinelRevisionId: materialization.sentinel.revisionId,
    expectedSentinelRecordDigest: materialization.sentinel.recordDigest,
    derivedBranchId: materialization.derivedCandidate.branchId,
    derivedDiffId: materialization.derivedCandidate.diffId,
    decisionId: materialization.decision.decisionId,
    decision: materialization.decision.decision,
    expectedHeadVersionId: materialization.expectedHead.manuscriptVersionId,
    expectedHeadDigest: materialization.expectedHead.manuscriptDigest,
    idempotencyKey: materialization.request.idempotencyKey,
    rationale: materialization.decision.rationale,
  };
}

function postPartialAcceptance(projectId, partialMergeId, request) {
  return api(`/v1/projects/${encodeURIComponent(projectId)}/partial-merges/${encodeURIComponent(partialMergeId)}/acceptances`, {method:'POST', body:JSON.stringify(request)});
}

async function partialAcceptanceAssertToolAuthority(binding, expected, label) {
  partialAcceptanceId(binding?.recordId, `${label} authority record ID`);
  partialAcceptanceDigest(binding?.recordDigest, `${label} authority record digest`);
  partialAcceptanceDigest(binding?.targetDigest, `${label} authority target digest`);
  if (binding.decision !== 'allow' || typeof binding.policyVersion !== 'string') {
    throw new Error(`${label} did not return an allowing Tool Authority binding.`);
  }
  const replay = await api(`/v1/projects/${encodeURIComponent(expected.projectId)}/tool-authority/audit/${encodeURIComponent(binding.recordId)}/replay`, {cache:'no-store'});
  const record = replay?.record;
  if (replay?.schemaVersion !== 'hapa.tool-authority-audit-replay.v1'
    || replay.recordId !== binding.recordId
    || replay.valid !== true
    || !Array.isArray(replay.errors)
    || replay.errors.length
    || replay.mutationPerformed !== false
    || record?.recordId !== binding.recordId
    || record.recordDigest !== binding.recordDigest
    || record.targetDigest !== binding.targetDigest
    || record.decision !== 'allow'
    || record.policyVersion !== binding.policyVersion
    || record.scope !== expected.scope
    || record.action !== expected.action
    || record.exactTarget?.projectId !== expected.projectId
    || record.exactTarget.resourceType !== expected.resourceType
    || record.exactTarget.resourceId !== expected.resourceId
    || record.exactTarget.subjectId !== expected.subjectId
    || record.exactTarget.operation !== expected.operation
    || record.exactTarget.expectedStateDigest !== expected.expectedStateDigest
    || record.bodyPersisted !== false
    || record.externalMutationPerformed !== false) {
    throw new Error(`${label} Tool Authority replay did not match the exact operation.`);
  }
  await partialAcceptanceAssertSealed(record, `${label} Tool Authority record`);
  return replay;
}

async function partialAcceptanceAssertDerivedRevision(revision, aggregate, template = null) {
  const materialization = aggregate.materialization;
  if (revision?.schemaVersion !== 'hapa.partial-merge-derived-sentinel-revision.v1'
    || revision.storeVersion !== partialAcceptanceStoreVersion
    || revision.projectId !== aggregate.projectId
    || revision.acceptanceId !== aggregate.acceptanceId
    || revision.sourceBinding?.materialization?.acceptanceId !== aggregate.acceptanceId
    || revision.sourceBinding.materialization.recordDigest !== materialization.recordDigest
    || revision.sourceBinding.materialization.partialMergeRevisionId !== materialization.partialMerge.revisionId
    || revision.sourceBinding.derivedCandidate?.branchId !== materialization.derivedCandidate.branchId
    || revision.sourceBinding.derivedCandidate.branchRecordDigest !== materialization.derivedCandidate.branchRecordDigest
    || revision.sourceBinding.derivedCandidate.diffId !== materialization.derivedCandidate.diffId
    || revision.sourceBinding.derivedCandidate.diffRecordDigest !== materialization.derivedCandidate.diffRecordDigest
    || revision.sourceBinding.derivedCandidate.targetSnapshotReferenceId !== materialization.derivedCandidate.targetSnapshotReferenceId
    || revision.sourceBinding.derivedCandidate.targetDigest !== materialization.derivedCandidate.targetDigest
    || partialAcceptanceCanonical(revision.sourceBinding.acceptedBase) !== partialAcceptanceCanonical(materialization.expectedHead)
    || revision.sourceBinding.sourceWriterSentinel?.revisionId !== materialization.sentinel.revisionId
    || revision.sourceBinding.sourceWriterSentinel.recordDigest !== materialization.sentinel.recordDigest
    || revision.reasoningParticipant?.actorId !== partialAcceptanceActor
    || revision.reasoningParticipant.participantType !== 'human'
    || revision.reasoningParticipant.providerInference !== 'not-asserted'
    || revision.reasoningParticipant.avatarParticipation !== 'not-invoked'
    || typeof revision.verdict?.mergeEligible !== 'boolean'
    || revision.verdict.humanMergeDecisionRequired !== true
    || revision.verdict.producerSelfCertificationAllowed !== false) {
    throw new Error('Derived Sentinel revision did not match the exact materialized candidate.');
  }
  partialAcceptanceExact(revision.authority, partialDerivedSentinelAuthority, 'derived Sentinel authority');
  if (template) {
    if (partialAcceptanceCanonical(revision.sourceBinding) !== partialAcceptanceCanonical(template.sourceBinding)
      || revision.parentRevisionId !== (template.latestRevision?.revisionId || null)
      || revision.parentRevisionDigest !== (template.latestRevision?.recordDigest || null)) {
      throw new Error('Derived Sentinel revision did not bind the exact current template and parent.');
    }
  }
  await partialAcceptanceAssertSealed(revision, 'derived Sentinel revision');
}

async function partialAcceptanceAssertAggregate(aggregate, projectId, acceptanceId, request = null) {
  const states = new Set([
    'materialized-awaiting-derived-sentinel', 'derived-sentinel-blocked',
    'derived-sentinel-recorded-awaiting-decision', 'accepted-head-recorded-awaiting-result', 'accepted',
  ]);
  const materialization = aggregate?.materialization;
  if (aggregate?.schemaVersion !== 'hapa.partial-merge-acceptance-view.v2'
    || aggregate.storeVersion !== partialAcceptanceStoreVersion
    || aggregate.projectId !== projectId
    || aggregate.acceptanceId !== acceptanceId
    || !states.has(aggregate.state)
    || materialization?.schemaVersion !== 'hapa.partial-merge-materialization.v1'
    || materialization.storeVersion !== partialAcceptanceStoreVersion
    || materialization.projectId !== projectId
    || materialization.acceptanceId !== acceptanceId
    || materialization.derivedCandidate?.diffId !== materialization.decision?.proposalId
    || materialization.decision.proposalType !== 'branch-diff'
    || materialization.decision.decision !== 'accept'
    || materialization.decision.state !== 'explicit-decision-requested-not-yet-recorded'
    || materialization.decision.actorId !== partialAcceptanceActor
    || partialAcceptanceCanonical(materialization.decision.expectedHead) !== partialAcceptanceCanonical(materialization.expectedHead)
    || materialization.decision.requestDigest !== materialization.request?.requestDigest
    || materialization.actorId !== partialAcceptanceActor) {
    throw new Error('Partial acceptance aggregate did not match its exact project, acceptance, diff, and current-head identities.');
  }
  partialAcceptanceExact(materialization.authority, partialMaterializationAuthority, 'materialization authority');
  await partialAcceptanceAssertSealed(materialization, 'partial-derived materialization');
  partialAcceptanceDigest(materialization.derivedCandidate.targetDigest, 'derived target digest');
  partialAcceptanceDigest(materialization.expectedHead.manuscriptDigest, 'materialization head digest');
  partialAcceptanceDigest(materialization.request.requestDigest, 'materialization request digest');
  if (request) {
    const requestDigest = await partialAcceptanceDocumentDigest(request);
    if (request.acceptanceId !== acceptanceId
      || request.partialMergeRevisionId !== materialization.partialMerge.revisionId
      || request.expectedPartialMergeRecordDigest !== materialization.partialMerge.recordDigest
      || request.rewriteVariantId !== materialization.rewrite.rewriteVariantId
      || request.rewriteRevisionId !== materialization.rewrite.revisionId
      || request.expectedRewriteRevisionRecordDigest !== materialization.rewrite.recordDigest
      || request.expectedWriterVariantId !== materialization.writer.variantId
      || request.expectedWriterVariantRecordDigest !== materialization.writer.recordDigest
      || request.expectedSentinelRevisionId !== materialization.sentinel.revisionId
      || request.expectedSentinelRecordDigest !== materialization.sentinel.recordDigest
      || request.derivedBranchId !== materialization.derivedCandidate.branchId
      || request.derivedDiffId !== materialization.derivedCandidate.diffId
      || request.decisionId !== materialization.decision.decisionId
      || request.expectedHeadVersionId !== materialization.expectedHead.manuscriptVersionId
      || request.expectedHeadDigest !== materialization.expectedHead.manuscriptDigest
      || request.idempotencyKey !== materialization.request.idempotencyKey
      || request.rationale !== materialization.decision.rationale
      || requestDigest !== materialization.request.requestDigest) {
      throw new Error('Materialization did not seal the exact browser-submitted human decision.');
    }
  }
  await partialAcceptanceAssertToolAuthority(materialization.toolAuthority?.branch, {
    projectId, scope:'revision-branch', action:'branch', resourceType:'revision-branch',
    resourceId:materialization.derivedCandidate.branchId, subjectId:null, operation:'create',
    expectedStateDigest:materialization.expectedHead.manuscriptDigest,
  }, 'derived branch');
  await partialAcceptanceAssertToolAuthority(materialization.toolAuthority?.diff, {
    projectId, scope:'revision-branch', action:'propose', resourceType:'branch-diff',
    resourceId:materialization.derivedCandidate.diffId, subjectId:materialization.derivedCandidate.branchId,
    operation:'create', expectedStateDigest:materialization.expectedHead.manuscriptDigest,
  }, 'derived diff');
  if (aggregate.derivedSentinel !== null) {
    await partialAcceptanceAssertDerivedRevision(aggregate.derivedSentinel, aggregate);
  } else if (!['materialized-awaiting-derived-sentinel'].includes(aggregate.state)) {
    throw new Error('Acceptance state claimed progress without a derived Sentinel revision.');
  }
  if (aggregate.acceptance !== null) {
    const acceptance = aggregate.acceptance;
    if (acceptance.schemaVersion !== 'hapa.partial-merge-acceptance.v2'
      || acceptance.storeVersion !== partialAcceptanceStoreVersion
      || acceptance.projectId !== projectId
      || acceptance.acceptanceId !== acceptanceId
      || acceptance.materializationRecordDigest !== materialization.recordDigest
      || acceptance.derivedSentinel?.revisionId !== aggregate.derivedSentinel?.revisionId
      || acceptance.derivedSentinel.recordDigest !== aggregate.derivedSentinel.recordDigest
      || acceptance.derivedSentinel.mergeEligible !== true
      || acceptance.derivedSentinel.mergeEligibility !== 'eligible-for-separate-human-merge-review'
      || acceptance.decision?.decisionId !== materialization.decision.decisionId
      || acceptance.decision.decision !== 'accept'
      || partialAcceptanceCanonical(acceptance.previousAcceptedHead) !== partialAcceptanceCanonical(materialization.expectedHead)
      || acceptance.resultingHead?.manuscriptDigest !== materialization.derivedCandidate.targetDigest
      || acceptance.rollbackLineage?.previousAcceptedVersionId !== materialization.expectedHead.manuscriptVersionId
      || acceptance.rollbackLineage.createdAcceptedVersionId !== acceptance.resultingHead.manuscriptVersionId
      || acceptance.rollbackLineage.futureRollbackUsesAppendOnlyProposal !== true
      || acceptance.actorId !== partialAcceptanceActor
      || aggregate.state !== 'accepted') {
      throw new Error('Accepted result did not bind the exact materialization, Sentinel, decision, and resulting head.');
    }
    partialAcceptanceExact(acceptance.authority, partialAcceptedHeadAuthority, 'accepted-head authority');
    await partialAcceptanceAssertSealed(acceptance, 'partial accepted-head result');
    await partialAcceptanceAssertToolAuthority(acceptance.decision.toolAuthority, {
      projectId, scope:'accepted-head', action:'merge', resourceType:'accepted-head',
      resourceId:materialization.decision.decisionId, subjectId:materialization.derivedCandidate.diffId,
      operation:'accept', expectedStateDigest:materialization.expectedHead.manuscriptDigest,
    }, 'accepted head');
  } else if (aggregate.state === 'accepted') {
    throw new Error('Acceptance state claimed completion without an accepted-head result.');
  }
  return aggregate;
}

function partialAcceptanceAssertTemplate(template, aggregate) {
  const materialization = aggregate.materialization;
  if (template?.schemaVersion !== 'hapa.partial-merge-derived-sentinel-template.v1'
    || template.storeVersion !== partialAcceptanceStoreVersion
    || template.projectId !== aggregate.projectId
    || template.acceptanceId !== aggregate.acceptanceId
    || template.expectedMaterializationRecordDigest !== materialization.recordDigest
    || template.expectedDerivedDiffId !== materialization.derivedCandidate.diffId
    || template.expectedDerivedDiffRecordDigest !== materialization.derivedCandidate.diffRecordDigest
    || template.expectedDerivedTargetDigest !== materialization.derivedCandidate.targetDigest
    || template.expectedSourceSentinelRevisionId !== materialization.sentinel.revisionId
    || template.expectedSourceSentinelRecordDigest !== materialization.sentinel.recordDigest
    || template.sourceBinding?.materialization?.recordDigest !== materialization.recordDigest
    || template.sourceBinding.derivedCandidate?.diffId !== materialization.derivedCandidate.diffId
    || template.sourceBinding.derivedCandidate.diffRecordDigest !== materialization.derivedCandidate.diffRecordDigest
    || template.sourceBinding.derivedCandidate.targetDigest !== materialization.derivedCandidate.targetDigest
    || partialAcceptanceCanonical(template.sourceBinding.acceptedBase) !== partialAcceptanceCanonical(materialization.expectedHead)
    || partialAcceptanceCanonical(template.requiredDomains) !== partialAcceptanceCanonical(partialAcceptanceDomains)
    || !Array.isArray(template.sourceOperationIds)
    || !template.sourceOperationIds.length
    || !Array.isArray(template.requiredCanonConstraints)) {
    throw new Error('Derived Sentinel template did not match the exact materialization, diff, target, head, and source Sentinel.');
  }
  partialAcceptanceDigest(template.expectedConstitutionDigest, 'current constitution digest');
  partialAcceptanceExact(template.authority, partialDerivedSentinelAuthority, 'derived Sentinel template authority');
  if (aggregate.derivedSentinel) {
    if (template.latestRevision?.revisionId !== aggregate.derivedSentinel.revisionId
      || template.latestRevision.recordDigest !== aggregate.derivedSentinel.recordDigest
      || template.latestRevision.mergeEligible !== aggregate.derivedSentinel.verdict.mergeEligible) {
      throw new Error('Derived Sentinel template did not bind the exact latest reassessment tail.');
    }
  } else if (template.latestRevision !== null) {
    throw new Error('Derived Sentinel template invented an unrecorded parent revision.');
  }
  return template;
}

function partialAcceptanceAssertOrphanDisposition(disposition, orphan, projectId) {
  const expectedDiscovery = {
    orphanKey: orphan.orphanKey,
    projectId: orphan.projectId,
    state: orphan.state,
    stage: orphan.stage,
    artifacts: orphan.artifacts,
    branch: orphan.branch,
    diff: orphan.diff,
    decisionIds: orphan.decisionIds,
    acceptedHeadMutationObserved: orphan.acceptedHeadMutationObserved,
  };
  if (disposition?.schemaVersion !== 'hapa.partial-merge-acceptance-orphan-disposition.v1'
    || disposition.storeVersion !== partialAcceptanceStoreVersion
    || disposition.projectId !== projectId
    || disposition.orphanKey !== orphan.orphanKey
    || disposition.discoveryDigest !== orphan.discoveryDigest
    || disposition.action !== 'preserve-inert'
    || disposition.actorId !== partialAcceptanceActor
    || partialAcceptanceCanonical(disposition.discovery) !== partialAcceptanceCanonical(expectedDiscovery)) {
    throw new Error('Orphan disposition did not bind the exact discovery and preserve-inert action.');
  }
  partialAcceptanceExact(disposition.authority, partialOrphanDispositionAuthority, 'orphan disposition authority');
}

async function partialAcceptanceAssertOrphanScan(scan, projectId) {
  if (scan?.schemaVersion !== 'hapa.partial-merge-acceptance-orphan-scan.v1'
    || scan.storeVersion !== partialAcceptanceStoreVersion
    || scan.projectId !== projectId
    || !Array.isArray(scan.items)
    || scan.count !== scan.items.length
    || scan.writePerformed !== false) {
    throw new Error('Orphan scan did not match the exact active Studio and read-only contract.');
  }
  const keys = new Set();
  let undisposed = 0;
  let invalid = 0;
  for (const orphan of scan.items) {
    partialAcceptanceId(orphan.orphanKey, 'orphan key');
    partialAcceptanceDigest(orphan.discoveryDigest, 'orphan discovery digest');
    if (keys.has(orphan.orphanKey)
      || orphan.projectId !== projectId
      || orphan.state !== 'inert-unattached-pre-materialization'
      || !['artifacts-only', 'artifacts-branch', 'artifacts-branch-diff-candidate'].includes(orphan.stage)
      || !Array.isArray(orphan.artifacts)
      || !orphan.artifacts.length
      || typeof orphan.valid !== 'boolean'
      || typeof orphan.safeDispositionAllowed !== 'boolean') {
      throw new Error('Orphan scan contained a duplicate, cross-project, or malformed discovery.');
    }
    keys.add(orphan.orphanKey);
    if (!orphan.valid) invalid += 1;
    if (!orphan.disposition) undisposed += 1;
    if (orphan.disposition) {
      partialAcceptanceAssertOrphanDisposition(orphan.disposition, orphan, projectId);
      await partialAcceptanceAssertSealed(orphan.disposition, 'preserve-inert orphan disposition');
    }
  }
  if (scan.undisposedCount !== undisposed || scan.invalidCount !== invalid) {
    throw new Error('Orphan scan counts did not match the exact returned discoveries.');
  }
  return scan;
}

async function partialAcceptanceLoadAggregate(acceptanceId) {
  const projectId = state.projectId;
  const aggregate = await api(`/v1/projects/${encodeURIComponent(projectId)}/partial-merge-acceptances/${encodeURIComponent(acceptanceId)}`, {cache:'no-store'});
  await partialAcceptanceAssertAggregate(aggregate, projectId, acceptanceId);
  let template = null;
  if (['materialized-awaiting-derived-sentinel', 'derived-sentinel-blocked', 'derived-sentinel-recorded-awaiting-decision'].includes(aggregate.state)) {
    template = await api(`/v1/projects/${encodeURIComponent(projectId)}/partial-merge-acceptances/${encodeURIComponent(acceptanceId)}/derived-sentinel-template`, {cache:'no-store'});
    partialAcceptanceAssertTemplate(template, aggregate);
  }
  return {aggregate, template};
}

async function loadPartialAcceptanceWorkbench({focus = false, showToast = false} = {}) {
  const projectId = state.projectId;
  if (!projectId) {
    partialAcceptanceUIState.projectId = null;
    partialAcceptanceUIState.recovery = null;
    partialAcceptanceUIState.orphans = null;
    partialAcceptanceUIState.aggregate = null;
    partialAcceptanceUIState.template = null;
    partialAcceptanceUIState.selectedAcceptanceId = null;
    renderPartialAcceptanceWorkbench();
    return;
  }
  const token = ++partialAcceptanceUIState.loadToken;
  partialAcceptanceSetBusy(true, 'Verifying exact acceptance, Sentinel, authority, and orphan custody…');
  try {
    if (partialAcceptanceUIState.projectId !== projectId) {
      partialAcceptanceUIState.projectId = projectId;
      partialAcceptanceUIState.selectedAcceptanceId = null;
      partialAcceptanceUIState.aggregate = null;
      partialAcceptanceUIState.template = null;
      partialAcceptanceUIState.replay = null;
    }
    const [recovery, orphans] = await Promise.all([
      api(`/v1/projects/${encodeURIComponent(projectId)}/partial-merge-acceptances/recovery`, {cache:'no-store'}),
      api(`/v1/projects/${encodeURIComponent(projectId)}/partial-merge-acceptances/orphans`, {cache:'no-store'}),
    ]);
    if (token !== partialAcceptanceUIState.loadToken || projectId !== state.projectId) return;
    if (recovery?.schemaVersion !== 'hapa.partial-merge-acceptance-recovery.v2'
      || recovery.storeVersion !== partialAcceptanceStoreVersion
      || recovery.projectId !== projectId
      || !Array.isArray(recovery.items)
      || recovery.count !== recovery.items.length
      || typeof recovery.valid !== 'boolean'
      || recovery.repairPerformed !== false
      || recovery.writePerformed !== false) {
      throw new Error('Acceptance recovery did not return the exact read-only active-Studio contract.');
    }
    await partialAcceptanceAssertOrphanScan(orphans, projectId);
    if (partialAcceptanceCanonical(recovery.orphanDiscovery) !== partialAcceptanceCanonical(orphans)) {
      throw new Error('Acceptance recovery and direct orphan scan did not return the same deterministic discovery.');
    }
    const ids = new Set();
    recovery.items.forEach(item => {
      partialAcceptanceId(item.acceptanceId, 'recovery acceptance ID');
      if (ids.has(item.acceptanceId) || typeof item.valid !== 'boolean') {
        throw new Error('Acceptance recovery returned duplicate or malformed records.');
      }
      ids.add(item.acceptanceId);
    });
    partialAcceptanceUIState.recovery = recovery;
    partialAcceptanceUIState.orphans = orphans;
    if (partialAcceptanceUIState.selectedAcceptanceId && !ids.has(partialAcceptanceUIState.selectedAcceptanceId)) {
      partialAcceptanceUIState.selectedAcceptanceId = null;
    }
    if (!partialAcceptanceUIState.selectedAcceptanceId && recovery.items.length) {
      partialAcceptanceUIState.selectedAcceptanceId = recovery.items[recovery.items.length - 1].acceptanceId;
    }
    if (partialAcceptanceUIState.selectedAcceptanceId) {
      const loaded = await partialAcceptanceLoadAggregate(partialAcceptanceUIState.selectedAcceptanceId);
      if (token !== partialAcceptanceUIState.loadToken || projectId !== state.projectId) return;
      partialAcceptanceUIState.aggregate = loaded.aggregate;
      partialAcceptanceUIState.template = loaded.template;
    } else {
      partialAcceptanceUIState.aggregate = null;
      partialAcceptanceUIState.template = null;
    }
    renderPartialAcceptanceWorkbench();
    if (focus) {
      scrollToElement(partialAcceptancePanel(), 'start');
      focusSoon($('#partial-acceptance-workbench'));
    }
    if (showToast) {
      const issues = recovery.items.filter(item => !item.valid).length + orphans.undisposedCount;
      toast(issues
        ? `${formatNumber(issues)} partial-acceptance custody item${issues === 1 ? '' : 's'} need attention`
        : `${formatNumber(recovery.count)} partial-acceptance record${recovery.count === 1 ? '' : 's'} verified · no history rewritten`,
      {assertive:Boolean(issues)});
    }
  } catch (error) {
    if (token !== partialAcceptanceUIState.loadToken) return;
    partialAcceptanceUIState.aggregate = null;
    partialAcceptanceUIState.template = null;
    partialAcceptanceSetStatus(`Acceptance workbench failed closed: ${error.message}`, true);
    $('#partial-acceptance-workbench').innerHTML = `<div class="partial-acceptance-error" role="alert">${esc(error.message)} No fallback identities or inferred authority were used.</div>`;
    toast(error.message, {assertive:true});
  } finally {
    if (token === partialAcceptanceUIState.loadToken) partialAcceptanceSetBusy(false);
  }
}

async function selectPartialAcceptance(acceptanceId) {
  if (!state.projectId || partialAcceptanceUIState.busy) return;
  partialAcceptanceUIState.selectedAcceptanceId = acceptanceId;
  partialAcceptanceSetBusy(true, 'Loading and replaying the exact selected acceptance…');
  try {
    const loaded = await partialAcceptanceLoadAggregate(acceptanceId);
    if (acceptanceId !== partialAcceptanceUIState.selectedAcceptanceId || state.projectId !== partialAcceptanceUIState.projectId) return;
    partialAcceptanceUIState.aggregate = loaded.aggregate;
    partialAcceptanceUIState.template = loaded.template;
    partialAcceptanceUIState.replay = null;
    renderPartialAcceptanceWorkbench();
    scrollToElement(partialAcceptancePanel(), 'start');
    focusSoon($('#partial-acceptance-workbench'));
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Selected acceptance failed closed: ${error.message}`, true);
  } finally {
    partialAcceptanceSetBusy(false);
  }
}

function partialAcceptanceRenderList() {
  const list = $('#partial-acceptance-list');
  if (!list) return;
  const items = partialAcceptanceUIState.recovery?.items || [];
  list.innerHTML = items.length ? items.map(item => {
    const selected = item.acceptanceId === partialAcceptanceUIState.selectedAcceptanceId;
    const status = item.valid ? partialAcceptanceStatusLabel(item.state) : 'INTEGRITY INVALID';
    return `<button class="partial-acceptance-row${selected ? ' is-selected' : ''}" type="button" data-partial-acceptance-id="${esc(item.acceptanceId)}" aria-pressed="${selected}"><span>${esc(status)}</span><strong>${esc(item.acceptanceId)}</strong><small>materialization ${esc(item.materializationRecordDigest ? partialAcceptanceShortDigest(item.materializationRecordDigest) : 'not recorded')}<br>derived Sentinel ${esc(item.derivedSentinelRevisionId || 'not recorded')}<br>decision ${esc(item.decisionId || 'not recorded')}</small></button>`;
  }).join('') : '<div class="empty-state">No trusted partial acceptance has been materialized.</div>';
  $$('[data-partial-acceptance-id]', list).forEach(button => button.addEventListener('click', () => selectPartialAcceptance(button.dataset.partialAcceptanceId)));
}

function partialAcceptanceSourceCard(label, value, detail, ready) {
  return `<article class="partial-acceptance-source-card ${ready ? 'is-ready' : 'is-blocked'}"><span>${esc(label)} · ${ready ? 'EXACT' : 'BLOCKED'}</span><strong>${esc(value)}</strong><small>${esc(detail)}</small></article>`;
}

function renderPartialAcceptanceSource() {
  let source = null;
  let issue = null;
  try { source = partialAcceptanceSourceSnapshot(); } catch (error) { issue = error; }
  const partial = state.partialMerge;
  const review = typeof rewriteVariantState === 'undefined' ? null : rewriteVariantState.review;
  const partialCard = partialAcceptanceSourceCard(
    'Partial decision', partial?.partialMergeId || 'Not selected',
    partial?.revision ? `${partial.revision.revisionId} · ${partialAcceptanceShortDigest(partial.revision.recordDigest)}` : 'Choose a current explicit accept/discard decision above.',
    Boolean(source),
  );
  const rewriteCard = partialAcceptanceSourceCard(
    'Rewrite proposal', review?.rewriteVariantId || 'Not selected',
    review?.rewrite?.selectedRevision ? `${review.rewrite.selectedRevision.revisionId} · ${partialAcceptanceShortDigest(review.rewrite.selectedRevision.recordDigest)}` : 'Choose the matching original Writer-backed rewrite below.',
    Boolean(source),
  );
  const sentinelCard = partialAcceptanceSourceCard(
    'Source Sentinel', review?.continuitySentinel?.revisionId || 'Not passing',
    review?.continuitySentinel?.recordDigest ? `${review.continuitySentinel.mergeEligibility} · ${partialAcceptanceShortDigest(review.continuitySentinel.recordDigest)}` : 'Run a separate source Writer continuity review first.',
    Boolean(source),
  );
  const materialize = source ? `<form class="partial-acceptance-form" id="partial-acceptance-materialize-form">
    <label><span>Why should only these exact accepted spans advance?</span><textarea name="rationale" rows="3" required maxlength="4000" placeholder="Record the human reason for accepting this exact subset after its independent reassessment."></textarea></label>
    <label class="partial-acceptance-confirm"><input name="confirm" type="checkbox" required><span>I explicitly choose this exact subset for a future accepted-head decision. I understand this first step only materializes an inert derived candidate; it does not yet change the manuscript.</span></label>
    <div class="button-row"><button class="primary" type="submit">1 · Materialize exact subset</button></div>
  </form>` : `<div class="partial-acceptance-error" role="status">${esc(issue?.message || 'Exact source selection is incomplete.')}</div>`;
  $('#partial-acceptance-workbench').innerHTML = `<div class="partial-acceptance-record-head"><div><p class="kicker">NEW TRUSTED PARTIAL ACCEPTANCE</p><h4>Bind three exact current sources</h4></div><span class="partial-acceptance-stage-state">${source ? 'READY TO MATERIALIZE' : 'WAITING FOR EXACT SOURCES'}</span></div>
    <div class="partial-acceptance-source-grid">${partialCard}${rewriteCard}${sentinelCard}</div>
    <section class="partial-acceptance-stage" data-state="${source ? 'active' : 'blocked'}"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 1 · INERT CANDIDATE</p><h4>Materialize only the accepted spans</h4></div><span class="partial-acceptance-stage-state">${source ? 'EXPLICIT HUMAN CHOICE REQUIRED' : 'BLOCKED'}</span></div>${materialize}</section>
    <section class="partial-acceptance-stage" data-state="waiting"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 2 · INDEPENDENT CONTINUITY</p><h4>Reassess the derived candidate</h4></div><span class="partial-acceptance-stage-state">WAITING</span></div><p class="fine-print">All eleven domains and every exact accepted operation must be assessed after materialization. The source Writer Sentinel is provenance, not a pass for the subset.</p></section>
    <section class="partial-acceptance-stage" data-state="waiting"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 3 · ACCEPTED HEAD</p><h4>Retry the sealed human decision</h4></div><span class="partial-acceptance-stage-state">WAITING</span></div><p class="fine-print">Only a current passing derived Sentinel tail unlocks the exact retry.</p></section>`;
  $('#partial-acceptance-materialize-form')?.addEventListener('submit', materializePartialAcceptance);
  partialAcceptanceSetStatus(source
    ? 'Exact Partial Decision, Rewrite candidate, source Sentinel, diff, and accepted head agree · materialization is available'
    : (issue?.message || 'Select exact current sources.'), !source);
}

function partialAcceptanceBinding(label, value, digest) {
  return `<div class="partial-acceptance-binding"><span>${esc(label)}</span><strong>${esc(value)}</strong><small>${esc(digest ? `sha256:${digest}` : 'not recorded')}</small></div>`;
}

function partialAcceptanceTemplateDetails(template) {
  if (!template) return '';
  const source = template.sourceBinding;
  return `<details class="partial-derived-template-details"><summary>Inspect exact derived Sentinel template and current tail</summary><dl>
    <div><dt>Acceptance</dt><dd>${esc(template.acceptanceId)}</dd></div>
    <div><dt>Materialization</dt><dd>${esc(template.expectedMaterializationRecordDigest)}</dd></div>
    <div><dt>Derived diff</dt><dd>${esc(template.expectedDerivedDiffId)}<br>${esc(template.expectedDerivedDiffRecordDigest)}</dd></div>
    <div><dt>Derived target</dt><dd>${esc(template.expectedDerivedTargetDigest)}</dd></div>
    <div><dt>Accepted head</dt><dd>${esc(source.acceptedBase.manuscriptVersionId)}<br>${esc(source.acceptedBase.manuscriptDigest)}</dd></div>
    <div><dt>Source Sentinel</dt><dd>${esc(template.expectedSourceSentinelRevisionId)}<br>${esc(template.expectedSourceSentinelRecordDigest)}</dd></div>
    <div><dt>Constitution</dt><dd>${esc(template.expectedConstitutionDigest)}</dd></div>
    <div><dt>Accepted operations</dt><dd>${template.sourceOperationIds.map(esc).join('<br>')}</dd></div>
    <div><dt>Current reassessment tail</dt><dd>${template.latestRevision ? `${esc(template.latestRevision.revisionId)}<br>${esc(template.latestRevision.recordDigest)}<br>${template.latestRevision.mergeEligible ? 'PASS' : 'BLOCKED'}` : 'No reassessment recorded'}</dd></div>
  </dl></details>`;
}

function partialAcceptanceDomainLabel(domain) {
  const labels = {
    character:'Character', relationship:'Relationships', world:'World rules', timeline:'Timeline',
    inventory:'Possessions', injury:'Injuries', ability:'Abilities', knowledge:'Knowledge',
    'promise-open-loop':'Promises & open loops', causality:'Causality', 'canon-constraint':'Canon constraints',
  };
  return labels[domain] || domain;
}

function partialAcceptanceDerivedForm(template) {
  const domains = template.requiredDomains.map(domain => `<fieldset class="partial-derived-domain" data-derived-domain="${esc(domain)}"><legend>${esc(partialAcceptanceDomainLabel(domain))}</legend><div class="partial-derived-choices" role="radiogroup" aria-label="Assessment for ${esc(partialAcceptanceDomainLabel(domain))}">
      <label class="partial-derived-choice"><input type="radio" name="domain-${esc(domain)}" value="clear"><span><strong>No issue observed</strong><small>Exact evidence was compared; no change, unknown, or conflict was found.</small></span></label>
      <label class="partial-derived-choice"><input type="radio" name="domain-${esc(domain)}" value="unknown"><span><strong>Unresolved</strong><small>Record a high-severity unknown and block acceptance.</small></span></label>
      <label class="partial-derived-choice"><input type="radio" name="domain-${esc(domain)}" value="conflict"><span><strong>Conflict</strong><small>Record a high-severity conflict and block acceptance.</small></span></label>
    </div><label><span class="visually-hidden">Rationale for ${esc(partialAcceptanceDomainLabel(domain))}</span><textarea data-derived-rationale rows="2" required maxlength="20000" placeholder="What did you compare in the exact accepted base and derived candidate?"></textarea></label></fieldset>`).join('');
  const constraints = template.requiredCanonConstraints.length
    ? template.requiredCanonConstraints.map(constraint => `<fieldset class="partial-derived-constraint" data-derived-constraint="${esc(constraint.constraintId)}"><legend>${esc(constraint.criticality)} · ${esc(constraint.statement)}</legend><div class="partial-derived-choices" role="radiogroup" aria-label="Status for ${esc(constraint.statement)}">
        <label class="partial-derived-choice"><input type="radio" name="constraint-${esc(constraint.constraintId)}" value="preserved"><span><strong>Preserved</strong><small>The exact derived candidate keeps this constraint.</small></span></label>
        <label class="partial-derived-choice"><input type="radio" name="constraint-${esc(constraint.constraintId)}" value="unknown"><span><strong>Unknown</strong><small>Block acceptance until this is resolved.</small></span></label>
        <label class="partial-derived-choice"><input type="radio" name="constraint-${esc(constraint.constraintId)}" value="violated"><span><strong>Violated</strong><small>Block acceptance and retain the conflict.</small></span></label>
      </div><label><span class="visually-hidden">Constraint rationale</span><textarea data-constraint-rationale rows="2" required maxlength="20000" placeholder="Explain the exact evidence for this status."></textarea></label></fieldset>`).join('')
    : '<p class="empty-state">No protected invariant or constitution constraint is bound to this source Sentinel.</p>';
  return `<form class="partial-derived-form" id="partial-derived-form">
    <label><span>Independent reassessment summary</span><textarea name="summary" rows="3" required maxlength="8000" placeholder="Summarize what the exact partial-derived candidate changes, preserves, or leaves unresolved."></textarea></label>
    <section aria-labelledby="partial-derived-domain-title"><div class="partial-acceptance-stage-head"><div><p class="kicker">ELEVEN REQUIRED DOMAINS</p><h4 id="partial-derived-domain-title">Choose one explicit result for every domain</h4></div><span class="partial-acceptance-stage-state">NO DEFAULT PASS</span></div><div class="partial-derived-domain-list">${domains}</div></section>
    <section aria-labelledby="partial-derived-constraint-title"><div class="partial-acceptance-stage-head"><div><p class="kicker">PROTECTED CONSTRAINTS</p><h4 id="partial-derived-constraint-title">Resolve every exact bound constraint</h4></div><span class="partial-acceptance-stage-state">${formatNumber(template.requiredCanonConstraints.length)} REQUIRED</span></div><div class="partial-derived-constraint-list">${constraints}</div></section>
    <label class="partial-derived-confirm"><input name="confirm" type="checkbox" required><span>I independently compared the exact accepted base with the post-materialization derived candidate, assessed every accepted operation and all eleven domains, and did not inherit the source Writer Sentinel verdict.</span></label>
    <div class="button-row"><button class="primary" type="submit">2 · Append independent reassessment</button></div>
    <p class="fine-print">No provider or Avatar is invoked. “Unresolved,” “Conflict,” “Unknown,” or “Violated” records a blocker; it never silently becomes a pass.</p>
  </form>`;
}

function partialAcceptanceVerdictMarkup(revision) {
  if (!revision) return '<p class="fine-print">No post-materialization reassessment is recorded.</p>';
  const verdict = revision.verdict;
  const counts = verdict.counts;
  const values = [
    ['Critical conflicts', counts.criticalConflicts], ['Critical unknowns', counts.criticalUnknowns],
    ['High conflicts', counts.highConflicts], ['High unknowns', counts.highUnknowns],
    ['Unresolved canon', counts.unresolvedCanon], ['Orphan propagation', counts.orphanPropagation],
  ];
  return `<div class="partial-acceptance-verdict-grid">${values.map(([label, value]) => `<div class="partial-acceptance-readout ${value ? 'is-blocked' : 'is-pass'}"><span>${esc(label)}</span><strong>${formatNumber(value)}</strong><small>${value ? 'BLOCKING' : 'CLEAR'}</small></div>`).join('')}</div>
    <p class="fine-print">Revision ${esc(revision.revisionId)} · ${esc(revision.verdict.mergeEligibility)} · ${esc(partialAcceptanceShortDigest(revision.recordDigest))}</p>`;
}

function partialAcceptanceReplayMarkup(replay) {
  if (!replay) return '';
  return `<details class="partial-acceptance-replay-details" open><summary>Latest read-only replay result</summary><dl>
    <div><dt>State</dt><dd>${esc(partialAcceptanceStatusLabel(replay.state))}</dd></div>
    <div><dt>Materialization</dt><dd>${esc(replay.materializationRecordDigest)}</dd></div>
    <div><dt>Derived diff</dt><dd>${esc(replay.derivedDiffId)}</dd></div>
    <div><dt>Derived Sentinel</dt><dd>${esc(replay.derivedSentinelRevisionId || 'not recorded')}<br>${esc(replay.derivedSentinelRecordDigest || 'not recorded')}</dd></div>
    <div><dt>Decision</dt><dd>${esc(replay.decisionId || 'not recorded')}</dd></div>
    <div><dt>Resulting head</dt><dd>${replay.resultingHead ? `${esc(replay.resultingHead.manuscriptVersionId)}<br>${esc(replay.resultingHead.manuscriptDigest)}` : 'not recorded'}</dd></div>
  </dl></details>`;
}

function renderPartialAcceptanceAggregate() {
  const aggregate = partialAcceptanceUIState.aggregate;
  const template = partialAcceptanceUIState.template;
  const materialization = aggregate.materialization;
  const derived = aggregate.derivedSentinel;
  const accepted = aggregate.acceptance;
  const stageTwoState = derived ? (derived.verdict.mergeEligible ? 'complete' : 'blocked') : 'active';
  const stageThreeState = accepted ? 'complete' : derived?.verdict?.mergeEligible ? 'active' : 'waiting';
  const assessmentForm = ['materialized-awaiting-derived-sentinel', 'derived-sentinel-blocked'].includes(aggregate.state) && template
    ? partialAcceptanceDerivedForm(template)
    : '';
  const retry = !accepted && ['derived-sentinel-recorded-awaiting-decision', 'accepted-head-recorded-awaiting-result'].includes(aggregate.state)
    ? `<form class="partial-acceptance-form" id="partial-acceptance-retry-form"><label class="partial-acceptance-confirm"><input name="confirm" type="checkbox" required><span>I am the authenticated human operator. Retry the exact already sealed accept decision against its bound head; do not substitute a new decision, diff, target, rationale, or identity.</span></label><div class="button-row"><button class="primary" type="submit">3 · Retry sealed head decision</button></div></form>`
    : '';
  const acceptedSummary = accepted ? `<div class="partial-acceptance-binding-grid">
      ${partialAcceptanceBinding('Previous accepted head', accepted.previousAcceptedHead.manuscriptVersionId, accepted.previousAcceptedHead.manuscriptDigest)}
      ${partialAcceptanceBinding('New accepted head', accepted.resultingHead.manuscriptVersionId, accepted.resultingHead.manuscriptDigest)}
      ${partialAcceptanceBinding('Decision', accepted.decision.decisionId, accepted.decision.recordDigest)}
    </div><div class="partial-authority" role="status"><strong>Exact partial subset accepted</strong><span>One new linear manuscript version was created only after the current passing derived Sentinel tail and sealed human decision replayed.</span><small>Story state false · canon false · Card Experience false · provider false · Avatar not invoked · external mutation false.</small></div>` : '';
  $('#partial-acceptance-workbench').innerHTML = `<div class="partial-acceptance-record-head"><div><p class="kicker">APPEND-ONLY TRUSTED PARTIAL ACCEPTANCE</p><h4>${esc(aggregate.acceptanceId)}</h4></div><div class="button-row"><button class="ghost compact" id="partial-acceptance-new" type="button">Use current sources for new acceptance</button><button class="secondary compact" id="partial-acceptance-replay" type="button">Verify exact replay</button></div></div>
    <div class="partial-acceptance-binding-grid">
      ${partialAcceptanceBinding('Partial Decision', materialization.partialMerge.revisionId, materialization.partialMerge.recordDigest)}
      ${partialAcceptanceBinding('Rewrite revision', materialization.rewrite.revisionId, materialization.rewrite.recordDigest)}
      ${partialAcceptanceBinding('Source Writer', materialization.writer.variantId, materialization.writer.recordDigest)}
      ${partialAcceptanceBinding('Source Sentinel', materialization.sentinel.revisionId, materialization.sentinel.recordDigest)}
      ${partialAcceptanceBinding('Derived BranchDiff', materialization.derivedCandidate.diffId, materialization.derivedCandidate.diffRecordDigest)}
      ${partialAcceptanceBinding('Derived target', materialization.derivedCandidate.candidateManuscriptVersionId, materialization.derivedCandidate.targetDigest)}
    </div>
    <section class="partial-acceptance-stage" data-state="complete"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 1 · INERT CANDIDATE</p><h4>Exact accepted spans materialized</h4></div><span class="partial-acceptance-stage-state">COMPLETE · HEAD UNCHANGED</span></div><p class="fine-print">Materialization ${esc(materialization.recordDigest)} · branch ${esc(materialization.derivedCandidate.branchId)} · diff ${esc(materialization.derivedCandidate.diffId)}. The source Writer pass remains provenance only.</p></section>
    <section class="partial-acceptance-stage" data-state="${stageTwoState}"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 2 · INDEPENDENT CONTINUITY</p><h4>Post-materialization derived Sentinel</h4></div><span class="partial-acceptance-stage-state">${derived ? esc(partialAcceptanceStatusLabel(derived.verdict.mergeEligibility)) : 'ASSESSMENT REQUIRED'}</span></div>${partialAcceptanceTemplateDetails(template)}${partialAcceptanceVerdictMarkup(derived)}${assessmentForm}</section>
    <section class="partial-acceptance-stage" data-state="${stageThreeState}"><div class="partial-acceptance-stage-head"><div><p class="kicker">STAGE 3 · ACCEPTED HEAD</p><h4>Exact sealed human decision</h4></div><span class="partial-acceptance-stage-state">${accepted ? 'COMPLETE' : derived?.verdict?.mergeEligible ? 'EXACT RETRY AVAILABLE' : 'WAITING FOR PASS'}</span></div>${retry}${acceptedSummary}</section>
    ${partialAcceptanceReplayMarkup(partialAcceptanceUIState.replay)}
    <p class="fine-print">Human actor ${esc(materialization.actorId)} · request ${esc(materialization.request.requestDigest)} · materialized ${esc(materialization.createdAt)}</p>`;
  $('#partial-acceptance-new')?.addEventListener('click', () => {
    partialAcceptanceUIState.selectedAcceptanceId = null;
    partialAcceptanceUIState.aggregate = null;
    partialAcceptanceUIState.template = null;
    partialAcceptanceUIState.replay = null;
    renderPartialAcceptanceWorkbench();
    focusSoon($('#partial-acceptance-workbench'));
  });
  $('#partial-acceptance-replay')?.addEventListener('click', replayPartialAcceptance);
  $('#partial-derived-form')?.addEventListener('submit', appendPartialDerivedSentinel);
  $('#partial-acceptance-retry-form')?.addEventListener('submit', retryPartialAcceptanceDecision);
  partialAcceptanceSetStatus(`${partialAcceptanceStatusLabel(aggregate.state)} · exact project, diff, target, head, digest, and authority bindings verified`, false);
}

function renderPartialOrphans() {
  const scan = partialAcceptanceUIState.orphans;
  const status = $('#partial-orphan-status');
  const list = $('#partial-orphan-list');
  if (!status || !list) return;
  if (!scan) {
    status.className = 'status-dot amber';
    status.textContent = 'Not scanned';
    list.innerHTML = '<div class="empty-state">Run verification to scan for inert pre-record artifacts, branches, and diffs.</div>';
    return;
  }
  status.className = `status-dot ${scan.undisposedCount || scan.invalidCount ? 'amber' : 'green'}`;
  status.textContent = `${formatNumber(scan.count)} found · ${formatNumber(scan.undisposedCount)} awaiting disposition · ${formatNumber(scan.invalidCount)} invalid`;
  list.innerHTML = scan.items.length ? scan.items.map(orphan => {
    const disposed = orphan.disposition;
    const safe = orphan.valid && orphan.safeDispositionAllowed && orphan.acceptedHeadMutationObserved === false;
    const form = !disposed && safe ? `<form class="partial-orphan-form" data-orphan-form="${esc(orphan.orphanKey)}"><label><span>Why should this unattached work remain preserved and inert?</span><textarea name="reason" rows="2" required maxlength="4000" placeholder="Preserve this crash-recovery material only as inert custody; do not delete or adopt it."></textarea></label><p class="fine-print">No cleanup, deletion, adoption, or authority transfer is permitted.</p><label class="partial-orphan-confirm"><input name="confirm" type="checkbox" required><span>Append preserve-inert custody only. Perform no cleanup, deletion, adoption, accepted-head, Story-state, canon, or external mutation.</span></label><button class="secondary" type="submit">Preserve inert</button></form>` : '';
    const disposition = disposed ? `<p><strong>Disposed as preserve-inert.</strong><br>${esc(disposed.reason)}<br><code>${esc(disposed.recordDigest)}</code></p>` : !safe ? '<p class="partial-acceptance-error">This discovery is invalid or observed accepted-head mutation. No disposition action is offered.</p>' : '';
    return `<article class="partial-orphan-card ${disposed ? 'is-disposed' : ''} ${!orphan.valid ? 'is-invalid' : ''}" data-orphan-key="${esc(orphan.orphanKey)}"><span>${disposed ? 'PRESERVED INERT' : safe ? 'INERT · HUMAN DISPOSITION AVAILABLE' : 'FAIL-CLOSED'}</span><h5>${esc(orphan.orphanKey)}</h5><dl><div><dt>Stage</dt><dd>${esc(orphan.stage)}</dd></div><div><dt>Artifacts</dt><dd>${formatNumber(orphan.artifacts.length)}</dd></div><div><dt>Branch</dt><dd>${esc(orphan.branch?.branchId || 'not created')}</dd></div><div><dt>Diff</dt><dd>${esc(orphan.diff?.diffId || 'not created')}</dd></div><div><dt>Discovery</dt><dd>${esc(orphan.discoveryDigest)}</dd></div></dl>${disposition}${form}</article>`;
  }).join('') : '<div class="empty-state">No unattached partial-materialization artifacts were discovered.</div>';
  $$('[data-orphan-form]', list).forEach(form => form.addEventListener('submit', disposePartialAcceptanceOrphan));
}

function renderPartialAcceptanceWorkbench() {
  partialAcceptanceRenderList();
  renderPartialOrphans();
  if (!state.projectId) {
    partialAcceptanceSetStatus('Choose a Studio to inspect trusted partial acceptance.', true);
    $('#partial-acceptance-workbench').innerHTML = '<div class="empty-state">Choose a Studio with imported writing.</div>';
    return;
  }
  if (partialAcceptanceUIState.aggregate) renderPartialAcceptanceAggregate();
  else renderPartialAcceptanceSource();
}

async function materializePartialAcceptance(event) {
  event.preventDefault();
  if (partialAcceptanceUIState.busy) return;
  const form = event.currentTarget;
  const rationale = form.elements.rationale.value.trim();
  if (!rationale || !form.elements.confirm.checked) {
    focusSoon(!rationale ? form.elements.rationale : form.elements.confirm);
    return toast('A human rationale and explicit materialization confirmation are required.', {assertive:true});
  }
  let source;
  try { source = partialAcceptanceSourceSnapshot(); } catch (error) { return toast(error.message, {assertive:true}); }
  const request = partialAcceptanceRequestFromSource(source, rationale);
  partialAcceptanceSetBusy(true, 'Materializing the exact accepted subset · accepted head remains unchanged…');
  const button = form.querySelector('button[type="submit"]');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Materializing exact subset…';
  try {
    const aggregate = await postPartialAcceptance(state.projectId, source.partial.partialMergeId, request);
    await partialAcceptanceAssertAggregate(aggregate, state.projectId, request.acceptanceId, request);
    if (aggregate.state !== 'materialized-awaiting-derived-sentinel'
      || aggregate.derivedSentinel !== null
      || aggregate.acceptance !== null
      || aggregate.materialization.authority.acceptedHeadMutationPerformed !== false) {
      throw new Error('First materialization did not stop before independent derived Sentinel assessment.');
    }
    partialAcceptanceUIState.selectedAcceptanceId = request.acceptanceId;
    partialAcceptanceUIState.aggregate = aggregate;
    const template = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/partial-merge-acceptances/${encodeURIComponent(request.acceptanceId)}/derived-sentinel-template`, {cache:'no-store'});
    partialAcceptanceAssertTemplate(template, aggregate);
    partialAcceptanceUIState.template = template;
    await loadPartialAcceptanceWorkbench({focus:true});
    toast('Exact subset materialized · accepted head unchanged · independent reassessment required');
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Materialization failed closed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
    partialAcceptanceSetBusy(false);
  }
}

function partialAcceptanceCodePointLength(value) {
  return [...String(value || '')].length;
}

function partialAcceptanceSlice(value, start, end) {
  return [...String(value || '')].slice(start, end).join('');
}

async function partialAcceptanceEvidenceAnchor(text, start, end, id, sourceKind, role) {
  const total = partialAcceptanceCodePointLength(text);
  let anchorStart = Number(start);
  let anchorEnd = Number(end);
  if (anchorStart < 0 || anchorEnd < anchorStart || anchorEnd > total) {
    throw new Error(`Evidence ${id} falls outside its exact bound manuscript.`);
  }
  if (anchorEnd === anchorStart) {
    if (!total) throw new Error('An empty manuscript cannot supply the required non-empty evidence anchor.');
    anchorStart = Math.min(anchorStart, total - 1);
    anchorEnd = anchorStart + 1;
  } else if (anchorEnd - anchorStart > 2048) {
    anchorEnd = anchorStart + 2048;
  }
  const exactText = partialAcceptanceSlice(text, anchorStart, anchorEnd);
  if (!exactText) throw new Error(`Evidence ${id} is empty.`);
  return {
    evidenceId:id,
    sourceKind,
    startOffset:anchorStart,
    endOffset:anchorEnd,
    exactText,
    textDigest:await partialAcceptanceSha256(exactText),
    role,
  };
}

async function partialAcceptanceBuildEvidence(aggregate, template) {
  const materialization = aggregate.materialization;
  const partial = await api(`/v1/projects/${encodeURIComponent(aggregate.projectId)}/partial-merges/${encodeURIComponent(materialization.partialMerge.partialMergeId)}?revision=${encodeURIComponent(materialization.partialMerge.revisionId)}`, {cache:'no-store'});
  if (partial?.projectId !== aggregate.projectId
    || partial.partialMergeId !== materialization.partialMerge.partialMergeId
    || partial.revision?.revisionId !== materialization.partialMerge.revisionId
    || partial.revision.recordDigest !== materialization.partialMerge.recordDigest
    || partial.projectedCandidate?.projectionDigest !== materialization.partialMerge.projectionDigest
    || partial.projectedCandidate.projectedTargetDigest !== materialization.derivedCandidate.targetDigest
    || partialAcceptanceCanonical(partial.revision.sourceBindings.acceptedHead) !== partialAcceptanceCanonical(materialization.expectedHead)) {
    throw new Error('Exact Partial Decision projection moved or failed historical replay.');
  }
  const artifact = await api(`/v1/projects/${encodeURIComponent(aggregate.projectId)}/content-artifacts/${encodeURIComponent(materialization.derivedCandidate.targetSnapshotReferenceId)}/content?representation=text`, {cache:'no-store'});
  if (artifact?.schemaVersion !== 'hapa.content-artifact-read.v1'
    || artifact.projectId !== aggregate.projectId
    || artifact.referenceId !== materialization.derivedCandidate.targetSnapshotReferenceId
    || artifact.artifactDigest !== materialization.derivedCandidate.targetDigest
    || artifact.representation !== 'text'
    || artifact.verified !== true
    || artifact.writePerformed !== false
    || artifact.content !== partial.projectedCandidate.projectedTargetText) {
    throw new Error('Derived candidate content did not match its exact materialization and Partial Decision projection.');
  }
  const baseText = partial.projectedCandidate.baselineText;
  const candidateText = artifact.content;
  if (await partialAcceptanceSha256(baseText) !== materialization.expectedHead.manuscriptDigest
    || await partialAcceptanceSha256(candidateText) !== materialization.derivedCandidate.targetDigest) {
    throw new Error('Accepted base or derived candidate failed browser-side content digest verification.');
  }
  const accepted = partial.proseComparisons
    .filter(item => item.disposition === 'accept')
    .sort((left, right) => left.baseStartOffset - right.baseStartOffset || left.baseEndOffset - right.baseEndOffset || left.operationId.localeCompare(right.operationId));
  const expectedIds = [...template.sourceOperationIds].sort();
  if (partialAcceptanceCanonical(accepted.map(item => item.operationId).sort()) !== partialAcceptanceCanonical(expectedIds)) {
    throw new Error('Derived Sentinel template operations do not match the exact accepted Partial Decision spans.');
  }
  const evidence = [];
  let delta = 0;
  for (const item of accepted) {
    const targetStart = item.baseStartOffset + delta;
    const targetEnd = targetStart + partialAcceptanceCodePointLength(item.afterText);
    if (await partialAcceptanceSha256(partialAcceptanceSlice(baseText, item.baseStartOffset, item.baseEndOffset)) !== item.beforeDigest
      || await partialAcceptanceSha256(partialAcceptanceSlice(candidateText, targetStart, targetEnd)) !== item.afterDigest) {
      throw new Error(`Accepted operation ${item.operationId} failed exact before/after replay.`);
    }
    evidence.push(await partialAcceptanceEvidenceAnchor(baseText, item.baseStartOffset, item.baseEndOffset, `base-${item.operationId}`, 'accepted-base', 'before-state'));
    evidence.push(await partialAcceptanceEvidenceAnchor(candidateText, targetStart, targetEnd, `derived-${item.operationId}`, 'derived-candidate', 'after-state'));
    delta += partialAcceptanceCodePointLength(item.afterText) - (item.baseEndOffset - item.baseStartOffset);
  }
  return {evidence, operationIds:expectedIds};
}

function partialAcceptanceRequiredChoice(fieldset, selector, label) {
  const choice = fieldset.querySelector(`${selector}:checked`);
  const rationale = fieldset.querySelector('textarea').value.trim();
  if (!choice) {
    focusSoon(fieldset.querySelector(selector));
    throw new Error(`${label} requires one explicit result; nothing defaults to pass.`);
  }
  if (!rationale) {
    const area = fieldset.querySelector('textarea');
    area.setAttribute('aria-invalid', 'true');
    focusSoon(area);
    throw new Error(`${label} requires an evidence-based rationale.`);
  }
  return {choice:choice.value, rationale};
}

async function appendPartialDerivedSentinel(event) {
  event.preventDefault();
  if (partialAcceptanceUIState.busy) return;
  const aggregate = partialAcceptanceUIState.aggregate;
  const template = partialAcceptanceUIState.template;
  const form = event.currentTarget;
  if (!aggregate || !template || !['materialized-awaiting-derived-sentinel', 'derived-sentinel-blocked'].includes(aggregate.state)) {
    return toast('Reload the exact current derived Sentinel template first.', {assertive:true});
  }
  let domainInputs;
  let constraintInputs;
  try {
    const summary = form.elements.summary.value.trim();
    if (!summary) throw new Error('Independent reassessment summary is required.');
    if (!form.elements.confirm.checked) throw new Error('Independent reassessment confirmation is required.');
    domainInputs = $$('[data-derived-domain]', form).map(fieldset => ({
      domain:fieldset.dataset.derivedDomain,
      ...partialAcceptanceRequiredChoice(fieldset, 'input[type="radio"]', partialAcceptanceDomainLabel(fieldset.dataset.derivedDomain)),
    }));
    constraintInputs = $$('[data-derived-constraint]', form).map(fieldset => ({
      constraintId:fieldset.dataset.derivedConstraint,
      ...partialAcceptanceRequiredChoice(fieldset, 'input[type="radio"]', `Constraint ${fieldset.dataset.derivedConstraint}`),
    }));
  } catch (error) {
    return toast(error.message, {assertive:true});
  }
  partialAcceptanceSetBusy(true, 'Replaying exact texts and appending the independent derived Sentinel reassessment…');
  const button = form.querySelector('button[type="submit"]');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Verifying every domain…';
  try {
    const evidence = await partialAcceptanceBuildEvidence(aggregate, template);
    const evidenceIds = evidence.evidence.map(item => item.evidenceId);
    const unknowns = [];
    const conflicts = [];
    const domainAssessments = domainInputs.map(input => {
      const key = input.domain.replaceAll('-', ':');
      let unknownIds = [];
      let conflictIds = [];
      let state = 'no-change-observed';
      if (input.choice === 'unknown') {
        const unknownId = `derived-unknown-${key}-${partialAcceptanceStamp('review')}`;
        unknownIds = [unknownId];
        state = 'unknown';
        unknowns.push({unknownId, domain:input.domain, stateKey:`${key}:partial-derived`, question:`What remains unresolved for ${partialAcceptanceDomainLabel(input.domain)} in this exact partial-derived candidate?`, severity:'high', evidenceIds, sourceOperationIds:evidence.operationIds, dependentStateKeys:[], rationale:input.rationale});
      } else if (input.choice === 'conflict') {
        const conflictId = `derived-conflict-${key}-${partialAcceptanceStamp('review')}`;
        conflictIds = [conflictId];
        state = 'conflict';
        conflicts.push({conflictId, domain:input.domain, stateKey:`${key}:partial-derived`, conflictType:'ambiguous-state', severity:'high', changeIds:[], evidenceIds, sourceOperationIds:evidence.operationIds, dependentStateKeys:[], description:input.rationale, remediation:'Resolve this exact conflict in a successor proposal, then append another independent derived Sentinel revision.'});
      }
      return {domain:input.domain, state, changeIds:[], unknownIds, conflictIds, evidenceIds, sourceOperationIds:evidence.operationIds, rationale:input.rationale};
    });
    const constraintById = new Map(constraintInputs.map(item => [item.constraintId, item]));
    const canonConstraints = template.requiredCanonConstraints.map(constraint => {
      const input = constraintById.get(constraint.constraintId);
      if (!input) throw new Error(`Constraint ${constraint.constraintId} was not explicitly assessed.`);
      return {...constraint, status:input.choice, evidenceIds, changeIds:[], rationale:input.rationale};
    });
    const stamp = partialAcceptanceStamp('ui-derived-sentinel');
    const command = {
      schemaVersion:'hapa.partial-merge-derived-sentinel-command.v1',
      acceptanceId:aggregate.acceptanceId,
      revisionId:`revision-${stamp}`,
      requestId:`request-${stamp}`,
      idempotencyKey:`append-${stamp}`,
      expectedMaterializationRecordDigest:template.expectedMaterializationRecordDigest,
      expectedDerivedDiffId:template.expectedDerivedDiffId,
      expectedDerivedDiffRecordDigest:template.expectedDerivedDiffRecordDigest,
      expectedDerivedTargetDigest:template.expectedDerivedTargetDigest,
      expectedSourceSentinelRevisionId:template.expectedSourceSentinelRevisionId,
      expectedSourceSentinelRecordDigest:template.expectedSourceSentinelRecordDigest,
      expectedConstitutionDigest:template.expectedConstitutionDigest,
      expectedParentRevisionId:template.latestRevision?.revisionId || null,
      expectedParentRevisionDigest:template.latestRevision?.recordDigest || null,
      analysis:{summary:form.elements.summary.value.trim(), evidenceAnchors:evidence.evidence, candidateChanges:[], unknowns, conflicts, canonConstraints, propagationEdges:[], domainAssessments},
    };
    const result = await api(`/v1/projects/${encodeURIComponent(aggregate.projectId)}/partial-merge-acceptances/${encodeURIComponent(aggregate.acceptanceId)}/derived-sentinels`, {method:'POST', body:JSON.stringify(command)});
    if (result?.mutationPerformed !== false || typeof result.idempotentReplay !== 'boolean') {
      throw new Error('Derived Sentinel append did not return its closed no-mutation receipt.');
    }
    await partialAcceptanceAssertDerivedRevision(result.revision, aggregate, template);
    if (result.revision.commandDigest !== await partialAcceptanceDocumentDigest(command)) {
      throw new Error('Derived Sentinel revision did not bind the exact submitted command.');
    }
    const expectedPass = unknowns.length === 0
      && conflicts.length === 0
      && canonConstraints.every(item => item.status === 'preserved');
    if (result.revision.verdict.mergeEligible !== expectedPass) {
      throw new Error('Derived Sentinel verdict did not match the explicit blocker records in this reassessment.');
    }
    partialAcceptanceUIState.selectedAcceptanceId = aggregate.acceptanceId;
    await loadPartialAcceptanceWorkbench({focus:true});
    toast(expectedPass
      ? 'Independent derived Sentinel passed · exact sealed human decision may now be retried'
      : 'Independent reassessment recorded with blockers · accepted head remains unchanged',
    {assertive:!expectedPass});
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Derived reassessment failed closed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
    partialAcceptanceSetBusy(false);
  }
}

async function retryPartialAcceptanceDecision(event) {
  event.preventDefault();
  if (partialAcceptanceUIState.busy) return;
  const aggregate = partialAcceptanceUIState.aggregate;
  const form = event.currentTarget;
  if (!aggregate || !form.elements.confirm.checked) {
    return toast('Explicit confirmation of the exact sealed retry is required.', {assertive:true});
  }
  partialAcceptanceSetBusy(true, 'Replaying the exact passing Sentinel tail and sealed human head decision…');
  const button = form.querySelector('button[type="submit"]');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Retrying sealed decision…';
  try {
    const request = partialAcceptanceRequestFromAggregate(aggregate);
    if (await partialAcceptanceDocumentDigest(request) !== aggregate.materialization.request.requestDigest) {
      throw new Error('Recovered acceptance request does not reproduce the exact sealed request digest.');
    }
    const result = await postPartialAcceptance(aggregate.projectId, aggregate.materialization.partialMerge.partialMergeId, request);
    await partialAcceptanceAssertAggregate(result, aggregate.projectId, aggregate.acceptanceId, request);
    if (result.state !== 'accepted' || !result.acceptance) {
      throw new Error(`Exact retry stopped at ${partialAcceptanceStatusLabel(result.state)}; no accepted-head success is claimed.`);
    }
    partialAcceptanceUIState.aggregate = result;
    partialAcceptanceUIState.template = null;
    partialAcceptanceUIState.selectedAcceptanceId = result.acceptanceId;
    await Promise.all([loadManuscript(), loadRevisionControl(), loadPartialMerges(), loadEvents()]);
    await loadPartialAcceptanceWorkbench({focus:true});
    toast('Exact partial subset accepted · one new manuscript head recorded · Story state and canon unchanged');
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Sealed head decision failed closed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
    partialAcceptanceSetBusy(false);
  }
}

async function replayPartialAcceptance() {
  const aggregate = partialAcceptanceUIState.aggregate;
  if (!aggregate || partialAcceptanceUIState.busy) return;
  partialAcceptanceSetBusy(true, 'Replaying materialization, derived Sentinel, Tool Authority, and accepted-head lineage…');
  const button = $('#partial-acceptance-replay');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Verifying exact replay…';
  try {
    const replay = await api(`/v1/projects/${encodeURIComponent(aggregate.projectId)}/partial-merge-acceptances/${encodeURIComponent(aggregate.acceptanceId)}/replay`, {cache:'no-store'});
    const materialization = aggregate.materialization;
    if (replay?.schemaVersion !== 'hapa.partial-merge-acceptance-replay.v2'
      || replay.storeVersion !== partialAcceptanceStoreVersion
      || replay.projectId !== aggregate.projectId
      || replay.acceptanceId !== aggregate.acceptanceId
      || replay.state !== aggregate.state
      || replay.materializationRecordDigest !== materialization.recordDigest
      || replay.partialMergeRevisionId !== materialization.partialMerge.revisionId
      || replay.rewriteRevisionId !== materialization.rewrite.revisionId
      || replay.writerVariantId !== materialization.writer.variantId
      || replay.sentinelRevisionId !== materialization.sentinel.revisionId
      || replay.derivedDiffId !== materialization.derivedCandidate.diffId
      || replay.derivedSentinelRevisionId !== (aggregate.derivedSentinel?.revisionId || null)
      || replay.derivedSentinelRecordDigest !== (aggregate.derivedSentinel?.recordDigest || null)
      || replay.derivedSentinelMergeEligible !== (aggregate.derivedSentinel?.verdict?.mergeEligible ?? null)
      || replay.decisionId !== (aggregate.acceptance?.decision?.decisionId || (aggregate.state === 'accepted-head-recorded-awaiting-result' ? materialization.decision.decisionId : null))
      || partialAcceptanceCanonical(replay.resultingHead) !== partialAcceptanceCanonical(aggregate.acceptance?.resultingHead || null)
      || replay.valid !== true
      || replay.writePerformed !== false) {
      throw new Error('Acceptance replay did not match the exact selected aggregate identities and no-write contract.');
    }
    if (aggregate.derivedSentinel) {
      const derivedReplay = await api(`/v1/projects/${encodeURIComponent(aggregate.projectId)}/partial-merge-acceptances/${encodeURIComponent(aggregate.acceptanceId)}/derived-sentinel-replay`, {cache:'no-store'});
      if (derivedReplay?.schemaVersion !== 'hapa.partial-merge-derived-sentinel-replay.v1'
        || derivedReplay.storeVersion !== partialAcceptanceStoreVersion
        || derivedReplay.projectId !== aggregate.projectId
        || derivedReplay.acceptanceId !== aggregate.acceptanceId
        || derivedReplay.valid !== true
        || derivedReplay.latestRevisionId !== aggregate.derivedSentinel.revisionId
        || derivedReplay.latestRecordDigest !== aggregate.derivedSentinel.recordDigest
        || derivedReplay.latestMergeEligible !== aggregate.derivedSentinel.verdict.mergeEligible
        || derivedReplay.latestMergeEligibility !== aggregate.derivedSentinel.verdict.mergeEligibility
        || derivedReplay.mutationPerformed !== false) {
        throw new Error('Derived Sentinel replay did not match the exact latest reassessment tail.');
      }
      partialAcceptanceExact(derivedReplay.authority, partialDerivedSentinelAuthority, 'derived Sentinel replay authority');
    }
    partialAcceptanceUIState.replay = replay;
    renderPartialAcceptanceWorkbench();
    toast('Exact partial acceptance replay verified · no mutation performed');
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Replay failed closed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
    partialAcceptanceSetBusy(false);
  }
}

async function disposePartialAcceptanceOrphan(event) {
  event.preventDefault();
  if (partialAcceptanceUIState.busy) return;
  const form = event.currentTarget;
  const orphan = partialAcceptanceUIState.orphans?.items?.find(item => item.orphanKey === form.dataset.orphanForm);
  const reason = form.elements.reason.value.trim();
  if (!orphan || orphan.projectId !== state.projectId
    || orphan.valid !== true
    || orphan.safeDispositionAllowed !== true
    || orphan.acceptedHeadMutationObserved !== false
    || orphan.disposition !== null) {
    return toast('This exact orphan is not eligible for preserve-inert disposition.', {assertive:true});
  }
  if (!reason || !form.elements.confirm.checked) {
    return toast('A reason and explicit preserve-inert confirmation are required.', {assertive:true});
  }
  const stamp = partialAcceptanceStamp('ui-orphan-disposition');
  const request = {
    schemaVersion:'hapa.partial-merge-acceptance-orphan-disposition-request.v1',
    dispositionId:stamp,
    orphanKey:orphan.orphanKey,
    expectedDiscoveryDigest:orphan.discoveryDigest,
    action:'preserve-inert',
    reason,
    idempotencyKey:`append-${stamp}`,
  };
  partialAcceptanceSetBusy(true, 'Appending exact preserve-inert custody · no cleanup or deletion…');
  const button = form.querySelector('button[type="submit"]');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Preserving inert…';
  try {
    const disposition = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/partial-merge-acceptances/orphans/dispositions`, {method:'POST', body:JSON.stringify(request)});
    partialAcceptanceAssertOrphanDisposition(disposition, orphan, state.projectId);
    if (disposition.dispositionId !== request.dispositionId
      || disposition.idempotencyKey !== request.idempotencyKey
      || disposition.reason !== request.reason) {
      throw new Error('Orphan disposition did not bind the exact submitted human custody request.');
    }
    await partialAcceptanceAssertSealed(disposition, 'preserve-inert orphan disposition');
    await loadPartialAcceptanceWorkbench({showToast:false});
    toast('Orphan preserved inert · no artifact, branch, version, head, Story state, or canon was deleted or adopted');
  } catch (error) {
    toast(error.message, {assertive:true});
    partialAcceptanceSetStatus(`Orphan disposition failed closed: ${error.message}`, true);
  } finally {
    button.disabled = false;
    button.textContent = label;
    partialAcceptanceSetBusy(false);
  }
}

function bindPartialAcceptanceUI() {
  const panel = partialAcceptancePanel();
  if (!panel || panel.dataset.initialized === 'true') return;
  panel.dataset.initialized = 'true';
  $('#partial-acceptance-refresh')?.addEventListener('click', () => loadPartialAcceptanceWorkbench({showToast:true}));
  $('#partial-acceptance-recover')?.addEventListener('click', () => loadPartialAcceptanceWorkbench({showToast:true, focus:true}));
  $('[data-view="changes"]')?.addEventListener('click', () => loadPartialAcceptanceWorkbench());
  document.addEventListener('click', event => {
    if (event.target.closest('[data-partial-merge], [data-rewrite-variant]')) {
      window.setTimeout(() => {
        if (!partialAcceptanceUIState.aggregate) renderPartialAcceptanceWorkbench();
      }, 0);
    }
  });
  renderPartialAcceptanceWorkbench();
}

document.addEventListener('DOMContentLoaded', bindPartialAcceptanceUI);
