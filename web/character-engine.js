const characterEngineState = {
  items: [],
  selectedId: null,
  detail: null,
  dirty: false,
  requestSequence: 0,
};

const characterListFields = [
  ['goals', 'Goals'],
  ['needs', 'Needs'],
  ['fears', 'Fears'],
  ['identityCommitments', 'Identity commitments'],
  ['copingStrategies', 'Coping strategies'],
];
const characterArcFields = [
  ['openingState', 'Opening state'],
  ['pressure', 'Pressure'],
  ['turningPoint', 'Turning point'],
  ['change', 'Change'],
  ['residue', 'Residue'],
];

function setCharacterEngineMode(enabled) {
  const engine = $('#character-engine');
  if (!engine) return;
  engine.hidden = !enabled;
  ['#memory-inspector', '#causality-panel', '.story-selection-workspace'].forEach(selector => {
    const node = $(selector); if (node) node.hidden = enabled;
  });
  if (enabled) $('#character-engine-title')?.focus({preventScroll: true});
}

function characterLines(value) {
  return String(value || '').split(/\n/).map(item => item.trim()).filter(Boolean);
}

function characterFieldValue(value) {
  return Array.isArray(value) ? value.join('\n') : '';
}

function characterStatus(copy, tone = 'amber') {
  const node = $('#character-engine-status'); if (!node) return;
  node.className = `status-dot ${tone}`;
  node.textContent = copy;
}

function renderCharacterResidents() {
  const query = String($('#character-engine-search')?.value || '').trim().toLowerCase();
  const shown = characterEngineState.items.filter(item => `${item.name} ${item.role}`.toLowerCase().includes(query));
  $('#character-engine-count').textContent = `${formatNumber(shown.length)} shown · ${formatNumber(characterEngineState.items.length)} total`;
  $('#character-resident-list').innerHTML = shown.length ? shown.map(item => `
    <button class="character-resident" type="button" data-character-id="${esc(item.characterId)}" aria-current="${item.characterId === characterEngineState.selectedId ? 'true' : 'false'}">
      <span><strong>${esc(item.name)}</strong><em>rev ${formatNumber(item.revisionNumber)}</em></span>
      <small>${esc(item.role)} · ${esc(String(item.truthStatus).replaceAll('-', ' '))}</small>
      <small>${formatNumber(item.profileCompletion)} of 10 profile signals · ${item.confidence == null ? 'confidence not recorded' : `model confidence ${Number(item.confidence).toFixed(2)}`}</small>
    </button>`).join('') : `<div class="empty-state">${characterEngineState.items.length ? 'No characters match this search.' : 'Distill the manuscript to create Character Story Objects.'}</div>`;
  $$('.character-resident[data-character-id]').forEach(button => button.addEventListener('click', () => selectCharacter(button.dataset.characterId)));
}

function characterRelationshipHtml(item) {
  const counterpart = item.counterpart && typeof item.counterpart === 'object' ? item.counterpart : null;
  const label = counterpart?.label || counterpart?.name || counterpart?.objectId || 'Embedded counterpart not resolved';
  const link = counterpart?.objectId ? `<button class="character-crosslink" type="button" data-character-crosslink="${esc(counterpart.objectId)}" data-object-type="${esc(counterpart.objectType || 'character')}">${esc(label)}</button>` : `<strong>${esc(label)}</strong>`;
  return `<li class="character-record">${link}<p>${esc(item.direction)} · ${esc(item.relationship)}</p><small>${esc(item.authority)} · ${esc(item.status)}${item.actorId ? ` · ${esc(item.actorId)}` : ''}</small></li>`;
}

function characterKnowledgeHtml(item) {
  const claim = item.claim || {}; const access = item.access || {}; const perspective = access.perspective || {}; const point = access.effectiveAt || {};
  return `<li class="character-record"><strong>${esc(access.stateKind || 'state')} · ${esc(access.epistemicStatus || 'status unknown')}</strong><p>${esc(claim.proposition || 'The linked claim body is unavailable.')}</p><small>${esc(perspective.perspectiveId || 'perspective unavailable')} · ${esc(point.eventId || point.hierarchyUnitId || 'time point unavailable')} · claim ${esc(claim.truthStatus || 'truth unclassified')}</small><small>model ${esc(item.modelId || 'unknown')} · revision ${esc(item.modelRevisionId || 'unknown')} · ${esc(String(item.modelRecordDigest || '').slice(0, 16))}</small></li>`;
}

function characterSourceHtml(item) {
  return `<li class="character-record character-evidence-ref"><code>${esc(item.chunkId || item.hierarchyUnitId || item.manuscriptVersionId || 'source ref')}</code><div><p>${esc(item.quote || 'Exact quote was not stored on this reference.')}</p><small>${esc(item.contentDigest || 'content digest not recorded')}</small></div></li>`;
}

function characterHistoryHtml(item) {
  return `<li class="character-record"><strong>Revision ${formatNumber(item.revisionNumber)} · ${esc(item.truthStatus)}</strong><p>${esc(item.derivedBy)} · ${esc(item.actorId)}</p><small>${esc(item.createdAt)} · ${esc(item.revisionId)}${item.parentRevisionId ? ` · parent ${esc(item.parentRevisionId)}` : ''}</small><details><summary>Profile payload</summary><pre class="character-history-payload">${esc(JSON.stringify(item.payload, null, 2))}</pre></details></li>`;
}

function renderCharacterDossier() {
  const detail = characterEngineState.detail; const root = $('#character-dossier');
  if (!detail) { root.innerHTML = '<div class="empty-state">Select a character to edit profile fields and inspect linked evidence.</div>'; return; }
  const character = detail.character; const profile = detail.profile || {}; const coreference = detail.coreference || {}; const knowledge = detail.knowledge || {};
  const aliases = coreference.aliases || []; const relationships = detail.relationships || []; const sources = detail.sourceEvidence?.refs || []; const history = detail.revisionHistory || [];
  root.innerHTML = `
    <header><div><p class="kicker">CHARACTER STORY OBJECT</p><h2 data-character-title tabindex="-1">${esc(character.name)}</h2><p class="character-dossier-subtitle">${esc(character.role)} · revision ${formatNumber(character.revisionNumber)} · ${esc(character.currentRevisionId)}</p></div><span class="character-authority-chip">${esc(character.truthStatus)}</span></header>
    <form class="character-profile-form" id="character-profile-form">
      <div><p class="character-profile-help"><strong>One line per item.</strong> Empty lines are removed. These are human profile assertions, not extracted facts or accepted canon.</p></div>
      <div class="character-profile-grid">${characterListFields.map(([field, label]) => `<label><span>${esc(label)}</span><textarea name="${esc(field)}" maxlength="32039" placeholder="Unknown · add only what you intend to assert">${esc(characterFieldValue(profile[field]))}</textarea></label>`).join('')}</div>
      <fieldset class="character-arc-fieldset"><legend>Arc · one bounded trajectory</legend><div class="character-arc-grid">${characterArcFields.map(([field, label]) => `<label><span>${esc(label)}</span><textarea name="arc.${esc(field)}" maxlength="4000" placeholder="Unknown">${esc(profile.arc?.[field] || '')}</textarea></label>`).join('')}</div></fieldset>
      <div class="character-profile-savebar"><p id="character-profile-save-status" role="status" aria-live="polite">No unsaved profile changes. Linked records remain read-only.</p><button class="primary" id="character-profile-save" type="submit" disabled>Append profile revision</button></div>
    </form>
    <div class="character-linked">
      <section><h3>Relationships · cross-linked, read-only</h3>${relationships.length ? `<ul class="character-record-list">${relationships.map(characterRelationshipHtml).join('')}</ul>` : '<div class="character-unavailable">No active Story Edge or embedded profile relationship is recorded for this character.</div>'}</section>
      <section><h3>Knowledge and belief · exact model revision</h3>${knowledge.entries?.length ? `<button class="character-crosslink" type="button" data-open-character-knowledge>Open the project Memory Inspector</button><ul class="character-record-list">${knowledge.entries.map(characterKnowledgeHtml).join('')}</ul>` : `<div class="character-unavailable">${esc(knowledge.state || 'No character-bound epistemic state is recorded.')}. This does not mean the character knows nothing.</div>`}</section>
      <section><h3>Identity and aliases · read-only coreference</h3>${aliases.length ? `<ul class="character-record-list">${aliases.map(item => `<li class="character-record"><strong>${esc(item.surfaceForm || item.aliasId)}</strong><small>${esc(item.aliasId)} · Character ${esc(item.characterObjectId || 'not bound')}</small></li>`).join('')}</ul>${coreference.clusters?.length ? `<p class="character-profile-help">Resolved cluster: ${esc(coreference.clusters.map(item => item.aliasIds.join(', ')).join(' · '))}</p>` : ''}` : `<div class="character-unavailable">${esc(coreference.state || 'No coreference projection is recorded.')}. Absence is displayed, never inferred as identity certainty.</div>`}</section>
      <details open><summary>Source evidence · ${formatNumber(sources.length)} references</summary>${sources.length ? `<ul class="character-record-list">${sources.map(characterSourceHtml).join('')}</ul>` : '<div class="character-unavailable">No source reference was stored on the current Character revision.</div>'}</details>
      <details open><summary>Revision history · ${formatNumber(history.length)} immutable revisions</summary>${history.length ? `<ol class="character-record-list">${history.map(characterHistoryHtml).join('')}</ol>` : '<div class="character-unavailable">No revision history is available.</div>'}</details>
    </div>`;
  bindCharacterDossier();
}

function bindCharacterDossier() {
  const form = $('#character-profile-form');
  form?.addEventListener('input', () => {
    characterEngineState.dirty = true; form.classList.add('is-dirty');
    $('#character-profile-save').disabled = false;
    $('#character-profile-save-status').textContent = 'Unsaved profile changes · source and linked stores are untouched.';
  });
  form?.addEventListener('submit', saveCharacterProfile);
  $$('[data-character-crosslink]').forEach(button => button.addEventListener('click', () => openCharacterCrosslink(button.dataset.characterCrosslink, button.dataset.objectType)));
  $('[data-open-character-knowledge]')?.addEventListener('click', openCharacterKnowledgeInspector);
}

async function openCharacterKnowledgeInspector() {
  const scenes = $('#story-tabs [data-type="scene"]'); if (!scenes) return;
  scenes.click();
  await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
  const target = $('#memory-character-knowledge-title'); target?.scrollIntoView({block: 'start'}); target?.focus({preventScroll: true});
}

async function openCharacterCrosslink(objectId, objectType) {
  if (objectType === 'character' && characterEngineState.items.some(item => item.characterId === objectId)) { await selectCharacter(objectId); return; }
  const tab = $(`#story-tabs [data-type="${CSS.escape(objectType)}"]`);
  if (!tab) { toast('The counterpart is linked, but this Story World projection has no matching tab.'); return; }
  tab.click();
  await new Promise(resolve => requestAnimationFrame(resolve));
  if (state.storyObjects.some(item => item.id === objectId)) selectStoryObject(objectId, {openSheet: true});
}

async function selectCharacter(characterId, {focus = true} = {}) {
  if (characterEngineState.dirty && characterId !== characterEngineState.selectedId && !window.confirm('Discard the unsaved character profile changes?')) return;
  characterEngineState.selectedId = characterId; characterEngineState.dirty = false; characterEngineState.detail = null;
  renderCharacterResidents();
  const sequence = ++characterEngineState.requestSequence;
  $('#character-dossier').innerHTML = '<div class="character-loading"><p class="kicker">LOADING EXACT CHARACTER RECORD</p><div class="selection-skeleton"><i></i><i></i><i></i></div></div>';
  characterStatus('Loading profile, source, relationships, identity, and knowledge…');
  try {
    const detail = await api(`/v1/projects/${state.projectId}/characters/${encodeURIComponent(characterId)}`);
    if (sequence !== characterEngineState.requestSequence || characterId !== characterEngineState.selectedId) return;
    characterEngineState.detail = detail; renderCharacterDossier(); renderCharacterResidents();
    characterStatus(`Revision ${detail.character.revisionNumber} loaded · linked stores are read-only`, 'green');
    if (focus) $('#character-dossier [data-character-title]')?.focus({preventScroll: true});
  } catch (error) {
    if (sequence !== characterEngineState.requestSequence) return;
    $('#character-dossier').innerHTML = `<div class="character-engine-error"><h3>Character detail unavailable</h3><p>${esc(error.message)}</p><button class="secondary compact" id="character-detail-retry" type="button">Retry exact record</button></div>`;
    $('#character-detail-retry')?.addEventListener('click', () => selectCharacter(characterId));
    characterStatus('Character detail needs attention', 'red');
  }
}

async function saveCharacterProfile(event) {
  event.preventDefault(); const detail = characterEngineState.detail; if (!detail) return;
  const form = event.currentTarget; const data = new FormData(form);
  const profile = Object.fromEntries(characterListFields.map(([field]) => [field, characterLines(data.get(field))]));
  profile.arc = Object.fromEntries(characterArcFields.map(([field]) => [field, String(data.get(`arc.${field}`) || '').trim()]));
  const button = $('#character-profile-save'); button.disabled = true; button.textContent = 'Appending…';
  $('#character-profile-save-status').textContent = 'Appending one optimistic, human-attributed revision…';
  try {
    const result = await api(`/v1/projects/${state.projectId}/characters/${encodeURIComponent(detail.character.characterId)}/profile-revisions`, {method: 'POST', body: JSON.stringify({expectedRevisionId: detail.character.currentRevisionId, profile})});
    characterEngineState.detail = result; characterEngineState.dirty = false; renderCharacterDossier();
    const listItem = characterEngineState.items.find(item => item.characterId === result.character.characterId); if (listItem) Object.assign(listItem, result.character);
    renderCharacterResidents();
    characterStatus(result.changed ? `Revision ${result.character.revisionNumber} appended · source unchanged` : 'Profile already matched the stored revision · no duplicate appended', 'green');
    $('#character-engine-status')?.focus?.({preventScroll: true});
    await loadEvents();
  } catch (error) {
    button.disabled = false; button.textContent = 'Append profile revision';
    $('#character-profile-save-status').textContent = error.message.includes('reload') ? 'This profile is stale. Refresh the exact record before trying again.' : error.message;
    characterStatus('Profile revision was not appended', 'red'); toast(error.message);
  }
}

async function loadCharacterWorkspace({preserveSelection = true} = {}) {
  if (!state.projectId || state.storyType !== 'character') return;
  setCharacterEngineMode(true); const root = $('#character-engine'); root.setAttribute('aria-busy', 'true');
  characterStatus('Loading Character Story Objects…');
  try {
    const result = await api(`/v1/projects/${state.projectId}/characters`);
    characterEngineState.items = result.items || [];
    const prior = preserveSelection && characterEngineState.items.some(item => item.characterId === characterEngineState.selectedId) ? characterEngineState.selectedId : characterEngineState.items[0]?.characterId || null;
    characterEngineState.selectedId = prior; characterEngineState.dirty = false; renderCharacterResidents();
    if (prior) await selectCharacter(prior, {focus: false});
    else { characterEngineState.detail = null; renderCharacterDossier(); characterStatus('No Character Story Objects · run deterministic extraction first'); }
  } catch (error) {
    characterEngineState.items = []; characterEngineState.detail = null; renderCharacterResidents();
    $('#character-dossier').innerHTML = `<div class="character-engine-error"><h3>Character workspace unavailable</h3><p>${esc(error.message)}</p><button class="secondary compact" id="character-workspace-retry" type="button">Retry workspace</button></div>`;
    $('#character-workspace-retry')?.addEventListener('click', () => loadCharacterWorkspace()); characterStatus('Workspace needs attention', 'red');
  } finally { root.removeAttribute('aria-busy'); }
}

function bindCharacterEngine() {
  $('#character-engine-refresh')?.addEventListener('click', () => loadCharacterWorkspace());
  $('#character-engine-search')?.addEventListener('input', renderCharacterResidents);
  setCharacterEngineMode(state.storyType === 'character');
}

window.setCharacterEngineMode = setCharacterEngineMode;
window.loadCharacterWorkspace = loadCharacterWorkspace;
document.addEventListener('DOMContentLoaded', bindCharacterEngine);
