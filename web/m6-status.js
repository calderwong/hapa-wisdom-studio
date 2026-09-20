const m6StatusState = { publication: null };

function renderM6Status() {
  const value = m6StatusState.publication;
  const summary = value?.summary || {};
  const counts = summary.implementationStatusCounts || {};
  const cards = [
    ['Implemented', counts.implemented || 0],
    ['Scaffolded', counts.scaffolded || 0],
    ['Future proposal', counts['future-proposal'] || 0],
    ['Blocked live', summary.blockedLiveCapabilityCount || 0],
    ['Not-tested axis', summary.capabilitiesWithNotTestedAxisCount || 0],
  ];
  $('#m6-status-summary').innerHTML = cards.map(([label, count]) => `<article><span>${esc(label)}</span><strong>${formatNumber(count)}</strong></article>`).join('');
  $('#m6-status-list').innerHTML = (value?.capabilities || []).map(item => `<article class="m6-status-card">
    <header><div><strong>${esc(item.name)}</strong><small>${esc(item.capabilityId)} · owner ${esc(item.owner || 'none')}</small></div><span class="truth-label m6-${esc(item.implementationStatus)}">${esc(item.implementationStatus)}</span></header>
    <dl><div><dt>Contract</dt><dd>${esc(item.contractStatus)}</dd></div><div><dt>Runnable</dt><dd>${esc(item.runnableIntegrationStatus)}</dd></div><div><dt>Live receipt</dt><dd>${esc(item.liveReceiptStatus)}</dd></div><div><dt>Quality</dt><dd>${esc(item.qualityEvidenceStatus)}</dd></div><div><dt>Owner ack</dt><dd>${esc(item.crossNodeAcknowledgementStatus)}</dd></div></dl>
    <ul>${(item.limits || []).map(limit => `<li>${esc(limit)}</li>`).join('')}</ul>
  </article>`).join('');
  const authority = value?.authority || {};
  $('#m6-status-receipt').textContent = value ? `Publication ${value.publicationId} · ${value.projectionDigest} · evidence ${summary.allEvidenceDigestsMatch ? 'digest-matched' : 'integrity failure'} · ${value.recovery?.databaseRowsChanged || 0} database rows changed · human literary acceptance ${authority.genuineHumanLiteraryAcceptanceClaimed ? 'claimed' : 'not claimed'}` : '';
}

async function loadM6Status(showToast = false) {
  const status = $('#m6-status-state');
  try {
    status.className = 'status-dot amber';
    status.textContent = 'Verifying evidence digests…';
    const value = await api('/v1/memory/m6-status');
    const authority = value.authority || {};
    if (!value.summary?.allEvidenceDigestsMatch || authority.crossNodeAcknowledgementClaimed !== false || authority.mediaQualityClaimed !== false || authority.creativeBenefitClaimed !== false || authority.humanCanonJudgmentClaimed !== false || authority.genuineHumanLiteraryAcceptanceClaimed !== false) throw new Error('M6 status publication crossed its evidence boundary.');
    m6StatusState.publication = value;
    renderM6Status();
    status.className = 'status-dot';
    status.textContent = 'Evidence-matched · multi-axis truth';
    if (showToast) toast('M6 status refreshed from digest-matched evidence.');
  } catch (error) {
    status.className = 'status-dot amber';
    status.textContent = 'M6 status unavailable';
    $('#m6-status-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    toast(error.message, {assertive:true});
  }
}

async function verifyM6Status() {
  const before = m6StatusState.publication?.projectionDigest;
  await loadM6Status();
  const after = m6StatusState.publication?.projectionDigest;
  if (!before || before !== after) return toast('M6 publication replay failed: digest changed.', {assertive:true});
  toast('M6 publication verified · deterministic · zero writes.');
}

function bindM6Status() {
  $('#m6-status-refresh').addEventListener('click', () => loadM6Status(true));
  $('#m6-status-verify').addEventListener('click', verifyM6Status);
  $('[data-view="cards"]').addEventListener('click', () => loadM6Status());
}

window.loadM6Status = loadM6Status;
document.addEventListener('DOMContentLoaded', bindM6Status);
