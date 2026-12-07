const toolAuthorityState = {
  policy: null,
  records: [],
  selectedRecordId: null,
  projectId: null,
};

function toolAuthorityPanel() {
  return document.querySelector('[data-tool-authority-panel]');
}

function toolAuthorityFilters() {
  const panel = toolAuthorityPanel();
  if (!panel) return '';
  const values = {
    role: panel.querySelector('#tool-authority-role-filter')?.value.trim(),
    action: panel.querySelector('#tool-authority-action-filter')?.value,
    decision: panel.querySelector('#tool-authority-decision-filter')?.value,
  };
  const query = new URLSearchParams();
  Object.entries(values).forEach(([key, value]) => { if (value) query.set(key, value); });
  query.set('limit', '100');
  return `?${query.toString()}`;
}

function renderToolAuthorityPolicy() {
  const node = document.querySelector('#tool-authority-policy-summary');
  if (!node) return;
  const policy = toolAuthorityState.policy;
  if (!policy) {
    node.innerHTML = '<div class="empty-state">Loading the closed authority policy…</div>';
    return;
  }
  node.innerHTML = `
    <div><span>Default</span><strong>${esc(policy.defaultDecision).toUpperCase()}</strong></div>
    <div><span>Actions</span><strong>${esc(String(policy.closedActions?.length || 0))} closed classes</strong></div>
    <div><span>External writes</span><strong>Exact one-time human authorization</strong></div>
    <div><span>Audit body</span><strong>${policy.authorityBoundary?.auditStoresRequestBodies ? 'Stored' : 'Never stored'}</strong></div>
    <p><code>${esc(policy.policyVersion)}</code> · <code>${esc(policy.policyDigest)}</code></p>`;
}

function toolAuthorityRecordTitle(record) {
  const target = record.exactTarget || {};
  return `${record.action || 'unknown'} · ${target.resourceType || 'target'} · ${target.resourceId || ''}`;
}

function renderToolAuthorityRecords() {
  const list = document.querySelector('#tool-authority-record-list');
  if (!list) return;
  if (!toolAuthorityState.projectId) {
    list.innerHTML = '<div class="empty-state">Choose a Studio to inspect its authority decisions.</div>';
    renderToolAuthorityDetail();
    return;
  }
  const records = toolAuthorityState.records || [];
  list.innerHTML = records.length ? records.map(record => `
    <button type="button" class="tool-authority-row${record.recordId === toolAuthorityState.selectedRecordId ? ' is-selected' : ''}" data-tool-authority-record="${esc(record.recordId)}" ${record.recordId === toolAuthorityState.selectedRecordId ? 'aria-current="true"' : ''}>
      <span class="tool-authority-decision is-${esc(record.decision)}">${esc(record.decision)}</span>
      <strong>${esc(toolAuthorityRecordTitle(record))}</strong>
      <small>${esc(record.role)} · ${esc(record.scope)}<br>${esc(String(record.createdAt || '').replace('T', ' ').slice(0, 19))}</small>
    </button>`).join('') : '<div class="empty-state">No authority decisions match these filters.</div>';
  list.querySelectorAll('[data-tool-authority-record]').forEach(button => {
    button.addEventListener('click', () => {
      toolAuthorityState.selectedRecordId = button.dataset.toolAuthorityRecord;
      renderToolAuthorityRecords();
      focusSoon(document.querySelector('#tool-authority-detail'));
    });
  });
  renderToolAuthorityDetail();
}

function renderToolAuthorityDetail(replay = null) {
  const node = document.querySelector('#tool-authority-detail');
  if (!node) return;
  const record = toolAuthorityState.records.find(item => item.recordId === toolAuthorityState.selectedRecordId);
  if (!record) {
    node.innerHTML = '<div class="empty-state">Select an allow or deny record to inspect its exact body-free target.</div>';
    return;
  }
  const target = record.exactTarget || {};
  const identity = record.resolvedIdentity || {};
  const human = record.humanAuthorization;
  const replayLabel = replay
    ? `<p class="tool-authority-integrity is-${replay.valid ? 'valid' : 'invalid'}">${replay.valid ? 'Hash-chain replay verified' : `${replay.errors?.length || 0} integrity finding(s)`} · no mutation performed</p>`
    : '<p class="tool-authority-integrity">Replay has not been requested in this view.</p>';
  node.innerHTML = `
    <div class="tool-authority-detail-heading"><span class="tool-authority-decision is-${esc(record.decision)}">${esc(record.decision)}</span><div><p class="kicker">${esc(record.action)} · ${esc(record.scope)}</p><h4>${esc(target.resourceType)} · ${esc(target.resourceId)}</h4></div></div>
    <dl>
      <div><dt>Actor</dt><dd><code>${esc(record.actorId)}</code></dd></div>
      <div><dt>Resolved identity</dt><dd>${esc(identity.actorType)} · ${esc(identity.resolutionState)} · ${esc(record.role)}</dd></div>
      <div><dt>Decision reason</dt><dd><code>${esc(record.reasonCode)}</code></dd></div>
      <div><dt>Operation</dt><dd>${esc(target.operation)}</dd></div>
      <div><dt>Subject</dt><dd><code>${esc(target.subjectId || 'none')}</code></dd></div>
      <div><dt>Expected state</dt><dd><code>${esc(target.expectedStateDigest || 'none')}</code></dd></div>
      <div><dt>Request binding</dt><dd><code>${esc(target.requestBindingDigest)}</code></dd></div>
      <div><dt>External node</dt><dd><code>${esc(target.externalNodeId || 'none')}</code></dd></div>
      <div><dt>Human authorization</dt><dd>${human ? `One-time · <code>${esc(human.authorizationId)}</code>` : 'Not supplied / not required'}</dd></div>
      <div><dt>Policy</dt><dd><code>${esc(record.policyVersion)}</code></dd></div>
      <div><dt>Record digest</dt><dd><code>${esc(record.recordDigest)}</code></dd></div>
    </dl>
    ${replayLabel}
    <div class="button-row"><button class="secondary compact" type="button" data-tool-authority-replay="${esc(record.recordId)}">Verify replay</button></div>
    <p class="fine-print"><strong>No request body is stored.</strong> Allow means this role may attempt this exact operation. It does not prove a merge, publication, or external write occurred.</p>`;
  node.querySelector('[data-tool-authority-replay]')?.addEventListener('click', () => replayToolAuthorityRecord(record.recordId));
}

async function loadToolAuthority({showToast = false} = {}) {
  if (!toolAuthorityPanel()) return;
  try {
    if (!toolAuthorityState.policy) {
      toolAuthorityState.policy = await api('/v1/tool-authority/policy', {cache: 'no-store'});
      renderToolAuthorityPolicy();
    }
    toolAuthorityState.projectId = state.projectId || null;
    if (!toolAuthorityState.projectId) {
      toolAuthorityState.records = [];
      toolAuthorityState.selectedRecordId = null;
      renderToolAuthorityRecords();
      return;
    }
    const result = await api(`/v1/projects/${encodeURIComponent(toolAuthorityState.projectId)}/tool-authority/audit${toolAuthorityFilters()}`, {cache: 'no-store'});
    toolAuthorityState.records = result.items || [];
    if (!toolAuthorityState.records.some(item => item.recordId === toolAuthorityState.selectedRecordId)) {
      toolAuthorityState.selectedRecordId = toolAuthorityState.records[0]?.recordId || null;
    }
    renderToolAuthorityRecords();
    const status = document.querySelector('#tool-authority-status');
    if (status) {
      const denied = toolAuthorityState.records.filter(item => item.decision === 'deny').length;
      status.className = `status-dot ${denied ? 'amber' : 'green'}`;
      status.textContent = `${result.count} body-free decision${result.count === 1 ? '' : 's'} · ${denied} denied in view`;
    }
    if (showToast) toast(`${result.count} Tool Authority decision${result.count === 1 ? '' : 's'} loaded`);
  } catch (error) {
    toolAuthorityState.records = [];
    renderToolAuthorityRecords();
    toast(error.message, {assertive: true});
  }
}

async function replayToolAuthorityRecord(recordId) {
  if (!toolAuthorityState.projectId || !recordId) return;
  try {
    const replay = await api(`/v1/projects/${encodeURIComponent(toolAuthorityState.projectId)}/tool-authority/audit/${encodeURIComponent(recordId)}/replay`, {cache: 'no-store'});
    renderToolAuthorityDetail(replay);
    toast(replay.valid ? 'Tool Authority hash-chain replay verified' : 'Tool Authority replay found an integrity problem', {assertive: !replay.valid});
  } catch (error) { toast(error.message, {assertive: true}); }
}

async function recoverToolAuthority() {
  if (!toolAuthorityState.projectId) return toast('Create or choose a Studio first');
  const button = document.querySelector('#tool-authority-recover');
  const label = button?.textContent;
  if (button) { button.disabled = true; button.textContent = 'Verifying…'; }
  try {
    const result = await api(`/v1/projects/${encodeURIComponent(toolAuthorityState.projectId)}/tool-authority/audit/recover`, {cache: 'no-store'});
    toast(result.valid ? `${result.validCount} authority record${result.validCount === 1 ? '' : 's'} verified · history unchanged` : `${result.invalidCount} authority record${result.invalidCount === 1 ? '' : 's'} require attention`, {assertive: !result.valid});
    await loadToolAuthority();
  } catch (error) { toast(error.message, {assertive: true}); }
  finally { if (button) { button.disabled = false; button.textContent = label; } }
}

function initToolAuthority() {
  const panel = toolAuthorityPanel();
  if (!panel || panel.dataset.initialized === 'true') return;
  panel.dataset.initialized = 'true';
  panel.querySelector('#tool-authority-refresh')?.addEventListener('click', () => loadToolAuthority({showToast: true}));
  panel.querySelector('#tool-authority-recover')?.addEventListener('click', recoverToolAuthority);
  ['#tool-authority-role-filter', '#tool-authority-action-filter', '#tool-authority-decision-filter'].forEach(selector => {
    panel.querySelector(selector)?.addEventListener('change', () => loadToolAuthority());
  });
  renderToolAuthorityPolicy();
  renderToolAuthorityRecords();
  loadToolAuthority();
}

document.addEventListener('DOMContentLoaded', initToolAuthority);
