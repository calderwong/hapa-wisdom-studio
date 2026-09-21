const rewriteVariantState = {
  projectId: null,
  template: null,
  list: null,
  selectedId: null,
  detail: null,
  review: null,
  loading: false,
  loadToken: 0,
  detailToken: 0,
  reviewToken: 0,
};

const rewriteVariantRequestVersion = 'hapa.rewrite-variant-revision-request.v1';
const rewriteReviewSchemaVersion = 'hapa.rewrite-review-aggregate.v1';

function rewriteSource() {
  const id = $('#rewrite-variant-source')?.value;
  return (rewriteVariantState.template?.sources || []).find(item => item.writerVariantId === id) || null;
}

function shortRewriteDigest(value) {
  const text = String(value || '');
  return text ? `sha256:${text.slice(0, 14)}…` : 'not recorded';
}

function rewriteStamp(prefix) {
  const token = crypto.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`;
  return `${prefix}-${token}`;
}

function assertRewriteAuthority(document) {
  const authority = document?.authority || document?.rewriteVariant?.authority;
  if (!authority
    || authority.proposalOnly !== true
    || authority.editableByAppendOnlyRevision !== true
    || authority.mergeAllowed !== false
    || authority.applyAllowed !== false
    || authority.acceptedHeadMutationPerformed !== false
    || authority.manuscriptVersionCreated !== false
    || authority.canonMutationPerformed !== false
    || authority.storyStateMutationPerformed !== false
    || authority.cardExperienceMutationPerformed !== false
    || authority.externalMutationPerformed !== false
    || authority.avatarParticipation !== 'not-invoked') {
    throw new Error('The server did not return the closed, proposal-only rewrite authority contract.');
  }
}

function assertRewriteReviewAuthority(document, projectId, rewriteVariantId) {
  const authority = document?.authority;
  if (document?.schemaVersion !== rewriteReviewSchemaVersion
    || document?.projectId !== projectId
    || document?.rewriteVariantId !== rewriteVariantId
    || document?.mutationPerformed !== false
    || !document?.eligibility
    || typeof document.eligibility.eligible !== 'boolean'
    || document.eligibility.humanDecisionRequired !== true
    || typeof document?.proseDiff?.content !== 'string'
    || !Array.isArray(document?.semanticImpact?.unknowns)
    || typeof document?.continuitySentinel?.appliesToSelectedCandidate !== 'boolean'
    || !Array.isArray(document?.affectedStoryObjects?.projectedItems)
    || !Array.isArray(document?.supersession?.history)
    || !document?.provenance?.writer?.variant
    || !document?.toolAuthority?.branchProposal
    || !document?.toolAuthority?.rewriteProposal
    || !document?.toolAuthority?.acceptedHeadDecision
    || !authority
    || authority.readOnly !== true
    || authority.proposalOnly !== true
    || authority.humanDecisionRequired !== true
    || authority.mergeAllowed !== false
    || authority.applyAllowed !== false
    || authority.acceptedHeadMutationPerformed !== false
    || authority.manuscriptVersionCreated !== false
    || authority.storyStateMutationPerformed !== false
    || authority.canonMutationPerformed !== false
    || authority.cardExperienceMutationPerformed !== false
    || authority.externalMutationPerformed !== false
    || authority.providerInvocationPerformed !== false
    || authority.avatarParticipation !== 'not-invoked') {
    throw new Error('The server did not return the closed, trusted read-only rewrite review contract.');
  }
}

function resetRewriteVariants(message = 'Choose a Studio with a sealed Writer alternative.') {
  rewriteVariantState.loadToken += 1;
  rewriteVariantState.detailToken += 1;
  rewriteVariantState.reviewToken += 1;
  rewriteVariantState.loading = false;
  rewriteVariantState.projectId = null;
  rewriteVariantState.template = null;
  rewriteVariantState.list = null;
  rewriteVariantState.selectedId = null;
  rewriteVariantState.detail = null;
  rewriteVariantState.review = null;
  const source = $('#rewrite-variant-source');
  if (source) source.innerHTML = '<option value="">Generate a bounded Writer variant first</option>';
  const mode = $('#rewrite-variant-mode-receipt');
  if (mode) mode.innerHTML = '<option value="">Select the Enhance or Generate receipt</option>';
  if ($('#rewrite-variant-mode-wrap')) $('#rewrite-variant-mode-wrap').hidden = true;
  if ($('#rewrite-variant-capture')) $('#rewrite-variant-capture').disabled = true;
  if ($('#rewrite-variant-status')) {
    $('#rewrite-variant-status').textContent = message;
    $('#rewrite-variant-status').className = 'mode-readiness blocked';
  }
  if ($('#rewrite-variant-list')) $('#rewrite-variant-list').innerHTML = '<div class="empty-state">No editable rewrite proposal has been captured.</div>';
  if ($('#rewrite-variant-detail')) $('#rewrite-variant-detail').innerHTML = '<div class="empty-state">Select a proposal to inspect its exact custody and append-only revisions.</div>';
  if ($('#rewrite-review-status')) {
    $('#rewrite-review-status').textContent = 'NO CANDIDATE SELECTED';
    $('#rewrite-review-status').className = 'status-dot amber';
  }
  if ($('#rewrite-variant-review')) $('#rewrite-variant-review').innerHTML = '<div class="empty-state">Select a rewrite proposal to load its trusted, server-derived review. No eligibility is inferred in the browser.</div>';
}

function renderRewriteVariantSources() {
  const select = $('#rewrite-variant-source');
  const sources = rewriteVariantState.template?.sources || [];
  const prior = select.value;
  if (!sources.length) {
    select.innerHTML = '<option value="">No sealed Writer alternatives are available</option>';
    select.value = '';
    renderRewriteVariantModeReceipts();
    return;
  }
  select.innerHTML = sources.map(item => {
    const mode = item.modeReceipts?.length ? ` · ${item.modeReceipts.map(receipt => receipt.mode).join('/')}` : ' · direct Writer run';
    const stored = item.storedRewriteVariantId ? ' · already kept' : '';
    return `<option value="${esc(item.writerVariantId)}">${esc(item.title)} · ${esc(item.providerId)}/${esc(item.modelId)}${esc(mode)}${esc(stored)}</option>`;
  }).join('');
  const selected = sources.find(item => item.writerVariantId === prior)
    || sources.find(item => !item.storedRewriteVariantId)
    || sources[0];
  select.value = selected.writerVariantId;
  renderRewriteVariantModeReceipts();
}

function renderRewriteVariantModeReceipts() {
  const source = rewriteSource();
  const wrap = $('#rewrite-variant-mode-wrap');
  const select = $('#rewrite-variant-mode-receipt');
  const button = $('#rewrite-variant-capture');
  const status = $('#rewrite-variant-status');
  const receipts = source?.modeReceipts || [];
  wrap.hidden = receipts.length === 0;
  if (receipts.length) {
    select.innerHTML = `<option value="">Select exact receipt</option>${receipts.map(item => `<option value="${esc(item.runId)}" data-digest="${esc(item.recordDigest)}">${esc(String(item.mode).toUpperCase())} · ${esc(item.runId)} · ${esc(shortRewriteDigest(item.recordDigest))}</option>`).join('')}`;
    const requested = source?.createRequest?.modeReceipt?.runId;
    if (requested && receipts.some(item => item.runId === requested)) select.value = requested;
  } else {
    select.innerHTML = '<option value="">Not routed through Mode Orchestration</option>';
  }
  if (!source) {
    button.disabled = true;
    button.textContent = 'Keep as editable proposal';
    status.textContent = 'Generate a bounded Writer alternative first.';
    status.className = 'mode-readiness blocked';
    return;
  }
  if (source.storedRewriteVariantId) {
    button.disabled = false;
    button.textContent = 'Open stored proposal';
    status.textContent = 'This sealed Writer alternative already has one append-only proposal history.';
    status.className = 'mode-readiness';
    return;
  }
  const receiptReady = receipts.length === 0 || Boolean(select.value);
  button.disabled = !receiptReady;
  button.textContent = 'Keep as editable proposal';
  status.textContent = receiptReady
    ? `Ready to preserve ${source.title} as an editable proposal · accepted manuscript remains unchanged`
    : 'Select the exact Enhance or Generate receipt that produced this Writer alternative.';
  status.className = `mode-readiness${receiptReady ? '' : ' blocked'}`;
}

function renderRewriteVariantList() {
  const list = $('#rewrite-variant-list');
  const items = rewriteVariantState.list?.items || [];
  if (!items.length) {
    list.innerHTML = '<div class="empty-state">No editable rewrite proposal has been captured. Keep a sealed Writer alternative above to begin.</div>';
    return;
  }
  list.innerHTML = items.map(item => {
    const revision = item.currentRevision || {};
    const selected = item.rewriteVariantId === rewriteVariantState.selectedId;
    return `<button class="rewrite-variant-row ${selected ? 'is-selected' : ''}" type="button" data-rewrite-variant="${esc(item.rewriteVariantId)}" aria-pressed="${selected}"><strong>${esc(item.title)}</strong><span>R${formatNumber(revision.revisionNumber || 0)} · ${esc(String(revision.action || 'stored').replaceAll('-', ' ').toUpperCase())}</span><small>${esc(revision.summary || 'Exact Writer proposal preserved')}<br>${esc(shortRewriteDigest(revision.recordDigest))}</small></button>`;
  }).join('');
  $$('[data-rewrite-variant]', list).forEach(button => button.addEventListener('click', () => selectRewriteVariant(button.dataset.rewriteVariant, true)));
}

function rewriteRevisionCards(detail) {
  const current = detail.currentRevision || {};
  return (detail.revisions || []).slice().reverse().map(revision => {
    const isCurrent = revision.revisionId === current.revisionId;
    const rollback = !isCurrent
      ? `<button class="ghost compact" type="button" data-rewrite-rollback="${esc(revision.revisionId)}">Append rollback here</button>`
      : '<span class="status-dot">Current tail</span>';
    return `<article class="rewrite-variant-revision ${isCurrent ? 'is-current' : ''}"><div class="rewrite-variant-revision-head"><div><span>REVISION ${formatNumber(revision.revisionNumber)} · ${esc(String(revision.action).replaceAll('-', ' ').toUpperCase())}</span><h5>${esc(revision.title)}</h5></div>${rollback}</div><p>${esc(revision.summary)}</p><small>${esc(revision.editor?.participantType || 'unknown participant')} · ${esc(revision.editor?.providerId || revision.editor?.actorId || 'recorded source')} · ${esc(shortRewriteDigest(revision.recordDigest))}</small></article>`;
  }).join('');
}

function rewriteSlotEditors(current) {
  return (current.slotEdits || []).map(item => `<fieldset class="rewrite-variant-slot" data-rewrite-slot="${item.spanOrdinal}" data-operation-id="${esc(item.operationId)}"><legend class="visually-hidden">Editable source slot ${item.spanOrdinal}</legend><span>SLOT ${formatNumber(item.spanOrdinal)} · ${esc(String(item.sourceOperation).toUpperCase())} · SOURCE ${formatNumber(item.baseStartOffset)}–${formatNumber(item.baseEndOffset)}</span><small>${esc(item.operationId)} · source ${esc(shortRewriteDigest(item.baseTextDigest))} · replacement ${esc(shortRewriteDigest(item.replacementDigest))}</small><label><span>Replacement text · only this slot may change</span><textarea data-rewrite-replacement maxlength="500000" spellcheck="true">${esc(item.replacementText)}</textarea></label><label><span>Why this bounded edit improves the proposal</span><textarea data-rewrite-rationale rows="2" maxlength="4000" required>${esc(item.rationale)}</textarea></label></fieldset>`).join('');
}

function renderRewriteVariantDetail() {
  const panel = $('#rewrite-variant-detail');
  const detail = rewriteVariantState.detail;
  if (!detail) {
    panel.innerHTML = '<div class="empty-state">Select a proposal to inspect its exact custody and append-only revisions.</div>';
    return;
  }
  assertRewriteAuthority(detail);
  const root = detail.rewriteVariant;
  const current = detail.currentRevision;
  const mode = root.modeReceipt?.state === 'bound'
    ? `${String(root.modeReceipt.mode).toUpperCase()} · ${root.modeReceipt.runId}`
    : 'Direct Writer generation · no Mode receipt claimed';
  const cards = (root.cardProvenance || []).map(item => `${item.cardId}@${item.cardRevisionId}`).join(', ') || 'No Card binding';
  const protocols = (root.protocolProvenance || []).map(item => item.protocolRunId).join(', ') || 'No protocol binding';
  panel.innerHTML = `<div class="rewrite-variant-record-head"><div><p class="kicker">EDITABLE PROPOSAL · ACCEPTED HEAD UNCHANGED</p><h4>${esc(root.title)}</h4><p>${esc(current.summary)}</p></div><div class="button-row"><button class="ghost compact" id="rewrite-variant-replay" type="button">Verify replay</button><button class="secondary compact" id="rewrite-variant-branch" type="button">Inspect branch & diff</button></div></div><dl class="rewrite-variant-custody"><div><dt>Accepted base</dt><dd>${esc(root.baseBinding.manuscriptVersionId)}<br>${esc(shortRewriteDigest(root.baseBinding.manuscriptDigest))}</dd></div><div><dt>Exact target</dt><dd>${esc(root.stableTarget.evaluationUnitId)} · ${esc(root.stableTarget.unitType)}<br>${formatNumber(root.sourceSpans.length)} source slot${root.sourceSpans.length === 1 ? '' : 's'}</dd></div><div><dt>Writer source</dt><dd>${esc(root.sourceBinding.writerVariantId)}<br>${esc(shortRewriteDigest(root.sourceBinding.writerVariantRecordDigest))}</dd></div><div><dt>Wisdom Cards</dt><dd>${esc(cards)}</dd></div><div><dt>Protocol evidence</dt><dd>${esc(protocols)}<br>${esc(shortRewriteDigest(root.semanticProvenance.guidanceDigest))}</dd></div><div><dt>Provider & Mode</dt><dd>${esc(root.providerProvenance.providerId)} / ${esc(root.providerProvenance.modelId)}<br>${esc(mode)}</dd></div></dl><div class="rewrite-variant-authority"><strong>Proposal-only authority verified.</strong> Merge false · apply false · accepted-head write false · manuscript-version creation false · canon false · Story state false · Card Experience false · external write false · Avatar not invoked.</div><section class="rewrite-variant-revisions" aria-label="Append-only proposal revisions">${rewriteRevisionCards(detail)}</section><form class="rewrite-variant-editor" id="rewrite-variant-editor"><div><p class="kicker">APPEND ONE BOUNDED REVISION</p><h4>Edit every exact source slot</h4><p class="fine-print">Trusted code reconstructs the whole candidate from the accepted base. Content outside these slots remains byte-identical. Saving creates another isolated branch proposal and never changes accepted prose.</p></div><div class="rewrite-variant-editor-grid"><label><span>Revision title</span><input name="title" required maxlength="500" value="${esc(current.title)}"></label><label><span>Revision summary</span><input name="summary" required maxlength="4000" value="${esc(current.summary)}"></label></div>${rewriteSlotEditors(current)}<div class="rewrite-variant-form-actions"><button class="primary" id="rewrite-variant-save" type="submit">Append editable proposal</button><p class="fine-print">This is a proposal-history edit, not a Writer-model result and not a Continuity Sentinel pass.</p></div></form>`;
  $('#rewrite-variant-replay').addEventListener('click', replayRewriteVariant);
  $('#rewrite-variant-branch').addEventListener('click', () => inspectRewriteVariantBranch(current.candidate?.branchId));
  $('#rewrite-variant-editor').addEventListener('submit', appendRewriteVariantEdit);
  $$('[data-rewrite-rollback]', panel).forEach(button => button.addEventListener('click', () => appendRewriteVariantRollback(button.dataset.rewriteRollback, button)));
}

function rewriteReviewStateLabel(value) {
  const text = String(value ?? 'unknown').replaceAll('-', ' ').trim();
  return text ? text.toUpperCase() : 'UNKNOWN';
}

function rewriteReviewTruthValue(value) {
  if (value === true) return 'YES';
  if (value === false) return 'NO';
  if (value === null || value === undefined) return 'UNKNOWN';
  return rewriteReviewStateLabel(value);
}

function rewriteReviewDiffHunks(content) {
  const lines = String(content || '').split('\n');
  const hunks = [];
  let current = null;
  let oldLine = null;
  let newLine = null;
  for (const source of lines) {
    const match = source.match(/^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$/);
    if (match) {
      current = {header:source, context:match[5].trim(), lines:[]};
      hunks.push(current);
      oldLine = Number(match[1]);
      newLine = Number(match[3]);
      continue;
    }
    if (!current) continue;
    let kind = 'context';
    let prior = oldLine;
    let next = newLine;
    if (source.startsWith('+') && !source.startsWith('+++')) {
      kind = 'addition';
      prior = null;
      newLine += 1;
    } else if (source.startsWith('-') && !source.startsWith('---')) {
      kind = 'deletion';
      next = null;
      oldLine += 1;
    } else if (source.startsWith(' ')) {
      oldLine += 1;
      newLine += 1;
    } else {
      kind = 'meta';
      prior = null;
      next = null;
    }
    current.lines.push({kind,prior,next,text:source});
  }
  return hunks;
}

function rewriteReviewDiffMarkup(content) {
  const hunks = rewriteReviewDiffHunks(content);
  if (!hunks.length) return `<pre tabindex="0" aria-label="Server-verified unified prose diff">${esc(content)}</pre>`;
  return `<div class="rewrite-review-hunks" role="list" aria-label="Readable server-verified prose changes">${hunks.map((hunk, index) => `<article class="rewrite-review-hunk" role="listitem"><header><div><span>CHANGE ${formatNumber(index + 1)} OF ${formatNumber(hunks.length)}</span><strong>${esc(hunk.context || 'Exact bounded source span')}</strong></div><code>${esc(hunk.header)}</code></header><ol>${hunk.lines.map(line => `<li class="is-${line.kind}"><span aria-label="Old line">${line.prior ?? ''}</span><span aria-label="New line">${line.next ?? ''}</span><code>${esc(line.text)}</code></li>`).join('')}</ol></article>`).join('')}</div><details class="rewrite-review-raw-diff"><summary>Inspect the exact raw unified diff</summary><pre tabindex="0" aria-label="Server-verified raw unified prose diff">${esc(content)}</pre></details>`;
}

function rewriteReviewImpactItems(label, items) {
  const values = Array.isArray(items) ? items : [];
  const contents = values.length
    ? `<ul>${values.map(item => {
      const reasons = (item.reasons || []).map(reason => reason.code).filter(Boolean);
      return `<li><strong>${esc(item.label || item.itemId)}</strong><span>${esc(item.itemType || 'impact')} · ${esc(item.itemId)}</span><small>${esc(reasons.join(', ') || 'reason sealed in impact record')}</small></li>`;
    }).join('')}</ul>`
    : '<p>No impacts reported in this server projection.</p>';
  return `<article class="rewrite-review-impact-group"><header><h5>${esc(label)}</h5><span>${formatNumber(values.length)}</span></header>${contents}</article>`;
}

function rewriteReviewAuditCard(label, record) {
  if (!record) return `<article class="rewrite-review-audit"><h5>${esc(label)}</h5><p>Not recorded for this lineage.</p></article>`;
  const target = record.exactTarget || {};
  return `<article class="rewrite-review-audit"><header><h5>${esc(label)}</h5><span>${esc(rewriteReviewStateLabel(record.decision))}</span></header><dl><div><dt>Record</dt><dd>${esc(record.recordId || 'not recorded')}<br>${esc(shortRewriteDigest(record.recordDigest))}</dd></div><div><dt>Policy</dt><dd>${esc(record.policyVersion || 'not recorded')} · ${esc(record.scope || 'unknown')} / ${esc(record.action || 'unknown')}</dd></div><div><dt>Exact target</dt><dd>${esc(target.resourceType || 'unknown')} · ${esc(target.resourceId || 'unknown')}<br>${esc(target.operation || 'unknown')}</dd></div></dl></article>`;
}

function rewriteReviewParticipant(participant) {
  const value = participant || {};
  const identity = value.providerId && value.modelId
    ? `${value.providerId} / ${value.modelId}`
    : value.actorId || value.providerId || 'identity not recorded';
  const role = value.assignedRole || value.participantType || 'role not recorded';
  return `${identity} · ${role}`;
}

function rewriteReviewMarkup(review) {
  const eligibility = review.eligibility;
  const sentinel = review.continuitySentinel;
  const semantic = review.semanticImpact;
  const impact = semantic.impact;
  const affected = review.affectedStoryObjects;
  const supersession = review.supersession;
  const provenance = review.provenance;
  const authority = review.toolAuthority;
  const revision = review.rewrite.selectedRevision;
  const verdict = sentinel.result?.verdict || null;
  const verdictCounts = verdict?.counts || {};
  const impactGroups = [
    ['Characters', impact.impacts?.characters],
    ['Scenes', impact.impacts?.scenes],
    ['Narrative threads', impact.impacts?.threads],
    ['Story Objects', impact.impacts?.storyObjects],
    ['Timeline state', impact.impacts?.timelineStates],
    ['Knowledge state', impact.impacts?.knowledgeStates],
    ['World state', impact.impacts?.worldStates],
    ['Continuity state', impact.impacts?.continuityStates],
  ];
  const coverage = Object.entries(impact.coverage || {});
  const declared = impact.declaredEffects?.semanticSummary || {};
  const declaredIds = new Set(affected.declaredIds || []);
  const dependencyOnlyIds = new Set(affected.dependencyOnlyIds || []);
  const cards = provenance.cards;
  const writer = provenance.writer;
  const writerParticipant = writer.variant?.implementationParticipant || provenance.provider.sourceWriterImplementation;
  const mode = provenance.mode;
  const decision = authority.acceptedHeadDecision;

  const sentinelCounts = verdict
    ? `<dl class="rewrite-review-counts">${Object.entries(verdictCounts).map(([key, value]) => `<div><dt>${esc(rewriteReviewStateLabel(key))}</dt><dd>${formatNumber(value)}</dd></div>`).join('')}</dl>`
    : '<p class="rewrite-review-unknown">No Continuity Sentinel verdict has been recorded.</p>';
  const sentinelBlockers = verdict?.blockers?.length
    ? `<ul class="rewrite-review-compact-list">${verdict.blockers.map(item => `<li><strong>${esc(rewriteReviewStateLabel(item.code))}</strong><span>${formatNumber(item.observed)} observed · maximum ${formatNumber(item.maximum)}</span></li>`).join('')}</ul>`
    : '<p>No Sentinel blockers are recorded.</p>';
  const affectedItems = (affected.projectedItems || []).length
    ? `<ul class="rewrite-review-story-list">${affected.projectedItems.map(item => {
      const labels = [];
      if (declaredIds.has(item.itemId)) labels.push('DECLARED');
      if (dependencyOnlyIds.has(item.itemId)) labels.push('DEPENDENCY-ONLY');
      if (!labels.length) labels.push('PROJECTED');
      const reasons = (item.reasons || []).map(reason => reason.code).filter(Boolean).join(', ');
      return `<li><div><strong>${esc(item.label || item.itemId)}</strong><span>${esc(item.itemType || 'Story Object')} · ${esc(item.itemId)}</span></div><mark>${esc(labels.join(' · '))}</mark><small>${esc(item.truthStatus || affected.truthStatus)} · ${esc(reasons || 'sealed impact reason')}</small></li>`;
    }).join('')}</ul>`
    : '<p>No affected Story Objects were returned by the server projection.</p>';
  const supersessionItems = supersession.history.map(item => `<li class="${item.current ? 'is-current' : ''}"><div><strong>R${formatNumber(item.revisionNumber)} · ${esc(rewriteReviewStateLabel(item.action))}</strong><span>${esc(item.revisionId)}</span></div><dl><div><dt>Effective origin</dt><dd>${esc(item.effectiveCandidateOriginRevisionId)}</dd></div><div><dt>Rollback target</dt><dd>${esc(item.rollbackTargetRevisionId || 'none')}</dd></div><div><dt>Superseded by</dt><dd>${esc(item.supersededByRevisionId || 'current tail')}</dd></div><div><dt>Candidate diff</dt><dd>${esc(item.candidateDiffId)} · ${esc(shortRewriteDigest(item.candidateTargetDigest))}</dd></div></dl></li>`).join('');
  const selectedCards = cards.selected.map(item => `<li><strong>${esc(item.cardId)}@${esc(item.cardRevisionId)}</strong><span>${esc(item.role)}</span></li>`).join('');
  const protocolRuns = cards.protocolRuns.map(item => `<li><strong>${esc(item.protocolRunId)}</strong><span>${esc(item.cardId)}@${esc(item.cardRevisionId)} · ${esc(item.truthStatus || 'truth status recorded')}</span><small>${esc(item.providerId || item.participantType || 'participant recorded')} / ${esc(item.modelId || 'model not applicable')} · ${esc(shortRewriteDigest(item.recordDigest))}</small></li>`).join('');
  const modeReceipt = mode.receipt
    ? `<dl><div><dt>Run</dt><dd>${esc(mode.receipt.runId)} · ${esc(rewriteReviewStateLabel(mode.receipt.mode))}</dd></div><div><dt>Record</dt><dd>${esc(shortRewriteDigest(mode.receipt.recordDigest))}</dd></div></dl>`
    : '<p>No Mode Orchestration receipt is claimed for this Writer source.</p>';
  const decisionAttempts = decision.attempts?.length
    ? `<ul class="rewrite-review-compact-list">${decision.attempts.map(item => `<li><strong>${esc(item.recordId)}</strong><span>${esc(rewriteReviewStateLabel(item.decision))} · ${esc(item.scope)} / ${esc(item.action)}</span></li>`).join('')}</ul>`
    : '<p>No accepted-head authority attempt has been recorded.</p>';

  return `<div class="rewrite-review-record-head"><div><p class="kicker">TRUSTED READ-ONLY REVIEW · SERVER-DERIVED GATE</p><h4>${esc(revision.title)}</h4><p>${esc(revision.summary)}</p></div><span class="rewrite-review-gate ${eligibility.eligible ? 'is-eligible' : 'is-blocked'}" data-server-eligible="${eligibility.eligible}">${esc(rewriteReviewStateLabel(eligibility.state))}</span></div>
    <div class="rewrite-review-overview">
      <section class="rewrite-review-gate-card" aria-label="Server-derived rewrite eligibility"><p class="kicker">CURRENT SERVER ACCEPTANCE GATE</p><h5>${esc(rewriteReviewStateLabel(eligibility.state))}</h5><p>${esc(eligibility.detail)}</p><dl><div><dt>Reason code</dt><dd>${esc(eligibility.reasonCode || 'none')}</dd></div><div><dt>Eligible</dt><dd>${esc(rewriteReviewTruthValue(eligibility.eligible))}</dd></div><div><dt>Human decision required</dt><dd>${esc(rewriteReviewTruthValue(eligibility.humanDecisionRequired))}</dd></div><div><dt>Already decided</dt><dd>${esc(rewriteReviewTruthValue(eligibility.selectedCandidateAlreadyDecided))}</dd></div><div><dt>Expected accepted head</dt><dd>${esc(eligibility.expectedHead.manuscriptVersionId)}<br>${esc(shortRewriteDigest(eligibility.expectedHead.manuscriptDigest))}</dd></div><div><dt>Current accepted head</dt><dd>${esc(eligibility.currentHead.manuscriptVersionId)}<br>${esc(shortRewriteDigest(eligibility.currentHead.manuscriptDigest))}</dd></div></dl><small>Displayed exactly from the trusted review service. The browser does not recompute eligibility.</small></section>
      <section class="rewrite-review-sentinel" aria-label="Continuity Sentinel applicability"><p class="kicker">CONTINUITY SENTINEL</p><h5>${esc(rewriteReviewStateLabel(sentinel.state))}</h5><dl><div><dt>Applies to selected candidate</dt><dd>${esc(rewriteReviewTruthValue(sentinel.appliesToSelectedCandidate))}</dd></div><div><dt>Merge eligibility result</dt><dd>${esc(rewriteReviewStateLabel(sentinel.mergeEligibility))}</dd></div><div><dt>Source stale</dt><dd>${esc(rewriteReviewTruthValue(sentinel.sourceStale))}</dd></div><div><dt>Replay valid</dt><dd>${esc(rewriteReviewTruthValue(sentinel.replayValid))}</dd></div><div><dt>Sentinel</dt><dd>${esc(sentinel.sentinelId || 'not run')}<br>${esc(shortRewriteDigest(sentinel.recordDigest))}</dd></div></dl>${sentinelCounts}<div class="rewrite-review-blockers"><h6>Recorded blockers</h6>${sentinelBlockers}</div></section>
    </div>
    <section class="rewrite-review-diff"><header><div><p class="kicker">INTEGRITY-VERIFIED BRANCHDIFF ARTIFACT</p><h5>Readable prose changes</h5></div><span>${esc(review.proseDiff.branchDiff.diffId)} · ${formatNumber(review.proseDiff.branchDiff.changedSpans?.length || 0)} exact spans</span></header>${rewriteReviewDiffMarkup(review.proseDiff.content)}</section>
    <section class="rewrite-review-impact" aria-label="Server-derived semantic impact projection"><header><div><p class="kicker">CURRENT CANDIDATE · READ-ONLY PROJECTION</p><h5>Semantic impact and explicit unknowns</h5></div><span>${esc(shortRewriteDigest(impact.impactDigest))}</span></header><div class="rewrite-review-declared"><div><strong>Declared-only semantic summary</strong><p>${esc(declared.summary || 'No declared summary recorded.')}</p><small>${esc(declared.intent || 'No declared intent recorded.')} · ${esc(impact.declaredEffects?.evidenceClass || 'evidence class unknown')}</small></div><div><strong>Narrative effects</strong><ul>${(declared.narrativeEffects || []).map(item => `<li>${esc(item)}</li>`).join('') || '<li>None declared.</li>'}</ul></div><div><strong>Continuity risks</strong><ul>${(declared.continuityRisks || []).map(item => `<li>${esc(item)}</li>`).join('') || '<li>None declared.</li>'}</ul></div></div><div class="rewrite-review-impact-grid">${impactGroups.map(([label, items]) => rewriteReviewImpactItems(label, items)).join('')}</div><div class="rewrite-review-coverage"><h6>Bound model coverage</h6><dl>${coverage.map(([key, value]) => `<div><dt>${esc(rewriteReviewStateLabel(key))}</dt><dd>${esc(rewriteReviewStateLabel(value.status))}${value.impactedCount === undefined ? '' : ` · ${formatNumber(value.impactedCount)} impacted`}</dd></div>`).join('')}</dl></div><div class="rewrite-review-unknowns"><div><h6>Unknowns preserved by the server</h6><ul>${semantic.unknowns.map(item => `<li><code>${esc(item)}</code></li>`).join('')}</ul></div><dl><div><dt>Semantic certification</dt><dd>${esc(rewriteReviewStateLabel(semantic.semanticCertification))}</dd></div><div><dt>Candidate continuity validation</dt><dd>${esc(rewriteReviewStateLabel(semantic.candidateContinuityValidation))}</dd></div><div><dt>Source preview applies</dt><dd>${esc(rewriteReviewTruthValue(semantic.sourcePatchPreview.appliesToSelectedCandidate))}</dd></div><div><dt>Source preview stale head</dt><dd>${esc(rewriteReviewTruthValue(semantic.sourcePatchPreview.staleHead))}</dd></div></dl></div></section>
    <section class="rewrite-review-story" aria-label="Affected Story Objects"><header><div><p class="kicker">DECLARED + DEPENDENCY PROJECTION</p><h5>Affected Story Objects</h5></div><span>${formatNumber(affected.count)} projected · ${formatNumber(affected.declaredIds.length)} declared · ${formatNumber(affected.dependencyOnlyIds.length)} dependency-only</span></header>${affectedItems}</section>
    <section class="rewrite-review-supersession" aria-label="Append-only rewrite supersession"><header><div><p class="kicker">NO HISTORY REWRITTEN</p><h5>Supersession and rollback lineage</h5></div><span>Selected ${esc(supersession.selectedRevisionId)} · current ${esc(supersession.currentRevisionId)}</span></header><ol>${supersessionItems}</ol></section>
    <section class="rewrite-review-provenance" aria-label="Writer Card Mode and provider provenance"><header><div><p class="kicker">EXACT IMPLEMENTATION + GUIDANCE CUSTODY</p><h5>Writer, Card, Mode, and provider provenance</h5></div><span>${esc(provenance.provider.attributionState)}</span></header><div class="rewrite-review-provenance-grid"><article><h6>Writer source</h6><dl><div><dt>Generation</dt><dd>${esc(writer.generationId)} · ${esc(writer.generationState)}</dd></div><div><dt>Variant</dt><dd>${esc(writer.variant.variantId)} · ${esc(writer.variant.title)}</dd></div><div><dt>Implementation participant</dt><dd>${esc(rewriteReviewParticipant(writerParticipant))}</dd></div><div><dt>Generation record</dt><dd>${esc(shortRewriteDigest(writer.generationRecordDigest))}</dd></div></dl></article><article><h6>Selected Wisdom Cards</h6><ul class="rewrite-review-compact-list">${selectedCards}</ul><p>Source state verified: <strong>${esc(rewriteReviewTruthValue(cards.sourceStateVerified))}</strong></p></article><article><h6>Card protocol runs</h6><ul class="rewrite-review-compact-list">${protocolRuns}</ul></article><article><h6>Mode receipt</h6><p><strong>${esc(rewriteReviewStateLabel(mode.state))}</strong></p>${modeReceipt}</article><article><h6>Candidate attribution</h6><dl><div><dt>Source Writer implementation</dt><dd>${esc(rewriteReviewParticipant(provenance.provider.sourceWriterImplementation))}</dd></div><div><dt>Selected revision editor</dt><dd>${esc(rewriteReviewParticipant(provenance.provider.selectedRevisionEditor))}</dd></div><div><dt>Effective candidate participant</dt><dd>${esc(rewriteReviewParticipant(provenance.provider.effectiveCandidateParticipant))}</dd></div></dl></article><article><h6>Semantic guidance</h6><dl><div><dt>Source kind</dt><dd>${esc(provenance.semantic.sourceKind)}</dd></div><div><dt>Guidance digest</dt><dd>${esc(shortRewriteDigest(provenance.semantic.guidanceDigest))}</dd></div><div><dt>Certification</dt><dd>${esc(rewriteReviewStateLabel(provenance.semantic.semanticCertification))}</dd></div></dl></article></div></section>
    <section class="rewrite-review-tool-authority" aria-label="Tool Authority and accepted-head decision state"><header><div><p class="kicker">EXACT ALLOW RECORDS · DECISION STATE</p><h5>Tool Authority custody</h5></div><span>${esc(rewriteReviewStateLabel(decision.state))}</span></header><div class="rewrite-review-audit-grid">${rewriteReviewAuditCard('Mode run', authority.modeRun)}${rewriteReviewAuditCard('Branch proposal', authority.branchProposal)}${rewriteReviewAuditCard('Rewrite proposal', authority.rewriteProposal)}${rewriteReviewAuditCard('Accepted-head decision', decision.auditRecord)}</div><article class="rewrite-review-decision"><h6>Accepted-head decision state</h6><dl><div><dt>State</dt><dd>${esc(rewriteReviewStateLabel(decision.state))}</dd></div><div><dt>Decision</dt><dd>${esc(rewriteReviewStateLabel(decision.decision))}</dd></div><div><dt>Decision ID</dt><dd>${esc(decision.decisionId || 'none')}</dd></div><div><dt>Decision record</dt><dd>${esc(shortRewriteDigest(decision.decisionRecordDigest))}</dd></div></dl><h6>Recorded authority attempts</h6>${decisionAttempts}</article></section>
    <footer class="rewrite-review-boundary"><strong>Read-only review authority.</strong> ${esc(review.truthBoundary)}<br><small>Projection ${esc(shortRewriteDigest(review.projectionDigest))} · no merge or apply control is exposed here.</small></footer>`;
}

function rewriteReviewActionGuideMarkup(review) {
  const eligibility = review.eligibility;
  const decision = review.toolAuthority.acceptedHeadDecision;
  const preview = review.semanticImpact.sourcePatchPreview;
  const diff = review.proseDiff.branchDiff;
  const history = review.supersession.history || [];
  const decided = ['accepted', 'rejected'].includes(decision.state);
  const currentHeadMatches = eligibility.expectedHead.manuscriptVersionId === eligibility.currentHead.manuscriptVersionId
    && eligibility.expectedHead.manuscriptDigest === eligibility.currentHead.manuscriptDigest;
  const partialCount = (state.partialMerges?.items || []).filter(item => item.diffId === diff.diffId).length;
  const canChoosePartial = !decided
    && eligibility.eligible === true
    && preview.appliesToSelectedCandidate === true
    && preview.staleHead === false
    && preview.storyStateStale === false
    && (diff.changedSpans || []).length >= 2;
  const partialActionCopy = (diff.changedSpans || []).length >= 2
    ? 'Accept + discard every bound operation'
    : 'Requires at least two exact prose spans';
  const stateTitle = decided
    ? `${rewriteReviewStateLabel(decision.decision)} decision sealed`
    : eligibility.eligible
      ? 'Choose one exact next action'
      : 'Resolve the recorded gate before deciding';
  const stateCopy = decided
    ? 'The receipt below is append-only. Open the exact branch to inspect the decision and any future rollback proposal.'
    : eligibility.eligible
      ? 'Edit the inert proposal, choose exact spans, or open the whole-change accept/reject decision. Only the last path can move the accepted head.'
      : 'The browser will not work around a stale head, missing Sentinel, mismatched preview, or server-owned policy block.';
  return `<section class="rewrite-review-actions" aria-labelledby="rewrite-review-actions-title"><header><div><p class="kicker">SAFE NEXT ACTION · EXISTING AUTHORITATIVE PATHS</p><h5 id="rewrite-review-actions-title">${esc(stateTitle)}</h5><p>${esc(stateCopy)}</p></div><span class="rewrite-review-action-state ${decided ? 'is-decided' : eligibility.eligible ? 'is-ready' : 'is-blocked'}">${esc(decided ? decision.state : eligibility.state)}</span></header><ol class="rewrite-review-steps"><li class="is-complete"><span>1</span><div><strong>Inspect</strong><small>Diff, impact, Sentinel, source, and authority joined</small></div></li><li class="${decided ? 'is-complete' : 'is-current'}"><span>2</span><div><strong>Choose</strong><small>Edit, exact subset, whole accept, or reject</small></div></li><li class="${decided ? 'is-complete' : ''}"><span>3</span><div><strong>Record</strong><small>One explicit accepted-head decision at most</small></div></li><li class="${decided ? 'is-current' : ''}"><span>4</span><div><strong>Recover</strong><small>Receipt, replay, and append-only rollback path</small></div></li></ol><div class="rewrite-review-action-grid"><button class="secondary" id="rewrite-action-edit" type="button" ${decided ? 'disabled' : ''}><strong>Edit inert proposal</strong><span>Append a bounded peer revision</span></button><button class="secondary" id="rewrite-action-undo" type="button" ${decided || history.length < 2 ? 'disabled' : ''}><strong>Undo proposal edit</strong><span>Append a rollback pointer; accepted prose stays put</span></button><button class="primary" id="rewrite-action-partial" type="button" ${canChoosePartial ? '' : 'disabled'}><strong>Choose exact spans</strong><span>${esc(partialActionCopy)}</span></button><button class="secondary" id="rewrite-action-whole" type="button"><strong>${decided ? 'Inspect sealed decision' : 'Open whole-change decision'}</strong><span>Exact accept/reject authority and rationale</span></button><button class="secondary" id="rewrite-action-partial-acceptance" type="button" ${partialCount ? '' : 'disabled'}><strong>Continue partial acceptance</strong><span>${partialCount ? `${formatNumber(partialCount)} exact partial decision${partialCount === 1 ? '' : 's'} available` : 'Record an exact partial decision first'}</span></button><button class="ghost" id="rewrite-action-refresh" type="button"><strong>Refresh current gate</strong><span>Re-read the server; infer nothing locally</span></button></div><dl class="rewrite-review-receipt"><div><dt>Proposal revision</dt><dd>${esc(review.supersession.selectedRevisionId)}<br>${esc(shortRewriteDigest(review.rewrite.selectedRevision.recordDigest))}</dd></div><div><dt>Source preview</dt><dd>${esc(preview.proposalId)} · ${esc(preview.revisionId)}<br>${esc(shortRewriteDigest(preview.recordDigest))}</dd></div><div><dt>Accepted-head comparison</dt><dd>${currentHeadMatches ? 'EXACT MATCH' : 'STALE / MOVED'}<br>${esc(shortRewriteDigest(eligibility.currentHead.manuscriptDigest))}</dd></div><div><dt>Decision receipt</dt><dd>${esc(decision.decisionId || 'not recorded')}<br>${esc(shortRewriteDigest(decision.decisionRecordDigest))}</dd></div></dl><details class="rewrite-review-command-map"><summary>Inspect exact UI → API → CLI mappings</summary><table><thead><tr><th>Intent</th><th>Authoritative API</th><th>CLI parity</th></tr></thead><tbody><tr><td>Edit / undo proposal</td><td><code>POST …/rewrite-variants/{id}/revisions</code></td><td><code>rewrite-variant revise</code></td></tr><tr><td>Choose exact subset</td><td><code>GET …/partial-merge-template</code> then <code>POST …/partial-merges</code></td><td><code>partial-merge template/create</code></td></tr><tr><td>Accept exact subset</td><td><code>POST …/partial-merges/{id}/acceptances</code></td><td><code>partial-merge accept</code></td></tr><tr><td>Accept or reject whole diff</td><td><code>POST …/revision-head/decisions</code></td><td><code>revision-control decide</code></td></tr></tbody></table></details><p class="rewrite-review-action-boundary"><strong>Authority stays separate.</strong> Opening a form, editing, choosing spans, or materializing a subset cannot move the manuscript head. The server rechecks the exact accepted head, decision tail, diff, preview, Sentinel, and tool-authority bindings at the final decision.</p></section>`;
}

function bindRewriteReviewActions(review) {
  $('#rewrite-action-edit')?.addEventListener('click', () => {
    const target = $('#rewrite-variant-editor input[name="title"]');
    if (!target) return toast('This sealed decision has no editable proposal action.', {assertive:true});
    scrollToElement($('#rewrite-variant-editor'), 'center');
    focusSoon(target);
  });
  $('#rewrite-action-undo')?.addEventListener('click', () => {
    const target = $('[data-rewrite-rollback]', $('#rewrite-variant-detail'));
    if (!target) return toast('Append another proposal revision before an undo pointer is available.', {assertive:true});
    scrollToElement(target.closest('.rewrite-variant-revision'), 'center');
    focusSoon(target);
  });
  $('#rewrite-action-partial')?.addEventListener('click', async event => {
    const button = event.currentTarget;
    button.disabled = true;
    try {
      await startPartialMergeDraft(review.semanticImpact.sourcePatchPreview.proposalId);
    } catch (error) {
      toast(error.message, {assertive:true});
    } finally {
      button.disabled = false;
    }
  });
  $('#rewrite-action-whole')?.addEventListener('click', async () => {
    const branchId = review.proseDiff.branchDiff.branchId || rewriteVariantState.detail?.currentRevision?.candidate?.branchId;
    await inspectRewriteVariantBranch(branchId);
  });
  $('#rewrite-action-partial-acceptance')?.addEventListener('click', async () => {
    await loadPartialAcceptanceWorkbench({focus:true});
    scrollToElement($('#partial-acceptance-panel'), 'start');
  });
  $('#rewrite-action-refresh')?.addEventListener('click', () => loadRewriteReview(review.rewriteVariantId));
}

function renderRewriteReview() {
  const panel = $('#rewrite-variant-review');
  const status = $('#rewrite-review-status');
  if (!panel || !status) return;
  const review = rewriteVariantState.review;
  if (!review) {
    status.textContent = 'NO TRUSTED REVIEW LOADED';
    status.className = 'status-dot amber';
    panel.innerHTML = '<div class="empty-state">Select a rewrite proposal to load its trusted, server-derived review. No eligibility is inferred in the browser.</div>';
    return;
  }
  status.textContent = rewriteReviewStateLabel(review.eligibility.state);
  status.className = `status-dot rewrite-review-status ${review.eligibility.eligible ? 'is-pass' : 'is-error'}`;
  panel.innerHTML = `${rewriteReviewMarkup(review)}${rewriteReviewActionGuideMarkup(review)}`;
  bindRewriteReviewActions(review);
}

async function loadRewriteReview(rewriteVariantId) {
  const panel = $('#rewrite-variant-review');
  const status = $('#rewrite-review-status');
  if (!panel || !status || !rewriteVariantId || !state.projectId) return;
  const requestedProject = state.projectId;
  const reviewToken = ++rewriteVariantState.reviewToken;
  rewriteVariantState.review = null;
  panel.setAttribute('aria-busy', 'true');
  panel.innerHTML = '<div class="empty-state">Joining exact rewrite, diff, Sentinel, impact, provenance, and Tool Authority lineage…</div>';
  status.textContent = 'LOADING TRUSTED REVIEW';
  status.className = 'status-dot amber';
  try {
    const review = await api(`/v1/projects/${requestedProject}/rewrite-variants/${encodeURIComponent(rewriteVariantId)}/review`, {cache:'no-store'});
    if (reviewToken !== rewriteVariantState.reviewToken
      || requestedProject !== state.projectId
      || rewriteVariantId !== rewriteVariantState.selectedId) return;
    assertRewriteReviewAuthority(review, requestedProject, rewriteVariantId);
    rewriteVariantState.review = review;
    renderRewriteReview();
  } catch (error) {
    if (reviewToken !== rewriteVariantState.reviewToken
      || requestedProject !== state.projectId
      || rewriteVariantId !== rewriteVariantState.selectedId) return;
    rewriteVariantState.review = null;
    status.textContent = 'TRUSTED REVIEW UNAVAILABLE';
    status.className = 'status-dot rewrite-review-status is-error';
    panel.innerHTML = `<div class="empty-state" role="alert"><strong>No review fallback is shown.</strong><br>${esc(error.message)}<br>No eligibility, Sentinel result, semantic impact, provenance, or authority state is inferred in the browser.</div>`;
    toast(error.message, {assertive:true});
  } finally {
    if (reviewToken === rewriteVariantState.reviewToken) panel.removeAttribute('aria-busy');
  }
}

async function selectRewriteVariant(rewriteVariantId, focus = false) {
  if (!rewriteVariantId || !state.projectId) return;
  const requestedProject = state.projectId;
  const detailToken = ++rewriteVariantState.detailToken;
  rewriteVariantState.selectedId = rewriteVariantId;
  renderRewriteVariantList();
  const reviewRequest = loadRewriteReview(rewriteVariantId);
  const panel = $('#rewrite-variant-detail');
  panel.setAttribute('aria-busy', 'true');
  panel.innerHTML = '<div class="empty-state">Loading exact proposal custody…</div>';
  try {
    const detail = await api(`/v1/projects/${requestedProject}/rewrite-variants/${encodeURIComponent(rewriteVariantId)}`, {cache:'no-store'});
    if (detailToken !== rewriteVariantState.detailToken
      || requestedProject !== state.projectId
      || rewriteVariantId !== rewriteVariantState.selectedId) return;
    rewriteVariantState.detail = detail;
    renderRewriteVariantDetail();
    if (focus) focusSoon(panel);
  } catch (error) {
    if (detailToken !== rewriteVariantState.detailToken || requestedProject !== state.projectId) return;
    rewriteVariantState.detail = null;
    panel.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    toast(error.message, {assertive:true});
  } finally {
    if (detailToken === rewriteVariantState.detailToken) panel.removeAttribute('aria-busy');
  }
  await reviewRequest;
}

async function loadRewriteVariants(focusPanel = false) {
  if (!$('#rewrite-variant-panel')) return;
  if (!state.projectId) {
    resetRewriteVariants();
    return;
  }
  const requestedProject = state.projectId;
  const projectChanged = rewriteVariantState.projectId !== requestedProject;
  const loadToken = ++rewriteVariantState.loadToken;
  if (projectChanged) {
    rewriteVariantState.detailToken += 1;
    rewriteVariantState.reviewToken += 1;
    rewriteVariantState.selectedId = null;
    rewriteVariantState.detail = null;
    rewriteVariantState.review = null;
    renderRewriteVariantDetail();
    renderRewriteReview();
  }
  rewriteVariantState.loading = true;
  rewriteVariantState.projectId = requestedProject;
  const panel = $('#rewrite-variant-panel');
  panel.setAttribute('aria-busy', 'true');
  try {
    const [template, listing] = await Promise.all([
      api(`/v1/projects/${requestedProject}/rewrite-variant-template`, {cache:'no-store'}),
      api(`/v1/projects/${requestedProject}/rewrite-variants`, {cache:'no-store'}),
    ]);
    if (loadToken !== rewriteVariantState.loadToken || requestedProject !== state.projectId) return;
    assertRewriteAuthority(template);
    assertRewriteAuthority(listing);
    rewriteVariantState.template = template;
    rewriteVariantState.list = listing;
    const exists = (listing.items || []).some(item => item.rewriteVariantId === rewriteVariantState.selectedId);
    rewriteVariantState.selectedId = exists ? rewriteVariantState.selectedId : listing.items?.[0]?.rewriteVariantId || null;
    renderRewriteVariantSources();
    renderRewriteVariantList();
    if (rewriteVariantState.selectedId) await selectRewriteVariant(rewriteVariantState.selectedId, focusPanel);
    else {
      rewriteVariantState.reviewToken += 1;
      rewriteVariantState.detail = null;
      rewriteVariantState.review = null;
      renderRewriteVariantDetail();
      renderRewriteReview();
      if (focusPanel) focusSoon(panel);
    }
  } catch (error) {
    if (loadToken !== rewriteVariantState.loadToken || requestedProject !== state.projectId) return;
    rewriteVariantState.reviewToken += 1;
    rewriteVariantState.template = null;
    rewriteVariantState.list = null;
    rewriteVariantState.detail = null;
    rewriteVariantState.review = null;
    $('#rewrite-variant-status').textContent = error.message;
    $('#rewrite-variant-status').className = 'mode-readiness blocked';
    $('#rewrite-variant-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    $('#rewrite-variant-detail').innerHTML = '<div class="empty-state">Rewrite proposal custody is unavailable. No prose was changed.</div>';
    $('#rewrite-review-status').textContent = 'TRUSTED REVIEW UNAVAILABLE';
    $('#rewrite-review-status').className = 'status-dot rewrite-review-status is-error';
    $('#rewrite-variant-review').innerHTML = '<div class="empty-state">Rewrite review is unavailable. No server eligibility or review fact is shown.</div>';
  } finally {
    if (loadToken === rewriteVariantState.loadToken) {
      rewriteVariantState.loading = false;
      panel.removeAttribute('aria-busy');
    }
  }
}

async function captureRewriteVariant() {
  const source = rewriteSource();
  if (!source) return toast('Choose a sealed Writer alternative first.');
  if (source.storedRewriteVariantId) return selectRewriteVariant(source.storedRewriteVariantId, true);
  const request = JSON.parse(JSON.stringify(source.createRequest));
  if (source.modeReceipts?.length) {
    const receipt = source.modeReceipts.find(item => item.runId === $('#rewrite-variant-mode-receipt').value);
    if (!receipt) return toast('Select the exact Mode receipt first.', {assertive:true});
    request.modeReceipt = {runId:receipt.runId, recordDigest:receipt.recordDigest};
  }
  const button = $('#rewrite-variant-capture');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Preserving exact lineage…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/rewrite-variants`, {method:'POST', body:JSON.stringify(request)});
    assertRewriteAuthority(result);
    rewriteVariantState.selectedId = result.rewriteVariant.rewriteVariantId;
    toast('Editable proposal captured · accepted manuscript unchanged');
    await Promise.all([loadRevisionControl(), loadEvents()]);
    await loadRewriteVariants(true);
  } catch (error) {
    toast(error.message, {assertive:true});
  } finally {
    button.textContent = label;
    renderRewriteVariantModeReceipts();
  }
}

async function appendRewriteVariantEdit(event) {
  event.preventDefault();
  const detail = rewriteVariantState.detail;
  if (!detail) return;
  const current = detail.currentRevision;
  const form = event.currentTarget;
  const slotEdits = $$('[data-rewrite-slot]', form).map(row => ({
    spanOrdinal: Number(row.dataset.rewriteSlot),
    operationId: row.dataset.operationId,
    replacementText: $('[data-rewrite-replacement]', row).value,
    rationale: $('[data-rewrite-rationale]', row).value.trim(),
  }));
  if (slotEdits.some(item => !item.rationale)) return toast('Every exact slot needs an edit rationale.', {assertive:true});
  const stamp = rewriteStamp('ui-rewrite-revision');
  const request = {
    schemaVersion: rewriteVariantRequestVersion,
    revisionId: stamp,
    parentRevisionId: current.revisionId,
    expectedParentRecordDigest: current.recordDigest,
    idempotencyKey: `append-${stamp}`,
    action: 'edit',
    title: String(form.elements.title.value || '').trim(),
    summary: String(form.elements.summary.value || '').trim(),
    slotEdits,
    rollbackTarget: null,
  };
  if (!request.title || !request.summary) return toast('Add both a revision title and summary.', {assertive:true});
  const button = $('#rewrite-variant-save');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Sealing peer branch…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/rewrite-variants/${encodeURIComponent(detail.rewriteVariant.rewriteVariantId)}/revisions`, {method:'POST', body:JSON.stringify(request)});
    assertRewriteAuthority(result);
    toast('Bounded proposal revision appended · accepted prose unchanged');
    await Promise.all([loadRevisionControl(), loadEvents()]);
    await loadRewriteVariants(true);
  } catch (error) {
    toast(error.message, {assertive:true});
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function appendRewriteVariantRollback(revisionId, button) {
  const detail = rewriteVariantState.detail;
  const target = (detail?.revisions || []).find(item => item.revisionId === revisionId);
  const current = detail?.currentRevision;
  if (!target || !current) return;
  const stamp = rewriteStamp('ui-rewrite-rollback');
  const request = {
    schemaVersion: rewriteVariantRequestVersion,
    revisionId: stamp,
    parentRevisionId: current.revisionId,
    expectedParentRecordDigest: current.recordDigest,
    idempotencyKey: `append-${stamp}`,
    action: 'rollback',
    title: `Return to revision ${target.revisionNumber}: ${target.title}`,
    summary: `Append an explicit proposal pointer back to ${target.revisionId}; accepted prose remains unchanged.`,
    slotEdits: [],
    rollbackTarget: {revisionId:target.revisionId, recordDigest:target.recordDigest},
  };
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Appending rollback…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/rewrite-variants/${encodeURIComponent(detail.rewriteVariant.rewriteVariantId)}/revisions`, {method:'POST', body:JSON.stringify(request)});
    assertRewriteAuthority(result);
    toast('Rollback pointer appended · no prose was applied');
    await loadEvents();
    await loadRewriteVariants(true);
  } catch (error) {
    toast(error.message, {assertive:true});
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function replayRewriteVariant() {
  const id = rewriteVariantState.detail?.rewriteVariant?.rewriteVariantId;
  if (!id) return;
  const button = $('#rewrite-variant-replay');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Verifying…';
  try {
    const report = await api(`/v1/projects/${state.projectId}/rewrite-variants/${encodeURIComponent(id)}/replay`, {cache:'no-store'});
    assertRewriteAuthority(report);
    const stale = report.currentHeadMatchesBase ? '' : ' · accepted head has since advanced';
    toast(report.valid ? `Proposal replay verified · ${formatNumber(report.revisionCount)} revisions${stale}` : `Proposal replay failed: ${(report.failures || []).join(', ')}`, {assertive:!report.valid});
  } catch (error) {
    toast(error.message, {assertive:true});
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function recoverRewriteVariants() {
  if (!state.projectId) return;
  const button = $('#rewrite-variant-recover');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Auditing…';
  try {
    const report = await api(`/v1/projects/${state.projectId}/rewrite-variants/recover`, {cache:'no-store'});
    assertRewriteAuthority(report);
    const issues = report.invalidRewriteVariantIds.length + report.staleRewriteVariantIds.length + report.orphanedMaterializationBranchIds.length;
    toast(issues
      ? `${formatNumber(issues)} custody issue${issues === 1 ? '' : 's'} reported · history was not rewritten`
      : `${formatNumber(report.validCount)} editable proposal histor${report.validCount === 1 ? 'y' : 'ies'} verified`, {assertive:Boolean(issues)});
    await loadRewriteVariants();
  } catch (error) {
    toast(error.message, {assertive:true});
  } finally {
    button.disabled = false;
    button.textContent = label;
  }
}

async function inspectRewriteVariantBranch(branchId) {
  if (!branchId) return;
  if (typeof openWriterVariantBranch === 'function') {
    await openWriterVariantBranch(branchId);
    return;
  }
  toast(`Peer branch ${branchId} is preserved; open Revision Control to inspect its exact diff.`);
}

function bindRewriteVariantUI() {
  $('#rewrite-variant-refresh')?.addEventListener('click', () => loadRewriteVariants(true));
  $('#rewrite-variant-recover')?.addEventListener('click', recoverRewriteVariants);
  $('#rewrite-variant-source')?.addEventListener('change', renderRewriteVariantModeReceipts);
  $('#rewrite-variant-mode-receipt')?.addEventListener('change', renderRewriteVariantModeReceipts);
  $('#rewrite-variant-capture')?.addEventListener('click', captureRewriteVariant);
  $('[data-view="changes"]')?.addEventListener('click', () => loadRewriteVariants());
}

document.addEventListener('DOMContentLoaded', bindRewriteVariantUI);
