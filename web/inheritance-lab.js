const inheritanceLab = { overview: null };

function inheritanceCheckRows(checks) {
  return Object.entries(checks || {}).map(([name, passed]) =>
    `<li class="${passed ? 'is-pass' : 'is-fail'}"><span aria-hidden="true">${passed ? '✓' : '×'}</span>${esc(name.replace(/([A-Z])/g, ' $1').toLowerCase())}</li>`
  ).join('');
}

function renderInheritanceSummary() {
  const value = inheritanceLab.overview;
  const counts = value?.counts || {};
  $('#inheritance-lab-summary').innerHTML = [
    ['Frozen packets', counts.packets],
    ['Qualified model receipts', counts.qualifiedModels],
    ['Blind samples', counts.blindSamples],
    ['Correctness passed', `${counts.correctnessPassed || 0} / ${counts.blindSamples || 0}`],
  ].map(([label, number]) => `<article><span>${esc(label)}</span><strong>${esc(number ?? 0)}</strong></article>`).join('');
}

function renderInheritancePackets() {
  const value = inheritanceLab.overview;
  const packets = value?.packets || [];
  const selected = value?.selectedPacket;
  const select = $('#inheritance-packet-select');
  select.innerHTML = packets.length
    ? packets.map(item => `<option value="${esc(item.packetId)}" ${item.packetId === selected?.packetId ? 'selected' : ''}>${esc(item.packetId)} · ${formatNumber(item.sampleCount)} sample${item.sampleCount === 1 ? '' : 's'}</option>`).join('')
    : '<option value="">No durable packet</option>';
  select.disabled = !packets.length;
  $('#inheritance-packet-detail').innerHTML = selected ? `
    <dl>
      <div><dt>Identity</dt><dd>${esc(selected.agentIdentityId)} · ${esc(selected.characterInstanceId)}</dd></div>
      <div><dt>Scope</dt><dd>${esc(selected.realm)} · ${esc(selected.timeline || 'no timeline')} · cutoff ${esc(selected.knowledgeCutoff)}</dd></div>
      <div><dt>Canon snapshot</dt><dd>${esc(selected.canonSnapshotRef)}</dd></div>
      <div><dt>Token budget</dt><dd>${formatNumber(selected.tokenAccounting?.totalCommitted)} committed / ${formatNumber(selected.tokenAccounting?.budget)} · ${formatNumber(selected.tokenAccounting?.remaining)} remaining</dd></div>
      <div><dt>Root / state</dt><dd>${esc(selected.provenance?.rootNodeId)} · ${esc(selected.provenance?.structuredStateId)}</dd></div>
      <div><dt>Packet receipt</dt><dd><code>${esc(selected.recordDigest)}</code></dd></div>
    </dl>` : '<div class="empty-state">No durable inheritance packet exists. Compile one before running a model comparison.</div>';
}

function renderInheritanceModels() {
  const models = inheritanceLab.overview?.qualifiedModels || [];
  $('#inheritance-qualified-models').innerHTML = models.length ? models.map(item => `
    <article>
      <span class="truth-label ${item.trustedChecksPassed ? '' : 'is-warning'}">${item.trustedChecksPassed ? 'trusted checks passed' : 'qualification incomplete'}</span>
      <strong>${esc(item.modelId || 'unknown model')}</strong>
      <small>${esc(item.providerId || 'unknown provider')} · ${esc(item.modelRevision || 'revision unavailable')}</small>
      <code>${esc(item.qualificationId || '')}</code>
    </article>`).join('') : '<div class="empty-state">No durable RGB model qualification receipts exist.</div>';
}

function renderInheritanceSamples() {
  const samples = inheritanceLab.overview?.blindSamples || [];
  $('#inheritance-blind-state').textContent = inheritanceLab.overview?.blindMapping?.modelIdentitiesExcludedFromSamples === true
    ? 'model mapping hidden' : 'mapping boundary failed';
  $('#inheritance-sample-list').innerHTML = samples.length ? samples.map(item => {
    const output = item.output || {};
    const claims = output.claims || [];
    return `<article class="inheritance-sample">
      <header><div><span class="truth-label">blind</span><strong>${esc(item.blindSampleId)}</strong></div><span class="inheritance-gate ${item.correctness?.passed ? 'is-pass' : 'is-fail'}">${item.correctness?.passed ? 'correctness passed' : 'gate failed'}</span></header>
      <blockquote>${esc(output.firstPersonText || (output.disposition === 'abstained' ? 'The model abstained.' : 'No generated text recorded.'))}</blockquote>
      <details><summary>${formatNumber(claims.length)} evidence-linked claim${claims.length === 1 ? '' : 's'}</summary><ul>${claims.map(claim => `<li><strong>${esc(claim.epistemicStatus)} · ${esc(claim.truthStatus)}</strong> ${esc(claim.content)}<small>${(claim.evidenceCapsuleIds || []).map(esc).join(' · ')}</small></li>`).join('')}</ul></details>
      <div class="inheritance-sample-meta">
        <section><h4>Correctness gates</h4><ul class="inheritance-checks">${inheritanceCheckRows(item.correctness?.checks)}</ul></section>
        <section><h4>Literary review</h4><p><strong>${esc(item.literaryReview?.status)}</strong> · ${esc(item.literaryReview?.reviewKind)}</p><small>${esc(item.literaryReview?.reason)}</small></section>
        <section><h4>Provenance & resources</h4><p>sealed blind receipt · ${formatNumber(item.resources?.claimCount)} claims · ${formatNumber(item.resources?.evidenceCapsuleIds?.length)} evidence capsules</p><code>${esc(item.provenance?.recordDigest)}</code></section>
      </div>
    </article>`;
  }).join('') : '<div class="empty-state">No durable recollection output exists for this packet. Model switching is explicitly not tested here until at least two live revisions share the same packet.</div>';
}

function renderInheritanceLimits() {
  const value = inheritanceLab.overview;
  const items = value?.notTested || [];
  $('#inheritance-not-tested').innerHTML = items.length ? `<ul>${items.map(item => `<li><strong>${esc(item.configuration)}</strong><span>${esc(item.reason)}</span></li>`).join('')}</ul>` : '<p class="empty-state">No untested configurations were reported.</p>';
  $('#inheritance-recovery-receipt').textContent = value
    ? `Projection ${value.projectionDigest} · inputs ${value.recovery.projectionInputDigest} · append-only reload ${value.recovery.reloadStable ? 'stable' : 'unverified'} · observed ${value.observedAt || 'empty store'}`
    : '';
}

function renderInheritanceLab() {
  renderInheritanceSummary();
  renderInheritancePackets();
  renderInheritanceModels();
  renderInheritanceSamples();
  renderInheritanceLimits();
}

async function loadInheritanceLab(packetId = null, showToast = false) {
  const status = $('#inheritance-lab-status');
  try {
    status.className = 'status-dot amber'; status.textContent = 'Loading durable evidence…';
    const suffix = packetId ? `?packetId=${encodeURIComponent(packetId)}` : '';
    const value = await api(`/v1/memory/inheritance-lab${suffix}`);
    if (value.authority?.modelInvocationPerformed !== false || value.authority?.blindMappingDisclosed !== false || value.authority?.sourceMutationPerformed !== false) throw new Error('Inheritance Lab crossed its read-only blind boundary.');
    inheritanceLab.overview = value; renderInheritanceLab();
    status.className = 'status-dot'; status.textContent = 'Durable blind projection · no model call';
    if (showToast) toast('Inheritance Lab reloaded from append-only records.');
  } catch (error) {
    status.className = 'status-dot amber'; status.textContent = 'Inheritance Lab unavailable';
    $('#inheritance-sample-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    toast(error.message, {assertive:true});
  }
}

async function verifyInheritanceReload() {
  const before = inheritanceLab.overview?.projectionDigest;
  const packetId = inheritanceLab.overview?.selectedPacket?.packetId || null;
  await loadInheritanceLab(packetId);
  const after = inheritanceLab.overview?.projectionDigest;
  if (!before || before !== after) return toast('Reload stability failed: projection digest changed.', {assertive:true});
  toast('Reload verified: the same durable inputs produced the same projection digest.');
}

function bindInheritanceLab() {
  $('#inheritance-lab-refresh').addEventListener('click', () => loadInheritanceLab(null, true));
  $('#inheritance-lab-verify').addEventListener('click', verifyInheritanceReload);
  $('#inheritance-packet-select').addEventListener('change', event => loadInheritanceLab(event.currentTarget.value || null));
  $('[data-view="inheritance-lab"]').addEventListener('click', () => loadInheritanceLab());
}

window.loadInheritanceLab = loadInheritanceLab;
document.addEventListener('DOMContentLoaded', bindInheritanceLab);
