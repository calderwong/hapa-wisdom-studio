const memoryInspector={overview:null,lens:'actual',selected:null};

function inspectorWords(value){return String(value??'unknown').replaceAll('-',' ');}
function inspectorItems(){
  const lenses=memoryInspector.overview?.lenses||{};
  if(memoryInspector.lens==='actual')return [{artifactId:'memory-actual-root',lens:'actual',summary:`${formatNumber(lenses.actual?.sourceOccurrenceCount)} immutable recorded occurrences`,status:'recorded-source',claimPolicy:lenses.actual?.claimPolicy}];
  return Array.isArray(lenses[memoryInspector.lens])?lenses[memoryInspector.lens]:[];
}
function inspectorId(item){return item?.artifactId||item?.stateId||item?.revisionId||item?.nodeId||'';}
function inspectorTargetType(item){return memoryInspector.lens==='perspective'?'structured-state':memoryInspector.lens;}
function inspectorListLabel(item){
  if(item.lens)return `${String(item.lens).toUpperCase()} · ${item.status||'candidate'}`;
  return `${item.perspective?.characterInstanceId||'Perspective'} · ${item.status||'candidate'}`;
}
function inspectorListSummary(item){return item.summary||item.claimPolicy||item.perspective?.knowledgeCutoff||'No summary stored.';}
function inspectorList(){
  const node=$('#memory-inspector-records'); const items=inspectorItems();
  if(!items.length){node.innerHTML=`<div class="empty-state">No ${esc(memoryInspector.lens)} records exist in the authoritative stores.</div>`;memoryInspector.selected=null;renderInspectorDetail();return;}
  if(!items.some(item=>inspectorId(item)===inspectorId(memoryInspector.selected||{})))memoryInspector.selected=items[0];
  node.innerHTML=items.map(item=>`<button type="button" data-inspector-record="${esc(inspectorId(item))}" aria-current="${inspectorId(item)===inspectorId(memoryInspector.selected)}"><strong>${esc(inspectorListLabel(item))}</strong><small>${esc(inspectorId(item))}</small><span>${esc(inspectorListSummary(item))}</span></button>`).join('');
  $$('[data-inspector-record]',node).forEach(button=>button.addEventListener('click',()=>{memoryInspector.selected=items.find(item=>inspectorId(item)===button.dataset.inspectorRecord)||null;inspectorList();renderInspectorDetail();}));
  renderInspectorDetail();
}
function inspectorSection(title,items,render){return `<h4>${esc(title)}</h4>${items?.length?`<ul>${items.map(render).join('')}</ul>`:'<p class="fine-print">None recorded.</p>'}`;}
function renderInspectorDetail(){
  const item=memoryInspector.selected; const node=$('#memory-inspector-detail');
  if(!item){node.innerHTML='<div class="empty-state">Choose a stored record to inspect.</div>';updateInspectorAnnotationTarget();return;}
  if(memoryInspector.lens==='actual'){
    node.innerHTML=`<span class="truth-label">ACTUAL · RECORDED OCCURRENCES</span><h3>Immutable source witness plane</h3><p>${esc(item.summary)}</p><dl><div><dt>Claim policy</dt><dd>${esc(inspectorWords(item.claimPolicy))}</dd></div><div><dt>Authority</dt><dd>recorded occurrence only</dd></div></dl><p class="fine-print">Actual does not mean omniscient truth. It means the append-only system recorded an occurrence with source custody; interpretation remains in separate lenses.</p>`;
  }else if(memoryInspector.lens==='perspective'){
    const perspective=item.perspective||{}; const entries=Object.values(item.state||{}).flat();
    node.innerHTML=`<span class="truth-label">PERSPECTIVE · ${esc(item.status)}</span><h3>${esc(perspective.characterInstanceId)}</h3><p>${esc(item.summary)}</p><dl><div><dt>Agent identity</dt><dd>${esc(perspective.agentIdentityId)}</dd></div><div><dt>Character incarnation</dt><dd>${esc(perspective.characterInstanceId)}</dd></div><div><dt>Compiler execution</dt><dd>${esc(perspective.compilerExecutionId)}</dd></div><div><dt>Realm / timeline</dt><dd>${esc(perspective.realm)} / ${esc(perspective.timeline||'none')}</dd></div><div><dt>Canon snapshot</dt><dd>${esc(perspective.canonSnapshotRef)}</dd></div><div><dt>Knowledge cutoff</dt><dd>${esc(perspective.knowledgeCutoff)}</dd></div></dl>${inspectorSection('Claims and structured entries',entries,entry=>`<li><strong>${esc(entry.category)} · ${esc(entry.knowledgeStatus)} · ${esc(entry.truthStatus)}</strong> ${esc(entry.subject)} ${esc(entry.predicate)} → ${esc(JSON.stringify(entry.value))}</li>`)}${inspectorSection('Omissions',item.omissionMap,value=>`<li>${esc(value)}</li>`)}${inspectorSection('Conflicts',item.conflicts,value=>`<li>${esc(value.type)} · ${esc(value.leftRef)} ↔ ${esc(value.rightRef)} · ${esc(value.resolutionStatus)}</li>`)}${inspectorSection('Proposed changes',item.proposedChanges,value=>`<li>${esc(value.operation)} ${esc(value.targetLocalId)} → ${esc(value.proposedStatus)} · ${esc(value.status)}</li>`)}`;
  }else{
    node.innerHTML=`<span class="truth-label">${esc(memoryInspector.lens.toUpperCase())} · ${esc(item.status)}</span><h3>${esc(item.artifactId)}</h3><p>${esc(item.summary)}</p><dl><div><dt>Snapshot</dt><dd>${esc(item.inputSnapshotDigest)}</dd></div><div><dt>Model revision</dt><dd>${esc(item.provenance?.modelRevision)}</dd></div><div><dt>Live execution</dt><dd>${item.provenance?.liveExecuted===true?'yes':'no'}</dd></div><div><dt>Record digest</dt><dd>${esc(item.recordDigest)}</dd></div></dl>${inspectorSection('Claims',item.assertions,value=>`<li><strong>${esc(value.assertionType||value.truthStatus||'claim')}</strong> ${esc(value.content||JSON.stringify(value))}</li>`)}${inspectorSection('Omissions',item.omissionMap,value=>`<li>${esc(value)}</li>`)}${inspectorSection('Unresolved issues',item.unresolvedIssues,value=>`<li>${esc(value)}</li>`)}`;
  }
  updateInspectorAnnotationTarget();
}
function renderInspectorCounts(){
  const counts=memoryInspector.overview?.counts||{};
  $('#memory-inspector-counts').innerHTML=['actual','red','blue','green','perspective','compactions'].map(key=>`<article><strong>${formatNumber(counts[key])}</strong><small>${esc(inspectorWords(key))}</small></article>`).join('');
}
function renderInspectorCompactions(){
  const items=memoryInspector.overview?.compactions||[];
  $('#memory-inspector-compactions').innerHTML=items.length?`<div class="memory-inspector-stack">${items.map(item=>{const stale=item.projection?.staleness==='stale-rebuild-required';const diff=item.recompactionDiff;return `<article class="memory-inspector-chip ${stale?'is-stale':''}"><strong>${esc(item.level)} · ${esc(stale?'STALE — REBUILD REQUIRED':'current')} · ${esc(item.nodeId)}</strong><small>${esc(item.summary)} · ${formatNumber(item.projection?.invalidations?.length)} invalidations · ${formatNumber(item.projection?.replacementNodeIds?.length)} replacements${diff?` · re-compaction from ${esc(diff.priorNodeId)} · summary changed ${esc(diff.summaryChanged)}`:''}</small></article>`;}).join('')}</div>`:'<div class="empty-state">No compaction nodes exist yet; no stale ancestor or re-compaction claim is made.</div>';
}
function renderInspectorIdentities(){
  const value=memoryInspector.overview?.identityAndTime||{}; const timelines=value.timelineIds||[]; const snapshots=value.canonSnapshots||[]; const incarnations=value.incarnations||[];
  $('#memory-inspector-identities').innerHTML=`<div class="memory-inspector-stack"><article class="memory-inspector-chip"><strong>Timeline forks · ${formatNumber(timelines.length)}</strong><small>${timelines.length?esc(timelines.join(' · ')):'No explicit timeline fork stored.'}</small></article><article class="memory-inspector-chip"><strong>Canon snapshots · ${formatNumber(snapshots.length)}</strong><small>${snapshots.length?esc(snapshots.join(' · ')):'No canon snapshot binding stored.'}</small></article>${incarnations.map(item=>`<article class="memory-inspector-chip"><strong>${esc(item.characterInstanceId)} · ${esc(item.realm)} / ${esc(item.timeline||'no timeline')}</strong><small>agent ${esc(item.agentIdentityId)} · cutoff ${esc(item.knowledgeCutoff)} · canon ${esc(item.canonSnapshotRef)} · ${esc(item.stateId)}</small></article>`).join('')}</div>`;
}
function renderCharacterKnowledge(){
  const models=memoryInspector.overview?.characterKnowledge||[];
  $('#memory-character-knowledge').innerHTML=models.length?models.map(model=>{const identities=model.identityBindings||[];const claims=new Map((model.claims||[]).map(item=>[item.claimId,item]));const accesses=model.accessStates||[];return `<article class="memory-knowledge-model"><strong>${esc(model.modelId)} · revision ${formatNumber(model.sequence)} · ${esc(model.modelVersion)}</strong><small>${esc(model.temporalBinding?.temporalModelId)} / ${esc(model.temporalBinding?.temporalRevisionId)} · accepted head ${esc(model.acceptedHead?.manuscriptVersionId)}</small><div class="memory-knowledge-grid">${identities.map(identity=>`<div class="memory-knowledge-entry"><strong>Incarnation ${esc(identity.identityBindingId)}</strong><br>${esc(identity.canonicalAliasId)} · ${esc(identity.identityStatus||identity.clusterStatus||'bound identity')}</div>`).join('')}${accesses.map(access=>{const claim=claims.get(access.claimId)||{};const point=access.effectiveAt||{};return `<div class="memory-knowledge-entry"><strong>${esc(access.perspective?.perspectiveKind)} · ${esc(access.stateKind)} · ${esc(access.status||access.accessStatus)}</strong><br>${esc(access.perspective?.perspectiveId)} knows/believes claim ${esc(access.claimId)}<br><small>story ${esc(point.storyOrdinal)} · discourse ${esc(point.discourseOrdinal??'event-only')} · event ${esc(point.eventId)} · occurrence ${esc(point.occurrenceId||'none')} · ${esc(claim.truthStatus||'unknown truth')}</small></div>`;}).join('')}</div></article>`;}).join(''):'<div class="empty-state">No append-only knowledge/belief state exists for this project. The inspector does not synthesize character knowledge from prose.</div>';
}
function renderInspectorAnnotations(){
  const items=memoryInspector.overview?.annotations||[]; $('#memory-inspector-annotation-count').textContent=formatNumber(items.length);
  $('#memory-inspector-annotations').innerHTML=items.length?items.map(item=>`<article><span class="truth-label">${esc(item.entryKind)} · ${esc(item.status)}</span><strong>${esc(item.targetType)} · ${esc(item.targetId)}</strong><p>${esc(item.note)}</p><small>${esc(item.rationale)} · ${esc(item.actorId)} · ${esc(item.createdAt)} · ${esc(item.annotationId)}</small></article>`).join(''):'<div class="empty-state">No inspector entries yet.</div>';
}
function updateInspectorAnnotationTarget(){
  const item=memoryInspector.selected; const button=$('#memory-inspector-append');
  if(!item){$('#memory-inspector-annotation-target').textContent='Select a stored record first.';button.disabled=true;return;}
  $('#memory-inspector-annotation-target').textContent=`Target: ${inspectorTargetType(item)} · ${inspectorId(item)}`;button.disabled=false;
}
async function loadMemoryInspector(){
  try{
    $('#memory-inspector-status').className='status-dot amber';$('#memory-inspector-status').textContent='Loading authoritative stores…';
    const suffix=state.projectId?`?projectId=${encodeURIComponent(state.projectId)}`:'';
    memoryInspector.overview=await api(`/v1/memory/inspector-overview${suffix}`);
    if(memoryInspector.overview.authority?.modelInvocationPerformed!==false||memoryInspector.overview.authority?.sourceMutationPerformed!==false)throw new Error('Memory Inspector crossed its read-only projection boundary.');
    renderInspectorCounts();inspectorList();renderInspectorCompactions();renderInspectorIdentities();renderCharacterKnowledge();renderInspectorAnnotations();
    $('#memory-inspector-status').className='status-dot';$('#memory-inspector-status').textContent='Authoritative projection · no model call';
  }catch(error){$('#memory-inspector-status').className='status-dot amber';$('#memory-inspector-status').textContent='Inspector unavailable';$('#memory-inspector-records').innerHTML=`<div class="empty-state">${esc(error.message)}</div>`;toast(error.message);}
}
async function appendInspectorEntry(event){
  event.preventDefault(); const item=memoryInspector.selected;if(!item)return;
  const button=$('#memory-inspector-append');button.disabled=true;button.textContent='Appending…';
  try{
    await api('/v1/memory/inspector-annotations',{method:'POST',body:JSON.stringify({targetType:inspectorTargetType(item),targetId:inspectorId(item),entryKind:$('#memory-inspector-entry-kind').value,note:$('#memory-inspector-note').value.trim(),rationale:$('#memory-inspector-rationale').value.trim(),clientRequestId:crypto.randomUUID(),parentAnnotationId:null})});
    $('#memory-inspector-note').value='';$('#memory-inspector-rationale').value='';await loadMemoryInspector();toast('Inspector entry appended; inspected source was not mutated.');
  }catch(error){toast(error.message,{assertive:true});}finally{button.textContent='Append without mutation';updateInspectorAnnotationTarget();}
}
function bindMemoryInspector(){
  $('#memory-inspector-refresh').addEventListener('click',loadMemoryInspector);
  $('#memory-inspector-annotation-form').addEventListener('submit',appendInspectorEntry);
  $$('#memory-inspector-lenses [data-inspector-lens]').forEach(button=>button.addEventListener('click',()=>{$$('#memory-inspector-lenses [data-inspector-lens]').forEach(item=>{const active=item===button;item.classList.toggle('active',active);item.setAttribute('aria-pressed',String(active));});memoryInspector.lens=button.dataset.inspectorLens;memoryInspector.selected=null;inspectorList();}));
}
window.loadMemoryInspector=loadMemoryInspector;
document.addEventListener('DOMContentLoaded',bindMemoryInspector);
