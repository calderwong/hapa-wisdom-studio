(function avatarCouncilModule() {
  const councilEsc = value => typeof esc === 'function'
    ? esc(value)
    : String(value ?? '').replace(/[&<>'"]/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[character]));
  const number = value => typeof formatNumber === 'function' ? formatNumber(value) : String(Number(value || 0));
  const statusLabel = value => String(value || 'unknown').replaceAll('-', ' ');
  const dissentValue = value => value === null || value === undefined
    ? '—'
    : typeof value === 'object' ? JSON.stringify(value) : String(value);

  function sealedResultHtml(seat) {
    const result = seat.sealedResult?.result;
    if (!result) return '';
    const action = result.action || {};
    return `<div class="avatar-council-result"><strong>${councilEsc(result.diagnosis || 'Sealed result')}</strong><br>${councilEsc(action.summary || 'No bounded action summary.')}<br><small>Score ${councilEsc(result.score?.value ?? '—')} · confidence ${councilEsc(result.confidence ?? '—')} · seal ${councilEsc(seat.sealedResult.responseDigest)}</small></div>`;
  }

  function seatHtml(seat) {
    const participation = seat.participant?.avatarParticipation || 'not-invoked';
    const failed = seat.failure || ['failed', 'cancelled', 'timed-out'].includes(seat.status);
    const className = participation === 'verified-executed' ? 'is-verified' : failed ? 'is-failed' : '';
    const provider = seat.provider || {};
    const capability = seat.capability || {};
    const seal = seat.independentOutputSeal || {};
    const failure = seat.failure ? `<div class="avatar-council-result avatar-council-failure"><strong>${councilEsc(seat.failure.code)}</strong><br>${councilEsc(seat.failure.message)}</div>` : '';
    return `<article class="avatar-council-seat ${className}"><header><div><b>${councilEsc(seat.participant?.displayName || seat.participant?.actorId || 'Unresolved actor')}</b><small>${councilEsc(seat.participant?.actorId)} · ${councilEsc(seat.participant?.logicalRole)} · Card ${councilEsc(seat.card?.role)}</small><span>${councilEsc(provider.providerId)} / ${councilEsc(provider.modelId)} · ${councilEsc(capability.id)} ${councilEsc(capability.version)}</span></div><em>${councilEsc(statusLabel(seat.status))} · ${councilEsc(statusLabel(participation))}</em></header><span>Duration ${number(seat.durationMs)} ms · Tool Authority ${seat.toolAuthority?.valid ? 'verified' : 'missing/invalid'} · independent seal ${seal.valid ? 'valid' : 'absent/invalid'}</span>${sealedResultHtml(seat)}${failure}</article>`;
  }

  function dissentHtml(council) {
    const dissent = council.dissent || {};
    const dimensions = (dissent.differences || []).map(item => statusLabel(item.dimension)).join(' · ');
    const seats = Object.fromEntries((council.seats || []).map(seat => [seat.seatId, seat]));
    const positionDetails = (dissent.differences || []).map(item => `<div class="avatar-council-difference"><strong>${councilEsc(statusLabel(item.dimension))}</strong>${(item.positions || []).map(position => { const seat = seats[position.seatId] || {}; return `<span>${councilEsc(seat.participant?.displayName || seat.participant?.actorId || position.seatId)} · ${councilEsc(seat.card?.cardId || 'Card')} — ${councilEsc(dissentValue(position.value))}</span>`; }).join('')}</div>`).join('');
    const label = dissent.state === 'complete'
      ? dissent.present ? `${number(dissent.differences?.length)} visible differences` : 'No structural difference detected'
      : 'Partial positions visible · no Council verdict';
    return `<div class="avatar-council-dissent"><b>Dissent · ${councilEsc(label)}</b><span>${councilEsc(dimensions || 'Each completed seat remains separately attributable.')} Human decision required ${dissent.humanDecisionRequired ? 'Yes' : 'No'} · no preference selected · partial results accepted No.</span>${positionDetails}</div>`;
  }

  function councilHtml(council) {
    const completion = council.completion || {};
    const stateClass = council.state === 'completed' ? 'is-completed' : council.state === 'failed' ? 'is-failed' : '';
    const seal = council.seal ? 'Council sealed' : 'No Council seal';
    return `<details class="avatar-council-card ${stateClass}"><summary><div><b>${councilEsc(council.councilId)}</b><small>${number(completion.verifiedExecuted)} of ${number(council.seatCount)} independently verified seats · ${councilEsc(seal)}</small></div><em>${councilEsc(statusLabel(council.state))}</em></summary><div class="avatar-council-seats">${(council.seats || []).map(seatHtml).join('')}</div>${dissentHtml(council)}<p class="avatar-council-authority">Proposal evidence only · accepted-head write No · canon write No · Council external mutation No · ${councilEsc(council.truthStatus)}.</p></details>`;
  }

  async function loadAvatarCouncils() {
    const roster = document.querySelector('#avatar-council-roster');
    const button = document.querySelector('#avatar-council-refresh');
    if (!roster || typeof api !== 'function') return;
    if (button) button.disabled = true;
    try {
      const projectId = typeof state !== 'undefined' ? state.projectId : null;
      const suffix = projectId ? `?projectId=${encodeURIComponent(projectId)}&limit=100` : '?limit=100';
      const result = await api(`/v1/avatar-councils${suffix}`);
      roster.innerHTML = result.items?.length
        ? result.items.map(councilHtml).join('')
        : '<div class="empty-state">No Avatar Council has been recorded. Registry identities, role templates, provider models, and stored bindings are not participation.</div>';
    } catch (error) {
      roster.innerHTML = `<div class="empty-state">${councilEsc(error.message)} No Avatar participation is inferred.</div>`;
    } finally {
      if (button) button.disabled = false;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelector('#avatar-council-refresh')?.addEventListener('click', loadAvatarCouncils);
    window.setTimeout(loadAvatarCouncils, 0);
  });
  window.loadAvatarCouncils = loadAvatarCouncils;
}());
