const mediaHandoffs = { listing: null, readiness: null };

function renderMediaOwners() {
  const owners = mediaHandoffs.listing?.owners?.owners || [];
  const readiness = new Map((mediaHandoffs.readiness?.results || []).map(item => [item.mediaKind, item]));
  $('#media-owner-list').innerHTML = owners.length ? owners.map(owner => {
    const observed = readiness.get(owner.mediaKind);
    const label = observed?.reachable ? 'reachable · not generation proof' : 'unavailable or not probed';
    return `<article class="media-owner-card"><header><strong>${esc(owner.mediaKind.toUpperCase())}</strong><span class="truth-label ${observed?.reachable ? '' : 'is-warning'}">${esc(label)}</span></header><span>${esc(owner.ownerNodeId)}</span><small>${esc(owner.stationId)} · ${esc(owner.maturity)}<br>${esc(owner.endpoint)}${observed?.httpStatus ? ` · HTTP ${esc(observed.httpStatus)}` : ''}<br>${esc(owner.runtimeClaim)}</small></article>`;
  }).join('') : '<div class="empty-state">No generation owner catalog was returned.</div>';
}

function renderMediaHandoffList() {
  const items = mediaHandoffs.listing?.items || [];
  $('#media-handoff-list').innerHTML = items.length ? items.map(item => {
    const request = item.request || {};
    const refs = (request.cardRefs || []).map(ref => ref.cardId).join(', ');
    return `<article class="media-handoff-card"><header><strong>${esc(item.mediaKind.toUpperCase())} · ${esc(item.status.replaceAll('-', ' '))}</strong><span class="truth-label">draft only</span></header><small>${esc(item.handoffId)}<br>${esc(item.ownerNodeId)} · ${esc(item.eventTailDigest)}</small><dl><div><dt>Scene</dt><dd>${esc(request.scene?.sceneId || 'Unknown')}</dd></div><div><dt>Cards</dt><dd>${esc(refs || 'Unknown')}</dd></div><div><dt>Receipts / assets</dt><dd>${formatNumber(item.eventCount)} / ${formatNumber(item.draftAssetRefs?.length)}</dd></div></dl><button class="ghost compact" type="button" data-media-handoff-replay="${esc(item.handoffId)}">Verify exact replay</button></article>`;
  }).join('') : '<div class="empty-state">No media handoffs yet. API and CLI creation require the complete closed provenance envelope.</div>';
  $$('[data-media-handoff-replay]').forEach(button => button.addEventListener('click', () => verifyMediaHandoff(button.dataset.mediaHandoffReplay)));
}

async function loadMediaHandoffs(showToast = false) {
  const status = $('#media-handoffs-status');
  if (!status || !state.projectId) return;
  status.className = 'status-dot amber'; status.textContent = 'Reading exact handoff lineage…';
  try {
    const [listing, readiness] = await Promise.all([
      api(`/v1/projects/${state.projectId}/media-handoffs`, {cache:'no-store'}),
      api(`/v1/projects/${state.projectId}/media-handoffs/owner-readiness`, {cache:'no-store'}),
    ]);
    const authority = listing.authority || {};
    if (authority.generatedMediaDecisionState !== 'draft' || authority.canonMutationPerformed !== false || authority.acceptedHeadMutationPerformed !== false || authority.remoteCancellationClaimRequiresOwnerAcknowledgement !== true) throw new Error('Media handoff projection crossed its draft-only authority boundary.');
    mediaHandoffs.listing = listing; mediaHandoffs.readiness = readiness;
    renderMediaOwners(); renderMediaHandoffList();
    const reachable = (readiness.results || []).filter(item => item.reachable).length;
    status.className = 'status-dot'; status.textContent = `${formatNumber(listing.count)} draft handoff${listing.count === 1 ? '' : 's'} · ${formatNumber(reachable)}/3 owners reachable`;
    $('#media-handoffs-receipt').textContent = `${listing.listDigest} · reachability is not generation proof · explicit owner acknowledgement required for cancellation`;
    if (showToast) toast('Media handoff ledger refreshed from exact owner records.');
  } catch (error) {
    status.className = 'status-dot amber'; status.textContent = 'Media handoffs unavailable';
    $('#media-handoff-list').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    toast(error.message, {assertive:true});
  }
}

async function verifyMediaHandoff(handoffId) {
  try {
    const replay = await api(`/v1/projects/${state.projectId}/media-handoffs/${encodeURIComponent(handoffId)}/replay`, {cache:'no-store'});
    if (!replay.ok) throw new Error('Media handoff replay found a digest or event-chain mismatch.');
    toast(`Media handoff replay verified · ${formatNumber(replay.checkedEventCount)} append-only events.`);
  } catch (error) { toast(error.message, {assertive:true}); }
}

async function recoverMediaHandoffs() {
  const button = $('#media-handoffs-recover'); const label = button.textContent; button.disabled = true; button.textContent = 'Verifying…';
  try {
    const report = await api(`/v1/projects/${state.projectId}/media-handoffs/recover`, {method:'POST', body:'{}'});
    if (!report.ok || report.databaseRowsChanged !== 0) throw new Error('Media handoff recovery did not remain a read-only replay.');
    toast(`Media handoff recovery verified · ${formatNumber(report.handoffCount)} handoffs · zero rows changed.`);
    await loadMediaHandoffs();
  } catch (error) { toast(error.message, {assertive:true}); }
  finally { button.disabled = false; button.textContent = label; }
}

function bindMediaHandoffs() {
  $('#media-handoffs-refresh')?.addEventListener('click', () => loadMediaHandoffs(true));
  $('#media-handoffs-recover')?.addEventListener('click', recoverMediaHandoffs);
  $('[data-view="storyboard"]')?.addEventListener('click', () => loadMediaHandoffs());
}

window.loadMediaHandoffs = loadMediaHandoffs;
document.addEventListener('DOMContentLoaded', bindMediaHandoffs);
