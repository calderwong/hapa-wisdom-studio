const memoryExperience = {
  overview:null, phaseId:null, episodeId:null, occurrences:[], filtered:[], selectedWitnessId:null,
  rowHeight:70, overscan:5,
};

function memoryPhase(){return memoryExperience.overview?.phases?.find(item=>item.phaseId===memoryExperience.phaseId)||null;}
function memoryEpisode(){return memoryPhase()?.episodes?.find(item=>item.episodeId===memoryExperience.episodeId)||null;}
function memoryLabel(value){return String(value||'unknown').replaceAll('-',' ');}

function renderMemorySummary(){
  const overview=memoryExperience.overview; const root=overview?.root||{};
  const providers=(overview?.providerCoverage||[]).map(item=>`<article class="memory-coverage-card"><span class="kicker">${esc(item.provider)} PROVIDER</span><strong>${formatNumber(item.actualMessageCount)} actual turns</strong><small>${formatNumber(item.importCount)} import phases · ${formatNumber(item.toolCallCount)} tool calls · ${formatNumber(item.toolResultCount)} tool results · ${formatNumber(item.attachmentReferenceCount)} attachment refs · ${formatNumber(item.credentialRedactionCount)} redactions</small></article>`).join('');
  const levels=(overview?.memoryLevels||[]).map(item=>`<span>${esc(memoryLabel(item.level))} · ${formatNumber(item.count)}</span>`).join('');
  const rgb=(overview?.rgbCoverage||[]).map(item=>`${esc(item.role)} ${esc(item.outcome)} ${formatNumber(item.count)}`).join(' · ')||'No sealed RGB receipts yet';
  $('#memory-experience-summary').innerHTML=`<article class="memory-coverage-card"><span class="kicker">MEMORY ROOT</span><strong>${formatNumber(root.occurrenceCount)} exact occurrences</strong><small>${formatNumber(root.phaseCount)} append-only phases · bounded episodes of ${formatNumber(root.episodeSize)} · ${esc(rgb)}</small><div class="memory-levels">${levels}</div></article>${providers||'<article class="memory-coverage-card"><span class="kicker">PROVIDER COVERAGE</span><strong>No imports yet</strong><small>Use the authenticated CLI or durable memory-import job to add a consented source.</small></article>'}`;
}

function renderMemorySelectors(){
  const phases=memoryExperience.overview?.phases||[]; const phaseSelect=$('#memory-phase-select');
  phaseSelect.innerHTML=phases.length?phases.map(item=>`<option value="${esc(item.phaseId)}">${esc(item.provider)} · ${esc(item.nativeConversationId)} · ${formatNumber(item.witnessCount)} source witnesses${item.legacyOccurrenceFallbackCount?` · ${formatNumber(item.legacyOccurrenceFallbackCount)} legacy provenance`:''}</option>`).join(''):'<option value="">No imports available</option>';
  if(!phases.some(item=>item.phaseId===memoryExperience.phaseId))memoryExperience.phaseId=phases[0]?.phaseId||null;
  if(memoryExperience.phaseId)phaseSelect.value=memoryExperience.phaseId;
  const episodes=memoryPhase()?.episodes||[]; const episodeSelect=$('#memory-episode-select');
  episodeSelect.innerHTML=episodes.length?episodes.map(item=>`<option value="${esc(item.episodeId)}">Episode ${formatNumber(item.ordinal)} · source rows ${formatNumber(item.offset+1)}–${formatNumber(item.offset+item.limit)}</option>`).join(''):'<option value="">No episodes available</option>';
  if(!episodes.some(item=>item.episodeId===memoryExperience.episodeId))memoryExperience.episodeId=episodes[0]?.episodeId||null;
  if(memoryExperience.episodeId)episodeSelect.value=memoryExperience.episodeId;
  const phase=memoryPhase(); const episode=memoryEpisode(); const path=$('#memory-zoom-path');
  const buttons=$$('button',path); buttons[1].disabled=!phase; buttons[1].textContent=phase?`${phase.provider} · ${phase.nativeConversationId}`:'Choose phase';
  buttons[2].disabled=!episode; buttons[2].textContent=episode?`Episode ${episode.ordinal}`:'Choose episode';
}

function renderMemorySideways(){
  const sideways=memoryExperience.overview?.sideways||{};
  const list=(items,kind,empty)=>items?.length?`<ul>${items.map(item=>{
    if(kind==='decision')return `<li><button type="button" data-memory-sideways="cards"><strong>${esc(memoryLabel(item.decision))}</strong><small>${esc(item.candidateId)} · ${esc(item.decidedAt)}</small></button></li>`;
    if(kind==='case')return `<li><button type="button" data-memory-sideways="cards"><strong>${esc(item.cardId)} · ${esc(memoryLabel(item.caseType))}</strong><small>${esc(item.caseId)} · ${esc(item.truthStatus)}</small></button></li>`;
    return `<li><button type="button" data-memory-sideways="story"><strong>${esc(item.characterInstanceId)}</strong><small>${esc(item.realm)} · ${esc(item.timeline||'no timeline')} · ${esc(item.stateId)}</small></button></li>`;
  }).join('')}</ul>`:`<p class="fine-print">${esc(empty)}</p>`;
  $('#memory-sideways-grid').innerHTML=`<article class="memory-sideways-column"><h4>Human decisions</h4>${list(sideways.decisions,'decision','No Wisdom-candidate decisions recorded.')}</article><article class="memory-sideways-column"><h4>Card cases</h4>${list(sideways.cases,'case','No governed Card cases recorded.')}</article><article class="memory-sideways-column"><h4>Character memory</h4>${list(sideways.characterMemory,'character','No structured perspective states recorded.')}</article>`;
  $$('[data-memory-sideways]').forEach(button=>button.addEventListener('click',()=>{const target=button.dataset.memorySideways==='story'?'story':'council';$(`[data-view="${target}"]`)?.click();}));
}

function filterMemoryEvents(){
  const query=$('#memory-event-filter').value.trim().toLowerCase();
  memoryExperience.filtered=query?memoryExperience.occurrences.filter(item=>[item.occurrenceId,item.nativeEventId,item.role,item.eventType,item.parentNativeEventId].some(value=>String(value||'').toLowerCase().includes(query))):[...memoryExperience.occurrences];
  $('#memory-event-viewport').scrollTop=0; renderMemoryVirtualRows();
}

function renderMemoryVirtualRows(){
  const viewport=$('#memory-event-viewport'); const rows=$('#memory-event-rows'); const items=memoryExperience.filtered;
  if(!items.length){rows.innerHTML='<tr><td colspan="4"><div class="empty-state">No exact occurrences match this loaded episode.</div></td></tr>';return;}
  const visible=Math.ceil(viewport.clientHeight/memoryExperience.rowHeight); const start=Math.max(0,Math.floor(viewport.scrollTop/memoryExperience.rowHeight)-memoryExperience.overscan); const end=Math.min(items.length,start+visible+memoryExperience.overscan*2);
  const top=start*memoryExperience.rowHeight; const bottom=(items.length-end)*memoryExperience.rowHeight;
  const spacer=height=>height?`<tr class="memory-virtual-spacer" aria-hidden="true" style="--memory-spacer-height:${height}px"><td colspan="4"></td></tr>`:'';
  rows.innerHTML=spacer(top)+items.slice(start,end).map(item=>{const witnessId=item.witness?.witnessId||item.occurrenceId;return `<tr><td><button type="button" class="memory-source-open" data-memory-witness="${esc(witnessId)}" aria-current="${witnessId===memoryExperience.selectedWitnessId}"><b>#${formatNumber(item.sourceOrder)} · ${esc(item.nativeEventId)}</b><small>${esc(item.occurrenceId)} · source line ${formatNumber(item.witness?.sourceLine)}</small></button></td><td><strong>${esc(item.role)}</strong><br><small>${esc(memoryLabel(item.eventType))}${item.parentNativeEventId?`<br>parent ${esc(item.parentNativeEventId)}`:''}</small></td><td>${esc(item.sourceTime||'Unknown source time')}</td><td>${esc(item.ingestedAt||'Unknown ingestion time')}</td></tr>`;}).join('')+spacer(bottom);
  $$('.memory-source-open',rows).forEach(button=>{button.addEventListener('click',()=>openMemoryOccurrence(button.dataset.memoryWitness));button.addEventListener('keydown',event=>{if(!['ArrowDown','ArrowUp'].includes(event.key))return;event.preventDefault();const index=items.findIndex(item=>(item.witness?.witnessId||item.occurrenceId)===button.dataset.memoryWitness);const next=items[index+(event.key==='ArrowDown'?1:-1)];if(next){const nextTop=items.indexOf(next)*memoryExperience.rowHeight;const nextWitness=next.witness?.witnessId||next.occurrenceId;viewport.scrollTop=Math.max(0,nextTop-memoryExperience.rowHeight);renderMemoryVirtualRows();window.requestAnimationFrame(()=>$(`[data-memory-witness="${CSS.escape(nextWitness)}"]`)?.focus());}});});
}

function openMemoryOccurrence(witnessId){
  const item=memoryExperience.occurrences.find(value=>(value.witness?.witnessId||value.occurrenceId)===witnessId);
  if(!item){toast('Exact source witness is not loaded.');return;}
  memoryExperience.selectedWitnessId=witnessId; renderMemoryVirtualRows();
  $('#memory-zoom-source').textContent=`#${formatNumber(item.sourceOrder)} · ${item.nativeEventId}`;
  const binding=item.witness?.representationBinding||'unknown'; const exact=binding==='witness-bound';
  $('#memory-source-detail').innerHTML=`<span class="truth-label">${exact?'EXACT WITNESS-BOUND':'LEGACY OCCURRENCE-BOUND'} NORMALIZED SOURCE · LOCAL PRIVATE</span><h3>${esc(item.role)} · ${esc(memoryLabel(item.eventType))}</h3>${exact?'':'<p class="memory-binding-warning">This import predates witness-to-representation links. The immutable occurrence record is shown; an exact historical representation binding cannot be claimed.</p>'}<pre>${esc(item.representation?.text||'')}</pre><dl class="memory-source-meta"><div><dt>Occurrence</dt><dd>${esc(item.occurrenceId)}</dd></div><div><dt>Witness</dt><dd>${esc(item.witness?.witnessId)} · source line ${formatNumber(item.witness?.sourceLine)}</dd></div><div><dt>Representation binding</dt><dd>${esc(memoryLabel(binding))}</dd></div><div><dt>Source order</dt><dd>${formatNumber(item.sourceOrder)} · adjacency only</dd></div><div><dt>Source time</dt><dd>${esc(item.sourceTime||'unknown')}</dd></div><div><dt>Ingested</dt><dd>${esc(item.ingestedAt||'unknown')}</dd></div><div><dt>Parent event</dt><dd>${esc(item.parentNativeEventId||'none recorded')}</dd></div><div><dt>Realm</dt><dd>${esc(item.realm)}</dd></div><div><dt>Timeline</dt><dd>${esc(item.timeline||'none recorded')}</dd></div><div><dt>Authority</dt><dd>${esc(item.authorityScope)}</dd></div><div><dt>Text digest</dt><dd>${esc(item.representation?.textDigest)}</dd></div><div><dt>Witness representation digest</dt><dd>${esc(item.witness?.representationRecordDigest||'not available for legacy import')}</dd></div></dl>`;
  focusSoon($('#memory-source-detail'));
}

async function loadMemoryEpisode(){
  const phase=memoryPhase(); const episode=memoryEpisode();
  if(!phase||!episode){memoryExperience.occurrences=[];memoryExperience.filtered=[];renderMemoryVirtualRows();return;}
  $('#memory-experience-status').textContent='Loading bounded episode…';
  const data=await api(`/v1/memory/imports/${encodeURIComponent(phase.phaseId)}/occurrences?offset=${episode.offset}&limit=${episode.limit}`);
  memoryExperience.occurrences=data.items||[]; memoryExperience.selectedWitnessId=null; filterMemoryEvents();
  $('#memory-chronology-note').textContent=`Loaded ${formatNumber(data.items?.length)} of ${formatNumber(data.total)} source witnesses · ${formatNumber(data.exactRepresentationCount)} exact representation bindings · ${formatNumber(data.legacyFallbackCount)} legacy occurrence bindings. Source time and ingestion time remain separate; parent references are causal only when the source recorded them.`;
  $('#memory-experience-status').className='status-dot'; $('#memory-experience-status').textContent='Read-only · no model call';
}

async function loadMemoryExperience(){
  try{
    $('#memory-experience-status').className='status-dot amber'; $('#memory-experience-status').textContent='Loading memory custody…';
    memoryExperience.overview=await api('/v1/memory/experience-overview');
    if(memoryExperience.overview.authority?.modelInvocationPerformed!==false)throw new Error('Memory overview crossed its no-model boundary.');
    renderMemorySummary(); renderMemorySelectors(); renderMemorySideways(); await loadMemoryEpisode();
  }catch(error){$('#memory-experience-status').className='status-dot amber';$('#memory-experience-status').textContent='Memory unavailable';$('#memory-experience-summary').innerHTML=`<div class="empty-state">${esc(error.message)}</div>`;toast(error.message);}
}

function bindMemoryExperience(){
  $('#memory-experience-refresh').addEventListener('click',loadMemoryExperience);
  $('#memory-phase-select').addEventListener('change',async event=>{memoryExperience.phaseId=event.target.value;memoryExperience.episodeId=null;renderMemorySelectors();await loadMemoryEpisode();});
  $('#memory-episode-select').addEventListener('change',async event=>{memoryExperience.episodeId=event.target.value;renderMemorySelectors();await loadMemoryEpisode();});
  $('#memory-event-filter').addEventListener('input',filterMemoryEvents);
  $('#memory-event-viewport').addEventListener('scroll',renderMemoryVirtualRows,{passive:true});
  $('#memory-zoom-path').addEventListener('click',event=>{const target=event.target.closest('[data-memory-zoom]');if(!target)return;if(target.dataset.memoryZoom==='root')$('#memory-phase-select').focus();else if(target.dataset.memoryZoom==='phase')$('#memory-phase-select').focus();else $('#memory-episode-select').focus();});
}

window.loadMemoryExperience=loadMemoryExperience;
document.addEventListener('DOMContentLoaded',bindMemoryExperience);
