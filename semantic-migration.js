(() => {
  'use strict';

  const migrationState = {
    projectId: null,
    template: null,
    projection: null,
    history: null,
    mappings: [],
    busy: false,
  };

  const panelMarkup = `
    <section class="panel semantic-migration-panel" id="semantic-migration-panel" aria-labelledby="semantic-migration-title" aria-describedby="semantic-migration-boundary" aria-busy="false">
      <div class="panel-heading semantic-migration-heading">
        <div><p class="kicker">EXACT LEGACY REVISION → VERIFIED SEMANTIC REVISION</p><h3 id="semantic-migration-title">Upgrade legacy analysis without erasing it</h3></div>
        <div class="semantic-migration-actions"><span class="status-dot amber" id="semantic-migration-status" role="status" aria-live="polite">Choose a Studio</span><button class="ghost compact" id="semantic-migration-refresh" type="button">Refresh exact records</button><button class="secondary compact" id="semantic-migration-recover" type="button">Verify migration history</button></div>
      </div>
      <p class="semantic-migration-boundary" id="semantic-migration-boundary"><strong>Explicit human mapping · both histories remain.</strong> This workbench never guesses from matching words, changes a Card, rewrites a legacy record, promotes canon, moves accepted prose, or claims Avatar participation. A healthy active mapping changes only this mixed read view. Rollback appends another visible revision.</p>
      <div class="semantic-migration-metrics" id="semantic-migration-metrics" aria-live="polite"><div><b>0</b><span>Legacy records</span></div><div><b>0</b><span>Provider successors active</span></div><div><b>0</b><span>Need explicit mapping</span></div><div><b>0</b><span>Fail-closed</span></div></div>
      <div class="semantic-migration-workspace">
        <form class="semantic-migration-composer" id="semantic-migration-form" aria-labelledby="semantic-migration-compose-title">
          <div><p class="kicker">HUMAN-SELECTED PAIRS</p><h4 id="semantic-migration-compose-title">Compose one append-only migration</h4></div>
          <label><span>Legacy heuristic revision</span><select id="semantic-migration-source"><option value="">No eligible legacy record loaded</option></select></label>
          <label><span>Compatible verified semantic revision</span><select id="semantic-migration-target" disabled><option value="">Choose a legacy record first</option></select></label>
          <button class="secondary" id="semantic-migration-add" type="button" disabled>Add exact pair</button>
          <div class="semantic-migration-draft" id="semantic-migration-draft" aria-live="polite"><div class="empty-state">No pair selected. The Studio performs no automatic text matching.</div></div>
          <label><span>Why these exact revisions belong together</span><textarea id="semantic-migration-rationale" rows="4" maxlength="4000" required placeholder="Record the human-reviewed provenance and compatibility reason."></textarea></label>
          <button class="primary" id="semantic-migration-apply" type="submit" disabled>Append provider successors</button>
        </form>
        <section class="semantic-migration-projection" aria-labelledby="semantic-migration-projection-title">
          <div><p class="kicker">MIXED-VERSION READ VIEW</p><h4 id="semantic-migration-projection-title">Preferred and recoverable records</h4></div>
          <div id="semantic-migration-projection" class="semantic-migration-projection-list" tabindex="-1" aria-live="polite"><div class="empty-state">Choose a Studio to inspect legacy and provider-backed records.</div></div>
        </section>
      </div>
      <section class="semantic-migration-history" aria-labelledby="semantic-migration-history-title">
        <div class="panel-heading"><div><p class="kicker">APPEND-ONLY APPLY + ROLLBACK</p><h4 id="semantic-migration-history-title">Migration history</h4></div></div>
        <div id="semantic-migration-history"><div class="empty-state">No migration history exists for this Studio.</div></div>
      </section>
      <p class="fine-print" id="semantic-migration-integrity" role="status" aria-live="polite">Template, projection, replay, and recovery are read-only. A stale active mapping prefers neither side until an explicit rollback or new migration.</p>
    </section>`;

  function ensurePanel() {
    if (document.querySelector('#semantic-migration-panel')) return;
    const anchor = document.querySelector('#semantic-summary');
    if (!anchor) return;
    anchor.insertAdjacentHTML('beforebegin', panelMarkup);
    if (!document.querySelector('link[data-semantic-migration-style]')) {
      const link = document.createElement('link');
      link.rel = 'stylesheet';
      link.href = '/semantic-migration.css';
      link.dataset.semanticMigrationStyle = 'true';
      document.head.appendChild(link);
    }
    bindPanel();
  }

  function bindPanel() {
    document.querySelector('#semantic-migration-refresh')?.addEventListener('click', () => loadMigrationPlane(true));
    document.querySelector('#semantic-migration-recover')?.addEventListener('click', recoverMigrations);
    document.querySelector('#semantic-migration-source')?.addEventListener('change', renderTargetOptions);
    document.querySelector('#semantic-migration-add')?.addEventListener('click', addMapping);
    document.querySelector('#semantic-migration-form')?.addEventListener('submit', applyMigration);
    document.querySelector('#semantic-migration-draft')?.addEventListener('click', event => {
      const button = event.target.closest('[data-remove-migration-map]');
      if (!button) return;
      migrationState.mappings = migrationState.mappings.filter(item => item.mappingId !== button.dataset.removeMigrationMap);
      renderDraft();
      renderSourceOptions();
    });
    document.querySelector('#semantic-migration-history')?.addEventListener('click', event => {
      const button = event.target.closest('[data-rollback-migration]');
      if (button) rollbackMigration(button.dataset.rollbackMigration);
    });
  }

  function setBusy(busy, message = '') {
    migrationState.busy = busy;
    const panel = document.querySelector('#semantic-migration-panel');
    if (panel) panel.setAttribute('aria-busy', String(busy));
    const status = document.querySelector('#semantic-migration-status');
    if (status && message) status.textContent = message;
    ['#semantic-migration-refresh', '#semantic-migration-recover', '#semantic-migration-apply', '#semantic-migration-add'].forEach(selector => {
      const node = document.querySelector(selector);
      if (node) node.disabled = busy || node.disabled;
    });
  }

  function sourceId(source) { return source.revisionId || source.answerId; }
  function targetId(target) { return target.candidateRevisionId || target.semanticRevisionId; }
  function sourceLabel(source) {
    if (source.mappingKind === 'card-answer') return `${source.cardId} · legacy Card answer`;
    const payload = source.payload || {};
    return `${payload.name || payload.title || source.stableKey || sourceId(source)} · ${String(source.storyObjectType || '').replaceAll('_', ' ')}`;
  }
  function targetLabel(target) {
    if (target.mappingKind === 'card-answer') return `${target.cardBinding?.cardId || 'Card'} · provider answer · ${String(targetId(target)).slice(0, 12)}`;
    return `${target.candidateKey || targetId(target)} · ${target.semanticKind} · human confirmed`;
  }
  function compatible(source, target) {
    if (!source || source.mappingKind !== target.mappingKind) return false;
    if (source.mappingKind === 'card-answer') {
      return source.cardId === target.cardBinding?.cardId
        && source.migrationCardBinding?.recordDigest === target.cardBinding?.recordDigest;
    }
    return (source.compatibleSemanticKinds || []).includes(target.semanticKind);
  }

  function eligibleSources() {
    const used = new Set(migrationState.mappings.map(item => `${item.mappingKind}:${item.sourceRecordId}`));
    return (migrationState.template?.legacySources || []).filter(source => source.mappingStatus === 'eligible-unmapped-legacy' && !used.has(`${source.mappingKind}:${sourceId(source)}`));
  }
  function eligibleTargets(source) {
    const used = new Set(migrationState.mappings.map(item => `${item.mappingKind}:${item.targetRecordId}`));
    return (migrationState.template?.semanticTargets || []).filter(target => target.mappingStatus === 'eligible-unmapped-provider-semantic' && compatible(source, target) && !used.has(`${target.mappingKind}:${targetId(target)}`));
  }

  function renderSourceOptions() {
    const select = document.querySelector('#semantic-migration-source');
    if (!select) return;
    const previous = select.value;
    const sources = eligibleSources();
    select.innerHTML = sources.length
      ? `<option value="">Choose one exact legacy revision</option>${sources.map(source => `<option value="${esc(sourceId(source))}">${esc(sourceLabel(source))}</option>`).join('')}`
      : '<option value="">No unmapped eligible legacy revisions</option>';
    if (sources.some(source => sourceId(source) === previous)) select.value = previous;
    renderTargetOptions();
  }

  function renderTargetOptions() {
    const sourceSelect = document.querySelector('#semantic-migration-source');
    const targetSelect = document.querySelector('#semantic-migration-target');
    const add = document.querySelector('#semantic-migration-add');
    if (!sourceSelect || !targetSelect || !add) return;
    const source = (migrationState.template?.legacySources || []).find(item => sourceId(item) === sourceSelect.value);
    const targets = source ? eligibleTargets(source) : [];
    targetSelect.disabled = !source || !targets.length || migrationState.busy;
    targetSelect.innerHTML = !source
      ? '<option value="">Choose a legacy record first</option>'
      : targets.length
        ? `<option value="">Choose one exact verified successor</option>${targets.map(target => `<option value="${esc(targetId(target))}">${esc(targetLabel(target))}</option>`).join('')}`
        : '<option value="">No compatible verified successor is available</option>';
    add.disabled = targetSelect.disabled || !targetSelect.value;
    targetSelect.onchange = () => { add.disabled = migrationState.busy || !targetSelect.value; };
  }

  function addMapping() {
    const sourceValue = document.querySelector('#semantic-migration-source')?.value;
    const targetValue = document.querySelector('#semantic-migration-target')?.value;
    const source = (migrationState.template?.legacySources || []).find(item => sourceId(item) === sourceValue);
    const target = (migrationState.template?.semanticTargets || []).find(item => targetId(item) === targetValue);
    if (!source || !target || !compatible(source, target)) return toast('Choose one compatible exact legacy and semantic revision.');
    const seed = `${Date.now()}-${migrationState.mappings.length + 1}`;
    migrationState.mappings.push({
      mappingId: `migration-map-ui-${seed}`,
      mappingKind: source.mappingKind,
      sourceRecordId: sourceId(source),
      sourceRecordDigest: source.recordDigest,
      targetRecordId: targetId(target),
      targetRecordDigest: target.recordDigest,
      sourceLabel: sourceLabel(source),
      targetLabel: targetLabel(target),
    });
    renderDraft();
    renderSourceOptions();
  }

  function renderDraft() {
    const node = document.querySelector('#semantic-migration-draft');
    const apply = document.querySelector('#semantic-migration-apply');
    if (!node || !apply) return;
    node.innerHTML = migrationState.mappings.length
      ? migrationState.mappings.map(item => `<article><div><b>${esc(item.sourceLabel)}</b><span aria-hidden="true">→</span><strong>${esc(item.targetLabel)}</strong></div><button class="ghost compact" type="button" data-remove-migration-map="${esc(item.mappingId)}" aria-label="Remove mapping from ${esc(item.sourceLabel)}">Remove</button></article>`).join('')
      : '<div class="empty-state">No pair selected. The Studio performs no automatic text matching.</div>';
    apply.disabled = migrationState.busy || !migrationState.mappings.length;
  }

  function renderMetrics() {
    const counts = migrationState.projection?.counts || {};
    const node = document.querySelector('#semantic-migration-metrics');
    if (!node) return;
    const values = [
      [counts.legacyRecordCount || 0, 'Legacy records'],
      [counts.activeSemanticSuccessorCount || 0, 'Provider successors active'],
      [counts.unmigratedLegacyCount || 0, 'Need explicit mapping'],
      [(counts.staleActiveMappingCount || 0) + (counts.failClosedDiagnosticCount || 0), 'Fail-closed checks'],
    ];
    node.innerHTML = values.map(([value, label]) => `<div><b>${formatNumber(value)}</b><span>${esc(label)}</span></div>`).join('');
  }

  function renderProjection() {
    const node = document.querySelector('#semantic-migration-projection');
    if (!node) return;
    const rows = migrationState.projection?.rows || [];
    node.innerHTML = rows.length ? rows.slice(0, 80).map(row => {
      const stateLabel = String(row.projectionState || '').replaceAll('-', ' ');
      const target = row.target?.summary;
      return `<article class="projection-${esc(row.projectionState)}"><div><span>${esc(row.mappingKind)}</span><b>${esc(row.sourceSummary?.label || row.sourceRecordId)}</b></div><p>${esc(row.sourceSummary?.statement || 'Legacy record retained without a prose preview.')}</p><div class="semantic-migration-preference"><strong>${esc(stateLabel)}</strong><span>Preferred: ${esc(String(row.preferredRecord || '').replaceAll('-', ' '))}</span></div>${target ? `<small>Successor · ${esc(target.label || target.type || row.target.targetRecordId)} · legacy remains recoverable</small>` : '<small>No provider successor selected.</small>'}</article>`;
    }).join('') : '<div class="empty-state">No eligible legacy records are projected for this accepted head.</div>';
  }

  function renderHistory() {
    const node = document.querySelector('#semantic-migration-history');
    if (!node) return;
    const items = migrationState.history?.items || [];
    node.innerHTML = items.length ? items.map(item => `<article><div><span class="status-dot ${item.active ? '' : 'amber'}">${item.active ? 'Provider successor active' : 'Legacy restored'}</span><b>${esc(item.rationale)}</b><small>${formatNumber(item.mappingCount)} exact mapping${item.mappingCount === 1 ? '' : 's'} · revision ${item.revisionNumber} · ${esc(item.latestRevisionAt)}</small></div>${item.active ? `<button class="secondary compact" type="button" data-rollback-migration="${esc(item.migrationId)}">Append rollback</button>` : '<span class="semantic-migration-retained">Both histories retained</span>'}</article>`).join('') : '<div class="empty-state">No migration history exists for this Studio.</div>';
  }

  async function loadMigrationPlane(userRequested = false) {
    ensurePanel();
    const projectId = state?.projectId || null;
    if (!projectId) {
      migrationState.projectId = null;
      migrationState.template = null;
      migrationState.projection = null;
      migrationState.history = null;
      migrationState.mappings = [];
      renderSourceOptions(); renderDraft(); renderMetrics(); renderProjection(); renderHistory();
      return;
    }
    migrationState.projectId = projectId;
    setBusy(true, 'Loading exact revisions…');
    try {
      const encoded = encodeURIComponent(projectId);
      const [template, projection, history] = await Promise.all([
        api(`/v1/projects/${encoded}/heuristic-semantic-migration-template`),
        api(`/v1/projects/${encoded}/heuristic-semantic-projection`),
        api(`/v1/projects/${encoded}/heuristic-semantic-migrations`),
      ]);
      if (migrationState.projectId !== projectId) return;
      migrationState.template = template;
      migrationState.projection = projection;
      migrationState.history = history;
      migrationState.mappings = [];
      renderSourceOptions(); renderDraft(); renderMetrics(); renderProjection(); renderHistory();
      const status = document.querySelector('#semantic-migration-status');
      const failClosed = projection.counts?.staleActiveMappingCount || 0;
      status.textContent = failClosed ? `${failClosed} stale mapping${failClosed === 1 ? '' : 's'} · action required` : `${formatNumber(projection.counts?.activeSemanticSuccessorCount || 0)} provider successor${projection.counts?.activeSemanticSuccessorCount === 1 ? '' : 's'} active`;
      status.className = `status-dot ${failClosed ? 'amber' : ''}`;
      if (userRequested) toast('Exact migration template and mixed projection refreshed.');
    } catch (error) {
      const status = document.querySelector('#semantic-migration-status');
      if (status) { status.textContent = error.message; status.className = 'status-dot amber'; }
    } finally {
      migrationState.busy = false;
      document.querySelector('#semantic-migration-panel')?.setAttribute('aria-busy', 'false');
      const refresh = document.querySelector('#semantic-migration-refresh');
      const recover = document.querySelector('#semantic-migration-recover');
      if (refresh) refresh.disabled = false;
      if (recover) recover.disabled = false;
      renderTargetOptions(); renderDraft();
    }
  }

  async function applyMigration(event) {
    event.preventDefault();
    if (!migrationState.projectId || !migrationState.template || !migrationState.mappings.length) return;
    const rationale = String(document.querySelector('#semantic-migration-rationale')?.value || '').trim();
    if (!rationale) return toast('Record why these exact revisions belong together.');
    const now = Date.now();
    const command = {
      schemaVersion: 'hapa.heuristic-semantic-migration-command.v1',
      action: 'apply',
      migrationId: `migration-ui-${now}`,
      revisionId: `migration-revision-ui-${now}-1`,
      requestId: `migration-request-ui-${now}-1`,
      idempotencyKey: `migration-idempotency-ui-${now}-1`,
      expectedHead: migrationState.template.expectedHead,
      expectedParentRevisionId: null,
      expectedParentRevisionDigest: null,
      mappings: migrationState.mappings.map(({sourceLabel, targetLabel, ...mapping}) => mapping),
      rationale,
    };
    setBusy(true, 'Appending exact migration…');
    try {
      await api(`/v1/projects/${encodeURIComponent(migrationState.projectId)}/heuristic-semantic-migrations`, {method: 'POST', body: JSON.stringify(command)});
      document.querySelector('#semantic-migration-rationale').value = '';
      toast(`${command.mappings.length} provider successor${command.mappings.length === 1 ? '' : 's'} activated · legacy history retained.`);
      await loadMigrationPlane();
    } catch (error) { toast(error.message, {assertive: true}); }
    finally { migrationState.busy = false; renderDraft(); }
  }

  async function rollbackMigration(migrationId) {
    const item = (migrationState.history?.items || []).find(value => value.migrationId === migrationId && value.active);
    if (!item || !migrationState.template) return;
    const reason = window.prompt('Why should the legacy records become preferred again? Both histories will remain.', 'Restore the legacy projection while retaining verified semantic history.');
    if (!reason?.trim()) return;
    const now = Date.now();
    const command = {
      schemaVersion: 'hapa.heuristic-semantic-migration-command.v1',
      action: 'rollback',
      migrationId,
      revisionId: `migration-revision-ui-${now}-rollback`,
      requestId: `migration-request-ui-${now}-rollback`,
      idempotencyKey: `migration-idempotency-ui-${now}-rollback`,
      expectedHead: migrationState.template.expectedHead,
      expectedParentRevisionId: item.latestRevisionId,
      expectedParentRevisionDigest: item.recordDigest,
      mappings: [],
      rationale: reason.trim(),
    };
    setBusy(true, 'Appending rollback…');
    try {
      await api(`/v1/projects/${encodeURIComponent(migrationState.projectId)}/heuristic-semantic-migrations/${encodeURIComponent(migrationId)}/rollback`, {method: 'POST', body: JSON.stringify(command)});
      toast('Rollback appended · legacy preferred · both histories retained.');
      await loadMigrationPlane();
    } catch (error) { toast(error.message, {assertive: true}); }
    finally { migrationState.busy = false; }
  }

  async function recoverMigrations() {
    if (!migrationState.projectId) return toast('Choose a Studio first.');
    setBusy(true, 'Verifying append-only history…');
    try {
      const result = await api(`/v1/projects/${encodeURIComponent(migrationState.projectId)}/heuristic-semantic-migrations/recover`);
      document.querySelector('#semantic-migration-integrity').textContent = result.valid
        ? `Verified ${formatNumber(result.migrationCount)} migration chain${result.migrationCount === 1 ? '' : 's'} · no writes · both histories recoverable.`
        : `Migration history requires attention: ${formatNumber(result.invalidCount)} invalid chain${result.invalidCount === 1 ? '' : 's'}, ${formatNumber(result.staleActiveMappingCount)} stale active mapping${result.staleActiveMappingCount === 1 ? '' : 's'}.`;
      toast(result.valid ? 'Migration history replay verified.' : 'Migration history failed closed; inspect stale rows.');
      await loadMigrationPlane();
    } catch (error) { toast(error.message, {assertive: true}); }
    finally { migrationState.busy = false; }
  }

  function watchProject() {
    const active = document.querySelector('#active-project-name');
    if (active) new MutationObserver(() => {
      const projectId = state?.projectId || null;
      if (projectId !== migrationState.projectId) loadMigrationPlane();
    }).observe(active, {childList: true, subtree: true, characterData: true});
    let attempts = 0;
    const wait = window.setInterval(() => {
      attempts += 1;
      const projectId = state?.projectId || null;
      if (projectId && projectId !== migrationState.projectId) loadMigrationPlane();
      if (projectId || attempts > 40) window.clearInterval(wait);
    }, 250);
  }

  document.addEventListener('DOMContentLoaded', () => {
    ensurePanel();
    watchProject();
  });
})();
