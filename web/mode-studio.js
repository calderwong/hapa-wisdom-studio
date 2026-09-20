const modeStudioState = {
  mode: 'evaluate',
  runs: [],
  selectedRunId: null,
};

const modeStudioContracts = {
  evaluate: {
    title: 'Prepare an Evaluate request',
    action: 'Run Evaluate',
    chip: 'NO PROSE REWRITE',
    description: 'Run selected Wisdom Cards against bounded writing and record their evidence, diagnosis, action, preserve rule, and success test.',
    allowed: 'Card routing, Card protocol reasoning, evidence-bound diagnosis, a proposed Revision Transaction, and Card Experience.',
    creates: 'One analysis run and proposal-only editorial plan.',
    never: 'Generate or replace prose, create a merge, apply a patch, move the accepted head, or promote canon.',
  },
  recommend: {
    title: 'Project a Card recommendation',
    action: 'Create Recommendation',
    chip: 'SEALED CARD ACTIONS ONLY',
    description: 'Turn one exact Evaluate result into a compact, reusable set of Card actions, invariants, and success gates without invoking another model.',
    allowed: 'Read one exact Evaluate run and project its already sealed Card actions.',
    creates: 'One immutable recommendation receipt linked to the source analysis and Card runs.',
    never: 'Invoke a provider, rewrite prose, merge, apply, move the accepted head, or promote canon.',
  },
  enhance: {
    title: 'Enhance exact existing prose',
    action: 'Create Enhancement Variants',
    chip: 'INERT EXACT-SPAN VARIANTS',
    description: 'Use an accepted Card plan to improve only exact Patch Preview spans. The specified Evaluate run must own the transaction and proposal.',
    allowed: 'Generate bounded alternatives inside reviewed exact spans with verbatim invariant guards.',
    creates: 'Separate inert peer branches for comparison and later independent evaluation.',
    never: 'Edit outside selected spans, merge a variant, apply it, move the accepted head, or promote canon.',
  },
  storyboard: {
    title: 'Propose a Card-guided Storyboard',
    action: 'Generate Storyboard Proposals',
    chip: 'ARCHITECTURE · PROPOSAL ONLY',
    description: 'Use exact source units, semantic candidates, and sealed Card findings to propose separate Storyboards, Scene Cards, and Beats.',
    allowed: 'Create grounded alternative story-architecture artifacts with explicit Unknowns.',
    creates: 'Proposed Storyboard, Scene Card, and Beat artifacts with source and Card lineage.',
    never: 'Rewrite manuscript prose, collapse alternatives, move the accepted head, or promote canon.',
  },
  generate: {
    title: 'Generate bounded prose variants',
    action: 'Generate Inert Variants',
    chip: 'GENERATE · NEVER MERGE',
    description: 'Run the verified Writer generator against an accepted Card transaction and exact current Patch Preview.',
    allowed: 'Create one to three trusted, exact-span prose alternatives on separate peer branches.',
    creates: 'Inert Writer Generation variants with provider/model and guard-verification lineage.',
    never: 'Merge, apply, change the accepted head, mutate story state, promote canon, or claim Avatar participation.',
  },
  update: {
    title: 'Record one exact targeted update',
    action: 'Record Exact Update Selection',
    chip: 'EXACT TARGET REQUIRED',
    description: 'Bind a human partial-selection decision to one exact Patch Preview proposal, revision, and record digest.',
    allowed: 'Record an explicit disposition for every exact operation and bounded follow-up tickets for discarded work.',
    creates: 'An append-only, inert Partial Merge selection revision.',
    never: 'Guess a target, generate prose, merge, apply, move the accepted head, or promote canon.',
  },
};

const modeStudioPreflightProfiles = {
  evaluate: {role: 'Card protocol evaluator', executor: 'CardProtocolExecutor', operation: 'cardReasoning', outputBudget: '1,400 completion tokens per selected Card'},
  recommend: {role: 'Deterministic recommendation projector', executor: 'ModeExecutionBackend · sealed Evaluate projection', operation: null, outputBudget: '0 model tokens · deterministic projection'},
  enhance: {role: 'Card-bound Writer generator', executor: 'WriterGenerationStore', operation: 'writerGeneration', outputBudget: '16,000 completion tokens per bounded invocation'},
  storyboard: {role: 'Card-guided Storyboard generator', executor: 'StoryboardGenerationService', operation: 'storyboardGeneration', outputBudget: '12,000 completion tokens per bounded invocation'},
  generate: {role: 'Bounded Writer generator', executor: 'WriterGenerationStore', operation: 'writerGeneration', outputBudget: '16,000 completion tokens per bounded invocation'},
  update: {role: 'Authenticated human exact-target selector', executor: 'PartialMergeStore', operation: null, outputBudget: '0 model tokens · deterministic append-only decision'},
};

function modeStudioSelectedProviderSnapshot() {
  const selection = state.providers?.selection;
  if (!selection) return null;
  return (state.providers.providers || []).find(provider => providerId(provider) === selection.providerId) || null;
}

function modeStudioInputInspection() {
  const raw = $('#mode-studio-input')?.value || '';
  try {
    const value = JSON.parse(raw);
    if (!value || Array.isArray(value) || typeof value !== 'object') throw new Error('Input must be one JSON object.');
    const placeholders = [...new Set((raw.match(/\b(?:COPY|CHOOSE|LOAD)_[A-Z0-9_]+\b/g) || []))];
    return {value, placeholders, error: null};
  } catch (error) {
    return {value: null, placeholders: [], error: error.message};
  }
}

function modeStudioCanaryFacts(mode, operation, provider) {
  if (!operation) return {state: 'not-invoked', label: 'Deterministic · no provider canary required', digest: null};
  const probe = provider?.probe || {};
  const fields = {
    cardReasoning: ['verified', 'canaryResponseDigest'],
    storyboardGeneration: ['storyboardVerified', 'storyboardVerificationDigest'],
    writerGeneration: ['writerGenerationVerified', 'writerGenerationVerificationDigest'],
  };
  const [flag, digestField] = fields[operation] || [];
  const verified = Boolean(flag && probe[flag] === true);
  return {
    state: verified ? 'verified' : 'blocked',
    label: verified ? `${operation.replace(/([A-Z])/g, ' $1').toLowerCase()} canary current` : `${operation.replace(/([A-Z])/g, ' $1').toLowerCase()} canary not current`,
    digest: verified ? probe[digestField] || null : null,
  };
}

function renderModeStudioPreflight() {
  const grid = $('#mode-studio-preflight-grid');
  const warningNode = $('#mode-studio-warnings');
  const stateNode = $('#mode-studio-preflight-state');
  if (!grid || !warningNode || !stateNode) return;
  const mode = modeStudioState.mode;
  const profile = modeStudioPreflightProfiles[mode];
  const inspection = modeStudioInputInspection();
  const executionPath = inspection.value?.analysisRequest?.executionPath;
  const deterministicEvaluate = mode === 'evaluate' && executionPath !== 'verified-provider';
  const operation = deterministicEvaluate ? null : profile.operation;
  const requiresProvider = Boolean(operation);
  const provider = modeStudioSelectedProviderSnapshot();
  const selection = state.providers?.selection || {};
  const probe = provider?.probe || {};
  const readiness = state.readiness?.operations?.modeOrchestration?.contracts?.[mode];
  const canary = modeStudioCanaryFacts(mode, operation, provider);
  const warnings = [];
  if (!state.projectId) warnings.push('Choose a Studio before executing this contract.');
  if (inspection.error) warnings.push(`Exact input is invalid JSON: ${inspection.error}`);
  if (inspection.placeholders.length) warnings.push(`Replace unresolved exact-binding placeholders: ${inspection.placeholders.join(', ')}.`);
  if (requiresProvider && !selection.providerId) warnings.push('Select a concrete provider and model.');
  if (requiresProvider && canary.state !== 'verified') warnings.push(`Run the distinct ${canary.label.replace(' not current', '')} before generation.`);
  if (readiness && readiness.available !== true) warnings.push(readiness.reason || 'This closed mode contract is not ready.');
  if (requiresProvider) warnings.push('Exact prompt tokens are counted and sealed at dispatch; the displayed number is the hard completion cap, not a guessed total-context claim.');
  if (['enhance','generate','update'].includes(mode)) warnings.push('Exact Patch Preview, accepted-head, and digest bindings are mandatory; execution creates no automatic merge or acceptance.');
  const blocking = Boolean(inspection.error || inspection.placeholders.length || (requiresProvider && (!selection.providerId || canary.state !== 'verified')) || (readiness && readiness.available !== true) || !state.projectId);
  const adapter = provider?.adapter || {};
  const provenance = requiresProvider
    ? `${selection.providerId || 'unbound'} · ${selection.modelId || 'unbound'} · ${adapter.id || 'adapter-unbound'} ${adapter.version || ''}`
    : 'Deterministic Studio code · no model invocation';
  const verification = requiresProvider
    ? `${probe.checkedAt || 'not checked'}${probe.expiresAt ? ` → expires ${probe.expiresAt}` : ''}`
    : 'Not applicable';
  grid.innerHTML = `<article><span>ROLE</span><strong>${esc(deterministicEvaluate ? 'Deterministic Card evidence preparer' : profile.role)}</strong><small>Mode ${esc(mode)} · identity does not imply Avatar participation.</small></article><article><span>MODEL + EXECUTOR</span><strong>${esc(requiresProvider ? `${selection.modelId || 'UNBOUND'} · ${profile.executor}` : profile.executor)}</strong><small>${esc(readiness?.execution || (requiresProvider ? 'provider contract unavailable' : 'deterministic closed contract'))}</small></article><article><span>CAPABILITY CANARY</span><strong class="is-${esc(canary.state)}">${esc(canary.label)}</strong><small>${canary.digest ? `sha256:${esc(canary.digest)}` : 'No canary digest claimed.'}</small></article><article><span>TOKEN BUDGET</span><strong>${esc(deterministicEvaluate ? '0 model tokens · deterministic scaffold' : profile.outputBudget)}</strong><small>${requiresProvider ? 'Exact input receipt required at dispatch.' : 'No generation budget is consumed.'}</small></article><article><span>PROVENANCE</span><strong>${esc(provenance)}</strong><small>${esc(verification)}</small></article>`;
  stateNode.textContent = blocking ? 'BLOCKED' : (requiresProvider ? 'READY · VERIFIED' : 'READY · DETERMINISTIC');
  stateNode.className = `mode-authority-chip ${blocking ? 'is-blocked' : 'is-ready'}`;
  warningNode.className = `mode-studio-warnings ${blocking ? 'is-blocked' : 'is-ready'}`;
  warningNode.innerHTML = warnings.length ? `<strong>${blocking ? 'Resolve before execution' : 'Boundaries before execution'}</strong><ul>${warnings.map(item => `<li>${esc(item)}</li>`).join('')}</ul>` : '<strong>Preflight clear.</strong> The server will still revalidate every exact binding at dispatch.';
  const runButton = $('#mode-studio-run');
  if (runButton && runButton.textContent !== 'Running closed contract…') runButton.disabled = blocking;
}

function modeStudioLatest(mode) {
  return modeStudioState.runs.find(run => run.mode === mode);
}

function modeStudioWriterPlaceholder(purpose) {
  return {
    schemaVersion: 'hapa.writer-generation-command.v1',
    generationId: `${purpose}-generation-id`,
    requestId: `${purpose}-request-id`,
    idempotencyKey: `${purpose}-writer-idempotency`,
    revisionTransactionId: 'COPY_FROM_ACCEPTED_CARD_PLAN',
    acceptedProposalId: 'COPY_FROM_ACCEPTED_CARD_PLAN',
    patchPreviewProposalId: 'COPY_FROM_CHANGES_WORKBENCH',
    patchPreviewRevisionId: 'COPY_EXACT_PREVIEW_REVISION',
    expectedPatchPreviewRecordDigest: 'COPY_64_CHARACTER_PREVIEW_DIGEST',
    expectedHeadVersionId: 'COPY_CURRENT_MANUSCRIPT_VERSION',
    expectedHeadDigest: 'COPY_64_CHARACTER_MANUSCRIPT_DIGEST',
    generationOperation: 'modular-patch',
    variantCount: 2,
    intent: purpose === 'enhance' ? 'Improve the selected existing prose while preserving every bound invariant.' : 'Generate bounded alternatives only inside the selected exact spans.',
    invariantBindings: [],
    intentionalAmbiguities: [],
  };
}

function modeStudioTemplate(mode = modeStudioState.mode) {
  const latestEvaluate = modeStudioLatest('evaluate');
  const analysisReference = latestEvaluate?.executionResult?.primaryReference?.id || 'COPY_EVALUATE_ANALYSIS_RUN_ID';
  if (mode === 'evaluate') {
    const cardId = state.cards?.[0]?.cardId || 'LOAD_WISDOM_CARDS_FIRST';
    return {
      analysisRequest: {
        mode: 'evaluate',
        executionPath: 'deterministic',
        cardIds: [cardId],
        unitType: 'scene',
        context: 'Describe what this passage needs to accomplish for the reader.',
        protectedInvariants: ['Name what must remain true while the passage is evaluated.'],
      },
    };
  }
  if (mode === 'recommend') return {evaluationRunId: analysisReference};
  if (mode === 'enhance') {
    return {evaluationRunId: analysisReference, generationCommand: modeStudioWriterPlaceholder('enhance'), allowTest: false};
  }
  if (mode === 'storyboard') {
    const inputs = state.storyboardGenerationInputs || {};
    const source = inputs.sourceUnits?.find(item => item.unitType === 'chapter') || inputs.sourceUnits?.[0];
    const candidate = inputs.semanticCandidates?.find(item => item.eligible);
    const card = inputs.cardFindings?.find(item => item.eligible);
    return {
      generationKey: `storyboard-${Date.now()}`,
      sourceUnitIds: [source?.unitId || 'CHOOSE_SOURCE_UNIT_IN_STORYBOARD'],
      semanticCandidateRevisionIds: candidate ? [candidate.revisionId] : [],
      cardProtocolRunIds: [card?.protocolRunId || 'RUN_EVALUATE_FIRST'],
      allowTest: false,
    };
  }
  if (mode === 'generate') return {generationCommand: modeStudioWriterPlaceholder('generate'), allowTest: false};
  const preview = state.patchPreview?.revision || state.partialMergeTemplate?.bindings?.preview;
  const proposalId = state.patchPreview?.proposalId || state.selectedPatchPreviewId || 'CHOOSE_PATCH_PREVIEW_IN_CHANGES';
  const revisionId = preview?.revisionId || 'COPY_EXACT_PREVIEW_REVISION';
  const digest = preview?.recordDigest || 'COPY_64_CHARACTER_PREVIEW_DIGEST';
  return {
    target: {targetKind: 'patch-preview-revision', targetId: proposalId, targetRevisionId: revisionId, targetDigest: digest},
    partialMergeRequest: state.partialMergeTemplate?.request || {schemaVersion: 'hapa.partial-merge-create-request.v1'},
  };
}

function renderModeStudioContract() {
  const contract = modeStudioContracts[modeStudioState.mode];
  $$('[data-mode-contract]').forEach(button => {
    const selected = button.dataset.modeContract === modeStudioState.mode;
    button.classList.toggle('is-selected', selected);
    button.setAttribute('aria-checked', String(selected));
  });
  $('#mode-studio-composer-title').textContent = contract.title;
  $('#mode-studio-description').textContent = contract.description;
  $('#mode-studio-authority').textContent = contract.chip;
  $('#mode-studio-run').textContent = contract.action;
  $('#mode-studio-boundary-list').innerHTML = [
    ['May', contract.allowed],
    ['Creates', contract.creates],
    ['Never', contract.never],
  ].map(([label, value]) => `<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('');
  renderModeStudioPreflight();
}

function selectModeStudioContract(mode, {loadTemplate = true} = {}) {
  if (!modeStudioContracts[mode]) return;
  modeStudioState.mode = mode;
  renderModeStudioContract();
  if (loadTemplate) {
    $('#mode-studio-input').value = JSON.stringify(modeStudioTemplate(mode), null, 2);
    $('#mode-studio-key').value = `${mode}-${new Date().toISOString().replace(/[:.]/g, '-').toLowerCase()}`;
  }
  renderModeStudioPreflight();
}

function modeStudioRunTitle(run) {
  const ref = run.executionResult?.primaryReference;
  return ref ? `${ref.kind} · ${ref.id}` : run.runId;
}

function renderModeStudioRuns() {
  const list = $('#mode-studio-run-list');
  if (!state.projectId) {
    list.innerHTML = '<div class="empty-state">Create or choose a Studio first.</div>';
    $('#mode-studio-detail').innerHTML = '<div class="empty-state">Mode receipts belong to one writing Studio.</div>';
    return;
  }
  const runs = modeStudioState.runs || [];
  list.innerHTML = runs.length ? runs.map(run => `
    <button class="mode-studio-run-row${run.runId === modeStudioState.selectedRunId ? ' is-selected' : ''}" type="button" data-mode-run="${esc(run.runId)}" ${run.runId === modeStudioState.selectedRunId ? 'aria-current="true"' : ''}>
      <span>${esc(run.mode)}</span><strong>${esc(modeStudioRunTitle(run))}</strong><small>${esc(String(run.createdAt || '').replace('T', ' ').slice(0, 19))}</small>
    </button>`).join('') : '<div class="empty-state">No mode receipts match this view. Start with Evaluate to ask the Cards what this writing needs.</div>';
  $$('[data-mode-run]', list).forEach(button => button.addEventListener('click', () => selectModeStudioRun(button.dataset.modeRun)));
  renderModeStudioDetail();
}

function renderModeStudioDetail(replay = null) {
  const node = $('#mode-studio-detail');
  const run = modeStudioState.runs.find(item => item.runId === modeStudioState.selectedRunId);
  if (!run) {
    node.innerHTML = '<div class="empty-state">Select a receipt to inspect its exact result reference and authority.</div>';
    return;
  }
  const result = run.executionResult || {};
  const ref = result.primaryReference || {};
  const authority = run.authority || {};
  const integrity = replay ? `<p class="mode-studio-integrity is-${replay.valid ? 'valid' : 'invalid'}">${replay.valid ? 'Replay verified' : 'Replay requires attention'} · ${replay.failures?.length || 0} integrity finding${replay.failures?.length === 1 ? '' : 's'} · no mutation performed</p>` : '<p class="mode-studio-integrity">Replay has not been requested in this view.</p>';
  node.innerHTML = `
    <span class="truth-label">${esc(run.mode)} · ${esc(run.state)} · ${esc(result.outputDisposition || '')}</span>
    <h3>${esc(modeStudioRunTitle(run))}</h3>
    <p class="mode-result-ref"><strong>Primary result</strong><br><code>${esc(ref.kind || 'reference')} · ${esc(ref.id || '')}</code>${ref.revisionId ? `<br><code>revision ${esc(ref.revisionId)}</code>` : ''}</p>
    <dl>
      <div><dt>Receipt</dt><dd><code>${esc(run.runId)}</code></dd></div>
      <div><dt>Request name</dt><dd>${esc(run.idempotencyKey)}</dd></div>
      <div><dt>Rewrite allowed</dt><dd>${authority.proseRewriteAllowed ? 'Bounded inert variants only' : 'No'}</dd></div>
      <div><dt>Merge allowed</dt><dd>${authority.mergeAllowed ? 'Yes' : 'No'}</dd></div>
      <div><dt>Exact target</dt><dd>${authority.exactTargetRequired ? 'Required and verified' : 'Not required'}</dd></div>
      <div><dt>Receipt digest</dt><dd><code>${esc(run.recordDigest)}</code></dd></div>
    </dl>
    ${integrity}
    <div class="button-row"><button class="secondary compact" type="button" data-mode-replay="${esc(run.runId)}">Verify replay</button><button class="ghost compact" type="button" data-mode-use-result="${esc(run.mode)}">Use as next input</button></div>
    <p class="fine-print">Accepted head, canon, external state, and Avatar participation remain unchanged by this receipt.</p>`;
  $('[data-mode-replay]', node)?.addEventListener('click', () => replayModeStudioRun(run.runId));
  $('[data-mode-use-result]', node)?.addEventListener('click', () => useModeStudioResult(run));
}

async function selectModeStudioRun(runId) {
  modeStudioState.selectedRunId = runId;
  renderModeStudioRuns();
  focusSoon($('#mode-studio-detail'));
}

function useModeStudioResult(run) {
  if (run.mode === 'evaluate') selectModeStudioContract('recommend');
  else if (run.mode === 'recommend') selectModeStudioContract('enhance');
  else selectModeStudioContract(run.mode, {loadTemplate: false});
  $('#mode-studio-input').focus();
}

async function loadModeStudioRuns(showToast = false) {
  if (!state.projectId) {
    modeStudioState.runs = [];
    modeStudioState.selectedRunId = null;
    renderModeStudioRuns();
    return;
  }
  try {
    const filter = $('#mode-studio-filter').value;
    const data = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/mode-runs${filter ? `?mode=${encodeURIComponent(filter)}` : ''}`);
    modeStudioState.runs = data.items || [];
    if (!modeStudioState.runs.some(run => run.runId === modeStudioState.selectedRunId)) modeStudioState.selectedRunId = modeStudioState.runs[0]?.runId || null;
    renderModeStudioRuns();
    if (showToast) toast(`${formatNumber(data.count)} immutable mode receipt${data.count === 1 ? '' : 's'} loaded`);
  } catch (error) {
    modeStudioState.runs = [];
    modeStudioState.selectedRunId = null;
    renderModeStudioRuns();
    toast(error.message);
  }
}

async function runModeStudio(event) {
  event.preventDefault();
  if (!state.projectId) return toast('Create or choose a Studio first');
  let modeInput;
  try {
    modeInput = JSON.parse($('#mode-studio-input').value);
    if (!modeInput || Array.isArray(modeInput) || typeof modeInput !== 'object') throw new Error('Mode input must be one JSON object.');
  } catch (error) {
    return toast(`Check the mode input: ${error.message}`, {assertive: true});
  }
  const idempotencyKey = $('#mode-studio-key').value.trim();
  if (!idempotencyKey) return toast('Give this request a retry-safe name');
  const button = $('#mode-studio-run');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Running closed contract…';
  try {
    const result = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/mode-runs`, {
      method: 'POST',
      body: JSON.stringify({mode: modeStudioState.mode, idempotencyKey, input: modeInput}),
    });
    modeStudioState.selectedRunId = result.modeRun.runId;
    toast(result.idempotentReplay ? 'Exact prior receipt returned · no work repeated' : `${modeStudioState.mode} completed · immutable receipt appended`);
    await loadModeStudioRuns();
    await loadEvents();
  } catch (error) {
    toast(error.message, {assertive: true});
  } finally {
    button.textContent = label;
    renderModeStudioPreflight();
  }
}

async function replayModeStudioRun(runId) {
  if (!state.projectId || !runId) return;
  try {
    const replay = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/mode-runs/${encodeURIComponent(runId)}/replay`);
    renderModeStudioDetail(replay);
    toast(replay.valid ? 'Mode receipt replay verified' : 'Mode receipt replay found an integrity problem');
  } catch (error) { toast(error.message, {assertive: true}); }
}

async function recoverModeStudioRuns() {
  if (!state.projectId) return toast('Create or choose a Studio first');
  const button = $('#mode-studio-recover');
  const label = button.textContent;
  button.disabled = true;
  button.textContent = 'Verifying…';
  try {
    const result = await api(`/v1/projects/${encodeURIComponent(state.projectId)}/mode-runs/recover`);
    toast(result.invalidRunIds.length ? `${result.invalidRunIds.length} receipt${result.invalidRunIds.length === 1 ? '' : 's'} require attention` : `${result.validCount} mode receipt${result.validCount === 1 ? '' : 's'} verified`);
    await loadModeStudioRuns();
  } catch (error) { toast(error.message, {assertive: true}); }
  finally { button.disabled = false; button.textContent = label; }
}

function bindModeStudio() {
  $$('[data-mode-contract]').forEach((button, index, buttons) => {
    button.addEventListener('click', () => selectModeStudioContract(button.dataset.modeContract));
    button.addEventListener('keydown', event => {
      const direction = ['ArrowRight', 'ArrowDown'].includes(event.key) ? 1 : ['ArrowLeft', 'ArrowUp'].includes(event.key) ? -1 : 0;
      if (!direction) return;
      event.preventDefault();
      buttons[(index + direction + buttons.length) % buttons.length].focus();
    });
  });
  $('#mode-studio-template').addEventListener('click', () => selectModeStudioContract(modeStudioState.mode));
  $('#mode-studio-form').addEventListener('submit', runModeStudio);
  $('#mode-studio-input').addEventListener('input', renderModeStudioPreflight);
  $('#mode-studio-key').addEventListener('input', renderModeStudioPreflight);
  $('#mode-studio-filter').addEventListener('change', () => loadModeStudioRuns());
  $('#mode-studio-refresh').addEventListener('click', () => loadModeStudioRuns(true));
  $('#mode-studio-recover').addEventListener('click', recoverModeStudioRuns);
  $('[data-view="mode-studio"]').addEventListener('click', () => loadModeStudioRuns());
  selectModeStudioContract('evaluate');
  renderModeStudioRuns();
}

document.addEventListener('DOMContentLoaded', bindModeStudio);
