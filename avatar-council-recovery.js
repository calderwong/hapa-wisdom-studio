(function avatarCouncilRecoveryModule() {
  const recoveryEsc = value => typeof esc === 'function'
    ? esc(value)
    : String(value ?? '').replace(/[&<>'"]/g, character => ({'&':'&amp;','<':'&lt;','>':'&gt;',"'":'&#39;','"':'&quot;'}[character]));
  const label = value => String(value || 'unknown').replaceAll('-', ' ');
  const requireRecovery = (condition, message) => {
    if (!condition) throw new Error(message);
  };
  const recoveryChoices = [
    'preserve-partial-audit-only',
    'wait-for-terminal-seats',
    'request-executor-cancellation-separately',
    'link-existing-replacement-jobs',
    'continue-from-successor',
  ];
  const retryKey = () => `avatar-council-retry-ui-${globalThis.crypto?.randomUUID?.() || `${Date.now()}-${Math.random().toString(16).slice(2)}`}`;

  function verifyProjection(item, expectedCouncilId, expectedProjectId) {
    requireRecovery(item?.schemaVersion === 'hapa.avatar-council-recovery.v1', 'Recovery returned an unsupported contract.');
    requireRecovery(item.councilId === expectedCouncilId, 'Recovery returned a different Council identity.');
    requireRecovery(item.projectId === expectedProjectId, 'Recovery returned a different project identity.');
    requireRecovery(/^[a-f0-9]{64}$/.test(item.projectionDigest || ''), 'Recovery returned an invalid projection identity.');
    requireRecovery(item.experienceMutationPerformed === false, 'Recovery crossed the Card Experience boundary.');
    requireRecovery(item.acceptedHeadMutationPerformed === false, 'Recovery crossed the accepted-head boundary.');
    requireRecovery(item.canonMutationPerformed === false, 'Recovery crossed the canon boundary.');
    requireRecovery(item.storyStateMutationPerformed === false, 'Recovery crossed the Story state boundary.');
    requireRecovery(item.externalMutationPerformed === false, 'Recovery crossed the external-runtime boundary.');
    requireRecovery(Array.isArray(item.choices) && item.choices.length === recoveryChoices.length, 'Recovery returned an incomplete choice set.');
    requireRecovery(item.choices.every((choice, index) => choice?.choice === recoveryChoices[index] && choice.externalMutationPerformed === false), 'Recovery returned an untrusted choice identity.');
    requireRecovery(Array.isArray(item.lineage?.councilIds) && item.lineage.councilIds.includes(expectedCouncilId), 'Recovery lineage omitted the requested Council.');
    requireRecovery(Array.isArray(item.preservedEvidence), 'Recovery omitted preserved attempt evidence.');
    requireRecovery(item.lineage.attemptCount === item.preservedEvidence.length, 'Recovery attempt evidence count does not match its lineage.');
    requireRecovery(item.preservedEvidence.every((evidence, index) => evidence.councilId === item.lineage.councilIds[index]), 'Recovery attempt evidence changed Council order.');
    requireRecovery(Array.isArray(item.incompleteSeatIds), 'Recovery omitted incomplete seat identities.');
    requireRecovery(!item.retryEligible || (item.state === 'retry-eligible' && item.incompleteSeatIds.length > 0 && item.successorCouncilId === null), 'Recovery returned an inconsistent retry authority state.');
    requireRecovery(item.state !== 'successor-created' || typeof item.successorCouncilId === 'string', 'Recovery omitted its successor Council identity.');
    return item;
  }

  function choiceHtml(choice) {
    return `<li class="avatar-council-recovery-choice ${choice.available ? 'is-available' : ''}"><strong>${recoveryEsc(label(choice.choice))}</strong><span>${choice.available ? 'Available' : 'Not available now'} · ${choice.performsWrite ? 'append-only local write' : 'read only'} · external mutation No</span><small>${recoveryEsc(choice.reason)}</small></li>`;
  }

  function evidenceHtml(evidence) {
    const seats = (evidence.seats || []).map(seat => `<span>${recoveryEsc(seat.seatId)} · ${recoveryEsc(label(seat.status))} · ${recoveryEsc(label(seat.avatarParticipation))} · result seal ${seat.resultSealValid ? 'valid' : 'absent/invalid'}</span>`).join('');
    return `<div class="avatar-council-recovery-evidence"><b>${recoveryEsc(evidence.councilId)}</b><small>${recoveryEsc(label(evidence.state))} · ${evidence.councilSealPresent ? 'Council seal preserved' : 'no Council verdict seal'}</small>${seats}</div>`;
  }

  function retryFormHtml(item) {
    if (!item.retryEligible) return '';
    const fields = item.incompleteSeatIds.map((seatId, index) => `<label>Existing replacement job for ${recoveryEsc(seatId)}<input type="text" name="replacement-${index}" data-seat-id="${recoveryEsc(seatId)}" required autocomplete="off" spellcheck="false" placeholder="Already-recorded executor job ID"></label>`).join('');
    return `<form class="avatar-council-recovery-form" data-retry-council="${recoveryEsc(item.councilId)}" data-projection-digest="${recoveryEsc(item.projectionDigest)}"><fieldset><legend>Link exact replacement attempts</legend>${fields}<p>Replacement jobs must already exist and preserve the same Card, Registry actor, capability, Context, mode, and accepted base. This does not launch Hermes.</p><button class="secondary compact" type="submit">Create append-only successor</button></fieldset></form>`;
  }

  function recoveryHtml(item) {
    const pendingControl = item.state === 'materialization-pending'
      ? `<button class="secondary compact" type="button" data-recover-council="${recoveryEsc(item.councilId)}">Finish interrupted local link</button>`
      : '';
    const successor = item.successorCouncilId
      ? `<p class="avatar-council-recovery-successor">Successor ${recoveryEsc(item.successorCouncilId)} is a separate attempt and still requires its own verified seats and Council seal.</p>`
      : '';
    return `<article class="avatar-council-recovery-card" data-recovery-card="${recoveryEsc(item.councilId)}"><header><div><b>${recoveryEsc(item.councilId)}</b><small>${item.lineage.attemptCount} preserved Council attempt${item.lineage.attemptCount === 1 ? '' : 's'} · ${item.incompleteSeatIds.length} incomplete seat${item.incompleteSeatIds.length === 1 ? '' : 's'}</small></div><em>${recoveryEsc(label(item.state))}</em></header><ul>${item.choices.map(choiceHtml).join('')}</ul>${retryFormHtml(item)}${successor}<div class="avatar-council-recovery-actions"><button class="secondary compact" type="button" data-replay-council="${recoveryEsc(item.councilId)}">Verify recovery lineage</button>${pendingControl}</div><details><summary>Preserved attempt evidence</summary><div class="avatar-council-recovery-evidence-list">${item.preservedEvidence.map(evidenceHtml).join('')}</div></details><p class="avatar-council-recovery-authority">Card Experience write No · accepted-head write No · canon write No · Story state write No · external runtime mutation No.</p></article>`;
  }

  async function loadAvatarCouncilRecovery() {
    const roster = document.querySelector('#avatar-council-recovery-roster');
    const refresh = document.querySelector('#avatar-council-recovery-refresh');
    if (!roster || typeof api !== 'function') return;
    if (refresh) refresh.disabled = true;
    roster.innerHTML = '<div class="empty-state">Loading append-only recovery choices…</div>';
    try {
      const projectId = typeof state !== 'undefined' ? state.projectId : null;
      const suffix = projectId ? `?projectId=${encodeURIComponent(projectId)}&limit=100` : '?limit=100';
      const councils = await api(`/v1/avatar-councils${suffix}`);
      requireRecovery(councils?.schemaVersion === 'hapa.avatar-council-list.v1', 'Council list returned an unsupported contract.');
      requireRecovery(councils.projectId === projectId, 'Council list returned a different project identity.');
      const items = await Promise.all((councils.items || []).map(async council => verifyProjection(
        await api(`/v1/avatar-councils/${encodeURIComponent(council.councilId)}/recovery`),
        council.councilId,
        projectId,
      )));
      roster.innerHTML = items.length
        ? items.map(recoveryHtml).join('')
        : '<div class="empty-state">No Council recovery lineage exists. Registry identities and role templates are not Avatar participation.</div>';
    } catch (error) {
      roster.innerHTML = `<div class="empty-state">${recoveryEsc(error.message)} No retry or Avatar participation is inferred.</div>`;
    } finally {
      if (refresh) refresh.disabled = false;
    }
  }

  async function submitRetry(form) {
    const councilId = form.dataset.retryCouncil;
    const projectId = typeof state !== 'undefined' ? state.projectId : null;
    const replacements = [...form.querySelectorAll('input[data-seat-id]')].map(input => ({
      seatId: input.dataset.seatId,
      jobId: input.value.trim(),
    }));
    requireRecovery(replacements.every(item => item.jobId), 'Every incomplete seat requires an existing replacement job ID.');
    const result = await api(`/v1/avatar-councils/${encodeURIComponent(councilId)}/recovery/retry`, {
      method: 'POST',
      body: JSON.stringify({
        schemaVersion: 'hapa.avatar-council-retry-request.v1',
        idempotencyKey: retryKey(),
        expectedParentProjectionDigest: form.dataset.projectionDigest,
        replacements,
      }),
    });
    verifyProjection(result, councilId, projectId);
    if (typeof toast === 'function') toast(`Append-only successor recorded · ${result.successorCouncilId}`);
    await loadAvatarCouncilRecovery();
    if (typeof loadAvatarCouncils === 'function') await loadAvatarCouncils();
  }

  async function verifyLineage(councilId) {
    const result = await api(`/v1/avatar-councils/${encodeURIComponent(councilId)}/recovery/replay`);
    requireRecovery(result?.schemaVersion === 'hapa.avatar-council-recovery-replay.v1', 'Recovery replay returned an unsupported contract.');
    requireRecovery(result.councilId === councilId, 'Recovery replay returned a different Council identity.');
    requireRecovery(result.writePerformed === false && result.externalMutationPerformed === false && result.experienceMutationPerformed === false, 'Recovery replay crossed its read-only boundary.');
    requireRecovery(result.valid === true, 'Recovery lineage verification found an integrity failure.');
    if (typeof toast === 'function') toast(`Recovery lineage verified · ${result.recoveryCommandIds.length} command${result.recoveryCommandIds.length === 1 ? '' : 's'}`);
  }

  async function finishInterruptedLink(councilId) {
    const result = await api(`/v1/avatar-councils/${encodeURIComponent(councilId)}/recovery/recover`, {
      method: 'POST',
      body: '{}',
    });
    requireRecovery(result?.schemaVersion === 'hapa.avatar-council-recovery-run.v1', 'Restart recovery returned an unsupported contract.');
    requireRecovery(result.councilId === councilId, 'Restart recovery returned a different Council identity.');
    requireRecovery(result.appendOnlyRecovery === true && result.externalMutationPerformed === false && result.experienceMutationPerformed === false, 'Restart recovery crossed its local append-only boundary.');
    requireRecovery(result.failedCommands.length === 0, 'Restart recovery could not safely materialize every pending local command.');
    if (typeof toast === 'function') toast(`Local recovery complete · ${result.recoveredCommandIds.length} link${result.recoveredCommandIds.length === 1 ? '' : 's'}`);
    await loadAvatarCouncilRecovery();
    if (typeof loadAvatarCouncils === 'function') await loadAvatarCouncils();
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelector('#avatar-council-recovery-refresh')?.addEventListener('click', loadAvatarCouncilRecovery);
    document.querySelector('#avatar-council-recovery-roster')?.addEventListener('submit', event => {
      const form = event.target.closest('form[data-retry-council]');
      if (!form) return;
      event.preventDefault();
      submitRetry(form).catch(error => typeof toast === 'function' ? toast(error.message, {assertive: true}) : undefined);
    });
    document.querySelector('#avatar-council-recovery-roster')?.addEventListener('click', event => {
      const replay = event.target.closest('[data-replay-council]');
      const recover = event.target.closest('[data-recover-council]');
      if (replay) verifyLineage(replay.dataset.replayCouncil).catch(error => typeof toast === 'function' ? toast(error.message, {assertive: true}) : undefined);
      if (recover) finishInterruptedLink(recover.dataset.recoverCouncil).catch(error => typeof toast === 'function' ? toast(error.message, {assertive: true}) : undefined);
    });
    window.setTimeout(loadAvatarCouncilRecovery, 0);
  });
  window.loadAvatarCouncilRecovery = loadAvatarCouncilRecovery;
}());
