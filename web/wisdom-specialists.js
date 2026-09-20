const wisdomSpecialists = { overview: null };

function renderWisdomSpecialistSummary() {
  const value = wisdomSpecialists.overview;
  const mining = value?.wisdomMining || {};
  const temporal = value?.timelineCanonReview || {};
  const curriculum = value?.curriculumProposal || {};
  $('#wisdom-specialists-summary').innerHTML = [
    ['Mined proposals', mining.proposalCount || 0],
    ['Temporal models', temporal.modelCount || 0],
    ['Conflict tickets', temporal.conflictTicketCount || 0],
    ['Curriculum Cards', curriculum.cardCount || 0],
  ].map(([label, number]) => `<article><span>${esc(label)}</span><strong>${formatNumber(number)}</strong></article>`).join('');
}

function renderWisdomMining() {
  const mining = wisdomSpecialists.overview?.wisdomMining || {};
  const items = mining.proposals || [];
  $('#wisdom-specialists-mining').innerHTML = items.length ? items.map(item => {
    const fields = item.requiredProposalFields || {};
    const gate = item.caseDiversityGate || {};
    return `<article class="wisdom-specialist-card">
      <header><strong>${esc(item.candidateId)}</strong><span class="truth-label ${gate.passed ? '' : 'is-warning'}">${gate.passed ? 'case diversity passed' : 'evidence incomplete'}</span></header>
      <p>${esc(fields.scopedClaim)}</p>
      <dl><div><dt>Activation</dt><dd>${esc(fields.activationConditions)}</dd></div><div><dt>Procedure</dt><dd>${esc(fields.procedure)}</dd></div><div><dt>Bounded advice</dt><dd>${esc(fields.boundedAdvice)}</dd></div><div><dt>Success test</dt><dd>${esc(fields.falsifiableSuccessTest)}</dd></div></dl>
      <small>${formatNumber(fields.confidenceBasis?.supportingCaseCount)} supporting · ${formatNumber(fields.confidenceBasis?.counterexampleCaseCount)} counterexample · ${esc(item.effectiveStatus)}</small>
    </article>`;
  }).join('') : `<div class="empty-state">${esc(mining.status || 'No mined proposal exists for this bounded Card set.')} The Studio will not infer Wisdom from repeated summaries or generated dialogue.</div>`;
}

function renderTimelineCanonReview() {
  const review = wisdomSpecialists.overview?.timelineCanonReview || {};
  const models = review.models || [];
  $('#wisdom-specialists-temporal').innerHTML = `<article class="wisdom-specialist-card">
    <header><strong>${esc(review.status || 'unavailable')}</strong><span class="truth-label">review only · not canon</span></header>
    <p>${esc((review.reviewDimensions || []).join(' · '))}</p>
    ${models.length ? `<ul>${models.map(item => `<li><strong>${esc(item.modelId)} · ${esc(item.revisionId)}</strong><span>${formatNumber(item.openConflictTicketCount)} open / ${formatNumber(item.conflictTicketCount)} tickets · replay ${item.replayDeterministic ? 'stable' : 'failed'}</span></li>`).join('')}</ul>` : '<p class="empty-state">No temporal model has executed for this project. This is reported as not executed, never as a clean canon review.</p>'}
    <small>Canon mutation ${review.authority?.canonMutationPerformed ? 'reported' : 'not performed'} · human promotion ${review.authority?.humanCanonPromotionRequired ? 'required' : 'boundary missing'}</small>
  </article>`;
}

function renderWisdomCurriculum() {
  const curriculum = wisdomSpecialists.overview?.curriculumProposal || {};
  $('#wisdom-specialists-curriculum').innerHTML = `<div class="wisdom-curriculum-meta"><strong>${esc(curriculum.planId || 'No plan')}</strong><span>${esc(curriculum.status || 'unavailable')} · ${esc(curriculum.realm || '')}</span></div><ol>${(curriculum.stages || []).map(stage => `<li><span>${formatNumber(stage.ordinal)}</span><div><strong>${esc(stage.cardId)} · ${esc(stage.cardName)}</strong><small>${esc(stage.trackName)} / ${esc(stage.familyName)} · exact revision ${esc(stage.cardRevisionId)}</small><p>${esc(stage.learningQuestion)}</p><details><summary>Exercise contract</summary><p><b>Activate:</b> ${esc(stage.activationConditions)}</p><p><b>Exercise:</b> ${esc(stage.boundedExercise)}</p><p><b>Preserve:</b> ${esc(stage.preserveInstruction)}</p><p><b>Success:</b> ${esc(stage.successTest)}</p></details></div></li>`).join('')}</ol>`;
}

function renderWisdomSpecialists() {
  renderWisdomSpecialistSummary();
  renderWisdomMining();
  renderTimelineCanonReview();
  renderWisdomCurriculum();
  const value = wisdomSpecialists.overview;
  $('#wisdom-specialists-receipt').textContent = value ? `Projection ${value.projectionDigest} · recovery ${value.recovery?.recoveryDigest} · ${value.recovery?.databaseRowsChanged || 0} database rows changed · human promotion remains required` : '';
}

async function loadWisdomSpecialists(showToast = false) {
  const status = $('#wisdom-specialists-status');
  try {
    status.className = 'status-dot amber'; status.textContent = 'Loading exact owner records…';
    const query = state.projectId ? `?projectId=${encodeURIComponent(state.projectId)}` : '';
    const value = await api(`/v1/memory/wisdom-specialists${query}`);
    const boundary = value.authority || {};
    if (boundary.sourceMutationPerformed !== false || boundary.catalogMutationPerformed !== false || boundary.canonMutationPerformed !== false || boundary.acceptedHeadMutationPerformed !== false || boundary.humanPromotionRequired !== true) throw new Error('Wisdom specialist workbench crossed its proposal boundary.');
    wisdomSpecialists.overview = value; renderWisdomSpecialists();
    status.className = 'status-dot'; status.textContent = 'Exact owner projection · proposal only';
    if (showToast) toast('Wisdom specialist evidence refreshed without source mutation.');
  } catch (error) {
    status.className = 'status-dot amber'; status.textContent = 'Wisdom specialists unavailable';
    $('#wisdom-specialists-mining').innerHTML = `<div class="empty-state">${esc(error.message)}</div>`;
    toast(error.message, {assertive:true});
  }
}

async function verifyWisdomSpecialists() {
  const before = wisdomSpecialists.overview?.projectionDigest;
  await loadWisdomSpecialists();
  const after = wisdomSpecialists.overview?.projectionDigest;
  if (!before || before !== after) return toast('Specialist replay failed: projection digest changed.', {assertive:true});
  toast('Specialist replay verified from the same exact owner records.');
}

function bindWisdomSpecialists() {
  $('#wisdom-specialists-refresh').addEventListener('click', () => loadWisdomSpecialists(true));
  $('#wisdom-specialists-verify').addEventListener('click', verifyWisdomSpecialists);
  $('[data-view="cards"]').addEventListener('click', () => loadWisdomSpecialists());
}

window.loadWisdomSpecialists = loadWisdomSpecialists;
document.addEventListener('DOMContentLoaded', bindWisdomSpecialists);
