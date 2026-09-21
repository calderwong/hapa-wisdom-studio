const state = { projects: [], projectId: localStorage.getItem('hapa-wisdom-project') || null, cards: [], decks: [], selectedCardId: localStorage.getItem('hapa-wisdom-card') || 'NAR-007', workspace: null, opportunities: null, selectedOpportunityId: null, guidedChange: null, hierarchy: null, manuscriptVersion: null, manuscriptUnits: [], selectedHierarchyUnitId: null, storyType: 'scene', storyObjects: [], storyObjectIndex: [], selectedStoryObjectId: null, capabilities: null, readiness: null, providers: null, providerBusy: false, activationBundles: null, cardRelationships: null, tagRegistry: null, subdeckTaxonomy: null, cardQuality: null, semanticQualityReport: null, semanticQualityLoading: false, causalityGraphs: [], causalityGraph: null, selectedCausalityGraphId: null, selectedCausalityTarget: null, causalityBusy: false, causalitySync: {hierarchyUnitIds:[], storyObjectIds:[]}, cardAnswerCoverage: null, agentRegistry: null, agentResolutions: [], avatarExecutor: null, storyArtifacts: null, storyArtifactCatalog: [], selectedStoryArtifactId: null, selectedStoryArtifactDetail: null, storyboardGenerationInputs: null, storyboardFocusSemanticQueue: null, storyboardWorkbenchTemplate: null, storyboardWorkbenchCommands: null, storyboardWorkbenchOperation: 'edit', storyboardWorkbenchDraft: null, storyboardWorkbenchStagedHistory: [], reverseOutline: null, reverseOutlinePlans: null, reverseOutlineGroupId: null, reverseOutlineOriginalOrder: [], reverseOutlineOrder: [], reverseOutlineMoveHistory: [], selectedReverseOutlineCardId: null, draggedReverseOutlineUnitId: null, distillationPlan: null, semanticQueue: null, semanticReviewProjection: null, semanticReviewSelection: [], semanticReviewTypeOptions: {storyObjectTypes:[], relationshipTypes:[]}, incrementalDistillationPlan: null, incrementalDistillationRun: null, incrementalDistillationRunId: null, incrementalDistillationBusy: false, revisionPass: null, revisionPassTargets: null, revisionPassHistory: null, revisionHead: null, revisionBranches: null, revisionBranch: null, revisionHeadHistory: null, selectedRevisionBranchId: null, revisionDiffContents: {}, patchPreviews: null, selectedPatchPreviewId: null, patchPreview: null, patchPreviewTemplate: null, patchPreviewDraftMode: null, patchPreviewDraftDiffId: null, partialMerges: null, selectedPartialMergeId: null, partialMerge: null, partialMergeTemplate: null, partialMergeDraftMode: null, writerAcceptedPlans: [], writerPlanId: null, writerPreviewId: null, writerTemplate: null, writerGenerations: null, continuitySentinels: null, continuitySentinelTemplate: null, continuitySentinelVariant: null, continuitySentinelCandidateText: null, readerProfiles: [], blindSessions: [], selectedBlindSessionId: null, blindSession: null, blindPacket: null, blindVersionOptions: [] };
const $ = (selector, root = document) => root.querySelector(selector);
const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];
const esc = (value = '') => String(value).replace(/[&<>'"]/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[char]));
const deckClasses = {'Narrative':'deck-narrative','Character & Reader Psychology':'deck-character-reader','Worldbuilding as Systems Thinking':'deck-worldbuilding','Genre Logic':'deck-genre','Revision & Diagnostics':'deck-revision'};
const prefersReducedMotion = () => window.matchMedia('(prefers-reduced-motion: reduce)').matches;
const workspaceViews = {
  write: ['studio', 'manuscript'],
  story: ['story', 'storyboard', 'distillation'],
  cards: ['cards', 'council'],
  review: ['changes', 'blind-review'],
  learn: ['lineage', 'inheritance-lab'],
  settings: ['mode-studio'],
};
const viewWorkspace = Object.fromEntries(Object.entries(workspaceViews).flatMap(([workspace, views]) => views.map(view => [view, workspace])));
let currentView = 'studio';
let draftDirty = false;
let locallySavedDraft = false;
let pendingGuardAction = null;
const selectionRequestGenerations = new Map();
let cardSelectionTrigger = null;
let storySelectionTrigger = null;
let opportunitySelectionTrigger = null;
let guidedChangeTrigger = null;
function beginSelectionRequest(surface, recordId) {
  const generation = (selectionRequestGenerations.get(surface)?.generation || 0) + 1;
  const request = {generation, recordId}; selectionRequestGenerations.set(surface, request); return request;
}
function selectionRequestIsCurrent(surface, request) {
  const current = selectionRequestGenerations.get(surface);
  return current?.generation === request.generation && current?.recordId === request.recordId;
}
function narrowSelectionLayout() { return window.matchMedia('(max-width: 899px)').matches; }
function setInspectorHtml(selectors, html) {
  selectors.forEach(selector => { const node = $(selector); if (node) { node.innerHTML = html; node.scrollTop = 0; } });
}
function openSelectionSheet(dialogSelector, trigger, titleSelector = '[data-inspector-title]') {
  if (!narrowSelectionLayout()) return;
  const dialog = $(dialogSelector); if (!dialog) return;
  if (!dialog.open) dialog.showModal();
  focusSoon($(titleSelector, dialog) || $('button', dialog));
  if (dialogSelector === '#card-inspector-dialog') cardSelectionTrigger = trigger || document.activeElement;
  if (dialogSelector === '#story-inspector-dialog') storySelectionTrigger = trigger || document.activeElement;
  if (dialogSelector === '#opportunity-inspector-dialog') opportunitySelectionTrigger = trigger || document.activeElement;
}
function unicodeOffsetToCodeUnit(value, codePointOffset) {
  let codePoints = 0; let codeUnits = 0;
  for (const character of String(value || '')) {
    if (codePoints >= Number(codePointOffset || 0)) break;
    codeUnits += character.length; codePoints += 1;
  }
  return codeUnits;
}
function sliceUnicodeOffsets(value, startOffset, endOffset) {
  const text = String(value || '');
  return text.slice(unicodeOffsetToCodeUnit(text, startOffset), unicodeOffsetToCodeUnit(text, endOffset));
}
function codeUnitToUnicodeOffset(value, codeUnitOffset) {
  return [...String(value || '').slice(0, Number(codeUnitOffset || 0))].length;
}

function focusSoon(node) { if (node) window.requestAnimationFrame(() => node.focus({preventScroll:false})); }
function scrollToElement(node, block = 'nearest') { node?.scrollIntoView({behavior:prefersReducedMotion() ? 'auto' : 'smooth', block}); }
function announceError(message) {
  const node = $('#assertive-announcer');
  if (!node) return;
  node.textContent = '';
  window.requestAnimationFrame(() => { node.textContent = String(message || 'The requested Studio action failed.'); });
}

function browserCsrfToken() {
  const prefix = 'hapa_wisdom_csrf=';
  const item = document.cookie.split(';').map(value => value.trim()).find(value => value.startsWith(prefix));
  return item ? decodeURIComponent(item.slice(prefix.length)) : '';
}
async function api(path, options = {}, allowSessionRefresh = true) {
  const method = String(options.method || 'GET').toUpperCase();
  const csrf = !['GET','HEAD','OPTIONS'].includes(method) ? browserCsrfToken() : '';
  const headers = {'Content-Type':'application/json', ...(options.headers || {})};
  if (csrf) headers['X-Hapa-CSRF'] = csrf;
  const response = await fetch(path, {...options, method, credentials:'same-origin', headers});
  const payload = await response.json().catch(() => ({}));
  const refreshSession = response.status === 401 || (response.status === 403 && payload.code === 'csrf_validation_failed');
  if (refreshSession && allowSessionRefresh) {
    const session = await fetch('/session', {credentials:'same-origin', cache:'no-store'});
    if (session.ok) return api(path, options, false);
  }
  if (!response.ok) { const error = new Error(payload.error || payload.message || `${response.status} ${response.statusText}`); error.payload = payload; announceError(error.message); throw error; }
  return payload;
}
function toast(message, options = {}) { const node = $('#toast'); node.textContent = message; node.classList.add('show'); if (options.assertive) announceError(message); clearTimeout(toast.timer); toast.timer = setTimeout(() => node.classList.remove('show'), 2600); }
function formatNumber(value) { return new Intl.NumberFormat().format(Number(value || 0)); }
function currentProject() { return state.projects.find(project => project.id === state.projectId); }

function navigationStorageKey(projectId = state.projectId) { return `hapa-wisdom-view:${projectId || 'none'}`; }
function draftStorageKey(projectId = state.projectId) { return `hapa-wisdom-source-draft:${projectId || 'none'}`; }
function hashView() {
  const match = window.location.hash.match(/^#(?:view-)?([a-z0-9-]+)$/);
  return match && viewWorkspace[match[1]] ? match[1] : null;
}
function renderWorkspaceNavigation(workspace, view) {
  $$('.workspace-nav-item').forEach(button => {
    const selected = button.dataset.workspace === workspace;
    button.classList.toggle('active', selected);
    if (selected) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  });
  $$('.nav-item').forEach(button => {
    const visible = button.dataset.workspace === workspace;
    const selected = button.dataset.view === view;
    button.hidden = !visible;
    button.classList.toggle('active', selected);
    if (selected) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  });
  const settings = $('#studio-settings-button');
  if (settings) {
    if (workspace === 'settings') settings.setAttribute('aria-current', 'page');
    else settings.removeAttribute('aria-current');
  }
}
function activateView(view, {focus = true, writeHash = true} = {}) {
  if (!viewWorkspace[view] || !$(`#view-${view}`)) return false;
  currentView = view;
  const workspace = viewWorkspace[view];
  renderWorkspaceNavigation(workspace, view);
  $$('.view').forEach(node => {
    const selected = node.id === `view-${view}`;
    node.classList.toggle('active', selected);
    node.hidden = !selected;
  });
  localStorage.setItem(navigationStorageKey(), view);
  if (writeHash && window.location.hash !== `#view-${view}`) history.replaceState(null, '', `#view-${view}`);
  if (focus) focusSoon($(`#view-${view} h2`));
  return true;
}
function activateWorkspace(workspace) {
  const views = workspaceViews[workspace] || [];
  const saved = localStorage.getItem(navigationStorageKey());
  activateView(views.includes(saved) ? saved : views[0]);
}
function renderContextBar() {
  const project = currentProject();
  const version = state.manuscriptVersion;
  const selectedUnit = state.manuscriptUnits.find(item => item.unitId === state.selectedHierarchyUnitId);
  const head = state.revisionHead?.acceptedHead;
  const titleParts = String(selectedUnit?.title || '').split(' · ');
  const documentLabel = titleParts.length > 1 ? titleParts[0] : version?.source_document_id;
  const sceneLabel = titleParts.length > 1 ? titleParts.slice(1).join(' · ') : selectedUnit?.title;
  $('#context-project').textContent = project?.name || 'No project';
  $('#context-document').textContent = documentLabel || 'No source';
  $('#context-scene').textContent = sceneLabel || 'No scene';
  $('#context-branch').textContent = head?.branchName || version?.branch_name || 'No accepted head';
  $('#context-version').textContent = head?.manuscriptVersionId || version?.id || 'No version';
  const save = $('#context-save-state');
  const saveState = draftDirty ? ['Draft not saved','unsaved'] : locallySavedDraft ? ['Draft saved locally','saved-local'] : ['Stored','stored'];
  save.textContent = saveState[0]; save.dataset.state = saveState[1];
  const next = $('#write-next-action'); const copy = $('#write-next-action-copy');
  if (next && copy) {
    if (version) {
      next.textContent = selectedUnit ? `Resume ${selectedUnit.title}` : 'Open manuscript';
      next.dataset.openView = 'manuscript';
      copy.textContent = `Continue from ${selectedUnit?.title || 'the accepted source'}. Generated text remains a proposal until an explicit review decision.`;
    } else if (project) {
      next.textContent = 'Import source below'; next.dataset.openView = 'studio';
      copy.textContent = 'This project has no accepted source yet. Import writing to create a stable version and scene hierarchy.';
    } else {
      next.textContent = 'Create a project below'; next.dataset.openView = 'studio';
      copy.textContent = 'Create a writing project, then import source text. Nothing is sent to a model during setup.';
    }
  }
}
function setDraftDirty(value) { draftDirty = Boolean(value); if (draftDirty) locallySavedDraft = false; renderContextBar(); }
function saveLocalSourceDraft() {
  const form = $('#ingest-form'); if (!form || !state.projectId) return;
  const values = new FormData(form);
  localStorage.setItem(draftStorageKey(), JSON.stringify({sourceName:values.get('sourceName') || '',content:values.get('content') || '',savedAt:new Date().toISOString()}));
  draftDirty = false; locallySavedDraft = true; renderContextBar();
}
function clearSourceDraftFields() {
  const form = $('#ingest-form'); if (!form) return;
  form.elements.sourceName.value = 'manuscript.md'; form.elements.content.value = '';
  draftDirty = false; locallySavedDraft = false;
}
function restoreLocalSourceDraft() {
  if (draftDirty || !state.projectId) return;
  const raw = localStorage.getItem(draftStorageKey()); if (!raw) { locallySavedDraft = false; renderContextBar(); return; }
  try {
    const item = JSON.parse(raw); const form = $('#ingest-form');
    form.elements.sourceName.value = item.sourceName || 'manuscript.md'; form.elements.content.value = item.content || '';
    locallySavedDraft = Boolean(item.content); renderContextBar();
  } catch { localStorage.removeItem(draftStorageKey()); }
}
function guardUnsavedDraft(action) {
  if (!draftDirty) { action(); return; }
  pendingGuardAction = action;
  const dialog = $('#draft-guard-dialog'); if (!dialog.open) dialog.showModal();
}

async function boot() {
  bindNavigation(); bindForms();
  await refreshAll();
}
async function refreshAll() {
  try {
    resetIncrementalDistillationSurface();
    const health = await api('/health');
    $('#health-label').textContent = `Storage/API ready · ${formatNumber(health.counts.cards)} cards`;
    const [capabilities, projectData, deckData, cardData, activationBundles, cardRelationships, tagRegistry, subdeckTaxonomy, agentRegistry, avatarExecutor] = await Promise.all([api('/capabilities'), api('/v1/projects'), api('/v1/decks'), api('/v1/cards?limit=500'), api('/v1/activation-bundles'), api('/v1/card-relationships'), api('/v1/tag-registry').catch(error => ({categories:[],families:[],tags:[],aliases:[],error:{message:error.message}})), api('/v1/subdeck-taxonomy').catch(error => ({tracks:[],families:[],secondaryFacets:[],assignments:[],cardMappings:[],error:{message:error.message}})), api('/v1/agent-registry/agents').catch(error => ({status:'offline',agents:[],count:0,error:{message:error.message}})), api('/v1/avatar-executor').catch(error => ({state:'unavailable',available:false,bindingCount:0,readyBindingCount:0,bindings:[],fallbackPolicy:'explicit-only',error:{message:error.message}}))]);
    state.capabilities = capabilities; state.readiness = capabilities.readiness || health.readiness;
    state.projects = projectData.items; state.decks = deckData.items; state.cards = cardData.items; state.activationBundles = activationBundles; state.cardRelationships = cardRelationships; state.tagRegistry = tagRegistry; state.subdeckTaxonomy = subdeckTaxonomy; state.agentRegistry = agentRegistry; state.avatarExecutor = avatarExecutor;
    state.agentResolutions = await resolveDiscoveredAgents(agentRegistry);
    if (!state.projects.some(project => project.id === state.projectId)) state.projectId = state.projects[0]?.id || null;
    if (state.projectId) { localStorage.setItem('hapa-wisdom-project', state.projectId); state.workspace = await api(`/v1/projects/${state.projectId}/workspace`); }
    renderReadiness(); renderAvatars(); renderStudio(health); renderProjectList(); renderTagRegistry(); renderLearningPaths(); renderCards(); renderCardTopology(); updateActiveProject(); restoreLocalSourceDraft();
    if (state.cards.length) await showCard(state.cards.some(card => card.cardId === state.selectedCardId) ? state.selectedCardId : state.cards[0].cardId);
    await loadProviders();
    if (state.projectId) {
      await loadManuscript();
      await Promise.all([loadStory(), loadStoryboardFocusIndex(), loadCausalityGraphs(), loadChanges(), loadRevisionPass(), loadRevisionControl(), loadPatchPreviews(), loadPartialMerges(), loadStoryboards(), loadReverseOutline(), loadSemanticDistillation(), loadSemanticReviewWorkbench(), loadCardAnswerCoverage(), loadStoryboardGenerationInputs(), loadStoryboardWorkbench()]);
      renderStoryboardBeatFocus(); renderStoryboardWorkbenchEditor();
      await loadWriterGenerations();
      await loadRewriteVariants();
      await loadContinuitySentinels();
      await loadBlindEvaluation();
    } else {
      renderCausalityUnavailable(new Error('Create or choose a writing project to inspect causal analysis.'));
    }
    await loadEvents();
    if (typeof window.loadMemoryExperience === 'function') await window.loadMemoryExperience();
    if (typeof window.loadMemoryInspector === 'function') await window.loadMemoryInspector();
    if (typeof window.loadInheritanceLab === 'function') await window.loadInheritanceLab();
    if (typeof window.loadWisdomSpecialists === 'function') await window.loadWisdomSpecialists();
    if (typeof window.loadMediaHandoffs === 'function') await window.loadMediaHandoffs();
    if (typeof loadToolAuthority === 'function') await loadToolAuthority();
    await Promise.all([loadCardQuality(), loadSemanticQualityReference()]);
  } catch (error) { $('#health-label').textContent = 'Storage/API unavailable'; state.readiness = null; renderReadiness(error); toast(error.message); }
}
function renderReadiness(error = null) {
  const banner = $('#ai-readiness');
  const readiness = state.readiness;
  banner.className = `readiness-banner is-${readiness?.state || 'unavailable'}`;
  $('#readiness-state').textContent = error ? 'UNAVAILABLE' : String(readiness?.state || 'unavailable').replace('-', ' ').toUpperCase();
  const titles = {
    deterministic: 'Deterministic tools only · no AI or Avatar participation',
    'provider-ready': 'Verified AI provider ready',
    degraded: 'AI provider configured but not verified',
    unavailable: 'Studio execution unavailable',
  };
  $('#readiness-title').textContent = error ? 'Could not verify Studio readiness' : titles[readiness?.state] || titles.unavailable;
  $('#readiness-message').textContent = error ? error.message : readiness?.message || 'No readiness report was returned.';
  const modes = readiness?.modes || {};
  $$('#council-mode option').forEach(option => {
    const mode = modes[option.value];
    option.disabled = !mode?.available;
    option.textContent = mode?.label ? `${mode.label}${mode.available ? '' : ' · provider required'}` : option.textContent;
  });
  const current = $('#council-mode').selectedOptions[0];
  if (!current || current.disabled) $('#council-mode').value = Object.keys(modes).find(mode => modes[mode].available) || '';
  renderReasoningExecution();
  renderModeReadiness();
  renderSemanticReadiness();
  renderCardAnswerReadiness();
  renderStoryboardGenerationReadiness();
  renderWriterGenerationReadiness();
  if (typeof renderModeStudioPreflight === 'function') renderModeStudioPreflight();
}
function renderSemanticReadiness() {
  const operation = state.readiness?.operations?.semanticDistillation;
  const ready = operation?.available === true;
  const status = $('#semantic-distillation-status');
  const button = $('#semantic-run-button');
  if (status) {
    status.textContent = ready ? 'Verified provider ready' : (operation?.state === 'degraded' ? 'Provider must be re-verified' : 'Provider verification required');
    status.className = `status-dot ${ready ? '' : 'amber'}`;
  }
  if (button) {
    button.disabled = !ready || !state.projectId || !$('#semantic-unit-select')?.value;
    button.title = ready ? 'Run a real provider against the selected stable unit.' : 'Select and verify a production provider first.';
  }
  renderIncrementalDistillationReadiness(ready, operation);
}
function renderCardAnswerReadiness() {
  const operation = state.readiness?.operations?.cardAnswerCoverage;
  const ready = operation?.available === true;
  const status = $('#card-answer-status'); const button = $('#card-answer-run');
  if (status) {
    status.textContent = ready ? 'All-Card provider canary verified' : (operation?.state === 'degraded' ? 'All-Card canary must be re-verified' : 'Distinct provider verification required');
    status.className = `status-dot ${ready ? '' : 'amber'}`;
  }
  if (button) {
    const hasUnit = Boolean($('#card-answer-unit')?.value);
    button.disabled = !ready || !state.projectId || !hasUnit;
    button.title = ready ? (hasUnit ? 'Evaluate all 160 current Card revisions against this bounded source unit.' : 'Choose one bounded manuscript unit.') : 'Verify the provider’s distinct all-Card answer contract first.';
  }
}
function renderStoryboardGenerationReadiness() {
  const operation = state.readiness?.operations?.storyboardGeneration;
  const ready = operation?.available === true;
  const status = $('#storyboard-generation-status'); const button = $('#storyboard-generate-button');
  const source = $('#storyboard-generation-source')?.value;
  const candidateCount = $$('#storyboard-generation-candidates input:checked').length;
  const cardCount = $$('#storyboard-generation-card-runs input:checked').length;
  if (status) {
    status.textContent = ready ? 'Storyboard provider canary verified' : (operation?.state === 'degraded' ? 'Storyboard canary must be re-verified' : 'Distinct provider verification required');
    status.className = `status-dot ${ready ? '' : 'amber'}`;
  }
  if (button) {
    button.disabled = !ready || !source || candidateCount < 1 || cardCount < 1 || cardCount > 3;
    button.title = ready ? 'Requires one bounded source unit, at least one semantic candidate, and one to three in-scope sealed Card findings.' : 'Verify the provider’s distinct Card-guided Storyboard contract first.';
  }
}
function renderWriterGenerationReadiness() {
  const operation = state.readiness?.operations?.writerGeneration;
  const ready = operation?.available === true;
  const status = $('#writer-generation-status');
  const load = $('#writer-generation-load');
  const generate = $('#writer-generation-submit');
  const hasSources = Boolean($('#writer-generation-plan')?.value && $('#writer-generation-preview')?.value);
  if (status && !state.writerTemplate) {
    status.textContent = ready
      ? 'Writer-generation provider canary verified · choose exact source permissions'
      : (operation?.state === 'degraded' ? 'Writer-generation canary must be re-verified' : 'Distinct Writer-generation provider verification required');
    status.className = `mode-readiness${ready ? '' : ' blocked'}`;
  }
  if (load) {
    load.disabled = !ready || !hasSources;
    load.title = ready ? 'Load exact human-reviewed boundaries without invoking the provider.' : 'Verify the selected provider for bounded Writer generation first.';
  }
  if (generate) generate.disabled = !ready || generate.dataset.eligible !== 'true';
}
function renderReasoningExecution() {
  const select = $('#council-execution');
  if (!select) return;
  const ready = state.readiness?.operations?.cardReasoning?.available === true;
  const option = $('option[value="verified-provider"]', select);
  option.disabled = !ready;
  option.textContent = ready ? 'Verified provider · run Card protocol' : 'Verified provider · verification required';
  if (!ready && select.value === 'verified-provider') select.value = 'deterministic';
}
function semanticRouteReady() {
  const operation = state.readiness?.operations?.semanticCardRouting;
  return operation ? operation.available === true : state.readiness?.operations?.cardReasoning?.available === true;
}
function renderModeReadiness() {
  const mode = $('#council-mode').value;
  const detail = state.readiness?.modes?.[mode];
  const executionPath = $('#council-execution')?.value || 'deterministic';
  const providerReady = state.readiness?.operations?.cardReasoning?.available === true;
  const routeReady = semanticRouteReady();
  const note = $('#council-readiness');
  const button = $('#convene-button');
  const previewButton = $('#route-preview-button');
  if (!detail) {
    note.textContent = 'This mode is unavailable because Studio readiness could not be verified.';
    button.disabled = true;
    if (previewButton) previewButton.disabled = true;
    return;
  }
  const available = mode === 'evaluate' && (executionPath === 'deterministic' || providerReady);
  if (executionPath === 'verified-provider') {
    note.textContent = providerReady ? 'VERIFIED PROVIDER · Each selected Card will run its real evidence, score, guardrail, action, preserve, and success-test protocol.' : 'PROVIDER REQUIRED · Select and verify a production provider first.';
    button.textContent = 'Run genuine Card evaluation';
  } else {
    note.textContent = mode === 'evaluate' ? 'DETERMINISTIC · Source matching and handoff preparation only; no model or Avatar participates.' : `${detail.state.toUpperCase()} · ${detail.reason}`;
    button.textContent = 'Prepare deterministic brief';
  }
  button.disabled = !available;
  if (previewButton) {
    const previewAvailable = mode === 'evaluate' && (executionPath === 'deterministic' || routeReady);
    previewButton.disabled = !previewAvailable;
    previewButton.title = executionPath === 'verified-provider'
      ? (routeReady ? 'Ask the verified provider to nominate zero to three evidence-grounded Cards.' : 'Verify a production provider before semantic routing.')
      : 'Preview explicit human Card candidates, or see an honest No Card result when automatic semantic routing is unavailable.';
  }
}
const cardQualityMetricLabels = {
  routeRelevance: 'Route relevance',
  applicability: 'Applicability',
  evidenceValidity: 'Evidence validity',
  counterevidenceCoverage: 'Counterevidence',
  anchorScoring: 'Anchor scoring',
  guardrailCompliance: 'Guardrails',
  boundedness: 'Bounded action',
  successTestQuality: 'Success test',
};
function cardQualityMetrics(report) {
  const direct = report?.aggregate?.metrics || report?.aggregate?.metricScores;
  if (direct && typeof direct === 'object') return direct;
  const cases = Array.isArray(report?.cases) ? report.cases : [];
  const result = {};
  Object.keys(cardQualityMetricLabels).forEach(key => {
    const values = cases.map(item => item?.metrics?.[key]?.score).filter(Number.isFinite);
    if (values.length) result[key] = {score: values.reduce((sum, value) => sum + value, 0) / values.length, passed: values.every(value => value >= .7)};
  });
  return result;
}
function renderCardQuality(error = null) {
  const node = $('#card-quality-result');
  if (!node) return;
  if (error) {
    node.innerHTML = `<p class="form-error">The reference quality gate could not run: ${esc(error.message)}</p>`;
    return;
  }
  const report = state.cardQuality;
  if (!report) {
    node.innerHTML = '<div class="empty-state quality-empty">No quality report has been returned yet.</div>';
    return;
  }
  const passed = report?.gate?.passed === true;
  const metrics = cardQualityMetrics(report);
  const cards = Object.entries(cardQualityMetricLabels).map(([key, label]) => {
    const metric = metrics[key];
    const raw = typeof metric === 'number' ? metric : metric?.score ?? metric?.meanScore;
    const score = Number.isFinite(raw) ? `${Math.round(raw * 100)}%` : '—';
    const metricPassed = typeof metric === 'object' ? metric?.passed : Number(raw) >= .7;
    return `<div class="quality-metric"><span>${esc(label)}</span><b>${esc(score)}</b><small>${metricPassed === true ? 'Pass' : metricPassed === false ? 'Below gate' : 'Not reported'}</small></div>`;
  }).join('');
  const cases = Array.isArray(report.cases) ? report.cases : [];
  const casePasses = cases.filter(item => item?.passed === true || item?.gate?.passed === true).length;
  const regressions = Array.isArray(report.regressions) ? report.regressions : [];
  const regressionCopy = regressions.length
    ? `<p class="quality-regressions"><strong>${formatNumber(regressions.length)} regression${regressions.length === 1 ? '' : 's'}:</strong> ${esc(regressions.slice(0, 3).map(item => item.cardId || item.caseId || item.id || 'unidentified case').join(', '))}</p>`
    : '';
  node.innerHTML = `<div class="quality-summary"><div class="quality-gate is-${passed ? 'pass' : 'fail'}"><span>Built-in reviewed suite</span><strong>${passed ? 'GATE PASSED' : 'GATE FAILED'}</strong><small>${formatNumber(casePasses)} of ${formatNumber(cases.length)} adversarial and positive cases passed · harness ${esc(report.harnessVersion || 'version not reported')}</small></div><div class="quality-metrics">${cards}</div></div>${regressionCopy}`;
}
async function loadCardQuality(showToast = false) {
  try {
    state.cardQuality = await api('/v1/quality/card-reasoning');
    renderCardQuality();
    if (showToast) toast(state.cardQuality?.gate?.passed === true ? 'Reference Card-reasoning gate passed' : 'Reference Card-reasoning gate found failures');
  } catch (error) {
    state.cardQuality = null;
    renderCardQuality(error);
    if (showToast) toast(error.message);
  }
}

const semanticQualityReportVersion = 'hapa.semantic-quality-report.v1';
function semanticQualityRatio(value) { return Number.isFinite(value) && value >= 0 && value <= 1; }
function semanticQualityMetricsValid(metrics) {
  return Boolean(metrics)
    && [metrics.objects?.precision, metrics.objects?.recall, metrics.objects?.f1,
      metrics.relationships?.precision, metrics.relationships?.recall, metrics.relationships?.f1,
      metrics.aliases?.f1, metrics.anchors?.validity, metrics.claims?.recall,
      metrics.claims?.unsupportedRate, metrics.confidence?.brierScore,
      metrics.confidence?.expectedCalibrationError, metrics.incremental?.stability]
      .every(semanticQualityRatio);
}
function validateSemanticQualityReportForDisplay(report) {
  const valid = report?.schemaVersion === semanticQualityReportVersion
    && typeof report.passed === 'boolean'
    && report.harness?.manuscriptBodiesIncluded === false
    && Number.isInteger(report.suite?.caseCount)
    && Array.isArray(report.cases)
    && report.cases.length === report.suite.caseCount
    && report.cases.every(item => Array.isArray(item?.issues))
    && Array.isArray(report.gates)
    && report.gates.every(gate => typeof gate?.name === 'string' && typeof gate?.metric === 'string'
      && ['greater-than-or-equal', 'less-than-or-equal'].includes(gate?.comparator)
      && typeof gate?.passed === 'boolean' && Number.isFinite(gate?.actual) && Number.isFinite(gate?.threshold))
    && semanticQualityMetricsValid(report.aggregate?.metrics)
    && report.heuristicBaseline?.classification === 'HEURISTIC_NON_SEMANTIC_BASELINE'
    && Array.isArray(report.heuristicBaseline?.limitations)
    && report.heuristicBaseline.limitations.every(item => typeof item === 'string')
    && semanticQualityMetricsValid(report.heuristicBaseline?.metrics)
    && typeof report.reportDigest === 'string' && /^[a-f0-9]{64}$/.test(report.reportDigest);
  if (!valid) throw new Error('Reference response did not match hapa.semantic-quality-report.v1; no metrics were displayed.');
  return report;
}
function semanticQualityPercent(value) { return semanticQualityRatio(value) ? `${(value * 100).toFixed(value === 1 || value === 0 ? 0 : 1)}%` : 'Not reported'; }
function semanticQualityDecimal(value) { return semanticQualityRatio(value) ? value.toFixed(3) : 'Not reported'; }
function semanticQualityMetricGrid(metrics, label) {
  const groups = [
    ['Objects', [['Precision', semanticQualityPercent(metrics.objects.precision)], ['Recall', semanticQualityPercent(metrics.objects.recall)], ['F1', semanticQualityPercent(metrics.objects.f1)]]],
    ['Relationships', [['Precision', semanticQualityPercent(metrics.relationships.precision)], ['Recall', semanticQualityPercent(metrics.relationships.recall)], ['F1', semanticQualityPercent(metrics.relationships.f1)]]],
    ['Aliases', [['F1', semanticQualityPercent(metrics.aliases.f1)]]],
    ['Anchors', [['Validity', semanticQualityPercent(metrics.anchors.validity)]]],
    ['Claims', [['Recall', semanticQualityPercent(metrics.claims.recall)], ['Unsupported rate', semanticQualityPercent(metrics.claims.unsupportedRate)]]],
    ['Confidence', [['Brier', semanticQualityDecimal(metrics.confidence.brierScore)], ['ECE', semanticQualityDecimal(metrics.confidence.expectedCalibrationError)]]],
    ['Incremental', [['Stability', semanticQualityPercent(metrics.incremental.stability)]]],
  ];
  return `<div class="semantic-quality-metrics" role="group" aria-label="${esc(label)}">${groups.map(([group, values]) => `<div class="semantic-quality-metric-group"><span>${esc(group)}</span><dl>${values.map(([name, value]) => `<div><dt>${esc(name)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl></div>`).join('')}</div>`;
}
function semanticQualityIssueCodes(report) {
  const counts = new Map();
  report.cases.forEach(item => (Array.isArray(item?.issues) ? item.issues : []).forEach(issue => {
    const code = typeof issue?.code === 'string' ? issue.code : '';
    if (code) counts.set(code, (counts.get(code) || 0) + 1);
  }));
  return [...counts.entries()].sort(([left], [right]) => left.localeCompare(right));
}
function semanticQualityGateComparator(comparator) { return comparator === 'less-than-or-equal' ? '≤' : '≥'; }
function renderSemanticQualityReport() {
  const report = state.semanticQualityReport;
  const node = $('#semantic-quality-result');
  const panel = $('#semantic-quality-panel');
  if (!node || !panel || !report) return;
  const failedGates = report.gates.filter(gate => gate.passed === false);
  const issueCodes = semanticQualityIssueCodes(report);
  const failedHtml = failedGates.length
    ? `<ul class="semantic-quality-gate-list">${failedGates.map(gate => `<li><strong>${esc(gate.name)}</strong><span>${esc(gate.metric)} · ${esc(gate.actual)} ${semanticQualityGateComparator(gate.comparator)} ${esc(gate.threshold)} required</span></li>`).join('')}</ul>`
    : '<p class="semantic-quality-none">No failed gates in the reviewed suite.</p>';
  const issueHtml = issueCodes.length
    ? `<ul class="semantic-quality-issue-list">${issueCodes.map(([code, count]) => `<li><code>${esc(code)}</code><span>× ${formatNumber(count)}</span></li>`).join('')}</ul>`
    : '<p class="semantic-quality-none">No body-free issue codes were reported.</p>';
  const baseline = report.heuristicBaseline;
  node.innerHTML = `<div class="semantic-quality-overview"><div class="semantic-quality-overall is-${report.passed ? 'pass' : 'fail'}"><span>OVERALL QUALITY GATE</span><strong>${report.passed ? 'PASS' : 'FAIL'}</strong><small>${formatNumber(report.suite.caseCount)} reviewed golden case${report.suite.caseCount === 1 ? '' : 's'} · ${formatNumber(report.gates.length)} explicit gates</small></div>${semanticQualityMetricGrid(report.aggregate.metrics, 'Semantic extraction aggregate metrics')}</div><div class="semantic-quality-findings"><section><h4>Failed gates</h4>${failedHtml}</section><section><h4>Body-free issue codes</h4>${issueHtml}</section></div><section class="semantic-quality-baseline" aria-label="Heuristic non-semantic baseline"><div class="semantic-quality-baseline-heading"><div><p class="kicker">SEPARATE COMPARATOR · NOT SEMANTIC REASONING</p><h4>${esc(baseline.label)}</h4></div><span>${esc(baseline.classification)}</span></div><p>This lexical comparator is visibly separate from the semantic quality gate. Its scores do not certify a provider, model, manuscript, or semantic reasoning capability.</p>${semanticQualityMetricGrid(baseline.metrics, 'Heuristic non-semantic baseline metrics')}<div class="semantic-quality-limitations"><strong>Limitations</strong><ul>${baseline.limitations.map(item => `<li>${esc(item)}</li>`).join('')}</ul></div></section>`;
  node.setAttribute('aria-busy', 'false');
  panel.removeAttribute('aria-busy');
  const status = $('#semantic-quality-status');
  status.textContent = report.passed ? 'PASS · reviewed suite' : 'FAIL · reviewed suite';
  status.className = `status-dot semantic-quality-status is-${report.passed ? 'pass' : 'fail'}`;
  $('#semantic-quality-refresh').disabled = false;
  $('#semantic-quality-replay').disabled = false;
}
function renderSemanticQualityLoading() {
  const panel = $('#semantic-quality-panel'); const node = $('#semantic-quality-result');
  if (!panel || !node) return;
  panel.setAttribute('aria-busy', 'true'); node.setAttribute('aria-busy', 'true');
  $('#semantic-quality-status').textContent = 'LOADING · authenticated reference';
  $('#semantic-quality-status').className = 'status-dot semantic-quality-status amber';
  $('#semantic-quality-refresh').disabled = true; $('#semantic-quality-replay').disabled = true;
  node.innerHTML = '<div class="semantic-quality-loading" role="status"><span aria-hidden="true"></span><strong>Loading reviewed golden cases…</strong><small>No fallback, cached substitute, or manuscript-derived metric is shown while the reference is unavailable.</small></div>';
}
function renderSemanticQualityUnavailable(error) {
  const panel = $('#semantic-quality-panel'); const node = $('#semantic-quality-result');
  if (!panel || !node) return;
  panel.removeAttribute('aria-busy'); node.setAttribute('aria-busy', 'false');
  $('#semantic-quality-status').textContent = 'UNAVAILABLE · no fallback';
  $('#semantic-quality-status').className = 'status-dot semantic-quality-status is-error';
  $('#semantic-quality-refresh').disabled = false; $('#semantic-quality-replay').disabled = true;
  const replayNote = $('#semantic-quality-replay-status');
  replayNote.className = 'semantic-quality-replay-status'; replayNote.setAttribute('role', 'status');
  replayNote.textContent = 'Replay is unavailable until a validated reference report loads.';
  node.innerHTML = `<div class="semantic-quality-error" role="alert"><strong>Reference quality report unavailable</strong><p>${esc(error.message)}</p><small>No fallback or cached substitute is being shown, and no PASS/FAIL conclusion is inferred.</small><button class="ghost compact" type="button" data-semantic-quality-retry>Retry loading reference</button></div>`;
  $('[data-semantic-quality-retry]', node)?.addEventListener('click', () => loadSemanticQualityReference(true));
}
async function loadSemanticQualityReference(showToast = false) {
  if (state.semanticQualityLoading) return;
  state.semanticQualityLoading = true; state.semanticQualityReport = null; renderSemanticQualityLoading();
  const replayNote = $('#semantic-quality-replay-status');
  replayNote.className = 'semantic-quality-replay-status'; replayNote.setAttribute('role', 'status');
  replayNote.textContent = 'Replay has not been verified for the currently loading reference.';
  try {
    const report = await api('/v1/quality/semantic-extraction/reference', {method:'GET', cache:'no-store'});
    state.semanticQualityReport = validateSemanticQualityReportForDisplay(report);
    renderSemanticQualityReport();
    if (showToast) toast(report.passed ? 'Semantic reference gate passed' : 'Semantic reference gate found failed checks');
  } catch (error) {
    state.semanticQualityReport = null; renderSemanticQualityUnavailable(error);
    if (showToast) toast(error.message);
  } finally { state.semanticQualityLoading = false; }
}
function validateSemanticQualityReplay(response, reference) {
  const replayReport = response?.schemaVersion === semanticQualityReportVersion
    ? validateSemanticQualityReportForDisplay(response)
    : (response?.report ? validateSemanticQualityReportForDisplay(response.report) : null);
  const digest = replayReport?.reportDigest || response?.reportDigest;
  const valid = replayReport ? replayReport.reportDigest === reference.reportDigest : response?.valid === true;
  if (!valid || digest !== reference.reportDigest) throw new Error('Replay did not validate the loaded reference digest.');
  return digest;
}
async function replaySemanticQualityReference() {
  const report = state.semanticQualityReport;
  if (!report || state.semanticQualityLoading) return;
  const panel = $('#semantic-quality-panel'); const refresh = $('#semantic-quality-refresh'); const button = $('#semantic-quality-replay'); const note = $('#semantic-quality-replay-status');
  panel.setAttribute('aria-busy', 'true'); refresh.disabled = true; button.disabled = true; button.textContent = 'Verifying replay…';
  note.className = 'semantic-quality-replay-status'; note.setAttribute('role', 'status'); note.textContent = 'Recomputing the deterministic report and comparing its sealed digest…';
  try {
    const response = await api('/v1/quality/semantic-extraction/replay', {method:'POST', body:JSON.stringify({report:state.semanticQualityReport})});
    const digest = validateSemanticQualityReplay(response, report);
    note.textContent = `Replay PASS · deterministic digest ${digest.slice(0, 12)}… matched. No manuscript or provider output was evaluated.`;
    note.className = 'semantic-quality-replay-status is-pass';
    toast('Semantic quality replay matched its sealed report');
  } catch (error) {
    note.setAttribute('role', 'alert'); note.textContent = `Replay unavailable: ${error.message} The loaded reference remains visible but is not replay-verified.`;
    note.className = 'semantic-quality-replay-status is-error';
    toast(error.message);
  } finally {
    panel.removeAttribute('aria-busy'); refresh.disabled = false; button.disabled = !state.semanticQualityReport; button.textContent = 'Verify replay';
  }
}
function providerId(provider) { return provider?.providerId || provider?.id || '';
}
function selectedProvider() {
  const id = $('#provider-select')?.value;
  return state.providers?.providers?.find(provider => providerId(provider) === id) || null;
}
function providerModels(provider) {
  if (!provider) return [];
  const sources = [provider.models, provider.availableModels, provider.modelCatalog, provider.discovery?.models, provider.status?.models];
  const items = sources.find(value => Array.isArray(value)) || [];
  const normalized = items.map(item => {
    if (typeof item === 'string') return { id: item, label: item };
    const id = item?.modelId || item?.id || item?.name;
    return id ? { id, label: item.displayName || item.label || item.name || id } : null;
  }).filter(Boolean);
  const selection = state.providers?.selection;
  const configuredModel = provider.configuredModelId || provider.modelId;
  [configuredModel, selection?.providerId === providerId(provider) ? selection.modelId : null].filter(Boolean).forEach(id => {
    if (!normalized.some(model => model.id === id)) normalized.push({ id, label: id });
  });
  return normalized.filter((model, index, all) => all.findIndex(candidate => candidate.id === model.id) === index);
}
function providerStage(provider, stage) {
  const raw = provider?.stages?.[stage] ?? provider?.status?.[stage] ?? provider?.probe?.[stage] ?? (stage === 'configured' ? provider?.configuration?.configured : undefined) ?? provider?.[stage];
  let value = raw;
  let detail = '';
  if (raw && typeof raw === 'object') {
    detail = raw.message || raw.reason || raw.detail || raw.label || '';
    value = raw.ok ?? raw.value ?? raw.available ?? raw.passed ?? raw.state ?? raw.status;
  }
  const probeDepth = provider?.probe?.depth;
  if (value === false && stage === 'compatible' && probeDepth === 'reachability') return { state: 'unknown', label: 'Not checked' };
  if (value === false && stage === 'verified' && probeDepth !== 'canary') return { state: 'unknown', label: 'Not checked' };
  if (value === true) return { state: 'yes', label: detail || 'Ready' };
  if (value === false) {
    const reason = provider?.probe?.reasonCode;
    const labels = {
      provider_credentials_missing: 'Server credential missing',
      provider_offline: 'Provider offline',
      provider_timeout: 'Connection timed out',
      provider_incompatible: 'Contract incompatible',
      provider_malformed_output: 'Malformed canary output',
      provider_contract_invalid: 'Canary contract failed',
      canary_failed: 'Canary failed',
      model_required: 'Choose a model',
      model_not_available: 'Model unavailable',
    };
    const reasonApplies = (stage === 'configured' && reason === 'provider_credentials_missing') ||
      (stage === 'reachable' && ['provider_offline','provider_timeout'].includes(reason)) ||
      (stage === 'compatible' && provider?.probe?.depth !== 'reachability' && reason !== 'provider_reachable') ||
      (stage === 'verified' && provider?.probe?.depth === 'canary');
    return { state: 'no', label: detail || (reasonApplies && labels[reason]) || 'Not ready' };
  }
  if (typeof value === 'string') {
    const name = value.toLowerCase().replaceAll('_', '-');
    if (['ok','pass','passed','success','ready','available','configured','reachable','compatible','verified'].includes(name)) return { state: 'yes', label: detail || value.replaceAll('-', ' ') };
    if (['disabled','unavailable','offline','failed','error','incompatible','unconfigured','not-configured','not-ready'].includes(name)) return { state: 'no', label: detail || value.replaceAll('-', ' ') };
    if (!['unknown','never','not-checked','unchecked'].includes(name)) detail ||= value.replaceAll('-', ' ');
  }
  return { state: 'unknown', label: detail || 'Not checked' };
}
function renderProviderStages(provider) {
  const stages = ['configured','reachable','compatible','verified'];
  stages.forEach(stage => {
    const result = providerStage(provider, stage);
    const node = $(`[data-provider-stage="${stage}"]`);
    node.className = `provider-stage is-${result.state}`;
    $('small', node).textContent = result.label;
  });
  const summary = $('#provider-summary');
  const verified = providerStage(provider, 'verified').state;
  const compatible = providerStage(provider, 'compatible').state;
  const reachable = providerStage(provider, 'reachable').state;
  const configured = providerStage(provider, 'configured').state;
  const canaryFailed = provider?.probe?.depth === 'canary' && verified === 'no';
  let label = 'Status not checked'; let className = 'is-unknown';
  if (!provider) label = state.providers ? 'Choose a provider' : 'Provider API unavailable';
  else if (verified === 'yes') { label = 'Runtime verified'; className = 'is-ready'; }
  else if (canaryFailed) { label = 'Verification failed'; className = 'is-error'; }
  else if (configured === 'no') { label = 'Setup required'; className = 'is-error'; }
  else if (compatible === 'yes') { label = 'Compatible · verify next'; className = 'is-pending'; }
  else if (reachable === 'yes') { label = 'Connected · compatibility pending'; className = 'is-pending'; }
  else if (reachable === 'no') { label = 'Provider offline'; className = 'is-error'; }
  else if (configured === 'yes') { label = 'Configured · connection unchecked'; className = 'is-pending'; }
  summary.className = `provider-summary ${className}`;
  summary.textContent = label;
}
function renderProviderModels(preferredModelId = '') {
  const provider = selectedProvider();
  const select = $('#provider-model-select');
  const models = providerModels(provider);
  const selection = state.providers?.selection;
  const selected = preferredModelId || (selection?.providerId === providerId(provider) ? selection.modelId : '');
  select.innerHTML = models.length ? `<option value="">Choose a model</option>${models.map(model => `<option value="${esc(model.id)}">${esc(model.label)}</option>`).join('')}` : '<option value="">Check connection to discover models</option>';
  select.disabled = !provider || !models.length || state.providerBusy;
  if (models.some(model => model.id === selected)) select.value = selected;
}
function renderProviderControls() {
  const provider = selectedProvider();
  const providerValue = providerId(provider);
  const modelValue = $('#provider-model-select').value;
  const selection = state.providers?.selection;
  const isSelected = Boolean(providerValue && modelValue && selection?.providerId === providerValue && selection?.modelId === modelValue);
  const compatible = providerStage(provider, 'compatible').state === 'yes';
  $('#provider-save-button').disabled = state.providerBusy || !providerValue || !modelValue || isSelected;
  $('#provider-check-button').disabled = state.providerBusy || !providerValue;
  $('#provider-verify-button').disabled = state.providerBusy || !isSelected || !compatible;
}
function renderProviders(preferredProviderId = '', preferredModelId = '') {
  const select = $('#provider-select');
  const all = Array.isArray(state.providers?.providers) ? state.providers.providers : [];
  const providers = all.filter(provider => !provider.testOnly && provider.truthStatus !== 'synthetic-test' && provider.visibility !== 'test');
  const selection = state.providers?.selection;
  const selected = preferredProviderId || selection?.providerId || '';
  select.innerHTML = providers.length ? `<option value="">Choose a provider</option>${providers.map(provider => `<option value="${esc(providerId(provider))}">${esc(provider.displayName || provider.label || provider.name || providerId(provider))}</option>`).join('')}` : '<option value="">No production providers available</option>';
  select.disabled = !providers.length || state.providerBusy;
  if (providers.some(provider => providerId(provider) === selected)) select.value = selected;
  renderProviderModels(preferredModelId);
  renderProviderStages(selectedProvider());
  renderProviderControls();
}
function showProviderError(error = null) {
  const node = $('#provider-error');
  node.hidden = !error;
  node.textContent = error?.message || '';
}
async function loadProviders(preferredProviderId = '', preferredModelId = '') {
  try {
    state.providers = await api('/v1/providers');
    showProviderError();
    renderProviders(preferredProviderId, preferredModelId);
    if (typeof renderModeStudioPreflight === 'function') renderModeStudioPreflight();
    return true;
  } catch (error) {
    state.providers = null;
    renderProviders();
    if (typeof renderModeStudioPreflight === 'function') renderModeStudioPreflight();
    showProviderError(error);
    return false;
  }
}
async function refreshReadiness() {
  state.readiness = await api('/v1/readiness');
  renderReadiness();
}
async function withProviderBusy(button, busyLabel, task) {
  const form = $('#provider-form');
  const original = button.textContent;
  state.providerBusy = true; form.setAttribute('aria-busy', 'true'); button.textContent = busyLabel; showProviderError(); renderProviderControls();
  try { await task(); }
  catch (error) { showProviderError(error); toast(error.message); }
  finally { state.providerBusy = false; form.removeAttribute('aria-busy'); button.textContent = original; renderProviders($('#provider-select').value, $('#provider-model-select').value); }
}
async function saveProviderSelection(event) {
  event.preventDefault();
  const providerValue = $('#provider-select').value; const modelValue = $('#provider-model-select').value;
  if (!providerValue || !modelValue) return;
  await withProviderBusy($('#provider-save-button'), 'Saving…', async () => {
    await api('/v1/provider-selection', {method:'PUT', body:JSON.stringify({providerId:providerValue, modelId:modelValue})});
    await loadProviders(providerValue, modelValue);
    await refreshReadiness();
    toast('Provider and model selected for future runs');
  });
}
async function probeProvider(depth) {
  const providerValue = $('#provider-select').value; const modelValue = $('#provider-model-select').value;
  if (!providerValue) return;
  const button = depth === 'canary' ? $('#provider-verify-button') : $('#provider-check-button');
  const body = {depth}; if (modelValue) body.modelId = modelValue;
  await withProviderBusy(button, depth === 'canary' ? 'Verifying…' : 'Checking…', async () => {
    await api(`/v1/providers/${encodeURIComponent(providerValue)}/probe`, {method:'POST', body:JSON.stringify(body)});
    await loadProviders(providerValue, modelValue);
    await refreshReadiness();
    toast(depth === 'canary' ? 'Provider verification completed' : 'Provider connection checked');
  });
}
function bindNavigation() {
  const navItems = $$('.nav-item');
  navItems.forEach(button => {
    button.addEventListener('click', () => activateView(button.dataset.view));
    button.addEventListener('keydown', event => {
      const visibleItems = navItems.filter(item => !item.hidden);
      const index = visibleItems.indexOf(button);
      const direction = ['ArrowDown','ArrowRight'].includes(event.key) ? 1 : ['ArrowUp','ArrowLeft'].includes(event.key) ? -1 : 0;
      if (!direction && !['Home','End'].includes(event.key)) return;
      event.preventDefault();
      const nextIndex = event.key === 'Home' ? 0 : event.key === 'End' ? visibleItems.length - 1 : (index + direction + visibleItems.length) % visibleItems.length;
      visibleItems[nextIndex]?.focus();
    });
  });
  const workspaceItems = $$('.workspace-nav-item');
  workspaceItems.forEach((button, index) => {
    button.addEventListener('click', () => activateWorkspace(button.dataset.workspace));
    button.addEventListener('keydown', event => {
      const direction = ['ArrowDown','ArrowRight'].includes(event.key) ? 1 : ['ArrowUp','ArrowLeft'].includes(event.key) ? -1 : 0;
      if (!direction && !['Home','End'].includes(event.key)) return;
      event.preventDefault();
      const nextIndex = event.key === 'Home' ? 0 : event.key === 'End' ? workspaceItems.length - 1 : (index + direction + workspaceItems.length) % workspaceItems.length;
      workspaceItems[nextIndex].focus();
    });
  });
  $$('[data-open-view]').forEach(button => button.addEventListener('click', () => {
    const view = button.dataset.openView;
    activateView(view);
    if (button.id === 'write-next-action' && view === 'studio' && !state.manuscriptVersion) {
      scrollToElement($('#ingest-form'), 'center'); focusSoon($('#ingest-form textarea'));
    }
  }));
  window.addEventListener('hashchange', () => { const view = hashView(); if (view && view !== currentView) activateView(view, {writeHash:false}); });
  document.addEventListener('input', event => { if (event.target.matches('[data-draft-source]')) setDraftDirty(true); });
  $('#draft-guard-dialog').addEventListener('close', () => {
    const choice = $('#draft-guard-dialog').returnValue;
    const action = pendingGuardAction; pendingGuardAction = null;
    if (choice === 'save') saveLocalSourceDraft();
    if (choice === 'discard') clearSourceDraftFields();
    if (choice !== 'stay' && action) action();
  });
  $('#card-inspector-close').addEventListener('click', () => $('#card-inspector-dialog').close());
  $('#story-inspector-close').addEventListener('click', () => $('#story-inspector-dialog').close());
  $('#opportunity-inspector-close').addEventListener('click', () => $('#opportunity-inspector-dialog').close());
  $('#guided-change-close').addEventListener('click', () => $('#guided-change-dialog').close());
  $('#card-inspector-dialog').addEventListener('close', () => focusSoon(cardSelectionTrigger));
  $('#story-inspector-dialog').addEventListener('close', () => focusSoon(storySelectionTrigger));
  $('#opportunity-inspector-dialog').addEventListener('close', () => focusSoon(opportunitySelectionTrigger));
  $('#guided-change-dialog').addEventListener('close', () => focusSoon(guidedChangeTrigger));
  $('#guided-change-form').addEventListener('submit', runGuidedChange);
  $('#guided-change-form').addEventListener('input', renderGuidedPreflight);
  $('#guided-change-form').addEventListener('change', renderGuidedPreflight);
  $('#guided-change-open-settings').addEventListener('click', () => {
    $('#guided-change-dialog').close();
    activateView('mode-studio');
    scrollToElement($('#mode-studio-preflight'), 'start');
    focusSoon($('#view-mode-studio-title'));
  });
  activateView(hashView() || localStorage.getItem(navigationStorageKey()) || 'studio', {focus:false,writeHash:false});
  $('#refresh-button').addEventListener('click', refreshAll);
  $('#opportunity-recover').addEventListener('click', recoverOpportunities);
  $$('#story-tabs button').forEach(button => button.addEventListener('click', async () => {
    $$('#story-tabs button').forEach(item => { const selected = item === button; item.classList.toggle('active', selected); item.setAttribute('aria-pressed', String(selected)); }); state.storyType = button.dataset.type; await loadStory();
  }));
  $('#card-search').addEventListener('input', renderCards);
  $('#card-lab-card-select').addEventListener('change', event => showCard(event.currentTarget.value, {focusLab:true}));
  $('#learning-track-filter').addEventListener('change', () => learningPathSelectionChanged('track'));
  $('#learning-family-filter').addEventListener('change', () => learningPathSelectionChanged('family'));
  $('#learning-facet-filter').addEventListener('change', () => learningPathSelectionChanged('facet'));
  $('#learning-path-reset').addEventListener('click', resetLearningPaths);
  $('#tag-category-filter').addEventListener('change', () => changeTagFacet('category'));
  $('#tag-family-filter').addEventListener('change', () => changeTagFacet('family'));
  $('#tag-filter').addEventListener('change', () => changeTagFacet('tag'));
  $('#tag-registry-clear').addEventListener('click', clearTagFacets);
  $('#tag-registry-resolve').addEventListener('click', resolveTagRegistryQuery);
  $('#tag-registry-search').addEventListener('click', searchTagRegistry);
  $('#tag-registry-replay').addEventListener('click', replayTagRegistry);
  $('#tag-registry-query').addEventListener('keydown', event => { if(event.key === 'Enter'){event.preventDefault();resolveTagRegistryQuery();} });
  $('#council-mode').addEventListener('change', renderModeReadiness);
  $('#council-execution').addEventListener('change', renderModeReadiness);
  $('#provider-select').addEventListener('change', () => { showProviderError(); renderProviderModels(); renderProviderStages(selectedProvider()); renderProviderControls(); });
  $('#provider-model-select').addEventListener('change', renderProviderControls);
  $('#provider-check-button').addEventListener('click', () => probeProvider('compatibility'));
  $('#provider-verify-button').addEventListener('click', () => probeProvider('canary'));
  $('#card-quality-refresh').addEventListener('click', () => loadCardQuality(true));
  $('#storyboard-type-filter').addEventListener('change', loadStoryboards);
  $('#storyboard-artifact-type').addEventListener('change', populateStoryboardParents);
  $('#storyboard-recover').addEventListener('click', recoverStoryboards);
  $$('input[name="storyboardWorkbenchOperation"]').forEach(input => input.addEventListener('change', event => {
    state.storyboardWorkbenchOperation = event.currentTarget.value;
    renderStoryboardWorkbenchEditor();
  }));
  $('#storyboard-workbench-form').addEventListener('submit', stageStoryboardWorkbenchProposal);
  $('#storyboard-workbench-undo').addEventListener('click', undoStoryboardWorkbenchStage);
  $('#storyboard-workbench-cancel').addEventListener('click', cancelStoryboardWorkbenchStages);
  $('#storyboard-workbench-commit').addEventListener('click', commitStoryboardWorkbenchProposal);
  $('#storyboard-workbench-recover').addEventListener('click', recoverStoryboardWorkbench);
  $('#storyboard-workbench-panel').addEventListener('keydown', handleStoryboardWorkbenchKeyboard);
  $('#reverse-outline-scale').addEventListener('change', renderReverseOutlineGroupOptions);
  $('#reverse-outline-group').addEventListener('change', event => selectReverseOutlineGroup(event.currentTarget.value));
  $('#reverse-outline-refresh').addEventListener('click', () => loadReverseOutline(true));
  $('#reverse-outline-local-undo').addEventListener('click', undoReverseOutlineMove);
  $('#reverse-outline-local-cancel').addEventListener('click', cancelReverseOutlineDraft);
  $('#reverse-outline-create-plan').addEventListener('click', createReverseOutlinePlan);
  $('#reverse-outline-rationale').addEventListener('input', renderReverseOutlineDraftState);
  $('#semantic-kind-filter').addEventListener('change', loadSemanticQueue);
  $('#semantic-unit-type').addEventListener('change', loadSemanticPlan);
  $('#semantic-unit-select').addEventListener('change', renderSemanticReadiness);
  $('#semantic-run-button').addEventListener('click', runSemanticDistillation);
  $('#semantic-refresh-button').addEventListener('click', loadSemanticDistillation);
  $('#semantic-recover-button').addEventListener('click', recoverSemanticDistillation);
  $('#semantic-review-class-filter').addEventListener('change', () => { $('#semantic-review-type-filter').value = ''; loadSemanticReviewWorkbench(); });
  $('#semantic-review-type-filter').addEventListener('change', loadSemanticReviewWorkbench);
  $('#semantic-review-status-filter').addEventListener('change', loadSemanticReviewWorkbench);
  $('#semantic-review-current-only').addEventListener('change', loadSemanticReviewWorkbench);
  $('#semantic-review-workbench-refresh').addEventListener('click', () => loadSemanticReviewWorkbench({preserveFocus:true}));
  $('#semantic-review-workbench-recover').addEventListener('click', recoverSemanticReviewWorkbench);
  $('#semantic-review-operation').addEventListener('change', syncSemanticReviewDecisionForm);
  $('#semantic-review-decision-form').addEventListener('submit', appendSemanticReviewDecision);
  $('#incremental-unit-type').addEventListener('change', invalidateIncrementalDistillationPlan);
  $('#incremental-plan-button').addEventListener('click', loadIncrementalDistillationPlan);
  $('#incremental-run-button').addEventListener('click', runIncrementalDistillation);
  $('#incremental-status-button').addEventListener('click', loadIncrementalDistillationRunStatus);
  $('#incremental-replay-button').addEventListener('click', replayIncrementalDistillationRun);
  $('#incremental-recover-button').addEventListener('click', recoverIncrementalDistillationRuns);
  $('#semantic-quality-refresh').addEventListener('click', () => loadSemanticQualityReference(true));
  $('#semantic-quality-replay').addEventListener('click', replaySemanticQualityReference);
  $('#causality-graph-select').addEventListener('change', event => loadCausalityGraph(event.currentTarget.value));
  $('#causality-refresh').addEventListener('click', () => loadCausalityGraphs(true));
  $('#causality-replay').addEventListener('click', replayCausalityGraph);
  $('#avatar-executor-verify').addEventListener('click', verifyAvatarExecutor);
  ['#card-answer-view','#card-answer-filter','#card-answer-bundle','#card-answer-deck','#card-answer-subdeck','#card-answer-tag'].forEach(selector => $(selector).addEventListener('change', loadCardAnswerCoverage));
  $('#card-answer-clear').addEventListener('click', clearCardAnswerCoverageFilters);
  $('#card-answer-unit').addEventListener('change', renderCardAnswerReadiness);
  $('#card-answer-run').addEventListener('click', runCardAnswerCoverage);
  $('#storyboard-generation-source').addEventListener('change', renderStoryboardGenerationChoices);
  $('#storyboard-generation-refresh').addEventListener('click', loadStoryboardGenerationInputs);
  $('#revision-pass-start').addEventListener('click', startRevisionPass);
  $('#revision-pass-recover').addEventListener('click', recoverRevisionPass);
  $('#revision-pass-target-pass').addEventListener('change', event => loadRevisionPassTargets(event.currentTarget.value));
  $('#revision-pass-experiment').addEventListener('change', event => { $('#revision-experiment-fields').hidden = !event.currentTarget.checked; });
  $('#revision-pass-previous').addEventListener('click', () => moveRevisionPass(-1));
  $('#revision-pass-next').addEventListener('click', () => moveRevisionPass(1));
  $('#revision-pass-rebase').addEventListener('click', () => moveRevisionPass(0, true));
  $('#revision-control-recover').addEventListener('click', recoverRevisionControl);
  $('#patch-preview-refresh').addEventListener('click', () => loadPatchPreviews(true));
  $('#partial-merge-refresh').addEventListener('click', () => loadPartialMerges(true));
  $('#partial-merge-recover').addEventListener('click', recoverPartialMerges);
  $('#writer-generation-refresh').addEventListener('click', () => loadWriterGenerations(true));
  $('#writer-generation-recover').addEventListener('click', recoverWriterGenerations);
  $('#writer-generation-plan').addEventListener('change', writerGenerationSourceChanged);
  $('#writer-generation-preview').addEventListener('change', writerGenerationSourceChanged);
  $('#continuity-sentinel-refresh').addEventListener('click', () => loadContinuitySentinels(true));
  $('#continuity-sentinel-recover').addEventListener('click', recoverContinuitySentinels);
  $('#continuity-sentinel-variant').addEventListener('change', continuitySentinelVariantChanged);
  $('#continuity-sentinel-load').addEventListener('click', loadContinuitySentinelTemplate);
  $('#blind-refresh').addEventListener('click', () => loadBlindEvaluation(true));
  $('#blind-profile-select').addEventListener('change', populateBlindProfileForm);
  $('#blind-participant-type').addEventListener('change', renderBlindParticipantFields);
  $('#blind-seal-confirm').addEventListener('change', renderBlindSession);
  $('#blind-seal').addEventListener('click', sealBlindEvaluation);
  $('#blind-replay').addEventListener('click', replayBlindEvaluation);
}
function bindForms() {
  $('#provider-form').addEventListener('submit', saveProviderSelection);
  $('#project-form').addEventListener('submit', event => {
    event.preventDefault();
    guardUnsavedDraft(() => createProjectFromForm(event.currentTarget));
  });
  $('#seed-cards-button').addEventListener('click', async () => { try { const result = await api('/v1/cards/import',{method:'POST',body:JSON.stringify({catalogId:'hapa-wisdom-card-catalog'})}); toast(`${result.imported} cards added · ${result.unchanged} already current`); await refreshAll(); } catch(error){toast(error.message);} });
  $('#ingest-form').addEventListener('submit', async event => { event.preventDefault(); if(!state.projectId) return toast('Choose a project first'); const form=new FormData(event.currentTarget); const content=form.get('content'); if(!content.trim()) return toast('Paste writing to import'); try { const result=await api(`/v1/projects/${state.projectId}/ingest`,{method:'POST',body:JSON.stringify({content,sourceName:form.get('sourceName')})}); localStorage.removeItem(draftStorageKey()); clearSourceDraftFields(); toast(`${formatNumber(result.wordCount)} words imported into ${result.chunkCount} stable units`); await refreshAll(); } catch(error){toast(`Storage write failed; source draft retained. ${error.message}`,{assertive:true});} });
  $('#distill-button').addEventListener('click', async () => { if(!state.projectId) return toast('Choose a project first'); try { toast('Extracting source-labeled heuristic candidates…'); const result=await api(`/v1/projects/${state.projectId}/distill`,{method:'POST',body:'{}'}); toast(`${result.created.wisdomAnswers || 0} Card candidate records · ${result.created.characters || 0} character candidates · review required`); await refreshAll(); } catch(error){toast(error.message);} });
  $('#route-preview-button').addEventListener('click', previewCardRoute);
  $('#council-form').addEventListener('submit', runCouncil);
  $('#storyboard-form').addEventListener('submit', createStoryArtifact);
  $('#storyboard-generator-form').addEventListener('submit', generateCardGuidedStoryboard);
  $('#revision-pass-proposal-form').addEventListener('submit', evaluateRevisionPass);
  $('#writer-generation-source-form').addEventListener('submit', loadWriterGenerationTemplate);
  $('#blind-profile-form').addEventListener('submit', saveBlindReaderProfile);
  $('#blind-session-form').addEventListener('submit', createBlindEvaluation);
  $('#blind-result-form').addEventListener('submit', submitBlindEvaluationResult);
}
async function createProjectFromForm(formNode) {
  const submit = $('button[type="submit"]', formNode);
  if (submit.disabled) return;
  const form = new FormData(formNode);
  const label = submit.textContent;
  submit.disabled = true;
  submit.textContent = 'Creating…';
  try {
    const project = await api('/v1/projects',{method:'POST',body:JSON.stringify({name:form.get('name'),kind:form.get('kind')})});
    clearSourceDraftFields();
    state.projectId = project.id;
    formNode.reset();
    toast('Studio created and selected');
    await refreshAll();
  } catch(error) {
    toast(error.message);
  } finally {
    submit.disabled = false;
    submit.textContent = label;
  }
}
function renderStudio(health) {
  const counts=health.counts; const objects=state.workspace?.objectCounts || {};
  $('#studio-metrics').innerHTML = [
    [counts.cards,'Wisdom Cards'],[state.projects.length,'Writing Projects'],[Object.values(objects).reduce((a,b)=>a+b,0),'Story Objects'],[counts.card_experiences,'Experience Events']
  ].map(([value,label])=>`<div class="metric" role="listitem"><b>${formatNumber(value)}</b><span>${esc(label)}</span></div>`).join('');
}
function updateActiveProject(){ const project=currentProject(); $('#active-project-name').textContent=project?.name || 'No project selected'; $('#active-project-kind').textContent=project ? `${project.kind} · ${project.version_count} manuscript version${project.version_count===1?'':'s'}` : 'Create or choose a writing project'; renderContextBar(); }
function renderProjectList(){
  $('#project-list').innerHTML = state.projects.length ? state.projects.map(project=>`<button class="project-row ${project.id===state.projectId?'selected':''}" type="button" data-project="${esc(project.id)}" ${project.id===state.projectId?'aria-current="true"':''}><b>${esc(project.name)}</b><small>${esc(project.kind)}</small><span>${project.object_count} objects</span></button>`).join('') : '<div class="empty-state">No writing worlds yet.</div>';
  $$('.project-row').forEach(row=>row.addEventListener('click',()=>{
    if (row.dataset.project === state.projectId) { focusSoon(row); return; }
    guardUnsavedDraft(async()=>{
    clearSourceDraftFields(); state.projectId=row.dataset.project; localStorage.setItem('hapa-wisdom-project',state.projectId);
    const savedView=localStorage.getItem(navigationStorageKey()); if(savedView)activateView(savedView,{focus:false});
    await refreshAll(); restoreLocalSourceDraft(); focusSoon($$('.project-row').find(item=>item.dataset.project===state.projectId));
    });
  }));
}
function sortedTagRegistryItems(items, label = 'label') { return [...(items || [])].sort((left, right) => String(left[label] || '').localeCompare(String(right[label] || ''))); }
function tagRegistryEntry(collection, id, key) { return (state.tagRegistry?.[collection] || []).find(item => item[key] === id); }
function setTagFacetOptions(select, placeholder, items, key, label) {
  const prior = select.value;
  select.innerHTML = `<option value="">${esc(placeholder)}</option>` + items.map(item => `<option value="${esc(item[key])}">${esc(item[label])} · ${formatNumber(item.cardCount)} cards</option>`).join('');
  if (items.some(item => item[key] === prior)) select.value = prior;
}
function renderTagFacetOptions() {
  const registry = state.tagRegistry || {};
  const categorySelect = $('#tag-category-filter'); const familySelect = $('#tag-family-filter'); const tagSelect = $('#tag-filter');
  const categories = sortedTagRegistryItems(registry.categories);
  setTagFacetOptions(categorySelect, 'All category facets', categories, 'categoryId', 'label');
  const categoryId = categorySelect.value;
  const families = sortedTagRegistryItems((registry.families || []).filter(item => !categoryId || (item.categoryIds || []).includes(categoryId)));
  setTagFacetOptions(familySelect, 'All family facets', families, 'familyId', 'label');
  const familyId = familySelect.value;
  const tags = sortedTagRegistryItems((registry.tags || []).filter(item => (!categoryId || (item.categoryIds || []).includes(categoryId)) && (!familyId || (item.familyIds || []).includes(familyId))), 'canonicalLabel');
  setTagFacetOptions(tagSelect, 'All canonical tags', tags, 'tagId', 'canonicalLabel');
}
function renderTagRegistry() {
  const registry = state.tagRegistry || {}; const audit = registry.countAudit || {}; const status = $('#tag-registry-status');
  if (registry.error) {
    status.className = 'status-dot amber'; status.textContent = 'Registry unavailable';
    $('#tag-registry-audit').innerHTML = `<div class="tag-audit-warning">${esc(registry.error.message || 'The tag Registry could not be verified.')}</div>`;
    renderTagFacetOptions(); return;
  }
  status.className = `status-dot ${registry.integrity === 'verified' ? '' : 'amber'}`;
  status.textContent = registry.integrity === 'verified' ? `Verified v${esc(registry.registryVersion)}` : 'Ambiguities reported';
  $('#tag-registry-audit').innerHTML = `<div><b>${formatNumber(audit.sourceUniqueLabelCount)}</b><span>Exact source labels</span><small>${formatNumber(audit.sourceSingletonLabelCount)} source singletons</small></div><div><b>${formatNumber(audit.canonicalTagCount)}</b><span>Canonical tag IDs</span><small>${formatNumber(audit.canonicalSingletonTagCount)} canonical singletons</small></div><div><b>${formatNumber(audit.categoryCount)}</b><span>Deck categories</span><small>Exact source projection</small></div><div><b>${formatNumber(audit.familyProjectionCount)}</b><span>Subdeck families</span><small>Not a claimed taxonomy</small></div><div><b>${formatNumber(audit.aliasRecordCount)}</b><span>Audited aliases</span><small>${formatNumber(audit.curatorLongFormAliasCount)} curator long forms</small></div>`;
  renderTagFacetOptions();
}
function learningTaxonomyReady() {
  const taxonomy = state.subdeckTaxonomy;
  const audit = taxonomy?.countAudit || {};
  return Boolean(
    taxonomy && !taxonomy.error && taxonomy.integrity === 'verified'
    && /^[a-f0-9]{64}$/.test(String(taxonomy.taxonomySha256 || ''))
    && Array.isArray(taxonomy.tracks) && taxonomy.tracks.length === Number(audit.trackCount)
    && Array.isArray(taxonomy.families) && taxonomy.families.length === Number(audit.familyCount)
    && Array.isArray(taxonomy.secondaryFacets) && taxonomy.secondaryFacets.length === Number(audit.secondaryFacetCount)
    && Array.isArray(taxonomy.cardMappings) && taxonomy.cardMappings.length === Number(audit.cardCount)
    && taxonomy.truthBoundary && typeof taxonomy.truthBoundary === 'object'
  );
}
function learningTaxonomyError() {
  return state.subdeckTaxonomy?.error?.message || 'The server did not return a verified curated learning taxonomy.';
}
function learningTaxonomyEntry(collection, id, key) {
  return (state.subdeckTaxonomy?.[collection] || []).find(item => item[key] === id);
}
function orderedLearningItems(items) {
  return [...(items || [])].sort((left, right) => Number(left.order || 0) - Number(right.order || 0));
}
function setLearningPathOptions(select, placeholder, items, key) {
  const prior = select.value;
  select.innerHTML = `<option value="">${esc(placeholder)}</option>` + orderedLearningItems(items).map(item => `<option value="${esc(item[key])}">${formatNumber(item.order)} · ${esc(item.name)} · ${formatNumber(item.cardCount)} Cards</option>`).join('');
  select.value = items.some(item => item[key] === prior) ? prior : '';
}
function learningCollectionsForSelection() {
  const trackValue = $('#learning-track-filter').value;
  const familyValue = $('#learning-family-filter').value;
  const facetValue = $('#learning-facet-filter').value;
  return {
    trackValue,
    familyValue,
    facetValue,
    track: trackValue ? learningTaxonomyEntry('tracks', trackValue, 'trackId') : null,
    family: familyValue ? learningTaxonomyEntry('families', familyValue, 'familyId') : null,
    facet: facetValue ? learningTaxonomyEntry('secondaryFacets', facetValue, 'facetId') : null,
  };
}
function renderLearningPathOptions() {
  const trackSelect = $('#learning-track-filter'); const familySelect = $('#learning-family-filter'); const facetSelect = $('#learning-facet-filter'); const reset = $('#learning-path-reset');
  if (!learningTaxonomyReady()) {
    trackSelect.innerHTML = '<option value="">Learning Tracks unavailable</option>'; familySelect.innerHTML = '<option value="">Learning Families unavailable</option>'; facetSelect.innerHTML = '<option value="">Secondary Facets unavailable</option>';
    trackSelect.disabled = true; familySelect.disabled = true; facetSelect.disabled = true; reset.disabled = true;
    return;
  }
  const taxonomy = state.subdeckTaxonomy;
  trackSelect.disabled = false; reset.disabled = false;
  setLearningPathOptions(trackSelect, 'All learning Tracks', taxonomy.tracks || [], 'trackId');
  const track = learningTaxonomyEntry('tracks', trackSelect.value, 'trackId');
  const families = track ? (taxonomy.families || []).filter(item => item.trackId === track.trackId) : [];
  setLearningPathOptions(familySelect, track ? 'All Families in this Track' : 'Choose a Track first', families, 'familyId');
  familySelect.disabled = !track;
  const family = learningTaxonomyEntry('families', familySelect.value, 'familyId');
  const baseCardIds = new Set((family || track)?.cardIds || []);
  const facets = (taxonomy.secondaryFacets || []).filter(item => !baseCardIds.size || (item.cardIds || []).some(cardId => baseCardIds.has(cardId)));
  setLearningPathOptions(facetSelect, 'All secondary Facets', facets, 'facetId');
  facetSelect.disabled = false;
}
function learningSelectionCardIds(selection = learningCollectionsForSelection()) {
  const selected = [selection.track, selection.family, selection.facet].filter(Boolean);
  if (!selected.length) return new Set((state.subdeckTaxonomy?.cardMappings || []).map(item => item.cardId));
  return new Set((state.subdeckTaxonomy?.cardMappings || []).map(item => item.cardId).filter(cardId => selected.every(item => (item.cardIds || []).includes(cardId))));
}
function learningQuestionHtml(item) {
  return item?.learningQuestion ? `<p class="learning-question"><span>Learning question</span>${esc(item.learningQuestion)}</p>` : '';
}
function wireLearningPathDetails() {
  $$('[data-learning-track]', $('#learning-path-detail')).forEach(button => button.addEventListener('click', () => {
    $('#learning-track-filter').value = button.dataset.learningTrack;
    learningPathSelectionChanged('track');
    focusSoon($('#learning-family-filter'));
  }));
  $$('[data-learning-family]', $('#learning-path-detail')).forEach(button => button.addEventListener('click', () => {
    const family = learningTaxonomyEntry('families', button.dataset.learningFamily, 'familyId');
    if (!family) return;
    $('#learning-track-filter').value = family.trackId;
    renderLearningPathOptions();
    $('#learning-family-filter').value = family.familyId;
    learningPathSelectionChanged('family');
    focusSoon($('#learning-family-filter'));
  }));
}
function renderLearningPathDetail() {
  const detail = $('#learning-path-detail');
  if (!learningTaxonomyReady()) {
    detail.innerHTML = `<div class="learning-path-error" role="alert"><strong>Curated learning paths are unavailable.</strong><p>${esc(learningTaxonomyError())}</p><p>No Track, Family, Facet, or Card mapping was guessed from source text.</p></div>`;
    return;
  }
  const taxonomy = state.subdeckTaxonomy; const selection = learningCollectionsForSelection(); const matchingCount = learningSelectionCardIds(selection).size;
  if (!selection.track && !selection.facet) {
    detail.innerHTML = `<div class="learning-path-selection-summary"><strong>${formatNumber(matchingCount)} Cards</strong><span>Choose a Track to follow the curriculum, or add an optional cross-cutting Facet.</span></div><div class="learning-track-overview">${orderedLearningItems(taxonomy.tracks).map(track => `<button type="button" class="learning-track-card" data-learning-track="${esc(track.trackId)}"><span>Track ${formatNumber(track.order)} · ${formatNumber(track.cardCount)} Cards</span><strong>${esc(track.name)}</strong><p>${esc(track.description)}</p>${learningQuestionHtml(track)}</button>`).join('')}</div>`;
    wireLearningPathDetails(); return;
  }
  const trackHtml = selection.track ? `<section class="learning-path-focus"><span>Track ${formatNumber(selection.track.order)} · ${formatNumber(selection.track.cardCount)} Cards</span><h4>${esc(selection.track.name)}</h4><p>${esc(selection.track.description)}</p>${learningQuestionHtml(selection.track)}</section>` : '';
  const familyHtml = selection.family ? `<section class="learning-path-focus is-family"><span>Primary learning Family · ${formatNumber(selection.family.cardCount)} Cards · ${formatNumber(selection.family.exactSubdeckCount)} exact Subdecks</span><h4>${esc(selection.family.name)}</h4><p>${esc(selection.family.description)}</p>${learningQuestionHtml(selection.family)}</section>` : '';
  const facetHtml = selection.facet ? `<section class="learning-path-focus is-facet"><span>Optional secondary Facet · ${formatNumber(selection.facet.cardCount)} Cards</span><h4>${esc(selection.facet.name)}</h4><p>${esc(selection.facet.description)}</p><small>Cross-navigation only; this Facet is not a source label or a primary assignment.</small></section>` : '';
  const familyChoices = selection.track && !selection.family ? `<div class="learning-family-list"><h4>Continue into a Family</h4>${orderedLearningItems((taxonomy.families || []).filter(item => item.trackId === selection.track.trackId)).map(family => `<button type="button" data-learning-family="${esc(family.familyId)}"><span>${formatNumber(family.cardCount)} Cards · ${formatNumber(family.exactSubdeckCount)} exact Subdecks</span><strong>${esc(family.name)}</strong><p>${esc(family.description)}</p>${learningQuestionHtml(family)}</button>`).join('')}</div>` : '';
  detail.innerHTML = `<div class="learning-path-selection-summary"><strong>${formatNumber(matchingCount)} matching Card${matchingCount === 1 ? '' : 's'}</strong><span>Deterministic intersection of the selected taxonomy card IDs.</span></div>${trackHtml}${familyHtml}${facetHtml}${familyChoices}`;
  wireLearningPathDetails();
}
function renderLearningPaths() {
  const taxonomy = state.subdeckTaxonomy || {}; const status = $('#learning-paths-status');
  renderLearningPathOptions();
  if (!learningTaxonomyReady()) {
    status.className = 'status-dot amber'; status.textContent = 'Learning paths unavailable';
    $('#learning-path-audit').innerHTML = `<div class="learning-path-error" role="alert"><strong>Verified taxonomy unavailable</strong><p>${esc(learningTaxonomyError())} Source Cards and the Tag Registry remain available; the Studio will not infer a replacement.</p></div>`;
    $('#learning-path-truth').innerHTML = '<strong>No inferred fallback.</strong><p>Exact source Deck, Subdeck, and tag text may still be browsed. Curated Track, Family, Facet, and Card mapping claims stay unavailable until the authenticated taxonomy loads.</p>';
    renderLearningPathDetail(); return;
  }
  const audit = taxonomy.countAudit || {}; const boundary = taxonomy.truthBoundary || {};
  status.className = 'status-dot'; status.textContent = `Verified curated map · v${taxonomy.taxonomyVersion}`;
  $('#learning-path-audit').innerHTML = `<div><b>${formatNumber(audit.trackCount)}</b><span>Learning Tracks</span><small>Ordered curriculum</small></div><div><b>${formatNumber(audit.familyCount)}</b><span>Primary Families</span><small>One per exact Subdeck</small></div><div><b>${formatNumber(audit.secondaryFacetCount)}</b><span>Secondary Facets</span><small>Optional cross-navigation</small></div><div><b>${formatNumber(audit.cardCount)}</b><span>Mapped Cards</span><small>${formatNumber(audit.exactSubdeckCount)} exact Subdecks preserved</small></div>`;
  $('#learning-path-truth').innerHTML = `<strong>Curated navigation, not source facts.</strong><p>${esc(boundary.sourceClaim)}</p><p>${esc(boundary.curatedNavigation)}</p><p>${esc(boundary.semanticRewrite)}</p><small>${esc(boundary.consumerBoundary)}</small>`;
  renderLearningPathDetail();
}
function learningPathSelectionChanged() {
  renderLearningPathOptions(); renderLearningPathDetail(); renderCards();
}
function resetLearningPaths() {
  $('#learning-track-filter').value = ''; $('#learning-family-filter').value = ''; $('#learning-facet-filter').value = '';
  renderLearningPathOptions(); renderLearningPathDetail(); renderCards();
  toast('Curated learning-path filters reset · source facets unchanged');
}
function learningPathForCard(cardId, suppliedMapping = null) {
  if (!learningTaxonomyReady()) return {available:false, error:learningTaxonomyError()};
  if (suppliedMapping?.error) return {available:false, error:suppliedMapping.error.message || 'The Card learning mapping is unavailable.'};
  const taxonomy = state.subdeckTaxonomy;
  const mapping = suppliedMapping || (taxonomy.cardMappings || []).find(item => item.cardId === cardId);
  if (!mapping || mapping.cardId !== cardId) return {available:false, error:'No exact curated Card mapping was returned.'};
  const family = learningTaxonomyEntry('families', mapping.primaryFamilyId, 'familyId');
  const track = family ? learningTaxonomyEntry('tracks', family.trackId, 'trackId') : null;
  const facetIds = Array.isArray(mapping.secondaryFacetIds) ? mapping.secondaryFacetIds : null;
  const facets = facetIds ? facetIds.map(id => learningTaxonomyEntry('secondaryFacets', id, 'facetId')) : [];
  const membershipValid = Boolean(
    family && track && facetIds && facets.every(Boolean)
    && (family.cardIds || []).includes(cardId) && (track.cardIds || []).includes(cardId)
    && facets.every(facet => (facet.cardIds || []).includes(cardId))
  );
  if (!membershipValid) return {available:false, error:'The Card mapping did not match the verified Track, Family, and Facet memberships.'};
  return {available:true, mapping, track, family, facets};
}
function cardMatchesLearningPaths(card) {
  if (!learningTaxonomyReady()) return true;
  const selection = learningCollectionsForSelection();
  const requested = [[selection.trackValue, selection.track], [selection.familyValue, selection.family], [selection.facetValue, selection.facet]];
  if (requested.some(([value, item]) => value && !item)) return false;
  const selected = requested.map(([, item]) => item).filter(Boolean);
  if (!selected.length) return true;
  const path = learningPathForCard(card.cardId);
  return path.available && selected.every(item => (item.cardIds || []).includes(card.cardId));
}
function learningPathSearchText(cardId) {
  const path = learningPathForCard(cardId);
  if (!path.available) return '';
  return [path.track.name, path.family.name, ...path.facets.map(item => item.name)].join(' ');
}
function changeTagFacet(kind) {
  renderTagFacetOptions(); renderCards();
  const selection = {category:$('#tag-category-filter').value, family:$('#tag-family-filter').value, tag:$('#tag-filter').value}[kind];
  if (selection) inspectTagRegistryResource({category:'categories', family:'families', tag:'tags'}[kind], selection);
}
function clearTagFacets() {
  $('#tag-category-filter').value = ''; $('#tag-family-filter').value = ''; $('#tag-filter').value = '';
  renderTagFacetOptions(); renderCards();
  $('#tag-registry-result').innerHTML = '<div class="empty-state">Canonical facets cleared. Original catalog labels remain visible on every Card.</div>';
}
function tagRegistryResourceHtml(resource, item) {
  if (resource === 'tags') {
    const forms = (item.sourceForms || []).map(form => `<li><strong>${esc(form.sourceText)}</strong><span>${esc(form.relationship)} · ${formatNumber(form.mentionCount)} mention${form.mentionCount === 1 ? '' : 's'}</span>${(form.locators || []).slice(0,3).map(locator => `<button class="tag-inline-link" type="button" data-tag-resource="locators" data-tag-id="${esc(locator.locatorId)}">${esc(locator.cardId)} · source locator</button>`).join('')}</li>`).join('');
    return `<span class="truth-label">CANONICAL TAG · ${esc(item.tagId)}</span><h4>${esc(item.canonicalLabel)}</h4><p>${formatNumber(item.cardCount)} Cards · ${formatNumber(item.mentionCount)} exact source mentions · ${esc(item.truthStatus)}</p><ul class="tag-source-forms">${forms}</ul><p class="mono">${esc(item.publicUri)} · ${esc(item.entrySha256)}</p>`;
  }
  if (resource === 'categories') return `<span class="truth-label">CATEGORY · ${esc(item.categoryId)}</span><h4>${esc(item.label)}</h4><p>${formatNumber(item.cardCount)} Cards · ${formatNumber(item.tagCount)} canonical tags · ${formatNumber((item.familyIds || []).length)} exact Subdeck projections</p><p>${esc(item.truthStatus)}</p>`;
  if (resource === 'families') return `<span class="truth-label">FAMILY · ${esc(item.familyId)}</span><h4>${esc(item.label)}</h4><p>${formatNumber(item.cardCount)} Cards · ${formatNumber(item.tagCount)} canonical tags · ${formatNumber((item.categoryIds || []).length)} category context${(item.categoryIds || []).length === 1 ? '' : 's'}</p><p>${esc(item.truthStatus)}</p>`;
  if (resource === 'aliases') return `<span class="truth-label">ALIAS · ${esc(item.aliasId)}</span><h4>${esc(item.aliasText)}</h4><p>${esc(item.relationship)} · ${esc(item.truthStatus)}</p><button class="tag-inline-link" type="button" data-tag-resource="tags" data-tag-id="${esc(item.targetTagId)}">Open canonical ${esc(item.targetTagId)}</button><p>${esc(item.curatorBasis)}</p>`;
  if (resource === 'locators') return `<span class="truth-label">EXACT GROUP TAGS LOCATOR</span><h4>${esc(item.sourceTagText)}</h4><p>${esc(item.cardId)} · CSV row ${formatNumber(item.catalogRowNumber)} · source ordinal ${formatNumber(item.sourceTagOrdinal)} · ${esc(item.truthStatus)}</p><p class="mono">${esc(item.locatorId)}<br>${esc(item.citationUri)}<br>${esc(item.sourceTagSha256)}</p>`;
  if (resource === 'cards') {
    const references = (item.references || []).map(reference => `<li><strong>${esc(reference.sourceTagText)}</strong><span>→ ${esc(reference.canonicalLabel)} · ${esc(reference.tagId)}</span><button class="tag-inline-link" type="button" data-tag-resource="locators" data-tag-id="${esc(reference.locatorId)}">Inspect exact locator</button></li>`).join('');
    return `<span class="truth-label">CARD TAG PROJECTION</span><h4>${formatNumber((item.sourceTags || []).length)} original labels · ${formatNumber((item.canonicalTagIds || []).length)} canonical IDs</h4><p>${esc(item.truthBoundary)}</p><ul class="tag-source-forms">${references}</ul><p class="mono">${esc(item.projectionSha256)}</p>`;
  }
  return '<div class="empty-state">No Registry resource was returned.</div>';
}
function wireTagRegistryResult() {
  $$('#tag-registry-result [data-tag-resource]').forEach(button => button.addEventListener('click', () => inspectTagRegistryResource(button.dataset.tagResource, button.dataset.tagId, {focusResult:true})));
  $$('#tag-registry-result [data-select-tag]').forEach(button => button.addEventListener('click', async () => {
    $('#tag-category-filter').value = ''; $('#tag-family-filter').value = ''; renderTagFacetOptions(); $('#tag-filter').value = button.dataset.selectTag; renderCards(); await inspectTagRegistryResource('tags', button.dataset.selectTag, {focusResult:true});
  }));
}
async function inspectTagRegistryResource(resource, id, {focusResult = false} = {}) {
  if (!resource || !id) return;
  try {
    const item = await api(`/v1/tag-registry/${encodeURIComponent(resource)}/${encodeURIComponent(id)}`);
    $('#tag-registry-result').innerHTML = tagRegistryResourceHtml(resource, item); wireTagRegistryResult();
    if (focusResult) focusSoon($('#tag-registry-result'));
  } catch(error) { $('#tag-registry-result').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`; }
}
async function resolveTagRegistryQuery() {
  const value = $('#tag-registry-query').value.trim(); if (!value) return toast('Enter one exact source label or curated alias');
  try {
    const resolution = await api(`/v1/tag-registry/resolve?value=${encodeURIComponent(value)}`);
    if (resolution.status === 'resolved') {
      const [tag, aliases] = await Promise.all([
        api(`/v1/tag-registry/tags/${encodeURIComponent(resolution.canonicalTagId)}`),
        Promise.all((resolution.matchedAliasIds || []).map(id => api(`/v1/tag-registry/aliases/${encodeURIComponent(id)}`))),
      ]);
      $('#tag-category-filter').value = ''; $('#tag-family-filter').value = ''; renderTagFacetOptions(); $('#tag-filter').value = resolution.canonicalTagId; renderCards();
      const aliasHtml = aliases.length ? `<div class="tag-resolution-aliases">${aliases.map(alias => `<p><strong>${esc(alias.aliasText)}</strong> · ${esc(alias.relationship)} · ${esc(alias.truthStatus)}</p>`).join('')}</div>` : '';
      $('#tag-registry-result').innerHTML = `<span class="truth-label">${esc(resolution.status)} · ${esc(resolution.resolutionBasis)}</span>${tagRegistryResourceHtml('tags', tag)}${aliasHtml}`;
      wireTagRegistryResult();
      return;
    }
    const candidates = (resolution.candidateTagIds || []).map(id => `<button class="tag-search-result" type="button" data-select-tag="${esc(id)}">${esc(id)}</button>`).join('');
    $('#tag-registry-result').innerHTML = `<span class="truth-label">${esc(resolution.status)}</span><h4>No silent fuzzy match</h4><p>Normalized key: ${esc(resolution.normalizedKey || 'invalid input')}. Unknown inputs remain unknown; ambiguous inputs expose every candidate.</p>${candidates}`;
    wireTagRegistryResult();
  } catch(error) { toast(error.message); }
}
async function searchTagRegistry() {
  const parameters = new URLSearchParams(); const query = $('#tag-registry-query').value.trim();
  if (query) parameters.set('q', query);
  if ($('#tag-category-filter').value) parameters.set('categoryId', $('#tag-category-filter').value);
  if ($('#tag-family-filter').value) parameters.set('familyId', $('#tag-family-filter').value);
  parameters.set('limit', '50'); parameters.set('offset', '0');
  try {
    const result = await api(`/v1/tag-registry/search?${parameters.toString()}`);
    const rows = (result.items || []).map(item => `<button class="tag-search-result" type="button" data-select-tag="${esc(item.tagId)}"><strong>${esc(item.canonicalLabel)}</strong><span>${esc(item.tagId)} · ${formatNumber(item.cardCount)} Cards · ${formatNumber(item.mentionCount)} mentions</span></button>`).join('');
    $('#tag-registry-result').innerHTML = `<span class="truth-label">TAG SEARCH · ${formatNumber(result.total)} result${result.total === 1 ? '' : 's'}</span><h4>${query ? `Matches for “${esc(query)}”` : 'All tags in selected facets'}</h4><div class="tag-search-results">${rows || '<div class="empty-state">No canonical tag matches without fuzzy fallback.</div>'}</div>`;
    wireTagRegistryResult();
  } catch(error) { toast(error.message); }
}
async function replayTagRegistry() {
  const button = $('#tag-registry-replay'); const label = button.textContent; button.disabled = true; button.textContent = 'Checking…';
  try {
    const result = await api('/v1/tag-registry/replay');
    $('#tag-registry-result').innerHTML = `<span class="truth-label">DETERMINISTIC REPLAY</span><h4>${result.deterministic ? 'Registry matches pinned catalog and frozen projection' : 'Registry replay mismatch'}</h4><p>Entry digests ${result.entryDigestsValid ? 'valid' : 'invalid'} · alias digests ${result.aliasDigestsValid ? 'valid' : 'invalid'} · exact rebuild ${result.documentMatchesRebuild ? 'matched' : 'did not match'}.</p><p class="mono">${esc(result.rebuiltRegistrySha256)}</p>`;
    toast(result.deterministic ? 'Tag Registry replay verified · zero writes' : 'Tag Registry replay found drift');
  } catch(error) { toast(error.message); }
  finally { button.disabled = false; button.textContent = label; }
}
function renderCardTopology(){
  const bundles=state.activationBundles; const relationships=state.cardRelationships; const node=$('#card-topology-audit');
  if(!bundles||!relationships){node.textContent='Card topology audit is unavailable.';return;}
  const counts=bundles.countAudit||{}; const dag=relationships.requiresDag||{}; const cycles=relationships.cyclicComponentAudit||{};
  node.innerHTML=`<strong>Typed Card topology:</strong> ${formatNumber(relationships.relationshipCount||0)} relationships · ${formatNumber(relationships.hardGateCount||0)} hard requires · requires DAG ${dag.acyclic?'verified':'not verified'} · ${formatNumber(cycles.componentCount||0)} cyclic systems reviewed.<br><strong>Activation bundle source audit:</strong> ${formatNumber(counts.sourceClaimedBundles||0)} claimed · ${formatNumber(counts.verifiedBundles||0)} recoverable · ${formatNumber(counts.labelOnlyBundles||0)} label-only. Automatic bundle routing fails closed until memberships are curated.`;
}
function renderSelectedManuscriptUnit(unitId) {
  const unit = state.manuscriptUnits.find(item => item.unitId === unitId);
  if (!unit || !state.manuscriptVersion) return;
  state.selectedHierarchyUnitId = unitId;
  $$('.chapter-button').forEach(button => {
    const selected = button.dataset.unit === unitId;
    button.classList.toggle('active', selected);
    if (selected) button.setAttribute('aria-current', 'page'); else button.removeAttribute('aria-current');
  });
  const content = unit.content ?? sliceUnicodeOffsets(state.manuscriptVersion.content, unit.startOffset, unit.endOffset);
  const boundaryKind = unit.boundarySource?.kind || 'stored-boundary';
  $('#reader').innerHTML = `<div class="reader-title-row"><div><h3>${esc(unit.title)}</h3><span class="truth-label">${esc(unit.type)} · ${esc(boundaryKind)} · ${unit.startOffset}–${unit.endOffset} · ${esc(String(unit.contentDigest || '').slice(0,12))}</span></div><button class="primary compact" id="guided-change-open" type="button">Guide selected passage</button></div><p class="reader-selection-help">Select exact text below, then guide it with NAR-007. With no selection, the full stable unit is used.</p><pre id="manuscript-reader-content" tabindex="0">${esc(content)}</pre><p class="fine-print route-digest">Stable unit ${esc(unit.unitId)}${state.hierarchy ? ` · hierarchy ${esc(state.hierarchy.projectionDigest)}` : ' · legacy chunk fallback'}</p>`;
  $('#guided-change-open').addEventListener('click', event => openGuidedChange(event.currentTarget));
  renderContextBar();
}
function selectManuscriptUnit(unitId, {syncGraph = true} = {}) {
  if (!state.manuscriptUnits.some(item => item.unitId === unitId)) return;
  renderSelectedManuscriptUnit(unitId);
  if (syncGraph) syncCausalitySelectionFromReference('hierarchyUnitIds', unitId);
}

function readerSelectionCodeUnitOffset(root, node, offset) {
  const range = document.createRange(); range.selectNodeContents(root); range.setEnd(node, offset); return range.toString().length;
}

function guidedPassageScope() {
  const unit = state.manuscriptUnits.find(item => item.unitId === state.selectedHierarchyUnitId);
  const pre = $('#manuscript-reader-content');
  if (!unit || !pre || !state.manuscriptVersion) throw new Error('Select one stable manuscript unit first.');
  const content = pre.textContent || '';
  const selection = window.getSelection();
  let localStart = 0; let localEnd = [...content].length; let selected = content;
  if (selection && !selection.isCollapsed && pre.contains(selection.anchorNode) && pre.contains(selection.focusNode)) {
    const anchor = codeUnitToUnicodeOffset(content, readerSelectionCodeUnitOffset(pre, selection.anchorNode, selection.anchorOffset));
    const focus = codeUnitToUnicodeOffset(content, readerSelectionCodeUnitOffset(pre, selection.focusNode, selection.focusOffset));
    localStart = Math.min(anchor, focus); localEnd = Math.max(anchor, focus);
    selected = sliceUnicodeOffsets(content, localStart, localEnd);
    if (!selected.trim()) { localStart = 0; localEnd = [...content].length; selected = content; }
  }
  return {
    projectId: state.projectId,
    projectName: currentProject()?.name || 'Current project',
    manuscriptVersionId: state.manuscriptVersion.id,
    manuscriptDigest: state.manuscriptVersion.content_digest || state.manuscriptVersion.contentDigest,
    unitId: unit.unitId,
    unitType: unit.type,
    unitTitle: unit.title,
    unitDigest: unit.contentDigest,
    startOffset: Number(unit.startOffset) + localStart,
    endOffset: Number(unit.startOffset) + localEnd,
    content: selected,
    wholeUnit: localStart === 0 && localEnd === [...content].length,
  };
}

function guidedSelectedCards(form) {
  const data = new FormData(form);
  if (data.get('starterCard') !== 'NAR-007') throw new Error('Choose NAR-007 to run this causal-chain guided loop.');
  const companions = String(data.get('companionCards') || '').split(',').map(value=>value.trim()).filter(Boolean);
  const cards = [...new Set(['NAR-007', ...companions])];
  if (cards.length > 3) throw new Error('The authoritative Card capacity is three; choose at most two companions.');
  const unknown = cards.filter(cardId=>!state.cards.some(card=>card.cardId===cardId));
  if (unknown.length) throw new Error(`Unknown Card ID: ${unknown.join(', ')}`);
  return cards;
}

function renderGuidedPreflight() {
  const scope = state.guidedChange?.scope; if (!scope) return;
  const form = $('#guided-change-form'); const data = new FormData(form); const executionPath = data.get('executionPath');
  const ready = state.readiness?.operations?.cardReasoning?.available === true;
  const selection = state.providers?.selection || {}; const provider = state.providers?.providers?.find(item=>providerId(item)===selection.providerId);
  let cards;
  try { cards = guidedSelectedCards(form); } catch (error) { cards = ['NAR-007']; }
  const providerLabel = selection.providerId ? `${provider?.displayName||selection.providerId} / ${selection.modelId||'model not selected'}` : 'No provider selected';
  const allowed = executionPath === 'deterministic' || ready;
  $('#guided-preflight-detail').innerHTML = `<dl><div><dt>Exact payload</dt><dd>${formatNumber([...scope.content].length)} characters · ${formatNumber(scope.content.trim().split(/\s+/).filter(Boolean).length)} words · ${esc(scope.startOffset)}–${esc(scope.endOffset)}</dd></div><div><dt>Cards</dt><dd>${esc(cards.join(', '))} · ${formatNumber(cards.length)} of 3</dd></div><div><dt>Runtime</dt><dd>${executionPath==='verified-provider'?esc(providerLabel):'Deterministic engine · no model or Avatar'}<br>${executionPath==='verified-provider'?(ready?'Capability verified':'Card reasoning capability is not verified'):'Available without provider, Hermes, Avatar, or media owners'}</dd></div><div><dt>Change budget</dt><dd>Local · proposal plan only · accepted prose unchanged</dd></div><div><dt>Privacy</dt><dd>Only this displayed passage is sent to the selected local route. The rest of the manuscript is omitted.</dd></div><div><dt>Token / time ceilings</dt><dd>Not exposed by the current Card-run contract; no numeric ceiling is invented here.</dd></div><div><dt>Authority</dt><dd>Run may append evidence, a revision transaction, proposal plan, opportunity, and Experience. It cannot create accepted prose or canon.</dd></div></dl>`;
  $('#guided-change-start').disabled = !allowed;
  $('#guided-change-start').title = allowed ? 'Start one persisted authoritative Card run.' : 'Verify the selected local provider, or choose the deterministic evidence brief.';
  $$('[data-guided-step]').forEach(item=>item.classList.toggle('is-complete',['scope','card','preflight'].includes(item.dataset.guidedStep)));
}

async function openGuidedChange(trigger) {
  try {
    const scope = guidedPassageScope(); scope.contentDigest = await sha256Text(scope.content);
    state.guidedChange = {scope,result:null,decision:null}; guidedChangeTrigger = trigger;
    $('#guided-scope-receipt').innerHTML = `<dl><div><dt>Project</dt><dd>${esc(scope.projectName)}</dd></div><div><dt>Source version</dt><dd>${esc(scope.manuscriptVersionId)}<br>${esc(scope.manuscriptDigest)}</dd></div><div><dt>Stable unit</dt><dd>${esc(scope.unitTitle)} · ${esc(scope.unitId)}</dd></div><div><dt>Exact offsets</dt><dd>${formatNumber(scope.startOffset)}–${formatNumber(scope.endOffset)} · ${scope.wholeUnit?'whole unit':'selected passage'}</dd></div><div><dt>Passage digest</dt><dd>${esc(scope.contentDigest)}</dd></div></dl>`;
    $('#guided-scope-content').textContent = scope.content;
    const form = $('#guided-change-form'); form.reset();
    form.elements.executionPath.value = state.readiness?.operations?.cardReasoning?.available === true ? 'verified-provider' : 'deterministic';
    $('#guided-change-error').hidden = true;
    $('#guided-change-result').innerHTML = '<div class="empty-state">The exact result and its source/provenance receipt will appear here. Starting a run cannot change accepted prose.</div>';
    renderGuidedPreflight();
    const dialog = $('#guided-change-dialog'); if (!dialog.open) dialog.showModal(); focusSoon(form.elements.intent);
  } catch (error) { toast(error.message,{assertive:true}); }
}

function guidedResultMarkup(result) {
  const guided = state.guidedChange; const scope = guided.scope; const runs = result.cardRuns || []; const execution = result.execution || {};
  const selected = runs.map(run=>`<article><span>${esc(run.role||'selected')} · ${esc(run.participantType||'unattributed')}</span><strong>${esc(run.cardId)}</strong><p>${esc(run.diagnosis||run.applicabilityRationale||'No diagnosis returned.')}</p><small>${esc(run.recordDigest||'No sealed digest returned')}</small></article>`).join('');
  const decision = guided.decision;
  return `<div class="guided-result-head"><div><p class="kicker">${result.runId?'PERSISTED RUN':'HONEST NO-CARD RESULT'} · SOURCE UNCHANGED</p><h3>${result.runId?'Review the exact proposal plan':'No proposal was created'}</h3></div><span>${decision?esc(decision.toUpperCase()):'AWAITING PLAN DECISION'}</span></div><p class="truth-warning"><strong>${execution.providerId?`${esc(execution.providerId)} / ${esc(execution.modelId||'model')}`:'No model or Avatar'} participated.</strong> ${esc(result.truthBoundary||'The accepted manuscript and canon remain unchanged.')}</p><dl class="guided-result-receipt"><div><dt>Scope</dt><dd>${esc(scope.unitId)} · ${formatNumber(scope.startOffset)}–${formatNumber(scope.endOffset)}<br>${esc(scope.contentDigest)}</dd></div><div><dt>Run</dt><dd>${esc(result.runId||'not created')}<br>${esc(result.executionPath||'route not recorded')}</dd></div><div><dt>Transaction</dt><dd>${esc(result.revisionTransaction?.transactionId||'none')}</dd></div><div><dt>Proposal</dt><dd>${esc(result.proposalId||'none')}</dd></div></dl><div class="guided-result-cards">${selected||'<div class="empty-state">No Card had enough exact evidence to activate. Adjust purpose, passage, or Card selection.</div>'}</div>${result.proposalId?`<label><span>Plan decision rationale</span><textarea id="guided-decision-rationale" rows="2" placeholder="Why should this bounded plan advance, defer, or stop?"></textarea></label><div class="button-row"><button class="primary" type="button" data-guided-decision="accept" ${decision?'disabled':''}>Accept plan · prose unchanged</button><button class="secondary" type="button" data-guided-decision="defer" ${decision?'disabled':''}>Defer and preserve</button><button class="ghost" type="button" data-guided-decision="reject" ${decision?'disabled':''}>Reject and preserve</button></div>`:''}<section class="guided-handoff"><h4>Continue through authoritative stages</h4><ol><li class="is-complete">Exact passage and source version sealed</li><li class="${result.proposalId?'is-complete':''}">Card evidence and bounded plan recorded</li><li class="${decision==='accept'?'is-current':''}">Create or inspect proposal variant in Changes</li><li>Review exact diff; accept subset, reject, defer, or preserve rollback</li><li>Only explicit accepted-head authority creates a new version</li></ol><div class="button-row"><button class="secondary" type="button" data-guided-full-evidence>Open complete Card evidence</button><button class="primary" type="button" data-guided-review>Continue in Review</button></div></section>`;
}

function bindGuidedResult() {
  $$('[data-guided-decision]', $('#guided-change-result')).forEach(button=>button.addEventListener('click',()=>decideGuidedPlan(button.dataset.guidedDecision)));
  $('[data-guided-full-evidence]', $('#guided-change-result'))?.addEventListener('click',()=>{renderCouncilResult(state.guidedChange.result);$('#guided-change-dialog').close();activateView('council');scrollToElement($('#council-result'),'start');focusSoon($('#council-result'));});
  $('[data-guided-review]', $('#guided-change-result'))?.addEventListener('click',()=>{$('#guided-change-dialog').close();activateView('changes');scrollToElement($('.opportunity-panel'),'start');focusSoon($('#opportunity-title'));});
}

async function runGuidedChange(event) {
  event.preventDefault(); const guided = state.guidedChange; if (!guided?.scope) return;
  const form = event.currentTarget; const errorNode = $('#guided-change-error'); errorNode.hidden = true;
  try {
    if (state.projectId !== guided.scope.projectId || state.manuscriptVersion?.id !== guided.scope.manuscriptVersionId || (state.manuscriptVersion.content_digest||state.manuscriptVersion.contentDigest) !== guided.scope.manuscriptDigest) throw new Error('The source version changed. Close this guide and select the passage again.');
    const cards = guidedSelectedCards(form); const data = new FormData(form); const intent = String(data.get('intent')||'').trim(); if (!intent) throw new Error('Describe what the selected passage should accomplish.');
    const request = {projectId:state.projectId,mode:'evaluate',executionPath:data.get('executionPath'),unitType:guided.scope.unitType||'scene',developmentStage:'draft',changeBudget:'local',cardIds:cards,intentStatement:intent,observedSymptoms:[`Review the exact selected passage at ${guided.scope.startOffset}–${guided.scope.endOffset}.`],protectedInvariants:['Preserve all accepted manuscript content outside the exact selected passage.'],context:`Stable unit ${guided.scope.unitId}; source version ${guided.scope.manuscriptVersionId}; passage sha256:${guided.scope.contentDigest}.`,writing:guided.scope.content};
    const button=$('#guided-change-start');button.disabled=true;button.textContent='Starting bounded run…';form.setAttribute('aria-busy','true');$$('[data-guided-step]').forEach(item=>item.classList.toggle('is-current',item.dataset.guidedStep==='run'));
    const result=await api('/v1/runs',{method:'POST',body:JSON.stringify(request)});guided.result=result;guided.request=request;guided.decision=null;
    $('#guided-change-result').innerHTML=guidedResultMarkup(result);bindGuidedResult();$$('[data-guided-step]').forEach(item=>{item.classList.toggle('is-complete',['scope','card','preflight','run'].includes(item.dataset.guidedStep));item.classList.toggle('is-current',item.dataset.guidedStep==='review');});
    await Promise.all([loadChanges(),loadEvents()]);toast(result.runId?'Bounded Card run persisted · review the exact plan':'No Card activated · no run or proposal was created');scrollToElement($('#guided-change-result'),'start');focusSoon($('#guided-change-result h3'));
  } catch(error) { errorNode.textContent=error.message;errorNode.hidden=false;announceError(error.message); }
  finally { form.removeAttribute('aria-busy');$('#guided-change-start').textContent='Start bounded Card run';renderGuidedPreflight(); }
}

async function decideGuidedPlan(decision) {
  const guided=state.guidedChange;const rationale=String($('#guided-decision-rationale')?.value||'').trim();if(!rationale)return toast('Record why this plan should advance, defer, or stop.',{assertive:true});
  try {await api(`/v1/proposals/${encodeURIComponent(guided.result.proposalId)}/decision`,{method:'POST',body:JSON.stringify({decision,rationale})});guided.decision=decision;$('#guided-change-result').innerHTML=guidedResultMarkup(guided.result);bindGuidedResult();await Promise.all([loadChanges(),loadEvents()]);toast(`${decision==='accept'?'Plan accepted':decision==='defer'?'Plan deferred':'Plan rejected'} · source and provenance preserved`);}
  catch(error){toast(error.message,{assertive:true});}
}
async function loadManuscript(){
  try {
    const [data, hierarchy] = await Promise.all([
      api(`/v1/projects/${state.projectId}/manuscript`),
      api(`/v1/projects/${state.projectId}/hierarchy?history=1`).catch(() => null),
    ]);
    state.hierarchy = hierarchy; state.manuscriptVersion = data.version;
    if (!state.manuscriptVersion) {
      state.manuscriptUnits = []; state.selectedHierarchyUnitId = null;
      $('#manuscript-meta').textContent = '';
      $('#chapter-list').innerHTML = '';
      $('#reader').innerHTML = '<div class="empty-state">Import writing to create a stable manuscript hierarchy.</div>';
      renderContextBar();
      return;
    }
    const structural = (hierarchy?.units || []).filter(unit => ['part','chapter','scene'].includes(unit.type));
    state.manuscriptUnits = structural.length ? structural : data.chunks.map(chunk => ({
      unitId: chunk.id, type: chunk.unit_type, title: chunk.title, startOffset: chunk.start_offset,
      endOffset: chunk.end_offset, contentDigest: chunk.content_digest, wordCount: chunk.word_count,
      depth: 0, boundarySource: {kind: 'legacy-chunk'}, content: chunk.content,
    }));
    const countCopy = hierarchy ? Object.entries(hierarchy.counts || {}).filter(([, count]) => count).map(([type, count]) => `${count} ${type}${count === 1 ? '' : 's'}`).join(' · ') : `${data.chunks.length} legacy units`;
    $('#manuscript-meta').textContent = `${formatNumber(state.manuscriptVersion.word_count)} words · ${countCopy} · revision ${hierarchy?.revisionNumber || 1}`;
    const selectedId = state.manuscriptUnits.some(unit => unit.unitId === state.selectedHierarchyUnitId) ? state.selectedHierarchyUnitId : state.manuscriptUnits[0]?.unitId;
    $('#chapter-list').innerHTML = state.manuscriptUnits.map(unit => {
      const depth = Math.max(0, Math.min(5, Number(unit.depth || 0)));
      return `<button class="chapter-button chapter-depth-${depth}" type="button" data-unit="${esc(unit.unitId)}"><span class="unit-kind">${esc(unit.type)}</span>${esc(unit.title)}<small>${formatNumber(unit.wordCount)} words · ${unit.startOffset}–${unit.endOffset}</small></button>`;
    }).join('');
    $$('.chapter-button').forEach(button => button.addEventListener('click', () => selectManuscriptUnit(button.dataset.unit)));
    if (selectedId) renderSelectedManuscriptUnit(selectedId);
    applyCausalitySynchronizedSelection();
  } catch(error) {
    state.hierarchy = null; state.manuscriptVersion = null; state.manuscriptUnits = [];
    $('#chapter-list').innerHTML = '';
    $('#reader').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    renderContextBar();
  }
}
function renderStoryObjects() {
  const node = $('#story-grid');
  const total = state.storyObjectIndex.length || state.storyObjects.length;
  $('#story-selection-count').textContent = `${formatNumber(state.storyObjects.length)} shown · ${formatNumber(state.storyObjects.length)} matching · ${formatNumber(total)} total`;
  node.innerHTML = state.storyObjects.length ? state.storyObjects.map(item => {
    const payload = item.payload || {}; const title = payload.name || payload.title || item.stable_key;
    const summary = payload.summary || payload.event || payload.description || payload.entryState || 'Open this object to continue its enduring, versioned story state.';
    const current = item.id === state.selectedStoryObjectId ? 'aria-current="true"' : '';
    return `<article class="story-card ${item.id === state.selectedStoryObjectId ? 'selected' : ''}" data-story-object="${esc(item.id)}" role="button" tabindex="0" ${current}><span class="truth-label">${esc(item.truth_status)} · MODEL CONFIDENCE ${(item.confidence ?? 0).toFixed(2)}</span><h3>${esc(title)}</h3><p>${esc(summary)}</p><div class="card-tags"><span>revision ${item.revision_number}</span><span>${esc(item.derived_by)}</span></div></article>`;
  }).join('') : '<div class="empty-state">Distill the manuscript to create this projection.</div>';
  $$('.story-card[data-story-object]').forEach(card => {
    card.addEventListener('click', () => selectStoryObject(card.dataset.storyObject, {openSheet:true,trigger:card}));
    card.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); selectStoryObject(card.dataset.storyObject, {openSheet:true,trigger:card}); }
    });
  });
  if (state.selectedStoryObjectId) renderStorySelectionDetail(state.selectedStoryObjectId);
  applyCausalitySynchronizedSelection();
}
function storySelectionDetailHtml(item) {
  const payload = item.payload || {}; const title = payload.name || payload.title || item.stable_key;
  const summary = payload.summary || payload.event || payload.description || payload.entryState || 'This record preserves structured story state for review.';
  const type = String(item.truth_status || 'unclassified').replaceAll('_',' ');
  return `<span class="truth-label">STORY RECORD · ${esc(type)}</span><h2 data-inspector-title tabindex="-1">${esc(title)}</h2><div class="selection-meaning"><span>Practical meaning</span><p>${esc(summary)}</p></div><dl class="selection-facts"><div><dt>Record type</dt><dd>${esc(item.object_type || state.storyType)}</dd></div><div><dt>Authority</dt><dd>${esc(type)} · not automatically accepted canon</dd></div><div><dt>Model confidence</dt><dd>${(item.confidence ?? 0).toFixed(2)} · confidence is not truth</dd></div><div><dt>Scope</dt><dd>${esc(currentProject()?.name || 'No project')} · ${esc(state.manuscriptVersion?.id || 'No source version')}</dd></div></dl><section class="selection-next"><h3>What to do next</h3><button class="primary compact" type="button" data-story-source>Inspect source availability</button></section><section class="selection-evidence"><h3>Relevant record content</h3><pre>${esc(JSON.stringify(payload,null,2))}</pre></section><section class="selection-why" data-source-receipt><h3>Why this appears</h3><p>Structured Story projection derived by <strong>${esc(item.derived_by || 'unrecorded')}</strong>. Exact prose is not embedded in this list response; use the bound project and source-version receipt before treating it as source evidence.</p></section><details class="selection-receipt"><summary>Technical receipt</summary><dl><div><dt>Story object ID</dt><dd>${esc(item.id)}</dd></div><div><dt>Stable key</dt><dd>${esc(item.stable_key)}</dd></div><div><dt>Revision</dt><dd>${formatNumber(item.revision_number)}</dd></div><div><dt>Project</dt><dd>${esc(state.projectId || 'none')}</dd></div><div><dt>Source version</dt><dd>${esc(state.manuscriptVersion?.id || 'unavailable')}</dd></div><div><dt>Provider/model</dt><dd>Not asserted by this projection</dd></div></dl></details>`;
}
function bindStorySelectionDetailActions() {
  ['#story-selection-detail','#story-inspector-dialog-content'].forEach(selector => {
    const root = $(selector); const button = root?.querySelector('[data-story-source]');
    if (button) button.addEventListener('click', () => { const receipt = root.querySelector('[data-source-receipt]'); receipt?.scrollIntoView({block:'start'}); });
  });
}
function renderStorySelectionDetail(objectId) {
  const item = state.storyObjects.find(record => record.id === objectId); if (!item) return;
  setInspectorHtml(['#story-selection-detail','#story-inspector-dialog-content'],storySelectionDetailHtml(item));
  bindStorySelectionDetailActions();
}
function selectStoryObject(objectId, {syncGraph = true, openSheet = false, trigger = null} = {}) {
  if (!state.storyObjects.some(item => item.id === objectId)) return;
  state.selectedStoryObjectId = objectId;
  $$('.story-card[data-story-object]').forEach(card => {
    const selected = card.dataset.storyObject === objectId;
    card.classList.toggle('selected', selected); if (selected) card.setAttribute('aria-current','true'); else card.removeAttribute('aria-current');
  });
  renderStorySelectionDetail(objectId);
  if (openSheet) openSelectionSheet('#story-inspector-dialog', trigger);
  if (syncGraph) syncCausalitySelectionFromReference('storyObjectIds', objectId);
}
async function loadStory(){
  if (!state.projectId) return;
  if (typeof window.setCharacterEngineMode === 'function') window.setCharacterEngineMode(state.storyType === 'character');
  if (typeof window.setTimelineWorkspaceMode === 'function') window.setTimelineWorkspaceMode(state.storyType === 'timeline_event');
  if (typeof window.setPromiseThreadWorkspaceMode === 'function') window.setPromiseThreadWorkspaceMode(state.storyType === 'promise_thread');
  if (typeof window.setPOVKnowledgeWorkspaceMode === 'function') window.setPOVKnowledgeWorkspaceMode(state.storyType === 'knowledge_state');
  try {
    const data = await api(`/v1/projects/${state.projectId}/story-objects?type=${encodeURIComponent(state.storyType)}`);
    state.storyObjects = Array.isArray(data.items) ? data.items : [];
    if (!state.storyObjects.some(item => item.id === state.selectedStoryObjectId)) state.selectedStoryObjectId = null;
    renderStoryObjects();
    if (state.storyType === 'character' && typeof window.loadCharacterWorkspace === 'function') await window.loadCharacterWorkspace();
  } catch(error) { state.storyObjects = []; renderStoryObjects(); toast(error.message); }
}
async function loadStoryboardFocusIndex() {
  if (!state.projectId) { state.storyObjectIndex = []; return; }
  try {
    const data = await api(`/v1/projects/${state.projectId}/story-objects`);
    state.storyObjectIndex = Array.isArray(data.items) ? data.items : [];
  } catch(error) {
    state.storyObjectIndex = [];
  }
}

const causalityGraphVersion = 'hapa.causality-graph.v1';
const causalityRawBodyKeys = new Set(['text','quote','excerpt','content','sourceText','rawProse','statement','summary','description','rationale']);
function causalityGraphContainsRawBody(value) {
  if (Array.isArray(value)) return value.some(causalityGraphContainsRawBody);
  if (!value || typeof value !== 'object') return false;
  if (Object.keys(value).some(key => causalityRawBodyKeys.has(key))) return true;
  return Object.values(value).some(causalityGraphContainsRawBody);
}
function validateCausalityGraphForDisplay(graph) {
  const diagnostics = graph?.diagnostics; const authority = graph?.authority;
  const valid = graph?.schemaVersion === causalityGraphVersion
    && typeof graph.graphId === 'string' && typeof graph.revisionId === 'string'
    && Array.isArray(graph.nodes) && Array.isArray(graph.edges) && Array.isArray(graph.sourceRecords)
    && graph.selectionIndex?.schemaVersion === 'hapa.causality-selection-index.v1'
    && Array.isArray(graph.selectionIndex?.items)
    && graph.selectionIndex.items.length === graph.nodes.length + graph.edges.length
    && diagnostics?.schemaVersion === 'hapa.causality-graph-diagnostics.v1'
    && Array.isArray(diagnostics.cycles) && diagnostics.cycleCount === diagnostics.cycles.length
    && Array.isArray(diagnostics.contradictions) && diagnostics.contradictionCount === diagnostics.contradictions.length
    && Array.isArray(diagnostics.propagationPaths) && diagnostics.propagationPathCount === diagnostics.propagationPaths.length
    && authority?.layer === 'causal-analysis-candidate' && authority?.canonStatus === 'not-canon'
    && authority?.canonMutationPerformed === false && authority?.acceptedHeadMutationPerformed === false
    && authority?.promotionAllowed === false && causalityGraphContainsRawBody(graph) === false;
  if (!valid) throw new Error('The graph escaped the sealed body-free causality contract; nothing was displayed.');
  return graph;
}
function causalityGraphId(item) { return typeof item?.graphId === 'string' ? item.graphId : ''; }
function causalityTargetRecord(kind, id) {
  const collection = kind === 'node' ? state.causalityGraph?.nodes : state.causalityGraph?.edges;
  return (collection || []).find(item => item[`${kind}Id`] === id) || null;
}
function causalitySelectionForTarget(kind, id) {
  return (state.causalityGraph?.selectionIndex?.items || []).find(item => item.targetKind === kind && item.targetId === id)?.selectionSync || null;
}
function causalityReferenceChips(items, empty = 'None') {
  return Array.isArray(items) && items.length ? `<ul class="causality-reference-chips">${items.map(item => `<li>${esc(item)}</li>`).join('')}</ul>` : `<span class="causality-reference-empty">${esc(empty)}</span>`;
}
function causalityTargetButton(kind, item, lane = '') {
  const id = item[`${kind}Id`]; const selected = state.selectedCausalityTarget?.kind === kind && state.selectedCausalityTarget?.id === id;
  if (kind === 'node') return `<button class="causality-target is-node ${selected ? 'selected' : ''}" type="button" data-causality-kind="node" data-causality-target="${esc(id)}" aria-pressed="${selected}"><span>${esc(item.nodeType)} · ${esc(item.truthStatus)}</span><strong>${esc(item.stableKey)}</strong><small>${esc(id)}</small></button>`;
  return `<button class="causality-target is-edge ${esc(lane)} ${selected ? 'selected' : ''}" type="button" data-causality-kind="edge" data-causality-target="${esc(id)}" aria-pressed="${selected}"><span>${esc(item.strength)} · ${esc(item.supportStatus)}</span><strong>${esc(item.sourceNodeId)} <b>${esc(item.relationType)}</b> ${esc(item.targetNodeId)}</strong><small>${esc(item.truthStatus)} · ${esc(id)}</small></button>`;
}
function causalityLinkedStoryCards(selection) {
  const hierarchyIds = new Set(selection?.hierarchyUnitIds || []); const storyIds = new Set(selection?.storyObjectIds || []);
  return state.storyArtifactCatalog.filter(item => {
    const revision = item.revision || {}; const sourceIds = revision.links?.hierarchy?.sourceUnitIds || []; const linkedStoryIds = revision.links?.storyObjectIds || [];
    return sourceIds.some(id => hierarchyIds.has(id)) || linkedStoryIds.some(id => storyIds.has(id));
  });
}
function bindCausalityDetailActions() {
  $$('[data-causality-source]', $('#causality-detail')).forEach(button => button.addEventListener('click', () => openCausalitySource(button.dataset.causalitySource)));
  $$('[data-causality-card]', $('#causality-detail')).forEach(button => button.addEventListener('click', async () => {
    activateView('storyboard'); await showStoryArtifact(button.dataset.causalityCard, true, {focusDetail:true});
  }));
}
async function openCausalitySource(unitId) {
  const graph = state.causalityGraph; if (!graph || !unitId) return;
  if (!state.hierarchy || state.manuscriptVersion?.id !== graph.manuscriptVersionId) await loadManuscript();
  const unit = (state.hierarchy?.units || []).find(item => item.unitId === unitId);
  if (!unit || state.manuscriptVersion?.id !== graph.manuscriptVersionId || state.hierarchy?.manifestId !== graph.hierarchyManifestId || state.hierarchy?.projectionDigest !== graph.hierarchyProjectionDigest) return toast('Exact source binding no longer matches the loaded graph; refresh both projections.');
  const content = sliceUnicodeOffsets(state.manuscriptVersion.content, unit.startOffset, unit.endOffset);
  if (await sha256Text(content) !== unit.contentDigest) return toast('Exact source span digest does not match; no source was opened.');
  activateView('manuscript'); state.selectedHierarchyUnitId = unitId;
  $$('.chapter-button').forEach(button => { const selected = button.dataset.unit === unitId; button.classList.toggle('active', selected); if (selected) button.setAttribute('aria-current','page'); else button.removeAttribute('aria-current'); });
  $('#reader').innerHTML = `<div class="reader-title-row"><div><h3>${esc(unit.title)}</h3><span class="truth-label">${esc(unit.type)} · exact causal source · ${formatNumber(unit.startOffset)}–${formatNumber(unit.endOffset)}</span></div><button class="primary compact" id="guided-change-open" type="button">Guide selected passage</button></div><p class="reader-selection-help">This is the exact source span bound by the sealed causality graph. Selecting text can start a separate Card-guided proposal; opening this view changes nothing.</p><pre id="manuscript-reader-content" tabindex="0">${esc(content)}</pre><p class="fine-print route-digest">Stable unit ${esc(unitId)} · graph ${esc(graph.graphId)} · revision ${esc(graph.revisionId)} · content ${esc(unit.contentDigest)}</p>`;
  $('#guided-change-open').addEventListener('click', event => openGuidedChange(event.currentTarget)); focusSoon($('#reader'));
}
function renderCausalitySelectionDetail() {
  const selected = state.selectedCausalityTarget; const graph = state.causalityGraph; const node = $('#causality-detail');
  if (!selected || !graph || !node) { if (node) node.innerHTML = '<div class="empty-state">Select a stable node or edge.</div>'; return; }
  const item = causalityTargetRecord(selected.kind, selected.id); const selection = causalitySelectionForTarget(selected.kind, selected.id);
  if (!item || !selection) { node.innerHTML = '<div class="empty-state">The selected graph reference is unavailable.</div>'; return; }
  const anchors = (item.evidenceAnchors || []).map(anchor => `<li><strong>${esc(anchor.anchorId)}</strong><span>${esc(anchor.role)} · ${esc(anchor.anchorOrigin)} · ${esc(anchor.truthStatus)} · ${esc(anchor.sealStatus)}</span><small>unit ${esc(anchor.hierarchyUnitId)} · ${esc(String(anchor.anchorRefDigest || '').slice(0,16))}…</small></li>`).join('');
  const sourceActions = (selection.hierarchyUnitIds || []).map(id => `<button type="button" data-causality-source="${esc(id)}">Open exact source span · ${esc(id)}</button>`).join('');
  const storyCards = causalityLinkedStoryCards(selection); const cardActions = storyCards.map(card => `<button type="button" data-causality-card="${esc(card.artifactId)}"><span>${esc(card.artifactType.replace('-', ' '))} · ${esc(card.revision?.decisionState || 'state unknown')}</span><small>${esc(card.revision?.payload?.title || card.stableKey)} · revision ${formatNumber(card.revision?.revisionNumber)}</small></button>`).join('');
  const endpointHtml = selected.kind === 'edge' ? `<div><dt>Endpoints</dt><dd>${esc(item.sourceNodeId)} → ${esc(item.targetNodeId)}</dd></div><div><dt>Relation</dt><dd>${esc(item.relationType)} · ${esc(item.strength)} · ${esc(item.supportStatus)}</dd></div>` : `<div><dt>Object type</dt><dd>${esc(item.nodeType)}</dd></div>`;
  node.innerHTML = `<span class="truth-label">${esc(selected.kind)} · ${esc(item.truthStatus)}</span><h4>${esc(item.stableKey)}</h4><p class="mono">${esc(selected.id)}</p><dl class="causality-detail-facts">${endpointHtml}<div><dt>Source bindings</dt><dd>${causalityReferenceChips(item.sourceBindingIds, 'No source bindings')}</dd></div><div><dt>Hierarchy selections</dt><dd>${causalityReferenceChips(selection.hierarchyUnitIds, 'No hierarchy selection')}</dd></div><div><dt>Story-object selections</dt><dd>${causalityReferenceChips(selection.storyObjectIds, 'No story-object selection')}</dd></div></dl><section class="causality-evidence"><h5>Exact source jumps</h5><div class="causality-source-actions">${sourceActions || '<span class="causality-reference-empty">No exact source span is linked.</span>'}</div></section><section class="causality-evidence"><h5>Linked Story Cards</h5><div class="causality-card-links">${cardActions || '<span class="causality-reference-empty">No exact Storyboard, Scene Card, or Beat revision is linked to this selection.</span>'}</div></section><section class="causality-evidence"><h5>Sealed evidence references</h5><ul>${anchors || '<li>No sealed evidence reference was returned.</li>'}</ul></section><section class="causality-authority"><span>TRUTH / AUTHORITY</span><strong>NOT CANON · READ ONLY</strong><small>${esc(graph.authority.layer)} · canon mutation NO · accepted-head mutation NO · promotion allowed NO</small></section>`;
  bindCausalityDetailActions();
}
function causalityDiagnosticList(items, renderItem, empty) {
  return items.length ? `<ul>${items.slice(0, 10).map(renderItem).join('')}</ul>${items.length > 10 ? `<small>${formatNumber(items.length - 10)} additional body-free records remain available through the authenticated API.</small>` : ''}` : `<p>${esc(empty)}</p>`;
}
function renderCausalityDiagnostics() {
  const diagnostics = state.causalityGraph?.diagnostics; const node = $('#causality-diagnostics');
  if (!diagnostics || !node) return;
  const first = diagnostics.firstWeakOrUnsupportedLink;
  const firstHtml = first ? `<strong>${esc(first.diagnosticCode)}</strong><span>edge ${esc(first.edgeId)} · path ${esc(first.pathId)} · ordinal ${formatNumber(first.pathEdgeOrdinal)}</span><small>${esc(first.relationType)} · ${esc(first.strength)} · ${esc(first.supportStatus)}</small>` : '<strong>NONE</strong><span>No weak, unsupported, conflicting, or adjacency-only link was selected by the deterministic path policy.</span>';
  const cycles = causalityDiagnosticList(diagnostics.cycles, cycle => `<li><strong>${esc(cycle.cycleId)}</strong><span>${esc(cycle.relationTypes.join(' · '))}</span><small>${formatNumber(cycle.nodeIds.length)} nodes · ${formatNumber(cycle.edgeIds.length)} edges · weak adjacency ${cycle.containsWeakAdjacency ? 'YES' : 'NO'} · ${esc(cycle.truthStatus)}</small></li>`, 'No preserved cycles.');
  const contradictions = causalityDiagnosticList(diagnostics.contradictions, item => `<li><strong>${esc(item.diagnosticType)}</strong><span>${esc(item.sourceNodeId)} → ${esc(item.targetNodeId)}</span><small>${esc(item.relationTypes.join(' · '))} · ${esc(item.truthStatus)}</small></li>`, 'No preserved contradictions.');
  const paths = causalityDiagnosticList(diagnostics.propagationPaths, path => `<li><strong>${esc(path.sourceNodeId)} → ${esc(path.targetNodeId)}</strong><span>${esc(path.relationTypes.join(' → '))}</span><small>${path.firstWeakOrUnsupported ? esc(path.firstWeakOrUnsupported.diagnosticCode) : 'strong / qualified path'} · ${esc(path.pathId)}</small></li>`, 'No deterministic propagation paths.');
  node.innerHTML = `<section class="causality-first-gap"><h4>First weak / unsupported link</h4>${firstHtml}</section><section><h4>Cycles · ${formatNumber(diagnostics.cycleCount)}</h4>${cycles}</section><section><h4>Contradictions · ${formatNumber(diagnostics.contradictionCount)}</h4>${contradictions}</section><section><h4>Propagation · ${formatNumber(diagnostics.propagationPathCount)}</h4>${paths}</section>`;
}
function wireCausalityTargets() {
  $$('[data-causality-target]', $('#causality-result')).forEach(button => button.addEventListener('click', event => selectCausalityTarget(button.dataset.causalityKind, button.dataset.causalityTarget, {restoreFocus:event.detail === 0})));
}
function renderCausalityGraph() {
  const graph = state.causalityGraph; if (!graph) return;
  const strong = graph.edges.filter(edge => edge.relationType !== 'and-then' && ['strong','qualified'].includes(edge.strength));
  const adjacency = graph.edges.filter(edge => edge.relationType === 'and-then');
  const weak = graph.edges.filter(edge => edge.relationType !== 'and-then' && !strong.includes(edge));
  const diagnostics = graph.diagnostics;
  $('#causality-summary').innerHTML = `<div><b>${formatNumber(graph.nodes.length)}</b><span>Stable objects</span></div><div><b>${formatNumber(strong.length)}</b><span>Strong / qualified edges</span></div><div><b>${formatNumber(weak.length)}</b><span>Weak / unsupported</span></div><div><b>${formatNumber(adjacency.length)}</b><span>Adjacency only</span></div><div><b>${formatNumber(diagnostics.cycleCount)}</b><span>Preserved cycles</span></div><div><b>${formatNumber(diagnostics.contradictionCount)}</b><span>Contradictions</span></div>`;
  $('#causality-node-list').innerHTML = graph.nodes.map(item => causalityTargetButton('node', item)).join('') || '<p class="causality-lane-empty">No causal objects.</p>';
  $('#causality-causal-edges').innerHTML = strong.map(item => causalityTargetButton('edge', item, 'is-causal')).join('') || '<p class="causality-lane-empty">No strong or qualified causal edge.</p>';
  $('#causality-weak-edges').innerHTML = weak.map(item => causalityTargetButton('edge', item, 'is-weak')).join('') || '<p class="causality-lane-empty">No weak or unsupported causal hypothesis.</p>';
  $('#causality-adjacency-edges').innerHTML = adjacency.map(item => causalityTargetButton('edge', item, 'is-adjacency')).join('') || '<p class="causality-lane-empty">No <code>and-then</code> adjacency record.</p>';
  if (typeof window.renderCausalVisuals === 'function') window.renderCausalVisuals();
  renderCausalitySelectionDetail(); renderCausalityDiagnostics(); wireCausalityTargets();
  $('#causality-result').setAttribute('aria-busy', 'false'); $('#causality-panel').removeAttribute('aria-busy');
  $('#causality-status').textContent = 'SEALED · candidate analysis'; $('#causality-status').className = 'status-dot causality-status is-ready';
  $('#causality-graph-select').disabled = false; $('#causality-refresh').disabled = false; $('#causality-replay').disabled = false;
  applyCausalitySynchronizedSelection();
}
function renderCausalityLoading() {
  const result = $('#causality-result'); $('#causality-panel').setAttribute('aria-busy', 'true'); result.setAttribute('aria-busy', 'true');
  $('#causality-status').textContent = 'LOADING · authenticated graphs'; $('#causality-status').className = 'status-dot causality-status amber';
  $('#causality-graph-select').disabled = true; $('#causality-refresh').disabled = true; $('#causality-replay').disabled = true;
  $('#causality-summary').innerHTML = '';
  $('#causality-node-list').innerHTML = '<div class="causality-loading" role="status"><span aria-hidden="true"></span><strong>Loading sealed graph references…</strong><small>No inferred or prose-derived fallback is shown.</small></div>';
  $('#causality-causal-edges').innerHTML = ''; $('#causality-weak-edges').innerHTML = ''; $('#causality-adjacency-edges').innerHTML = '';
  $('#causality-detail').innerHTML = '<div class="empty-state">Waiting for a validated graph.</div>'; $('#causality-diagnostics').innerHTML = '';
  if (typeof window.renderCausalVisualState === 'function') window.renderCausalVisualState('loading');
}
function renderCausalityUnavailable(error) {
  state.causalityGraph = null; state.causalitySync = {hierarchyUnitIds:[], storyObjectIds:[]};
  $('#causality-panel').removeAttribute('aria-busy'); $('#causality-result').setAttribute('aria-busy', 'false');
  $('#causality-status').textContent = 'UNAVAILABLE · no fallback'; $('#causality-status').className = 'status-dot causality-status is-error';
  $('#causality-graph-select').disabled = true; $('#causality-replay').disabled = true; $('#causality-refresh').disabled = false;
  $('#causality-summary').innerHTML = '';
  $('#causality-node-list').innerHTML = `<div class="causality-error" role="alert"><strong>Causality graph unavailable</strong><p>${esc(error.message)}</p><small>No graph, causal claim, or adjacency fallback was inferred.</small><button class="ghost compact" type="button" data-causality-retry>Retry graph loading</button></div>`;
  $('#causality-causal-edges').innerHTML = ''; $('#causality-weak-edges').innerHTML = ''; $('#causality-adjacency-edges').innerHTML = '';
  $('#causality-detail').innerHTML = '<div class="empty-state">No validated graph selection.</div>'; $('#causality-diagnostics').innerHTML = '';
  $('#causality-replay-status').className = 'causality-replay-status'; $('#causality-replay-status').textContent = 'Replay is unavailable until a validated graph loads.';
  if (typeof window.renderCausalVisualState === 'function') window.renderCausalVisualState('unavailable');
  $('[data-causality-retry]', $('#causality-node-list'))?.addEventListener('click', () => loadCausalityGraphs(true));
  applyCausalitySynchronizedSelection();
}
function causalityGraphOptionLabel(item) {
  const sequence = item.sequence ?? item.headSequence; const revision = item.revisionId || item.headRevisionId;
  return `${causalityGraphId(item)}${Number.isInteger(sequence) ? ` · revision ${sequence}` : ''}${revision ? ` · ${String(revision).slice(0,16)}` : ''}`;
}
async function loadCausalityGraphs(showToast = false) {
  if (!state.projectId || state.causalityBusy) return;
  state.causalityBusy = true; renderCausalityLoading();
  try {
    const result = await api(`/v1/projects/${state.projectId}/causality-graphs`, {method:'GET', cache:'no-store'});
    if (!Array.isArray(result?.items)) throw new Error('The graph index did not return an items collection.');
    state.causalityGraphs = result.items.filter(item => causalityGraphId(item));
    const graphIds = state.causalityGraphs.map(causalityGraphId);
    state.selectedCausalityGraphId = graphIds.includes(state.selectedCausalityGraphId) ? state.selectedCausalityGraphId : graphIds[0] || null;
    const select = $('#causality-graph-select');
    select.innerHTML = state.causalityGraphs.length ? state.causalityGraphs.map(item => `<option value="${esc(causalityGraphId(item))}">${esc(causalityGraphOptionLabel(item))}</option>`).join('') : '<option value="">No sealed causality graphs</option>';
    if (!state.selectedCausalityGraphId) {
      renderCausalityUnavailable(new Error('No sealed causality graph exists for this project.'));
      if (showToast) toast('No sealed causality graph exists yet');
      return;
    }
    select.value = state.selectedCausalityGraphId;
    await loadCausalityGraph(state.selectedCausalityGraphId);
    if (showToast) toast(`${formatNumber(state.causalityGraphs.length)} causality graph${state.causalityGraphs.length === 1 ? '' : 's'} refreshed`);
  } catch(error) { state.causalityGraphs = []; renderCausalityUnavailable(error); if (showToast) toast(error.message); }
  finally { state.causalityBusy = false; }
}
async function loadCausalityGraph(graphId) {
  if (!state.projectId || !graphId) return;
  renderCausalityLoading(); state.selectedCausalityGraphId = graphId;
  try {
    const graph = await api(`/v1/projects/${state.projectId}/causality-graphs/${encodeURIComponent(graphId)}`, {method:'GET', cache:'no-store'});
    state.causalityGraph = validateCausalityGraphForDisplay(graph);
    const current = state.selectedCausalityTarget;
    const currentExists = current && causalityTargetRecord(current.kind, current.id);
    state.selectedCausalityTarget = currentExists ? current : (graph.nodes[0] ? {kind:'node', id:graph.nodes[0].nodeId} : graph.edges[0] ? {kind:'edge', id:graph.edges[0].edgeId} : null);
    const selection = state.selectedCausalityTarget ? causalitySelectionForTarget(state.selectedCausalityTarget.kind, state.selectedCausalityTarget.id) : null;
    state.causalitySync = {hierarchyUnitIds:[...(selection?.hierarchyUnitIds || [])], storyObjectIds:[...(selection?.storyObjectIds || [])]};
    $('#causality-graph-select').value = graphId;
    const note = $('#causality-replay-status'); note.className = 'causality-replay-status'; note.setAttribute('role', 'status'); note.textContent = 'Replay has not been verified for this loaded graph head.';
    renderCausalityGraph();
  } catch(error) { renderCausalityUnavailable(error); }
}
function updateCausalitySyncMarker(element, synchronized) {
  element.classList.toggle('causality-synced', synchronized);
  let marker = $('.causality-sync-marker', element);
  if (synchronized && !marker) { marker = document.createElement('span'); marker.className = 'causality-sync-marker'; marker.textContent = 'Graph-linked'; element.append(marker); }
  if (!synchronized && marker) marker.remove();
}
function applyCausalitySynchronizedSelection() {
  const hierarchyIds = new Set(state.causalitySync?.hierarchyUnitIds || []); const storyIds = new Set(state.causalitySync?.storyObjectIds || []);
  $$('.chapter-button[data-unit]').forEach(button => updateCausalitySyncMarker(button, hierarchyIds.has(button.dataset.unit)));
  $$('.story-card[data-story-object]').forEach(card => updateCausalitySyncMarker(card, storyIds.has(card.dataset.storyObject)));
}
function selectCausalityTarget(kind, id, {syncExternal = true, reveal = true, restoreFocus = false} = {}) {
  const record = causalityTargetRecord(kind, id); const selection = causalitySelectionForTarget(kind, id);
  if (!record || !selection) return;
  state.selectedCausalityTarget = {kind, id};
  state.causalitySync = {hierarchyUnitIds:[...(selection.hierarchyUnitIds || [])], storyObjectIds:[...(selection.storyObjectIds || [])]};
  renderCausalityGraph();
  if (syncExternal) {
    if (state.causalitySync.hierarchyUnitIds[0]) selectManuscriptUnit(state.causalitySync.hierarchyUnitIds[0], {syncGraph:false});
    if (state.causalitySync.storyObjectIds[0]) selectStoryObject(state.causalitySync.storyObjectIds[0], {syncGraph:false});
  }
  applyCausalitySynchronizedSelection();
  const detail = $('#causality-detail'); if (detail) detail.scrollTop = 0;
  if (restoreFocus) focusSoon($$('[data-causality-target]', $('#causality-result')).find(button => button.dataset.causalityKind === kind && button.dataset.causalityTarget === id));
  if (reveal && window.matchMedia('(max-width: 720px)').matches) scrollToElement(detail, 'start');
}
function syncCausalitySelectionFromReference(field, id) {
  if (!state.causalityGraph || !id) return;
  const matches = state.causalityGraph.selectionIndex.items.filter(item => (item.selectionSync?.[field] || []).includes(id));
  if (!matches.length) return;
  const current = matches.find(item => item.targetKind === state.selectedCausalityTarget?.kind && item.targetId === state.selectedCausalityTarget?.id);
  const selected = current || [...matches].sort((left, right) => `${left.targetKind}:${left.targetId}`.localeCompare(`${right.targetKind}:${right.targetId}`))[0];
  selectCausalityTarget(selected.targetKind, selected.targetId, {syncExternal:false, reveal:false});
}
function validateCausalityReplayForDisplay(replay, graph) {
  const valid = replay?.schemaVersion === 'hapa.causality-graph-replay.v1'
    && replay.graphId === graph.graphId && replay.projectId === graph.projectId
    && replay.headRevisionId === graph.revisionId && replay.headRecordDigest === graph.recordDigest
    && replay.appendOnlyChainValid === true && replay.recordDigestsValid === true
    && replay.requestDigestsValid === true && replay.diagnosticsReplayValid === true
    && replay.selectionSyncValid === true && replay.sourceBindingsValid === true
    && replay.canonMutationPerformed === false && replay.acceptedHeadMutationPerformed === false
    && replay.rawProseStored === false && replay.deterministic === true;
  if (!valid) throw new Error('Replay did not validate the loaded graph head and body-free lineage.');
  return replay;
}
async function replayCausalityGraph() {
  const graph = state.causalityGraph; if (!state.projectId || !graph || state.causalityBusy) return;
  const panel = $('#causality-panel'); const button = $('#causality-replay'); const refresh = $('#causality-refresh'); const note = $('#causality-replay-status');
  panel.setAttribute('aria-busy', 'true'); button.disabled = true; refresh.disabled = true; button.textContent = 'Verifying replay…';
  note.className = 'causality-replay-status'; note.setAttribute('role', 'status'); note.textContent = 'Checking append-only revisions, graph diagnostics, selection sync, and source bindings…';
  try {
    const replay = await api(`/v1/projects/${state.projectId}/causality-graphs/${encodeURIComponent(graph.graphId)}/replay`, {method:'GET', cache:'no-store'});
    validateCausalityReplayForDisplay(replay, graph);
    note.textContent = `Replay verified · ${formatNumber(replay.revisionCount)} append-only revision${replay.revisionCount === 1 ? '' : 's'} · deterministic · no canon, manuscript, or accepted-head mutation.`;
    note.className = 'causality-replay-status is-pass'; toast('Causality graph replay verified · zero writes');
  } catch(error) {
    note.setAttribute('role', 'alert'); note.textContent = `Replay unavailable: ${error.message}`; note.className = 'causality-replay-status is-error'; toast(error.message);
  } finally { panel.removeAttribute('aria-busy'); button.disabled = !state.causalityGraph; refresh.disabled = false; button.textContent = 'Verify replay'; }
}

const reverseOutlineProjectionVersion = 'hapa.reverse-outline-projection.v1';
const reverseOutlinePlanRequestVersion = 'hapa.reverse-outline-plan-request.v1';
const reverseOutlinePlanEventRequestVersion = 'hapa.reverse-outline-plan-event-request.v1';
const reverseOutlineFieldLabels = {
  goal: 'Goal',
  conflictPressure: 'Conflict / pressure',
  decisionChange: 'Decision / change',
  residue: 'Residue',
  readerYield: 'Reader yield',
};

function validateReverseOutlineForDisplay(outline) {
  const source = outline?.source; const authority = outline?.authority;
  const valid = outline?.schemaVersion === reverseOutlineProjectionVersion
    && outline.projectId === state.projectId
    && typeof outline.projectionDigest === 'string'
    && source?.manuscriptVersionId === state.hierarchy?.manuscriptVersionId
    && source?.manuscriptDigest === state.hierarchy?.manuscriptDigest
    && source?.hierarchyManifestId === state.hierarchy?.manifestId
    && source?.hierarchyProjectionDigest === state.hierarchy?.projectionDigest
    && source?.offsetBasis === 'unicode-code-points-from-manuscript-start'
    && Array.isArray(outline.cards) && Array.isArray(outline.groups) && Array.isArray(outline.planningOnlyCards)
    && outline.cards.every(card => card?.schemaVersion === 'hapa.reverse-outline-card.v1'
      && ['scene-card','beat'].includes(card.cardType)
      && card.reorderEligible === true && card.sourceBinding?.manuscriptVersionId === source.manuscriptVersionId
      && card.sourceBinding?.hierarchyProjectionDigest === source.hierarchyProjectionDigest
      && Number.isInteger(card.sourceBinding?.startOffset) && Number.isInteger(card.sourceBinding?.endOffset)
      && card.sourceBinding.startOffset >= 0 && card.sourceBinding.endOffset > card.sourceBinding.startOffset
      && Object.keys(reverseOutlineFieldLabels).every(field => typeof card.fields?.[field] === 'string' && card.fields[field].length > 0))
    && authority?.proposalOnly === true && authority?.manuscriptMutationPerformed === false
    && authority?.acceptedHeadMutationPerformed === false && authority?.canonMutationPerformed === false
    && authority?.avatarParticipation === 'not-invoked';
  if (!valid) throw new Error('Reverse outline response was not bound to the loaded manuscript hierarchy and proposal-only authority.');
  return outline;
}

function currentReverseOutlineGroup() {
  return (state.reverseOutline?.groups || []).find(group => group.groupId === state.reverseOutlineGroupId) || null;
}

function reverseOutlineCardForUnit(unitId) {
  return (state.reverseOutline?.cards || []).find(card => card.sourceBinding?.unitId === unitId) || null;
}

function storyboardSourceMatchesCurrentHierarchy(source) {
  const currentHierarchy = state.hierarchy; const currentUnit = (currentHierarchy?.units || []).find(unit => unit.unitId === source?.unitId) || null;
  return source?.projectId === state.projectId
    && source.manuscriptVersionId === currentHierarchy?.manuscriptVersionId
    && source.manuscriptDigest === currentHierarchy?.manuscriptDigest
    && source.hierarchyManifestId === currentHierarchy?.manifestId
    && source.hierarchyProjectionDigest === currentHierarchy?.projectionDigest
    && currentUnit?.type === source.unitType && currentUnit?.parentUnitId === source.parentUnitId
    && currentUnit?.ordinal === source.ordinal && currentUnit?.startOffset === source.startOffset
    && currentUnit?.endOffset === source.endOffset && currentUnit?.contentDigest === source.contentDigest
    && JSON.stringify(currentUnit?.sourceChunkIds || []) === JSON.stringify(source.sourceChunkIds || []);
}

function exactReverseOutlineArtifact(card) {
  const source = card?.sourceBinding; const lineage = card?.artifactLineage;
  if (!source || !lineage || !storyboardSourceMatchesCurrentHierarchy(source)) return null;
  const item = state.storyArtifactCatalog.find(candidate => candidate.artifactId === lineage.artifactId) || null;
  const revision = item?.revision; const hierarchy = revision?.links?.hierarchy;
  const exact = item?.projectId === state.projectId
    && item.artifactType === card.cardType && item.artifactType === lineage.artifactType
    && item.stableKey === lineage.stableKey
    && item.currentRevisionId === lineage.currentRevisionId
    && revision?.revisionId === lineage.currentRevisionId
    && revision?.revisionNumber === lineage.revisionNumber
    && revision?.decisionState === lineage.decisionState
    && revision?.recordDigest === lineage.recordDigest
    && revision?.artifactId === lineage.artifactId
    && lineage.sourceManuscriptVersionId === source.manuscriptVersionId
    && lineage.sourceHierarchyProjectionDigest === source.hierarchyProjectionDigest
    && Array.isArray(lineage.sourceUnitIds) && lineage.sourceUnitIds.length === 1 && lineage.sourceUnitIds[0] === source.unitId
    && hierarchy?.manifestId === source.hierarchyManifestId
    && hierarchy?.manuscriptVersionId === source.manuscriptVersionId
    && hierarchy?.projectionDigest === source.hierarchyProjectionDigest
    && Array.isArray(hierarchy?.sourceUnitIds) && hierarchy.sourceUnitIds.length === 1 && hierarchy.sourceUnitIds[0] === source.unitId;
  return exact ? item : null;
}

function bindStoryboardWorkbenchArtifact(item, sourceKind = 'artifact', sourceUnitId = null) {
  if (!item) {
    state.selectedStoryArtifactId = null;
    state.selectedStoryArtifactDetail = null;
    state.storyboardWorkbenchSourceBinding = {sourceKind,sourceUnitId,artifactId:null,currentRevisionId:null,recordDigest:null};
    return null;
  }
  state.selectedStoryArtifactId = item.artifactId;
  if (state.selectedStoryArtifactDetail?.artifactId !== item.artifactId || state.selectedStoryArtifactDetail?.currentRevisionId !== item.currentRevisionId || state.selectedStoryArtifactDetail?.revision?.recordDigest !== item.revision?.recordDigest) state.selectedStoryArtifactDetail = null;
  state.storyboardWorkbenchSourceBinding = {sourceKind,sourceUnitId,artifactId:item.artifactId,currentRevisionId:item.currentRevisionId,recordDigest:item.revision?.recordDigest || null};
  return item;
}

function bindStoryboardWorkbenchToReverseOutlineCard(card) {
  return bindStoryboardWorkbenchArtifact(exactReverseOutlineArtifact(card), 'reverse-outline', card?.sourceBinding?.unitId || null);
}

function reverseOutlineFieldsHtml(fields) {
  return Object.entries(reverseOutlineFieldLabels).map(([key,label]) => {
    const value = String(fields?.[key] || `Unknown — ${label.toLowerCase()} is not established.`);
    return `<div class="reverse-outline-field ${value.startsWith('Unknown —') ? 'is-unknown' : ''}"><span>${esc(label)}</span><p>${esc(value)}</p></div>`;
  }).join('');
}

function renderReverseOutlineGroupOptions() {
  const select = $('#reverse-outline-group'); const scale = $('#reverse-outline-scale').value;
  const groups = (state.reverseOutline?.groups || []).filter(group => group.unitType === scale);
  const prior = state.reverseOutlineGroupId;
  select.innerHTML = groups.length ? groups.map(group => `<option value="${esc(group.groupId)}">${esc(group.parentTitle)} · ${formatNumber(group.sourceOrderUnitIds.length)} ${esc(group.unitType)}${group.sourceOrderUnitIds.length === 1 ? '' : 's'} · ${formatNumber(group.startOffset)}–${formatNumber(group.endOffset)}</option>`).join('') : '<option value="">No exact source groups at this scale</option>';
  const selected = groups.some(group => group.groupId === prior) ? prior : groups[0]?.groupId || null;
  if (selected) select.value = selected;
  selectReverseOutlineGroup(selected);
}

function selectReverseOutlineGroup(groupId) {
  state.reverseOutlineGroupId = groupId || null;
  const group = currentReverseOutlineGroup();
  state.reverseOutlineOriginalOrder = [...(group?.sourceOrderUnitIds || [])];
  state.reverseOutlineOrder = [...state.reverseOutlineOriginalOrder];
  state.reverseOutlineMoveHistory = [];
  if (!state.reverseOutlineOrder.includes(state.selectedReverseOutlineCardId)) state.selectedReverseOutlineCardId = state.reverseOutlineOrder[0] || null;
  renderReverseOutlineBoard(); renderReverseOutlineDraftState();
  if (state.selectedReverseOutlineCardId) {
    state.storyboardFocusSemanticQueue = null; showReverseOutlineCard(state.selectedReverseOutlineCardId); renderStoryboardWorkbenchEditor(); loadStoryboardFocusSemanticCandidates();
  }
  else {
    bindStoryboardWorkbenchArtifact(null, 'reverse-outline'); state.storyboardFocusSemanticQueue = null;
    $('#reverse-outline-detail').innerHTML = '<div class="empty-state">No source-synchronized cards exist in this container.</div>';
    renderStoryboardBeatFocus(); renderStoryboardWorkbenchEditor();
  }
}

function reverseOutlineDraftChanged() {
  return state.reverseOutlineOrder.length === state.reverseOutlineOriginalOrder.length
    && state.reverseOutlineOrder.some((unitId,index) => unitId !== state.reverseOutlineOriginalOrder[index]);
}

function renderReverseOutlineDraftState() {
  const changed = reverseOutlineDraftChanged(); const rationale = $('#reverse-outline-rationale').value.trim();
  const moved = state.reverseOutlineOrder.filter((unitId,index) => unitId !== state.reverseOutlineOriginalOrder[index]).length;
  $('#reverse-outline-proposal-bar').dataset.state = changed ? 'staged' : 'clean';
  $('#reverse-outline-draft-state').textContent = changed ? 'PROPOSAL DRAFT · MANUSCRIPT UNCHANGED' : 'SOURCE ORDER · NO PROPOSAL STAGED';
  $('#reverse-outline-draft-summary').textContent = changed ? `${formatNumber(moved)} card position${moved === 1 ? '' : 's'} differ. Create a reversible plan or undo/cancel this local draft.` : 'Move a card with drag and drop, its Up/Down controls, or Alt+Arrow keys.';
  $('#reverse-outline-local-undo').disabled = !state.reverseOutlineMoveHistory.length;
  $('#reverse-outline-local-cancel').disabled = !changed;
  $('#reverse-outline-create-plan').disabled = !changed || !rationale;
}

function renderReverseOutlineBoard() {
  const board = $('#reverse-outline-board'); const staged = reverseOutlineDraftChanged();
  const cards = state.reverseOutlineOrder.map(reverseOutlineCardForUnit).filter(Boolean);
  board.innerHTML = cards.length ? cards.map((card,index) => {
    const source = card.sourceBinding; const selected = source.unitId === state.selectedReverseOutlineCardId;
    const moved = staged && state.reverseOutlineOriginalOrder[index] !== source.unitId;
    const dataState = selected ? 'selected' : moved ? 'staged' : 'source-order';
    const positionState = moved ? 'staged proposal order' : selected ? 'selected source order' : 'source order';
    return `<li class="hapa-card reverse-outline-card" draggable="true" tabindex="0" data-reverse-outline-unit="${esc(source.unitId)}" data-card-type="${esc(card.cardType)}" data-granularity="${esc(card.granularity)}" data-hapa-granularity="standard" data-hapa-kind="lore" data-state="${dataState}" data-manuscript-version="${esc(source.manuscriptVersionId)}" data-start-offset="${source.startOffset}" data-end-offset="${source.endOffset}" aria-label="${esc(card.title)}, ${card.cardType}, ${positionState}, source position ${index + 1} of ${cards.length}" aria-keyshortcuts="Alt+ArrowUp Alt+ArrowDown"><div><div class="reverse-outline-card-head"><div><span>${esc(card.cardType)} · ${esc(card.analysisStatus)} · ${positionState} · source ${formatNumber(source.ordinal)}</span><h4>${esc(card.title)}</h4></div><div class="reverse-outline-card-actions"><button class="ghost compact hapa-btn" type="button" data-outline-move="up" aria-label="Move ${esc(card.title)} earlier" ${index === 0 ? 'disabled' : ''}>↑</button><button class="ghost compact hapa-btn" type="button" data-outline-move="down" aria-label="Move ${esc(card.title)} later" ${index === cards.length - 1 ? 'disabled' : ''}>↓</button></div></div><div class="reverse-outline-card-fields">${reverseOutlineFieldsHtml(card.fields)}</div><div class="reverse-outline-card-source"><span>${esc(source.unitId)}</span><span>${formatNumber(source.startOffset)}–${formatNumber(source.endOffset)}</span><span>${esc(String(source.contentDigest).slice(0,12))}</span></div></div></li>`;
  }).join('') : '<li class="empty-state">◇ No source-synchronized cards exist in this source container.</li>';
  $$('.reverse-outline-card[data-reverse-outline-unit]', board).forEach(cardNode => {
    const unitId = cardNode.dataset.reverseOutlineUnit;
    cardNode.addEventListener('click', event => { if (!event.target.closest('button')) selectReverseOutlineCard(unitId); });
    cardNode.addEventListener('keydown', event => {
      if (!event.altKey || !['ArrowUp','ArrowDown'].includes(event.key)) return;
      event.preventDefault(); stageReverseOutlineMove(unitId, event.key === 'ArrowUp' ? -1 : 1);
    });
    $$('[data-outline-move]', cardNode).forEach(button => button.addEventListener('click', () => stageReverseOutlineMove(unitId, button.dataset.outlineMove === 'up' ? -1 : 1)));
    cardNode.addEventListener('dragstart', event => {
      state.draggedReverseOutlineUnitId = unitId; cardNode.dataset.state = 'dragging';
      event.dataTransfer.effectAllowed = 'move'; event.dataTransfer.setData('text/plain', unitId);
    });
    cardNode.addEventListener('dragover', event => { if (state.draggedReverseOutlineUnitId && state.draggedReverseOutlineUnitId !== unitId) { event.preventDefault(); event.dataTransfer.dropEffect = 'move'; } });
    cardNode.addEventListener('drop', event => { event.preventDefault(); const sourceId = state.draggedReverseOutlineUnitId || event.dataTransfer.getData('text/plain'); if (sourceId && sourceId !== unitId) stageReverseOutlineDrop(sourceId, unitId); });
    cardNode.addEventListener('dragend', () => { state.draggedReverseOutlineUnitId = null; renderReverseOutlineBoard(); });
  });
}

function stageReverseOutlineOrder(nextOrder, movedUnitId) {
  if (nextOrder.join('\u001f') === state.reverseOutlineOrder.join('\u001f')) return;
  state.reverseOutlineMoveHistory.push([...state.reverseOutlineOrder]); state.reverseOutlineOrder = nextOrder;
  state.selectedReverseOutlineCardId = movedUnitId; renderReverseOutlineBoard(); renderReverseOutlineDraftState(); showReverseOutlineCard(movedUnitId);
  const moved = $(`[data-reverse-outline-unit="${CSS.escape(movedUnitId)}"]`, $('#reverse-outline-board')); focusSoon(moved);
  toast('Order staged as a proposal draft · manuscript unchanged');
}

function stageReverseOutlineMove(unitId, direction) {
  const from = state.reverseOutlineOrder.indexOf(unitId); const to = from + direction;
  if (from < 0 || to < 0 || to >= state.reverseOutlineOrder.length) return;
  const next = [...state.reverseOutlineOrder]; [next[from],next[to]] = [next[to],next[from]];
  stageReverseOutlineOrder(next, unitId);
}

function stageReverseOutlineDrop(sourceId, targetId) {
  const from = state.reverseOutlineOrder.indexOf(sourceId); const to = state.reverseOutlineOrder.indexOf(targetId);
  if (from < 0 || to < 0 || from === to) return;
  const next = [...state.reverseOutlineOrder]; next.splice(from,1); next.splice(to,0,sourceId);
  stageReverseOutlineOrder(next, sourceId);
}

function undoReverseOutlineMove() {
  const prior = state.reverseOutlineMoveHistory.pop(); if (!prior) return;
  state.reverseOutlineOrder = prior; renderReverseOutlineBoard(); renderReverseOutlineDraftState();
  toast('Last staged move undone · source order and manuscript remain unchanged');
}

function cancelReverseOutlineDraft() {
  state.reverseOutlineOrder = [...state.reverseOutlineOriginalOrder]; state.reverseOutlineMoveHistory = [];
  $('#reverse-outline-rationale').value = ''; renderReverseOutlineBoard(); renderReverseOutlineDraftState();
  toast('Staged order cancelled · no plan or manuscript change');
}

function selectReverseOutlineCard(unitId) {
  const card = reverseOutlineCardForUnit(unitId); if (!card) return;
  state.selectedReverseOutlineCardId = unitId; renderReverseOutlineBoard(); showReverseOutlineCard(unitId, true);
  state.storyboardFocusSemanticQueue = null; renderStoryboardBeatFocus(); renderStoryboardWorkbenchEditor(); loadStoryboardFocusSemanticCandidates();
}

function showReverseOutlineCard(unitId, focusDetail = false) {
  const card = reverseOutlineCardForUnit(unitId); if (!card) return;
  bindStoryboardWorkbenchToReverseOutlineCard(card);
  const source = card.sourceBinding; const lineage = card.artifactLineage; const alternatives = card.alternativeArtifactLineage || [];
  $('#reverse-outline-detail').innerHTML = `<span class="truth-label">${esc(card.cardType)} · ${esc(card.analysisStatus)}</span><h3>${esc(card.title)}</h3><dl><div><dt>Exact manuscript</dt><dd>${esc(source.manuscriptVersionId)}<br>${esc(source.manuscriptDigest)}</dd></div><div><dt>Hierarchy projection</dt><dd>${esc(source.hierarchyManifestId)} · revision ${formatNumber(source.hierarchyRevisionNumber)}<br>${esc(source.hierarchyProjectionDigest)}</dd></div><div><dt>Stable source unit</dt><dd>${esc(source.unitId)} · ${esc(source.unitType)} · ordinal ${formatNumber(source.ordinal)}<br>Unicode offsets ${formatNumber(source.startOffset)}–${formatNumber(source.endOffset)}<br>${esc(source.contentDigest)}</dd></div><div><dt>Artifact lineage</dt><dd>${lineage ? `${esc(lineage.artifactId)}<br>${esc(lineage.currentRevisionId)} · revision ${formatNumber(lineage.revisionNumber)} · ${esc(lineage.decisionState)}<br>${esc(lineage.recordDigest)}` : 'No exact current artifact revision; all five analytical fields remain explicit unknowns.'}${alternatives.length ? `<br>${formatNumber(alternatives.length)} alternative exact artifact revision${alternatives.length === 1 ? '' : 's'} retained in projection lineage.` : ''}</dd></div></dl><button class="secondary source-sync-action" id="reverse-outline-open-source" type="button">Open exact span in plain manuscript</button><p class="fine-print">Selection synchronization uses the exact hierarchy unit ID, accepted version ID, Unicode offsets, and source digest. No source body is stored in the reverse-outline ledger.</p>`;
  $('#reverse-outline-open-source').addEventListener('click', () => openReverseOutlineSource(source));
  renderStoryboardBeatFocus();
  if (focusDetail) {
    const detail = $('#reverse-outline-detail');
    if (window.matchMedia('(max-width: 900px)').matches) scrollToElement(detail, 'start');
    focusSoon(detail);
  }
}

async function openReverseOutlineSource(source) {
  if (!source) return;
  if (state.manuscriptVersion?.id !== source.manuscriptVersionId || state.hierarchy?.projectionDigest !== source.hierarchyProjectionDigest) await loadManuscript();
  if (state.manuscriptVersion?.id !== source.manuscriptVersionId || state.hierarchy?.projectionDigest !== source.hierarchyProjectionDigest) return toast('The plain manuscript advanced; refresh the reverse outline before opening this span');
  const unit = (state.hierarchy.units || []).find(item => item.unitId === source.unitId);
  if (!unit || unit.startOffset !== source.startOffset || unit.endOffset !== source.endOffset || unit.contentDigest !== source.contentDigest) return toast('Exact hierarchy binding no longer matches; refresh the reverse outline');
  $('[data-view="manuscript"]').click();
  state.selectedHierarchyUnitId = source.unitId;
  $$('.chapter-button').forEach(button => { button.classList.remove('active'); button.removeAttribute('aria-current'); });
  const ancestorIds = new Set(unit.path || []); const visibleAncestor = [...state.manuscriptUnits].reverse().find(item => ancestorIds.has(item.unitId));
  if (visibleAncestor) { const button = $(`.chapter-button[data-unit="${CSS.escape(visibleAncestor.unitId)}"]`); button?.classList.add('active'); button?.setAttribute('aria-current','page'); }
  const content = sliceUnicodeOffsets(state.manuscriptVersion.content, source.startOffset, source.endOffset);
  if (await sha256Text(content) !== source.contentDigest) return toast('The exact manuscript span digest does not match; refresh before opening source');
  $('#reader').innerHTML = `<div class="reader-title-row"><div><h3>${esc(unit.title)}</h3><span class="truth-label">${esc(unit.type)} · exact reverse-outline sync · ${formatNumber(source.startOffset)}–${formatNumber(source.endOffset)}</span></div><button class="primary compact" id="guided-change-open" type="button">Guide selected passage</button></div><p class="reader-selection-help">Select exact text below, then guide it with NAR-007. With no selection, the full stable unit is used.</p><pre id="manuscript-reader-content" tabindex="0">${esc(content)}</pre><p class="fine-print route-digest">Stable unit ${esc(source.unitId)} · manuscript ${esc(source.manuscriptVersionId)} · hierarchy ${esc(source.hierarchyProjectionDigest)} · content ${esc(source.contentDigest)}</p>`;
  $('#guided-change-open').addEventListener('click', event => openGuidedChange(event.currentTarget));
  focusSoon($('#reader'));
}

function renderReverseOutlinePlanningOnly() {
  const cards = state.reverseOutline?.planningOnlyCards || [];
  $('#reverse-outline-planning-count').textContent = formatNumber(cards.length);
  $('#reverse-outline-planning-only').hidden = !cards.length;
  $('#reverse-outline-planning-cards').innerHTML = cards.length ? cards.map(card => `<article class="hapa-card reverse-outline-planning-card" data-card-type="${esc(card.cardType)}" data-granularity="planning-artifact" data-hapa-granularity="mini" data-hapa-kind="lore" data-state="source-binding-inexact"><span>${esc(card.cardType)} · planning only · not reorder eligible</span><strong>${esc(card.title)}</strong><div class="reverse-outline-card-fields">${reverseOutlineFieldsHtml(card.fields)}</div><small>${esc(card.artifactLineage?.artifactId || card.cardId)} · ${formatNumber(card.sourceBindings?.length || 0)} active exact source binding${card.sourceBindings?.length === 1 ? '' : 's'} · retained outside source-order proposals</small></article>`).join('') : '<div class="empty-state">◇ No planning-only cards.</div>';
}

function renderReverseOutlinePlans() {
  const items = state.reverseOutlinePlans?.items || [];
  $('#reverse-outline-plans').innerHTML = items.length ? items.map(item => {
    const plan = item.plan || {}; const planState = item.state || {}; const source = plan.source || {};
    return `<article class="hapa-card reverse-outline-plan" data-outline-plan="${esc(plan.planId)}" data-card-type="quest" data-granularity="mini" data-state="${esc(planState.status)}"><span>${esc(planState.status)} · ${formatNumber(planState.eventCount)} append-only event${planState.eventCount === 1 ? '' : 's'}</span><strong>${esc(plan.rationale || plan.planId)}</strong><small>${formatNumber(plan.moves?.length || 0)} moved position${plan.moves?.length === 1 ? '' : 's'} · ${esc(source.manuscriptVersionId || '')}<br>${esc(String(plan.recordDigest || ''))}</small><div class="reverse-outline-plan-actions"><button class="ghost compact hapa-btn" type="button" data-outline-replay>Verify replay</button>${planState.reversible ? '<button class="secondary compact hapa-btn" type="button" data-outline-action="undo">Undo proposal</button><button class="ghost compact hapa-btn" type="button" data-outline-action="cancel">Cancel plan</button>' : ''}</div></article>`;
  }).join('') : '<div class="empty-state">◇ No reverse-outline reorder plans yet.</div>';
  $$('.reverse-outline-plan[data-outline-plan]').forEach(node => {
    const item = items.find(candidate => candidate.plan?.planId === node.dataset.outlinePlan);
    $('[data-outline-replay]', node)?.addEventListener('click', () => replayReverseOutlinePlan(item));
    $$('[data-outline-action]', node).forEach(button => button.addEventListener('click', () => appendReverseOutlinePlanAction(item, button.dataset.outlineAction)));
  });
}

async function loadReverseOutline(showToast = false) {
  if (!state.projectId) return;
  $('#reverse-outline-panel').setAttribute('aria-busy','true'); $('#reverse-outline-status').textContent = 'Loading exact hierarchy bindings…';
  try {
    const [outline,plans] = await Promise.all([api(`/v1/projects/${state.projectId}/reverse-outline`, {cache:'no-store'}), api(`/v1/projects/${state.projectId}/reverse-outline/plans`, {cache:'no-store'})]);
    state.reverseOutline = validateReverseOutlineForDisplay(outline); state.reverseOutlinePlans = plans;
    $('#reverse-outline-status').className = 'status-dot'; $('#reverse-outline-status').textContent = `${formatNumber(outline.counts.sceneCards)} Scenes · ${formatNumber(outline.counts.beatCards)} Beats · exact source`;
    renderReverseOutlineGroupOptions(); renderReverseOutlinePlanningOnly(); renderReverseOutlinePlans();
    if (showToast) toast('Reverse outline refreshed from the exact accepted hierarchy');
  } catch(error) {
    state.reverseOutline = null; state.reverseOutlinePlans = null; state.reverseOutlineGroupId = null; state.reverseOutlineOrder = []; state.reverseOutlineOriginalOrder = []; state.reverseOutlineMoveHistory = [];
    $('#reverse-outline-status').className = 'status-dot amber'; $('#reverse-outline-status').textContent = 'Reverse outline unavailable';
    $('#reverse-outline-board').innerHTML = `<li class="empty-state">⚠ ${esc(error.message)}</li>`; $('#reverse-outline-detail').innerHTML = '<div class="empty-state">⚠ No exact source lineage is loaded.</div>'; $('#reverse-outline-plans').innerHTML = '<div class="empty-state">⚠ Plan history unavailable. Use Refresh exact source to retry.</div>';
    renderReverseOutlineDraftState(); if (showToast) toast(error.message);
  } finally { $('#reverse-outline-panel').removeAttribute('aria-busy'); }
}

async function createReverseOutlinePlan() {
  const group = currentReverseOutlineGroup(); const rationale = $('#reverse-outline-rationale').value.trim();
  if (!group || !reverseOutlineDraftChanged() || !rationale) return toast('Stage an order change and describe why it may help');
  const source = state.reverseOutline.source; const planId = `outline-plan-${Date.now().toString(36)}-${Math.random().toString(36).slice(2,8)}`;
  const request = {schemaVersion:reverseOutlinePlanRequestVersion,planId,rationale,expectedManuscriptVersionId:source.manuscriptVersionId,expectedManuscriptDigest:source.manuscriptDigest,expectedHierarchyProjectionDigest:source.hierarchyProjectionDigest,groups:[{parentUnitId:group.parentUnitId,unitType:group.unitType,originalUnitIds:[...state.reverseOutlineOriginalOrder],proposedUnitIds:[...state.reverseOutlineOrder]}]};
  const button = $('#reverse-outline-create-plan'); const label = button.textContent; button.disabled = true; button.textContent = 'Sealing proposal…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/reverse-outline/plans`, {method:'POST',body:JSON.stringify(request)});
    if (result.authority?.manuscriptMutationPerformed !== false || result.authority?.acceptedHeadMutationPerformed !== false || result.state?.status !== 'proposed') throw new Error('Server did not return an inert proposed reverse-outline plan.');
    toast(`${formatNumber(result.plan.moves.length)} moved positions sealed · manuscript unchanged`);
    $('#reverse-outline-rationale').value = ''; await loadReverseOutline(); await loadEvents();
  } catch(error) { toast(error.message); await loadReverseOutline(); }
  finally { button.textContent = label; renderReverseOutlineDraftState(); }
}

async function appendReverseOutlinePlanAction(item, action) {
  const plan = item?.plan; const planState = item?.state; if (!plan || !planState?.reversible) return;
  const request = {schemaVersion:reverseOutlinePlanEventRequestVersion,action,expectedCurrentEventId:planState.currentEventId,expectedCurrentEventDigest:planState.currentEventDigest,rationale:action === 'undo' ? 'Operator restored the unchanged canonical source order in the reverse-outline proposal view.' : 'Operator cancelled this inert reverse-outline branch plan without applying source changes.'};
  try {
    const result = await api(`/v1/projects/${state.projectId}/reverse-outline/plans/${encodeURIComponent(plan.planId)}/events`, {method:'POST',body:JSON.stringify(request)});
    toast(`Plan ${result.state.status} · source manuscript unchanged`); await loadReverseOutline(); await loadEvents();
  } catch(error) { toast(error.message); await loadReverseOutline(); }
}

async function replayReverseOutlinePlan(item) {
  const planId = item?.plan?.planId; if (!planId) return;
  try {
    const replay = await api(`/v1/projects/${state.projectId}/reverse-outline/plans/${encodeURIComponent(planId)}/replay`, {cache:'no-store'});
    if (!replay.appendOnlyChainValid || !replay.recordDigestsValid || replay.manuscriptMutationPerformed !== false || replay.acceptedHeadMutationPerformed !== false) throw new Error('Reverse-outline plan replay did not verify its append-only non-mutation contract.');
    toast(`Plan replay verified · ${formatNumber(replay.eventCount)} events · manuscript unchanged`);
  } catch(error) { toast(error.message); }
}

const storyboardWorkbenchRequestVersion = 'hapa.storyboard-workbench-command-request.v1';
const storyboardWorkbenchTemplateVersion = 'hapa.storyboard-workbench-template.v1';
const storyboardWorkbenchAggregateVersion = 'hapa.storyboard-workbench-command-aggregate.v1';
function storyboardWorkbenchCopy(value) { return JSON.parse(JSON.stringify(value)); }
function storyboardWorkbenchNonce() { return globalThis.crypto?.randomUUID?.().replaceAll('-', '').slice(0,16) || `${Date.now().toString(36)}${Math.random().toString(36).slice(2,10)}`; }
function storyboardWorkbenchAuthorityValid(authority) {
  return authority?.layer === 'storyboard-workbench-proposal'
    && authority?.proposalOnly === true && authority?.materializedDecisionState === 'proposed'
    && authority?.sourceArtifactRevisionsRemainImmutable === true
    && authority?.manuscriptMutationPerformed === false
    && authority?.acceptedHeadMutationPerformed === false
    && authority?.canonMutationPerformed === false
    && authority?.providerInvocation === 'not-invoked'
    && authority?.avatarParticipation === 'not-invoked';
}
function verifyStoryboardWorkbenchTemplate(template) {
  const valid = template?.ok === true && template.schemaVersion === storyboardWorkbenchTemplateVersion
    && template.projectId === state.projectId
    && typeof template.expectedManuscriptVersionId === 'string'
    && /^[a-f0-9]{64}$/.test(String(template.expectedManuscriptDigest || ''))
    && /^[a-f0-9]{64}$/.test(String(template.expectedStoryboardProjectionDigest || ''))
    && ['edit','merge','split'].every(operation => template.operations?.includes(operation))
    && template.materializedDecisionState === 'proposed'
    && storyboardWorkbenchAuthorityValid(template.authority);
  if (!valid) throw new Error('Workbench template failed its closed proposal-only authority contract.');
  return template;
}
function storyboardWorkbenchCanonicalJson(value) {
  if (Array.isArray(value)) return `[${value.map(storyboardWorkbenchCanonicalJson).join(',')}]`;
  if (value && typeof value === 'object') return `{${Object.keys(value).filter(key => value[key] !== undefined).sort().map(key => `${JSON.stringify(key)}:${storyboardWorkbenchCanonicalJson(value[key])}`).join(',')}}`;
  return JSON.stringify(value);
}
async function verifyStoryboardWorkbenchAggregate(aggregate, expectedRequest = null) {
  const command = aggregate?.command; const request = command?.request; const manifest = command?.materializationManifest;
  const requestDigest = request ? await sha256Text(storyboardWorkbenchCanonicalJson(request)) : null;
  const expectedRequestMatches = expectedRequest === null || storyboardWorkbenchCanonicalJson(request) === storyboardWorkbenchCanonicalJson(JSON.parse(JSON.stringify(expectedRequest)));
  const valid = aggregate?.ok === true && aggregate.schemaVersion === storyboardWorkbenchAggregateVersion
    && storyboardWorkbenchAuthorityValid(aggregate.authority)
    && command?.projectId === state.projectId
    && command?.commandId === request?.commandId
    && request?.schemaVersion === storyboardWorkbenchRequestVersion
    && command?.requestDigest === requestDigest
    && expectedRequestMatches
    && storyboardWorkbenchAuthorityValid(command?.authority)
    && manifest?.projectId === state.projectId && manifest?.commandId === command?.commandId
    && manifest?.operation === request?.operation
    && manifest?.source?.manuscriptVersionId === request?.expectedManuscriptVersionId
    && manifest?.source?.manuscriptDigest === request?.expectedManuscriptDigest
    && manifest?.source?.storyboardProjectionDigest === request?.expectedStoryboardProjectionDigest
    && Array.isArray(aggregate.checkpoints) && aggregate.checkpoints.length >= 1
    && aggregate.checkpoints.every(item => item.commandId === command?.commandId && storyboardWorkbenchAuthorityValid(item.authority))
    && Array.isArray(aggregate.materializations)
    && aggregate.materializations.every(item => item.decisionState === 'proposed');
  if (!valid) throw new Error('Workbench command crossed its proposal-only authority boundary.');
  return aggregate;
}
function currentStoryboardWorkbenchArtifact() {
  const binding = state.storyboardWorkbenchSourceBinding;
  if (!binding?.artifactId || binding.artifactId !== state.selectedStoryArtifactId) return null;
  const catalog = state.storyArtifactCatalog.find(item => item.projectId === state.projectId && item.artifactId === binding.artifactId && item.currentRevisionId === binding.currentRevisionId && item.revision?.recordDigest === binding.recordDigest) || null;
  if (!catalog) return null;
  if (binding.sourceKind === 'reverse-outline') {
    if (binding.sourceUnitId !== state.selectedReverseOutlineCardId) return null;
    const exact = exactReverseOutlineArtifact(reverseOutlineCardForUnit(binding.sourceUnitId));
    if (!exact || exact.artifactId !== catalog.artifactId || exact.currentRevisionId !== catalog.currentRevisionId || exact.revision?.recordDigest !== catalog.revision?.recordDigest) return null;
  }
  const detail = state.selectedStoryArtifactDetail;
  if (detail?.artifactId === catalog.artifactId && detail.currentRevisionId === catalog.currentRevisionId && detail.revision?.recordDigest === catalog.revision?.recordDigest) return detail;
  return catalog;
}
function storyboardWorkbenchHierarchyKey(item) {
  const hierarchy = item?.revision?.links?.hierarchy || {};
  return [hierarchy.manifestId || '', hierarchy.manuscriptVersionId || '', hierarchy.projectionDigest || ''].join('\u001f');
}
function storyboardWorkbenchCompatibleSources(source) {
  if (!source || !['scene-card','beat'].includes(source.artifactType)) return [];
  const binding = storyboardWorkbenchHierarchyKey(source);
  return state.storyArtifactCatalog.filter(item => item.artifactType === source.artifactType && storyboardWorkbenchHierarchyKey(item) === binding).sort((left,right) => left.artifactId.localeCompare(right.artifactId));
}
function storyboardWorkbenchPayloadFields(payload, group) {
  return Object.entries(payload || {}).filter(([,value]) => typeof value === 'string').map(([key,value]) => `<label><span>${esc(humanizeField(key))}</span><textarea rows="${key === 'title' ? 1 : 2}" maxlength="4000" data-workbench-payload="${esc(group)}" data-payload-key="${esc(key)}">${esc(value)}</textarea></label>`).join('');
}
function storyboardWorkbenchReadPayload(group, base) {
  const payload = storyboardWorkbenchCopy(base || {});
  $$(`[data-workbench-payload="${CSS.escape(group)}"]`, $('#storyboard-workbench-editor')).forEach(input => { payload[input.dataset.payloadKey] = input.value.trim(); });
  if (!String(payload.title || '').trim()) throw new Error('Every proposed output must keep a title.');
  return payload;
}
function storyboardWorkbenchSelectedMergeSources() {
  return $$('[data-workbench-merge-source]:checked', $('#storyboard-workbench-editor')).map(input => state.storyArtifactCatalog.find(item => item.artifactId === input.value)).filter(Boolean).sort((left,right) => left.artifactId.localeCompare(right.artifactId));
}
function storyboardWorkbenchMergeBase(sources) {
  const payload = storyboardWorkbenchCopy(sources[0]?.revision?.payload || {});
  if (Array.isArray(payload.involvedCharacterIds)) payload.involvedCharacterIds = [...new Set(sources.flatMap(item => item.revision?.payload?.involvedCharacterIds || []))];
  if (Array.isArray(payload.causalLinks)) {
    const links = new Map();
    sources.flatMap(item => item.revision?.payload?.causalLinks || []).forEach(item => links.set(JSON.stringify(item), storyboardWorkbenchCopy(item)));
    payload.causalLinks = [...links.values()];
  }
  return payload;
}
function storyboardWorkbenchEditorSeed(seed, operation, source) {
  if (seed?.operation === operation && seed.operationPayload) return seed.operationPayload;
  if (operation === 'edit') return {artifactId:source?.artifactId, expectedRevisionId:source?.currentRevisionId, payload:storyboardWorkbenchCopy(source?.revision?.payload || {})};
  if (operation === 'split') return {artifactId:source?.artifactId, expectedRevisionId:source?.currentRevisionId, outputs:[1,2].map(index => ({stableKey:`${source?.stableKey || 'proposal'}-part-${index}`, payload:{...storyboardWorkbenchCopy(source?.revision?.payload || {}), title:`${storyArtifactTitle(source)} · Part ${index}`}}))};
  return {sources:source ? [{artifactId:source.artifactId, expectedRevisionId:source.currentRevisionId}] : [], output:{stableKey:`${source?.stableKey || 'proposal'}-merged`, payload:storyboardWorkbenchCopy(source?.revision?.payload || {})}};
}
function renderStoryboardWorkbenchEditor(seed = null) {
  const source = currentStoryboardWorkbenchArtifact();
  const canSplitMerge = ['scene-card','beat'].includes(source?.artifactType);
  if (!canSplitMerge && ['split','merge'].includes(state.storyboardWorkbenchOperation)) state.storyboardWorkbenchOperation = 'edit';
  $$('input[name="storyboardWorkbenchOperation"]').forEach(input => {
    input.checked = input.value === state.storyboardWorkbenchOperation;
    input.disabled = !source || (input.value !== 'edit' && !canSplitMerge);
  });
  const stageButton = $('#storyboard-workbench-stage');
  if (!source || !state.storyboardWorkbenchTemplate) {
    $('#storyboard-workbench-source').innerHTML = `<div class="empty-state">${source ? 'Exact command bindings are unavailable. Refresh the Studio before staging.' : 'Select an artifact-backed Scene Card, Beat, or Storyboard.'}</div>`;
    $('#storyboard-workbench-editor').innerHTML = '';
    stageButton.disabled = true;
    return;
  }
  const revision = source.revision; const links = revision.links || {}; const hierarchy = links.hierarchy || {};
  $('#storyboard-workbench-source').innerHTML = `<span class="truth-label">EXACT SOURCE REVISION</span><strong>${esc(storyArtifactTitle(source))}</strong><small>${esc(source.artifactType)} · ${esc(source.artifactId)}<br>${esc(source.currentRevisionId)} · revision ${formatNumber(revision.revisionNumber)} · ${esc(revision.decisionState)}<br>${formatNumber(hierarchy.sourceUnitIds?.length || 0)} hierarchy unit${hierarchy.sourceUnitIds?.length === 1 ? '' : 's'} · ${esc(String(revision.recordDigest || ''))}</small>`;
  const operation = state.storyboardWorkbenchOperation; const operationPayload = storyboardWorkbenchEditorSeed(seed, operation, source); const editor = $('#storyboard-workbench-editor');
  if (operation === 'edit') {
    editor.innerHTML = `<fieldset><legend>Proposed revision payload</legend><div class="storyboard-workbench-payload">${storyboardWorkbenchPayloadFields(operationPayload.payload, 'edit')}</div></fieldset><p class="fine-print">Array-valued causal and Character links remain exactly as stored; this editor changes descriptive payload fields only.</p>`;
  } else if (operation === 'split') {
    const outputs = operationPayload.outputs || [];
    editor.innerHTML = `<div class="storyboard-workbench-editor-heading"><div><span class="truth-label">SPLIT OUTPUTS · ${formatNumber(outputs.length)}</span><p>Each output receives a new stable identity and the source revision's exact links.</p></div><button class="ghost compact" id="storyboard-workbench-add-output" type="button" ${outputs.length >= 16 ? 'disabled' : ''}>Add output</button></div><div class="storyboard-workbench-outputs">${outputs.map((output,index) => `<fieldset data-workbench-output="${index}"><legend>Output ${index + 1}</legend><label><span>Stable key</span><input maxlength="200" data-workbench-stable-key="split-${index}" value="${esc(output.stableKey)}" required></label><div class="storyboard-workbench-payload">${storyboardWorkbenchPayloadFields(output.payload, `split-${index}`)}</div>${outputs.length > 2 ? `<button class="ghost compact" type="button" data-workbench-remove-output="${index}">Remove output ${index + 1}</button>` : ''}</fieldset>`).join('')}</div>`;
    $('#storyboard-workbench-add-output')?.addEventListener('click', () => {
      try {
        const current = storyboardWorkbenchSplitOutputs(source); const index = current.length + 1;
        current.push({stableKey:`${source.stableKey}-part-${index}`, payload:{...storyboardWorkbenchCopy(source.revision.payload), title:`${storyArtifactTitle(source)} · Part ${index}`}});
        renderStoryboardWorkbenchEditor({operation:'split', operationPayload:{...operationPayload, outputs:current}});
      } catch(error) { toast(error.message, {assertive:true}); }
    });
    $$('[data-workbench-remove-output]', editor).forEach(button => button.addEventListener('click', () => {
      try { const current = storyboardWorkbenchSplitOutputs(source); current.splice(Number(button.dataset.workbenchRemoveOutput),1); renderStoryboardWorkbenchEditor({operation:'split',operationPayload:{...operationPayload,outputs:current}}); }
      catch(error) { toast(error.message, {assertive:true}); }
    }));
  } else {
    const compatible = storyboardWorkbenchCompatibleSources(source); const selectedIds = new Set((operationPayload.sources || []).map(item => item.artifactId)); selectedIds.add(source.artifactId);
    const output = operationPayload.output || {stableKey:`${source.stableKey}-merged`,payload:storyboardWorkbenchCopy(source.revision.payload)};
    editor.innerHTML = `<fieldset><legend>Compatible exact revisions</legend><div class="storyboard-workbench-merge-sources">${compatible.map(item => `<label><input type="checkbox" data-workbench-merge-source value="${esc(item.artifactId)}" ${selectedIds.has(item.artifactId) ? 'checked' : ''} ${item.artifactId === source.artifactId ? 'disabled' : ''}> <span><strong>${esc(storyArtifactTitle(item))}</strong><small>${esc(item.artifactId)} · ${esc(item.currentRevisionId)}</small></span></label>`).join('') || '<div class="empty-state">No compatible revision shares this exact artifact type and hierarchy binding.</div>'}</div></fieldset><fieldset><legend>Merged proposal</legend><label><span>New stable key</span><input maxlength="200" data-workbench-stable-key="merge" value="${esc(output.stableKey)}" required></label><div class="storyboard-workbench-payload">${storyboardWorkbenchPayloadFields(output.payload, 'merge')}</div></fieldset>`;
  }
  stageButton.disabled = false;
}
function storyboardWorkbenchSplitOutputs(source) {
  return $$('[data-workbench-output]', $('#storyboard-workbench-editor')).map((fieldset,index) => {
    const stableKey = $(`[data-workbench-stable-key="split-${index}"]`, fieldset)?.value.trim();
    if (!stableKey) throw new Error(`Split output ${index + 1} needs a unique stable key.`);
    return {stableKey, payload:storyboardWorkbenchReadPayload(`split-${index}`, source.revision.payload)};
  });
}
function buildStoryboardWorkbenchRequest() {
  const template = verifyStoryboardWorkbenchTemplate(state.storyboardWorkbenchTemplate); const source = currentStoryboardWorkbenchArtifact();
  if (!source) throw new Error('Select one current Story Artifact before staging a proposal.');
  const operation = state.storyboardWorkbenchOperation; const rationale = $('#storyboard-workbench-rationale').value.trim();
  if (!rationale) throw new Error('Add a rationale before staging this proposal.');
  let operationPayload;
  if (operation === 'edit') {
    const payload = storyboardWorkbenchReadPayload('edit', source.revision.payload);
    if (JSON.stringify(payload) === JSON.stringify(source.revision.payload)) throw new Error('Change at least one descriptive field before staging an edit.');
    operationPayload = {artifactId:source.artifactId,expectedRevisionId:source.currentRevisionId,payload};
  } else if (operation === 'split') {
    if (!['scene-card','beat'].includes(source.artifactType)) throw new Error('Only Scene Cards and Beats can be split.');
    const outputs = storyboardWorkbenchSplitOutputs(source); const keys = outputs.map(item => item.stableKey);
    if (outputs.length < 2 || new Set(keys).size !== keys.length) throw new Error('Split requires at least two outputs with unique stable keys.');
    operationPayload = {artifactId:source.artifactId,expectedRevisionId:source.currentRevisionId,outputs};
  } else {
    const sources = storyboardWorkbenchSelectedMergeSources();
    if (sources.length < 2) throw new Error('Select at least two compatible current revisions to merge.');
    const stableKey = $('[data-workbench-stable-key="merge"]', $('#storyboard-workbench-editor'))?.value.trim();
    if (!stableKey) throw new Error('The merged proposal needs a new stable key.');
    const payload = storyboardWorkbenchReadPayload('merge', storyboardWorkbenchMergeBase(sources));
    operationPayload = {sources:sources.map(item => ({artifactId:item.artifactId,expectedRevisionId:item.currentRevisionId})),output:{stableKey,payload}};
  }
  return {schemaVersion:storyboardWorkbenchRequestVersion,commandId:`storywork-ui-${Date.now().toString(36)}-${storyboardWorkbenchNonce()}`,operation,rationale,expectedManuscriptVersionId:template.expectedManuscriptVersionId,expectedManuscriptDigest:template.expectedManuscriptDigest,expectedStoryboardProjectionDigest:template.expectedStoryboardProjectionDigest,operationPayload};
}
function renderStoryboardWorkbenchStage() {
  const draft = state.storyboardWorkbenchDraft; const preview = $('#storyboard-workbench-stage-preview');
  if (!draft) preview.innerHTML = '<div class="empty-state">Nothing staged. Review an operation here before creating its durable command.</div>';
  else {
    const payload = draft.operationPayload; const sources = draft.operation === 'merge' ? payload.sources : [{artifactId:payload.artifactId,expectedRevisionId:payload.expectedRevisionId}];
    const editSource = state.storyArtifactCatalog.find(item => item.artifactId === payload.artifactId);
    const outputs = draft.operation === 'split' ? payload.outputs : draft.operation === 'merge' ? [payload.output] : [{stableKey:editSource?.stableKey || payload.artifactId,payload:payload.payload}];
    preview.innerHTML = `<span class="truth-label">STAGED LOCALLY · NOT YET DURABLE</span><h4>${esc(draft.operation.toUpperCase())} proposal</h4><p>${esc(draft.rationale)}</p><dl><div><dt>Exact sources</dt><dd>${sources.map(item => `${esc(item.artifactId)}<br>${esc(item.expectedRevisionId)}`).join('<br>')}</dd></div><div><dt>Proposed outputs</dt><dd>${outputs.map(item => esc(item.stableKey || item.payload?.title || 'proposed revision')).join('<br>')}</dd></div><div><dt>Binding</dt><dd>${esc(draft.expectedManuscriptVersionId)}<br>${esc(draft.expectedManuscriptDigest)}<br>${esc(draft.expectedStoryboardProjectionDigest)}</dd></div></dl><p class="storyboard-workbench-no-write">Commit appends proposed Story Artifact materializations and checkpoints only. Manuscript, accepted head, canon, provider, and Avatar state remain untouched.</p>`;
  }
  $('#storyboard-workbench-undo').disabled = !state.storyboardWorkbenchStagedHistory.length;
  $('#storyboard-workbench-cancel').disabled = !state.storyboardWorkbenchStagedHistory.length;
  $('#storyboard-workbench-commit').disabled = !draft || !storyboardWorkbenchDraftSourcesCurrent(draft);
}
function stageStoryboardWorkbenchProposal(event) {
  event.preventDefault();
  try {
    const request = buildStoryboardWorkbenchRequest();
    state.storyboardWorkbenchStagedHistory.push(request); state.storyboardWorkbenchDraft = request;
    renderStoryboardWorkbenchStage(); focusSoon($('#storyboard-workbench-stage-panel'));
    toast('Proposal staged locally for review · no durable write yet');
  } catch(error) { toast(error.message, {assertive:true}); }
}
function hydrateStoryboardWorkbenchDraft(request) {
  const sourceRef = request.operation === 'merge' ? request.operationPayload?.sources?.[0] : request.operationPayload;
  const source = state.storyArtifactCatalog.find(item => item.projectId === state.projectId && item.artifactId === sourceRef?.artifactId && item.currentRevisionId === sourceRef?.expectedRevisionId) || null;
  bindStoryboardWorkbenchArtifact(source, 'staged-command');
  state.storyboardWorkbenchOperation = request.operation;
  $('#storyboard-workbench-rationale').value = request.rationale;
  renderStoryboardWorkbenchEditor(request);
}
function storyboardWorkbenchDraftSourcesCurrent(request) {
  if (!request) return false;
  const refs = request.operation === 'merge' ? request.operationPayload?.sources : [request.operationPayload];
  return Array.isArray(refs) && refs.length > 0 && refs.every(ref => state.storyArtifactCatalog.some(item => item.projectId === state.projectId && item.artifactId === ref?.artifactId && item.currentRevisionId === ref?.expectedRevisionId));
}
function undoStoryboardWorkbenchStage() {
  if (!state.storyboardWorkbenchStagedHistory.length) return;
  state.storyboardWorkbenchStagedHistory.pop(); state.storyboardWorkbenchDraft = state.storyboardWorkbenchStagedHistory.at(-1) || null;
  if (state.storyboardWorkbenchDraft) hydrateStoryboardWorkbenchDraft(state.storyboardWorkbenchDraft);
  renderStoryboardWorkbenchStage(); toast(state.storyboardWorkbenchDraft ? 'Restored the previous local proposal snapshot' : 'Staged proposal undone · no durable write occurred');
}
function cancelStoryboardWorkbenchStages() {
  if (!state.storyboardWorkbenchStagedHistory.length) return;
  state.storyboardWorkbenchStagedHistory = []; state.storyboardWorkbenchDraft = null; renderStoryboardWorkbenchStage();
  toast('All local proposal snapshots cancelled · no durable write occurred');
}
function handleStoryboardWorkbenchKeyboard(event) {
  const editingText = event.target.matches('input,textarea,select');
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'z' && !editingText && state.storyboardWorkbenchDraft) { event.preventDefault(); undoStoryboardWorkbenchStage(); }
  else if (event.key === 'Escape' && !editingText && state.storyboardWorkbenchDraft) { event.preventDefault(); cancelStoryboardWorkbenchStages(); }
}
async function commitStoryboardWorkbenchProposal() {
  const request = state.storyboardWorkbenchDraft; if (!request || !state.projectId) return;
  if (!storyboardWorkbenchDraftSourcesCurrent(request)) return toast('The staged proposal source is no longer the exact current revision. Keep it as a preview or restage from current artifacts.', {assertive:true});
  const button = $('#storyboard-workbench-commit'); const label = button.textContent; button.disabled = true; button.textContent = 'Checkpointing proposal…';
  try {
    const aggregate = await verifyStoryboardWorkbenchAggregate(await api(`/v1/projects/${state.projectId}/storyboard-workbench/commands`, {method:'POST',body:JSON.stringify(request)}), request);
    if (aggregate.state.status !== 'completed') throw new Error(`Proposal command stopped in ${aggregate.state.status}; use recovery and inspect its immutable checkpoints.`);
    state.selectedStoryArtifactId = aggregate.materializations[0]?.artifactId || state.selectedStoryArtifactId;
    state.storyboardWorkbenchStagedHistory = []; state.storyboardWorkbenchDraft = null; $('#storyboard-workbench-rationale').value = '';
    toast(`${request.operation} proposal completed · ${formatNumber(aggregate.state.materializedStepCount)} proposed materialization${aggregate.state.materializedStepCount === 1 ? '' : 's'} · manuscript unchanged`);
    await Promise.all([loadStoryboards(),loadReverseOutline(),loadStoryboardGenerationInputs(),loadStoryboardFocusIndex(),loadEvents()]);
    await loadStoryboardWorkbench(); renderStoryboardBeatFocus();
  } catch(error) { toast(error.message, {assertive:true}); await loadStoryboardWorkbench(); }
  finally { button.textContent = label; renderStoryboardWorkbenchStage(); }
}
function renderStoryboardWorkbenchHistory() {
  const items = state.storyboardWorkbenchCommands?.items || []; const node = $('#storyboard-workbench-history');
  node.innerHTML = items.length ? items.map(aggregate => {
    const request = aggregate.command.request; const command = aggregate.command; const commandState = aggregate.state;
    return `<article class="storyboard-workbench-command" data-workbench-command="${esc(command.commandId)}" data-state="${esc(commandState.status)}"><span>${esc(request.operation)} · ${esc(commandState.status)} · proposed only</span><strong>${esc(request.rationale)}</strong><small>${formatNumber(commandState.materializedStepCount)} / ${formatNumber(commandState.stepCount)} steps · ${formatNumber(commandState.checkpointCount)} checkpoints<br>${esc(command.commandId)}<br>${esc(command.recordDigest)}</small><div><button class="ghost compact" type="button" data-workbench-replay>Verify replay</button></div></article>`;
  }).join('') : '<div class="empty-state">No durable workbench commands yet.</div>';
  $$('[data-workbench-command]', node).forEach(card => $('[data-workbench-replay]', card)?.addEventListener('click', event => replayStoryboardWorkbenchCommand(card.dataset.workbenchCommand, event.currentTarget)));
}
async function replayStoryboardWorkbenchCommand(commandId, button) {
  const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try {
    const replay = await api(`/v1/projects/${state.projectId}/storyboard-workbench/commands/${encodeURIComponent(commandId)}/replay`, {cache:'no-store'});
    const valid = replay?.schemaVersion === 'hapa.storyboard-workbench-replay.v1' && replay.ok === true
      && replay.projectId === state.projectId && replay.commandId === commandId
      && replay.appendOnlyChainValid === true && replay.recordDigestsValid === true && replay.outputsValid === true
      && replay.manuscriptMutationPerformed === false && replay.acceptedHeadMutationPerformed === false && replay.canonMutationPerformed === false
      && replay.deterministic === true && storyboardWorkbenchAuthorityValid(replay.authority);
    if (!valid) throw new Error('Command replay did not verify its append-only proposal outputs.');
    toast(`Replay verified ${formatNumber(replay.materializedStepCount)} proposed output${replay.materializedStepCount === 1 ? '' : 's'} · no accepted write`);
  } catch(error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; focusSoon(button); }
}
async function recoverStoryboardWorkbench() {
  if (!state.projectId) return; const button = $('#storyboard-workbench-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Recovering checkpoints…';
  try {
    const report = await api(`/v1/projects/${state.projectId}/storyboard-workbench/recover`, {method:'POST',body:'{}'});
    const valid = report?.schemaVersion === 'hapa.storyboard-workbench-recovery.v1' && report.ok === true
      && report.projectId === state.projectId
      && report.manuscriptMutationPerformed === false && report.acceptedHeadMutationPerformed === false && report.canonMutationPerformed === false
      && report.repairScope === 'missing-workbench-checkpoints-and-unmaterialized-proposal-steps-only'
      && storyboardWorkbenchAuthorityValid(report.authority);
    if (!valid) throw new Error('Workbench recovery did not preserve its proposal-only repair boundary.');
    toast(`Recovery verified ${formatNumber(report.commandCount)} command${report.commandCount === 1 ? '' : 's'} · ${formatNumber(report.checkpointWritesPerformed)} checkpoint write${report.checkpointWritesPerformed === 1 ? '' : 's'}`);
    await Promise.all([loadStoryboards(),loadReverseOutline(),loadStoryboardFocusIndex(),loadEvents()]); await loadStoryboardWorkbench(); renderStoryboardBeatFocus();
  } catch(error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; focusSoon(button); }
}
async function loadStoryboardWorkbench() {
  if (!state.projectId) return;
  const panel = $('#storyboard-workbench-panel'); panel?.setAttribute('aria-busy','true');
  try {
    const [template,commands] = await Promise.all([api(`/v1/projects/${state.projectId}/storyboard-workbench/template`, {cache:'no-store'}),api(`/v1/projects/${state.projectId}/storyboard-workbench/commands`, {cache:'no-store'})]);
    const verifiedTemplate = verifyStoryboardWorkbenchTemplate(template);
    const draft = state.storyboardWorkbenchDraft;
    if (draft && (draft.expectedManuscriptVersionId !== verifiedTemplate.expectedManuscriptVersionId || draft.expectedManuscriptDigest !== verifiedTemplate.expectedManuscriptDigest || draft.expectedStoryboardProjectionDigest !== verifiedTemplate.expectedStoryboardProjectionDigest)) {
      state.storyboardWorkbenchStagedHistory = []; state.storyboardWorkbenchDraft = null;
    }
    state.storyboardWorkbenchTemplate = verifiedTemplate;
    if (commands?.schemaVersion !== 'hapa.storyboard-workbench-command-list.v1' || commands.projectId !== state.projectId || !Array.isArray(commands.items) || commands.count !== commands.items.length || !storyboardWorkbenchAuthorityValid(commands.authority)) throw new Error('Workbench command list failed its closed authority contract.');
    await Promise.all(commands.items.map(item => verifyStoryboardWorkbenchAggregate(item))); state.storyboardWorkbenchCommands = commands;
    $('#storyboard-workbench-status').className = 'status-dot'; $('#storyboard-workbench-status').textContent = `${formatNumber(commands.count)} durable command${commands.count === 1 ? '' : 's'} · proposal only`;
    renderStoryboardWorkbenchEditor(); renderStoryboardWorkbenchStage(); renderStoryboardWorkbenchHistory();
  } catch(error) {
    state.storyboardWorkbenchTemplate = null; state.storyboardWorkbenchCommands = null;
    $('#storyboard-workbench-status').className = 'status-dot amber'; $('#storyboard-workbench-status').textContent = 'Workbench unavailable · no fallback';
    $('#storyboard-workbench-history').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`; renderStoryboardWorkbenchEditor();
  } finally { panel?.removeAttribute('aria-busy'); }
}

function storyboardFocusSelection() {
  const card = reverseOutlineCardForUnit(state.selectedReverseOutlineCardId); if (!card) return null;
  const source = card.sourceBinding; const lineage = card.artifactLineage;
  if (!storyboardSourceMatchesCurrentHierarchy(source)) return null;
  const artifact = exactReverseOutlineArtifact(card);
  return {card,source,lineage,artifact};
}
async function loadStoryboardFocusSemanticCandidates() {
  const selection = storyboardFocusSelection();
  if (!selection || !state.projectId) { state.storyboardFocusSemanticQueue = null; return; }
  const unitId = selection.source.unitId; const manuscriptVersionId = selection.source.manuscriptVersionId;
  try {
    const queue = await api(`/v1/projects/${state.projectId}/semantic-candidates?unitId=${encodeURIComponent(unitId)}&version=${encodeURIComponent(manuscriptVersionId)}&history=1&limit=2000`, {cache:'no-store'});
    const valid = queue?.schemaVersion === 'hapa.semantic-distillation-review-queue.v1' && queue.projectId === state.projectId && queue.manuscriptVersionId === manuscriptVersionId && Array.isArray(queue.items)
      && queue.items.every(item => item.sourceBinding?.projectId === state.projectId && item.sourceBinding?.hierarchyUnitId === unitId && item.sourceBinding?.manuscriptVersionId === manuscriptVersionId && item.review?.canonStatus === 'not-canon' && item.review?.canonMutationPerformed === false)
      && queue.authority?.candidateLayer === 'review-only' && queue.authority?.canonLayer === 'separate-and-unchanged' && queue.authority?.canonMutationAvailable === false;
    if (!valid) throw new Error('Semantic focus queue did not preserve its exact non-canon source binding.');
    if (storyboardFocusSelection()?.source.unitId !== unitId) return;
    state.storyboardFocusSemanticQueue = {...queue,unitId}; renderStoryboardBeatFocus();
  } catch(error) {
    if (storyboardFocusSelection()?.source.unitId !== unitId) return;
    state.storyboardFocusSemanticQueue = {projectId:state.projectId,manuscriptVersionId,unitId,items:[],error:error.message}; renderStoryboardBeatFocus();
  }
}
function storyboardFocusObjectLabel(item) { const payload = item?.payload || {}; return payload.name || payload.title || payload.event || payload.summary || item?.stable_key || item?.id || 'Unnamed Story Object'; }
function storyboardFocusCausalMatches(sourceUnitId, storyObjectIds) {
  const ids = new Set(storyObjectIds); return (state.causalityGraph?.selectionIndex?.items || []).filter(item => (item.selectionSync?.hierarchyUnitIds || []).includes(sourceUnitId) || (item.selectionSync?.storyObjectIds || []).some(id => ids.has(id)));
}
function storyboardFocusEvidence(selection) {
  const links = selection.artifact?.revision?.links || {}; const payload = selection.artifact?.revision?.payload || {}; const linkedIds = new Set([...(links.storyObjectIds || []),...(payload.involvedCharacterIds || [])]);
  const objects = state.storyObjectIndex.filter(item => linkedIds.has(item.id));
  const sourceCurrent = storyboardSourceMatchesCurrentHierarchy(selection.source);
  const exactQueue = sourceCurrent && state.storyboardFocusSemanticQueue?.projectId === state.projectId && state.storyboardFocusSemanticQueue?.unitId === selection.source.unitId && state.storyboardFocusSemanticQueue?.manuscriptVersionId === selection.source.manuscriptVersionId ? state.storyboardFocusSemanticQueue : null;
  const inputs = storyboardGenerationInputsMatchSelection(state.storyboardGenerationInputs, selection) ? state.storyboardGenerationInputs : null;
  const sourceUnit = (inputs?.sourceUnits || []).find(item => item.unitId === selection.source.unitId && item.unitDigest === selection.source.contentDigest && item.startOffset === selection.source.startOffset && item.endOffset === selection.source.endOffset) || null;
  const semantic = exactQueue ? (exactQueue.items || []).map(item => ({...item,reviewStatus:item.review?.status || 'pending-human-review'})) : sourceUnit ? (inputs.semanticCandidates || []).filter(item => item.hierarchyUnitId === selection.source.unitId) : [];
  const runIds = new Set(selection.lineage?.runIds || []); const cardRefs = new Set((selection.lineage?.cardRefs || []).map(item => `${item.cardId}:${item.cardRevisionId}`));
  const cards = selection.lineage && sourceUnit ? (inputs.cardFindings || []).filter(item => item.eligible === true && storyboardFindingInScope(item,sourceUnit) && (runIds.has(item.analysisRunId) || runIds.has(item.protocolRunId) || cardRefs.has(`${item.cardId}:${item.cardRevisionId}`))) : [];
  return {objects,characters:objects.filter(item => item.object_type === 'character'),plot:objects.filter(item => item.object_type === 'plot_point'),timeline:objects.filter(item => item.object_type === 'timeline_event'),world:objects.filter(item => ['world_system','world-system','world_rule','world-rule','location','place'].includes(item.object_type)),causal:storyboardFocusCausalMatches(selection.source.unitId,[...linkedIds]),semantic,cards};
}
function storyboardFocusUnknown(message) { return `<p class="storyboard-focus-unknown">Unknown · ${esc(message)}</p>`; }
function storyboardFocusStoryObjects(items) {
  return items.length ? `<ul>${items.map(item => `<li><button type="button" data-storyboard-focus-target="story-object" data-storyboard-focus-ref="${esc(item.id)}"><strong>${esc(storyboardFocusObjectLabel(item))}</strong><small>${esc(item.object_type)} · ${esc(item.id)} · revision ${formatNumber(item.revision_number)}</small></button></li>`).join('')}</ul>` : storyboardFocusUnknown('no exact current Story Object ID is linked by this artifact revision.');
}
function renderStoryboardBeatFocus() {
  const selection = storyboardFocusSelection(); const grid = $('#storyboard-focus-grid'); const actions = $('#storyboard-focus-actions'); const status = $('#storyboard-focus-status');
  if (!grid || !actions || !status) return;
  if (!selection) {
    status.className = 'status-dot amber'; status.textContent = 'Select an exact Beat in the reverse outline'; actions.innerHTML = '';
    grid.innerHTML = '<div class="empty-state">Choose a source-synchronized Beat card to gather its exact current projections.</div>'; return;
  }
  const evidence = storyboardFocusEvidence(selection); const {card,source,lineage,artifact} = selection;
  status.className = 'status-dot'; status.textContent = `${card.cardType === 'beat' ? 'Beat' : 'Scene'} · ${source.unitId} · exact current source`;
  actions.innerHTML = `<button class="secondary compact" type="button" data-storyboard-focus-target="manuscript">Plain manuscript</button>${artifact ? '<button class="ghost compact" type="button" data-storyboard-focus-target="artifact">Current artifact</button>' : ''}${evidence.characters.length ? '<button class="ghost compact" type="button" data-storyboard-focus-target="story-object" data-storyboard-focus-ref="character">Characters</button>' : ''}${evidence.causal.length ? '<button class="ghost compact" type="button" data-storyboard-focus-target="causal">Plot / causal</button>' : ''}${evidence.timeline.length ? '<button class="ghost compact" type="button" data-storyboard-focus-target="story-object" data-storyboard-focus-ref="timeline_event">Timeline</button>' : ''}${evidence.semantic.length ? '<button class="ghost compact" type="button" data-storyboard-focus-target="semantic">Semantic candidates</button>' : ''}${evidence.cards.length ? '<button class="ghost compact" type="button" data-storyboard-focus-target="card">Card evidence</button>' : ''}`;
  const causalHtml = evidence.causal.length ? `<ul>${evidence.causal.map(item => `<li><button type="button" data-storyboard-focus-target="causal" data-storyboard-focus-kind="${esc(item.targetKind)}" data-storyboard-focus-ref="${esc(item.targetId)}"><strong>${esc(item.targetKind)} · ${esc(item.targetId)}</strong><small>${formatNumber(item.selectionSync?.hierarchyUnitIds?.length || 0)} hierarchy · ${formatNumber(item.selectionSync?.storyObjectIds?.length || 0)} Story Object selections</small></button></li>`).join('')}</ul>` : storyboardFocusUnknown('no current body-free causal target selects this hierarchy unit or a linked Story Object ID.');
  const semanticHtml = evidence.semantic.length ? `<ul>${evidence.semantic.map(item => `<li><button type="button" data-storyboard-focus-target="semantic" data-storyboard-focus-ref="${esc(item.revisionId)}"><strong>${esc(item.semanticKind)} · ${esc(item.statement)}</strong><small>${esc(item.reviewStatus)} · ${esc(item.status)} · ${esc(item.revisionId)} · not canon</small></button></li>`).join('')}</ul>` : storyboardFocusUnknown(state.storyboardFocusSemanticQueue?.error || 'no current semantic candidate is bound to this exact hierarchy unit ID.');
  const cardHtml = evidence.cards.length ? `<ul>${evidence.cards.map(item => `<li><button type="button" data-storyboard-focus-target="card" data-storyboard-focus-ref="${esc(item.protocolRunId)}"><strong>${esc(item.cardId)} · ${esc(item.role)}</strong><small>${esc(item.diagnosis)} · ${esc(item.protocolRunId)} · ${item.eligible ? 'current sealed finding' : 'ineligible current finding'}</small></button></li>`).join('')}</ul>` : storyboardFocusUnknown(lineage ? 'no current sealed Card finding matches both this exact source scope and the artifact run/Card revision lineage.' : 'this source card has no exact current artifact lineage, so Card evidence is not attributed to it.');
  grid.innerHTML = `<section><h4>Plain manuscript</h4><p>${esc(source.title)} · ${formatNumber(source.startOffset)}–${formatNumber(source.endOffset)} Unicode code points</p><small>${esc(source.manuscriptVersionId)}<br>${esc(source.contentDigest)}</small><button class="ghost compact" type="button" data-storyboard-focus-target="manuscript">Open verified span</button></section><section><h4>Current Story Artifact</h4>${artifact ? `<p>${esc(storyArtifactTitle(artifact))} · ${esc(artifact.artifactType)} · revision ${formatNumber(artifact.revision.revisionNumber)}</p><small>${esc(artifact.artifactId)}<br>${esc(artifact.currentRevisionId)}<br>${esc(artifact.revision.recordDigest)}</small><button class="ghost compact" type="button" data-storyboard-focus-target="artifact">Open current revision</button>` : storyboardFocusUnknown('no exact current artifact revision backs this source card; analytical fields remain explicit unknowns.')}</section><section><h4>Characters</h4>${storyboardFocusStoryObjects(evidence.characters)}</section><section><h4>Plot points & causal graph</h4>${storyboardFocusStoryObjects(evidence.plot)}${causalHtml}</section><section><h4>Timeline & world</h4><h5>Timeline Story Objects</h5>${storyboardFocusStoryObjects(evidence.timeline)}<h5>World / location Story Objects</h5>${evidence.world.length ? storyboardFocusStoryObjects(evidence.world) : storyboardFocusUnknown('no linked current world/location Story Object exists; exact world-system candidates may still appear under Semantics.')}</section><section><h4>Semantic candidates</h4>${semanticHtml}</section><section><h4>Wisdom Card evidence</h4>${cardHtml}</section>`;
  $$('[data-storyboard-focus-target]', $('#storyboard-focus-panel')).forEach(button => button.addEventListener('click', () => openStoryboardFocusTarget(button.dataset.storyboardFocusTarget, button.dataset.storyboardFocusRef || '', button.dataset.storyboardFocusKind || '')));
}
async function openStoryboardFocusTarget(target, ref = '', kind = '') {
  const selection = storyboardFocusSelection(); if (!selection) return;
  if (target === 'manuscript') return openReverseOutlineSource(selection.source);
  if (target === 'artifact') { $('[data-view="storyboard"]').click(); await showStoryArtifact(selection.artifact?.artifactId, true, {focusDetail:true}); return; }
  if (target === 'story-object') {
    const evidence = storyboardFocusEvidence(selection); const item = state.storyObjectIndex.find(candidate => candidate.id === ref) || evidence.objects.find(candidate => candidate.object_type === ref);
    if (!item) return toast('No exact linked Story Object is available in that projection');
    $('[data-view="story"]').click(); state.storyType = item.object_type;
    $$('#story-tabs button').forEach(button => { const active = button.dataset.type === item.object_type; button.classList.toggle('active',active); button.setAttribute('aria-pressed',String(active)); });
    await loadStory(); selectStoryObject(item.id,{syncGraph:false}); focusSoon($(`.story-card[data-story-object="${CSS.escape(item.id)}"]`)); return;
  }
  if (target === 'causal') {
    const item = ref ? {targetKind:kind,targetId:ref} : storyboardFocusEvidence(selection).causal[0];
    if (!item) return toast('No exact causal target is linked to this Beat');
    $('[data-view="story"]').click(); selectCausalityTarget(item.targetKind,item.targetId,{syncExternal:false,reveal:true}); focusSoon($('#causality-detail')); return;
  }
  if (target === 'semantic') {
    $('[data-view="distillation"]').click();
    $('#semantic-kind-filter').value = '';
    if ([...$('#semantic-unit-type').options].some(option => option.value === selection.source.unitType)) $('#semantic-unit-type').value = selection.source.unitType;
    await loadSemanticPlan(); if ([...$('#semantic-unit-select').options].some(option => option.value === selection.source.unitId)) $('#semantic-unit-select').value = selection.source.unitId;
    await loadStoryboardFocusSemanticCandidates();
    const exactQueue = state.storyboardFocusSemanticQueue;
    if (exactQueue?.unitId === selection.source.unitId && !exactQueue.error) { state.semanticQueue = exactQueue; renderSemanticQueue(); }
    const candidate = ref ? $(`.semantic-candidate[data-revision="${CSS.escape(ref)}"]`) : $('.semantic-candidate');
    if (candidate) { scrollToElement(candidate,'center'); focusSoon(candidate); } else focusSoon($('#semantic-unit-select')); return;
  }
  if (target === 'card') {
    $('[data-view="council"]').click(); const select = $('#card-answer-unit');
    if ([...select.options].some(option => option.value === selection.source.unitId)) select.value = selection.source.unitId;
    renderCardAnswerReadiness(); scrollToElement($('.card-answer-panel'),'start'); focusSoon(select);
  }
}

async function loadStoryboardGenerationInputs() {
  if (!state.projectId) return;
  try {
    state.storyboardGenerationInputs = validateStoryboardGenerationInputsForDisplay(await api(`/v1/projects/${state.projectId}/storyboard-generation-inputs`));
    populateStoryboardGenerationSources();
    renderStoryboardGenerationChoices(); renderStoryboardBeatFocus();
  } catch(error) {
    state.storyboardGenerationInputs = null;
    $('#storyboard-generation-source').innerHTML = '<option value="">No eligible source units</option>';
    $('#storyboard-generation-candidates').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    $('#storyboard-generation-card-runs').innerHTML = '<div class="empty-state">No sealed Card findings loaded.</div>';
    renderStoryboardGenerationReadiness(); renderStoryboardBeatFocus();
  }
}
function validateStoryboardGenerationInputsForDisplay(inputs) {
  const hierarchy = state.hierarchy; const units = new Map((hierarchy?.units || []).map(item => [item.unitId,item]));
  const valid = inputs?.schemaVersion === 'hapa.card-guided-storyboard-inputs.v1'
    && inputs.projectId === state.projectId
    && inputs.manuscriptVersionId === hierarchy?.manuscriptVersionId
    && inputs.hierarchyManifestId === hierarchy?.manifestId
    && inputs.hierarchyProjectionDigest === hierarchy?.projectionDigest
    && Array.isArray(inputs.sourceUnits) && Array.isArray(inputs.semanticCandidates) && Array.isArray(inputs.cardFindings)
    && inputs.sourceUnits.every(item => {
      const unit = units.get(item.unitId);
      return unit && item.unitType === unit.type && item.startOffset === unit.startOffset && item.endOffset === unit.endOffset && item.unitDigest === unit.contentDigest
        && JSON.stringify(item.sourceChunkIds || []) === JSON.stringify(unit.sourceChunkIds || []);
    })
    && inputs.authority?.inputDiscoveryOnly === true && inputs.authority?.canonMutation === false
    && inputs.authority?.acceptedHeadWrite === false && inputs.authority?.avatarParticipation === 'not-invoked';
  if (!valid) throw new Error('Storyboard generation inputs failed their exact project, manuscript, hierarchy, or read-only authority binding.');
  return inputs;
}
function storyboardGenerationInputsMatchSelection(inputs, selection) {
  const hierarchy = state.hierarchy; const source = selection?.source;
  const currentUnit = (hierarchy?.units || []).find(item => item.unitId === source?.unitId) || null;
  return inputs?.projectId === state.projectId
    && inputs?.manuscriptVersionId === source?.manuscriptVersionId && inputs?.manuscriptVersionId === hierarchy?.manuscriptVersionId
    && inputs?.hierarchyManifestId === source?.hierarchyManifestId && inputs?.hierarchyManifestId === hierarchy?.manifestId
    && inputs?.hierarchyProjectionDigest === source?.hierarchyProjectionDigest && inputs?.hierarchyProjectionDigest === hierarchy?.projectionDigest
    && currentUnit?.startOffset === source?.startOffset && currentUnit?.endOffset === source?.endOffset && currentUnit?.contentDigest === source?.contentDigest
    && inputs?.authority?.inputDiscoveryOnly === true && inputs?.authority?.canonMutation === false
    && inputs?.authority?.acceptedHeadWrite === false && inputs?.authority?.avatarParticipation === 'not-invoked';
}
function storyboardFindingInScope(finding, unit) {
  return finding.evaluationUnitId === unit?.unitId || (unit?.sourceChunkIds || []).includes(finding.evaluationUnitId);
}
function populateStoryboardGenerationSources() {
  const select = $('#storyboard-generation-source'); const inputs = state.storyboardGenerationInputs;
  if (!select || !inputs) return;
  const prior = select.value; const units = inputs.sourceUnits || [];
  select.innerHTML = units.length ? units.map(unit => `<option value="${esc(unit.unitId)}">${esc(unit.unitType)} · ${esc(unit.title || unit.unitType)}</option>`).join('') : '<option value="">No stable source units</option>';
  if (units.some(unit => unit.unitId === prior)) select.value = prior;
  else {
    const viable = units.find(unit =>
      (inputs.semanticCandidates || []).some(item => item.eligible && item.hierarchyUnitId === unit.unitId)
      && (inputs.cardFindings || []).some(item => item.eligible && storyboardFindingInScope(item, unit))
    );
    const preferred = viable || units.find(unit => unit.unitType === 'scene') || units[0];
    if (preferred) select.value = preferred.unitId;
  }
}
function renderStoryboardGenerationChoices() {
  const inputs = state.storyboardGenerationInputs; const sourceId = $('#storyboard-generation-source')?.value;
  if (!inputs || !sourceId) { renderStoryboardGenerationReadiness(); return; }
  const unit = (inputs.sourceUnits || []).find(item => item.unitId === sourceId);
  const priorCandidates = new Set($$('#storyboard-generation-candidates input:checked').map(node => node.value));
  const priorCards = new Set($$('#storyboard-generation-card-runs input:checked').map(node => node.value));
  const candidates = (inputs.semanticCandidates || []).filter(item => item.eligible && item.hierarchyUnitId === sourceId).slice(0, 64);
  const findings = (inputs.cardFindings || []).filter(item => item.eligible && storyboardFindingInScope(item, unit));
  $('#storyboard-generation-candidates').innerHTML = candidates.length ? candidates.map((item,index) => `<label class="generation-choice"><input type="checkbox" value="${esc(item.revisionId)}" ${priorCandidates.size ? (priorCandidates.has(item.revisionId) ? 'checked' : '') : (index < 12 ? 'checked' : '')}><span><b>${esc(item.semanticKind)} · ${esc(item.status)}</b><small>${esc(item.statement)}</small><em>${esc(item.reviewStatus)} · not canon</em></span></label>`).join('') : '<div class="empty-state">No non-rejected semantic candidates are stored for this source unit. Distill it first.</div>';
  $('#storyboard-generation-card-runs').innerHTML = findings.length ? findings.map((item,index) => `<label class="generation-choice"><input type="checkbox" value="${esc(item.protocolRunId)}" ${priorCards.size ? (priorCards.has(item.protocolRunId) ? 'checked' : '') : (index < 3 ? 'checked' : '')}><span><b>${esc(item.cardId)} · ${esc(item.role)}</b><small>${esc(item.diagnosis)}</small><em>${esc(item.providerId)} · sealed provider finding</em></span></label>`).join('') : '<div class="empty-state">No current, in-scope sealed Card findings exist. Run a genuine Card evaluation on this source first.</div>';
  $$('#storyboard-generation-candidates input').forEach(node => node.addEventListener('change', renderStoryboardGenerationReadiness));
  $$('#storyboard-generation-card-runs input').forEach(node => node.addEventListener('change', event => {
    if ($$('#storyboard-generation-card-runs input:checked').length > 3) {
      event.currentTarget.checked = false; toast('A Storyboard generation may use at most three sealed Card findings');
    }
    renderStoryboardGenerationReadiness();
  }));
  renderStoryboardGenerationReadiness();
}
async function generateCardGuidedStoryboard(event) {
  event.preventDefault();
  if (!state.projectId) return;
  const node = event.currentTarget; const form = new FormData(node);
  const sourceUnitId = String(form.get('sourceUnitId') || '');
  const candidateIds = $$('#storyboard-generation-candidates input:checked').map(item => item.value);
  const cardRunIds = $$('#storyboard-generation-card-runs input:checked').map(item => item.value);
  if (!sourceUnitId || !candidateIds.length || !cardRunIds.length) return toast('Choose a source unit, semantic evidence, and one to three Card findings');
  const generationKey = String(form.get('generationKey') || '').trim() || `story-${Date.now().toString(36)}`;
  const button = $('#storyboard-generate-button'); const label = button.textContent;
  button.disabled = true; button.textContent = 'Generating causal architecture…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/storyboard-generations`, {method:'POST', body:JSON.stringify({generationKey, sourceUnitIds:[sourceUnitId], semanticCandidateRevisionIds:candidateIds, cardProtocolRunIds:cardRunIds})});
    const storyboard = (result.artifacts || []).find(item => item.artifactType === 'storyboard');
    state.selectedStoryArtifactId = storyboard?.artifactId || result.artifacts?.[0]?.artifactId || null;
    toast(`${formatNumber(result.proposals?.length || 0)} causal proposal${result.proposals?.length === 1 ? '' : 's'} · ${formatNumber(result.artifacts?.length || 0)} append-only artifacts · manuscript unchanged`);
    await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardGenerationInputs(), loadStoryboardWorkbench(), loadEvents()]);
  } catch(error) { toast(error.message); }
  finally { button.textContent = label; renderStoryboardGenerationReadiness(); }
}
function storyboardPayload(type, form) {
  const value = name => String(form.get(name) || '').trim();
  const common = {
    title: value('title'), intention: value('intention'), pressure: value('pressure'),
    conflict: value('conflict'), turn: value('turn'), stateChange: value('stateChange'),
    residue: value('residue'), readerYield: value('readerYield'),
  };
  if (type === 'storyboard') return {
    title: common.title,
    logline: common.intention,
    dramaticQuestion: common.pressure,
    thematicThroughline: common.conflict,
    sequenceStrategy: common.turn || common.stateChange,
    endingPromise: common.residue,
    notes: common.readerYield,
  };
  if (type === 'scene-card') return {
    title: common.title,
    goal: common.intention,
    pressure: common.pressure,
    conflict: common.conflict,
    decision: common.turn,
    stateChange: common.stateChange,
    residue: common.residue,
    readerYield: common.readerYield,
    causalLinks: [],
    involvedCharacterIds: [],
  };
  return {
    title: common.title,
    goal: common.intention,
    pressure: common.pressure,
    conflict: common.conflict,
    purpose: common.intention,
    characterIntent: common.intention,
    action: common.conflict,
    obstacle: common.pressure,
    turn: common.turn,
    decision: common.turn,
    stateChange: common.stateChange,
    residue: common.residue,
    readerYield: common.readerYield,
    causalLinks: [],
    involvedCharacterIds: [],
  };
}
function populateStoryboardUnits() {
  const select = $('#storyboard-source-unit');
  if (!select) return;
  const units = (state.hierarchy?.units || []).filter(unit => ['book','part','chapter','scene','beat'].includes(unit.type));
  select.innerHTML = '<option value="">No source unit</option>' + units.map(unit => `<option value="${esc(unit.unitId)}">${esc(unit.type)} · ${esc(unit.title)} · ${formatNumber(unit.wordCount)} words</option>`).join('');
}
function storyArtifactTitle(item) { return item?.revision?.payload?.title || item?.stableKey || 'Untitled artifact'; }
function storyArtifactDepth(item, catalog = state.storyArtifactCatalog) {
  const byId = new Map(catalog.map(candidate => [candidate.artifactId, candidate]));
  let depth = 0; let cursor = item; const seen = new Set();
  while (cursor?.revision?.links?.parentArtifactId && depth < 4) {
    const parentId = cursor.revision.links.parentArtifactId;
    if (seen.has(parentId)) break;
    seen.add(parentId); cursor = byId.get(parentId); depth += 1;
  }
  return depth;
}
function populateStoryboardParents() {
  const type = $('#storyboard-artifact-type')?.value || 'storyboard';
  const field = $('#storyboard-parent-field'); const select = $('#storyboard-parent-artifact');
  if (!field || !select) return;
  const allowed = type === 'scene-card' ? ['storyboard'] : type === 'beat' ? ['storyboard','scene-card'] : [];
  const candidates = state.storyArtifactCatalog.filter(item => allowed.includes(item.artifactType));
  const prior = select.value;
  field.hidden = !allowed.length;
  select.disabled = !allowed.length;
  select.innerHTML = `<option value="">${type === 'scene-card' ? 'No parent Storyboard' : type === 'beat' ? 'No parent Scene Card or Storyboard' : 'No parent artifact'}</option>` + candidates.map(item => `<option value="${esc(item.artifactId)}">${esc(item.artifactType.replace('-', ' '))} · ${esc(storyArtifactTitle(item))}</option>`).join('');
  if (candidates.some(item => item.artifactId === prior)) select.value = prior;
}
async function createStoryArtifact(event) {
  event.preventDefault();
  if (!state.projectId) return toast('Choose a project first');
  const node = event.currentTarget; const form = new FormData(node); const type = String(form.get('artifactType'));
  const title = String(form.get('title') || '').trim(); if (!title) return toast('Give the artifact a title');
  const sourceUnitId = String(form.get('sourceUnitId') || '');
  const body = {
    artifactType: type,
    stableKey: String(form.get('stableKey') || '').trim() || title,
    decisionState: form.get('decisionState'),
    payload: storyboardPayload(type, form),
  };
  if (sourceUnitId && state.hierarchy) {
    body.sourceUnitIds = [sourceUnitId];
    body.manuscriptVersionId = state.hierarchy.manuscriptVersionId;
    body.hierarchyProjectionDigest = state.hierarchy.projectionDigest;
  }
  const parentArtifactId = String(form.get('parentArtifactId') || '');
  if (parentArtifactId) body.parentArtifactId = parentArtifactId;
  const button = $('button[type="submit"]', node); const label = button.textContent; button.disabled = true; button.textContent = 'Creating…';
  try {
    const created = await api(`/v1/projects/${state.projectId}/story-artifacts`, {method:'POST', body:JSON.stringify(body)});
    state.selectedStoryArtifactId = created.artifactId;
    node.reset();
    populateStoryboardParents();
    toast(`${type.replace('-', ' ')} created without changing the manuscript`);
    await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench(), loadEvents()]);
  } catch(error) { toast(error.message); }
  finally { button.disabled = false; button.textContent = label; }
}
async function loadStoryboards() {
  if (!state.projectId) return;
  try {
    if (!state.hierarchy) state.hierarchy = await api(`/v1/projects/${state.projectId}/hierarchy`).catch(() => null);
    populateStoryboardUnits();
    const type = $('#storyboard-type-filter')?.value || '';
    const listing = await api(`/v1/projects/${state.projectId}/story-artifacts`);
    state.storyArtifactCatalog = listing.items || [];
    populateStoryboardParents();
    const typeOrder = {'storyboard':0, 'scene-card':1, 'beat':2};
    const items = state.storyArtifactCatalog.filter(item => !type || item.artifactType === type).sort((left, right) => (typeOrder[left.artifactType] - typeOrder[right.artifactType]) || storyArtifactTitle(left).localeCompare(storyArtifactTitle(right)));
    state.storyArtifacts = {...listing, items, count:items.length};
    $('#storyboard-list').innerHTML = items.length ? items.map(item => {
      const revision = item.revision || {}; const payload = revision.payload || {};
      const depth = storyArtifactDepth(item);
      return `<button class="story-artifact-row artifact-depth-${depth} ${item.artifactId === state.selectedStoryArtifactId ? 'selected' : ''}" type="button" data-artifact="${esc(item.artifactId)}" ${item.artifactId === state.selectedStoryArtifactId ? 'aria-current="true"' : ''}><span>${esc(item.artifactType.replace('-', ' '))} · revision ${formatNumber(revision.revisionNumber)}</span><strong>${esc(payload.title || item.stableKey)}</strong><small>${esc(revision.decisionState || 'draft')} · ${esc(String(revision.recordDigest || '').slice(0,12))}</small></button>`;
    }).join('') : '<div class="empty-state">No versioned story artifacts match this view.</div>';
    $$('.story-artifact-row').forEach(row => row.addEventListener('click', event => showStoryArtifact(row.dataset.artifact, true, {focusDetail:event.detail === 0})));
    const selected = items.find(item => item.artifactId === state.selectedStoryArtifactId) || items[0];
    if (selected) await showStoryArtifact(selected.artifactId, false);
    else $('#storyboard-detail').innerHTML = '<div class="empty-state">Select an artifact to inspect its current revision and lineage.</div>';
    if (state.causalityGraph) {
      renderCausalitySelectionDetail();
      if (typeof window.renderCausalVisuals === 'function') window.renderCausalVisuals();
    }
  } catch(error) { $('#storyboard-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`; }
}
function humanizeField(key) { return key.replace(/([A-Z])/g, ' $1').replace(/^./, letter => letter.toUpperCase()); }
function storyboardRevisionFields(payload) {
  return Object.entries(payload || {}).filter(([,value]) => typeof value === 'string').map(([key,value]) => `<label><span>${esc(humanizeField(key))}</span><textarea name="${esc(key)}" rows="${key === 'title' ? 1 : 2}">${esc(value)}</textarea></label>`).join('');
}
async function showStoryArtifact(id, reloadList = true, {focusDetail = false} = {}) {
  if (!id || !state.projectId) return;
  try {
    const item = await api(`/v1/projects/${state.projectId}/story-artifacts/${encodeURIComponent(id)}?history=true`);
    bindStoryboardWorkbenchArtifact(item, 'artifact'); state.selectedStoryArtifactDetail = item;
    const revision = item.revision; const payloadRows = Object.entries(revision.payload || {}).filter(([,value]) => typeof value === 'string' && value).map(([key,value]) => `<div><span>${esc(humanizeField(key))}</span><p>${esc(value)}</p></div>`).join('');
    const sourceIds = revision.links?.hierarchy?.sourceUnitIds || [];
    const parent = state.storyArtifactCatalog.find(candidate => candidate.artifactId === revision.links?.parentArtifactId);
    const history = item.history || [];
    const historyRows = history.slice().reverse().map(entry => `<li><b>Revision ${formatNumber(entry.revisionNumber)}</b><span>${esc(entry.decisionState)} · ${esc(entry.actorId)} · ${esc(entry.createdAt)}</span></li>`).join('');
    $('#storyboard-detail').innerHTML = `<span class="truth-label">${esc(item.artifactType)} · ${esc(revision.decisionState)} · revision ${formatNumber(revision.revisionNumber)}</span><h2>${esc(revision.payload?.title || item.stableKey)}</h2>${parent ? `<p class="artifact-parent">Inside ${esc(parent.artifactType.replace('-', ' '))} · <strong>${esc(storyArtifactTitle(parent))}</strong></p>` : ''}<div class="artifact-fields">${payloadRows || '<p class="fine-print">No descriptive fields yet.</p>'}</div><div class="dossier-section"><h4>SOURCE & LINEAGE</h4><p>${sourceIds.length ? `${sourceIds.length} stable source unit${sourceIds.length === 1 ? '' : 's'}` : 'No source unit linked'} · ${formatNumber(history.length)} append-only revision${history.length === 1 ? '' : 's'}</p><p class="mono">${esc(revision.recordDigest)}</p>${historyRows ? `<details class="artifact-history"><summary>Review revision history</summary><ol>${historyRows}</ol></details>` : ''}</div><div class="artifact-actions" data-revision="${esc(item.currentRevisionId)}" data-artifact="${esc(item.artifactId)}"><button class="secondary compact" type="button" data-decision="accepted">Accept architecture</button><button class="ghost compact" type="button" data-decision="deferred">Defer</button><button class="ghost compact" type="button" data-decision="rejected">Reject</button></div><form class="storyboard-revision-form stack-form"><div class="revision-form-heading"><div><p class="kicker">APPEND A REVISION</p><h3>Update this modular artifact</h3></div><label><span>Decision state</span><select name="decisionState"><option value="draft">Draft</option><option value="proposed">Proposed</option><option value="accepted">Accepted</option><option value="deferred">Deferred</option><option value="rejected">Rejected</option></select></label></div>${storyboardRevisionFields(revision.payload)}<button class="secondary" type="submit">Append revised version</button></form><p class="fine-print">Every edit or decision appends a revision. Manuscript prose and accepted canon remain unchanged.</p>`;
    $('.storyboard-revision-form select[name="decisionState"]').value = revision.decisionState;
    $$('.artifact-actions button').forEach(button => button.addEventListener('click', () => reviseStoryArtifact(item, button.dataset.decision)));
    $('.storyboard-revision-form').addEventListener('submit', event => reviseStoryArtifactContent(item, event));
    const exactSourceUnitIds = revision.links?.hierarchy?.sourceUnitIds || [];
    const exactSourceCard = exactSourceUnitIds.length === 1 ? reverseOutlineCardForUnit(exactSourceUnitIds[0]) : null;
    if (item.artifactType === 'beat' && exactReverseOutlineArtifact(exactSourceCard)?.artifactId === item.artifactId) {
      state.selectedReverseOutlineCardId = exactSourceUnitIds[0]; renderReverseOutlineBoard();
    }
    renderStoryboardBeatFocus(); renderStoryboardWorkbenchEditor();
    if (reloadList) $$('.story-artifact-row').forEach(row => { const selected = row.dataset.artifact === id; row.classList.toggle('selected', selected); if (selected) row.setAttribute('aria-current', 'true'); else row.removeAttribute('aria-current'); });
    if (focusDetail) focusSoon($('#storyboard-detail'));
  } catch(error) { toast(error.message); }
}
async function reviseStoryArtifactContent(item, event) {
  event.preventDefault();
  const node = event.currentTarget; const form = new FormData(node); const payload = {...item.revision.payload};
  Object.entries(payload).forEach(([key,value]) => { if (typeof value === 'string') payload[key] = String(form.get(key) || '').trim(); });
  if (!payload.title) return toast('Keep a title on every story artifact revision');
  const button = $('button[type="submit"]', node); const label = button.textContent; button.disabled = true; button.textContent = 'Appending revision…';
  try {
    const revised = await api(`/v1/projects/${state.projectId}/story-artifacts/${encodeURIComponent(item.artifactId)}/revisions`, {method:'POST', body:JSON.stringify({expectedParentRevisionId:item.currentRevisionId, decisionState:form.get('decisionState'), payload})});
    toast(`Revision ${revised.revision.revisionNumber} appended · manuscript unchanged`);
    await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench(), loadEvents()]); focusSoon($('#storyboard-detail'));
  } catch(error) { toast(error.message); await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench()]); focusSoon($('#storyboard-detail')); }
  finally { button.disabled = false; button.textContent = label; }
}
async function reviseStoryArtifact(item, decisionState) {
  try {
    const revised = await api(`/v1/projects/${state.projectId}/story-artifacts/${encodeURIComponent(item.artifactId)}/revisions`, {method:'POST', body:JSON.stringify({expectedParentRevisionId:item.currentRevisionId, decisionState})});
    toast(`Artifact revision ${revised.revision.revisionNumber} appended · manuscript unchanged`);
    await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench(), loadEvents()]); focusSoon($('#storyboard-detail'));
  } catch(error) { toast(error.message); await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench()]); focusSoon($('#storyboard-detail')); }
}
async function recoverStoryboards() {
  if (!state.projectId) return;
  try {
    const result = await api(`/v1/projects/${state.projectId}/story-artifacts/recover`, {method:'POST', body:JSON.stringify({repair:true})});
    toast(result.verified ? `Storyboard lineage verified · ${formatNumber(result.revisionCount)} revisions` : 'Storyboard recovery found a lineage problem');
    await Promise.all([loadStoryboards(), loadReverseOutline(), loadStoryboardWorkbench()]);
  } catch(error) { toast(error.message); }
}

const incrementalPlanVersion = 'hapa.semantic-distillation-incremental-plan.v1';
const incrementalRunVersion = 'hapa.semantic-distillation-incremental-run.v1';
const incrementalUnitTypes = new Set(['book','part','chapter','scene','beat','span']);
const incrementalReasonLabels = {
  'exact-unit-and-neighborhood-digest-reuse': 'Exact unit and radius-1 neighborhood digests match a replay-verified sealed result.',
  'prior-sealed-result-unavailable': 'No prior sealed result is available for this target unit.',
  'reuse-source-ambiguous': 'More than one possible sealed reuse source exists, so reuse fails closed.',
  'dependency-neighborhood-changed': 'The unit’s radius-1 dependency neighborhood changed: immediate predecessor, successor, or ancestor context may affect its meaning.',
  'unit-content-changed-or-new': 'The target unit is new or its exact content digest changed.',
};

function incrementalRequire(condition, message) {
  if (!condition) throw new Error(`Incremental distillation response rejected: ${message}`);
}
function incrementalDigest(value) { return /^[a-f0-9]{64}$/.test(String(value || '')); }
function incrementalPercent(value, total) { return total > 0 ? Math.round((Number(value || 0) / total) * 1000) / 10 : 0; }
function incrementalFractionPercent(value) { return Math.round(Number(value || 0) * 1000) / 10; }
function incrementalActionLabel(action) { return action === 'reuse' ? 'Reuse sealed result' : 'Recompute semantics'; }
function incrementalReasonLabel(reasonCode) { return incrementalReasonLabels[reasonCode] || `Closed reason code: ${reasonCode}`; }
function incrementalYesNo(value) { return value === true ? 'Yes' : 'No'; }
function incrementalContextLabel(item) { return item ? `${item.unitType} · ${item.title || 'Untitled unit'}` : 'None'; }

function validateIncrementalSummary(summary, {run = false} = {}) {
  incrementalRequire(summary && typeof summary === 'object', 'summary is missing');
  const integerFields = ['eligibleUnitCount','reusedUnitCount','recomputedUnitCount','providerInvocationUpperBound','totalCharacterCount','recomputedCharacterCount'];
  if (run) integerFields.push('providerInvocationCount','candidateCount','quarantinedCandidateCount');
  integerFields.forEach(field => incrementalRequire(Number.isInteger(summary[field]) && summary[field] >= 0, `summary.${field} is invalid`));
  incrementalRequire(summary.reusedUnitCount + summary.recomputedUnitCount === summary.eligibleUnitCount, 'summary unit counts do not reconcile');
  incrementalRequire(summary.providerInvocationUpperBound === summary.recomputedUnitCount, 'provider call upper bound does not match recompute work');
  incrementalRequire(Number.isFinite(summary.boundedWorkFraction) && summary.boundedWorkFraction >= 0 && summary.boundedWorkFraction <= 1, 'summary.boundedWorkFraction is invalid');
  incrementalRequire(summary.dependencyRadius === 1, 'dependency radius is not exactly 1');
  if (run) incrementalRequire(summary.providerInvocationCount === summary.recomputedUnitCount, 'actual provider invocation count does not match recomputed units');
  return summary;
}

function validateIncrementalTargetUnit(target) {
  incrementalRequire(target && typeof target === 'object', 'target unit is missing');
  incrementalRequire(typeof target.unitId === 'string' && target.unitId, 'target unit ID is missing');
  incrementalRequire(incrementalUnitTypes.has(target.unitType), 'target unit type is invalid');
  incrementalRequire(typeof target.title === 'string', 'target unit title is invalid');
  incrementalRequire(Number.isInteger(target.wordCount) && target.wordCount >= 0, 'target unit word count is invalid');
  incrementalRequire(incrementalDigest(target.unitDigest) && incrementalDigest(target.neighborhoodDigest), 'target unit digest is invalid');
  return target;
}

function validateIncrementalPlanForDisplay(plan) {
  incrementalRequire(plan?.schemaVersion === incrementalPlanVersion, `expected ${incrementalPlanVersion}`);
  incrementalRequire(plan.projectId === state.projectId, 'plan project does not match the active project');
  incrementalRequire(typeof plan.planId === 'string' && plan.planId && incrementalDigest(plan.planDigest), 'plan identity is invalid');
  incrementalRequire(typeof plan.targetManuscriptVersionId === 'string' && plan.targetManuscriptVersionId, 'target manuscript version is missing');
  incrementalRequire(plan.baseManuscriptVersionId === null || (typeof plan.baseManuscriptVersionId === 'string' && plan.baseManuscriptVersionId), 'base manuscript version is invalid');
  incrementalRequire(incrementalUnitTypes.has(plan.requestedUnitType), 'requested unit type is invalid');
  const authority = plan.authority || {};
  incrementalRequire(authority.writePerformed === false && authority.providerInvocationPerformed === false, 'preview falsely claims a write or provider invocation');
  incrementalRequire(authority.acceptedHeadMutation === false && authority.canonLayer === 'unchanged', 'preview authority would change canon or the accepted head');
  incrementalRequire(authority.avatarParticipation === 'not-invoked', 'preview falsely claims Avatar participation');
  const summary = validateIncrementalSummary(plan.summary);
  incrementalRequire(Array.isArray(plan.units) && plan.units.length === summary.eligibleUnitCount, 'planned unit rows do not match the summary');
  const allowedReasons = new Set(Object.keys(incrementalReasonLabels));
  plan.units.forEach(item => {
    validateIncrementalTargetUnit(item.targetUnit);
    incrementalRequire(item.action === 'reuse' || item.action === 'recompute', 'planned action is invalid');
    incrementalRequire(allowedReasons.has(item.reasonCode), 'planned reason code is invalid');
    incrementalRequire(item.dependencyNeighborhood?.radius === 1 && incrementalDigest(item.dependencyNeighborhood?.neighborhoodDigest), 'planned radius-1 neighborhood is invalid');
    incrementalRequire(item.action === 'reuse' ? Boolean(item.reuseSource) : item.reuseSource === null, 'planned reuse source contradicts its action');
    if (item.reuseSource) {
      incrementalRequire(item.reuseSource.priorBatchReplayVerified === true, 'reuse source was not replay verified');
      incrementalRequire(typeof item.reuseSource.batchId === 'string' && item.reuseSource.batchId, 'reuse source batch is missing');
    }
  });
  return plan;
}

function validateIncrementalRunForDisplay(run) {
  incrementalRequire(run?.schemaVersion === incrementalRunVersion, `expected ${incrementalRunVersion}`);
  incrementalRequire(run.projectId === state.projectId, 'run project does not match the active project');
  incrementalRequire(typeof run.runId === 'string' && run.runId && incrementalDigest(run.runDigest), 'run identity is invalid');
  incrementalRequire(typeof run.planId === 'string' && run.planId && incrementalDigest(run.planDigest), 'run plan identity is invalid');
  incrementalRequire(typeof run.targetManuscriptVersionId === 'string' && run.targetManuscriptVersionId, 'run target manuscript version is missing');
  incrementalRequire(incrementalUnitTypes.has(run.requestedUnitType), 'run unit type is invalid');
  const authority = run.authority || {};
  incrementalRequire(authority.canonLayer === 'unchanged' && authority.acceptedHeadMutation === false && authority.externalMutation === false, 'run authority would change canon, accepted head, or external state');
  incrementalRequire(authority.avatarParticipation === 'not-invoked', 'run falsely claims Avatar participation');
  const summary = validateIncrementalSummary(run.summary, {run:true});
  incrementalRequire(Array.isArray(run.units) && run.units.length === summary.eligibleUnitCount, 'run unit rows do not match the summary');
  run.units.forEach(item => {
    validateIncrementalTargetUnit(item.targetUnit);
    incrementalRequire(item.action === 'reuse' || item.action === 'recompute', 'run action is invalid');
    incrementalRequire(typeof item.reasonCode === 'string' && item.reasonCode, 'run reason code is missing');
    incrementalRequire(typeof item.batchId === 'string' && item.batchId, 'run batch ID is missing');
    incrementalRequire(Number.isInteger(item.candidateCount) && item.candidateCount >= 0, 'run candidate count is invalid');
    incrementalRequire(Number.isInteger(item.quarantinedCandidateCount) && item.quarantinedCandidateCount >= 0, 'run quarantine count is invalid');
    if (item.action === 'reuse') {
      const lineage = item.reuseLineage || {};
      incrementalRequire(item.providerInvocationPerformed === false && item.semanticRecomputePerformed === false, 'reused unit falsely claims provider or semantic recomputation');
      incrementalRequire(lineage.exactUnitDigestMatch === true && lineage.exactNeighborhoodDigestMatch === true && lineage.priorBatchReplayVerified === true, 'reuse lineage is not exact and replay verified');
      incrementalRequire(lineage.providerInvocationPerformed === false && lineage.semanticRecomputePerformed === false, 'reuse lineage falsely claims provider or semantic recomputation');
      incrementalRequire(typeof lineage.sourceBatchId === 'string' && lineage.sourceBatchId && typeof lineage.targetBatchId === 'string' && lineage.targetBatchId, 'reuse lineage batch identity is missing');
      incrementalRequire(incrementalDigest(lineage.sourceUnitDigest) && incrementalDigest(lineage.sourceNeighborhoodDigest) && incrementalDigest(lineage.targetUnitDigest) && incrementalDigest(lineage.targetNeighborhoodDigest), 'reuse lineage digest is invalid');
      incrementalRequire(incrementalDigest(lineage.sourceProviderResultDigest) && incrementalDigest(lineage.sourceReplayDigest) && incrementalDigest(lineage.lineageDigest), 'reuse provider/replay lineage digest is invalid');
      incrementalRequire(Array.isArray(lineage.candidateMappings) && Array.isArray(lineage.quarantinedCandidateKeys), 'reuse candidate lineage is invalid');
      lineage.candidateMappings.forEach(mapping => incrementalRequire(mapping?.candidateKey && mapping?.sourceRevisionId && mapping?.targetRevisionId, 'reuse candidate mapping is invalid'));
    } else {
      incrementalRequire(item.providerInvocationPerformed === true && item.semanticRecomputePerformed === true && item.reuseLineage === null, 'recomputed unit does not truthfully report provider work');
    }
  });
  incrementalRequire(run.units.filter(item => item.action === 'reuse').length === summary.reusedUnitCount, 'run reused rows do not match the summary');
  incrementalRequire(run.units.filter(item => item.action === 'recompute').length === summary.recomputedUnitCount, 'run recomputed rows do not match the summary');
  incrementalRequire(run.units.reduce((total, item) => total + item.candidateCount, 0) === summary.candidateCount, 'run candidate rows do not match the summary');
  incrementalRequire(run.units.reduce((total, item) => total + item.quarantinedCandidateCount, 0) === summary.quarantinedCandidateCount, 'run quarantine rows do not match the summary');
  return run;
}

function incrementalFact(label, value, {code = false} = {}) {
  return `<div><dt>${esc(label)}</dt><dd>${code ? `<code>${esc(value)}</code>` : esc(value)}</dd></div>`;
}
function incrementalMetric(value, label, detail) {
  return `<div class="incremental-metric" role="listitem"><b>${esc(value)}</b><span>${esc(label)}</span><small>${esc(detail)}</small></div>`;
}
function incrementalIdentityHtml(document, kind) {
  return `<dl class="incremental-identity">${incrementalFact(`${kind} ID`, kind === 'Plan' ? document.planId : document.runId, {code:true})}${kind === 'Run' ? incrementalFact('Plan ID', document.planId, {code:true}) : ''}${incrementalFact('Base manuscript version', document.baseManuscriptVersionId || 'No parent version')}${incrementalFact('Target manuscript version', document.targetManuscriptVersionId)}${incrementalFact('Unit scale', document.requestedUnitType)}${incrementalFact(`${kind} digest`, kind === 'Plan' ? document.planDigest : document.runDigest, {code:true})}</dl>`;
}

function incrementalPlanUnitHtml(item) {
  const target = item.targetUnit; const neighborhood = item.dependencyNeighborhood || {}; const source = item.reuseSource;
  const sourceFacts = source ? `<h5>Replay-verified reuse source</h5><dl class="incremental-facts">${incrementalFact('Source batch', source.batchId, {code:true})}${incrementalFact('Prior batch replay verified', incrementalYesNo(source.priorBatchReplayVerified))}${incrementalFact('Source unit', source.unitId, {code:true})}${incrementalFact('Source unit digest', source.unitDigest, {code:true})}${incrementalFact('Source radius-1 digest', source.neighborhoodDigest, {code:true})}${incrementalFact('Candidates to reseal', formatNumber(source.candidateCount))}${incrementalFact('Prior quarantined candidates', formatNumber(source.quarantinedCandidateCount))}</dl>` : '<p class="incremental-no-lineage">No exact replay-verified reuse source is available; this unit requires fresh provider computation.</p>';
  return `<details class="incremental-unit is-${esc(item.action)}"><summary><span>${esc(incrementalActionLabel(item.action))}</span><strong>${esc(target.title || target.unitId)}</strong><small>${esc(incrementalReasonLabel(item.reasonCode))}</small></summary><div class="incremental-unit-body"><dl class="incremental-facts">${incrementalFact('Target unit', target.unitId, {code:true})}${incrementalFact('Type / size', `${target.unitType} · ${formatNumber(target.wordCount)} words`)}${incrementalFact('Reason code', item.reasonCode, {code:true})}${incrementalFact('Unit digest', target.unitDigest, {code:true})}${incrementalFact('Radius-1 neighborhood digest', target.neighborhoodDigest, {code:true})}${incrementalFact('Predecessor', incrementalContextLabel(neighborhood.predecessor))}${incrementalFact('Current unit context', incrementalContextLabel(neighborhood.unit))}${incrementalFact('Successor', incrementalContextLabel(neighborhood.successor))}${incrementalFact('Ancestor context', `${formatNumber((neighborhood.ancestorContext || []).length)} structural ancestor${(neighborhood.ancestorContext || []).length === 1 ? '' : 's'}`)}</dl>${sourceFacts}</div></details>`;
}

function incrementalReuseLineageHtml(lineage) {
  const mappings = lineage.candidateMappings.length ? `<details class="incremental-mappings"><summary>${formatNumber(lineage.candidateMappings.length)} candidate reseal mapping${lineage.candidateMappings.length === 1 ? '' : 's'}</summary><ul>${lineage.candidateMappings.map(mapping => `<li><code>${esc(mapping.candidateKey)}</code><span>${esc(mapping.sourceRevisionId)} → ${esc(mapping.targetRevisionId)}</span></li>`).join('')}</ul></details>` : '<p class="incremental-no-lineage">No candidate mappings were resealed from this source batch.</p>';
  const quarantined = lineage.quarantinedCandidateKeys.length ? `<p class="incremental-quarantine"><strong>Quarantined candidate keys:</strong> ${lineage.quarantinedCandidateKeys.map(key => `<code>${esc(key)}</code>`).join(' ')}</p>` : '<p class="incremental-no-lineage">No quarantined candidate keys were carried into the resealed batch.</p>';
  return `<section class="incremental-lineage"><h5>Exact reuse lineage</h5><dl class="incremental-facts">${incrementalFact('Source batch', lineage.sourceBatchId, {code:true})}${incrementalFact('Target batch', lineage.targetBatchId, {code:true})}${incrementalFact('Source manuscript / unit', `${lineage.sourceManuscriptVersionId} · ${lineage.sourceHierarchyUnitId}`)}${incrementalFact('Target manuscript / unit', `${lineage.targetManuscriptVersionId} · ${lineage.targetHierarchyUnitId}`)}${incrementalFact('Exact unit digest match', incrementalYesNo(lineage.exactUnitDigestMatch))}${incrementalFact('Exact radius-1 digest match', incrementalYesNo(lineage.exactNeighborhoodDigestMatch))}${incrementalFact('Prior batch replay verified', incrementalYesNo(lineage.priorBatchReplayVerified))}${incrementalFact('Provider invocation performed', incrementalYesNo(lineage.providerInvocationPerformed))}${incrementalFact('Semantic recompute performed', incrementalYesNo(lineage.semanticRecomputePerformed))}${incrementalFact('Source unit digest', lineage.sourceUnitDigest, {code:true})}${incrementalFact('Target unit digest', lineage.targetUnitDigest, {code:true})}${incrementalFact('Source radius-1 digest', lineage.sourceNeighborhoodDigest, {code:true})}${incrementalFact('Target radius-1 digest', lineage.targetNeighborhoodDigest, {code:true})}${incrementalFact('Source provider-result digest', lineage.sourceProviderResultDigest, {code:true})}${incrementalFact('Source replay digest', lineage.sourceReplayDigest, {code:true})}${incrementalFact('Lineage digest', lineage.lineageDigest, {code:true})}</dl>${mappings}${quarantined}</section>`;
}

function incrementalRunUnitHtml(item) {
  const target = item.targetUnit;
  const lineage = item.action === 'reuse'
    ? incrementalReuseLineageHtml(item.reuseLineage)
    : '<section class="incremental-lineage is-recompute"><h5>Fresh provider computation</h5><p>Provider invocation performed: <strong>Yes</strong>. Semantic recompute performed: <strong>Yes</strong>. Reuse lineage: <strong>None</strong>.</p></section>';
  return `<details class="incremental-unit is-${esc(item.action)}"><summary><span>${esc(incrementalActionLabel(item.action))}</span><strong>${esc(target.title || target.unitId)}</strong><small>${esc(incrementalReasonLabel(item.reasonCode))}</small></summary><div class="incremental-unit-body"><dl class="incremental-facts">${incrementalFact('Target unit', target.unitId, {code:true})}${incrementalFact('Type / size', `${target.unitType} · ${formatNumber(target.wordCount)} words`)}${incrementalFact('Batch', item.batchId, {code:true})}${incrementalFact('Candidates', formatNumber(item.candidateCount))}${incrementalFact('Quarantined candidates', formatNumber(item.quarantinedCandidateCount))}${incrementalFact('Provider invocation performed', incrementalYesNo(item.providerInvocationPerformed))}${incrementalFact('Semantic recompute performed', incrementalYesNo(item.semanticRecomputePerformed))}${incrementalFact('Reason code', item.reasonCode, {code:true})}</dl>${lineage}</div></details>`;
}

function renderIncrementalDistillationPlan(plan) {
  const summary = plan.summary; const reusedPercent = incrementalPercent(summary.reusedUnitCount, summary.eligibleUnitCount); const recomputedPercent = incrementalPercent(summary.recomputedUnitCount, summary.eligibleUnitCount); const boundedPercent = incrementalFractionPercent(summary.boundedWorkFraction);
  $('#incremental-distillation-result').innerHTML = `<span class="truth-label">READ-ONLY PREVIEW · CANDIDATE LAYER · CANON UNCHANGED</span><div class="incremental-summary" role="list" aria-label="Incremental distillation plan summary">${incrementalMetric(formatNumber(summary.eligibleUnitCount), 'Eligible units', `${esc(plan.requestedUnitType)} scale`)}${incrementalMetric(formatNumber(summary.reusedUnitCount), 'Provider calls avoided', `${reusedPercent}% · Reuse sealed result`)}${incrementalMetric(formatNumber(summary.providerInvocationUpperBound), 'Provider calls required', `${recomputedPercent}% · Recompute semantics`)}${incrementalMetric(`${boundedPercent}%`, 'Bounded work', `${formatNumber(summary.recomputedCharacterCount)} of ${formatNumber(summary.totalCharacterCount)} characters`)}</div><div class="incremental-radius-note"><strong>Radius-1 dependency rule</strong><p>Reuse requires both the exact unit digest and its immediate dependency neighborhood digest to match a replay-verified sealed result. A changed unit, predecessor, successor, or ancestor context forces bounded recomputation for the affected radius-1 neighborhood.</p></div>${incrementalIdentityHtml(plan, 'Plan')}<div class="incremental-unit-list" aria-label="Planned units in source order">${plan.units.map(incrementalPlanUnitHtml).join('') || '<div class="empty-state">No eligible units were returned for this immutable target.</div>'}</div><p class="incremental-authority"><strong>Preview authority:</strong> write performed No · provider invocation performed No · accepted-head mutation No · Avatar participation not-invoked. New current-version candidate revisions, if run, return to pending human review.</p>`;
}

function renderIncrementalDistillationRun(run, sourceLabel = 'Completed explicit run') {
  const summary = run.summary; const reusedPercent = incrementalPercent(summary.reusedUnitCount, summary.eligibleUnitCount); const recomputedPercent = incrementalPercent(summary.recomputedUnitCount, summary.eligibleUnitCount);
  $('#incremental-distillation-result').innerHTML = `<span class="truth-label">${esc(sourceLabel.toUpperCase())} · CANDIDATE LAYER · CANON UNCHANGED</span><div class="incremental-summary is-run" role="list" aria-label="Incremental distillation run summary">${incrementalMetric(formatNumber(summary.reusedUnitCount), 'Sealed results reused', `${reusedPercent}% · no provider invocation`)}${incrementalMetric(formatNumber(summary.recomputedUnitCount), 'Semantics recomputed', `${recomputedPercent}% of eligible units`)}${incrementalMetric(formatNumber(summary.providerInvocationCount), 'Provider invocations', `${formatNumber(summary.providerInvocationUpperBound)} planned upper bound`)}${incrementalMetric(formatNumber(summary.candidateCount), 'Candidate revisions', `${formatNumber(summary.quarantinedCandidateCount)} quarantined`)}</div>${incrementalIdentityHtml(run, 'Run')}<div class="incremental-unit-list" aria-label="Incremental run outcomes in source order">${run.units.map(incrementalRunUnitHtml).join('')}</div><p class="incremental-authority"><strong>Candidate layer · canon unchanged.</strong> Accepted-head mutation No · external mutation No · Avatar participation ${esc(run.authority.avatarParticipation)}. Provider participation is reported per unit and by the sealed invocation count; no raw provider result is exposed here. Prior human review decisions were not transferred.</p>`;
}

function setIncrementalDistillationStatus(message, tone = 'pending') {
  const node = $('#incremental-distillation-status');
  if (!node) return;
  node.textContent = message;
  node.className = `status-dot incremental-distillation-status is-${tone}${tone === 'pending' ? ' amber' : ''}`;
}
function renderIncrementalDistillationReadiness(ready = state.readiness?.operations?.semanticDistillation?.available === true, operation = state.readiness?.operations?.semanticDistillation) {
  const hasProject = Boolean(state.projectId); const hasPlan = state.incrementalDistillationPlan?.projectId === state.projectId; const hasRun = Boolean(state.incrementalDistillationRunId);
  const planButton = $('#incremental-plan-button'); const runButton = $('#incremental-run-button'); const statusButton = $('#incremental-status-button'); const replayButton = $('#incremental-replay-button'); const recoverButton = $('#incremental-recover-button');
  if (planButton) planButton.disabled = !hasProject || state.incrementalDistillationBusy;
  if (runButton) {
    runButton.disabled = !hasProject || !hasPlan || !ready || state.incrementalDistillationBusy;
    runButton.title = !ready ? 'Verify a production provider for semantic distillation first.' : !hasPlan ? 'Preview and inspect the immutable incremental plan first.' : 'Explicitly append one atomic incremental candidate-layer run.';
  }
  if (statusButton) statusButton.disabled = !hasProject || !hasRun || state.incrementalDistillationBusy;
  if (replayButton) replayButton.disabled = !hasProject || !hasRun || state.incrementalDistillationBusy;
  if (recoverButton) recoverButton.disabled = !hasProject || state.incrementalDistillationBusy;
  const note = $('#incremental-provider-note');
  if (note) note.textContent = !hasProject
    ? 'Create or choose a writing project before previewing incremental work.'
    : ready
      ? hasPlan ? 'Verified semantic provider ready. The plan is still read-only; only the separate Run button performs provider work.' : 'Verified semantic provider ready. Preview remains read-only, and no run occurs until the separate Run button is activated.'
      : operation?.state === 'degraded' ? 'The selected semantic provider must be re-verified before the explicit run. Read-only preview remains available.' : 'A current semantic-distillation provider verification is required before the explicit run. Read-only preview remains available.';
}

function resetIncrementalDistillationSurface() {
  state.incrementalDistillationPlan = null; state.incrementalDistillationRun = null; state.incrementalDistillationRunId = null; state.incrementalDistillationBusy = false;
  const result = $('#incremental-distillation-result');
  if (result) { result.setAttribute('aria-busy', 'false'); result.innerHTML = '<div class="empty-state">Preview the current immutable target and its parent version to see exact reuse and recomputation work. The preview performs no write or provider invocation.</div>'; }
  const integrity = $('#incremental-integrity-note');
  if (integrity) integrity.textContent = 'Status, replay, and recovery are body-free integrity views. Replay and recovery perform no write.';
  setIncrementalDistillationStatus('Read-only plan not loaded');
  renderIncrementalDistillationReadiness();
}
function invalidateIncrementalDistillationPlan() {
  state.incrementalDistillationPlan = null;
  $('#incremental-distillation-result').innerHTML = '<div class="empty-state">The unit scale changed. Preview the immutable target again before any explicit run.</div>';
  setIncrementalDistillationStatus('Plan settings changed');
  renderIncrementalDistillationReadiness();
}

async function loadIncrementalDistillationPlan() {
  if (!state.projectId) return toast('Choose a project first');
  const button = $('#incremental-plan-button'); const label = button.textContent; const result = $('#incremental-distillation-result'); const unitType = $('#incremental-unit-type').value || 'scene';
  state.incrementalDistillationBusy = true; button.textContent = 'Loading read-only plan…'; result.setAttribute('aria-busy', 'true'); setIncrementalDistillationStatus('Loading read-only plan'); renderIncrementalDistillationReadiness();
  try {
    const plan = validateIncrementalPlanForDisplay(await api(`/v1/projects/${state.projectId}/semantic-distillation-incremental-plan?unitType=${encodeURIComponent(unitType)}`, {method:'GET', cache:'no-store'}));
    state.incrementalDistillationPlan = plan; state.incrementalDistillationRun = null; state.incrementalDistillationRunId = null;
    renderIncrementalDistillationPlan(plan);
    setIncrementalDistillationStatus(`${formatNumber(plan.summary.reusedUnitCount)} reuse · ${formatNumber(plan.summary.recomputedUnitCount)} recompute`, 'ready');
    $('#incremental-integrity-note').textContent = 'Plan loaded without a write or provider invocation. Inspect every unit, then use the separate explicit Run action if the provider gate is ready.';
    focusSoon(result);
  } catch(error) {
    state.incrementalDistillationPlan = null;
    result.innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    setIncrementalDistillationStatus('Plan unavailable', 'error'); toast(error.message);
  } finally {
    state.incrementalDistillationBusy = false; button.textContent = label; result.setAttribute('aria-busy', 'false'); renderIncrementalDistillationReadiness();
  }
}

async function refreshIncrementalDistillationDependents(run) {
  await Promise.all([loadSemanticPlan(), loadSemanticQueue({manuscriptVersionId:run.targetManuscriptVersionId}), loadCardAnswerCoverage({manuscriptVersionId:run.targetManuscriptVersionId}), loadStoryboards(), loadReverseOutline(), loadStoryboardGenerationInputs(), loadCausalityGraphs(), loadEvents()]);
  const unitCount = new Set(run.units.map(item => item.targetUnit.unitId)).size;
  $('#incremental-integrity-note').textContent = `Refreshed semantic candidates, Card Answer coverage, Storyboard artifacts and eligible inputs, causality, and Experience for target ${run.targetManuscriptVersionId} across ${formatNumber(unitCount)} unit${unitCount === 1 ? '' : 's'}. New candidate revisions are pending human review; canon and the accepted head remain unchanged.`;
}

async function runIncrementalDistillation() {
  const plan = state.incrementalDistillationPlan;
  if (!state.projectId || plan?.projectId !== state.projectId) return toast('Preview the active project’s incremental plan first');
  if (state.readiness?.operations?.semanticDistillation?.available !== true) return toast('Verify the semantic-distillation provider before running');
  const button = $('#incremental-run-button'); const label = button.textContent; const result = $('#incremental-distillation-result');
  state.incrementalDistillationBusy = true; button.textContent = 'Running explicit incremental work…'; result.setAttribute('aria-busy', 'true'); setIncrementalDistillationStatus('Explicit run in progress'); renderIncrementalDistillationReadiness();
  const body = {manuscriptVersionId:plan.targetManuscriptVersionId, unitType:plan.requestedUnitType};
  if (plan.baseManuscriptVersionId) body.baseManuscriptVersionId = plan.baseManuscriptVersionId;
  try {
    const run = validateIncrementalRunForDisplay(await api(`/v1/projects/${state.projectId}/semantic-distillation-incremental-runs`, {method:'POST', body:JSON.stringify(body)}));
    incrementalRequire(run.planId === plan.planId && run.planDigest === plan.planDigest, 'completed run does not match the previewed plan');
    state.incrementalDistillationRun = run; state.incrementalDistillationRunId = run.runId;
    renderIncrementalDistillationRun(run);
    setIncrementalDistillationStatus('Explicit run completed', 'ready');
    $('#incremental-integrity-note').textContent = 'Run sealed. Refreshing current semantic, Card Answer, Storyboard, causality, and Experience projections…';
    await refreshIncrementalDistillationDependents(run);
    toast(`${formatNumber(run.summary.reusedUnitCount)} sealed units reused · ${formatNumber(run.summary.providerInvocationCount)} provider call${run.summary.providerInvocationCount === 1 ? '' : 's'} · candidate layer only`);
    focusSoon(result);
  } catch(error) {
    setIncrementalDistillationStatus('Explicit run failed', 'error'); toast(error.message);
  } finally {
    state.incrementalDistillationBusy = false; button.textContent = label; result.setAttribute('aria-busy', 'false'); renderIncrementalDistillationReadiness();
  }
}

async function loadIncrementalDistillationRunStatus() {
  if (!state.projectId || !state.incrementalDistillationRunId) return toast('Complete an incremental run before loading its status');
  const button = $('#incremental-status-button'); const label = button.textContent; const result = $('#incremental-distillation-result');
  state.incrementalDistillationBusy = true; button.textContent = 'Loading body-free status…'; result.setAttribute('aria-busy', 'true'); renderIncrementalDistillationReadiness();
  try {
    const status = await api(`/v1/projects/${state.projectId}/semantic-distillation-incremental-runs/${encodeURIComponent(state.incrementalDistillationRunId)}`, {method:'GET', cache:'no-store'});
    incrementalRequire(status?.canonLayer === 'unchanged' && status.acceptedHeadMutationPerformed === false, 'stored status authority is invalid');
    const run = validateIncrementalRunForDisplay(status.run);
    state.incrementalDistillationRun = run; state.incrementalDistillationRunId = run.runId;
    renderIncrementalDistillationRun(run, 'Stored body-free run status');
    setIncrementalDistillationStatus('Stored run status loaded', 'ready');
    $('#incremental-integrity-note').textContent = `Stored run ${run.runId} loaded by ID with sealed digest ${run.runDigest}. No manuscript text or raw provider result was returned.`;
    focusSoon(result);
  } catch(error) { setIncrementalDistillationStatus('Run status unavailable', 'error'); toast(error.message); }
  finally { state.incrementalDistillationBusy = false; button.textContent = label; result.setAttribute('aria-busy', 'false'); renderIncrementalDistillationReadiness(); }
}

async function replayIncrementalDistillationRun() {
  if (!state.projectId || !state.incrementalDistillationRunId) return toast('Complete an incremental run before replay verification');
  const button = $('#incremental-replay-button'); const label = button.textContent;
  state.incrementalDistillationBusy = true; button.textContent = 'Verifying sealed replay…'; renderIncrementalDistillationReadiness();
  try {
    const replay = await api(`/v1/projects/${state.projectId}/semantic-distillation-incremental-runs/${encodeURIComponent(state.incrementalDistillationRunId)}/replay`, {method:'POST', body:'{}'});
    incrementalRequire(replay.valid === true && replay.writePerformed === false && replay.canonLayer === 'unchanged' && replay.acceptedHeadMutationPerformed === false, 'replay did not preserve its read-only authority');
    incrementalRequire(replay.runId === state.incrementalDistillationRunId && incrementalDigest(replay.runDigest) && incrementalDigest(replay.planDigest), 'replay identity is invalid');
    $('#incremental-integrity-note').textContent = `Replay verified ${formatNumber(replay.reusedUnitCount)} reused and ${formatNumber(replay.recomputedUnitCount)} recomputed units with ${formatNumber(replay.providerInvocationCount)} recorded provider invocations. Replay performed no write; canon and the accepted head remain unchanged.`;
    setIncrementalDistillationStatus('Run replay verified', 'ready'); toast('Incremental run replay matched its sealed plan, batches, and lineage');
  } catch(error) { setIncrementalDistillationStatus('Run replay failed', 'error'); toast(error.message); }
  finally { state.incrementalDistillationBusy = false; button.textContent = label; renderIncrementalDistillationReadiness(); }
}

async function recoverIncrementalDistillationRuns() {
  if (!state.projectId) return toast('Choose a project first');
  const button = $('#incremental-recover-button'); const label = button.textContent;
  state.incrementalDistillationBusy = true; button.textContent = 'Verifying all incremental lineage…'; renderIncrementalDistillationReadiness();
  try {
    const recovery = await api(`/v1/projects/${state.projectId}/semantic-distillation-incremental-runs/recover`, {method:'POST', body:'{}'});
    incrementalRequire(recovery.valid === true && recovery.writePerformed === false && recovery.canonLayer === 'unchanged' && recovery.acceptedHeadMutationPerformed === false, 'recovery did not preserve its read-only authority');
    $('#incremental-integrity-note').textContent = `Verified ${formatNumber(recovery.runCount)} incremental run${recovery.runCount === 1 ? '' : 's'}, ${formatNumber(recovery.reusedUnitCount)} reused units, and ${formatNumber(recovery.recomputedUnitCount)} recomputed units. Recovery performed no write; canon and the accepted head remain unchanged.`;
    setIncrementalDistillationStatus('Incremental lineage verified', 'ready'); toast(`Incremental lineage verified · ${formatNumber(recovery.runCount)} run${recovery.runCount === 1 ? '' : 's'}`);
  } catch(error) { setIncrementalDistillationStatus('Incremental recovery failed', 'error'); toast(error.message); }
  finally { state.incrementalDistillationBusy = false; button.textContent = label; renderIncrementalDistillationReadiness(); }
}

async function loadSemanticPlan() {
  if (!state.projectId) return;
  try {
    const unitType = $('#semantic-unit-type')?.value || 'scene';
    const select = $('#semantic-unit-select'); const prior = select.value;
    state.distillationPlan = await api(`/v1/projects/${state.projectId}/semantic-distillation-plan?unitType=${encodeURIComponent(unitType)}`);
    select.innerHTML = state.distillationPlan.units.length ? state.distillationPlan.units.map(unit => `<option value="${esc(unit.unitId)}">${esc(unit.type)} · ${esc(unit.title)} · ${formatNumber(unit.wordCount)} words</option>`).join('') : '<option value="">No bounded units available</option>';
    if (state.distillationPlan.units.some(unit => unit.unitId === prior)) select.value = prior;
    $('#semantic-plan-note').textContent = `${formatNumber(state.distillationPlan.eligibleUnitCount)} bounded unit${state.distillationPlan.eligibleUnitCount === 1 ? '' : 's'} · maximum ${formatNumber(state.distillationPlan.maximumSourceCharactersPerInvocation)} characters each · one verified provider call per selected unit · no fallback.`;
  } catch(error) {
    state.distillationPlan = null;
    $('#semantic-unit-select').innerHTML = '<option value="">Import writing to plan units</option>';
    $('#semantic-plan-note').textContent = error.message;
  }
  renderSemanticReadiness();
}
async function loadSemanticQueue(options = {}) {
  if (!state.projectId) return;
  try {
    const kind = $('#semantic-kind-filter')?.value || '';
    const query = ['history=1'];
    if (kind) query.push(`kind=${encodeURIComponent(kind)}`);
    if (options?.manuscriptVersionId) query.push(`version=${encodeURIComponent(options.manuscriptVersionId)}`);
    state.semanticQueue = await api(`/v1/projects/${state.projectId}/semantic-candidates?${query.join('&')}`);
    renderSemanticQueue();
  } catch(error) {
    state.semanticQueue = null;
    $('#semantic-queue').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
  }
}
async function loadSemanticDistillation() { await Promise.all([loadSemanticPlan(), loadSemanticQueue()]); }
function renderSemanticQueue() {
  const queue = state.semanticQueue; const items = queue?.items || []; const counts = queue?.counts || {};
  $('#semantic-summary').innerHTML = `<div><b>${formatNumber(counts.total)}</b><span>Current candidates</span></div><div><b>${formatNumber(counts.byReviewStatus?.['pending-human-review'])}</b><span>Awaiting review</span></div><div><b>${formatNumber(counts.byEvidenceStatus?.conflicting)}</b><span>Conflicting</span></div><div><b>0</b><span>Canon writes</span></div>`;
  $('#semantic-queue').innerHTML = items.length ? items.map(item => {
    const review = item.review || {}; const evidence = item.evidence || []; const counter = item.counterevidence || []; const provider = item.provenance?.provider || {}; const model = item.provenance?.model || {};
    const latest = review.latestDecision; const scope = item.scopeAnchor || {};
    return `<article class="semantic-candidate" tabindex="-1" data-revision="${esc(item.revisionId)}" data-batch="${esc(item.batchId || '')}"><div class="candidate-head"><span class="truth-label">${esc(item.semanticKind)} · ${esc(item.status)} · ${Math.round(Number(item.confidence || 0) * 100)}%</span><strong>${esc(review.status || 'pending-human-review')}</strong></div><h3>${esc(item.statement)}</h3><p class="candidate-relation">${esc(item.subject?.label || '')} · ${esc(item.predicate)}${item.object?.label ? ` · ${esc(item.object.label)}` : ''}</p><blockquote>${esc(scope.quote || '')}<small>inspection scope · ${formatNumber(scope.manuscriptStartOffset)}–${formatNumber(scope.manuscriptEndOffset)}</small></blockquote>${evidence.map(anchor => `<blockquote>${esc(anchor.quote)}<small>supporting evidence · ${formatNumber(anchor.manuscriptStartOffset)}–${formatNumber(anchor.manuscriptEndOffset)}</small></blockquote>`).join('')}${counter.map(anchor => `<blockquote class="counter">${esc(anchor.quote)}<small>counterevidence · ${formatNumber(anchor.manuscriptStartOffset)}–${formatNumber(anchor.manuscriptEndOffset)}</small></blockquote>`).join('')}${item.evidenceGap ? `<p class="evidence-gap"><strong>Evidence gap:</strong> ${esc(item.evidenceGap)}</p>` : ''}${latest ? `<p class="review-history"><strong>Latest review:</strong> ${esc(latest.decision)} — ${esc(latest.rationale)}<small>${formatNumber(review.decisionCount)} append-only decision${review.decisionCount === 1 ? '' : 's'}</small></p>` : ''}<p class="fine-print">${esc(provider.id || 'provider')} ${esc(provider.version || '')} · ${esc(model.id || 'model')} ${esc(model.version || '')} · candidate only, not canon</p><div class="semantic-review"><label><span>Review rationale</span><input class="semantic-rationale" placeholder="What in the cited source warrants this decision?"></label><div class="button-row"><button class="secondary compact" type="button" data-review="confirm-candidate">Confirm as candidate</button><button class="ghost compact" type="button" data-review="defer">Defer</button><button class="ghost compact" type="button" data-review="needs-revision">Needs revision</button><button class="ghost compact" type="button" data-review="reject">Reject</button><button class="ghost compact replay-button" data-replay type="button">Verify batch replay</button></div></div></article>`;
  }).join('') : '<div class="empty-state">No provider-backed semantic candidates are waiting in this view.</div>';
  $$('.semantic-candidate [data-review]').forEach(button => button.addEventListener('click', () => reviewSemanticCandidate(button)));
  $$('.semantic-candidate [data-replay]').forEach(button => button.addEventListener('click', () => replaySemanticBatch(button)));
}
async function runSemanticDistillation() {
  if (!state.projectId) return toast('Choose a project first');
  const unitId = $('#semantic-unit-select').value; if (!unitId) return toast('Choose a bounded manuscript unit');
  const button = $('#semantic-run-button'); const label = button.textContent; button.disabled = true; button.textContent = 'Distilling with verified provider…';
  try {
    const run = await api(`/v1/projects/${state.projectId}/semantic-distillations`, {method:'POST', body:JSON.stringify({hierarchyUnitId:unitId, unitType:state.distillationPlan?.requestedUnitType || 'scene'})});
    toast(`${formatNumber(run.candidateCount)} cited semantic candidate${run.candidateCount === 1 ? '' : 's'} added for human review`);
    $('#semantic-integrity-note').textContent = `${run.providerParticipation?.providerId || 'Verified provider'} / ${run.providerParticipation?.modelId || 'model'} participated. Avatar participation: ${run.avatarParticipation || 'not invoked'}. Canon and manuscript remained unchanged.`;
    await loadSemanticQueue(); await loadEvents();
  } catch(error) { toast(error.message); }
  finally { button.textContent = label; renderSemanticReadiness(); }
}
async function reviewSemanticCandidate(button) {
  const card = button.closest('.semantic-candidate'); const input = $('.semantic-rationale', card); const rationale = input.value.trim();
  if (!rationale) { input.focus(); return toast('Add a short rationale before deciding'); }
  const item = (state.semanticQueue?.items || []).find(candidate => candidate.revisionId === card.dataset.revision);
  const expectedDecisionId = item?.review?.latestDecision?.decisionId || null;
  button.disabled = true;
  try {
    await api(`/v1/projects/${state.projectId}/semantic-candidates/${encodeURIComponent(card.dataset.revision)}/review`, {method:'POST', body:JSON.stringify({decision:button.dataset.review, rationale, expectedDecisionId})});
    toast('Review decision appended · canon remains unchanged');
    await loadSemanticQueue(); await loadEvents();
    focusSoon($$('.semantic-candidate').find(candidate => candidate.dataset.revision === card.dataset.revision));
  } catch(error) { toast(error.message); button.disabled = false; }
}
async function replaySemanticBatch(button) {
  const card = button.closest('.semantic-candidate'); const batchId = card?.dataset.batch;
  if (!batchId) return toast('This candidate does not expose a batch identity');
  const label = button.textContent; button.disabled = true; button.textContent = 'Checking replay…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/semantic-distillation-batches/${encodeURIComponent(batchId)}/replay`, {method:'POST', body:'{}'});
    $('#semantic-integrity-note').textContent = `Replay verified ${formatNumber(result.candidateCount)} candidates and ${formatNumber(result.sourceSpanCount)} exact source spans. No write was performed; canon remains ${result.canonLayer}.`;
    toast('Batch replay matched its sealed evidence and digests');
  } catch(error) { toast(error.message); }
  finally { button.disabled = false; button.textContent = label; }
}
async function recoverSemanticDistillation() {
  if (!state.projectId) return;
  try {
    const result = await api(`/v1/projects/${state.projectId}/semantic-distillations/recover`, {method:'POST', body:'{}'});
    $('#semantic-integrity-note').textContent = `${result.valid ? 'Stored lineage verified' : 'Stored lineage needs attention'} · ${formatNumber(result.batchCount)} batches · ${formatNumber(result.candidateCount)} candidates · ${formatNumber(result.reviewDecisionCount)} review decisions · no writes performed.`;
    toast(`Semantic lineage verified · ${formatNumber(result.batchCount)} batches · ${formatNumber(result.candidateCount)} candidates`);
  } catch(error) { toast(error.message); }
}

const SEMANTIC_REVIEW_MUTATION_FLAGS = ['storyObjectMutationPerformed','semanticSourceMutationPerformed','cardAnswerMutationPerformed','canonMutationPerformed','acceptedHeadMutationPerformed','externalMutationPerformed'];
function semanticReviewRequire(condition, message) { if (!condition) throw new Error(`Semantic review verification failed: ${message}`); }
function verifySemanticReviewAuthority(authority, path = 'authority') {
  semanticReviewRequire(authority && authority.layer === 'semantic-candidate-review', `${path}.layer is not the candidate-review layer`);
  semanticReviewRequire(authority.humanDecisionRequired === true, `${path} did not preserve human authority`);
  semanticReviewRequire(authority.candidateHistoryPreserved === true, `${path} did not preserve candidate history`);
  SEMANTIC_REVIEW_MUTATION_FLAGS.forEach(flag => semanticReviewRequire(authority[flag] === false, `${path}.${flag} must remain false`));
}
function verifySemanticReviewProjection(projection) {
  semanticReviewRequire(projection?.schemaVersion === 'hapa.semantic-review-projection.v1', 'projection schemaVersion is unsupported');
  semanticReviewRequire(projection.projectId === state.projectId, 'projection belongs to another project');
  semanticReviewRequire(/^[a-f0-9]{64}$/.test(String(projection.projectionDigest || '')), 'projectionDigest is missing or malformed');
  semanticReviewRequire(Array.isArray(projection.items), 'items must be an array');
  semanticReviewRequire(projection.reviewHead && Object.hasOwn(projection.reviewHead, 'reviewId') && Object.hasOwn(projection.reviewHead, 'recordDigest'), 'review head is incomplete');
  verifySemanticReviewAuthority(projection.authority);
  projection.items.forEach((item, index) => {
    semanticReviewRequire(item.projectId === projection.projectId, `items[${index}] belongs to another project`);
    semanticReviewRequire(['story-object','relationship','card-answer'].includes(item.candidateClass), `items[${index}] has an unsupported candidate class`);
    semanticReviewRequire(/^[a-f0-9]{64}$/.test(String(item.revisionDigest || '')), `items[${index}] has no exact revision digest`);
    semanticReviewRequire(Array.isArray(item.sourceBindings) && item.sourceBindings.length > 0, `items[${index}] has no source bindings`);
    semanticReviewRequire(Array.isArray(item.sourceAnchorDigests) && item.sourceAnchorDigests.every(digest => /^[a-f0-9]{64}$/.test(String(digest))), `items[${index}] has malformed source-anchor digests`);
    semanticReviewRequire(item.review?.canonStatus === 'not-canon' && item.review?.canonMutationPerformed === false, `items[${index}] crossed the canon boundary`);
    verifySemanticReviewAuthority(item.authority, `items[${index}].authority`);
    item.sourceBindings.forEach((binding, bindingIndex) => {
      semanticReviewRequire(binding.projectId === projection.projectId, `items[${index}].sourceBindings[${bindingIndex}] belongs to another project`);
      if (binding.bindingStatus === 'exact-manuscript-version') semanticReviewRequire(Boolean(binding.manuscriptVersionId && binding.manuscriptDigest), `items[${index}].sourceBindings[${bindingIndex}] lost its exact version binding`);
    });
  });
  const serialized = JSON.stringify(projection);
  semanticReviewRequire(!serialized.includes('/Users/') && !serialized.includes('file://'), 'projection exposed a private custody path');
  return projection;
}
function semanticReviewFilters() {
  const candidateClass = $('#semantic-review-class-filter')?.value || '';
  const exactType = $('#semantic-review-type-filter')?.value || '';
  const reviewStatus = $('#semantic-review-status-filter')?.value || '';
  const query = new URLSearchParams();
  if (candidateClass) query.set('candidateClass', candidateClass);
  if (reviewStatus) query.set('reviewStatus', reviewStatus);
  if ($('#semantic-review-current-only')?.checked) query.set('currentVersionOnly', 'true');
  if (candidateClass === 'story-object' && exactType) query.set('storyObjectType', exactType);
  if (candidateClass === 'relationship' && exactType) query.set('relationshipType', exactType);
  return query.toString();
}
function renderSemanticReviewTypeFilter() {
  const select = $('#semantic-review-type-filter'); if (!select) return;
  const candidateClass = $('#semantic-review-class-filter')?.value || '';
  const prior = select.value;
  const types = candidateClass === 'story-object' ? state.semanticReviewTypeOptions.storyObjectTypes : candidateClass === 'relationship' ? state.semanticReviewTypeOptions.relationshipTypes : [];
  const noun = candidateClass === 'story-object' ? 'Story Object types' : candidateClass === 'relationship' ? 'relationship types' : 'exact types';
  select.innerHTML = `<option value="">All ${esc(noun)}</option>${types.map(type => `<option value="${esc(type)}">${esc(type)}</option>`).join('')}`;
  select.disabled = !['story-object','relationship'].includes(candidateClass);
  if (types.includes(prior)) select.value = prior;
}
function semanticReviewCandidateDescriptor(item) {
  const details = item.details || {};
  if (item.candidateClass === 'story-object') return `${details.storyObjectType || 'Story Object'} · ${details.label || item.candidateId}`;
  if (item.candidateClass === 'relationship') return `${details.sourceLabel || 'Unknown source'} · ${details.relationshipType || 'relationship'} · ${details.targetLabel || 'Unknown target'}`;
  return `${details.cardId || 'Card'} · ${details.status || 'answer candidate'}`;
}
function semanticReviewDefaultOutputLabel(item) {
  if (!item) return '';
  if (item.candidateClass === 'story-object') return item.details?.label || '';
  if (item.candidateClass === 'relationship') return item.details?.relationshipType || '';
  return '';
}
function semanticReviewSelectedItems() {
  const items = state.semanticReviewProjection?.items || [];
  return state.semanticReviewSelection.map(revisionId => items.find(item => item.revisionId === revisionId)).filter(Boolean);
}
function renderSemanticReviewWorkbench() {
  const projection = state.semanticReviewProjection;
  const queue = $('#semantic-review-workbench-queue');
  const status = $('#semantic-review-workbench-status');
  if (!projection) {
    status.textContent = state.projectId ? 'Candidate projection unavailable' : 'Choose a Studio first';
    status.className = 'status-dot amber';
    queue.innerHTML = '<div class="empty-state">Create or choose a writing Studio to review semantic candidates.</div>';
    syncSemanticReviewDecisionForm();
    return;
  }
  renderSemanticReviewTypeFilter();
  const counts = projection.counts || {}; const pending = Number(counts.byReviewStatus?.['pending-human-review'] || 0); const reviewed = Number(counts.total || 0) - pending;
  $('#semantic-review-workbench-summary').innerHTML = `<div><b>${formatNumber(counts.total)}</b><span>Candidates in view</span></div><div><b>${formatNumber(pending)}</b><span>Pending</span></div><div><b>${formatNumber(reviewed)}</b><span>Reviewed</span></div><div><b>0</b><span>Canon writes</span></div>`;
  status.textContent = `${formatNumber(counts.total)} exact revisions · ${formatNumber(projection.reviewCount)} appended reviews`;
  status.className = `status-dot ${counts.total ? '' : 'amber'}`;
  queue.innerHTML = projection.items.length ? projection.items.map(item => {
    const selected = state.semanticReviewSelection.includes(item.revisionId); const review = item.review || {}; const latest = review.latestDecision;
    const bindings = (item.sourceBindings || []).map(binding => `<li><strong>${esc(binding.bindingStatus)}</strong><code>${esc(binding.manuscriptVersionId || 'revision-only')}</code><code>${esc(binding.manuscriptDigest || 'no-manuscript-digest')}</code>${binding.hierarchyUnitId ? `<code>${esc(binding.hierarchyUnitId)} · ${esc(binding.hierarchyUnitDigest || 'no-unit-digest')}</code>` : ''}</li>`).join('');
    const anchors = (item.sourceAnchorDigests || []).length ? item.sourceAnchorDigests.map(digest => `<code>${esc(digest)}</code>`).join('') : '<span>No evidence-anchor digest was available on this source revision.</span>';
    return `<article class="semantic-review-workbench-candidate${selected ? ' is-selected' : ''}" role="option" tabindex="0" aria-selected="${selected}" aria-keyshortcuts="Enter Space" data-semantic-review-revision="${esc(item.revisionId)}"><div class="semantic-review-workbench-candidate-head"><span>${esc(item.candidateClass)} · ${Math.round(Number(item.confidence || 0) * 100)}%</span><strong>${esc(review.status || 'pending-human-review')}</strong></div><h4>${esc(semanticReviewCandidateDescriptor(item))}</h4><p class="semantic-review-workbench-statement">${esc(item.statement)}</p><div class="semantic-review-workbench-chips"><span>${esc(item.sourceKind)}</span><span>${esc(item.truthStatus)}</span><span>${item.currentVersionBound ? 'current version' : 'other / revision-only'}</span></div><details><summary>Exact version, digest, and source-anchor bindings</summary><dl><div><dt>Candidate / revision</dt><dd><code>${esc(item.candidateId)}</code><code>${esc(item.revisionId)}</code><code>${esc(item.revisionDigest)}</code></dd></div><div><dt>Source bindings</dt><dd><ul>${bindings}</ul></dd></div><div><dt>Inherited source anchors</dt><dd class="semantic-review-anchor-list">${anchors}</dd></div></dl></details>${latest ? `<div class="semantic-review-latest"><p><strong>${esc(latest.disposition)}</strong> via ${esc(latest.operation)} · ${esc(latest.rationale)}</p><small>${formatNumber(review.decisionCount)} recoverable decision${review.decisionCount === 1 ? '' : 's'} · ${esc(latest.actorId)}</small><button class="ghost compact" type="button" data-semantic-review-replay="${esc(latest.reviewId)}">Verify latest review replay</button></div>` : '<p class="semantic-review-pending">No human decision has been appended to this exact revision.</p>'}</article>`;
  }).join('') : '<div class="empty-state">No Story Object, relationship, or Card-answer candidate matches these filters.</div>';
  $$('.semantic-review-workbench-candidate', queue).forEach(card => {
    card.addEventListener('click', event => {
      if (event.target.closest('button, details, summary, a, input, textarea, select')) return;
      toggleSemanticReviewSelection(card.dataset.semanticReviewRevision, card);
    });
    card.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); toggleSemanticReviewSelection(card.dataset.semanticReviewRevision, card); return; }
      const candidates = $$('.semantic-review-workbench-candidate', queue); const index = candidates.indexOf(card);
      const destination = event.key === 'Home' ? candidates[0] : event.key === 'End' ? candidates.at(-1) : event.key === 'ArrowDown' || event.key === 'ArrowRight' ? candidates[index + 1] || candidates[0] : event.key === 'ArrowUp' || event.key === 'ArrowLeft' ? candidates[index - 1] || candidates.at(-1) : null;
      if (destination) { event.preventDefault(); destination.focus(); }
    });
  });
  $$('[data-semantic-review-replay]', queue).forEach(button => button.addEventListener('click', event => { event.stopPropagation(); replaySemanticReviewDecision(button); }));
  syncSemanticReviewDecisionForm();
}
function toggleSemanticReviewSelection(revisionId, focusNode = null) {
  const index = state.semanticReviewSelection.indexOf(revisionId);
  if (index >= 0) state.semanticReviewSelection.splice(index, 1); else state.semanticReviewSelection.push(revisionId);
  $$('.semantic-review-workbench-candidate').forEach(card => {
    const selected = state.semanticReviewSelection.includes(card.dataset.semanticReviewRevision);
    card.classList.toggle('is-selected', selected); card.setAttribute('aria-selected', String(selected));
  });
  syncSemanticReviewDecisionForm();
  focusNode?.focus();
}
function syncSemanticReviewDecisionForm() {
  const operation = $('#semantic-review-operation')?.value || 'accept'; const selected = semanticReviewSelectedItems(); const sourceClasses = new Set(selected.map(item => item.candidateClass));
  const needsOutput = ['correct','merge','split','supersede'].includes(operation); const outputFields = $('#semantic-review-output-fields'); const outputStatements = $('#semantic-review-output-statements'); const outputLabel = $('#semantic-review-output-label');
  if (outputFields) outputFields.hidden = !needsOutput;
  if (outputStatements) outputStatements.required = needsOutput;
  if (outputLabel) outputLabel.disabled = selected[0]?.candidateClass === 'card-answer';
  const validCardinality = operation === 'merge' ? selected.length >= 2 : selected.length === 1;
  const validClasses = sourceClasses.size <= 1;
  const guidance = operation === 'merge' ? 'Select two or more candidates of the same class. Their exact source anchors and version bindings are inherited.' : operation === 'split' ? 'Select exactly one candidate. Enter two or more non-empty output statements, one per line.' : ['correct','supersede'].includes(operation) ? 'Select exactly one candidate. The new candidate inherits only source anchors already bound to that revision.' : operation === 'reject' ? 'Select exactly one candidate. Rejection remains recoverable in append-only history.' : 'Select exactly one candidate. Acceptance preserves it as non-canon.';
  if ($('#semantic-review-operation-help')) $('#semantic-review-operation-help').textContent = validClasses ? guidance : 'Selected candidates must share one candidate class. Clear the mixed selection before appending.';
  if ($('#semantic-review-selected-count')) $('#semantic-review-selected-count').textContent = `${formatNumber(selected.length)} selected`;
  if ($('#semantic-review-append')) $('#semantic-review-append').disabled = !state.projectId || !validCardinality || !validClasses;
  if (needsOutput && selected[0]) {
    const seedKey = `${operation}:${selected.map(item => item.revisionId).join('|')}`;
    if (outputFields?.dataset.seedKey !== seedKey) {
      if (outputLabel) outputLabel.value = semanticReviewDefaultOutputLabel(selected[0]);
      if (outputStatements) outputStatements.value = operation === 'split' ? '' : selected[0].statement || '';
      if (outputFields) outputFields.dataset.seedKey = seedKey;
    }
    if (outputStatements) outputStatements.placeholder = operation === 'split' ? 'First new candidate statement\nSecond new candidate statement' : 'Write the corrected, merged, or superseding candidate statement.';
  }
}
async function loadSemanticReviewWorkbench(options = {}) {
  if (!state.projectId) { state.semanticReviewProjection = null; state.semanticReviewSelection = []; renderSemanticReviewWorkbench(); return; }
  const activeRevision = options.focusRevisionId || (options.preserveFocus ? document.activeElement?.dataset?.semanticReviewRevision : null);
  const status = $('#semantic-review-workbench-status'); status.textContent = 'Verifying candidate projection…'; status.className = 'status-dot amber';
  try {
    const query = semanticReviewFilters(); const projection = verifySemanticReviewProjection(await api(`/v1/projects/${state.projectId}/semantic-review${query ? `?${query}` : ''}`));
    if (state.semanticReviewProjection?.projectId !== projection.projectId) state.semanticReviewTypeOptions = {storyObjectTypes:[], relationshipTypes:[]};
    state.semanticReviewTypeOptions.storyObjectTypes = [...new Set([...state.semanticReviewTypeOptions.storyObjectTypes, ...(projection.coverage?.storyObjectTypes || [])])].sort();
    state.semanticReviewTypeOptions.relationshipTypes = [...new Set([...state.semanticReviewTypeOptions.relationshipTypes, ...(projection.coverage?.relationshipTypes || [])])].sort();
    state.semanticReviewProjection = projection;
    const visible = new Set(projection.items.map(item => item.revisionId)); state.semanticReviewSelection = state.semanticReviewSelection.filter(revisionId => visible.has(revisionId));
    renderSemanticReviewWorkbench();
    if (activeRevision) focusSoon($$('.semantic-review-workbench-candidate').find(card => card.dataset.semanticReviewRevision === activeRevision));
  } catch(error) {
    state.semanticReviewProjection = null; state.semanticReviewSelection = [];
    status.textContent = 'Candidate projection failed verification'; status.className = 'status-dot amber';
    $('#semantic-review-workbench-queue').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    $('#semantic-review-workbench-integrity').textContent = `Queue rejected: ${error.message}`;
    syncSemanticReviewDecisionForm();
  }
}
function semanticReviewNonce() { return globalThis.crypto?.randomUUID?.().replaceAll('-', '').slice(0, 16) || `${Date.now()}${Math.random().toString(16).slice(2, 10)}`; }
function buildSemanticReviewCommand() {
  const projection = state.semanticReviewProjection; semanticReviewRequire(Boolean(projection), 'refresh the candidate projection before deciding');
  const selected = semanticReviewSelectedItems(); const operation = $('#semantic-review-operation').value;
  semanticReviewRequire(operation === 'merge' ? selected.length >= 2 : selected.length === 1, operation === 'merge' ? 'merge requires at least two selected candidates' : `${operation} requires exactly one selected candidate`);
  semanticReviewRequire(new Set(selected.map(item => item.candidateClass)).size === 1, 'all selected candidates must share one candidate class');
  const boundVersions = new Set(selected.flatMap(item => item.sourceBindings || []).filter(binding => binding.manuscriptVersionId).map(binding => `${binding.manuscriptVersionId}:${binding.manuscriptDigest}`));
  semanticReviewRequire(boundVersions.size <= 1, 'derived candidates cannot combine different manuscript versions');
  const rationale = $('#semantic-review-rationale').value.trim(); semanticReviewRequire(Boolean(rationale), 'add a human rationale before deciding');
  const nonce = semanticReviewNonce(); const reviewId = `semantic-review-${Date.now()}-${nonce}`; const operationId = `semantic-operation-${Date.now()}-${nonce}`;
  const outputs = [];
  if (['correct','merge','split','supersede'].includes(operation)) {
    const statementText = $('#semantic-review-output-statements').value.trim(); semanticReviewRequire(Boolean(statementText), 'add the derived candidate statement');
    const statements = operation === 'split' ? statementText.split(/\r?\n/).map(value => value.trim()).filter(Boolean) : [statementText];
    semanticReviewRequire(operation !== 'split' || statements.length >= 2, 'split requires at least two non-empty output lines');
    const confidence = Number($('#semantic-review-output-confidence').value); semanticReviewRequire(Number.isFinite(confidence) && confidence >= 0 && confidence <= 1, 'output confidence must be between 0 and 1');
    const outputLabel = $('#semantic-review-output-label').value.trim(); const anchors = [...new Set(selected.flatMap(item => item.sourceAnchorDigests || []))].sort();
    statements.forEach((statement, index) => {
      const details = JSON.parse(JSON.stringify(selected[0].details));
      if (details.kind === 'story-object' && outputLabel) details.label = outputLabel;
      if (details.kind === 'relationship' && outputLabel) details.relationshipType = outputLabel;
      outputs.push({candidateId:`semantic-candidate-${nonce}-${index + 1}`, revisionId:`semantic-revision-${nonce}-${index + 1}`, details, statement, confidence, sourceAnchorDigests:anchors});
    });
  }
  return {
    schemaVersion:'hapa.semantic-review-command.v1',
    reviewId,
    expectedParentReviewId:projection.reviewHead.reviewId,
    expectedParentRecordDigest:projection.reviewHead.recordDigest,
    operations:[{operationId, operation, sourceCandidates:selected.map(item => ({sourceKind:item.sourceKind, revisionId:item.revisionId, revisionDigest:item.revisionDigest})), outputs, rationale}],
    rationale,
  };
}
async function appendSemanticReviewDecision(event) {
  event.preventDefault(); if (!state.projectId) return toast('Choose a project first');
  const button = $('#semantic-review-append'); const label = button.textContent; const focusRevisionId = state.semanticReviewSelection[0] || null;
  try {
    const command = buildSemanticReviewCommand(); button.disabled = true; button.textContent = 'Appending human decision…';
    const record = await api(`/v1/projects/${state.projectId}/semantic-review`, {method:'POST', body:JSON.stringify(command)});
    semanticReviewRequire(String(record.actorId || '').startsWith('human:'), 'the appended record was not attributed to a human actor'); verifySemanticReviewAuthority(record.authority, 'record.authority');
    state.semanticReviewSelection = []; $('#semantic-review-rationale').value = ''; $('#semantic-review-output-label').value = ''; $('#semantic-review-output-statements').value = ''; delete $('#semantic-review-output-fields').dataset.seedKey;
    await loadSemanticReviewWorkbench({focusRevisionId});
    $('#semantic-review-workbench-integrity').textContent = `Review ${record.recordNumber} appended with digest ${record.recordDigest}. ${formatNumber(record.resolvedSourceCandidates?.length)} exact source revision(s) and ${formatNumber(record.derivedCandidates?.length)} derived candidate(s) remain recoverable; canon and the accepted head were unchanged.`;
    toast(`${command.operations[0].operation} decision appended · canon unchanged`); await loadEvents();
  } catch(error) { toast(error.message, {assertive:true}); }
  finally { button.textContent = label; syncSemanticReviewDecisionForm(); }
}
async function replaySemanticReviewDecision(button) {
  if (!state.projectId) return; const reviewId = button.dataset.semanticReviewReplay; const label = button.textContent; button.disabled = true; button.textContent = 'Verifying replay…';
  try {
    const replay = await api(`/v1/projects/${state.projectId}/semantic-review/${encodeURIComponent(reviewId)}/replay`);
    semanticReviewRequire(replay.valid === true && replay.writePerformed === false && replay.canonMutationPerformed === false && replay.acceptedHeadMutationPerformed === false, 'review replay crossed its read-only authority boundary');
    $('#semantic-review-workbench-integrity').textContent = `Review ${replay.recordNumber} replay verified ${formatNumber(replay.sourceCandidateCount)} exact source candidate(s), ${formatNumber(replay.derivedCandidateCount)} derived candidate(s), and digest ${replay.recordDigest}. No write, canon mutation, or accepted-head change occurred.`;
    toast('Semantic review replay verified · no write performed');
  } catch(error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; focusSoon(button); }
}
async function recoverSemanticReviewWorkbench() {
  if (!state.projectId) return toast('Choose a project first'); const button = $('#semantic-review-workbench-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying all lineage…';
  try {
    const recovery = await api(`/v1/projects/${state.projectId}/semantic-review/recover`);
    semanticReviewRequire(recovery.schemaVersion === 'hapa.semantic-review-recovery.v1' && recovery.valid === true && recovery.writePerformed === false && recovery.canonMutationPerformed === false && recovery.acceptedHeadMutationPerformed === false, 'recovery crossed its read-only authority boundary');
    $('#semantic-review-workbench-integrity').textContent = `Verified ${formatNumber(recovery.reviewCount)} appended review(s) and ${formatNumber(recovery.candidateCount)} recoverable candidate revision(s). Projection ${recovery.projectionDigest}; no write, canon mutation, or accepted-head change occurred.`;
    toast(`Semantic review lineage verified · ${formatNumber(recovery.reviewCount)} reviews`);
  } catch(error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; focusSoon(button); }
}
function populateCardAnswerUnits() {
  const select = $('#card-answer-unit'); if (!select) return;
  const prior = select.value;
  const units = (state.hierarchy?.units || []).filter(unit =>
    ['book','part','chapter','scene','beat','span'].includes(unit.type)
    && Number(unit.endOffset || 0) - Number(unit.startOffset || 0) <= 24000
  );
  select.innerHTML = units.length
    ? units.map(unit => `<option value="${esc(unit.unitId)}">${esc(unit.type)} · ${esc(unit.title || unit.type)} · ${formatNumber(unit.wordCount)} words</option>`).join('')
    : '<option value="">No source unit fits the bounded provider window</option>';
  if (units.some(unit => unit.unitId === prior)) select.value = prior;
  else {
    const preferred = units.find(unit => unit.type === 'scene') || units.find(unit => unit.type === 'chapter') || units[0];
    if (preferred) select.value = preferred.unitId;
  }
  renderCardAnswerReadiness();
}
async function loadCardAnswerCoverage(options = {}) {
  if (!state.projectId) return;
  populateCardAnswerUnits();
  const list = $('#card-answer-list');
  const filter = $('#card-answer-filter')?.value || '';
  const view = $('#card-answer-view')?.value || 'all';
  const bundle = $('#card-answer-bundle')?.value || '';
  const deck = $('#card-answer-deck')?.value || '';
  const subdeck = $('#card-answer-subdeck')?.value || '';
  const tag = $('#card-answer-tag')?.value || '';
  list?.setAttribute('aria-busy', 'true');
  if ($('#card-answer-coverage-note')) $('#card-answer-coverage-note').textContent = 'Loading exact current-revision coverage…';
  try {
    const query = [];
    if (filter) query.push(`status=${encodeURIComponent(filter)}`);
    query.push(`view=${encodeURIComponent(view)}`);
    if (bundle) query.push(`activationBundleId=${encodeURIComponent(bundle)}`);
    if (deck) query.push(`deck=${encodeURIComponent(deck)}`);
    if (subdeck) query.push(`subdeck=${encodeURIComponent(subdeck)}`);
    if (tag) query.push(`tagId=${encodeURIComponent(tag)}`);
    if (options?.manuscriptVersionId) query.push(`version=${encodeURIComponent(options.manuscriptVersionId)}`);
    state.cardAnswerCoverage = await api(`/v1/projects/${state.projectId}/card-answers${query.length ? `?${query.join('&')}` : ''}`);
    populateCardAnswerCoverageFacets();
    renderCardAnswerCoverage();
  } catch(error) {
    state.cardAnswerCoverage = null;
    $('#card-answer-metrics').innerHTML = '';
    $('#card-answer-coverage-note').textContent = `Coverage unavailable · ${error.message}`;
    $('#card-answer-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
  } finally {
    list?.setAttribute('aria-busy', 'false');
  }
}
function setCardAnswerFacetOptions(selector, placeholder, options) {
  const select = $(selector); if (!select) return;
  const prior = select.value;
  select.innerHTML = `<option value="">${esc(placeholder)}</option>${options.join('')}`;
  if ([...select.options].some(option => option.value === prior)) select.value = prior;
}
function populateCardAnswerCoverageFacets() {
  const facets = state.cardAnswerCoverage?.facetOptions; if (!facets) return;
  setCardAnswerFacetOptions('#card-answer-bundle', 'All exact bundle memberships', (facets.activationBundles || []).map(item => `<option value="${esc(item.bundleId)}">${esc(item.name)} · ${item.operational ? `${formatNumber(item.exactCurrentMembershipCount)} current Cards` : 'membership unavailable'}</option>`));
  setCardAnswerFacetOptions('#card-answer-deck', 'All exact Decks', (facets.decks || []).map(item => `<option value="${esc(item.deck)}">${esc(item.deck)} · ${formatNumber(item.cardCount)}</option>`));
  setCardAnswerFacetOptions('#card-answer-subdeck', 'All exact Subdecks', (facets.subdecks || []).map(item => `<option value="${esc(item.subdeck)}">${esc(item.deck)} · ${esc(item.subdeck)} · ${formatNumber(item.cardCount)}</option>`));
  setCardAnswerFacetOptions('#card-answer-tag', 'All frozen canonical tags', (facets.tags || []).map(item => `<option value="${esc(item.tagId)}">${esc(item.canonicalLabel)} · ${formatNumber(item.cardCount)}</option>`));
}
function clearCardAnswerCoverageFilters() {
  $('#card-answer-view').value = 'all';
  $('#card-answer-filter').value = '';
  ['#card-answer-bundle','#card-answer-deck','#card-answer-subdeck','#card-answer-tag'].forEach(selector => { $(selector).value = ''; });
  loadCardAnswerCoverage();
}
function renderCardAnswerCoverage() {
  const coverage = state.cardAnswerCoverage;
  if (!coverage) return;
  const counts = coverage.coverageStatusCounts || {};
  const metrics = [
    ['supported','Supported'],
    ['conflicting','Conflicting'],
    ['insufficient-evidence','Unknown · insufficient evidence'],
    ['not-applicable','Not applicable'],
    ['not-yet-evaluated','Not yet evaluated'],
    ['quarantined','Evidence quarantined'],
    ['coverage-debt','Coverage debt'],
  ];
  const metricCount = key => key === 'quarantined' ? coverage.evidenceValidation?.quarantinedAnswerCount : (key === 'coverage-debt' ? coverage.coverageDebtCount : counts[key]);
  $('#card-answer-metrics').innerHTML = metrics.map(([key,label]) => `<div class="card-answer-metric status-${esc(key)}"><span>${esc(label)}</span><b>${formatNumber(metricCount(key) || 0)}</b><small>${key === 'coverage-debt' ? 'unknown + not yet evaluated' : 'exact current revision set'}</small></div>`).join('');
  const digest = String(coverage.cardRevisionSetDigest || '').slice(0, 12);
  const diagnostic = coverage.activationBundleDiagnostic ? ` ${coverage.activationBundleDiagnostic.message}` : '';
  $('#card-answer-coverage-note').textContent = `${formatNumber(coverage.currentAnswerCount)} current answers · ${formatNumber(coverage.notYetEvaluatedCount)} not yet evaluated · ${formatNumber(coverage.stale?.length)} stale identified · ${formatNumber(coverage.filteredCount)} shown · revision set ${digest || 'unavailable'}. Unknown means insufficient evidence.${diagnostic} Read-only: no canon, accepted-head, external, or Avatar mutation.`;
  const items = coverage.coverageItems || [];
  $('#card-answer-list').innerHTML = items.length ? items.map(item => {
    const status = item.coverageStatus || 'not-yet-evaluated';
    const evidence = (item.evidence || []).map(anchor => `<blockquote>“${esc(anchor.quote)}” <small>${formatNumber(anchor.startOffset)}–${formatNumber(anchor.endOffset)} · exact source</small></blockquote>`).join('');
    const counter = (item.counterevidence || []).map(anchor => `<blockquote class="counter">“${esc(anchor.quote)}” <small>${formatNumber(anchor.startOffset)}–${formatNumber(anchor.endOffset)} · exact counterevidence</small></blockquote>`).join('');
    const alternatives = (item.alternatives || []).map(value => `<li>${esc(value.statement)} · ${(Number(value.confidence || 0) * 100).toFixed(0)}%</li>`).join('');
    const validation = item.evidenceValidation;
    const quarantine = item.quarantined ? `<div class="card-answer-quarantine" role="note"><strong>Trusted evidence quarantine</strong><span>${formatNumber(validation?.rejectedEvidenceCount)} evidence entries rejected · ${(validation?.reasonCodes || []).map(value => esc(value)).join(', ') || 'reason digest retained'}.</span><small>Rejected provider text was neither stored nor displayed. Trusted policy text is shown instead.</small></div>` : '';
    const provider = item.providerProvenance ? `<details class="card-answer-provenance"><summary>Provider provenance · no Avatar participation</summary><dl><div><dt>Provider</dt><dd>${esc(item.providerProvenance.providerId)} · ${esc(item.providerProvenance.providerVersion)}</dd></div><div><dt>Model</dt><dd>${esc(item.providerProvenance.modelId)} · ${esc(item.providerProvenance.modelVersion)}</dd></div><div><dt>Adapter</dt><dd>${esc(item.providerProvenance.adapterId)} · ${esc(item.providerProvenance.adapterVersion)}</dd></div><div><dt>Invocation</dt><dd class="mono">${esc(item.providerProvenance.invocationId)}</dd></div><div><dt>Evidence seal</dt><dd>${esc(validation?.disposition || 'legacy-untracked')} · ${formatNumber(validation?.rejectedEvidenceCount)} rejected entries</dd></div></dl></details>` : '';
    const stale = item.staleAnswer ? `<div class="card-answer-stale"><strong>Stored answer is stale—not current</strong><span>${item.staleAnswer.reasonCodes.map(value => esc(value.replaceAll('-', ' '))).join(' + ')} · stored ${esc(item.staleAnswer.answerCardRevisionId)} / target ${esc(item.cardRevisionId)}</span></div>` : '';
    const body = item.currentAnswer ? `<p>${esc(item.answer || '')}</p><small>${esc(item.applicabilityRationale || '')}</small>${evidence}${counter}${item.evidenceGap ? `<div class="evidence-gap">Evidence gap · ${esc(item.evidenceGap)}</div>` : ''}${alternatives ? `<details><summary>Alternative readings</summary><ul>${alternatives}</ul></details>` : ''}${quarantine}${provider}` : `${stale}<p class="card-answer-debt-copy">No answer is sealed for this exact manuscript and current Card revision. This is coverage debt, not an inferred literary judgment.</p>`;
    const tags = (item.canonicalTagIds || []).slice(0, 4).map(value => `<span>${esc(value)}</span>`).join('');
    const confidence = item.currentAnswer ? ` · ${(Number(item.confidence || 0) * 100).toFixed(0)}%` : '';
    return `<article class="card-answer-row status-${esc(status)} ${item.quarantined ? 'is-quarantined' : ''}"><div class="card-answer-heading"><div><span>${esc(item.cardId)} · ${esc(item.deck)} · ${esc(item.subdeck)}</span><h4>${esc(item.cardName || item.cardId || 'Wisdom Card')}</h4></div><em>${esc(status.replaceAll('-', ' '))}${confidence}</em></div><div class="card-answer-binding"><span>Current revision</span><code>${esc(item.cardRevisionId)}</code><span class="priority-${esc(item.explorationPriority?.lane || 'resolved')}">${esc((item.explorationPriority?.lane || 'resolved').replaceAll('-', ' '))}</span></div>${body}${tags ? `<div class="card-answer-tags" aria-label="Canonical tag identifiers">${tags}</div>` : ''}<p class="card-answer-authority">Provider inference or explicit coverage debt · not canon · accepted manuscript head unchanged · Avatar not invoked</p></article>`;
  }).join('') : `<div class="empty-state">No current Card revisions match these exact filters. ${coverage.activationBundleDiagnostic?.code === 'bundle_not_operational' ? 'The selected source-named bundle has no verified membership; no Cards were guessed.' : 'Clear one or more filters to widen the read-only view.'}</div>`;
}
async function runCardAnswerCoverage() {
  if (!state.projectId) return;
  const unitId = $('#card-answer-unit')?.value; if (!unitId) return toast('Choose one bounded manuscript unit');
  const button = $('#card-answer-run'); const label = button.textContent;
  button.disabled = true; button.textContent = 'Answering all 160 Cards…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/card-answers`, {method:'POST', body:JSON.stringify({hierarchyUnitIds:[unitId], cardsPerRequest:20})});
    state.cardAnswerCoverage = result.coverage;
    $('#card-answer-filter').value = '';
    $('#card-answer-view').value = 'all';
    ['#card-answer-bundle','#card-answer-deck','#card-answer-subdeck','#card-answer-tag'].forEach(selector => { $(selector).value = ''; });
    populateCardAnswerCoverageFacets();
    renderCardAnswerCoverage();
    toast(`${formatNumber(result.answerCount)} exact-source Card answers sealed · no canon or manuscript change`);
    await loadEvents();
  } catch(error) { toast(error.message); }
  finally { button.textContent = label; renderCardAnswerReadiness(); }
}
function canonicalTagsForCard(card) {
  const embedded = card.activation?.tagRegistry?.references || [];
  if (embedded.length) return [...new Map(embedded.map(reference => [reference.tagId, {tagId:reference.tagId, canonicalLabel:reference.canonicalLabel}])).values()];
  return (state.tagRegistry?.tags || []).filter(tag => (tag.cardIds || []).includes(card.cardId)).map(tag => ({tagId:tag.tagId, canonicalLabel:tag.canonicalLabel}));
}
function cardMatchesTagFacets(card) {
  const selections = [
    tagRegistryEntry('categories', $('#tag-category-filter').value, 'categoryId'),
    tagRegistryEntry('families', $('#tag-family-filter').value, 'familyId'),
    tagRegistryEntry('tags', $('#tag-filter').value, 'tagId'),
  ].filter(Boolean);
  return selections.every(item => (item.cardIds || []).includes(card.cardId));
}
function renderCards() {
  const query = $('#card-search').value.toLowerCase().trim();
  const cards = state.cards.filter(card => {
    if (!cardMatchesTagFacets(card)) return false;
    if (!cardMatchesLearningPaths(card)) return false;
    if (!query) return true;
    const canonical = canonicalTagsForCard(card).map(item => `${item.canonicalLabel} ${item.tagId}`).join(' ');
    return `${JSON.stringify(card)} ${canonical} ${learningPathSearchText(card.cardId)}`.toLowerCase().includes(query);
  });
  $('#card-selection-count').textContent = `${formatNumber(cards.length)} shown · ${formatNumber(cards.length)} matching · ${formatNumber(state.cards.length)} total`;
  $('#card-grid').innerHTML = cards.map(card => {
    const originalTags = card.activation?.tags || []; const canonicalTags = canonicalTagsForCard(card); const path = learningPathForCard(card.cardId);
    const learningBadge = path.available ? `<div class="card-learning-path" title="Curated learning Family · not a source label"><span>Learning Family</span><strong>${esc(path.family.name)}</strong></div>` : '';
    const selected = state.selectedCardId === card.cardId;
    return `<article class="wisdom-card ${deckClasses[card.deck] || 'deck-narrative'} ${selected ? 'selected' : ''}" data-card="${esc(card.cardId)}" role="button" tabindex="0" ${selected ? 'aria-current="true"' : ''} aria-label="Open ${esc(card.cardId)}: ${esc(card.name)}"><span class="card-id">${esc(card.cardId)} · ${esc(card.deck)}</span><span class="card-subdeck">Exact Subdeck · ${esc(card.subdeck)}</span><h3>${esc(card.name)}</h3><p>${esc(card.claim.slice(0,210))}</p>${learningBadge}<div class="card-tags original-card-tags" title="Exact original Group Tags labels">${originalTags.slice(0,4).map(tag=>`<span>${esc(tag)}</span>`).join('')}${originalTags.length > 4 ? `<span>+${formatNumber(originalTags.length - 4)} original</span>` : ''}</div><div class="canonical-card-tags" title="Frozen canonical tag IDs">${canonicalTags.slice(0,3).map(tag=>`<span>${esc(tag.canonicalLabel)}</span>`).join('')}${canonicalTags.length > 3 ? `<span>+${formatNumber(canonicalTags.length - 3)} canonical</span>` : ''}</div></article>`;
  }).join('') || '<div class="empty-state">No Cards match the selected source Tag Registry facets, curated learning paths, and source-text search.</div>';
  $$('.wisdom-card').forEach(node => {
    node.addEventListener('click', () => showCard(node.dataset.card, {openSheet:true,trigger:node}));
    node.addEventListener('keydown', event => { if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); showCard(node.dataset.card, {focusDetail:true,openSheet:true,trigger:node}); } });
  });
  const labSelect = $('#card-lab-card-select');
  const allCards = [...state.cards].sort((left, right) => left.cardId.localeCompare(right.cardId));
  labSelect.innerHTML = allCards.length
    ? allCards.map(card => `<option value="${esc(card.cardId)}">${esc(card.cardId)} · ${esc(card.name)}</option>`).join('')
    : '<option value="">No Wisdom Cards loaded</option>';
  labSelect.disabled = !allCards.length;
  if (allCards.some(card => card.cardId === state.selectedCardId)) labSelect.value = state.selectedCardId;
}
function learningPathDossierHtml(card, suppliedMapping) {
  const path = learningPathForCard(card.cardId, suppliedMapping);
  const sourceLine = `<div class="source-classification"><span class="truth-label">EXACT SOURCE CLASSIFICATION</span><p><strong>Exact source Deck:</strong> ${esc(card.deck)}<br><strong>Exact source Subdeck:</strong> ${esc(card.subdeck)}</p></div>`;
  if (!path.available) return `<div class="dossier-section learning-path-dossier is-unavailable"><h4>CURATED LEARNING PATH</h4><div class="learning-path-error" role="alert"><strong>Learning path unavailable</strong><p>${esc(path.error)}</p><p>No path was inferred from the Card name, Deck, Subdeck, or tags.</p></div>${sourceLine}</div>`;
  if (path.mapping.sourceDeckLabel !== card.deck || path.mapping.exactSubdeckLabel !== card.subdeck) return `<div class="dossier-section learning-path-dossier is-unavailable"><h4>CURATED LEARNING PATH</h4><div class="learning-path-error" role="alert"><strong>Learning path integrity mismatch</strong><p>The returned mapping did not preserve this Card’s exact source Deck and Subdeck. No curated path is shown.</p></div>${sourceLine}</div>`;
  const facets = path.facets.length ? path.facets.map(facet => `<span title="Optional curator-defined cross-navigation">${esc(facet.name)}</span>`).join('') : '<small>No secondary Facet was declared.</small>';
  return `<div class="dossier-section learning-path-dossier"><h4>CURATED LEARNING PATH</h4><span class="truth-label">CURATED NAVIGATION · NOT A SOURCE CLAIM</span><ol class="learning-path-breadcrumb"><li><span>Track ${formatNumber(path.track.order)}</span><strong>${esc(path.track.name)}</strong></li><li><span>Primary Family</span><strong>${esc(path.family.name)}</strong></li></ol><p>${esc(path.family.description)}</p>${learningQuestionHtml(path.family)}<div class="learning-path-facets"><b>Optional secondary Facets</b>${facets}</div>${sourceLine}<p class="fine-print">The exact source Subdeck remains unchanged. The learning path is a separate Studio-authored navigation assignment.</p><p class="mono">${esc(path.mapping.truthStatus)}<br>${esc(path.mapping.mappingSha256)}</p></div>`;
}
function cardCaseHistoryHtml(card) {
  const items = card.caseHistory || [];
  if (!items.length) return '<div class="card-case-empty"><strong>No recorded governance cases</strong><p>No supporting or counterexample observation is attached to this exact revision. Absence is not evidence of universal validity.</p></div>';
  return items.map(item => {
    const record = item.case || {};
    const roles = item.evidenceRoles?.length ? item.evidenceRoles : ['unclassified'];
    const bindings = (item.candidateBindings || []).map(binding => `<li><strong>${esc(binding.evidenceRole)}</strong> in ${esc(binding.candidateId)} · ${esc(binding.candidateType)} · ${esc(binding.effectiveStatus)}</li>`).join('');
    return `<article class="card-case-record ${roles.includes('counterexample') ? 'is-counterexample' : ''}"><div><span>${roles.map(role => esc(role.toUpperCase())).join(' · ')}</span><strong>${esc(record.caseType || 'governance case')}</strong></div><p>${esc(record.summary || '')}</p><dl><div><dt>Exact revision</dt><dd>${esc(record.cardRevisionId || '')}</dd></div><div><dt>Authorship</dt><dd>${esc(item.authorship?.label || 'unclassified authorship')} · ${esc(item.authorship?.actorId || record.actorId || '')}</dd></div><div><dt>Truth status</dt><dd>${esc(item.authorship?.truthStatus || record.truthStatus || '')}</dd></div><div><dt>Observed</dt><dd>${esc(record.observedAt || '')}</dd></div><div><dt>Case digest</dt><dd class="mono">${esc(record.caseDigest || '')}</dd></div></dl>${bindings ? `<details><summary>Candidate evidence-role bindings</summary><ul>${bindings}</ul></details>` : '<small>No Wisdom candidate has assigned this case a supporting or counterexample role.</small>'}<small>${esc(item.truthBoundary || '')}</small></article>`;
  }).join('');
}

function cardDossierHtml(card, tagProjection, learningMapping) {
  const edges = card.activation.dependencyEdges || [];
  const contract = card.outputContract;
  const tagRows = (tagProjection.references || []).map(reference => `<li><strong>${esc(reference.sourceTagText)}</strong><span>Original source label → ${esc(reference.canonicalLabel)} · ${esc(reference.tagId)}</span><div class="tag-reference-actions"><button type="button" data-tag-resource="tags" data-tag-id="${esc(reference.tagId)}">Tag</button><button type="button" data-tag-resource="categories" data-tag-id="${esc(reference.categoryId)}">Category</button><button type="button" data-tag-resource="families" data-tag-id="${esc(reference.familyId)}">Family</button><button type="button" data-tag-resource="locators" data-tag-id="${esc(reference.locatorId)}">Exact locator</button></div></li>`).join('');
  const anchors = Object.entries(card.evaluation.scoreAnchors || {}).map(([score, text]) => `<li><strong>${esc(score)} / 4</strong><span>${esc(text)}</span></li>`).join('');
  const sourceBindings = Object.values(contract?.sourceBindings || {}).map(binding => `<li><strong>${esc(binding.field)}</strong><span>${esc(binding.text)}</span><small>${esc(binding.truthStatus)} · ${esc(binding.textSha256)}</small></li>`).join('');
  const operationalContract = contract ? `<div class="dossier-section card-output-contract"><h4>PRESERVE + SUCCESS CONTRACT</h4><span class="truth-label">STUDIO-AUTHORED OPERATIONAL POLICY · NOT RECOVERED SOURCE TEXT</span><p><strong>Preserve:</strong> ${esc(contract.preserveNote.instruction)}</p><ul>${contract.preserveNote.mustContain.map(item => `<li>${esc(item)}</li>`).join('')}</ul><p><strong>Success method:</strong> ${esc(contract.successTest.method)}</p><p><strong>Pass criterion:</strong> ${esc(contract.successTest.criterion)}</p><dl><div><dt>Contract</dt><dd>${esc(contract.contractId)} · v${esc(contract.contractVersion)}</dd></div><div><dt>Digest</dt><dd class="mono">${esc(contract.contractDigest)}</dd></div><div><dt>Curator</dt><dd>${esc(contract.curator.actorId)} · ${esc(contract.curator.role)}</dd></div></dl><details><summary>Exact catalog fields used to author this contract</summary><ul class="card-source-bindings">${sourceBindings}</ul></details><small>${esc(contract.truthBoundary)}</small></div>` : '<div class="dossier-section card-output-contract is-unavailable"><h4>PRESERVE + SUCCESS CONTRACT</h4><p>No structured current output contract is attached to this legacy revision.</p></div>';
  const caseCount = card.caseHistory?.length || 0;
  const practical = `<section class="selection-practical"><span class="truth-label">SOURCE-DEFINITION CARD · SELECTED 1 OF 3</span><h2 data-inspector-title tabindex="-1">${esc(card.name)}</h2><p class="selection-question"><strong>Practical question:</strong> ${esc(card.activation.when)}</p><p>${esc(card.claim)}</p><dl class="selection-facts"><div><dt>State</dt><dd>Exact catalog revision ${formatNumber(card.revision.number)}</dd></div><div><dt>Scope</dt><dd>${esc(currentProject()?.name || 'Card library')} · ${esc(state.manuscriptVersion?.id || 'no manuscript selected')}</dd></div><div><dt>Usefulness</dt><dd>Not measured</dd></div><div><dt>Evidence strength</dt><dd>${formatNumber(caseCount)} recorded case${caseCount === 1 ? '' : 's'} · absence is not proof</dd></div></dl><div class="selection-next"><h3>What to do next</h3><button class="primary compact" type="button" data-use-card="${esc(card.cardId)}">Use this Card in Card Lab</button><button class="ghost compact" type="button" data-card-source>Inspect exact source receipt</button></div><section class="selection-evidence"><h3>Relevant evidence excerpt</h3><p><strong>Trigger:</strong> ${esc(card.activation.when)}</p><p><strong>Guardrail:</strong> ${esc(card.guardrails.join(' · '))}</p></section><section class="selection-why"><h3>Why this appears</h3><p>The Card definition is exact source-derived catalog data. Learning paths, canonical tag mappings, relationship classifications, and preserve/success policy are separately labeled curator-authored projections.</p></section></section>`;
  const technical = `<details class="selection-receipt" data-source-receipt><summary>Technical source and lineage receipt</summary><dl><div><dt>Card / revision</dt><dd>${esc(card.cardId)} · ${esc(card.revision.revisionId)}</dd></div><div><dt>Catalog anchor</dt><dd>${esc(card.provenance.catalogRowDigest)}</dd></div><div><dt>Source digest</dt><dd>${esc(card.provenance.sourceDigest)}</dd></div><div><dt>Materialization</dt><dd>${esc(card.provenance.materializationDigest || 'legacy-unavailable')}</dd></div><div><dt>Owner / actor</dt><dd>${esc(contract?.curator?.actorId || 'source catalog')} · ${esc(contract?.curator?.role || 'definition owner')}</dd></div><div><dt>Provider / model</dt><dd>Not invoked for this source definition</dd></div><div><dt>Project / version scope</dt><dd>${esc(state.projectId || 'library')} · ${esc(state.manuscriptVersion?.id || 'none')}</dd></div></dl><button class="ghost compact" type="button" data-card-back>Back to selected Card</button></details>`;
  return `${practical}<span class="truth-label">${esc(card.cardId)} · EXACT REVISION ${formatNumber(card.revision.number)}</span><div class="card-revision-seal"><span>Revision ID</span><strong>${esc(card.revision.revisionId)}</strong><small>catalog row ${esc(card.provenance.catalogRowDigest)} · materialization ${esc(card.provenance.materializationDigest || 'legacy-unavailable')}</small></div><div class="dossier-section source-classification"><h4>AUTHORSHIP & TRUTH LABELS</h4><div class="card-authorship-grid"><div><span>EXACT SOURCE-DERIVED</span><p>Claim, activation, evaluation protocol, evidence fields, score anchors, comparison, advice, guardrails, lineage, Deck, Subdeck, and original tags.</p></div><div><span>CURATOR-AUTHORED</span><p>Preserve/success operational contract, relationship classification, canonical tag projection, and learning navigation. These are not catalog quotations.</p></div><div><span>CASE AUTHORSHIP</span><p>Each observation below names its human, agent, or system actor and immutable truth status.</p></div></div><p><strong>Deck:</strong> ${esc(card.deck)}<br><strong>Subdeck:</strong> ${esc(card.subdeck)}</p></div>${learningPathDossierHtml(card, learningMapping)}<div class="dossier-section card-evidence-capsule"><h4>EXACT EVIDENCE CAPSULE</h4><span class="truth-label">LITERAL CATALOG ANCHORS · REVISION BOUND</span><p><strong>Activate when:</strong> ${esc(card.activation.when)}</p><p><strong>Evaluation protocol:</strong> ${esc(card.evaluation.protocol)}</p><p><strong>Compare against:</strong> ${esc(card.evaluation.compareAgainst)}</p><h5>Evidence to extract</h5><ul>${card.evaluation.evidenceToExtract.map(item=>`<li>${esc(item)}</li>`).join('')}</ul><h5>Literal 0 / 2 / 4 anchors</h5><ol class="card-score-anchors">${anchors}</ol><p class="mono">source sha256:${esc(card.provenance.sourceDigest)}</p></div>${operationalContract}<div class="dossier-section"><h4>TAG FACETS & ORIGINAL LABELS</h4><p>${formatNumber(tagProjection.sourceTags.length)} exact source labels resolve to ${formatNumber(tagProjection.canonicalTagIds.length)} canonical IDs. Original text and order remain intact.</p><ul class="card-tag-projection">${tagRows}</ul><p class="mono">${esc(tagProjection.projectionSha256)}</p></div><div class="dossier-section"><h4>BOUNDED ADVICE</h4><span class="truth-label">EXACT CATALOG FIELD</span><p>${esc(card.advice.pattern)}</p></div><div class="dossier-section"><h4>GUARDRAIL</h4><span class="truth-label">EXACT CATALOG FIELD</span><p>${esc(card.guardrails.join(' · '))}</p></div><div class="dossier-section card-case-history"><h4>CASE HISTORY & COUNTEREXAMPLES</h4>${cardCaseHistoryHtml(card)}</div><div class="dossier-section"><h4>RELATIONSHIPS</h4>${edges.length?edges.map(edge=>`<p><strong>${esc(edge.targetCardId)} · ${esc(edge.relation)}${edge.hardGate?' · HARD GATE':''}</strong><br>${esc(edge.rationale||'')}<br><small>${esc(edge.truthStatus||'unclassified')} · curator ${esc(edge.curatorId||'unrecorded')}</small></p>`).join(''):'<p>No classified relationship edges.</p>'}</div><div class="dossier-section"><h4>LINEAGE & EXPERIENCE</h4><span class="truth-label">EXACT SOURCE LINEAGE + APPEND-ONLY EXPERIENCE</span><p>${esc(card.provenance.lineage)}</p><p>${card.experience.length} appended experience event${card.experience.length===1?'':'s'} · ${card.history.length} immutable definition revision${card.history.length===1?'':'s'}.</p></div>${technical}`;
}

function bindCardDossierActions() {
  ['#card-dossier','#card-inspector-dialog-content','#card-lab-dossier'].forEach(selector => {
    const root = $(selector); if (!root) return;
    $$('[data-tag-resource]', root).forEach(button => button.addEventListener('click', async () => {
      await inspectTagRegistryResource(button.dataset.tagResource, button.dataset.tagId, {focusResult:true});
      scrollToElement($('#tag-registry-result'));
    }));
    $$('[data-use-card]', root).forEach(button => button.addEventListener('click', () => {
      if ($('#card-inspector-dialog').open) { cardSelectionTrigger = null; $('#card-inspector-dialog').close(); }
      activateView('council'); $('#card-lab-card-select').value = button.dataset.useCard; focusSoon($('#card-lab-card-select'));
    }));
    $$('[data-card-source]', root).forEach(button => button.addEventListener('click', () => {
      const receipt = $('[data-source-receipt]', root); if (receipt) { receipt.open = true; receipt.scrollIntoView({block:'start'}); focusSoon($('summary', receipt)); }
    }));
    $$('[data-card-back]', root).forEach(button => button.addEventListener('click', () => { root.scrollTop = 0; focusSoon($('[data-inspector-title]', root)); }));
  });
}
async function showCard(id, {focusDetail = false, focusLab = false, openSheet = false, trigger = null} = {}) {
  const request = beginSelectionRequest('card', id);
  const summary = state.cards.find(card => card.cardId === id);
  if (!summary) return;
  state.selectedCardId = id;
  localStorage.setItem('hapa-wisdom-card', id);
  $('#card-lab-card-select').value = id;
  $$('.wisdom-card').forEach(node => { const selected = node.dataset.card === id; node.classList.toggle('selected', selected); if (selected) node.setAttribute('aria-current','true'); else node.removeAttribute('aria-current'); });
  const loading = `<div class="selection-loading" aria-busy="true"><span class="truth-label">LOADING EXACT CARD RECEIPT</span><h2 data-inspector-title tabindex="-1">${esc(summary.name)}</h2><p>The selected Card is visible now. Source labels, evidence, and lineage are loading without changing this title.</p><div class="selection-skeleton" aria-hidden="true"><i></i><i></i><i></i></div></div>`;
  setInspectorHtml(['#card-dossier','#card-inspector-dialog-content','#card-lab-dossier'],loading);
  if (openSheet) openSelectionSheet('#card-inspector-dialog', trigger);
  try {
    const [card, tagProjection, learningMapping] = await Promise.all([
      api(`/v1/cards/${encodeURIComponent(id)}`),
      api(`/v1/tag-registry/cards/${encodeURIComponent(id)}`),
      api(`/v1/subdeck-taxonomy/cards/${encodeURIComponent(id)}`).catch(error => ({error:{message:error.message}})),
    ]);
    if (!selectionRequestIsCurrent('card', request)) return;
    const dossier = cardDossierHtml(card, tagProjection, learningMapping);
    setInspectorHtml(['#card-dossier','#card-inspector-dialog-content','#card-lab-dossier'],dossier);
    bindCardDossierActions();
    if (focusDetail) focusSoon($('#card-dossier'));
    if (focusLab) focusSoon($('#card-lab-dossier'));
    if (openSheet && narrowSelectionLayout()) focusSoon($('[data-inspector-title]', $('#card-inspector-dialog')));
  } catch(error) {
    if (!selectionRequestIsCurrent('card', request)) return;
    const failure = `<div class="selection-error" role="alert"><span class="truth-label">DETAIL UNAVAILABLE · SELECTION PRESERVED</span><h2 data-inspector-title tabindex="-1">${esc(summary.name)}</h2><p>${esc(error.message)}</p><button class="secondary compact" type="button" data-retry-card="${esc(id)}">Retry this Card detail</button></div>`;
    setInspectorHtml(['#card-dossier','#card-inspector-dialog-content','#card-lab-dossier'],failure);
    ['#card-dossier','#card-inspector-dialog-content','#card-lab-dossier'].forEach(selector => { const button = $(`[data-retry-card="${id}"]`, $(selector)); if(button)button.addEventListener('click',()=>showCard(id,{focusDetail:true,openSheet:narrowSelectionLayout(),trigger})); });
    toast(error.message);
  }
}
async function resolveDiscoveredAgents(registry) {
  if (registry?.status !== 'online' || !Array.isArray(registry.agents)) return [];
  return Promise.all(registry.agents.slice(0, 24).map(async agent => {
    try {
      return await api('/v1/agent-registry/resolve', {method:'POST', body:JSON.stringify({agentId:agent.actorId, role:'writer-studio-participant', requiredCapabilities:[]})});
    } catch(error) {
      return {requestedAgentId:agent.actorId, resolved:false, participationStatus:'not-participating', reason:{message:error.message}};
    }
  }));
}
function renderAvatars(){
  const roles = state.capabilities?.avatarRoleDefaults || [];
  const registry = state.agentRegistry || {}; const resolutions = state.agentResolutions || [];
  const roleCards = roles.map(role => `<div class="avatar role-template"><i></i><b>${esc(role.displayName)}</b><small>${esc(role.role.replaceAll('-',' '))}</small><em>Role template · unbound</em></div>`);
  const agentCards = (registry.agents || []).map(agent => {
    const resolution = resolutions.find(item => item.requestedAgentId === agent.actorId || item.actorId === agent.actorId);
    const eligible = resolution?.resolved === true && resolution?.participationStatus === 'eligible-not-invoked';
    const capabilities = (agent.publicCapabilities || []).slice(0, 2).map(item => item.id).join(' · ') || 'No public capability advertised';
    return `<div class="avatar registry-agent ${eligible ? 'is-eligible' : ''}"><i></i><b>${esc(agent.displayName)}</b><small>${esc(agent.actorId)} · Avatar ${esc(agent.avatarStatus || 'status unknown')}</small><span>${esc(capabilities)}</span><em>${eligible ? 'Eligible · not invoked' : 'Discovered · not participating'}</em></div>`;
  });
  $('#avatar-roster').innerHTML = [...roleCards, ...agentCards].join('') || '<div class="empty-state">No participant roles or Registry identities are available.</div>';
  const note = $('#avatar-registry-note'); if (!note) return;
  const eligibleCount = resolutions.filter(item => item.resolved === true && item.participationStatus === 'eligible-not-invoked').length;
  if (registry.status === 'online') {
    note.textContent = `${formatNumber(registry.count)} Registry ${registry.count === 1 ? 'identity' : 'identities'} discovered · ${formatNumber(eligibleCount)} eligible for an explicit role binding · none invoked. Discovery grants no writing or mutation authority.`;
    note.className = 'mode-readiness registry-online';
  } else if (registry.status === 'disabled') {
    note.textContent = 'Hapa Agent Registry is disabled. Role templates below are unbound and no Avatar participates.';
    note.className = 'mode-readiness';
  } else {
    note.textContent = `${registry.error?.message || 'Hapa Agent Registry is offline.'} Role templates remain unbound and no Avatar participates.`;
    note.className = 'mode-readiness registry-offline';
  }
  renderAvatarExecutor();
}
function renderAvatarExecutor(){
  const status = state.avatarExecutor || {};
  const statusNode = $('#avatar-executor-status');
  const bindingsNode = $('#avatar-executor-bindings');
  const verifyButton = $('#avatar-executor-verify');
  if (!statusNode || !bindingsNode || !verifyButton) return;
  const bindings = Array.isArray(status.bindings) ? status.bindings : [];
  const readyCount = Number(status.readyBindingCount || 0);
  const bindingCount = Number(status.bindingCount ?? bindings.length);
  if (status.available === true && readyCount > 0) {
    statusNode.textContent = `${formatNumber(readyCount)} of ${formatNumber(bindingCount)} explicit bindings verified against their hardened Hermes profile. No Avatar is participating until a sealed job completes.`;
    statusNode.className = 'mode-readiness avatar-runtime-ready';
  } else if (!bindingCount) {
    statusNode.textContent = 'No explicit hardened Hermes binding exists. Registry identities and role templates remain ineligible for execution; no Avatar participates.';
    statusNode.className = 'mode-readiness registry-offline';
  } else if (status.state === 'not-probed') {
    statusNode.textContent = `${formatNumber(bindingCount)} explicit ${bindingCount === 1 ? 'binding is' : 'bindings are'} stored but not currently verified. No Avatar participates until a fresh lifecycle probe and sealed job succeed.`;
    statusNode.className = 'mode-readiness registry-offline';
  } else {
    statusNode.textContent = `${formatNumber(bindingCount)} explicit ${bindingCount === 1 ? 'binding' : 'bindings'} · none currently verified. ${status.error?.message || 'The bound Hermes runtime or hardened profile did not pass verification.'} No fallback was used.`;
    statusNode.className = 'mode-readiness registry-offline';
  }
  bindingsNode.innerHTML = bindings.length ? bindings.map(binding => {
    const ready = binding.available === true;
    const stateLabel = ready ? 'Ready · not invoked' : binding.bindingStatus === 'disabled' ? 'Disabled · not participating' : `${String(binding.state || 'not-probed').replaceAll('-', ' ')} · not participating`;
    const error = binding.error?.message ? `<span>${esc(binding.error.message)}</span>` : '';
    return `<article class="avatar-executor-binding ${ready ? 'is-ready' : ''}"><i></i><div><b>${esc(binding.registryAgentId)}</b><small>${esc(binding.role)} · profile ${esc(binding.profileId)}</small>${error}<em>${esc(stateLabel)}</em></div></article>`;
  }).join('') : '<div class="empty-state">No eligible Avatar runtime binding has been recorded. Create one only after a dedicated no-MCP Hermes profile has been hardened and attested through the API or CLI.</div>';
  verifyButton.disabled = !bindingCount;
  verifyButton.title = bindingCount ? 'Probe each explicit binding without starting an Avatar run.' : 'A dedicated, hardened profile binding is required before verification.';
}
async function verifyAvatarExecutor(){
  const button = $('#avatar-executor-verify');
  const label = button.textContent;
  button.disabled = true; button.textContent = 'Verifying…';
  try {
    state.avatarExecutor = await api('/v1/avatar-executor?probe=true');
    renderAvatarExecutor();
    const ready = Number(state.avatarExecutor.readyBindingCount || 0);
    toast(ready ? `${formatNumber(ready)} hardened Avatar binding${ready === 1 ? '' : 's'} verified · no run started` : 'No Avatar binding passed verification · no fallback used');
  } catch(error) {
    state.avatarExecutor = {state:'unavailable',available:false,bindingCount:0,readyBindingCount:0,bindings:[],fallbackPolicy:'explicit-only',error:{message:error.message}};
    renderAvatarExecutor(); toast(error.message);
  } finally {
    button.textContent = label;
    renderAvatarExecutor();
  }
}
function formList(form, name, pattern = /[;,]/) {
  return String(form.get(name) || '').split(pattern).map(item => item.trim()).filter(Boolean);
}
function buildCouncilRequest(formNode) {
  const form = new FormData(formNode);
  const request = {
    projectId: state.projectId,
    mode: form.get('mode'),
    executionPath: form.get('executionPath') || 'deterministic',
    unitType: form.get('unitType'),
    developmentStage: form.get('developmentStage'),
    changeBudget: form.get('changeBudget'),
    cardIds: formList(form, 'cardIds'),
    satisfiedCardIds: formList(form, 'satisfiedCardIds'),
    activationBundleIds: formList(form, 'activationBundleIds'),
    intentStatement: form.get('intentStatement'),
    observedSymptoms: formList(form, 'observedSymptoms', /[;]/),
    protectedInvariants: formList(form, 'protectedInvariants', /[;]/),
    context: form.get('context'),
    writing: form.get('writing'),
  };
  for (const key of ['cardIds', 'satisfiedCardIds', 'activationBundleIds', 'protectedInvariants']) {
    if (!request[key].length) delete request[key];
  }
  if (!request.writing) delete request.writing;
  return request;
}
function showCouncilError(error = null) {
  const node = $('#council-error');
  node.hidden = !error;
  node.textContent = error?.message || String(error || '');
}
async function runCouncil(event){
  event.preventDefault();
  const formNode=event.currentTarget; const request=buildCouncilRequest(formNode); const mode=request.mode; const executionPath=request.executionPath;
  const modeStatus=state.readiness?.modes?.[mode]; const button=$('#convene-button'); const previewButton=$('#route-preview-button');
  showCouncilError();
  const providerReady=state.readiness?.operations?.cardReasoning?.available===true;
  if(mode!=='evaluate'||(executionPath==='verified-provider'&&!providerReady)){ showCouncilError(new Error(executionPath==='verified-provider'?'Verify the selected production provider before running genuine Card reasoning.':(modeStatus?.reason||'This mode is unavailable because readiness was not verified.'))); return; }
  formNode.setAttribute('aria-busy','true'); button.disabled=true; previewButton.disabled=true; button.textContent=executionPath==='verified-provider'?'Running Card protocols…':'Preparing evidence…';
  $('#council-result').innerHTML=`<div class="empty-state">${executionPath==='verified-provider'?'The verified provider is evaluating exact source spans through each selected Card protocol…':'The deterministic engine is validating the explicit Card candidates and typed gates…'}</div>`;
  try { const result=await api('/v1/runs',{method:'POST',body:JSON.stringify(request)}); renderCouncilResult(result); await loadChanges(); await loadEvents(); }
  catch(error){ showCouncilError(error); $('#council-result').innerHTML=`<div class="empty-state">No run was created. ${esc(error.message)}</div>`; }
  finally { formNode.removeAttribute('aria-busy'); renderModeReadiness(); }
}
async function previewCardRoute(){
  const formNode=$('#council-form'); const request=buildCouncilRequest(formNode); const button=$('#route-preview-button'); const runButton=$('#convene-button');
  showCouncilError();
  if(request.executionPath==='verified-provider'&&!semanticRouteReady()){ showCouncilError(new Error('Verify the selected production provider before previewing semantic Card routing.')); return; }
  formNode.setAttribute('aria-busy','true'); button.disabled=true; runButton.disabled=true; button.textContent='Routing through 160 Cards…';
  $('#council-result').innerHTML=`<div class="empty-state">${request.executionPath==='verified-provider'?'The verified provider is comparing exact source evidence against the complete Wisdom catalog.':'The Studio is validating explicit Card candidates and typed gates; automatic word-overlap routing is disabled.'} No manuscript, proposal, or Experience record will be changed.</div>`;
  try {
    const result=await api('/v1/card-routes/preview',{method:'POST',body:JSON.stringify(request)});
    renderRoutePreview(result);
  } catch(error) {
    showCouncilError(error);
    $('#council-result').innerHTML=`<div class="empty-state">No route preview was produced. ${esc(error.message)}</div>`;
  } finally {
    formNode.removeAttribute('aria-busy'); button.textContent='Preview Card route'; renderModeReadiness();
  }
}
function normalizedRoutePreview(payload) {
  const providerResponse = payload?.providerResponse || payload?.routeInvocation?.providerResponse || payload?.invocation?.providerResponse || {};
  const result = payload?.routeResult || payload?.result || providerResponse?.result || payload?.route || payload || {};
  const selected = Array.isArray(payload?.selected) ? payload.selected : (Array.isArray(result?.selected) ? result.selected : []);
  const rejected = Array.isArray(payload?.rejected) ? payload.rejected : (Array.isArray(result?.rejected) ? result.rejected : []);
  const execution = payload?.executionProvenance || providerResponse?.executionProvenance || payload?.execution || result?.executionProvenance || {};
  const authority = payload?.authority || providerResponse?.authority || result?.authority || {};
  const gate = payload?.gates?.dependency || result?.gates?.dependency || payload?.dependencyGate || payload?.dependencyPlan || payload?.gate || result?.dependencyGate || result?.dependencyPlan || result?.gate || {};
  const noCardReason = payload?.noCard?.rationale ?? result?.noCard?.rationale ?? payload?.noCardReason ?? result?.noCardReason ?? null;
  const statedOutcome = String(payload?.outcome || result?.outcome || '').toLowerCase();
  const outcome = statedOutcome.includes('no-card') || statedOutcome.includes('no_card') || !selected.length ? 'no-card' : 'cards-selected';
  const suppliedCounts = payload?.decisionCounts?.rejectionReasons || result?.decisionCounts?.rejectionReasons || payload?.rejectionReasonCounts || payload?.rejectionCounts || result?.rejectionReasonCounts || result?.rejectionCounts;
  const rejectionCounts = suppliedCounts && typeof suppliedCounts === 'object' ? suppliedCounts : rejected.reduce((counts, item) => {
    const code = item?.reasonCode || item?.reason || 'unspecified'; counts[code] = (counts[code] || 0) + 1; return counts;
  }, {});
  return {
    payload, result, selected, rejected, execution, authority, gate, noCardReason, outcome, rejectionCounts,
    routeId: payload?.routeId || result?.routeId || providerResponse?.routeId || '',
    resultDigest: payload?.recordDigest || result?.recordDigest || payload?.resultDigest || result?.resultDigest || '',
    catalogDecisionCount: payload?.decisionCounts?.total || result?.decisionCounts?.total || payload?.catalogDecisionCount || result?.catalogDecisionCount || selected.length + rejected.length,
    avatarParticipation: payload?.avatarParticipation || authority?.avatarParticipation || execution?.avatarParticipation || 'not-invoked',
  };
}
function renderRouteEvidence(items) {
  return (items || []).map(item => `<blockquote>“${esc(item.quote)}” <small>${item.startOffset ?? '—'}–${item.endOffset ?? '—'} · exact source</small></blockquote>`).join('') || '<p class="fine-print">No exact evidence span was returned.</p>';
}
function renderRouteGate(gate, selected) {
  const hasGate = gate && Object.keys(gate).length > 0;
  const status = gate?.gateStatus || gate?.status || (selected.length ? 'ready' : 'no selection');
  const runnable = gate?.runnableNowCardIds || gate?.runnableCardIds || [];
  const scheduled = gate?.autoScheduledPrerequisiteIds || gate?.scheduledPrerequisiteIds || [];
  const blocked = gate?.blockedRequestedCards || gate?.blockedCards || [];
  const blockedText = blocked.map(item => typeof item === 'string' ? item : `${item.cardId || 'Card'} → ${(item.missingRequires || item.missingPrerequisites || []).join(', ') || 'waiting'}`).join(' · ');
  return `<section class="route-gate"><div class="route-section-heading"><span class="kicker">HARD-GATE PLAN</span><strong>${esc(String(status).replaceAll('-', ' '))}</strong></div>${hasGate?`<div class="route-gate-grid"><p><span>Runnable now</span><strong>${esc(runnable.join(', ') || 'None')}</strong></p><p><span>Prerequisites scheduled</span><strong>${esc(scheduled.join(', ') || 'None')}</strong></p><p><span>Waiting</span><strong>${esc(blockedText || 'None')}</strong></p><p><span>Deadlock</span><strong>${gate.deadlock === true ? 'Detected' : 'No'}</strong></p></div>`:'<p class="fine-print">No hard prerequisites were reported for this preview.</p>'}</section>`;
}
function renderRoutePreview(payload) {
  const route = normalizedRoutePreview(payload);
  const selectedCards = route.selected.map(item => {
    const definition = state.cards.find(card => card.cardId === item.cardId);
    const confidence = typeof item.confidence === 'number' ? `${Math.round(item.confidence * 100)}% confidence` : 'confidence not supplied';
    return `<article class="route-card route-card-${esc(item.role || 'companion')}"><div class="route-card-head"><span class="route-role">${esc(item.role || 'selected')}</span><span class="mono">${esc(confidence)}</span></div><h3>${esc(item.cardId)}${definition?.name?` · ${esc(definition.name)}`:''}</h3><p>${esc(item.rationale || item.routeReason || 'Selected by the semantic Card router.')}</p>${renderRouteEvidence(item.evidence)}<p class="fine-print">${esc(item.decisionSource || 'route proposal')} · ${esc(item.cardRevisionId || 'revision not returned')}</p></article>`;
  }).join('');
  const rejectionEntries = Object.entries(route.rejectionCounts).sort((left, right) => right[1] - left[1]);
  const rejectionSummary = rejectionEntries.length ? rejectionEntries.map(([reason, count]) => `<span><b>${formatNumber(count)}</b>${esc(String(reason).replaceAll('-', ' '))}</span>`).join('') : '<span><b>0</b>no rejections reported</span>';
  const detailedRejections = route.rejected.filter(item => item.reasonCode !== 'not-nominated-by-provider').slice(0, 8);
  const rejectionDetails = detailedRejections.length ? `<details class="route-rejections"><summary>Why the strongest alternatives were not selected</summary>${detailedRejections.map(item => `<p><strong>${esc(item.cardId)} · ${esc(String(item.reasonCode || 'rejected').replaceAll('-', ' '))}</strong><br>${esc(item.rationale || '')}</p>`).join('')}</details>` : '';
  const providerIdValue = route.execution.providerId || 'not returned';
  const modelIdValue = route.execution.modelId || 'not returned';
  const providerParticipated = providerIdValue !== 'not returned' || modelIdValue !== 'not returned';
  const outcomeTitle = route.outcome === 'no-card' ? 'No Card is the honest route' : `${route.selected.length} Card${route.selected.length === 1 ? '' : 's'} selected`;
  const outcomeCopy = route.outcome === 'no-card' ? (route.noCardReason || 'No Card had enough specific source evidence to activate.') : 'Each selected Card is grounded in an exact source span and remains a proposal until a run is requested.';
  $('#council-result').innerHTML=`<div class="route-outcome is-${route.outcome}"><span class="kicker">ROUTE PREVIEW · ${esc(route.outcome.replace('-', ' '))}</span><h2>${esc(outcomeTitle)}</h2><p>${esc(outcomeCopy)}</p></div><section class="route-participation"><div><span>Provider / model</span><strong>${esc(providerIdValue)} / ${esc(modelIdValue)}</strong><small>${providerParticipated?'Participated in this route proposal':'No provider identity was returned'}</small></div><div><span>Avatar participation</span><strong>${esc(route.avatarParticipation)}</strong><small>No resolved Avatar is claimed by this preview</small></div></section>${route.selected.length?`<section class="route-selected"><div class="route-section-heading"><span class="kicker">SELECTED LENSES</span><strong>Maximum three</strong></div>${selectedCards}</section>`:''}${renderRouteGate(route.gate, route.selected)}<section class="route-rejection-summary"><div class="route-section-heading"><span class="kicker">REJECTION ACCOUNTING</span><strong>${formatNumber(route.catalogDecisionCount)} catalog decisions</strong></div><div class="route-reason-counts">${rejectionSummary}</div>${rejectionDetails}</section><p class="fine-print route-digest">${route.routeId?`Route ${esc(route.routeId)} · `:''}${route.resultDigest?`sealed ${esc(route.resultDigest)}`:'Preview only · no manuscript, proposal, or Experience write'}</p>`;
}
function dissentObservationValue(value) {
  if (value === null || value === undefined) return 'not supplied';
  if (typeof value === 'string') return value;
  return JSON.stringify(value);
}

function renderCouncilDissent(synthesis) {
  if (!synthesis || !Array.isArray(synthesis.disagreements)) return '';
  const counts = synthesis.summary?.countsByCategory || {};
  const categories = ['scope','goal','evidence','mechanism','true-tradeoff'];
  const countCards = categories.map(category => `<div><b>${formatNumber(counts[category] || 0)}</b><span>${esc(category.replaceAll('-', ' '))}</span></div>`).join('');
  const records = synthesis.disagreements.map(item => {
    const observations = (item.observations || []).map(observation => `<p><strong>${esc(observation.field)}:</strong> ${esc(dissentObservationValue(observation.seatA))} ↔ ${esc(dissentObservationValue(observation.seatB))}</p>`).join('');
    const experiment = item.experiment || {};
    const route = item.resolutionRoute === 'human:creative-director' ? 'Human Creative Director must choose the protected value or defer.' : 'Cheapest bounded discriminating experiment proposed; no action is preferred.';
    return `<article class="dissent-record is-${esc(item.category)}"><span class="kicker">${esc(item.category.replaceAll('-', ' '))} · UNRESOLVED</span><h4>Co-equal Card seats</h4><div class="dissent-seats"><div class="dissent-seat">${esc(item.seatA.role)} · ${esc(item.seatA.cardId)} · ${esc(item.seatA.cardRevisionId)}</div><div class="dissent-seat">${esc(item.seatB.role)} · ${esc(item.seatB.cardId)} · ${esc(item.seatB.cardRevisionId)}</div></div><p>${esc(item.classificationRationale)}</p>${observations}<div class="dissent-experiment"><strong>${esc(experiment.kind?.replaceAll('-', ' ') || 'bounded experiment')} · cost rank ${formatNumber(experiment.estimatedCostRank || 0)}</strong><p>${esc(experiment.question || '')}</p><p>${esc((experiment.procedure || []).join(' · '))}</p><small>${esc(experiment.decisionSignal || '')}</small></div><p><strong>Route:</strong> ${esc(route)}</p></article>`;
  }).join('');
  const directorQueue = (synthesis.creativeDirectorQueue || []).map(item => `<p><strong>${esc(item.route)}</strong> · ${esc(item.reason)} · ${esc(item.requiredDecision.replaceAll('-', ' '))}</p>`).join('');
  return `<section class="council-dissent" aria-label="Card Council dissent synthesis"><div class="council-dissent-heading"><div><span class="kicker">SEALED DISSENT SYNTHESIS</span><h3>Keep disagreements distinct</h3></div><strong>${formatNumber(synthesis.summary?.unresolvedCount || 0)} unresolved</strong></div><div class="dissent-counts">${countCards}</div><div class="dissent-records">${records || '<div class="empty-state">The co-equal Card seats recorded no structural disagreements.</div>'}</div>${directorQueue ? `<div class="dissent-director-queue"><span class="kicker">HUMAN CREATIVE DIRECTOR QUEUE</span>${directorQueue}</div>` : ''}<p class="dissent-authority"><strong>No averaged verdict. No preferred action.</strong> Every Card seat remains co-equal; experiments are proposals only. The synthesis cannot write prose, accept a revision, or mutate the accepted manuscript head.</p></section>`;
}

function renderCouncilResult(result){
  const txCandidate=result.revisionTransaction; const tx=txCandidate&&typeof txCandidate==='object'&&Object.keys(txCandidate).length?txCandidate:null; const execution=result.execution || {}; const runs=Array.isArray(result.cardRuns)?result.cardRuns:[];
  const providerParticipated=Boolean(execution.providerId||execution.providerParticipants?.length);
  const participantText=providerParticipated?`Verified ${execution.providerId||'provider'} / ${execution.modelId||'model'} participated; no resolved Avatar participated`:'No Avatar or model participated';
  const noCardReason=result.noCard?.rationale||result.route?.noCard?.rationale||result.noCardReason||result.route?.noCardReason||'';
  const noCard=result.outcome==='no-card'||result.outcome==='no_card'||(!runs.length&&!tx);
  const title=noCard?'No Card selected':(providerParticipated?'Sealed Card protocol records':'Deterministic analysis packet');
  const cards=runs.map(run=>{
    const score=run.anchoredScore||run.scoreAnchor||run.score||null;
    const action=run.action?.summary||run.oneBoundedAction||'';
    const success=typeof run.successTest==='object'?`${run.successTest.method} — ${run.successTest.criterion}`:run.successTest||'';
    const preserve=run.preserveNote||(Array.isArray(run.preserve)?run.preserve.join(' · '):(run.preserve||''));
    const evidence=[...(run.evidence||[])].map(item=>`<blockquote>“${esc(item.quote)}” <small>${item.startOffset}–${item.endOffset} · exact source</small></blockquote>`).join('')||'<p class="fine-print">No evidence span was sealed.</p>';
    const counter=(run.counterevidence||[]).map(item=>`<blockquote class="counter">“${esc(item.quote)}” <small>counterevidence · ${item.startOffset}–${item.endOffset}</small></blockquote>`).join('');
    const guardrails=(run.guardrailChecks||[]).map(item=>`<li><strong>${esc(item.status)}</strong> · ${esc(item.guardrail)} — ${esc(item.rationale)}</li>`).join('');
    return `<article class="run-card"><span class="truth-label">${esc(run.role)} · PRIORITY ${run.priorityScore??'—'} · ${esc(run.participantType||'unknown')}</span><h4>${esc(run.cardId)}</h4><p>${esc(run.applicabilityRationale||'')}</p>${score!==null?`<p><strong>Card score ${esc(score.value)} / 4:</strong> ${esc(score.anchorText||score.label||'')}<br><small>${esc(score.rationale||'')}</small></p>`:''}<p>${esc(run.diagnosis)}</p>${evidence}${counter}<p><strong>Bounded action:</strong> ${esc(action)}</p><p><strong>Preserve:</strong> ${esc(preserve)}</p><p><strong>Success test:</strong> ${esc(success)}</p>${guardrails?`<ul>${guardrails}</ul>`:''}${run.recordDigest?`<p class="fine-print">Sealed ${esc(run.recordDigest)}</p>`:''}</article>`;
  }).join('');
  const noCardPanel=noCard?`<div class="route-outcome is-no-card"><span class="kicker">HONEST ROUTE</span><h3>No Card had enough evidence to activate</h3><p>${esc(noCardReason||'Widen the bounded context or choose a Card explicitly if you want to test a specific hypothesis.')}</p></div>`:'';
  const hypothesis=tx?`<div class="hypothesis"><span class="kicker">UNCONFIRMED REVISION HYPOTHESIS</span><p>${esc(tx.rootCauseHypothesis||'')}</p><strong>${esc(tx.boundedAction||'')}</strong></div>`:'';
  const dissent=renderCouncilDissent(result.dissentSynthesis);
  const proposal=result.proposalId&&tx?`<p class="fine-print">Accepting this records a plan decision in Card Experience. It does not rewrite manuscript prose.</p><button class="secondary" type="button" data-proposal="${esc(result.proposalId)}">Accept as revision plan</button>`:'';
  $('#council-result').innerHTML=`<span class="truth-label">${esc(result.mode||'evaluate')} · ${esc(result.runId||'no run id')} · ${esc(execution.state||'unknown')}</span><h2>${esc(title)}</h2><p class="truth-warning"><strong>${esc(participantText)}.</strong> ${esc(result.truthBoundary||'No hidden writing change was authorized.')}</p>${noCardPanel}${cards}${dissent}${hypothesis}${proposal}`;
  const proposalButton=$('[data-proposal]');
  if(proposalButton)proposalButton.addEventListener('click',async event=>{try{await api(`/v1/proposals/${event.currentTarget.dataset.proposal}/decision`,{method:'POST',body:JSON.stringify({decision:'accept',rationale:'Accepted as a bounded revision plan; no prose was silently changed.'})});toast('Revision plan accepted and attached to Card Experience; prose unchanged');await refreshAll();}catch(error){toast(error.message);}});
}
function revisionDecisionFor(proposalId) {
  return (state.revisionHeadHistory?.items || []).find(item => item?.proposalType === 'branch-diff' && item?.proposalId === proposalId) || null;
}

function revisionDiffById(diffId) {
  return (state.revisionBranch?.diffs || []).find(item => item.diffId === diffId) || null;
}

async function loadRevisionControl() {
  if (!state.projectId) return;
  try {
    const [head, branches, history] = await Promise.all([
      api(`/v1/projects/${state.projectId}/revision-head`),
      api(`/v1/projects/${state.projectId}/revision-branches`),
      api(`/v1/projects/${state.projectId}/revision-head/history?limit=500`),
    ]);
    state.revisionHead = head;
    state.revisionBranches = branches;
    state.revisionHeadHistory = history;
    const branchIds = (branches.items || []).map(item => item.branchId);
    if (!branchIds.includes(state.selectedRevisionBranchId)) state.selectedRevisionBranchId = branchIds[0] || null;
    state.revisionBranch = state.selectedRevisionBranchId ? await api(`/v1/projects/${state.projectId}/revision-branches/${encodeURIComponent(state.selectedRevisionBranchId)}?includeDiffs=true`) : null;
    state.revisionDiffContents = {};
    renderRevisionControl();
    renderContextBar();
  } catch (error) {
    state.revisionHead = null; state.revisionBranches = null; state.revisionBranch = null; state.revisionHeadHistory = null; state.revisionDiffContents = {};
    $('#revision-head-summary').textContent = error.message;
    $('#revision-branch-list').innerHTML = '<div class="empty-state">Revision controls are unavailable for this project.</div>';
    $('#revision-branch-detail').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    renderContextBar();
  }
}

function renderRevisionControl() {
  const head = state.revisionHead?.acceptedHead;
  if (!head) return;
  const decisionCount = state.revisionHeadHistory?.count || 0;
  $('#revision-head-summary').innerHTML = `<strong>Accepted head</strong> · ${formatNumber(head.wordCount)} words · <span class="mono">${esc(head.manuscriptVersionId)} · ${esc(head.manuscriptDigest.slice(0,16))}…</span> · ${formatNumber(decisionCount)} explicit human decision${decisionCount === 1 ? '' : 's'}`;
  const branches = state.revisionBranches?.items || [];
  $('#revision-branch-list').innerHTML = branches.length ? branches.map(branch => `<button class="revision-branch-row ${branch.branchId === state.selectedRevisionBranchId ? 'selected' : ''}" type="button" data-revision-branch="${esc(branch.branchId)}"><span>BRANCH · PROPOSAL ONLY</span><strong>${esc(branch.branchKey)}</strong><small>${esc(branch.createdAt)}<br>${esc(branch.recordDigest.slice(0,16))}…</small></button>`).join('') : '<div class="empty-state">No rewrite branches yet. Generated variants will be stored here without changing the manuscript.</div>';
  $$('.revision-branch-row').forEach(button => button.addEventListener('click', () => selectRevisionBranch(button.dataset.revisionBranch)));
  const branch = state.revisionBranch;
  if (!branch) {
    $('#revision-branch-detail').innerHTML = '<div class="empty-state">Select a branch to inspect exact lineage and diffs.</div>';
    return;
  }
  const diffs = branch.diffs || [];
  const diffCards = diffs.map(diff => {
    const summary = diff.semanticSummary || {};
    const decision = revisionDecisionFor(diff.diffId);
    const effects = (summary.narrativeEffects || []).map(item => `<li>${esc(item)}</li>`).join('');
    const risks = (summary.continuityRisks || []).map(item => `<li>${esc(item)}</li>`).join('');
    const spans = (diff.changedSpans || []).map(span => `<li><strong>${esc(span.operation)}</strong> · base ${formatNumber(span.baseStartOffset)}–${formatNumber(span.baseEndOffset)} · target ${formatNumber(span.targetStartOffset)}–${formatNumber(span.targetEndOffset)}</li>`).join('');
    const previewItems = (state.patchPreviews?.items || []).filter(item => item.diffId === diff.diffId);
    const partialItems = (state.partialMerges?.items || []).filter(item => item.diffId === diff.diffId);
    const previewAction = `<div class="patch-preview-entry-action"><button class="secondary compact" type="button" data-create-patch-preview="${esc(diff.diffId)}">${previewItems.length ? 'Create another exact impact preview' : 'Create exact impact preview'}</button>${previewItems.length ? `<span class="mono">${formatNumber(previewItems.length)} append-only preview${previewItems.length === 1 ? '' : 's'}</span>` : ''}</div>`;
    const partialGate = partialItems.length ? `<div class="partial-derived-gate" role="status"><strong>Partial decision recorded · original full diff cannot be accepted</strong><span>${formatNumber(partialItems.length)} append-only partial decision${partialItems.length === 1 ? '' : 's'} preserve both accepted and discarded exact spans.</span><p>Create a new derived snapshot, BranchDiff, and Patch Preview from the read-only projection before any separate accepted-head decision. Rejecting this original full diff remains available.</p></div>` : '';
    const openGate = partialItems.length
      ? `<div class="revision-human-gate"><label><span>Human rejection rationale</span><textarea rows="2" data-revision-rationale placeholder="Explain why the original full diff is closed in favor of a derived partial diff"></textarea></label><div class="button-row"><button class="ghost compact" type="button" data-revision-decision="reject" data-revision-diff="${esc(diff.diffId)}">Reject original diff, preserve lineage</button></div><p class="fine-print">No acceptance control is exposed for this source diff after a partial selection.</p></div>`
      : `<div class="revision-human-gate"><label><span>Human decision rationale</span><textarea rows="2" data-revision-rationale placeholder="Explain why this bounded patch should be accepted or rejected"></textarea></label><div class="button-row"><button class="primary compact" type="button" data-revision-decision="accept" data-revision-diff="${esc(diff.diffId)}">Accept as new manuscript version</button><button class="ghost compact" type="button" data-revision-decision="reject" data-revision-diff="${esc(diff.diffId)}">Reject, preserve lineage</button></div><p class="fine-print">Accept appends a new accepted manuscript version. It never overwrites this baseline or candidate.</p></div>`;
    const decided = decision ? `<div class="revision-decision-seal is-${esc(decision.decision)}"><strong>${esc(decision.decision.toUpperCase())}</strong><span>${esc(decision.rationale)}</span><small>${esc(decision.actorId)} · ${esc(decision.createdAt)} · ${esc(decision.recordDigest)}</small></div>` : `${partialGate}${openGate}`;
    return `<article class="revision-diff-card" data-diff-card="${esc(diff.diffId)}"><span class="truth-label">DIFF ${formatNumber(diff.changedSpans?.length || 0)} CHANGED SPANS · PROPOSAL ONLY</span><h4>${esc(summary.summary || diff.diffId)}</h4><p>${esc(summary.intent || '')}</p><div class="revision-diff-columns"><div><b>Narrative effects</b><ul>${effects || '<li>None declared</li>'}</ul></div><div><b>Continuity risks</b><ul>${risks || '<li>None declared</li>'}</ul></div></div><p class="fine-print">Affected story objects: ${(diff.affectedStoryObjectIds || []).map(esc).join(' · ') || 'none'}<br>Candidate ${esc(diff.target?.manuscriptVersionId || 'unknown')} · ${esc(diff.target?.snapshotDigest || '')}</p><details class="revision-span-list"><summary>Inspect exact changed-span map</summary><ol>${spans}</ol></details><div class="revision-exact-patch" data-diff-content="${esc(diff.diffId)}"><button class="secondary compact" type="button" data-load-revision-diff="${esc(diff.diffId)}">Load integrity-verified unified diff</button></div>${previewAction}${decided}</article>`;
  }).join('');
  $('#revision-branch-detail').innerHTML = `<span class="truth-label">${esc(branch.branchId)} · IMMUTABLE BASELINE</span><h3>${esc(branch.branchKey)}</h3><p class="fine-print">Base ${esc(branch.baseline.manuscriptVersionId)} · ${esc(branch.baseline.manuscriptDigest)}<br>Branch sealed ${esc(branch.recordDigest)}</p>${diffCards || '<div class="empty-state">This branch has no proposed diff yet.</div>'}`;
  $$('[data-load-revision-diff]', $('#revision-branch-detail')).forEach(button => button.addEventListener('click', () => loadRevisionDiffContent(button.dataset.loadRevisionDiff)));
  $$('[data-create-patch-preview]', $('#revision-branch-detail')).forEach(button => button.addEventListener('click', () => startPatchPreviewDraft(button.dataset.createPatchPreview)));
  $$('[data-revision-decision]', $('#revision-branch-detail')).forEach(button => button.addEventListener('click', () => decideRevisionHead(button.dataset.revisionDiff, button.dataset.revisionDecision, button)));
}

async function selectRevisionBranch(branchId, {unguarded = false} = {}) {
  if (!state.projectId || branchId === state.selectedRevisionBranchId) return;
  if (draftDirty && !unguarded) { guardUnsavedDraft(() => selectRevisionBranch(branchId, {unguarded:true})); return; }
  state.selectedRevisionBranchId = branchId;
  state.revisionDiffContents = {};
  try {
    state.revisionBranch = await api(`/v1/projects/${state.projectId}/revision-branches/${encodeURIComponent(branchId)}?includeDiffs=true`);
    renderRevisionControl();
  } catch (error) { toast(error.message); await loadRevisionControl(); }
}

async function loadRevisionDiffContent(diffId) {
  const diff = revisionDiffById(diffId); const referenceId = diff?.diffArtifact?.referenceId;
  if (!referenceId) return toast('This diff has no sealed patch artifact');
  const card = $$('[data-diff-card]', $('#revision-branch-detail')).find(item => item.dataset.diffCard === diffId);
  const target = card?.querySelector('[data-diff-content]');
  if (!target) return;
  target.innerHTML = '<span class="mono">Verifying exact patch artifact…</span>';
  try {
    const result = await api(`/v1/projects/${state.projectId}/content-artifacts/${encodeURIComponent(referenceId)}/content?representation=text`);
    state.revisionDiffContents[diffId] = result.content;
    target.innerHTML = `<div class="revision-patch-heading"><strong>Verified unified diff</strong><span class="mono">sha256:${esc(result.artifactDigest)}</span></div><pre>${esc(result.content)}</pre>`;
  } catch (error) { target.innerHTML = `<p class="form-error">${esc(error.message)}</p>`; }
}

async function decideRevisionHead(diffId, decision, button) {
  const diff = revisionDiffById(diffId); const head = state.revisionHead?.acceptedHead; if (!diff || !head) return toast('Refresh revision control before deciding');
  const card = button.closest('[data-diff-card]'); const rationale = String(card?.querySelector('[data-revision-rationale]')?.value || '').trim();
  if (!rationale) return toast('Record a human rationale before deciding');
  const label = button.textContent; $$('[data-revision-decision]', card).forEach(item => item.disabled = true); button.textContent = decision === 'accept' ? 'Appending accepted version…' : 'Sealing rejection…';
  const tail = state.revisionHead?.decisionTail;
  try {
    const result = await api(`/v1/projects/${state.projectId}/revision-head/decisions`, {method:'POST', body:JSON.stringify({decisionId:`ui-head-decision-${Date.now()}`, proposalType:'branch-diff', proposalId:diffId, decision, expectedHeadVersionId:head.manuscriptVersionId, expectedHeadDigest:head.manuscriptDigest, expectedDecisionId:tail?.decisionId || null, expectedDecisionDigest:tail?.decisionDigest || null, rationale})});
    const moved = result.decision?.authority?.acceptedHeadMutationPerformed === true;
    toast(moved ? 'Accepted as a new manuscript version · immutable history preserved' : 'Rejection sealed · proposal lineage preserved');
    if (moved) await Promise.all([loadManuscript(), loadStory(), loadChanges(), loadRevisionPass()]);
    await Promise.all([loadRevisionControl(), loadEvents()]);
  } catch (error) { toast(error.message); await loadRevisionControl(); }
  finally { button.textContent = label; }
}

async function recoverRevisionControl() {
  if (!state.projectId) return; const button = $('#revision-control-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try { const result = await api(`/v1/projects/${state.projectId}/revision-control/verify`); toast(result.valid ? `Revision lineage verified · ${formatNumber(result.branchCount)} branches · ${formatNumber(result.diffCount)} diffs` : 'Revision lineage requires attention'); await loadRevisionControl(); }
  catch (error) { toast(error.message); }
  finally { button.disabled = false; button.textContent = label; }
}

const patchPreviewCreateVersion = 'hapa.patch-preview-create-request.v1';
const patchPreviewRevisionVersion = 'hapa.patch-preview-revision-request.v1';
const patchPreviewOperationVersion = 'hapa.patch-preview-operation.v1';
const patchPreviewImpactCategories = [
  ['characters','Characters'], ['scenes','Scenes'], ['threads','Narrative threads'],
  ['timelineStates','Timeline state'], ['knowledgeStates','Knowledge state'],
  ['worldStates','World state'], ['continuityStates','Continuity state'],
];

async function loadPatchPreviews(focusDetail = false) {
  if (!state.projectId) return;
  const panel = $('#patch-preview-panel'); panel.setAttribute('aria-busy','true');
  $('#patch-preview-status').textContent = 'Loading append-only exact impact previews…';
  try {
    state.patchPreviews = await api(`/v1/projects/${state.projectId}/patch-previews`, {cache:'no-store'});
    const ids = (state.patchPreviews.items || []).map(item => item.proposalId);
    if (!ids.includes(state.selectedPatchPreviewId)) state.selectedPatchPreviewId = ids[0] || null;
    state.patchPreview = state.selectedPatchPreviewId
      ? await api(`/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(state.selectedPatchPreviewId)}`, {cache:'no-store'})
      : null;
    state.patchPreviewDraftMode = null; state.patchPreviewDraftDiffId = null; state.patchPreviewTemplate = null;
    renderPatchPreview();
    if (state.revisionBranch) renderRevisionControl();
    if (focusDetail) focusSoon($('#patch-preview-detail'));
  } catch (error) {
    state.patchPreviews = null; state.patchPreview = null;
    $('#patch-preview-status').textContent = error.message;
    $('#patch-preview-list').innerHTML = '<div class="empty-state">Impact preview history is unavailable.</div>';
    $('#patch-preview-detail').innerHTML = `<div class="empty-state">⚠ ${esc(error.message)}</div>`;
  } finally { panel.removeAttribute('aria-busy'); }
}

function renderPatchPreviewList() {
  const items = state.patchPreviews?.items || [];
  $('#patch-preview-list').innerHTML = items.length ? items.map(item => {
    const selected = item.proposalId === state.selectedPatchPreviewId;
    const counts = item.impactCounts || {};
    return `<button class="patch-preview-row ${selected ? 'selected' : ''}" type="button" data-patch-preview="${esc(item.proposalId)}" aria-pressed="${selected}"><span>${item.staleHead ? 'BLOCKED · STALE HEAD' : 'PROPOSAL ONLY · EXACT DIFF'}</span><strong>${esc(item.title)}</strong><small>revision ${formatNumber(item.revisionNumber)} · ${formatNumber(item.selectedOperationCount)} selected operations<br>${formatNumber(counts.characters)} characters · ${formatNumber(counts.scenes)} scenes · ${formatNumber(counts.worldStates)} world records<br>${esc(String(item.recordDigest).slice(0,16))}…</small></button>`;
  }).join('') : '<div class="empty-state">No impact previews yet. Choose “Create exact impact preview” on a branch diff below.</div>';
  $$('[data-patch-preview]', $('#patch-preview-list')).forEach(button => button.addEventListener('click', () => selectPatchPreview(button.dataset.patchPreview)));
}

function patchPreviewReasonHtml(reasons = []) {
  return reasons.map(reason => `<li><strong>${esc(String(reason.code || 'dependency').replaceAll('-', ' '))}</strong>${reason.evidenceClass ? ` · ${esc(reason.evidenceClass)}` : ''}${reason.detail ? `<br>${esc(reason.detail)}` : ''}</li>`).join('');
}

function patchPreviewImpactHtml(preview) {
  const impacts = preview.impact?.impacts || {}; const coverage = preview.impact?.coverage || {};
  return patchPreviewImpactCategories.map(([key,label]) => {
    const items = impacts[key] || []; const status = coverage[key] || {status:'unavailable'};
    const list = items.map(item => `<li class="patch-impact-item"><strong>${esc(item.label || item.itemId)}</strong><span>${esc(item.itemType || key)} · ${esc(item.impactClass || item.truthStatus || 'dependency review')}</span><small>${esc(item.itemId)} · ${esc(String(item.recordDigest || '').slice(0,16))}…</small><ul>${patchPreviewReasonHtml(item.reasons)}</ul></li>`).join('');
    return `<section class="patch-impact-group" aria-labelledby="patch-impact-${esc(key)}"><div><h4 id="patch-impact-${esc(key)}">${esc(label)} · ${formatNumber(items.length)}</h4><span class="patch-coverage">${esc(String(status.status || 'unavailable').replaceAll('-', ' '))}</span></div><p>${esc(status.detail || (items.length ? 'Exact dependency records shown.' : 'No independently linked record is currently modeled.'))}</p><ul>${list || '<li class="empty-state">◇ No independently linked record. This is not a proof of no impact.</li>'}</ul></section>`;
  }).join('');
}

function patchPreviewBoundaryImpactHtml(preview) {
  const impacts = preview.impact?.impacts || {};
  const coverage = preview.impact?.coverage || {};
  const memoryCount = (impacts.knowledgeStates || []).length + (impacts.continuityStates || []).length;
  const identityCount = (impacts.characters || []).length + (impacts.timelineStates || []).length;
  const coverageText = keys => keys.map(key => `${key}: ${String(coverage[key]?.status || 'unavailable').replaceAll('-', ' ')}`).join(' · ');
  return `<div class="boundary-impact-grid"><article class="boundary-impact-card"><span>MEMORY</span><strong>${formatNumber(memoryCount)} baseline memory dependencies</strong><p>${esc(coverageText(['knowledgeStates','continuityStates']))}</p><small>Candidate effects remain unknown until separate continuity analysis. Knowledge/memory mutation performed: NO.</small></article><article class="boundary-impact-card"><span>CANON</span><strong>Proposal only · no canon write</strong><p>Declared story-state operations remain inert and identity/authority/canon paths are rejected by the closed server contract.</p><small>Canon mutation performed: NO · accepted-head movement: NO.</small></article><article class="boundary-impact-card"><span>IDENTITY</span><strong>${formatNumber(identityCount)} baseline identity-linked dependencies</strong><p>${esc(coverageText(['characters','timelineStates']))}</p><small>Character/timeline records shown below are independent baseline links, not proof of candidate safety. Identity mutation performed: NO.</small></article></div>`;
}

function renderPatchPreviewDetail() {
  const preview = state.patchPreview;
  if (!preview) {
    $('#patch-preview-detail').innerHTML = '<div class="empty-state">Choose a branch diff below to create an exact impact preview, or select an existing preview from this list.</div>';
    return;
  }
  const revision = preview.revision; const readiness = preview.trialReadiness || {};
  const blocked = readiness.state === 'blocked';
  const spans = preview.exactDiff?.changedSpans || [];
  const existingPartial = (state.partialMerges?.items || []).find(item => (
    item.previewProposalId === preview.proposalId
    && item.previewRevisionId === revision.revisionId
  ));
  const partialEligible = !preview.staleHead && spans.length >= 2 && spans.some(span => span.selected);
  const partialAction = existingPartial
    ? `<button class="secondary compact" id="patch-preview-partial" type="button">View partial decision</button>`
    : `<button class="secondary compact" id="patch-preview-partial" type="button" ${partialEligible ? '' : 'disabled'}>Record partial decision</button>`;
  const spanCards = spans.map(span => `<article class="patch-span ${span.selected ? 'is-selected' : 'is-excluded'}"><div><strong>${esc(span.operation)} · ${formatNumber(span.baseStartOffset)}–${formatNumber(span.baseEndOffset)}</strong><span>${span.selected ? 'IN FUTURE HANDOFF' : 'EXCLUDED · STILL VISIBLE'}</span></div><dl><div><dt>Before</dt><dd><code>${esc(span.beforeText || '∅')}</code></dd></div><div><dt>After</dt><dd><code>${esc(span.afterText || '∅')}</code></dd></div></dl><small>${esc(span.spanId)} · ${esc(span.rationale)}</small></article>`).join('');
  const storyChanges = (preview.storyStateOperations || []).map(item => `<li><strong>${esc(item.storyObjectBinding.objectType)} · ${esc(item.path)}</strong><span>${item.selected ? 'selected' : 'excluded'} · no mutation performed</span><code>${esc(JSON.stringify(item.currentValue))} → ${esc(JSON.stringify(item.proposedValue))}</code></li>`).join('');
  const reasons = (readiness.reasons || []).map(item => `<li>${esc(String(item).replaceAll('-', ' '))}</li>`).join('');
  $('#patch-preview-detail').innerHTML = `<div class="patch-preview-title-row"><div><span class="truth-label">REVISION ${formatNumber(revision.revisionNumber)} · ${blocked ? 'BLOCKED' : 'FUTURE TRIAL HANDOFF ELIGIBLE'}</span><h3>${esc(revision.title)}</h3></div><div class="button-row">${partialAction}<button class="secondary compact" id="patch-preview-edit" type="button" ${preview.staleHead ? 'disabled' : ''}>Edit by appending revision</button><button class="ghost compact" id="patch-preview-replay" type="button">Verify replay</button></div></div><p>${esc(revision.rationale)}</p><div class="patch-readiness ${blocked ? 'is-blocked' : 'is-ready'}" ${blocked ? 'role="alert"' : 'role="status"'}><strong>${blocked ? 'Trial handoff blocked' : 'Eligible for a future bounded trial handoff'}</strong><span>${formatNumber(readiness.selectedOperationCount)} selected operations · no trial created · no apply or accept authority</span>${reasons ? `<ul>${reasons}</ul>` : ''}</div><div class="patch-binding-grid"><div><span>Accepted-head binding</span><strong>${esc(revision.acceptedHeadBinding.manuscriptVersionId)}</strong><small>${esc(revision.acceptedHeadBinding.manuscriptDigest)}</small></div><div><span>Exact BranchDiff</span><strong>${esc(revision.diffBinding.diffId)}</strong><small>${esc(revision.diffBinding.diffRecordDigest)}</small></div><div><span>Immutable proposal revision</span><strong>${esc(revision.revisionId)}</strong><small>${esc(revision.recordDigest)}</small></div></div><section class="patch-span-section" aria-labelledby="patch-span-title"><h4 id="patch-span-title">Exact prose spans · ${formatNumber(spans.length)}</h4>${spanCards}</section><section class="patch-story-state" aria-labelledby="patch-story-state-title"><h4 id="patch-story-state-title">Modular story-state proposals · ${formatNumber(preview.storyStateOperations?.length || 0)}</h4><ul>${storyChanges || '<li class="empty-state">No story-state field change is selected in this proposal revision.</li>'}</ul></section><section class="patch-boundary-impact" aria-labelledby="patch-boundary-impact-title"><h4 id="patch-boundary-impact-title">Memory · canon · identity impact preview</h4>${patchPreviewBoundaryImpactHtml(preview)}</section><section class="patch-impact-matrix" aria-labelledby="patch-impact-title"><h4 id="patch-impact-title">Independent dependency impact</h4><p class="truth-warning"><strong>Candidate continuity is unknown.</strong> Declared BranchDiff effects are shown separately from independently linked baseline state.</p>${patchPreviewImpactHtml(preview)}</section><details class="patch-exact-diff"><summary>Inspect integrity-verified unified diff</summary><div class="revision-patch-heading"><strong>Exact canonical patch</strong><span class="mono">sha256:${esc(preview.exactDiff.artifactDigest)}</span></div><pre tabindex="0" aria-label="Integrity-verified exact unified diff">${esc(preview.exactDiff.content)}</pre></details><p class="fine-print">Append-only revision ${esc(revision.revisionId)} · ${esc(revision.createdAt)} · human actor ${esc(revision.actorId)}. This surface has no apply, accept, merge, canon, provider, Avatar, external-write, or trial-creation operation.</p>`;
  $('#patch-preview-edit').addEventListener('click', editPatchPreview);
  $('#patch-preview-replay').addEventListener('click', replayPatchPreview);
  $('#patch-preview-partial').addEventListener('click', () => existingPartial ? selectPartialMerge(existingPartial.partialMergeId, true) : startPartialMergeDraft(preview.proposalId));
}

function renderPatchPreview() {
  renderPatchPreviewList();
  const count = state.patchPreviews?.count || 0;
  $('#patch-preview-status').className = `mode-readiness${state.patchPreview?.staleHead ? ' blocked' : ''}`;
  $('#patch-preview-status').textContent = count ? `${formatNumber(count)} append-only impact preview${count === 1 ? '' : 's'} · exact diff bodies load only when selected` : 'No impact previews yet · create one from a proposed branch diff below';
  renderPatchPreviewDetail();
}

async function selectPatchPreview(proposalId) {
  if (!state.projectId || proposalId === state.selectedPatchPreviewId) return;
  const request = beginSelectionRequest('patch-preview', proposalId);
  const detail = $('#patch-preview-detail'); detail.setAttribute('aria-busy','true');
  state.selectedPatchPreviewId = proposalId;
  const summary = (state.patchPreviews?.items || []).find(item => item.proposalId === proposalId);
  $$('[data-patch-preview]', $('#patch-preview-list')).forEach(button => { const selected = button.dataset.patchPreview === proposalId; button.classList.toggle('selected',selected); button.setAttribute('aria-pressed',String(selected)); });
  detail.scrollTop = 0;
  detail.innerHTML = `<div class="selection-loading"><span class="truth-label">LOADING EXACT REVIEW RECEIPT</span><h3 tabindex="-1">${esc(summary?.title || proposalId)}</h3><p>The selected proposal remains visible while exact diff and dependency impact load.</p><div class="selection-skeleton" aria-hidden="true"><i></i><i></i><i></i></div></div>`;
  try {
    const preview = await api(`/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(proposalId)}`, {cache:'no-store'});
    if (!selectionRequestIsCurrent('patch-preview',request)) return;
    state.patchPreview = preview;
    state.patchPreviewDraftMode = null; state.patchPreviewTemplate = null;
    renderPatchPreview(); focusSoon(detail);
  } catch (error) {
    if (!selectionRequestIsCurrent('patch-preview',request)) return;
    detail.innerHTML = `<div class="selection-error" role="alert"><span class="truth-label">DETAIL UNAVAILABLE · SELECTION PRESERVED</span><h3>${esc(summary?.title || proposalId)}</h3><p>${esc(error.message)}</p></div>`;
    toast(error.message, {assertive:true});
  }
  finally { if (selectionRequestIsCurrent('patch-preview',request)) detail.removeAttribute('aria-busy'); }
}

function patchPreviewEditorHtml(template, preview = null) {
  const revision = preview?.revision;
  const operationBySpan = new Map((revision?.operations || []).filter(item => item.kind === 'prose-span').map(item => [item.sourceBinding.spanId,item]));
  const proseFields = (template.operations || []).map(item => {
    const existing = operationBySpan.get(item.spanId); const selected = existing ? existing.selected : item.selected; const rationale = existing?.rationale || item.rationale;
    return `<fieldset class="patch-editor-operation" data-patch-prose="${esc(item.spanId)}"><legend>${esc(item.spanId)}</legend><label class="patch-operation-toggle"><input data-patch-selected type="checkbox" ${selected ? 'checked' : ''}><span>${selected ? 'Include' : 'Exclude'} this exact changed span in the future trial handoff</span></label><label><span>Span rationale</span><input data-patch-rationale required value="${esc(rationale)}"></label></fieldset>`;
  }).join('');
  const existingStory = new Map((preview?.storyStateOperations || []).map(item => [item.storyObjectBinding.storyObjectId,item]));
  const storyFields = (template.affectedStoryObjects || []).map(binding => {
    const existing = existingStory.get(binding.storyObjectId); const checked = Boolean(existing); const path = existing?.path || '/payload/summary'; const value = existing ? JSON.stringify(existing.proposedValue,null,2) : ''; const rationale = existing?.rationale || '';
    return `<fieldset class="patch-editor-story" data-patch-story="${esc(binding.storyObjectId)}" data-revision-id="${esc(binding.revisionId)}" data-revision-digest="${esc(binding.revisionDigest)}"><legend>${esc(binding.objectType)} · ${esc(binding.payload?.name || binding.payload?.title || binding.stableKey)}</legend><label class="patch-operation-toggle"><input data-story-selected type="checkbox" ${checked ? 'checked' : ''}><span>Include one modular state-field proposal for this exact revision</span></label><div class="form-grid"><label><span>JSON path below payload</span><input data-story-path value="${esc(path)}" placeholder="/payload/summary"></label><label><span>Operation rationale</span><input data-story-rationale value="${esc(rationale)}" placeholder="Why this state field should track the candidate"></label></div><label><span>Proposed JSON value</span><textarea data-story-value rows="3" placeholder='"Proposed summary text"'>${esc(value)}</textarea></label><small>Exact current revision ${esc(binding.revisionId)} · ${esc(binding.revisionDigest)}</small></fieldset>`;
  }).join('');
  const mode = preview ? 'edit' : 'create'; const blocked = template.staleHead;
  return `<form class="stack-form patch-preview-editor" id="patch-preview-editor"><div class="patch-preview-title-row"><div><span class="truth-label">${mode === 'create' ? 'NEW APPEND-ONLY PROPOSAL' : `APPEND REVISION ${formatNumber(revision.revisionNumber + 1)}`}</span><h3>${mode === 'create' ? 'Create exact impact preview' : 'Edit proposal without mutating it'}</h3></div><button class="ghost compact" id="patch-preview-cancel" type="button">Cancel</button></div>${blocked ? '<p class="form-error" role="alert">The accepted head moved. This exact BranchDiff is historical and cannot receive a new preview revision.</p>' : ''}<label><span>Proposal title</span><input name="title" required value="${esc(revision?.title || template.defaultTitle)}"></label><label><span>Human rationale</span><textarea name="rationale" rows="3" required>${esc(revision?.rationale || template.defaultRationale)}</textarea></label><section aria-labelledby="patch-editor-prose-title"><h4 id="patch-editor-prose-title">Every exact changed span stays visible</h4><p class="fine-print">Uncheck to exclude a span from the proposed future handoff. Omitting or overlapping sealed spans is forbidden.</p>${proseFields}</section><section aria-labelledby="patch-editor-story-title"><h4 id="patch-editor-story-title">Optional modular story-state proposals</h4><p class="fine-print">Only fields below <code>/payload/</code> are eligible. Identity, truth, canon, authority, and accepted-head paths are blocked.</p>${storyFields || '<div class="empty-state">No project-owned Story Object is bound to this BranchDiff scope.</div>'}</section><div class="button-row"><button class="primary" id="patch-preview-save" type="submit" ${blocked ? 'disabled' : ''}>${mode === 'create' ? 'Append impact preview' : 'Append edited proposal revision'}</button><button class="secondary" id="patch-preview-reset" type="button">Reset proposal form</button></div><p class="fine-print">Saving appends proposal metadata and dependency bindings only. To change candidate prose itself, create a successor BranchDiff and a new preview.</p></form>`;
}

function renderPatchPreviewEditor() {
  $('#patch-preview-detail').innerHTML = patchPreviewEditorHtml(state.patchPreviewTemplate, state.patchPreviewDraftMode === 'edit' ? state.patchPreview : null);
  $('#patch-preview-editor').addEventListener('submit', savePatchPreviewDraft);
  $('#patch-preview-cancel').addEventListener('click', cancelPatchPreviewDraft);
  $('#patch-preview-reset').addEventListener('click', renderPatchPreviewEditor);
  $$('[data-patch-selected]', $('#patch-preview-editor')).forEach(input => input.addEventListener('change', event => { const label = event.currentTarget.closest('label')?.querySelector('span'); if (label) label.textContent = `${event.currentTarget.checked ? 'Include' : 'Exclude'} this exact changed span in the future trial handoff`; }));
}

async function startPatchPreviewDraft(diffId) {
  if (!state.projectId) return;
  const panel = $('#patch-preview-panel'); panel.setAttribute('aria-busy','true');
  $('#patch-preview-status').textContent = 'Loading exact BranchDiff template and Story Object bindings…';
  try {
    state.patchPreviewTemplate = await api(`/v1/projects/${state.projectId}/revision-diffs/${encodeURIComponent(diffId)}/patch-preview-template`, {cache:'no-store'});
    state.patchPreviewDraftMode = 'create'; state.patchPreviewDraftDiffId = diffId;
    renderPatchPreviewList(); renderPatchPreviewEditor(); scrollToElement(panel, 'start'); focusSoon($('#patch-preview-editor input[name="title"]'));
    $('#patch-preview-status').textContent = state.patchPreviewTemplate.staleHead ? 'Historical BranchDiff · new preview blocked' : 'Edit the proposal, then append its exact impact preview';
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { panel.removeAttribute('aria-busy'); }
}

async function editPatchPreview() {
  if (!state.patchPreview || state.patchPreview.staleHead) return;
  const diffId = state.patchPreview.revision.diffBinding.diffId;
  $('#patch-preview-panel').setAttribute('aria-busy','true');
  try {
    state.patchPreviewTemplate = await api(`/v1/projects/${state.projectId}/revision-diffs/${encodeURIComponent(diffId)}/patch-preview-template`, {cache:'no-store'});
    state.patchPreviewDraftMode = 'edit'; state.patchPreviewDraftDiffId = diffId;
    renderPatchPreviewEditor(); focusSoon($('#patch-preview-editor input[name="title"]'));
    $('#patch-preview-status').textContent = 'Editing appends a new immutable proposal revision · no source or state mutation';
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { $('#patch-preview-panel').removeAttribute('aria-busy'); }
}

function cancelPatchPreviewDraft() {
  state.patchPreviewDraftMode = null; state.patchPreviewDraftDiffId = null; state.patchPreviewTemplate = null;
  renderPatchPreview(); focusSoon($('#patch-preview-detail'));
}

function collectPatchPreviewOperations() {
  const form = $('#patch-preview-editor'); const operations = [];
  $$('[data-patch-prose]', form).forEach((row, index) => {
    const spanId = row.dataset.patchProse; const rationale = row.querySelector('[data-patch-rationale]').value.trim();
    if (!rationale) throw new Error(`Changed span ${index + 1} requires a rationale.`);
    operations.push({schemaVersion:patchPreviewOperationVersion,operationId:`op-${spanId}`,kind:'prose-span',spanId,selected:row.querySelector('[data-patch-selected]').checked,rationale});
  });
  $$('[data-patch-story]', form).forEach((row, index) => {
    if (!row.querySelector('[data-story-selected]').checked) return;
    const path = row.querySelector('[data-story-path]').value.trim(); const rationale = row.querySelector('[data-story-rationale]').value.trim(); const rawValue = row.querySelector('[data-story-value]').value.trim();
    if (!path || !rationale || !rawValue) throw new Error(`Story-state proposal ${index + 1} requires a path, JSON value, and rationale.`);
    let proposedValue; try { proposedValue = JSON.parse(rawValue); } catch { throw new Error(`Story-state proposal ${index + 1} must contain a valid JSON value.`); }
    operations.push({schemaVersion:patchPreviewOperationVersion,operationId:`op-story-${row.dataset.patchStory}-${index + 1}`,kind:'story-state',storyObjectId:row.dataset.patchStory,expectedRevisionId:row.dataset.revisionId,expectedRevisionDigest:row.dataset.revisionDigest,path,proposedValue,selected:true,rationale});
  });
  return operations;
}

async function savePatchPreviewDraft(event) {
  event.preventDefault(); const form = event.currentTarget; const button = $('#patch-preview-save'); const label = button.textContent;
  try {
    const operations = collectPatchPreviewOperations(); const title = form.elements.title.value.trim(); const rationale = form.elements.rationale.value.trim();
    if (!title || !rationale) throw new Error('A proposal title and human rationale are required.');
    const stamp = Date.now(); let path; let body;
    if (state.patchPreviewDraftMode === 'edit') {
      const revision = state.patchPreview.revision;
      path = `/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(state.patchPreview.proposalId)}/revisions`;
      body = {schemaVersion:patchPreviewRevisionVersion,revisionId:`ui-patch-preview-revision-${stamp}`,requestId:`ui-patch-preview-request-${stamp}`,idempotencyKey:`ui-patch-preview-idempotency-${stamp}`,expectedParentRevisionId:revision.revisionId,expectedParentRecordDigest:revision.recordDigest,title,rationale,operations};
    } else {
      const template = state.patchPreviewTemplate;
      path = `/v1/projects/${state.projectId}/patch-previews`;
      body = {schemaVersion:patchPreviewCreateVersion,proposalId:`ui-patch-preview-${stamp}`,revisionId:`ui-patch-preview-revision-${stamp}`,requestId:`ui-patch-preview-request-${stamp}`,idempotencyKey:`ui-patch-preview-idempotency-${stamp}`,branchId:template.branchId,diffId:template.diffId,expectedDiffRecordDigest:template.diffRecordDigest,expectedHeadVersionId:template.acceptedHeadBinding.manuscriptVersionId,expectedHeadDigest:template.acceptedHeadBinding.manuscriptDigest,title,rationale,operations};
    }
    button.disabled = true; button.textContent = 'Sealing proposal revision…'; $('#patch-preview-panel').setAttribute('aria-busy','true');
    const result = await api(path, {method:'POST',body:JSON.stringify(body)});
    if (result.headMutationPerformed !== false || result.trialCreated !== false || result.preview?.authority?.applyAllowed !== false) throw new Error('Server did not return an inert proposal-only patch preview.');
    state.selectedPatchPreviewId = result.preview.proposalId;
    toast(state.patchPreviewDraftMode === 'edit' ? 'Edited proposal revision appended · source unchanged' : 'Exact impact preview appended · no trial or source change');
    await Promise.all([loadPatchPreviews(true), loadEvents()]);
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; $('#patch-preview-panel').removeAttribute('aria-busy'); }
}

async function replayPatchPreview() {
  if (!state.patchPreview) return;
  const button = $('#patch-preview-replay'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try {
    const replay = await api(`/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(state.patchPreview.proposalId)}/replay`, {cache:'no-store'});
    toast(replay.valid ? `Preview replay verified · ${formatNumber(replay.revisionCount)} immutable revision${replay.revisionCount === 1 ? '' : 's'}` : 'Preview replay failed', {assertive:!replay.valid});
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

const partialMergeCreateVersion = 'hapa.partial-merge-create-request.v1';
const partialMergeRevisionVersion = 'hapa.partial-merge-revision-request.v1';
const partialMergeSelectionVersion = 'hapa.partial-merge-selection-request.v1';
const partialMergeFollowUpVersion = 'hapa.partial-merge-follow-up-ticket-request.v1';

async function loadPartialMerges(focusDetail = false) {
  if (!state.projectId) return;
  const panel = $('#partial-merge-panel'); panel.setAttribute('aria-busy','true');
  $('#partial-merge-status').textContent = 'Loading append-only partial decisions…';
  try {
    state.partialMerges = await api(`/v1/projects/${state.projectId}/partial-merges`, {cache:'no-store'});
    const ids = (state.partialMerges.items || []).map(item => item.partialMergeId);
    if (!ids.includes(state.selectedPartialMergeId)) state.selectedPartialMergeId = ids[0] || null;
    state.partialMerge = state.selectedPartialMergeId
      ? await api(`/v1/projects/${state.projectId}/partial-merges/${encodeURIComponent(state.selectedPartialMergeId)}`, {cache:'no-store'})
      : null;
    state.partialMergeTemplate = null; state.partialMergeDraftMode = null;
    renderPartialMerge();
    if (state.patchPreview) renderPatchPreview();
    if (state.revisionBranch) renderRevisionControl();
    if (focusDetail) focusSoon($('#partial-merge-detail'));
  } catch (error) {
    state.partialMerges = null; state.partialMerge = null; state.partialMergeTemplate = null; state.partialMergeDraftMode = null;
    $('#partial-merge-status').textContent = error.message;
    $('#partial-merge-list').innerHTML = '<div class="empty-state">Partial-decision history is unavailable.</div>';
    $('#partial-merge-detail').innerHTML = `<div class="empty-state">⚠ ${esc(error.message)}</div>`;
  } finally { panel.removeAttribute('aria-busy'); }
}

function renderPartialMergeList() {
  const items = state.partialMerges?.items || [];
  $('#partial-merge-list').innerHTML = items.length ? items.map(item => {
    const selected = item.partialMergeId === state.selectedPartialMergeId;
    const moved = item.acceptedHeadMoved || item.branchTailMoved || item.previewTailMoved;
    return `<button class="partial-merge-row ${selected ? 'selected' : ''}" type="button" data-partial-merge="${esc(item.partialMergeId)}" aria-pressed="${selected}"><span>${moved ? 'HISTORICAL BINDINGS' : 'HUMAN PARTIAL DECISION · INERT'}</span><strong>${esc(item.title)}</strong><small>revision ${formatNumber(item.revisionNumber)} · ${formatNumber(item.acceptedOperationCount)} accepted · ${formatNumber(item.discardedOperationCount)} discarded<br>${formatNumber(item.followUpTicketCount)} bounded follow-up record${item.followUpTicketCount === 1 ? '' : 's'}<br>${esc(String(item.recordDigest).slice(0,16))}…</small></button>`;
  }).join('') : '<div class="empty-state">No partial decisions yet. Open a Patch Preview above and choose “Record partial decision.”</div>';
  $$('[data-partial-merge]', $('#partial-merge-list')).forEach(button => button.addEventListener('click', () => selectPartialMerge(button.dataset.partialMerge, true)));
}

function partialMergeComparisonHtml(item) {
  const accepted = item.disposition === 'accept';
  return `<article class="partial-comparison ${accepted ? 'is-accepted' : 'is-discarded'}"><div class="partial-comparison-head"><strong>${accepted ? 'ACCEPTED INTO READ-ONLY PROJECTION' : 'DISCARDED · RETAINED FOR FOLLOW-UP'}</strong><span>${esc(item.operation)} · base ${formatNumber(item.baseStartOffset)}–${formatNumber(item.baseEndOffset)}</span></div><div class="partial-before-after"><section><h5>Before</h5><pre>${esc(item.beforeText || '∅')}</pre></section><section><h5>Proposed</h5><pre>${esc(item.afterText || '∅')}</pre></section></div><p>${esc(item.rationale)}</p><small>${esc(item.operationId)} · ${esc(item.selectionDigest)}</small></article>`;
}

function renderPartialMergeDetail() {
  const item = state.partialMerge;
  if (!item) {
    $('#partial-merge-detail').innerHTML = '<div class="empty-state">Record a partial decision from a current Patch Preview, or select an existing append-only decision.</div>';
    return;
  }
  const revision = item.revision; const sourceCurrent = item.sourceStatus?.current === true;
  const comparisons = (item.proseComparisons || []).map(partialMergeComparisonHtml).join('');
  const story = (item.storyStateComparisons || []).map(change => `<li class="partial-story-decision is-${esc(change.disposition)}"><strong>${esc(change.storyObjectBinding.objectType)} · ${esc(change.path)}</strong><span>${esc(change.disposition)} · no Story Object mutation</span><code>${esc(JSON.stringify(change.currentValue))} → ${esc(JSON.stringify(change.proposedValue))}</code><p>${esc(change.rationale)}</p></li>`).join('');
  const tickets = (item.followUpTickets || []).map(ticket => `<article class="partial-follow-up"><span>${esc(ticket.status)} · ${esc(ticket.action)}</span><h5>${esc(ticket.title)}</h5><p>${esc(ticket.reason)}</p><strong>${esc(ticket.owner)} · ${formatNumber(ticket.operationIds?.length)} discarded operation${ticket.operationIds?.length === 1 ? '' : 's'}</strong><small>${(ticket.operationIds || []).map(esc).join(' · ')}<br>Done when: ${esc(ticket.completionCriteria)}<br>${esc(ticket.ticketDigest)}</small></article>`).join('');
  const causal = (revision.causalChain || []).map(step => `<li><span>${formatNumber(step.ordinal)}</span><div><strong>${esc(String(step.stepType).replaceAll('-', ' '))}</strong><p>${esc(step.statement)}</p><small>${esc(step.stepDigest)}</small></div></li>`).join('');
  const projection = item.projectedCandidate || {};
  $('#partial-merge-detail').innerHTML = `<div class="partial-merge-title-row"><div><span class="truth-label">REVISION ${formatNumber(revision.revisionNumber)} · ${sourceCurrent ? 'CURRENT SOURCES' : 'HISTORICAL · APPEND BLOCKED'}</span><h3>${esc(revision.title)}</h3></div><div class="button-row"><button class="secondary compact" id="partial-merge-edit" type="button" ${sourceCurrent ? '' : 'disabled'}>Revise explicit selections</button><button class="ghost compact" id="partial-merge-replay" type="button">Verify replay</button></div></div><p>${esc(revision.rationale)}</p><div class="partial-authority" role="status"><strong>Inert human decision · not an applied merge</strong><span>Original full-diff acceptance is blocked. A separate derived BranchDiff and separate exact human accepted-head decision are required.</span><small>No manuscript, Story Object, canon, provider, Avatar, ticket system, branch, diff, or accepted-head mutation occurred.</small></div><div class="partial-binding-grid"><div><span>Accepted-head binding</span><strong>${esc(revision.sourceBindings.acceptedHead.manuscriptVersionId)}</strong><small>${esc(revision.sourceBindings.acceptedHead.manuscriptDigest)}</small></div><div><span>Exact BranchDiff</span><strong>${esc(revision.sourceBindings.diff.diffId)}</strong><small>${esc(revision.sourceBindings.diff.diffRecordDigest)}</small></div><div><span>Exact Patch Preview</span><strong>${esc(revision.sourceBindings.preview.proposalId)} · ${esc(revision.sourceBindings.preview.revisionId)}</strong><small>${esc(revision.sourceBindings.preview.recordDigest)}</small></div></div><section class="partial-comparisons" aria-labelledby="partial-comparison-title"><h4 id="partial-comparison-title">Exact accepted and discarded spans</h4>${comparisons}</section><section class="partial-story-state" aria-labelledby="partial-story-title"><h4 id="partial-story-title">Story-state dispositions</h4><ul>${story || '<li class="empty-state">No story-state operation was present in the bound Patch Preview.</li>'}</ul></section><section class="partial-projection" aria-labelledby="partial-projection-title"><div><h4 id="partial-projection-title">Read-only accepted-subset projection</h4><span>${esc(projection.materialization?.state || 'inert-not-materialized')}</span></div><p class="fine-print">This comparison is computed from immutable snapshots on read. It is not saved as a manuscript version or branch.</p><div class="partial-projection-grid"><details><summary>Accepted baseline</summary><pre tabindex="0">${esc(projection.baselineText)}</pre></details><details open><summary>Projected accepted subset</summary><pre tabindex="0">${esc(projection.projectedTargetText)}</pre></details><details><summary>Original full target</summary><pre tabindex="0">${esc(projection.originalTargetText)}</pre></details></div><details class="partial-projected-diff"><summary>Inspect deterministic projected unified diff</summary><pre tabindex="0" aria-label="Read-only partial selection unified diff">${esc(projection.projectedUnifiedDiff)}</pre></details></section><section class="partial-follow-ups" aria-labelledby="partial-follow-up-title"><h4 id="partial-follow-up-title">Discard follow-up records · recorded, not dispatched</h4><div>${tickets}</div></section><section class="partial-causal-chain" aria-labelledby="partial-causal-title"><h4 id="partial-causal-title">Causal transaction chain</h4><ol>${causal}</ol></section><p class="fine-print">Append-only selection ${esc(revision.revisionId)} · ${esc(revision.createdAt)} · authenticated human ${esc(revision.actorId)} · record ${esc(revision.recordDigest)}</p>`;
  $('#partial-merge-edit').addEventListener('click', editPartialMerge);
  $('#partial-merge-replay').addEventListener('click', replayPartialMerge);
}

function renderPartialMerge() {
  renderPartialMergeList();
  const count = state.partialMerges?.count || 0;
  const historical = state.partialMerge && state.partialMerge.sourceStatus?.current !== true;
  $('#partial-merge-status').className = `mode-readiness${historical ? ' blocked' : ''}`;
  $('#partial-merge-status').textContent = count ? `${formatNumber(count)} append-only partial decision${count === 1 ? '' : 's'} · exact bodies load only when selected` : 'No partial decisions yet · choose a current multi-span Patch Preview above';
  renderPartialMergeDetail();
}

async function selectPartialMerge(partialMergeId, focusDetail = false) {
  if (!state.projectId) return;
  const panel = $('#partial-merge-panel'); const detail = $('#partial-merge-detail');
  panel.setAttribute('aria-busy','true');
  try {
    state.selectedPartialMergeId = partialMergeId;
    state.partialMerge = await api(`/v1/projects/${state.projectId}/partial-merges/${encodeURIComponent(partialMergeId)}`, {cache:'no-store'});
    state.partialMergeTemplate = null; state.partialMergeDraftMode = null;
    renderPartialMerge();
    scrollToElement(panel, 'start');
    if (focusDetail) focusSoon(detail);
  } catch (error) { toast(error.message, {assertive:true}); await loadPartialMerges(); }
  finally { panel.removeAttribute('aria-busy'); }
}

function partialMergeSelectionHtml(item, existing = null) {
  const acceptAllowed = (item.allowedDispositions || []).includes('accept');
  const accepted = existing?.disposition === 'accept'; const discarded = existing?.disposition === 'discard';
  const comparison = item.kind === 'prose-span'
    ? `<div class="partial-before-after"><section><h5>Before</h5><pre>${esc(item.beforeText || '∅')}</pre></section><section><h5>Proposed</h5><pre>${esc(item.afterText || '∅')}</pre></section></div>`
    : `<div class="partial-state-before-after"><code>${esc(JSON.stringify(item.currentValue))}</code><span aria-hidden="true">→</span><code>${esc(JSON.stringify(item.proposedValue))}</code></div>`;
  const label = item.kind === 'prose-span' ? `${item.sourceBinding.spanId} · exact prose span` : `${item.storyObjectBinding.objectType} · ${item.path}`;
  return `<fieldset class="partial-selection-row" data-partial-selection="${esc(item.operationId)}" data-partial-kind="${esc(item.kind)}"><legend>${esc(label)}</legend>${comparison}<div class="partial-disposition" role="radiogroup" aria-label="Disposition for ${esc(item.operationId)}"><label class="partial-radio ${acceptAllowed ? '' : 'is-disabled'}"><input type="radio" name="disposition-${esc(item.operationId)}" value="accept" ${accepted ? 'checked' : ''} ${acceptAllowed ? '' : 'disabled'}><span><strong>Accept exact change</strong><small>${acceptAllowed ? 'Include only this exact operation in the read-only projection.' : 'The bound Patch Preview excluded this operation, so acceptance is forbidden.'}</small></span></label><label class="partial-radio"><input type="radio" name="disposition-${esc(item.operationId)}" value="discard" ${discarded ? 'checked' : ''} required><span><strong>Discard and retain in follow-up</strong><small>Keep this exact operation visible and route it to one bounded record.</small></span></label></div><label><span>Human rationale for this exact disposition</span><textarea data-partial-rationale rows="2" required placeholder="Explain this accept or discard decision without implying any apply authority.">${esc(existing?.rationale || '')}</textarea></label><small>${esc(item.operationId)} · preview ${item.previewSelected ? 'selected' : 'excluded'}</small></fieldset>`;
}

function partialMergeEditorHtml(template, current = null) {
  const revision = current?.revision; const existing = new Map((revision?.decision?.selections || []).map(item => [item.operationId,item]));
  const selections = (template.selectionItems || []).map(item => partialMergeSelectionHtml(item, existing.get(item.operationId))).join('');
  const existingTicket = revision?.followUpTickets?.[0]; const sourceCurrent = !current || current.sourceStatus?.current === true;
  return `<form class="stack-form partial-merge-editor" id="partial-merge-editor"><div class="partial-merge-title-row"><div><span class="truth-label">${current ? `APPEND SELECTION REVISION ${formatNumber(revision.revisionNumber + 1)}` : 'NEW EXPLICIT HUMAN DECISION'}</span><h3>${current ? 'Revise every exact disposition' : 'Classify every exact operation'}</h3></div><button class="ghost compact" id="partial-merge-cancel" type="button">Cancel</button></div>${sourceCurrent ? '' : '<p class="form-error" role="alert">An exact source binding moved. This transaction remains historical and cannot receive a new selection revision.</p>'}<label><span>Decision title</span><input name="title" required value="${esc(revision?.title || `Partial decision · ${template.title}`)}"></label><label><span>Overall human rationale</span><textarea name="rationale" rows="3" required placeholder="Why should some exact operations advance to a future derived diff while others remain for follow-up?">${esc(current ? revision.rationale : '')}</textarea></label><section aria-labelledby="partial-selection-title"><h4 id="partial-selection-title">One explicit choice for every operation</h4><p class="fine-print">No choice is preselected for a new decision. Genuine partial prose acceptance requires at least one accepted and one discarded exact prose span.</p>${selections}</section><fieldset class="partial-ticket-editor"><legend>Bounded follow-up details for every discard</legend><p class="fine-print">The Studio deterministically groups at most 64 discarded operation IDs per local record. These records are stored here only; no external task is created.</p><div class="form-grid"><label><span>Follow-up title</span><input name="ticketTitle" required value="${esc(existingTicket?.title || 'Reconsider discarded exact changes')}"></label><label><span>Action</span><select name="ticketAction"><option value="reconsider" ${existingTicket?.action === 'reconsider' ? 'selected' : ''}>Reconsider</option><option value="revise" ${existingTicket?.action === 'revise' ? 'selected' : ''}>Revise in a successor proposal</option><option value="retire" ${existingTicket?.action === 'retire' ? 'selected' : ''}>Retire</option></select></label></div><label><span>Local owner identifier</span><input name="ticketOwner" required value="${esc(existingTicket?.owner || 'human:writer')}"></label><label><span>Why discarded operations remain</span><textarea name="ticketReason" rows="2" required>${esc(existingTicket?.reason || 'These exact operations are excluded from the accepted-subset projection and remain visible for deliberate reconsideration.')}</textarea></label><label><span>Completion criteria</span><textarea name="ticketCompletion" rows="2" required>${esc(existingTicket?.completionCriteria || 'Append a new explicit partial decision, replace the work with a successor BranchDiff, or deliberately retire each operation.')}</textarea></label></fieldset><div class="button-row"><button class="primary" id="partial-merge-save" type="submit" ${sourceCurrent ? '' : 'disabled'}>${current ? 'Append revised selection' : 'Record inert partial decision'}</button><button class="secondary" id="partial-merge-reset" type="button">Reset explicit choices</button></div><p class="fine-print">Saving records selection, follow-up lineage, and a read-only projection only. It performs no prose splice, apply, branch creation, Story Object update, canon change, provider inference, Avatar action, or accepted-head decision.</p></form>`;
}

function renderPartialMergeEditor() {
  $('#partial-merge-detail').innerHTML = partialMergeEditorHtml(state.partialMergeTemplate, state.partialMergeDraftMode === 'edit' ? state.partialMerge : null);
  $('#partial-merge-editor').addEventListener('submit', savePartialMergeDraft);
  $('#partial-merge-cancel').addEventListener('click', cancelPartialMergeDraft);
  $('#partial-merge-reset').addEventListener('click', renderPartialMergeEditor);
}

async function startPartialMergeDraft(previewProposalId) {
  if (!state.projectId) return;
  const panel = $('#partial-merge-panel'); panel.setAttribute('aria-busy','true');
  $('#partial-merge-status').textContent = 'Verifying exact head, branch, diff, preview, and Story Object bindings…';
  try {
    state.partialMergeTemplate = await api(`/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(previewProposalId)}/partial-merge-template`, {cache:'no-store'});
    if (!state.partialMergeTemplate.readiness?.eligible) throw new Error(`Partial decision is blocked: ${(state.partialMergeTemplate.readiness?.reasons || []).join(', ') || 'source is not eligible'}.`);
    state.partialMergeDraftMode = 'create';
    renderPartialMergeList(); renderPartialMergeEditor(); scrollToElement(panel, 'start'); focusSoon($('#partial-merge-editor input[name="title"]'));
    $('#partial-merge-status').textContent = 'Choose accept or discard explicitly for every operation · nothing is implied or applied';
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { panel.removeAttribute('aria-busy'); }
}

async function editPartialMerge() {
  if (!state.partialMerge || state.partialMerge.sourceStatus?.current !== true) return;
  const previewProposalId = state.partialMerge.revision.sourceBindings.preview.proposalId;
  const panel = $('#partial-merge-panel'); panel.setAttribute('aria-busy','true');
  try {
    state.partialMergeTemplate = await api(`/v1/projects/${state.projectId}/patch-previews/${encodeURIComponent(previewProposalId)}/partial-merge-template`, {cache:'no-store'});
    state.partialMergeDraftMode = 'edit'; renderPartialMergeEditor(); focusSoon($('#partial-merge-editor input[name="title"]'));
    $('#partial-merge-status').textContent = 'Editing appends a complete new explicit selection · prior decisions remain immutable';
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { panel.removeAttribute('aria-busy'); }
}

function cancelPartialMergeDraft() {
  state.partialMergeTemplate = null; state.partialMergeDraftMode = null;
  renderPartialMerge(); focusSoon($('#partial-merge-detail'));
}

function collectPartialMergeSelections() {
  const rows = $$('[data-partial-selection]', $('#partial-merge-editor')); const selections = [];
  rows.forEach((row, index) => {
    const choice = row.querySelector('input[type="radio"]:checked'); const rationale = row.querySelector('[data-partial-rationale]').value.trim();
    if (!choice) {
      focusSoon(row.querySelector('input[type="radio"]:not(:disabled)'));
      throw new Error(`Operation ${index + 1} requires an explicit accept or discard choice.`);
    }
    if (!rationale) {
      const rationaleInput = row.querySelector('[data-partial-rationale]');
      rationaleInput.setAttribute('aria-invalid','true'); focusSoon(rationaleInput);
      throw new Error(`Operation ${index + 1} requires a human rationale.`);
    }
    selections.push({schemaVersion:partialMergeSelectionVersion,operationId:row.dataset.partialSelection,disposition:choice.value,rationale,kind:row.dataset.partialKind});
  });
  const prose = selections.filter(item => item.kind === 'prose-span');
  if (!prose.some(item => item.disposition === 'accept') || !prose.some(item => item.disposition === 'discard')) {
    const firstProse = rows.find(row => row.dataset.partialKind === 'prose-span');
    focusSoon(firstProse?.querySelector('input[type="radio"]:not(:disabled)'));
    throw new Error('A genuine partial decision requires at least one accepted and one discarded exact prose span.');
  }
  return selections.map(({kind, ...item}) => item);
}

function partialMergeBindingRequest(bindings) {
  return {branchId:bindings.branch.branchId,expectedBranchRecordDigest:bindings.branch.branchRecordDigest,diffId:bindings.diff.diffId,expectedDiffRecordDigest:bindings.diff.diffRecordDigest,previewProposalId:bindings.preview.proposalId,expectedPreviewRevisionId:bindings.preview.revisionId,expectedPreviewRecordDigest:bindings.preview.recordDigest,expectedPreviewImpactDigest:bindings.preview.impactDigest,expectedHeadVersionId:bindings.acceptedHead.manuscriptVersionId,expectedHeadDigest:bindings.acceptedHead.manuscriptDigest};
}

function partialMergeFollowUps(form, selections, stamp) {
  const discarded = selections.filter(item => item.disposition === 'discard').map(item => item.operationId).sort(); const tickets = [];
  for (let offset = 0; offset < discarded.length; offset += 64) {
    const ordinal = Math.floor(offset / 64) + 1;
    tickets.push({schemaVersion:partialMergeFollowUpVersion,ticketId:`ui-partial-follow-up-${stamp}-${ordinal}`,title:form.elements.ticketTitle.value.trim(),action:form.elements.ticketAction.value,owner:form.elements.ticketOwner.value.trim(),operationIds:discarded.slice(offset,offset + 64),reason:form.elements.ticketReason.value.trim(),completionCriteria:form.elements.ticketCompletion.value.trim()});
  }
  return tickets;
}

async function savePartialMergeDraft(event) {
  event.preventDefault(); const form = event.currentTarget; const button = $('#partial-merge-save'); const label = button.textContent;
  try {
    const selections = collectPartialMergeSelections(); const stamp = Date.now(); const followUpTickets = partialMergeFollowUps(form, selections, stamp);
    const title = form.elements.title.value.trim(); const rationale = form.elements.rationale.value.trim();
    if (!title || !rationale || !followUpTickets.length || !form.elements.ticketOwner.value.trim()) throw new Error('Decision and bounded follow-up fields are required.');
    const bindings = state.partialMergeDraftMode === 'edit' ? state.partialMerge.revision.sourceBindings : state.partialMergeTemplate.sourceBindings;
    let path = `/v1/projects/${state.projectId}/partial-merges`; let body;
    if (state.partialMergeDraftMode === 'edit') {
      const revision = state.partialMerge.revision;
      path += `/${encodeURIComponent(state.partialMerge.partialMergeId)}/revisions`;
      body = {schemaVersion:partialMergeRevisionVersion,selectionRevisionId:`ui-partial-merge-revision-${stamp}`,requestId:`ui-partial-merge-request-${stamp}`,idempotencyKey:`ui-partial-merge-idempotency-${stamp}`,expectedParentRevisionId:revision.revisionId,expectedParentRecordDigest:revision.recordDigest,...partialMergeBindingRequest(bindings),title,rationale,selections,followUpTickets};
    } else {
      body = {schemaVersion:partialMergeCreateVersion,partialMergeId:`ui-partial-merge-${stamp}`,selectionRevisionId:`ui-partial-merge-revision-${stamp}`,requestId:`ui-partial-merge-request-${stamp}`,idempotencyKey:`ui-partial-merge-idempotency-${stamp}`,...partialMergeBindingRequest(bindings),title,rationale,selections,followUpTickets};
    }
    button.disabled = true; button.textContent = 'Sealing explicit selection…'; $('#partial-merge-panel').setAttribute('aria-busy','true');
    const result = await api(path, {method:'POST',body:JSON.stringify(body)}); const saved = result.partialMerge;
    if (result.acceptedHeadMutationPerformed !== false || saved.authority?.applyAllowed !== false || saved.authority?.providerInference !== 'not-invoked' || saved.authority?.avatarParticipation !== 'not-invoked' || saved.projectedCandidate?.materialization?.state !== 'inert-not-materialized') throw new Error('Server did not return an inert human-only partial-selection result.');
    state.selectedPartialMergeId = saved.partialMergeId;
    toast(state.partialMergeDraftMode === 'edit' ? 'Revised selection appended · prior decision and source preserved' : 'Partial decision recorded · no prose, state, branch, or head changed');
    await Promise.all([loadPartialMerges(true), loadEvents()]);
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; $('#partial-merge-panel').removeAttribute('aria-busy'); }
}

async function replayPartialMerge() {
  if (!state.partialMerge) return;
  const button = $('#partial-merge-replay'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try {
    const replay = await api(`/v1/projects/${state.projectId}/partial-merges/${encodeURIComponent(state.partialMerge.partialMergeId)}/replay`, {cache:'no-store'});
    toast(replay.valid ? `Partial-decision replay verified · ${formatNumber(replay.revisionCount)} immutable selection revision${replay.revisionCount === 1 ? '' : 's'}` : 'Partial-decision replay failed', {assertive:!replay.valid});
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

async function recoverPartialMerges() {
  if (!state.projectId) return; const button = $('#partial-merge-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/partial-merges/recovery`, {cache:'no-store'});
    toast(result.valid ? `Partial-selection lineage verified · ${formatNumber(result.count)} transaction${result.count === 1 ? '' : 's'}` : 'Partial-selection lineage requires attention', {assertive:!result.valid});
    await loadPartialMerges();
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

const writerGenerationCommandVersion = 'hapa.writer-generation-command.v1';

function writerGenerationSourceChanged() {
  state.writerPlanId = $('#writer-generation-plan').value || null;
  state.writerPreviewId = $('#writer-generation-preview').value || null;
  state.writerTemplate = null;
  $('#writer-generation-workbench').innerHTML = '<div class="empty-state">Load exact boundaries to inspect the permitted spans and bind protected invariants.</div>';
  renderWriterGenerationReadiness();
}

function writerAcceptedPlanLabel(plan) {
  const cards = (plan.selectedCards || []).join(', ') || 'Card-guided plan';
  const intent = String(plan.intent || '').trim();
  return `${cards}${intent ? ` · ${intent.slice(0, 90)}` : ''}`;
}

function renderWriterGenerationSources() {
  const planSelect = $('#writer-generation-plan');
  const previewSelect = $('#writer-generation-preview');
  const plans = state.writerAcceptedPlans || [];
  const previews = state.patchPreviews?.items || [];
  const priorPlanId = state.writerPlanId; const priorPreviewId = state.writerPreviewId;
  if (!plans.some(item => item.key === state.writerPlanId)) state.writerPlanId = plans[0]?.key || null;
  if (!previews.some(item => item.proposalId === state.writerPreviewId)) {
    state.writerPreviewId = previews.find(item => !item.staleHead)?.proposalId || previews[0]?.proposalId || null;
  }
  planSelect.innerHTML = plans.length
    ? plans.map(item => `<option value="${esc(item.key)}" ${item.key === state.writerPlanId ? 'selected' : ''}>${esc(writerAcceptedPlanLabel(item))}</option>`).join('')
    : '<option value="">Accept a Card revision plan first</option>';
  previewSelect.innerHTML = previews.length
    ? previews.map(item => `<option value="${esc(item.proposalId)}" ${item.proposalId === state.writerPreviewId ? 'selected' : ''}>${item.staleHead ? 'Blocked · ' : ''}${esc(item.title)} · revision ${formatNumber(item.revisionNumber)} · ${formatNumber(item.selectedOperationCount)} selected</option>`).join('')
    : '<option value="">Create an exact Patch Preview first</option>';
  planSelect.value = state.writerPlanId || '';
  previewSelect.value = state.writerPreviewId || '';
  if (priorPlanId !== state.writerPlanId || priorPreviewId !== state.writerPreviewId) {
    state.writerTemplate = null;
    $('#writer-generation-workbench').innerHTML = '<div class="empty-state">Load exact boundaries to inspect the permitted spans and bind protected invariants.</div>';
  }
  renderWriterGenerationReadiness();
}

function renderWriterGenerationHistory() {
  const items = state.writerGenerations?.items || [];
  $('#writer-generation-count').textContent = `${formatNumber(items.length)} generation${items.length === 1 ? '' : 's'}`;
  $('#writer-generation-list').innerHTML = items.length ? items.map(item => {
    const run = item.run || {}; const variants = item.variants || [];
    const participant = run.implementationParticipant || {};
    const variantCards = variants.map(variant => `<article class="writer-variant-card"><span>PROPOSAL BRANCH · MECHANICAL SCOPE ${variant.mechanicalValidation?.state === 'passed' ? 'PASSED' : 'UNKNOWN'}</span><h5>${esc(variant.title || variant.variantKey)}</h5><p>${esc(variant.summary || '')}</p><dl><div><dt>Changed permissions</dt><dd>${formatNumber(variant.allowedChanges?.length || 0)}</dd></div><div><dt>Outside spans</dt><dd>${variant.mechanicalValidation?.outsideAllowedSpansUnchanged ? 'unchanged' : 'unverified'}</dd></div><div><dt>Independent evaluation</dt><dd>${esc(String(variant.evaluation?.state || 'pending-independent-evaluation').replaceAll('-', ' '))}</dd></div><div><dt>Avatar</dt><dd>${esc(participant.avatarParticipation || 'not-invoked')}</dd></div></dl><button class="secondary compact" type="button" data-writer-branch="${esc(variant.branch?.branchId || '')}">Inspect exact branch diff</button></article>`).join('');
    return `<article class="writer-generation-record"><div class="writer-generation-record-head"><div><span class="truth-label">${esc(String(item.state || 'unknown').toUpperCase())} · PROVIDER-MODEL IMPLEMENTATION</span><h4>${esc(run.generationId || 'Writer generation')}</h4><p class="fine-print">${esc(participant.providerId || 'provider')} / ${esc(participant.modelId || 'model')} · no Avatar participation · accepted head unchanged</p></div><div><small>${esc(run.createdAt || '')}<br>${esc(String(run.recordDigest || '').slice(0,18))}…</small><button class="ghost compact" type="button" data-writer-replay="${esc(run.generationId || '')}">Verify replay</button></div></div><div class="writer-variant-grid">${variantCards || '<div class="empty-state">Provider result is sealed; branch materialization is recoverable.</div>'}</div></article>`;
  }).join('') : '<div class="empty-state">No bounded prose variants have been generated.</div>';
  $$('[data-writer-replay]', $('#writer-generation-list')).forEach(button => button.addEventListener('click', () => replayWriterGeneration(button.dataset.writerReplay, button)));
  $$('[data-writer-branch]', $('#writer-generation-list')).forEach(button => button.addEventListener('click', () => openWriterVariantBranch(button.dataset.writerBranch)));
}

async function loadWriterGenerations(focusPanel = false) {
  if (!state.projectId) return;
  const panel = $('#writer-generation-panel'); panel.setAttribute('aria-busy','true');
  try {
    const recentRuns = state.workspace?.recentRuns || [];
    const [generations, runDetails] = await Promise.all([
      api(`/v1/projects/${state.projectId}/writer-generations`, {cache:'no-store'}),
      Promise.all(recentRuns.map(run => api(`/v1/runs/${encodeURIComponent(run.id)}`, {cache:'no-store'}).catch(() => null))),
    ]);
    state.writerGenerations = generations;
    state.writerAcceptedPlans = runDetails.flatMap((detail, index) => {
      if (!detail) return [];
      const source = recentRuns[index] || {};
      return (detail.proposals || []).filter(proposal => proposal.status === 'accepted').map(proposal => ({
        key: `${proposal.transaction_id}:${proposal.id}`,
        transactionId: proposal.transaction_id,
        proposalId: proposal.id,
        runId: source.id,
        selectedCards: source.selectedCards || [],
        intent: detail.context_packet?.intentStatement || detail.output?.revisionTransaction?.boundedAction || '',
      }));
    });
    renderWriterGenerationSources(); renderWriterGenerationHistory(); renderContinuitySentinelVariants();
    if (focusPanel) focusSoon($('#writer-generation-workbench'));
  } catch (error) {
    state.writerGenerations = null; state.writerAcceptedPlans = []; state.writerTemplate = null;
    renderWriterGenerationSources(); renderContinuitySentinelVariants();
    $('#writer-generation-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    $('#writer-generation-status').textContent = error.message;
  } finally { panel.removeAttribute('aria-busy'); }
}

function writerTemplateEligibility(template) {
  const eligibility = template?.eligibility || {};
  const failures = [];
  if (!eligibility.transactionAccepted) failures.push('The Card revision transaction is not accepted.');
  if (!eligibility.proposalAccepted) failures.push('The selected Card proposal is not accepted.');
  if (!eligibility.headCurrent) failures.push('The accepted manuscript head moved; create a fresh plan and preview.');
  if (!eligibility.patchPreviewRevisionCurrent) failures.push('A newer Patch Preview revision exists.');
  if (Number(eligibility.selectedStoryStateOperationCount || 0) > 0) failures.push('Deselect story-state operations; bounded Writer generation changes prose only.');
  if (!(template?.selectedProseSpans || []).length) failures.push('Select at least one exact prose operation in the Patch Preview.');
  return {eligible:failures.length === 0, failures};
}

function writerAmbiguityRowHtml(index) {
  return `<div class="writer-guard-row writer-ambiguity-row" data-writer-ambiguity><label><span>Intentional ambiguity</span><input data-writer-ambiguity-description placeholder="What must remain deliberately unresolved?"></label><label><span>Verbatim preservation quote</span><textarea rows="2" data-writer-ambiguity-quote placeholder="Paste one exact, unique quote outside the editable spans"></textarea></label><small>The provider must repeat this supplied quote as its preservation evidence; the Studio then replays it mechanically.</small>${index ? '<button class="ghost compact writer-remove-ambiguity" type="button">Remove</button>' : ''}</div>`;
}

function addWriterAmbiguity() {
  const list = $('#writer-ambiguity-list'); const index = $$('[data-writer-ambiguity]', list).length;
  list.insertAdjacentHTML('beforeend', writerAmbiguityRowHtml(index));
  const row = $$('[data-writer-ambiguity]', list).at(-1);
  $('.writer-remove-ambiguity', row)?.addEventListener('click', () => row.remove());
  focusSoon($('[data-writer-ambiguity-description]', row));
}

function renderWriterGenerationTemplate() {
  const template = state.writerTemplate; const workbench = $('#writer-generation-workbench');
  if (!template) return;
  const {eligible, failures} = writerTemplateEligibility(template);
  const content = state.manuscriptVersion?.content || '';
  const spans = template.selectedProseSpans || [];
  const spanHtml = spans.map((span, index) => {
    const before = sliceUnicodeOffsets(content, span.baseStartOffset, span.baseEndOffset);
    return `<article class="writer-span-card"><span>EDITABLE SLOT ${index + 1} · ${formatNumber(span.baseStartOffset)}–${formatNumber(span.baseEndOffset)}</span><strong>${before ? 'Only this exact source span may be replaced' : 'Insertion permitted at this exact boundary'}</strong><small>${esc(span.operationId)} · before sha256:${esc(String(span.beforeDigest).slice(0,16))}…</small><pre>${esc(before || '∅ insertion point')}</pre></article>`;
  }).join('');
  const invariantHtml = (template.protectedInvariants || []).map((statement, index) => `<div class="writer-guard-row"><strong>${esc(statement)}</strong><label><span>Verbatim quote that proves this invariant is present</span><textarea rows="2" data-writer-invariant-quote="${index}" placeholder="Paste one exact, unique quote from outside the editable spans" required></textarea></label><small>The statement stays Card-plan truth; this quote is a mechanical preservation guard, not semantic certification.</small></div>`).join('');
  const blocked = failures.map(item => `<li>${esc(item)}</li>`).join('');
  const plan = state.writerAcceptedPlans.find(item => item.key === state.writerPlanId);
  $('#writer-generation-status').textContent = eligible ? 'Exact permissions ready · provider invocation requires your guard quotes' : failures[0];
  $('#writer-generation-status').className = `mode-readiness${eligible ? '' : ' blocked'}`;
  workbench.innerHTML = `<div class="writer-generation-eligibility ${eligible ? '' : 'is-blocked'}" ${eligible ? 'role="status"' : 'role="alert"'}><strong>${eligible ? 'Exact source permissions ready' : 'Generation blocked'}</strong><span>${formatNumber(spans.length)} editable prose span${spans.length === 1 ? '' : 's'} · ${formatNumber(template.protectedInvariants?.length || 0)} protected invariant${template.protectedInvariants?.length === 1 ? '' : 's'} · accepted head unchanged</span>${blocked ? `<ul>${blocked}</ul>` : ''}</div><h4>Human-reviewed editable spans</h4><div class="writer-span-map">${spanHtml || '<div class="empty-state">No prose span is selected.</div>'}</div><form id="writer-generation-form" class="writer-generation-form"><div class="form-grid"><label><span>Writing goal</span><input name="intent" required maxlength="8000" value="${esc(plan?.intent || '')}" placeholder="What should improve inside these exact spans?"></label><label><span>Distinct alternatives</span><select name="variantCount"><option value="2">2 alternatives</option><option value="3">3 alternatives</option><option value="1">1 alternative</option></select></label></div><h4>Protected invariants · every quote required</h4><div class="writer-invariant-list">${invariantHtml || '<p class="fine-print">This accepted Card plan declares no protected invariants.</p>'}</div><div class="writer-generation-history-heading"><div><h4>Intentional ambiguity guards · optional</h4><p class="fine-print">Declare anything the alternatives must not resolve.</p></div><button class="ghost compact" id="writer-add-ambiguity" type="button">Add ambiguity</button></div><div class="writer-ambiguity-list" id="writer-ambiguity-list">${writerAmbiguityRowHtml(0)}</div><button class="primary" id="writer-generation-submit" type="submit" data-eligible="${eligible}">Generate inert proposal branches</button><p class="fine-print">This invokes the currently verified provider model. It cannot apply, merge, accept, update story state, promote canon, or claim Avatar participation.</p></form>`;
  $('#writer-add-ambiguity').addEventListener('click', addWriterAmbiguity);
  $('#writer-generation-form').addEventListener('submit', generateWriterVariants);
  renderWriterGenerationReadiness();
}

async function loadWriterGenerationTemplate(event) {
  event.preventDefault(); if (!state.projectId) return toast('Choose a writing project first');
  const plan = state.writerAcceptedPlans.find(item => item.key === $('#writer-generation-plan').value);
  const preview = (state.patchPreviews?.items || []).find(item => item.proposalId === $('#writer-generation-preview').value);
  if (!plan || !preview) return toast('Choose both an accepted Card plan and an exact Patch Preview.');
  const button = $('#writer-generation-load'); const label = button.textContent; button.disabled = true; button.textContent = 'Loading exact boundaries…';
  try {
    const query = new URLSearchParams({revisionTransactionId:plan.transactionId, acceptedProposalId:plan.proposalId, patchPreviewProposalId:preview.proposalId, patchPreviewRevisionId:preview.revisionId});
    state.writerTemplate = await api(`/v1/projects/${state.projectId}/writer-generation-template?${query}`, {cache:'no-store'});
    state.writerPlanId = plan.key; state.writerPreviewId = preview.proposalId;
    renderWriterGenerationTemplate(); focusSoon($('#writer-generation-workbench'));
  } catch (error) { state.writerTemplate = null; toast(error.message, {assertive:true}); }
  finally { button.textContent = label; renderWriterGenerationReadiness(); }
}

function writerAnchorOverlapsPermission(startOffset, endOffset) {
  return (state.writerTemplate?.selectedProseSpans || []).some(span => {
    const left = Number(span.baseStartOffset); const right = Number(span.baseEndOffset);
    return left === right ? startOffset < left && left < endOffset : startOffset < right && left < endOffset;
  });
}

async function exactWriterGuardAnchor(quote, label) {
  const content = state.manuscriptVersion?.content || '';
  if (!quote || !quote.trim()) throw new Error(`${label} needs a verbatim manuscript quote.`);
  const first = content.indexOf(quote);
  if (first < 0) throw new Error(`${label} does not exactly match the accepted manuscript.`);
  if (content.indexOf(quote, first + 1) >= 0) throw new Error(`${label} appears more than once. Paste a longer unique quote.`);
  const startOffset = codeUnitToUnicodeOffset(content, first); const endOffset = startOffset + [...quote].length;
  if (writerAnchorOverlapsPermission(startOffset, endOffset)) throw new Error(`${label} overlaps an editable span. Choose a preserved quote outside the allowed change.`);
  return {startOffset, endOffset, exactText:quote, textDigest:await sha256Text(quote)};
}

async function generateWriterVariants(event) {
  event.preventDefault(); const template = state.writerTemplate; if (!template) return toast('Load exact boundaries first');
  const eligibility = writerTemplateEligibility(template); if (!eligibility.eligible) return toast(eligibility.failures[0], {assertive:true});
  const form = event.currentTarget; const button = $('#writer-generation-submit'); const label = button.textContent;
  try {
    const invariantBindings = [];
    for (const [index, statement] of (template.protectedInvariants || []).entries()) {
      const quote = form.querySelector(`[data-writer-invariant-quote="${index}"]`).value;
      invariantBindings.push({guardId:`ui-invariant-${index + 1}`, statement, anchors:[await exactWriterGuardAnchor(quote, `Invariant ${index + 1}`)]});
    }
    const intentionalAmbiguities = [];
    for (const [index, row] of $$('[data-writer-ambiguity]', form).entries()) {
      const description = $('[data-writer-ambiguity-description]', row).value.trim(); const quote = $('[data-writer-ambiguity-quote]', row).value;
      if (!description && !quote.trim()) continue;
      if (!description || !quote.trim()) throw new Error(`Ambiguity ${index + 1} needs both a description and verbatim quote.`);
      intentionalAmbiguities.push({guardId:`ui-ambiguity-${index + 1}`, description, anchors:[await exactWriterGuardAnchor(quote, `Ambiguity ${index + 1}`)]});
    }
    const stamp = Date.now(); const bindings = template.bindings;
    const body = {schemaVersion:writerGenerationCommandVersion,generationId:`ui-writer-generation-${stamp}`,requestId:`ui-writer-request-${stamp}`,idempotencyKey:`ui-writer-idempotency-${stamp}`,revisionTransactionId:bindings.revisionTransactionId,acceptedProposalId:bindings.acceptedProposalId,patchPreviewProposalId:bindings.patchPreviewProposalId,patchPreviewRevisionId:bindings.patchPreviewRevisionId,expectedPatchPreviewRecordDigest:bindings.expectedPatchPreviewRecordDigest,expectedHeadVersionId:bindings.expectedHeadVersionId,expectedHeadDigest:bindings.expectedHeadDigest,generationOperation:'modular-patch',variantCount:Number(form.elements.variantCount.value),intent:String(form.elements.intent.value || '').trim(),invariantBindings,intentionalAmbiguities};
    if (!body.intent) throw new Error('Describe the bounded writing goal.');
    button.disabled = true; button.textContent = 'Generating sealed alternatives…'; $('#writer-generation-panel').setAttribute('aria-busy','true');
    const result = await api(`/v1/projects/${state.projectId}/writer-generations`, {method:'POST', body:JSON.stringify(body)});
    if (result.authority?.acceptedHeadMutationPerformed !== false || result.authority?.canonMutationPerformed !== false || result.authority?.avatarParticipation !== 'not-invoked') throw new Error('Server did not return a truthful inert Writer generation result.');
    toast(`${formatNumber(result.variants?.length || 0)} bounded alternatives sealed · accepted manuscript unchanged`);
    state.writerTemplate = null;
    $('#writer-generation-workbench').innerHTML = '<div class="empty-state">Alternatives are sealed below. Inspect their exact branch diffs, or load fresh boundaries for another generation.</div>';
    await Promise.all([loadRevisionControl(), loadEvents()]); await loadWriterGenerations(true); await loadRewriteVariants();
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.textContent = label; $('#writer-generation-panel').removeAttribute('aria-busy'); renderWriterGenerationReadiness(); }
}

async function replayWriterGeneration(generationId, button) {
  if (!generationId) return; const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try { const result = await api(`/v1/projects/${state.projectId}/writer-generations/${encodeURIComponent(generationId)}/replay`, {cache:'no-store'}); toast(result.valid ? `Writer generation replay verified · ${formatNumber(result.variantCount)} inert variants` : `Writer generation replay failed: ${(result.failures || []).join(', ')}`, {assertive:!result.valid}); }
  catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

async function recoverWriterGenerations() {
  if (!state.projectId) return; const button = $('#writer-generation-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try { const result = await api(`/v1/projects/${state.projectId}/writer-generations/recover`, {cache:'no-store'}); toast(result.incompleteOrInvalidCount ? `${formatNumber(result.incompleteOrInvalidCount)} generation records need recovery` : `${formatNumber(result.validCount)} Writer generation records verified`, {assertive:Boolean(result.incompleteOrInvalidCount)}); await loadWriterGenerations(); }
  catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

async function openWriterVariantBranch(branchId) {
  if (!branchId) return;
  await loadRevisionControl();
  if (state.selectedRevisionBranchId !== branchId) await selectRevisionBranch(branchId);
  scrollToElement($('.revision-control-panel'), 'start'); focusSoon($('#revision-branch-detail'));
}

const continuitySentinelCommandVersion = 'hapa.continuity-sentinel-command.v1';
const continuitySentinelVerdicts = Object.freeze({
  eligible: 'eligible-for-separate-human-merge-review',
  blocked: 'blocked-by-continuity-sentinel',
});
const continuitySentinelAvatarParticipation = 'not-invoked';
const continuitySentinelDomains = [
  ['character','Character'], ['relationship','Relationships'], ['world','World rules'],
  ['timeline','Timeline'], ['inventory','Possessions'], ['injury','Injuries'],
  ['ability','Abilities'], ['knowledge','Knowledge'], ['promise-open-loop','Promises & open loops'],
  ['causality','Cause & effect'], ['canon-constraint','Canon constraints'],
];

function continuityWriterVariants() {
  return (state.writerGenerations?.items || []).flatMap(generation => (generation.variants || []).map(variant => ({...variant, generation})));
}

function renderContinuitySentinelVariants() {
  const select = $('#continuity-sentinel-variant'); if (!select) return;
  const variants = continuityWriterVariants(); const prior = state.continuitySentinelVariant?.variantId || select.value;
  select.innerHTML = variants.length
    ? '<option value="">Choose one exact proposal variant</option>' + variants.map(variant => `<option value="${esc(variant.variantId)}">${esc(variant.title || variant.variantKey)} · ${esc(variant.branch?.diffId || 'BranchDiff')}</option>`).join('')
    : '<option value="">Generate a bounded writing variant first</option>';
  if (variants.some(item => item.variantId === prior)) select.value = prior;
  $('#continuity-sentinel-load').disabled = !select.value;
}

function continuitySentinelVariantChanged() {
  const variantId = $('#continuity-sentinel-variant').value;
  state.continuitySentinelVariant = continuityWriterVariants().find(item => item.variantId === variantId) || null;
  state.continuitySentinelTemplate = null; state.continuitySentinelCandidateText = null;
  $('#continuity-sentinel-load').disabled = !state.continuitySentinelVariant;
  $('#continuity-sentinel-status').textContent = state.continuitySentinelVariant ? 'Ready to bind this exact variant and start explicit review.' : 'Choose one proposal-only Writer variant.';
  $('#continuity-sentinel-workbench').innerHTML = '<div class="empty-state">Load the exact lineage before assessing story-state consequences.</div>';
}

function continuitySentinelHistoryHtml(item) {
  const eligible = item.mergeEligible === true;
  const verdict = eligible ? continuitySentinelVerdicts.eligible : continuitySentinelVerdicts.blocked;
  const counts = item.counts || {};
  return `<article class="continuity-sentinel-record ${eligible ? 'is-eligible' : 'is-blocked'}"><div><span class="truth-label">${eligible ? 'ELIGIBLE FOR SEPARATE HUMAN REVIEW' : 'MERGE BLOCKED'}</span><h5>${esc(item.writerVariantId)}</h5><p>${esc(item.summary || 'Explicit Sentinel assessment')}</p><small>${esc(verdict)} · Revision ${formatNumber(item.revisionNumber)} · critical conflicts ${formatNumber(counts.criticalConflicts)} · critical unknowns ${formatNumber(counts.criticalUnknowns)} · unresolved canon ${formatNumber(counts.unresolvedCanon)}</small></div><div class="button-row"><button class="secondary compact" type="button" data-sentinel-open="${esc(item.sentinelId)}">Inspect</button><button class="ghost compact" type="button" data-sentinel-replay="${esc(item.sentinelId)}">Verify replay</button></div></article>`;
}

function renderContinuitySentinelHistory() {
  const items = state.continuitySentinels?.items || [];
  $('#continuity-sentinel-count').textContent = `${formatNumber(items.length)} assessment${items.length === 1 ? '' : 's'}`;
  $('#continuity-sentinel-list').innerHTML = items.length ? items.map(continuitySentinelHistoryHtml).join('') : '<div class="empty-state">No Writer variant has completed an explicit Sentinel assessment.</div>';
  $$('[data-sentinel-open]', $('#continuity-sentinel-list')).forEach(button => button.addEventListener('click', () => openContinuitySentinel(button.dataset.sentinelOpen)));
  $$('[data-sentinel-replay]', $('#continuity-sentinel-list')).forEach(button => button.addEventListener('click', () => replayContinuitySentinel(button.dataset.sentinelReplay, button)));
}

async function loadContinuitySentinels(focusPanel = false) {
  if (!state.projectId) return;
  const panel = $('#continuity-sentinel-panel'); panel.setAttribute('aria-busy','true');
  try {
    state.continuitySentinels = await api(`/v1/projects/${state.projectId}/continuity-sentinels`, {cache:'no-store'});
    renderContinuitySentinelVariants(); renderContinuitySentinelHistory();
    if (focusPanel) focusSoon($('#continuity-sentinel-workbench'));
  } catch (error) {
    state.continuitySentinels = null; renderContinuitySentinelHistory();
    $('#continuity-sentinel-status').textContent = error.message;
  } finally { panel.removeAttribute('aria-busy'); }
}

function continuityAnchor(text, startOffset, endOffset, sourceKind, evidenceId, role) {
  const codePoints = [...String(text || '')];
  const start = Math.max(0, Math.min(codePoints.length - 1, Number(startOffset || 0) - 80));
  const requestedEnd = Math.max(Number(endOffset || 0), Number(startOffset || 0) + 1);
  const end = Math.min(codePoints.length, Math.max(start + 1, requestedEnd + 80));
  const exactText = codePoints.slice(start, end).join('');
  return {evidenceId, sourceKind, startOffset:start, endOffset:end, exactText, role};
}

function continuityDomainRowHtml([domain, label]) {
  return `<fieldset class="continuity-domain-card" data-continuity-domain="${esc(domain)}"><legend>${esc(label)}</legend><div class="continuity-domain-primary"><label><span>Conclusion</span><select name="state" required><option value="">Choose after review</option><option value="no-change-observed">No state change observed</option><option value="candidate-change">Candidate state change</option><option value="unknown">Important unknown</option><option value="conflict">Continuity conflict</option></select></label><label><span>State label</span><input name="stateKey" placeholder="${esc(domain)}:character-or-system:field"></label><label><span>Subjects (IDs, one per line)</span><textarea name="subjectIds" rows="2" placeholder="character:mara"></textarea></label></div><div class="continuity-domain-detail"><label data-domain-field="before"><span>Before</span><input name="before" placeholder="What was true in the accepted base?"></label><label data-domain-field="after"><span>After / proposed</span><input name="after" placeholder="What would become true?"></label><label data-domain-field="changeType"><span>Change kind</span><select name="changeType"><option value="modify">Modify</option><option value="add">Add</option><option value="remove">Remove</option><option value="transfer">Transfer</option><option value="open">Open</option><option value="resolve">Resolve</option><option value="break">Break</option><option value="reveal">Reveal</option><option value="conceal">Conceal</option><option value="cause">Cause</option><option value="prevent">Prevent</option><option value="preserve">Preserve</option></select></label><label data-domain-field="severity"><span>Risk severity</span><select name="severity"><option value="critical">Critical</option><option value="high">High</option><option value="medium" selected>Medium</option><option value="low">Low</option></select></label><label data-domain-field="conflictType"><span>Conflict kind</span><select name="conflictType"><option value="contradiction">Contradiction</option><option value="impossible-transition">Impossible transition</option><option value="missing-prerequisite">Missing prerequisite</option><option value="timeline-collision">Timeline collision</option><option value="knowledge-leak">Knowledge leak</option><option value="canon-violation">Canon violation</option><option value="causal-gap">Causal gap</option><option value="unresolved-loop">Unresolved loop</option><option value="ambiguous-state">Ambiguous state</option></select></label><label><span>Downstream state labels (one per line)</span><textarea name="dependencies" rows="2" placeholder="knowledge:mara:knows-deadline"></textarea></label></div><label><span>Evidence-backed reasoning</span><textarea name="rationale" rows="3" required placeholder="Compare the accepted base and this exact variant. Say what changes, what does not, and why."></textarea></label><label data-domain-field="remediation"><span>What would resolve the conflict?</span><textarea name="remediation" rows="2"></textarea></label></fieldset>`;
}

function syncContinuityDomainRow(row) {
  const stateValue = $('select[name="state"]', row).value;
  const visible = {
    before: stateValue === 'candidate-change', after: stateValue === 'candidate-change',
    changeType: stateValue === 'candidate-change', severity: ['unknown','conflict'].includes(stateValue),
    conflictType: stateValue === 'conflict', remediation: stateValue === 'conflict',
  };
  Object.entries(visible).forEach(([field, show]) => { const node = $(`[data-domain-field="${field}"]`, row); if (node) node.hidden = !show; });
}

function renderContinuitySentinelTemplate() {
  const template = state.continuitySentinelTemplate; const variant = state.continuitySentinelVariant;
  if (!template || !variant) return;
  const source = template.sourceBinding; const cards = (source.cardRuns || []).map(item => `<li><strong>${esc(item.cardId)}</strong><span>${esc(item.role)} · revision ${esc(item.cardRevisionId)}</span><small>${esc(String(item.recordDigest).slice(0,18))}…</small></li>`).join('');
  const constraints = (template.requiredCanonConstraints || []).map(item => `<fieldset class="continuity-canon-card" data-continuity-constraint="${esc(item.constraintId)}"><legend>${esc(item.criticality.toUpperCase())} · ${esc(item.sourcePath)}</legend><p>${esc(item.statement)}</p><div class="form-grid"><label><span>Finding</span><select name="status" required><option value="">Choose after review</option><option value="preserved">Preserved</option><option value="violated">Violated</option><option value="unknown">Unknown</option></select></label><label><span>Reason</span><textarea name="rationale" rows="2" required></textarea></label></div></fieldset>`).join('');
  $('#continuity-sentinel-status').textContent = `${formatNumber(template.sourceOperationIds?.length || 0)} exact Writer operation${template.sourceOperationIds?.length === 1 ? '' : 's'} · ${formatNumber(template.requiredCanonConstraints?.length || 0)} mandatory constraint${template.requiredCanonConstraints?.length === 1 ? '' : 's'}`;
  $('#continuity-sentinel-workbench').innerHTML = `<div class="continuity-sentinel-bindings"><div><span>Writer variant</span><strong>${esc(source.writerVariant.variantId)}</strong><small>${esc(source.writerVariant.recordDigest)}</small></div><div><span>Exact BranchDiff</span><strong>${esc(source.branchDiff.diffId)}</strong><small>${esc(source.branchDiff.diffRecordDigest)}</small></div><div><span>Patch Preview</span><strong>${esc(source.patchPreview.revisionId)}</strong><small>${esc(source.patchPreview.recordDigest)}</small></div><div><span>Accepted Card transaction</span><strong>${esc(source.revisionTransaction.transactionId)}</strong><small>${esc(source.revisionTransaction.recordDigest)}</small></div><div><span>Accepted base</span><strong>${esc(source.acceptedBase.manuscriptVersionId)}</strong><small>${esc(source.acceptedBase.manuscriptDigest)}</small></div><div><span>Constitution snapshot</span><strong>${formatNumber(template.requiredCanonConstraints?.length || 0)} checks</strong><small>${esc(source.constitution.recordDigest)}</small></div></div><section><h4>Cards supplying the accepted reasoning lineage</h4><ul class="continuity-card-lineage">${cards}</ul></section><form id="continuity-sentinel-form" class="stack-form"><label><span>Assessment summary</span><textarea name="summary" rows="3" required placeholder="What does this exact variant change, preserve, leave unknown, or put at risk?"></textarea></label><section><div class="continuity-section-heading"><h4>Modular story-state review</h4><p>Every domain requires an explicit conclusion. Nothing defaults to passing.</p></div><div class="continuity-domain-grid">${continuitySentinelDomains.map(continuityDomainRowHtml).join('')}</div></section><section><div class="continuity-section-heading"><h4>Protected invariants & constitution</h4><p>Each exact constraint must be assessed against the accepted base and candidate.</p></div><div class="continuity-canon-grid">${constraints || '<p class="empty-state">No non-empty constitution constraint was present; transaction invariants still remain mandatory when declared.</p>'}</div></section><button class="primary" id="continuity-sentinel-submit" type="submit">Append Sentinel assessment</button><p class="fine-print">Submitting records a full new assessment revision. It does not merge, apply, promote canon, update Story Objects, dispatch work, or claim Avatar participation.</p></form>`;
  $$('.continuity-domain-card', $('#continuity-sentinel-form')).forEach(row => { $('select[name="state"]', row).addEventListener('change', () => syncContinuityDomainRow(row)); syncContinuityDomainRow(row); });
  $('#continuity-sentinel-form').addEventListener('submit', appendContinuitySentinel);
}

async function loadContinuitySentinelTemplate() {
  const variantId = $('#continuity-sentinel-variant').value; if (!variantId || !state.projectId) return;
  state.continuitySentinelVariant = continuityWriterVariants().find(item => item.variantId === variantId) || null;
  if (!state.continuitySentinelVariant) return toast('That Writer variant is no longer available', {assertive:true});
  const button = $('#continuity-sentinel-load'); const label = button.textContent; button.disabled = true; button.textContent = 'Binding exact lineage…';
  $('#continuity-sentinel-panel').setAttribute('aria-busy','true');
  try {
    const query = new URLSearchParams({writerVariantId:variantId});
    const [template, candidate] = await Promise.all([
      api(`/v1/projects/${state.projectId}/continuity-sentinel-template?${query}`, {cache:'no-store'}),
      api(`/v1/projects/${state.projectId}/content-artifacts/${encodeURIComponent(state.continuitySentinelVariant.branch.targetSnapshotReferenceId)}/content?representation=text`, {cache:'no-store'}),
    ]);
    if (state.manuscriptVersion?.id !== template.sourceBinding.acceptedBase.manuscriptVersionId) await loadManuscript();
    if (state.manuscriptVersion?.id !== template.sourceBinding.acceptedBase.manuscriptVersionId) throw new Error('The accepted manuscript advanced; this Writer variant needs a fresh generation.');
    state.continuitySentinelTemplate = template; state.continuitySentinelCandidateText = candidate.content;
    renderContinuitySentinelTemplate(); focusSoon($('#continuity-sentinel-workbench'));
  } catch (error) { $('#continuity-sentinel-status').textContent = error.message; toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; $('#continuity-sentinel-panel').removeAttribute('aria-busy'); }
}

function continuityLines(value) {
  return [...new Set(String(value || '').split(/\r?\n/).map(item => item.trim()).filter(Boolean))];
}

function continuitySafeId(value, fallback) {
  const cleaned = String(value || '').trim().replace(/[^A-Za-z0-9._:-]+/g, '-').replace(/^-+|-+$/g, '').slice(0,220);
  return cleaned || fallback;
}

async function appendContinuitySentinel(event) {
  event.preventDefault();
  const template = state.continuitySentinelTemplate; const variant = state.continuitySentinelVariant;
  if (!template || !variant) return;
  const form = event.currentTarget; const button = $('#continuity-sentinel-submit'); const label = button.textContent;
  const baseText = state.manuscriptVersion?.content || ''; const candidateText = state.continuitySentinelCandidateText || '';
  const operations = variant.allowedChanges || [];
  if (!operations.length || !baseText || !candidateText) return toast('Exact accepted and candidate text are required', {assertive:true});
  try {
    const evidenceAnchors = [];
    for (const [operationIndex, operation] of operations.entries()) {
      const beforeAnchor = continuityAnchor(baseText, operation.permission.baseStartOffset, operation.permission.baseEndOffset, 'accepted-base', `sentinel-evidence-accepted-${operationIndex + 1}`, 'before-state');
      const afterAnchor = continuityAnchor(candidateText, operation.result.targetStartOffset, operation.result.targetEndOffset, 'writer-variant', `sentinel-evidence-candidate-${operationIndex + 1}`, 'after-state');
      beforeAnchor.textDigest = await sha256Text(beforeAnchor.exactText); afterAnchor.textDigest = await sha256Text(afterAnchor.exactText);
      evidenceAnchors.push(beforeAnchor, afterAnchor);
    }
    const evidenceIds = evidenceAnchors.map(item => item.evidenceId); const sourceOperationIds = template.sourceOperationIds || [];
    const candidateChanges = []; const unknowns = []; const conflicts = []; const assessments = []; const stateEntries = [];
    for (const [index, [domain]] of continuitySentinelDomains.entries()) {
      const row = $(`[data-continuity-domain="${domain}"]`, form); const conclusion = $('select[name="state"]', row).value;
      if (!conclusion) throw new Error(`Choose a conclusion for ${continuitySentinelDomains[index][1]}.`);
      const rationale = $('textarea[name="rationale"]', row).value.trim(); if (!rationale) throw new Error(`Explain the ${continuitySentinelDomains[index][1]} conclusion.`);
      const stateKey = continuitySafeId($('input[name="stateKey"]', row).value, `${domain}:assessment`);
      const dependencies = continuityLines($('textarea[name="dependencies"]', row).value).map((item, dependencyIndex) => continuitySafeId(item, `${stateKey}:dependency-${dependencyIndex + 1}`));
      const changeIds = []; const unknownIds = []; const conflictIds = [];
      if (conclusion === 'candidate-change') {
        const changeId = `sentinel-change-${index + 1}`; changeIds.push(changeId);
        const subjects = continuityLines($('textarea[name="subjectIds"]', row).value).map((item, subjectIndex) => continuitySafeId(item, `${domain}:subject-${subjectIndex + 1}`));
        if (!subjects.length) throw new Error(`Name at least one subject ID for the ${continuitySentinelDomains[index][1]} change.`);
        const before = $('input[name="before"]', row).value; const after = $('input[name="after"]', row).value;
        if (!after.trim()) throw new Error(`Describe the proposed ${continuitySentinelDomains[index][1]} state.`);
        candidateChanges.push({changeId,domain,stateKey,subjectIds:subjects,changeType:$('select[name="changeType"]', row).value,intentionality:'inferred',before:before.trim()?{kind:'text',text:before.trim()}:{kind:'unknown'},after:{kind:'text',text:after.trim()},evidenceIds,sourceOperationIds,dependentStateKeys:dependencies,confidence:0.7,rationale});
        stateEntries.push({stateKey, changeId, dependencies});
      } else if (conclusion === 'unknown') {
        const unknownId = `sentinel-unknown-${index + 1}`; unknownIds.push(unknownId);
        unknowns.push({unknownId,domain,stateKey,question:rationale,severity:$('select[name="severity"]', row).value,evidenceIds,sourceOperationIds,dependentStateKeys:dependencies,rationale});
      } else if (conclusion === 'conflict') {
        const conflictId = `sentinel-conflict-${index + 1}`; conflictIds.push(conflictId);
        const remediation = $('textarea[name="remediation"]', row).value.trim(); if (!remediation) throw new Error(`Describe how to resolve the ${continuitySentinelDomains[index][1]} conflict.`);
        conflicts.push({conflictId,domain,stateKey,conflictType:$('select[name="conflictType"]', row).value,severity:$('select[name="severity"]', row).value,changeIds:[],evidenceIds,sourceOperationIds,dependentStateKeys:dependencies,description:rationale,remediation});
      }
      assessments.push({domain,state:conclusion,changeIds,unknownIds,conflictIds,evidenceIds,sourceOperationIds,rationale});
    }
    const knownStateKeys = new Set([
      ...candidateChanges.map(item => item.stateKey), ...unknowns.map(item => item.stateKey), ...conflicts.map(item => item.stateKey),
    ]);
    const propagationEdges = [];
    stateEntries.forEach(entry => entry.dependencies.forEach((dependency, index) => {
      if (!knownStateKeys.has(dependency)) return;
      propagationEdges.push({edgeId:`sentinel-edge-${propagationEdges.length + 1}`,fromStateKey:entry.stateKey,toStateKey:dependency,relation:'causes',changeIds:[entry.changeId],evidenceIds,rationale:'Explicit candidate-state dependency declared in this Sentinel revision.'});
    }));
    const canonConstraints = [];
    for (const item of template.requiredCanonConstraints || []) {
      const row = $(`[data-continuity-constraint="${item.constraintId}"]`, form); const status = $('select[name="status"]', row).value; const rationale = $('textarea[name="rationale"]', row).value.trim();
      if (!status || !rationale) throw new Error(`Assess the protected constraint: ${item.statement}`);
      canonConstraints.push({constraintId:item.constraintId,statement:item.statement,criticality:item.criticality,status,authority:item.authority,evidenceIds,changeIds:[],rationale});
    }
    const stamp = Date.now(); const latest = template.latestRevision;
    const sentinelId = latest?.sentinelId || continuitySafeId(`continuity-sentinel-${variant.variantId}`, `continuity-sentinel-${stamp}`);
    const body = {schemaVersion:continuitySentinelCommandVersion,sentinelId,revisionId:`${sentinelId}-r-${stamp}`,requestId:`continuity-sentinel-request-${stamp}`,idempotencyKey:`continuity-sentinel-idempotency-${stamp}`,writerVariantId:variant.variantId,expectedWriterVariantRecordDigest:template.expectedWriterVariantRecordDigest,expectedConstitutionDigest:template.expectedConstitutionDigest,expectedParentRevisionId:latest?.revisionId || null,expectedParentRevisionDigest:latest?.recordDigest || null,analysis:{summary:String(new FormData(form).get('summary') || '').trim(),evidenceAnchors,candidateChanges,unknowns,conflicts,canonConstraints,propagationEdges,domainAssessments:assessments}};
    button.disabled = true; button.textContent = 'Sealing assessment…'; $('#continuity-sentinel-panel').setAttribute('aria-busy','true');
    const result = await api(`/v1/projects/${state.projectId}/continuity-sentinels`, {method:'POST',body:JSON.stringify(body)});
    const verdict = result.revision.verdict; toast(verdict.mergeEligible ? 'Sentinel passed · separate human merge review is now eligible' : `Sentinel blocked merge · ${formatNumber(verdict.blockers?.length || 0)} threshold issue${verdict.blockers?.length === 1 ? '' : 's'}`, {assertive:!verdict.mergeEligible});
    await Promise.all([loadContinuitySentinels(), loadRevisionControl(), loadEvents()]); await openContinuitySentinel(result.revision.sentinelId);
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; $('#continuity-sentinel-panel').removeAttribute('aria-busy'); }
}

async function openContinuitySentinel(sentinelId) {
  try {
    const item = await api(`/v1/projects/${state.projectId}/continuity-sentinels/${encodeURIComponent(sentinelId)}`, {cache:'no-store'}); const revision = item.revision; const verdict = revision.verdict; const eligible = verdict.mergeEligible === true;
    const domainRows = revision.analysis.domainAssessments.map(entry => `<li><strong>${esc(continuitySentinelDomains.find(item => item[0] === entry.domain)?.[1] || entry.domain)}</strong><span>${esc(entry.state.replaceAll('-', ' '))}</span><small>${esc(entry.rationale)}</small></li>`).join('');
    const blockers = (verdict.blockers || []).map(entry => `<li>${esc(entry.code.replaceAll('-', ' '))} · ${formatNumber(entry.observed)} observed · maximum ${formatNumber(entry.maximum)}</li>`).join('');
    const verdictCode = eligible ? continuitySentinelVerdicts.eligible : continuitySentinelVerdicts.blocked;
    $('#continuity-sentinel-workbench').innerHTML = `<div class="continuity-verdict ${eligible ? 'is-eligible' : 'is-blocked'}" ${eligible ? 'role="status"' : 'role="alert"'}><span class="truth-label">${eligible ? 'ELIGIBLE FOR SEPARATE HUMAN MERGE REVIEW' : 'MERGE BLOCKED BY CONTINUITY SENTINEL'}</span><h4>${esc(revision.analysis.summary)}</h4><p>${esc(verdictCode)} · Revision ${formatNumber(revision.revisionNumber)} · ${esc(revision.revisionId)}</p>${blockers ? `<ul>${blockers}</ul>` : '<p>No independent threshold was exceeded.</p>'}</div><div class="continuity-sentinel-bindings"><div><span>Writer variant</span><strong>${esc(revision.sourceBinding.writerVariant.variantId)}</strong><small>${esc(revision.sourceBinding.writerVariant.recordDigest)}</small></div><div><span>BranchDiff</span><strong>${esc(revision.sourceBinding.branchDiff.diffId)}</strong><small>${esc(revision.sourceBinding.branchDiff.diffRecordDigest)}</small></div><div><span>Card runs</span><strong>${formatNumber(revision.sourceBinding.cardRuns.length)}</strong><small>Avatar participation: ${esc(continuitySentinelAvatarParticipation)}</small></div><div><span>Accepted base</span><strong>${esc(revision.sourceBinding.acceptedBase.manuscriptVersionId)}</strong><small>${item.sourceStale ? 'Source is now stale' : 'Source binding current'}</small></div></div><h4>Eleven-domain assessment</h4><ul class="continuity-domain-results">${domainRows}</ul><p class="fine-print">Candidate changes ${formatNumber(revision.analysis.candidateChanges.length)} · unknowns ${formatNumber(revision.analysis.unknowns.length)} · conflicts ${formatNumber(revision.analysis.conflicts.length)} · propagation edges ${formatNumber(revision.analysis.propagationEdges.length)} · accepted head unchanged by this record.</p>`;
    scrollToElement($('#continuity-sentinel-panel'), 'start'); focusSoon($('#continuity-sentinel-workbench'));
  } catch (error) { toast(error.message, {assertive:true}); }
}

async function replayContinuitySentinel(sentinelId, button) {
  const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try { const result = await api(`/v1/projects/${state.projectId}/continuity-sentinels/${encodeURIComponent(sentinelId)}/replay`, {cache:'no-store'}); toast(result.valid ? `${formatNumber(result.revisionCount)} Sentinel revision${result.revisionCount === 1 ? '' : 's'} replayed exactly` : `Sentinel replay failed: ${(result.failures || []).join(', ')}`, {assertive:!result.valid}); }
  catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

async function recoverContinuitySentinels() {
  if (!state.projectId) return; const button = $('#continuity-sentinel-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try { const result = await api(`/v1/projects/${state.projectId}/continuity-sentinels/recover`, {cache:'no-store'}); toast(result.invalidCount ? `${formatNumber(result.invalidCount)} Sentinel record${result.invalidCount === 1 ? '' : 's'} need attention` : `${formatNumber(result.validCount)} Sentinel record${result.validCount === 1 ? '' : 's'} verified`, {assertive:Boolean(result.invalidCount)}); await loadContinuitySentinels(); }
  catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

function blindLines(value) {
  return [...new Set(String(value || '').split(/\r?\n/).map(item => item.trim()).filter(Boolean))];
}

function blindPriorityId(label, index) {
  const slug = String(label || '').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '').slice(0, 180) || 'priority';
  return `${slug}-${index + 1}`;
}

function blindProfilePayload(form) {
  const priorityLines = blindLines(form.get('priorities'));
  const priorities = priorityLines.map((line, index) => {
    const pieces = line.split('|').map(item => item.trim());
    const label = pieces[0]; const weight = Number(pieces[1]);
    if (!label || !Number.isFinite(weight) || weight <= 0 || weight > 1) throw new Error(`Priority line ${index + 1} needs “label | weight” with a weight above 0 and at most 1.`);
    return {id:blindPriorityId(label, index), label, weight};
  });
  if (!priorities.length) throw new Error('Add at least one reader priority.');
  return {
    schemaVersion:'hapa.reader-profile.v1',
    name:String(form.get('name') || '').trim(),
    description:String(form.get('description') || '').trim(),
    audienceSignals:blindLines(form.get('audienceSignals')),
    intendedReaderExperience:blindLines(form.get('intendedReaderExperience')),
    genreExpectations:blindLines(form.get('genreExpectations')),
    sensitivities:blindLines(form.get('sensitivities')),
    priorities,
  };
}

function renderBlindProfiles() {
  const profiles = state.readerProfiles || [];
  const profileSelect = $('#blind-profile-select'); const sessionSelect = $('#blind-session-profile');
  const priorProfile = profileSelect.value; const priorSession = sessionSelect.value;
  profileSelect.innerHTML = '<option value="">Choose an approved profile</option>' + profiles.map(item => `<option value="${esc(item.profileId)}">${esc(item.current?.payload?.name || 'Unnamed reader')} · revision ${formatNumber(item.current?.revisionNumber || 0)}</option>`).join('');
  sessionSelect.innerHTML = '<option value="">Choose an approved profile revision</option>' + profiles.map(item => `<option value="${esc(item.currentRevisionId)}">${esc(item.current?.payload?.name || 'Unnamed reader')} · pinned revision ${formatNumber(item.current?.revisionNumber || 0)}</option>`).join('');
  if (profiles.some(item => item.profileId === priorProfile)) profileSelect.value = priorProfile;
  if (profiles.some(item => item.currentRevisionId === priorSession)) sessionSelect.value = priorSession;
  else if (profiles[0]) sessionSelect.value = profiles[0].currentRevisionId;
  $('#blind-profile-summary').textContent = profiles.length ? `${formatNumber(profiles.length)} human-approved reader profile${profiles.length === 1 ? '' : 's'} · each session pins one exact immutable revision.` : 'No approved reader profile yet.';
  $('#blind-profile-revise').disabled = !profileSelect.value;
}

function populateBlindProfileForm() {
  const profile = (state.readerProfiles || []).find(item => item.profileId === $('#blind-profile-select').value);
  const form = $('#blind-profile-form'); const payload = profile?.current?.payload;
  $('#blind-profile-revise').disabled = !profile;
  if (!payload) return;
  for (const key of ['name','description']) form.elements[key].value = payload[key] || '';
  for (const key of ['audienceSignals','intendedReaderExperience','genreExpectations','sensitivities']) form.elements[key].value = (payload[key] || []).join('\n');
  form.elements.priorities.value = (payload.priorities || []).map(item => `${item.label} | ${item.weight}`).join('\n');
  form.elements.reason.value = '';
  form.elements.approval.checked = false;
}

async function loadBlindVersionOptions() {
  const options = []; const seen = new Set();
  const head = state.revisionHead?.acceptedHead;
  if (head?.manuscriptVersionId) {
    seen.add(head.manuscriptVersionId);
    options.push({id:head.manuscriptVersionId, kind:'accepted', label:`Accepted manuscript · ${formatNumber(head.wordCount)} words`});
  }
  const branchRecords = await Promise.all((state.revisionBranches?.items || []).map(item => api(`/v1/projects/${state.projectId}/revision-branches/${encodeURIComponent(item.branchId)}?includeDiffs=true`)));
  let candidateNumber = 0;
  branchRecords.forEach(branch => (branch.diffs || []).forEach(diff => {
    const id = diff.target?.manuscriptVersionId;
    if (!id || seen.has(id)) return;
    seen.add(id); candidateNumber += 1;
    options.push({id, kind:'candidate', label:`Unaccepted branch candidate ${candidateNumber} · immutable proposal`});
  }));
  state.blindVersionOptions = options;
  const baseline = $('#blind-baseline-version'); const candidate = $('#blind-candidate-version');
  const priorBaseline = baseline.value; const priorCandidate = candidate.value;
  const optionMarkup = options.map(item => `<option value="${esc(item.id)}">${esc(item.label)}</option>`).join('');
  baseline.innerHTML = optionMarkup || '<option value="">No eligible version</option>';
  candidate.innerHTML = optionMarkup || '<option value="">No eligible version</option>';
  baseline.value = options.some(item => item.id === priorBaseline) ? priorBaseline : (options.find(item => item.kind === 'accepted')?.id || options[0]?.id || '');
  candidate.value = options.some(item => item.id === priorCandidate) ? priorCandidate : (options.find(item => item.kind === 'candidate')?.id || options.find(item => item.id !== baseline.value)?.id || '');
}

function renderBlindSessions() {
  const sessions = state.blindSessions || [];
  $('#blind-session-list').innerHTML = sessions.length ? sessions.map((item, index) => `<button class="blind-session-row ${item.sessionId === state.selectedBlindSessionId ? 'selected' : ''}" type="button" data-blind-session="${esc(item.sessionId)}" aria-pressed="${item.sessionId === state.selectedBlindSessionId}"><strong>Review ${formatNumber(sessions.length - index)}</strong><span>${esc(item.state.replaceAll('-', ' '))}</span><small>${esc(item.scopeLabel)} · ${formatNumber(item.completedRoles?.length || 0)} of 4 roles complete</small></button>`).join('') : '<div class="empty-state">No blind review sessions yet.</div>';
  $$('[data-blind-session]', $('#blind-session-list')).forEach(button => button.addEventListener('click', () => selectBlindSession(button.dataset.blindSession)));
}

function renderBlindParticipantFields() {
  $('#blind-participant-type').value = 'human';
}

function blindRoleParticipant(result) {
  if (result?.participant?.participantType !== 'provider-model') return 'human reader';
  const provenance = result.participant.executionProvenance;
  return provenance?.verificationStatus === 'verified' ? `verified provider-model ${provenance.providerId} / ${provenance.modelId} · invocation ${provenance.invocationId} · not an Avatar` : 'provider-model provenance rejected';
}

function renderBlindSeal(session) {
  const node = $('#blind-seal-result'); const seal = session?.seal;
  if (!seal) {
    const completed = session?.completedRoles || []; const missing = session?.missingRoles || [];
    node.innerHTML = session ? `<div class="blind-role-results">${completed.map(role => `<div class="blind-role-result"><b>${esc(role)}</b> assessment sealed · preference and A/B mapping remain hidden</div>`).join('') || '<div class="empty-state">No role results yet.</div>'}</div><p class="fine-print">Still needed: ${missing.map(role => esc(role)).join(', ') || 'none'}. Before explicit seal, version IDs, branch names, change summaries, Advocate preferences, Card recommendations, and mapping remain hidden.</p>` : '<div class="empty-state">The A/B mapping remains hidden.</div>';
    return;
  }
  const mappings = ['A','B'].map(slot => {
    const item = seal.revealedMapping[slot];
    return `<div><span>Sample ${slot} · ${esc(item.versionRole)}</span><b>${esc(item.versionRole === 'candidate' ? 'Evaluated candidate' : 'First version')}</b><small>${esc(item.manuscriptVersionId)} · offsets ${formatNumber(item.startOffset)}–${formatNumber(item.endOffset)}</small></div>`;
  }).join('');
  const roleResults = (seal.roleOutcomes || []).map(outcome => {
    const result = (session.results || []).find(item => item.resultId === outcome.resultId);
    return `<div class="blind-role-result"><b>${esc(outcome.role)}</b> preferred ${esc(outcome.preferredVersionRole)} · ${esc(blindRoleParticipant(result))}</div>`;
  }).join('');
  node.innerHTML = `<div class="blind-unblind"><span class="kicker">SEALED & UNBLINDED · EVALUATION ONLY</span><h3>${esc(seal.outcome.replaceAll('-', ' '))}</h3><div class="blind-mapping">${mappings}</div><div class="blind-role-results">${roleResults}</div><p><strong>Evaluation is not acceptance.</strong> The accepted manuscript head remains unchanged. A separate explicit human revision decision is still required.</p><p class="fine-print">${esc(seal.interpretation)} · sealed ${esc(seal.sealDigest)}</p></div>`;
}

function renderBlindBoundaryImpact(session, packet) {
  const node = $('#blind-impact-grid');
  if (!session || !packet) {
    node.innerHTML = '<div class="boundary-impact-card"><span>MEMORY</span><strong>No session selected</strong><p>No evaluation record is in scope.</p></div><div class="boundary-impact-card"><span>CANON</span><strong>No mutation authority</strong><p>Blind Review cannot promote or accept prose.</p></div><div class="boundary-impact-card"><span>IDENTITY</span><strong>No participant bound</strong><p>Story identities remain untouched.</p></div>';
    return;
  }
  const resultCount = (session.results || []).length;
  const missingCount = (session.missingRoles || []).length;
  const stateLabel = String(session.state || 'open').replaceAll('-', ' ');
  node.innerHTML = `<article class="boundary-impact-card"><span>MEMORY</span><strong>${formatNumber(resultCount)} immutable reader assessment${resultCount === 1 ? '' : 's'}</strong><p>Only evaluation/profile/session lineage is appended. Sample text and story-memory state are not rewritten.</p><small>${formatNumber(missingCount)} reader role${missingCount === 1 ? '' : 's'} still open · session ${esc(stateLabel)}.</small></article><article class="boundary-impact-card"><span>CANON</span><strong>Evaluation only · no canon write</strong><p>Sealing may reveal the A/B mapping; it cannot accept either version or move the accepted head.</p><small>Canon mutation: NO · acceptance: separate explicit human revision decision.</small></article><article class="boundary-impact-card"><span>IDENTITY</span><strong>Reader roles stay separate from story identities</strong><p>Participant actor IDs and the approved audience profile prove evaluation authorship only. They cannot alter Character incarnation, knowledge, or Avatar identity.</p><small>Story identity mutation: NO · Avatar participation: only with sealed invocation provenance.</small></article>`;
}

function renderBlindSession() {
  renderBlindProfiles(); renderBlindSessions(); renderBlindParticipantFields();
  const session = state.blindSession; const packet = state.blindPacket; const status = $('#blind-session-status'); const sealed = session?.state === 'sealed';
  if (!session || !packet) {
    status.className = 'status-dot amber'; status.textContent = 'Choose a session';
    $('#blind-samples').innerHTML = '<div class="empty-state">Create or select a blind session to load its reviewer-safe packet.</div>';
    $('#blind-result-submit').disabled = true; $('#blind-seal').disabled = true; $('#blind-replay').disabled = true; renderBlindBoundaryImpact(null, null); renderBlindSeal(null); return;
  }
  status.className = `status-dot ${sealed ? '' : 'amber'}`;
  status.textContent = sealed ? 'Sealed · mapping revealed below' : `${session.state.replaceAll('-', ' ')} · mapping hidden`;
  $('#blind-samples').innerHTML = packet.samples.map(sample => `<article class="blind-sample"><h4>SAMPLE ${esc(sample.slot)} · OPAQUE</h4><pre>${esc(sample.content)}</pre></article>`).join('');
  const roleSelect = $('#blind-role'); const priorRole = roleSelect.value; const missing = session.missingRoles || [];
  roleSelect.innerHTML = missing.map(role => `<option value="${esc(role)}">${esc(role.replaceAll('-', ' '))}</option>`).join('') || '<option value="">All roles complete</option>';
  if (missing.includes(priorRole)) roleSelect.value = priorRole;
  $('#blind-result-submit').disabled = sealed || !missing.length;
  $('#blind-replay').disabled = false;
  $('#blind-seal').disabled = session.state !== 'ready-to-seal' || !$('#blind-seal-confirm').checked;
  renderBlindBoundaryImpact(session, packet);
  renderBlindSeal(session);
}

async function selectBlindSession(sessionId) {
  if (!state.projectId || !sessionId) return;
  state.selectedBlindSessionId = sessionId; $('#blind-reader-workbench').setAttribute('aria-busy', 'true'); renderBlindSessions();
  try {
    [state.blindSession, state.blindPacket] = await Promise.all([
      api(`/v1/projects/${state.projectId}/blind-evaluations/${encodeURIComponent(sessionId)}`),
      api(`/v1/projects/${state.projectId}/blind-evaluations/${encodeURIComponent(sessionId)}/packet`),
    ]);
    renderBlindSession(); focusSoon($('#blind-reader-title'));
  } catch (error) { state.blindSession = null; state.blindPacket = null; renderBlindSession(); toast(error.message); }
  finally { $('#blind-reader-workbench').setAttribute('aria-busy', 'false'); }
}

async function loadBlindEvaluation(showToast = false) {
  if (!state.projectId) return;
  try {
    const [profiles, sessions] = await Promise.all([
      api(`/v1/projects/${state.projectId}/reader-profiles`),
      api(`/v1/projects/${state.projectId}/blind-evaluations`),
    ]);
    state.readerProfiles = profiles.items || []; state.blindSessions = sessions.items || [];
    if (!state.blindSessions.some(item => item.sessionId === state.selectedBlindSessionId)) state.selectedBlindSessionId = state.blindSessions[0]?.sessionId || null;
    renderBlindProfiles(); renderBlindSessions(); await loadBlindVersionOptions();
    if (state.selectedBlindSessionId) await selectBlindSession(state.selectedBlindSessionId);
    else { state.blindSession = null; state.blindPacket = null; renderBlindSession(); }
    if (showToast) toast('Blind Review records refreshed');
  } catch (error) { state.readerProfiles = []; state.blindSessions = []; state.blindSession = null; state.blindPacket = null; renderBlindSession(); if (showToast) toast(error.message); }
}

async function saveBlindReaderProfile(event) {
  event.preventDefault(); if (!state.projectId) return toast('Choose a project first');
  const formNode = event.currentTarget; const action = event.submitter?.dataset.profileAction || 'create';
  if (!formNode.elements.approval.checked) return toast('Human approval is required before pinning this reader profile.');
  const selected = (state.readerProfiles || []).find(item => item.profileId === $('#blind-profile-select').value);
  if (action === 'revise' && !selected) return toast('Choose the reader profile you want to revise.');
  try {
    const form = new FormData(formNode); const body = {profile:blindProfilePayload(form), reason:String(form.get('reason') || '').trim(), actorId:'human:author'};
    if (action === 'revise') body.expectedParentRevisionId = selected.currentRevisionId;
    const path = action === 'revise' ? `/v1/projects/${state.projectId}/reader-profiles/${encodeURIComponent(selected.profileId)}/revisions` : `/v1/projects/${state.projectId}/reader-profiles`;
    await api(path, {method:'POST', body:JSON.stringify(body)});
    toast(action === 'revise' ? 'Reader profile revision appended and approved' : 'Reader profile created and human-approved');
    formNode.reset(); await loadBlindEvaluation();
  } catch (error) { toast(error.message); }
}

function blindScopeFromForm(form) {
  const values = ['scopeLabel','baselineStart','baselineEnd','candidateStart','candidateEnd'].map(key => String(form.get(key) || '').trim());
  if (values.every(value => !value)) return null;
  if (values.some(value => !value)) throw new Error('A bounded scope needs its label and all four start/end offsets.');
  return {label:values[0], baseline:{startOffset:Number(values[1]), endOffset:Number(values[2])}, candidate:{startOffset:Number(values[3]), endOffset:Number(values[4])}};
}

async function createBlindEvaluation(event) {
  event.preventDefault(); if (!state.projectId) return toast('Choose a project first');
  try {
    const form = new FormData(event.currentTarget); const baselineVersionId = String(form.get('baselineVersionId') || ''); const candidateVersionId = String(form.get('candidateVersionId') || '');
    if (!baselineVersionId || !candidateVersionId || baselineVersionId === candidateVersionId) throw new Error('Choose two distinct eligible manuscript versions.');
    const body = {baselineVersionId, candidateVersionId, audienceProfileRevisionId:String(form.get('audienceProfileRevisionId') || ''), scope:blindScopeFromForm(form), actorId:'human:author'};
    const session = await api(`/v1/projects/${state.projectId}/blind-evaluations`, {method:'POST', body:JSON.stringify(body)});
    state.selectedBlindSessionId = session.sessionId; toast('Randomized A/B review created · version labels now hidden'); await loadBlindEvaluation();
  } catch (error) { toast(error.message); }
}

async function sha256Text(value) {
  const bytes = new TextEncoder().encode(value); const digest = await crypto.subtle.digest('SHA-256', bytes);
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}

async function submitBlindEvaluationResult(event) {
  event.preventDefault(); if (!state.projectId || !state.blindSession || !state.blindPacket) return toast('Choose a blind review session first');
  const form = new FormData(event.currentTarget); const slot = String(form.get('evidenceSlot')); const sample = state.blindPacket.samples.find(item => item.slot === slot); const quote = String(form.get('evidenceQuote') || ''); const startOffset = Number(form.get('evidenceStart')); const endOffset = startOffset + quote.length;
  if (!sample || !quote || sample.content.slice(startOffset, endOffset) !== quote) return toast('The evidence quote must exactly match the chosen sample at that start offset.');
  const dimensions = ['goalFit','clarity','engagement','continuity','voicePreservation'];
  const assessments = state.blindPacket.samples.map(item => ({slot:item.slot, sampleId:item.sampleId, scores:Object.fromEntries(dimensions.map(dimension => [dimension, Number(form.get(`${item.slot}-${dimension}`))])), notes:String(form.get(`${item.slot}-notes`) || '').trim()}));
  const participant = {actorId:String(form.get('actorId') || '').trim(), participantType:'human', audienceProfileRevisionId:state.blindPacket.readerProfile.revisionId, audienceMatchRationale:String(form.get('audienceMatchRationale') || '').trim(), executionProvenance:null};
  const body = {role:String(form.get('role')), participant, preferredSample:String(form.get('preferredSample')), confidence:Number(form.get('confidence')), assessments, rationale:String(form.get('rationale') || '').trim(), tradeoffs:blindLines(form.get('tradeoffs')), evidence:[{slot, quote, startOffset, endOffset, quoteDigest:await sha256Text(quote), sampleDigest:sample.contentDigest}]};
  const button = $('#blind-result-submit'); const label = button.textContent; button.disabled = true; button.textContent = 'Sealing role assessment…';
  try { await api(`/v1/projects/${state.projectId}/blind-evaluations/${encodeURIComponent(state.selectedBlindSessionId)}/results`, {method:'POST', body:JSON.stringify(body)}); toast(`${body.role} assessment sealed · mapping still hidden`); event.currentTarget.elements.rationale.value = ''; event.currentTarget.elements.evidenceQuote.value = ''; await loadBlindEvaluation(); }
  catch (error) { toast(error.message); }
  finally { button.textContent = label; renderBlindSession(); }
}

async function sealBlindEvaluation() {
  if (!state.projectId || !state.blindSession || state.blindSession.state !== 'ready-to-seal' || !$('#blind-seal-confirm').checked) return toast('Complete all four roles and confirm explicit unblinding first.');
  try { await api(`/v1/projects/${state.projectId}/blind-evaluations/${encodeURIComponent(state.selectedBlindSessionId)}/seal`, {method:'POST', body:JSON.stringify({actorId:'human:author'})}); toast('Evaluation sealed and unblinded · accepted head unchanged'); $('#blind-seal-confirm').checked = false; await loadBlindEvaluation(); }
  catch (error) { toast(error.message); }
}

async function replayBlindEvaluation() {
  if (!state.projectId || !state.selectedBlindSessionId) return;
  try { const replay = await api(`/v1/projects/${state.projectId}/blind-evaluations/${encodeURIComponent(state.selectedBlindSessionId)}/replay`, {method:'POST', body:'{}'}); const node = $('#blind-seal-result'); node.insertAdjacentHTML('beforeend', `<div class="blind-replay-result">${replay.healthy ? 'Replay verified' : 'Replay requires attention'} · ${formatNumber(replay.observations.length)} immutable checks · no manuscript or head mutation</div>`); toast(replay.healthy ? 'Blind evaluation replay verified' : 'Blind evaluation replay found an integrity problem'); }
  catch (error) { toast(error.message); }
}

const opportunityLabels = {observed:'Observed',eligible:'Eligible',queued:'Queued',active:'Active',trial:'Trial',validated:'Validated',blocked:'Blocked',deferred:'Deferred',rejected:'Rejected'};
const opportunityNextState = {observed:'eligible',eligible:'queued',queued:'active',active:'trial',trial:'validated',blocked:'eligible',deferred:'eligible'};
const opportunityNextLabel = {observed:'Mark eligible',eligible:'Queue next',queued:'Start work',active:'Open bounded trial',trial:'Validate outcome',blocked:'Reopen as eligible',deferred:'Return to eligible'};

function opportunityCardMarkup(item, selectedId) {
  const selected = item.ticketId === selectedId;
  const next = state.opportunities?.nextAction?.ticketId === item.ticketId;
  return `<button class="opportunity-card ${selected?'selected':''} ${next?'is-next':''}" type="button" data-opportunity-id="${esc(item.ticketId)}" aria-current="${selected?'true':'false'}"><span><b>${esc(item.title)}</b><em>${next?'NEXT ACTION':esc(opportunityLabels[item.status])}</em></span><small>${esc(item.scope)} · ${esc(item.unitId)}</small><span class="opportunity-card-facts"><i>AUTHOR ${formatNumber(item.authorPriority)}</i><i>${item.dependencyBlocked?'BLOCKED':esc(item.dependencyStatus)}</i><i>${formatNumber(item.eventCount)} EVENTS</i></span></button>`;
}

function opportunityLaneMarkup(stateId, items) {
  return `<section class="opportunity-lane" data-state="${esc(stateId)}"><header><span>${esc(opportunityLabels[stateId])}</span><b>${formatNumber(items.length)}</b></header><div>${items.map(item=>opportunityCardMarkup(item,state.selectedOpportunityId)).join('')||'<p>None</p>'}</div></section>`;
}

function opportunityDetailMarkup(item) {
  const nextAction = state.opportunities?.nextAction;
  const isNext = nextAction?.ticketId === item.ticketId;
  const nextState = opportunityNextState[item.status];
  const history = item.history.length ? item.history.map(event=>`<li><strong>${esc(opportunityLabels[event.toState])}</strong><span>${esc(event.reason)}</span><small>${esc(event.actorId)} · ${esc(event.createdAt)} · ${esc(String(event.recordDigest).slice(0,18))}…</small></li>`).join('') : '<li>No workflow decisions yet. The observed source record remains intact.</li>';
  const actions = [];
  if (nextState) actions.push(`<button class="primary compact" type="button" data-opportunity-transition="${esc(nextState)}" ${nextState==='active'&&!isNext?'disabled':''}>${esc(opportunityNextLabel[item.status])}</button>`);
  if (!['validated','rejected','blocked'].includes(item.status)) actions.push('<button class="secondary compact" type="button" data-opportunity-transition="blocked">Block with evidence</button>');
  if (!['validated','rejected','deferred'].includes(item.status)) actions.push('<button class="ghost compact" type="button" data-opportunity-transition="deferred">Defer visibly</button>');
  if (!['validated','rejected'].includes(item.status)) actions.push('<button class="ghost compact" type="button" data-opportunity-transition="rejected">Reject and preserve</button>');
  return `<span class="truth-label">${isNext?'DETERMINISTIC NEXT ACTION':esc(opportunityLabels[item.status])} · APPEND-ONLY</span><h2 data-inspector-title tabindex="-1">${esc(item.title)}</h2><div class="selection-meaning"><span>Practical meaning</span><p>${esc(isNext?nextAction.reason:`This item remains ${opportunityLabels[item.status].toLowerCase()}. Its history and evidence stay visible even if it is blocked, deferred, or rejected.`)}</p></div><dl class="selection-facts"><div><dt>Narrative unit</dt><dd>${esc(item.scope)} · ${esc(item.unitId)}</dd></div><div><dt>Dependency gate</dt><dd>${item.dependencyBlocked?'Blocked':esc(item.dependencyStatus)}</dd></div><div><dt>Author priority</dt><dd>${formatNumber(item.authorPriority)} · system ${formatNumber(item.systemPriority)}</dd></div><div><dt>Risk / expected gain</dt><dd>${item.regressionRisk??'unknown'} / ${item.expectedGain??'unknown'}</dd></div></dl><section class="selection-next"><h3>One safe next action</h3><label class="opportunity-reason"><span>Decision reason</span><input data-opportunity-reason value="" placeholder="What evidence justifies this workflow decision?"></label><label class="opportunity-priority"><span>Author priority</span><input data-opportunity-priority type="number" min="0" max="100" step="1" value="${esc(item.authorPriority)}"></label><div class="button-row">${actions.join('')}<button class="secondary compact" type="button" data-opportunity-prioritize>Save priority</button></div></section><section class="selection-evidence"><h3>Recorded evidence</h3><pre>${esc(JSON.stringify(item.evidence,null,2))}</pre></section><section class="opportunity-history"><h3>Persistent workflow history</h3><ol>${history}</ol></section><details class="selection-receipt"><summary>Technical receipt</summary><dl><div><dt>Ticket</dt><dd>${esc(item.ticketId)}</dd></div><div><dt>Unit key</dt><dd>${esc(item.unitKey)}</dd></div><div><dt>Tail event</dt><dd>${esc(item.tailEventDigest||'no transition yet')}</dd></div><div><dt>Projection</dt><dd>${esc(item.projectionDigest)}</dd></div><div><dt>Replay</dt><dd>${item.replay.healthy?'HEALTHY':`FAILED · ${esc(item.replay.failures.join(', '))}`}</dd></div></dl></details>`;
}

function bindOpportunityDetail(root) {
  if (!root) return;
  root.querySelectorAll('[data-opportunity-transition]').forEach(button=>button.addEventListener('click',()=>transitionOpportunity(button.dataset.opportunityTransition,root)));
  root.querySelector('[data-opportunity-prioritize]')?.addEventListener('click',()=>transitionOpportunity(state.opportunities.items.find(item=>item.ticketId===state.selectedOpportunityId)?.status,root,true));
}

function selectOpportunity(ticketId,{openSheet=false,trigger=null}={}) {
  const item=state.opportunities?.items.find(value=>value.ticketId===ticketId); if(!item)return;
  state.selectedOpportunityId=ticketId;
  $$('.opportunity-card').forEach(card=>{const selected=card.dataset.opportunityId===ticketId;card.classList.toggle('selected',selected);card.setAttribute('aria-current',String(selected));});
  const html=opportunityDetailMarkup(item);setInspectorHtml(['#opportunity-detail','#opportunity-inspector-dialog-content'],html);
  bindOpportunityDetail($('#opportunity-detail'));bindOpportunityDetail($('#opportunity-inspector-dialog-content'));
  if(openSheet)openSelectionSheet('#opportunity-inspector-dialog',trigger);
}

function renderOpportunityBoard() {
  const data=state.opportunities; if(!data)return;
  const primary=['observed','eligible','queued','active','trial','validated'];const attention=['blocked','deferred','rejected'];
  $('#opportunity-count').textContent=`${formatNumber(data.items.length)} opportunities · ${formatNumber(data.recovery.eventCount)} append-only decisions · WIP ${formatNumber(data.wip.activeUnitCount)}`;
  const next=data.nextAction;$('#opportunity-next').innerHTML=next?`<span>NEXT</span><strong>${esc(data.items.find(item=>item.ticketId===next.ticketId)?.title||next.ticketId)}</strong><p>${esc(next.reason)}</p><button class="primary compact" type="button" data-open-next>Inspect next action</button>`:'<span>CLEAR</span><strong>No eligible or observed opportunity is waiting</strong><p>Validated and preserved histories remain below.</p>';
  $('#change-board').innerHTML=`<div class="opportunity-flow">${primary.map(key=>opportunityLaneMarkup(key,data.items.filter(item=>item.status===key))).join('')}</div><details class="opportunity-attention" ${attention.some(key=>data.lanes[key].length)?'open':''}><summary>Blocked, deferred, and rejected · ${formatNumber(attention.reduce((total,key)=>total+data.lanes[key].length,0))}</summary><div>${attention.map(key=>opportunityLaneMarkup(key,data.items.filter(item=>item.status===key))).join('')}</div></details>`;
  $$('.opportunity-card').forEach(card=>{card.addEventListener('click',()=>selectOpportunity(card.dataset.opportunityId,{openSheet:true,trigger:card}));});
  $('[data-open-next]')?.addEventListener('click',()=>{const card=$(`.opportunity-card[data-opportunity-id="${CSS.escape(next.ticketId)}"]`);selectOpportunity(next.ticketId,{openSheet:true,trigger:card});});
  if(!data.items.some(item=>item.ticketId===state.selectedOpportunityId))state.selectedOpportunityId=next?.ticketId||data.items[0]?.ticketId||null;
  if(state.selectedOpportunityId)selectOpportunity(state.selectedOpportunityId);else setInspectorHtml(['#opportunity-detail','#opportunity-inspector-dialog-content'],'<div class="empty-state">No opportunity records yet. Run a bounded Card evaluation to observe one.</div>');
}

async function transitionOpportunity(toState,root,priorityOnly=false) {
  const item=state.opportunities?.items.find(value=>value.ticketId===state.selectedOpportunityId);if(!item)return;
  const reason=String(root.querySelector('[data-opportunity-reason]')?.value||'').trim();if(!reason)return toast('Record the evidence or reason for this append-only decision.',{assertive:true});
  const authorPriority=Number(root.querySelector('[data-opportunity-priority]')?.value);
  try{await api(`/v1/projects/${state.projectId}/opportunities/${encodeURIComponent(item.ticketId)}/transitions`,{method:'POST',body:JSON.stringify({toState:priorityOnly?item.status:toState,reason,authorPriority,expectedTailEventDigest:item.tailEventDigest})});toast(priorityOnly?'Author priority appended':'Workflow decision appended');await loadChanges();}
  catch(error){toast(error.message,{assertive:true});await loadChanges();}
}

async function recoverOpportunities(){if(!state.projectId)return;try{const result=await api(`/v1/projects/${state.projectId}/opportunities/recover`,{cache:'no-store'});toast(result.healthy?`Workflow lineage verified · ${formatNumber(result.eventCount)} events`:'Workflow lineage requires attention',{assertive:!result.healthy});await loadChanges();}catch(error){toast(error.message,{assertive:true});}}

async function loadChanges(){if(!state.projectId)return;const panel=$('.opportunity-panel');panel?.setAttribute('aria-busy','true');try{state.opportunities=await api(`/v1/projects/${state.projectId}/opportunities`,{cache:'no-store'});renderOpportunityBoard();}catch(error){state.opportunities=null;$('#change-board').innerHTML=`<div class="empty-state">${esc(error.message)}</div>`;toast(error.message);}finally{panel?.setAttribute('aria-busy','false');}}

async function loadRevisionPass(){
  if(!state.projectId)return;
  try {
    state.revisionPass = await api(`/v1/projects/${state.projectId}/revision-passes`);
    state.revisionPassHistory = state.revisionPass.configured ? await api(`/v1/projects/${state.projectId}/revision-passes/history?decisions=1`) : null;
    renderRevisionPass();
    const passId = $('#revision-pass-target-pass')?.value || state.revisionPass.projection?.currentPassId || 'macro-architecture';
    await loadRevisionPassTargets(passId);
  } catch(error) {
    state.revisionPass = null; state.revisionPassHistory = null; state.revisionPassTargets = null;
    $('#revision-pass-status').textContent = error.message;
    $('#revision-pass-workbench').hidden = true;
  }
}

function revisionPassDefinition(passId){ return (state.revisionPass?.passOrder || []).find(item => item.passId === passId); }

function renderRevisionPass(){
  const data=state.revisionPass; if(!data)return;
  const projection=data.projection; const currentOrdinal=Number(projection?.currentPassOrdinal || 1);
  $('#revision-pass-steps').innerHTML=(data.passOrder||[]).map(item=>`<article class="revision-pass-step ${projection&&item.ordinal===currentOrdinal?'active':''} ${projection&&item.ordinal<currentOrdinal?'completed':''}"><span>${String(item.ordinal).padStart(2,'0')}</span><b>${esc(item.passId.replaceAll('-',' '))}</b><small>${esc(item.scale)} · ${esc(item.purpose)}</small></article>`).join('');
  $('#revision-pass-start').hidden=Boolean(projection);
  $('#revision-pass-recover').disabled=!projection;
  $('#revision-pass-workbench').hidden=!projection;
  if(!projection){$('#revision-pass-status').textContent='Start at whole-story architecture after importing writing. The accepted manuscript stays immutable.';return;}
  const current=revisionPassDefinition(projection.currentPassId);
  $('#revision-pass-status').textContent=data.needsRebase?`Accepted manuscript head changed. Rebase this pass before adding decisions.`:`Current pass ${currentOrdinal} of ${data.passOrder.length}: ${current?.purpose||projection.currentPassId} · ${formatNumber(projection.decisionCount)} append-only decision${projection.decisionCount===1?'':'s'}.`;
  const passSelect=$('#revision-pass-target-pass'); const prior=passSelect.value;
  passSelect.innerHTML=(data.passOrder||[]).map(item=>`<option value="${esc(item.passId)}">${item.ordinal}. ${esc(item.passId.replaceAll('-',' '))}${item.ordinal===currentOrdinal?' · current':item.ordinal>currentOrdinal?' · defer unless experiment':' · revisit/blocked'}</option>`).join('');
  passSelect.value=(data.passOrder||[]).some(item=>item.passId===prior)?prior:projection.currentPassId;
  $('#revision-pass-previous').disabled=currentOrdinal<=1||data.needsRebase;
  $('#revision-pass-next').disabled=currentOrdinal>=data.passOrder.length||data.needsRebase;
  $('#revision-pass-rebase').hidden=!data.needsRebase;
  $('#revision-pass-evaluate').disabled=data.needsRebase;
  renderRevisionPassHistory();
}

async function loadRevisionPassTargets(passId){
  if(!state.projectId||!passId)return;
  try {
    state.revisionPassTargets=await api(`/v1/projects/${state.projectId}/revision-passes/targets?passId=${encodeURIComponent(passId)}`);
    const select=$('#revision-pass-target'); const prior=select.value; const items=state.revisionPassTargets.items||[];
    select.innerHTML=items.length?items.map(item=>`<option value="${esc(item.targetId)}">${esc(item.label)} · ${esc(String(item.targetDigest).slice(0,10))}</option>`).join(''):'<option value="">No stable target exists at this scale</option>';
    if(items.some(item=>item.targetId===prior))select.value=prior;
    const definition=state.revisionPassTargets.pass||{};
    $('#revision-pass-operation').innerHTML=(definition.allowedOperations||[]).map(operation=>`<option value="${esc(operation)}">${esc(operation.replaceAll('-',' '))}</option>`).join('');
    $('#revision-pass-evaluate').disabled=Boolean(state.revisionPass?.needsRebase)||!items.length;
  }catch(error){state.revisionPassTargets=null;$('#revision-pass-target').innerHTML=`<option value="">${esc(error.message)}</option>`;toast(error.message);}
}

function revisionPassEvaluations(){ return (state.revisionPassHistory?.tracks||[]).flatMap(track=>track.evaluations||[]); }
function renderRevisionPassHistory(){
  const evaluations=revisionPassEvaluations(); const decisions=evaluations.flatMap(item=>item.decisions||[]).slice(-24).reverse();
  $('#revision-pass-decisions').innerHTML=decisions.length?decisions.map(item=>`<article class="revision-pass-decision status-${esc(item.status)}"><div><span>${esc(item.status.replaceAll('-',' '))}</span><b>${esc(item.summary)}</b></div><small>${esc(item.currentPassId)} · ${esc(item.operation)}${item.scheduledPassId?` · scheduled ${esc(item.scheduledPassId)}`:''}</small><p>${(item.reasonCodes||[]).map(esc).join(' · ')}</p></article>`).join(''):'<div class="empty-state">No pass decisions yet. Evaluate a bounded proposal to append the first one.</div>';
}

async function startRevisionPass(){
  if(!state.projectId)return toast('Import writing into a project first'); const button=$('#revision-pass-start'); const label=button.textContent; button.disabled=true;button.textContent='Starting…';
  try{await api(`/v1/projects/${state.projectId}/revision-passes/start`,{method:'POST',body:'{}'});toast('Macro-to-micro revision track started · manuscript unchanged');await loadRevisionPass();await loadEvents();}catch(error){toast(error.message);}finally{button.disabled=false;button.textContent=label;}
}

async function evaluateRevisionPass(event){
  event.preventDefault(); const data=state.revisionPass; const targets=state.revisionPassTargets?.items||[]; const projection=data?.projection; if(!projection)return toast('Start a revision track first');
  const formNode=event.currentTarget; const form=new FormData(formNode); const target=targets.find(item=>item.targetId===form.get('target')); if(!target)return toast('Choose a stable bounded target');
  const summary=String(form.get('summary')||'').trim(); if(!summary)return toast('Describe the bounded proposal');
  const operation=form.get('operation'); const now=Date.now(); let exception=null;
  if(form.get('experiment')){
    const hypothesis=String(form.get('hypothesis')||'').trim(); const stopRule=String(form.get('stopRule')||'').trim();
    if(!hypothesis||!stopRule)return toast('A bounded experiment needs both a hypothesis and stop rule');
    exception={schemaVersion:'hapa.revision-pass-exception.v1',exceptionId:`experiment-exception-${now}`,experimentId:`experiment-${now}`,hypothesis,boundedTarget:{targetType:target.targetType,targetId:target.targetId,targetDigest:target.targetDigest},operation,expiresAt:new Date(now+60*60*1000).toISOString(),stopRule,authorizedBy:{actorId:'human:operator',actorType:'human'},authorizedAt:new Date(now-1000).toISOString()};
  }
  const invariants=String(form.get('protectedInvariants')||'').split(/\n/).map(item=>item.trim()).filter(Boolean); if(!invariants.length)invariants.push('Accepted manuscript prose and head remain unchanged');
  const payload={evaluationId:`ui-evaluation-${now}`,transactionId:`ui-transaction-${now}`,expectedTransitionId:projection.currentTransition.transitionId,expectedDecisionDigest:projection.decisionTailDigest,boundedAction:summary,allowedOperations:[operation],protectedInvariants:invariants,rollbackReference:projection.policy.baseVersionId,owner:'human:operator',suggestions:[{actionId:`ui-action-${now}`,target:{targetType:target.targetType,targetId:target.targetId,targetDigest:target.targetDigest},operation,summary,exception}]};
  const button=$('#revision-pass-evaluate'); const label=button.textContent; button.disabled=true;button.textContent='Evaluating gate…';
  try{const result=await api(`/v1/projects/${state.projectId}/revision-passes/evaluations`,{method:'POST',body:JSON.stringify(payload)});const statuses=(result.decisions||[]).map(item=>item.status.replaceAll('-',' ')).join(', ');toast(`Pass decision appended: ${statuses} · manuscript unchanged`);formNode.elements.summary.value='';await loadRevisionPass();await loadEvents();}catch(error){toast(error.message);}finally{button.textContent=label;button.disabled=Boolean(state.revisionPass?.needsRebase);}
}

async function moveRevisionPass(direction,rebase=false){
  const projection=state.revisionPass?.projection;if(!projection)return;const passOrder=state.revisionPass.passOrder||[];const currentIndex=passOrder.findIndex(item=>item.passId===projection.currentPassId);const target=passOrder[rebase?currentIndex:currentIndex+direction];if(!target)return;
  const reason=String($('#revision-pass-move-reason').value||'').trim()||(rebase?'Rebind the current pass to the newly accepted manuscript head.':'');if(!reason)return toast('Record why this revision scale is moving or being revisited');
  try{await api(`/v1/projects/${state.projectId}/revision-passes/transition`,{method:'POST',body:JSON.stringify({toPassId:target.passId,expectedTransitionId:projection.currentTransition.transitionId,reason,rebase})});$('#revision-pass-move-reason').value='';toast(`${target.passId.replaceAll('-',' ')} is now current · pass movement appended`);await loadRevisionPass();await loadEvents();}catch(error){toast(error.message);}
}

async function recoverRevisionPass(){
  if(!state.projectId||!state.revisionPass?.configured)return;const button=$('#revision-pass-recover');const label=button.textContent;button.disabled=true;button.textContent='Verifying…';
  try{const result=await api(`/v1/projects/${state.projectId}/revision-passes/recover`,{method:'POST',body:'{}'});toast(result.valid?`Revision-pass lineage verified · ${formatNumber(result.replayedEvaluationCount)} evaluations replayed`:'Revision-pass lineage requires attention');}catch(error){toast(error.message);}finally{button.textContent=label;button.disabled=false;}
}
async function loadEvents(){ try { const data=await api('/v1/events?limit=250'); $('#event-timeline').innerHTML=data.items.slice().reverse().map(event=>`<article class="event"><time>${esc(event.created_at)} · #${event.sequence}</time><h3>${esc(event.event_type)}</h3><p>${esc(event.aggregate_type)} · ${esc(event.aggregate_id)} · ${esc(event.actor_id)}</p></article>`).join('')||'<div class="empty-state">Experience begins when Cards are imported or writing enters the Studio.</div>'; } catch(error){toast(error.message);} }
document.addEventListener('DOMContentLoaded', boot);
