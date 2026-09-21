const diagnosticHeatmapsState = {
  projection: null,
  selectedUnitId: null,
  selectedMetricId: null,
  trigger: null,
  requestSequence: 0,
};

const diagnosticMetricLabels = Object.freeze({
  pacing: 'Pacing proxy',
  attention: 'Attention',
  emotion: 'Emotion',
  'cognitive-load': 'Cognitive-load proxy',
  voice: 'Voice coverage',
  continuity: 'Continuity',
});

function diagnosticMetricTone(metric) {
  if (!metric || metric.state === 'not-measured') return 'is-unknown';
  if (metric.state === 'provider-prediction-only') return 'is-provider';
  if (metric.state === 'author-intent-only') return 'is-intent';
  if (metric.state === 'recorded-findings') return 'is-attention';
  if (metric.state.includes('proxy')) return 'is-proxy';
  return 'is-evidence';
}

function diagnosticMetricButton(cell, metricId) {
  const metric = cell.metrics?.[metricId]; const selected = cell.unitId === diagnosticHeatmapsState.selectedUnitId && metricId === diagnosticHeatmapsState.selectedMetricId;
  const confidence = metric?.confidence == null ? 'confidence not recorded' : `confidence ${Number(metric.confidence).toFixed(2)}`;
  return `<button class="diagnostic-heatmap-cell ${diagnosticMetricTone(metric)}" type="button" data-diagnostic-unit="${esc(cell.unitId)}" data-diagnostic-metric="${esc(metricId)}" aria-pressed="${selected}" aria-label="${esc(`${cell.title}, ${diagnosticMetricLabels[metricId]}: ${metric?.displayValue || 'Not measured'}, ${confidence}`)}"><strong>${esc(metric?.displayValue || 'Not measured')}</strong><small>${esc(String(metric?.state || 'not-measured').replaceAll('-', ' '))}</small></button>`;
}

function diagnosticFilteredCells() {
  const projection = diagnosticHeatmapsState.projection; if (!projection) return [];
  const query = String($('#diagnostic-heatmaps-search')?.value || '').trim().toLowerCase();
  const stateFilter = $('#diagnostic-heatmaps-state')?.value || 'all';
  return (projection.cells || []).filter(cell => {
    const matchesQuery = !query || `${cell.title} ${cell.unitId}`.toLowerCase().includes(query);
    const metrics = Object.values(cell.metrics || {}); const hasUnknown = metrics.some(item => item?.state === 'not-measured');
    const matchesState = stateFilter === 'all' || (stateFilter === 'unknown' ? hasUnknown : metrics.some(item => item?.state !== 'not-measured'));
    return matchesQuery && matchesState;
  });
}

function renderDiagnosticHeatmapDetail({focus = false} = {}) {
  const root = $('#diagnostic-heatmaps-detail'); const projection = diagnosticHeatmapsState.projection;
  const cell = projection?.cells?.find(item => item.unitId === diagnosticHeatmapsState.selectedUnitId);
  const metric = cell?.metrics?.[diagnosticHeatmapsState.selectedMetricId];
  if (!cell || !metric) { root.innerHTML = '<div class="empty-state">Select a metric cell to inspect its value, caveat, confidence, baseline, evidence, and exact source span.</div>'; return; }
  const span = cell.exactSpan; const baseline = metric.baseline;
  root.innerHTML = `<div class="diagnostic-detail-heading"><div><span class="truth-label">${esc(String(metric.state).replaceAll('-', ' '))}</span><h4>${esc(cell.title)} · ${esc(diagnosticMetricLabels[metric.metricId] || metric.metricId)}</h4></div><button class="secondary compact" type="button" data-diagnostic-span="${esc(cell.unitId)}">Open exact span</button></div>
    <dl class="selection-facts"><div><dt>Value</dt><dd>${esc(metric.displayValue)}</dd></div><div><dt>Confidence</dt><dd>${metric.confidence == null ? 'Not recorded' : Number(metric.confidence).toFixed(2)} · ${esc(metric.confidenceBasis)}</dd></div><div><dt>Baseline</dt><dd>${baseline ? `${esc(baseline.comparison)} · ${esc((baseline.range || []).join('–'))}<br>${esc(baseline.genreId || baseline.genreFamily)} · ${esc(baseline.authority)}` : 'No baseline applies to this evidence class'}</dd></div><div><dt>Exact span</dt><dd>${formatNumber(span.startOffset)}–${formatNumber(span.endOffset)} · ${esc(span.hierarchyUnitId)}<br>${esc(span.contentDigest)}</dd></div></dl>
    <section class="diagnostic-caveat"><strong>Interpretation boundary</strong><p>${esc(metric.caveat)}</p></section>
    <details open><summary>Evidence and lineage · ${formatNumber((metric.evidenceRefs || []).length)} record${(metric.evidenceRefs || []).length === 1 ? '' : 's'}</summary><pre>${esc(JSON.stringify(metric.evidenceRefs || [], null, 2))}</pre></details>
    <p class="fine-print">Read-only projection · manuscript, accepted head, canon, analysis records, and human judgment remain unchanged.</p>`;
  $('[data-diagnostic-span]', root)?.addEventListener('click', () => openDiagnosticExactSpan(cell));
  if (focus) root.focus({preventScroll: true});
}

function renderDiagnosticHeatmaps() {
  const projection = diagnosticHeatmapsState.projection; if (!projection) return;
  const shown = diagnosticFilteredCells(); const allMetrics = (projection.cells || []).flatMap(cell => Object.values(cell.metrics || {}));
  const unknown = allMetrics.filter(item => item?.state === 'not-measured').length; const coverage = projection.sourceCoverage || {}; const genre = projection.genreBaseline || {};
  $('#diagnostic-heatmaps-summary').innerHTML = `<div><b>${formatNumber(shown.length)}</b><span>shown / ${formatNumber((projection.cells || []).length)} ${esc(projection.granularity || 'source')} units</span></div><div><b>${formatNumber(unknown)}</b><span>not measured · never zero-filled</span></div><div><b>${esc(genre.label || 'No genre contract')}</b><span>${esc(genre.state || 'not recorded')} · ${esc(genre.authority || '')}</span></div><div><b>${formatNumber(coverage.readerEffectAnalysisCount || 0)} · ${formatNumber(coverage.continuityModelCount || 0)}</b><span>reader-effect analyses · continuity models</span></div>`;
  $('#diagnostic-heatmaps-rows').innerHTML = shown.length ? shown.map(cell => `<tr><th scope="row"><button class="diagnostic-source-unit" type="button" data-diagnostic-span="${esc(cell.unitId)}"><strong>${esc(cell.title)}</strong><small>${esc(cell.unitType)} · ${formatNumber(cell.exactSpan.startOffset)}–${formatNumber(cell.exactSpan.endOffset)}</small><small>${esc(cell.unitId)}</small></button></th>${(projection.metricIds || []).map(metricId => `<td>${diagnosticMetricButton(cell, metricId)}</td>`).join('')}</tr>`).join('') : '<tr><td colspan="7"><div class="empty-state">No exact source units match these filters. Clear the filters; absence is not a zero score.</div></td></tr>';
  $$('#diagnostic-heatmaps-rows [data-diagnostic-unit]').forEach(button => button.addEventListener('click', () => {
    diagnosticHeatmapsState.selectedUnitId = button.dataset.diagnosticUnit; diagnosticHeatmapsState.selectedMetricId = button.dataset.diagnosticMetric; renderDiagnosticHeatmaps(); renderDiagnosticHeatmapDetail({focus: true});
  }));
  $$('#diagnostic-heatmaps-rows [data-diagnostic-span]').forEach(button => button.addEventListener('click', () => {
    const cell = projection.cells.find(item => item.unitId === button.dataset.diagnosticSpan); if (cell) openDiagnosticExactSpan(cell);
  }));
  renderDiagnosticHeatmapDetail();
}

async function openDiagnosticExactSpan(cell) {
  try {
    const [manuscript, hierarchy] = await Promise.all([
      api(`/v1/projects/${state.projectId}/manuscript`, {cache: 'no-store'}),
      api(`/v1/projects/${state.projectId}/hierarchy?history=1`, {cache: 'no-store'}),
    ]);
    const version = manuscript?.version; const digest = version?.content_digest || version?.contentDigest; const span = cell.exactSpan;
    const unit = (hierarchy?.units || []).find(item => item.unitId === span.hierarchyUnitId);
    const valid = span.projectId === state.projectId && span.manuscriptVersionId === version?.id && span.manuscriptDigest === digest && span.hierarchyManifestId === hierarchy?.manifestId && span.hierarchyProjectionDigest === hierarchy?.projectionDigest && unit?.contentDigest === span.contentDigest && unit?.startOffset === span.startOffset && unit?.endOffset === span.endOffset;
    if (!valid) throw new Error('The diagnostic source binding is stale.');
    $('#diagnostic-heatmaps-dialog')?.close(); activateView('manuscript'); await loadManuscript(); selectManuscriptUnit(unit.unitId); focusSoon($('#reader')); toast(`Opened exact diagnostic span · ${unit.title}`);
  } catch (error) { toast(`${error.message} No approximate source jump was used.`, {assertive: true}); }
}

async function loadDiagnosticHeatmaps() {
  if (!state.projectId) return toast('Choose a project before opening Diagnostics');
  const dialog = $('#diagnostic-heatmaps-dialog'); const sequence = ++diagnosticHeatmapsState.requestSequence;
  diagnosticHeatmapsState.projection = null; diagnosticHeatmapsState.selectedUnitId = null; diagnosticHeatmapsState.selectedMetricId = null;
  $('#diagnostic-heatmaps-summary').textContent = 'Loading exact hierarchy, reader-effect, dialogue, genre, and continuity records…';
  $('#diagnostic-heatmaps-rows').innerHTML = '<tr><td colspan="7"><div class="selection-skeleton"><i></i><i></i><i></i></div></td></tr>';
  $('#diagnostic-heatmaps-detail').innerHTML = '<div class="empty-state">Waiting for exact records.</div>';
  if (!dialog.open) dialog.showModal(); $('#diagnostic-heatmaps-title')?.focus({preventScroll: true});
  try {
    const projection = await api(`/v1/projects/${state.projectId}/diagnostic-heatmaps`, {cache: 'no-store'});
    if (sequence !== diagnosticHeatmapsState.requestSequence) return;
    if (projection?.schemaVersion !== 'hapa.diagnostic-heatmaps.v1' || projection?.authority?.qualityJudgment !== 'not-performed' || !Array.isArray(projection?.cells)) throw new Error('Diagnostic projection escaped its closed read-only contract.');
    diagnosticHeatmapsState.projection = projection; renderDiagnosticHeatmaps();
  } catch (error) {
    if (sequence !== diagnosticHeatmapsState.requestSequence) return;
    $('#diagnostic-heatmaps-summary').textContent = 'Diagnostics need attention.';
    $('#diagnostic-heatmaps-rows').innerHTML = `<tr><td colspan="7"><div class="diagnostic-heatmaps-error" role="alert"><strong>Exact diagnostics unavailable</strong><p>${esc(error.message)}</p><button class="secondary compact" id="diagnostic-heatmaps-retry" type="button">Retry exact data</button></div></td></tr>`;
    $('#diagnostic-heatmaps-retry')?.addEventListener('click', loadDiagnosticHeatmaps);
  }
}

function bindDiagnosticHeatmaps() {
  $('#diagnostic-heatmaps-open')?.addEventListener('click', event => { diagnosticHeatmapsState.trigger = event.currentTarget; loadDiagnosticHeatmaps(); });
  $('#diagnostic-heatmaps-refresh')?.addEventListener('click', loadDiagnosticHeatmaps);
  $('#diagnostic-heatmaps-search')?.addEventListener('input', renderDiagnosticHeatmaps);
  $('#diagnostic-heatmaps-state')?.addEventListener('change', renderDiagnosticHeatmaps);
  $('#diagnostic-heatmaps-dialog')?.addEventListener('close', () => diagnosticHeatmapsState.trigger?.focus?.({preventScroll: true}));
}

document.addEventListener('DOMContentLoaded', bindDiagnosticHeatmaps);
