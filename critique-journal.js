/* The native Experience view uses the same authenticated /v1 writer as the CLI. */
const critiqueState = {project:null, projection:null, card:null, finding:null, detail:null, pending:null, load:0};
const critiquePretty = value => typeof value === 'string' ? value : JSON.stringify(value, null, 2);
const critiqueRoot = () => `/v1/projects/${encodeURIComponent(critiqueState.project)}/critique-journal`;
const critiqueLink = (card, event='') => `#${location.hash.startsWith('#journal/')?'journal':'critique'}/${encodeURIComponent(critiqueState.project)}/${encodeURIComponent(card)}/${encodeURIComponent(event)}`;
const critiqueStatus = message => { $('#critique-status').textContent = message; };
function critiqueParts() {
  const parts = location.hash.slice(1).split('/');
  try { return ['critique','journal'].includes(parts[0]) ? parts.slice(1).map(decodeURIComponent) : []; } catch { return []; }
}
async function loadCritiqueProjects() {
  try {
    const data = await api('/v1/projects');
    const picker = $('#critique-project');
    picker.innerHTML = '<option value="">Choose a project</option>' + data.items.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
    const linked = critiqueParts();
    const chosen = linked[0] || critiqueState.project || state.projectId;
    if (data.items.some(p=>p.id===chosen)) { picker.value = chosen; critiqueState.project = chosen; await loadCritiqueJournal(); }
  } catch(error) { critiqueStatus(`Journal unavailable: ${error.message}`); }
}
async function loadCritiqueJournal() {
  const token = ++critiqueState.load;
  critiqueState.projection = null; critiqueState.detail = null; critiqueState.pending = null;
  $('#critique-list').innerHTML = ''; $('#critique-detail').innerHTML = '<p>Loading Card history…</p>';
  $('#critique-summary').innerHTML = ''; $('#critique-outstanding').innerHTML = '';
  if (!critiqueState.project) { critiqueStatus('Choose a project.'); return; }
  critiqueStatus('Loading immutable findings and response links…');
  try {
    const result = await api(critiqueRoot(), {cache:'no-store'});
    if (token !== critiqueState.load) return;
    critiqueState.projection = result;
    const s = result.summary;
    $('#critique-summary').innerHTML = [[s.pinnedCards,'pinned Cards'],[s.assessedCards,'assessed Cards'],[s.missingAssessments,'missing assessments'],[s.responses,'responses'],[s.humanDecisions,'human decisions'],[s.reassessments,'reassessments'],[s.outstandingFindings,'outstanding findings']].map(([n,label])=>`<span><b>${n}</b> ${label}</span>`).join('');
    $('#critique-outstanding').innerHTML = result.outstanding.map(o=>`<p><a href="${esc(critiqueLink(o.cardId,o.findingEventId))}">${esc(o.cardId)} · ${esc(o.findingEventId)}</a> — ${o.missingResponse?'response missing; ':''}${o.missingHumanDecision?'human decision pending':''}</p>`).join('') || '<p>No outstanding findings recorded.</p>';
    renderCritiqueCards();
    critiqueStatus(`${s.assessedCards}/${s.pinnedCards} Cards assessed · stored assessments are external judgments; success tests remain prospective until reassessed.`);
    const linked = critiqueParts();
    const selected = linked[0] === critiqueState.project ? linked[1] : critiqueState.card;
    if (selected && result.items.some(i=>i.cardId===selected)) await openCritiqueCard(selected, linked[2]);
    else $('#critique-detail').innerHTML = '<p>Select a Card to inspect the source snapshot and public rationale.</p>';
  } catch(error) { if(token===critiqueState.load) { critiqueStatus(`Journal unavailable: ${error.message}`); $('#critique-detail').textContent = error.message; } }
}
function renderCritiqueCards() {
  const search = $('#critique-search').value.toLowerCase(), status = $('#critique-filter').value;
  const items = (critiqueState.projection?.items || []).filter(i=>(!status || i.status===status) && `${i.cardId} ${i.name} ${critiquePretty(i.diagnosis || '')}`.toLowerCase().includes(search));
  $('#critique-list').innerHTML = items.map(i=>`<button type="button" data-critique-card="${esc(i.cardId)}" aria-pressed="${i.cardId===critiqueState.card}"><b>${esc(i.cardId)} · ${esc(i.name)}</b><small>${esc(i.deck)} · ${esc(i.status)}${i.priority===null?'':` · priority ${i.priority}`}</small></button>`).join('') || '<p>No Cards match this filter.</p>';
  $$('#critique-list button').forEach(b=>b.addEventListener('click',()=>{ location.hash = critiqueLink(b.dataset.critiqueCard); }));
}
async function openCritiqueCard(card, finding) {
  const token = ++critiqueState.load;
  critiqueState.card = card; critiqueState.detail = null; critiqueState.pending = null;
  renderCritiqueCards(); $('#critique-detail').textContent = 'Loading full Card snapshot and findings…';
  try {
    const detail = await api(`${critiqueRoot()}/cards/${encodeURIComponent(card)}`, {cache:'no-store'});
    if(token!==critiqueState.load) return;
    critiqueState.detail = detail;
    const findings = detail.history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind));
    critiqueState.finding = findings.find(e=>e.eventId===finding)?.eventId || findings.at(-1)?.eventId || null;
    renderCritiqueDetail();
  } catch(error) { if(token===critiqueState.load) $('#critique-detail').textContent = `History unavailable: ${error.message}`; }
}
function renderCritiqueDetail() {
  const detail = critiqueState.detail, history = detail.history;
  const findings = history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind));
  const finding = findings.find(e=>e.eventId===critiqueState.finding);
  const pinned = detail.cardSnapshots?.find(s=>s.catalogEventId===finding?.data.catalogEventId) || detail;
  let html = `<h4>${esc(detail.cardId)} · ${esc(pinned.cardSnapshot.name)}</h4><p>Source revision ${esc(pinned.cardSnapshot.revision.revisionId)} · snapshot ${esc(pinned.cardSnapshotDigest)}</p><details><summary>Full source Card, contract, citations and provenance</summary><pre>${esc(critiquePretty(pinned.cardSnapshot))}</pre></details>`;
  if (finding) {
    const d = finding.data;
    html += `<label>Assessment revision<select id="critique-finding-select">${findings.map(e=>`<option value="${esc(e.eventId)}" ${e.eventId===finding.eventId?'selected':''}>#${e.sequence} · ${esc(e.kind)} · ${esc(e.data.runId)}</option>`).join('')}</select></label><p><a href="${esc(critiqueLink(detail.cardId,finding.eventId))}">Stable finding link</a> · ${esc(finding.recordedAt)} · ${esc(d.reportedActor.label)} (${esc(d.reportedActor.verification)})</p><p>Manuscript ${esc(d.manuscriptSha256)} · contract ${esc(d.outputContractDigest)}</p>`;
    html += Object.entries(d.outputs).map(([name,value])=>`<div class="critique-output"><b>${esc(name)}</b><pre>${esc(critiquePretty(value))}</pre></div>`).join('');
    html += `<details><summary>Full critique vector: evidence, scores, strengths, gaps, conflicts, uncertainty, guardrails and dependencies</summary><pre>${esc(critiquePretty(d.vector))}</pre></details><details><summary>Exact imported assessment and receipt</summary><pre>${esc(critiquePretty(finding))}</pre></details>`;
    html += `<form id="critique-response-form"><h4>Add your response</h4><p>This response will append as the authenticated human operator. An accept, reject or defer decision records your choice about this finding.</p><label>Response summary<textarea name="summary" required maxlength="20000"></textarea></label><label>Public rationale<textarea name="rationale" required maxlength="20000"></textarea></label><label>Decision<select name="decision"><option value="">Response only; decision pending</option><option value="accept">Accept proposed action</option><option value="reject">Reject proposed action</option><option value="defer">Defer proposed action</option></select></label><label>Append a correction to<select name="supersedesEventId"><option value="">New response</option>${history.filter(e=>e.kind==='response-added' && e.data.findingEventId===finding.eventId).map(e=>`<option value="${esc(e.eventId)}">#${e.sequence} · ${esc(e.data.summary.slice(0,120))}</option>`).join('')}</select></label><button type="submit">Append response and chosen decision</button><p id="critique-response-status" role="status" aria-live="polite"></p></form>`;
  } else html += '<p>Assessment missing. This Card is pinned for coverage; it has no literary judgment or passing claim.</p>';
  html += '<h4>Recoverable history</h4>' + history.map(e=>`<article class="critique-history"><b>#${e.sequence} · ${esc(e.kind)}</b><p>${esc(e.actorId)} · ${esc(e.recordedAt)} · ${esc(e.data.summary || '')}</p><details><summary>Full immutable event and links</summary><pre>${esc(critiquePretty(e))}</pre></details></article>`).join('');
  html += detail.manuscripts.map(e=>`<details><summary>Manuscript snapshot ${esc(e.data.revisionLabel)} · ${esc(e.data.sha256)}</summary><pre>${esc(e.data.content)}</pre></details>`).join('');
  html += detail.diffs.map(d=>`<details><summary>Revision diff and exact passage pairs · ${esc(d.eventId)}</summary><pre>${esc(d.diff)}</pre><pre>${esc(critiquePretty(d.passages))}</pre></details>`).join('');
  $('#critique-detail').innerHTML = html;
  $('#critique-finding-select')?.addEventListener('change',e=>{ location.hash=critiqueLink(detail.cardId,e.target.value); });
  $('#critique-response-form')?.addEventListener('submit',appendCritiqueResponse);
}
async function critiqueEventId(key) {
  const bytes = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(JSON.stringify({key,project:critiqueState.project})));
  return 'critique-' + [...new Uint8Array(bytes)].map(b=>b.toString(16).padStart(2,'0')).join('').slice(0,32);
}
async function appendCritiqueResponse(event) {
  event.preventDefault();
  const form = event.currentTarget, button = form.querySelector('button'), status = $('#critique-response-status');
  const data = {findingEventId:critiqueState.finding, summary:form.elements.summary.value, rationale:form.elements.rationale.value, supersedesEventId:form.elements.supersedesEventId.value || null};
  const choice = form.elements.decision.value;
  const fingerprint = JSON.stringify({data,choice});
  button.disabled = true; status.textContent = 'Appending immutable response…';
  try {
    if (!critiqueState.pending || critiqueState.pending.fingerprint !== fingerprint) {
      const key = `response-${crypto.randomUUID()}`;
      const commands = [{schemaVersion:'hapa.critique-journal-command.v1',kind:'response-added',idempotencyKey:key,data}];
      if(choice) commands.push({schemaVersion:'hapa.critique-journal-command.v1',kind:'decision-recorded',idempotencyKey:`decision-${key}`,data:{...data,supersedesEventId:null,decision:choice,responseEventId:await critiqueEventId(key)}});
      critiqueState.pending = {fingerprint,commands};
    }
    const result = await api(critiqueRoot(), {method:'POST',body:JSON.stringify({commands:critiqueState.pending.commands})});
    if(result.ok !== true) throw new Error('Append was not confirmed.');
    const selected = critiqueState.finding;
    await loadCritiqueJournal(); await openCritiqueCard(critiqueState.card,selected);
    critiqueStatus(`Response saved · ${result.appended} events appended, ${result.deduplicated} deduplicated.`);
  } catch(error) { status.textContent = `Append not confirmed: ${error.message}. Your text is retained; retry uses the same idempotency keys.`; }
  finally { button.disabled = false; }
}
async function routeCritiqueLink() {
  const [project,card,finding] = critiqueParts();
  if(!project) return;
  if(typeof openStoryReviewCritique==='function'&&await openStoryReviewCritique(project,card,finding))return;
  $('[data-view="lineage"]')?.click();
  if(critiqueState.project!==project) { critiqueState.project=project; $('#critique-project').value=project; await loadCritiqueJournal(); }
  else if(card) await openCritiqueCard(card,finding);
  scrollToElement($('#critique-journal'),'start');
}
document.addEventListener('DOMContentLoaded',async()=>{
  $('#critique-project').addEventListener('change',async e=>{ critiqueState.project=e.target.value; critiqueState.card=null; await loadCritiqueJournal(); });
  $('#critique-search').addEventListener('input',renderCritiqueCards);
  $('#critique-filter').addEventListener('change',renderCritiqueCards);
  $('#critique-refresh').addEventListener('click',loadCritiqueProjects);
  $('#critique-replay').addEventListener('click',async()=>{
    if(!critiqueState.project) return;
    const button = $('#critique-replay'); button.disabled=true; critiqueStatus('Verifying immutable event digests, source bindings and response links…');
    try { const result=await api(`${critiqueRoot()}/replay`,{cache:'no-store'}); critiqueStatus(result.ok ? `${result.eventCount} events replayed and verified.` : `Replay found invalid events: ${result.failures.join(', ')}`); }
    catch(error) { critiqueStatus(`Replay unavailable: ${error.message}`); } finally {button.disabled=false;}
  });
  if(critiqueParts().length&&typeof openStoryReviewCritique==='function'&&await openStoryReviewCritique(...critiqueParts()))return;
  await loadCritiqueProjects(); await routeCritiqueLink();
});
window.addEventListener('hashchange',routeCritiqueLink);
