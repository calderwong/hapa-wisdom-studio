/* Readable source text and review lineage use the canonical journal API/writer. */
const storyReview={project:null,pin:null,chapter:null,card:null,finding:null,block:null,note:null,focus:null,routingView:false,entries:[],contextOpen:false,manifest:null,chapterData:null,detail:null,projects:[],pending:null,load:0,initialized:false,initializing:null};
const storyReviewDeferred=new Map();
function storyReviewLazy(title,render){
  const key=String(storyReviewDeferred.size);storyReviewDeferred.set(key,render);
  return `<details data-reader-deferred="${key}"><summary>${esc(title)}</summary><div></div></details>`;
}
function bindStoryReviewDeferred(){
  $$('#story-review-inspector [data-reader-deferred]').forEach(element=>element.addEventListener('toggle',()=>{
    if(!element.open||element.dataset.loaded)return;
    element.querySelector('div').innerHTML=storyReviewDeferred.get(element.dataset.readerDeferred)();element.dataset.loaded='true';
  }));
}
const storyReviewParts=()=>{try{const p=location.hash.slice(1).split('/');return p[0]==='read-review'?p.slice(1).map(decodeURIComponent):[];}catch{return [];}};
const storyReviewRoot=()=>`/v1/projects/${encodeURIComponent(storyReview.project)}/critique-journal`;
const storyReviewLink=(changes={})=>{const s={...storyReview,...changes};return '#read-review/'+[s.project,s.pin,s.chapter,s.card,s.finding,s.block,s.note,s.focus].map(v=>encodeURIComponent(v||'')).join('/');};
const storyReviewText=text=>esc(text).replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/\*([^*\n]+)\*/g,'<em>$1</em>').replace(/`([^`]+)`/g,'<code>$1</code>');
function storyReviewValue(value){
  if(value===null)return '<p>Not supplied</p>';
  if(typeof value==='string')return `<p>${storyReviewText(value)}</p>`;
  if(Array.isArray(value))return `<ul>${value.map(v=>`<li>${storyReviewValue(v)}</li>`).join('')}</ul>`;
  if(typeof value==='object')return '<dl>'+Object.entries(value).map(([key,v])=>`<dt>${esc(key.replaceAll('_',' '))}</dt><dd>${storyReviewValue(v)}</dd>`).join('')+'</dl>';
  return `<p>${esc(value)}</p>`;
}
function storyReviewDocument(text){
  return text.split(/\n\s*\n/).map(block=>{
    const heading=block.match(/^#{1,6} (.*)$/);
    if(heading)return `<h4>${storyReviewText(heading[1])}</h4>`;
    if(block.startsWith('- '))return '<ul>'+block.split('\n').map(line=>`<li>${storyReviewText(line.replace(/^- /,''))}</li>`).join('')+'</ul>';
    return `<p>${storyReviewText(block)}</p>`;
  }).join('');
}
function storyReviewAlternative(receipt){
  return `<p class="reader-notice">Unapplied · unaccepted · unreassessed. Reading the unchanged ${esc(storyReview.manifest.revisionLabel)}.</p><p>${storyReviewText(receipt.rationale)}</p><h4>Preserve</h4>${storyReviewValue(receipt.preservedFeatures)}<div class="reader-alternative-pair"><article><h4>Exact basis passage</h4>${storyReviewDocument(receipt.before.text)}</article><article><h4>Proposed alternative</h4>${storyReviewDocument(receipt.after.text)}</article></div><h4>Open decisions</h4>${storyReviewValue(receipt.unresolvedDecisions)}<h4>Actual reassessment lineage</h4>${receipt.reassessmentLinks.map(link=>`<p><a href="${esc(storyReviewLink({card:link.cardId,finding:link.findingEventId,block:null}))}">${esc(link.cardId)} · inspect cited reassessment</a></p>`).join('')}<p>Source change digest ${esc(receipt.sourceChangeDigest)} · before ${esc(receipt.before.sha256)} · proposed ${esc(receipt.after.sha256)}</p>`;
}
function storyReviewHistoryRationale(event){
  let receipt;try{receipt=JSON.parse(event.data.rationale);}catch{return `<p>${storyReviewText(event.data.rationale)}</p>`;}
  if(!receipt||typeof receipt!=='object')return `<p>${storyReviewText(event.data.rationale)}</p>`;
  if(receipt.schemaVersion==='hapa.editorial-author-response-receipt.v1')return `<p class="reader-notice">Machine-authored response · ${esc(receipt.disposition)} · edits unperformed; human decision pending.</p><p>${storyReviewText(receipt.rationale)}</p><p>Proposed queue: ${receipt.publicResponse.proposal_labels.length?`<a href="${esc(storyReviewLink({focus:'proposals'}))}">${esc(receipt.publicResponse.proposal_labels.join(', '))} · read proposed queue</a>`:'none'}. Response does not resolve the finding or apply prose.</p>`;
  if(receipt.schemaVersion==='hapa.editorial-alternative-receipt.v1')return `<p>${storyReviewText(receipt.rationale)}</p>`+storyReviewLazy(`${receipt.changeId} · proposed before/after (unapplied)`,()=>storyReviewAlternative(receipt));
  if(receipt.schemaVersion==='hapa.editorial-plan-receipt.v1')return storyReviewLazy('Read the unapplied p0001 editorial plan',()=>storyReviewDocument(receipt.planText));
  if(receipt.schemaVersion==='hapa.editorial-document-part.v1')return storyReviewLazy(`Unapplied comparison document · part ${receipt.part}/${receipt.parts}`,()=>storyReviewDocument(receipt.text));
  if(receipt.schemaVersion==='hapa.editorial-response-receipt.v1')return `<p>${storyReviewText(receipt.rationale)}</p><p>Proposed alternatives: ${esc(receipt.changeIds.join(', '))}. Human decision pending.</p>`;
  return `<p>${storyReviewText(event.data.rationale)}</p>`;
}
function renderStoryReviewEditorial(){
  const section=$('#story-review-editorial'),proposals=storyReview.manifest.editorialProposals||[];const responses=storyReview.manifest.authorResponses;section.hidden=!proposals.length&&!responses;
  section.innerHTML='<h3>Unapplied editorial proposals</h3>'+proposals.map((p,i)=>`<details data-editorial-proposal="${i}"><summary>${esc(p.proposalId)} · ${p.alternatives.length} alternatives · machine proposals, awaiting decision</summary><div></div></details>`).join('');
  if(responses)section.innerHTML+=`<details id="story-author-response-summary"><summary>${responses.registeredResponseCount} saved machine responses · summary and ${responses.proposals.length} proposed items</summary><p class="reader-notice">${esc(responses.status)}. A response is not automatic resolution.</p>${storyReviewDocument(responses.summary.content)}<details id="story-author-response-proposal"><summary>Read the complete prioritized proposal · unperformed</summary>${storyReviewDocument(responses.proposal.content)}</details><p>Source bundle ${esc(responses.sourceBundleSha256)}</p></details>`;
  section.querySelectorAll('[data-editorial-proposal]').forEach(detail=>detail.addEventListener('toggle',()=>{
    if(!detail.open||detail.dataset.loaded)return;const p=proposals[Number(detail.dataset.editorialProposal)];detail.dataset.loaded='true';const body=detail.querySelector('div');
    body.innerHTML=`<p class="reader-notice">Unapplied · unaccepted · unreassessed. The selected manuscript stays unchanged.</p>${p.plan?`<h4>Editorial plan</h4>${storyReviewDocument(p.plan.planText)}<p>${esc(p.plan.countsLimit)}</p>`:'<p>Plan record is missing.</p>'}`+p.alternatives.map((a,i)=>`<details data-editorial-change="${i}"><summary>${esc(a.changeId)} · Chapter ${esc(a.chapter)} · ${esc(a.rationale)}</summary><div></div></details>`).join('')+`<details data-editorial-comparison><summary>Read the full original before/after comparison</summary><div></div></details><p>Proposal source ${esc(p.sourceSha256)}. Every record remains in canonical append-only history.</p>`;
    body.querySelectorAll('[data-editorial-change]').forEach(d=>d.addEventListener('toggle',()=>{if(d.open&&!d.dataset.loaded){d.querySelector('div').innerHTML=storyReviewAlternative(p.alternatives[Number(d.dataset.editorialChange)]);d.dataset.loaded='true';}}));
    body.querySelector('[data-editorial-comparison]').addEventListener('toggle',event=>{const d=event.currentTarget;if(d.open&&!d.dataset.loaded){d.querySelector('div').innerHTML=p.beforeAfterText?storyReviewDocument(p.beforeAfterText):'<p>Comparison document is missing or incomplete; no replacement text inferred.</p>';d.dataset.loaded='true';}});
  }));
}

async function openStoryReviewProject(project){
  await initStoryReview();const entry=storyReview.entries.find(e=>e.project.id===project&&e.manifest.readingTarget);
  if(!entry)return false;storyReview.project=project;storyReview.manifest=entry.manifest;openIntendedStoryReview();return true;
}
async function openStoryReviewCritique(project,card,finding){
  if(!location.hash.startsWith('#critique/'))return false;
  await initStoryReview();const entry=storyReview.entries.find(e=>e.project.id===project&&e.manifest.readingTarget);
  if(!entry)return false;
  const m=entry.manifest,anchor=m.annotations.find(a=>a.cardId===card&&a.findingEventId===finding);
  storyReview.project=project;history.replaceState(null,'',storyReviewLink({project,pin:m.readingTarget.manuscriptEventId,chapter:anchor?.chapterId||'chapter-01',card:card||null,finding:finding||null,block:null,note:null,focus:null}));
  await routeStoryReview();return true;
}
function openIntendedStoryReview(){
  const target=storyReview.manifest?.readingTarget;const link=storyReviewLink({pin:target?.manuscriptEventId||null,chapter:'chapter-01',card:null,finding:null,block:null,note:null,focus:null});
  if(location.hash===link)routeStoryReview(true);else location.hash=link;
}
function storyReviewSectionCounts(v){return `${v.chapterCount} chapters${v.interludeCount?` · ${v.interludeCount} interlude${v.interludeCount===1?'':'s'}`:''}`;}
function renderReadingTarget(){
  const m=storyReview.manifest,t=m.readingTarget,v=m.viewedManuscript;
  $('#view-read-review-title').textContent=m.viewingIntendedDraft?`Current reading draft — rewritten ${m.revisionLabel}`:`${m.manuscripts[0]?.eventId===m.selectedManuscriptEventId?'Original draft':'Historical draft'} — ${m.revisionLabel}`;
  $('#story-open-original').textContent=`Original draft · ${m.manuscripts[0]?.revisionLabel||''}`;$('#story-open-current').textContent=`Current rewritten draft · ${t?.revisionLabel||''}`;
  const targetLabel=t?`<p class="reading-intended-target"><b>Intended reading target:</b> ${esc(t.revisionLabel)} · ${t.narrativeWordCount.toLocaleString()} narrative words · ${m.previewEntry?.manuscriptEventId===t.manuscriptEventId?`${t.chapterCount} samples`:storyReviewSectionCounts(t)}</p>`:'';
  $('#story-reading-target-label').innerHTML=v?`<h3>Viewed draft: ${esc(v.revisionLabel)}</h3><p class="reading-viewed-counts" title="${esc(v.wordCountMethod)}"><b>${v.narrativeWordCount.toLocaleString()} ${v.wordCountBasis==='recorded-reading-target'?'narrative words':'legacy words before source notes'} · ${storyReviewSectionCounts(v)}</b> · Private working draft</p>${t&&!m.viewingIntendedDraft?targetLabel:''}<small>Reading intent only. Human approval and canon acceptance remain separate.</small>`:'<h3>No pinned manuscript selected</h3>';
  const preview=m.previewEntry,isPreview=Boolean(m.preview);
  $('#view-read-review .section-header .eyebrow').textContent=isPreview?'THE STORY · TWO-SAMPLE NARRATIVE PREVIEW':'THE STORY · FULL MANUSCRIPT';
  $('#story-open-preview').hidden=!preview;
  if(preview){
    $('#story-open-current').textContent=`Prior complete draft · ${preview.priorCompleteRevisionLabel}`;
    if(m.viewingIntendedDraft&&isPreview)$('#view-read-review-title').textContent=`New narrative preview — ${preview.draftRevision} · ${preview.previewId}`;
    if(m.selectedManuscriptEventId===preview.priorCompleteManuscriptEventId)$('#view-read-review-title').textContent=`Prior complete draft — ${m.revisionLabel}`;
    if(isPreview)$('#story-reading-target-label').innerHTML=`<h3>${m.viewingIntendedDraft?'New narrative preview':'Historical two-sample preview'} · ${esc(preview.draftRevision)}</h3><p><b>${m.viewingIntendedDraft?'Work in progress: two samples, full draft still being written.':'Work in progress at capture: two samples; the fuller draft is available.'}</b></p><p class="reading-viewed-counts" title="${esc(v.wordCountMethod)}">${v.narrativeWordCount.toLocaleString()} narrative words · samples 1 and 12 · includes labeled illustrative fiction</p>${!m.viewingIntendedDraft?targetLabel:''}<small>No critique or reassessment applies to this exact preview; older reviews describe prior drafts. Reading intention is separate from acceptance.</small>`;
    $('#story-return-current').textContent='Return to the new narrative preview';
  }
  const full=m.narrativeDraftEntry,currentFull=full&&t?.manuscriptEventId===full.manuscriptEventId;
  $('#story-open-preview').textContent=currentFull?'Read current narrative draft':'Read the new narrative preview';
  if(currentFull){$('#story-return-current').textContent='Return to current narrative draft';if(isPreview)$('#view-read-review-title').textContent=`Earlier two-sample preview — ${preview.draftRevision} · ${preview.previewId}`;}
  if(m.narrativeDraft){$('#view-read-review-title').textContent=`${m.viewingIntendedDraft?'Current':'Historical'} narrative draft — ${m.revisionLabel}`;$('#story-reading-target-label').innerHTML+=`<small>${m.summary.assessedCardsForSelectedRevision} of ${m.summary.pinnedCards} source Cards assessed for this exact draft. Author continuity reading is available with the source notes; it is not independent literary acceptance.</small>`;}
  $('#story-return-current').hidden=!t||m.viewingIntendedDraft;
  updateStoryReviewReadingOffset();
  $('#story-reading-timeline').innerHTML=m.historyTimeline.map(item=>`<li><a href="${esc(storyReviewLink({pin:item.manuscriptEventId,chapter:'chapter-01',card:null,finding:null,block:null,note:null,focus:item.kind==='initial-critiques'?'initial-reviews':item.kind==='reassessments'?'reassessments':item.kind==='unapplied-proposals'?'proposals':null}))}">${esc(item.kind==='initial-draft'&&item.revisionLabel==='r0004'?'Initial draft · about 10k words':item.kind==='initial-critiques'?`${item.count} initial Card reviews`:item.kind==='intended-draft'?`Rewritten ${item.revisionLabel} · ${item.wordCount.toLocaleString()} words`:item.kind==='intended-narrative-draft'?`Full narrative ${item.revisionLabel} · ${item.wordCount.toLocaleString()} words`:item.kind==='reassessments'?`${item.count} reassessments`:item.kind==='narrative-preview'?`Two-sample preview · ${item.sampleCount} samples · work in progress at capture`:`${item.count} unapplied alternatives`)}</a></li>`).join('');
}
function updateStoryReviewReadingOffset(){
  const banner=$('#story-reading-target');
  $('#view-read-review').style.setProperty('--story-reading-offset',`${parseFloat(getComputedStyle(banner).top)+banner.offsetHeight+14}px`);
}
function hideStoryReviewContext(){
  storyReview.contextOpen=false;$('#story-review-context').hidden=true;$('#view-read-review').classList.remove('is-reviewing');$('#story-toggle-context').setAttribute('aria-expanded','false');
}
function showStoryReviewContext(mode){
  storyReview.contextOpen=true;$('#story-review-context').hidden=false;$('#view-read-review').classList.add('is-reviewing');$('#story-toggle-context').setAttribute('aria-expanded','true');
  $('#story-context-notes-body').hidden=mode!=='notes';$('#story-review-inspector').hidden=mode==='notes';
  $('#story-context-card').setAttribute('aria-pressed',String(mode!=='notes'));$('#story-context-notes').setAttribute('aria-pressed',String(mode==='notes'));
}
function renderStoryReviewNotes(){
  const data=storyReview.chapterData;const index=data.blocks.findIndex(b=>b.kind==='heading'&&b.title.toLowerCase()==='source notes');
  const previewNote=storyReview.manifest.preview?.sourceNotes.find(n=>'chapter-'+n.chapterNumber===data.chapter.id),full=storyReview.manifest.narrativeDraft,sourceNote=full?.sourceNotes.find(n=>n.chapterId===data.chapter.id)||previewNote;
  const notes=sourceNote?[{id:'source-notes-'+sourceNote.chapterNumber,text:sourceNote.content}]:index<0?[]:data.blocks.slice(index+1);
  $('#story-context-notes-body').innerHTML=`<h3>Chapter notes & references</h3><p>Exact notes in ${esc(data.revisionLabel)} · ${esc(data.chapter.title)}</p>`+notes.map(b=>`<article id="reader-note-${esc(b.id)}" class="reader-note">${storyReviewDocument(b.text)}</article>`).join('')+(notes.length?'':'<p>This chapter contains no source-notes section. Card sources remain in the Wisdom panel.</p>')+(full?`<details class="reader-author-readthrough"><summary>Author continuity reading · ${esc(data.revisionLabel)} · not a 160-Card review</summary><article id="reader-note-author-readthrough" class="reader-note">${storyReviewDocument(full.authorReadthrough.content)}</article></details>`:'');
  if(storyReview.note){showStoryReviewContext('notes');const alias=(previewNote?'PREVIEW':'SOURCE')+sourceNote?.chapterNumber.toUpperCase();const note=storyReview.note==='REVIEW'&&full?{id:'author-readthrough'}:storyReview.note===alias?notes[0]:notes.find(b=>new RegExp('(^|[^A-Za-z0-9])'+storyReview.note+'([^A-Za-z0-9]|$)').test(b.text));if(note){const e=document.getElementById('reader-note-'+note.id);if(note.id==='author-readthrough')e.closest('details').open=true;e.classList.add('is-selected');const panel=e.closest('.story-review-inspector');panel.scrollTop+=e.getBoundingClientRect().top-panel.getBoundingClientRect().top-60;}else $('#story-context-notes-body').innerHTML+=`<p>Reference ${esc(storyReview.note)} is not located in this chapter’s pinned notes. No external source match is inferred.</p>`;}else{ $('#story-context-notes-body').hidden=true;$('#story-review-inspector').hidden=false;if(storyReview.card||storyReview.focus==='wisdom')showStoryReviewContext('card');else hideStoryReviewContext();}
}
function storyReviewProseText(text){
  return storyReviewText(text).replace(/\[([^\]]+)\]\((notes\/[0-9a-z]+\.source-notes\.md)\)/g,(whole,label,path)=>`<button type="button" class="reader-reference-link" data-reader-source-note="${esc(path)}">${label}</button>`).replace(/\[([A-Z][A-Z0-9]*\d(?:\s*,\s*[A-Z][A-Z0-9]*\d)*)\]/g,(whole,ids)=>`<button type="button" class="reader-reference-link" data-reader-reference="${esc(ids.split(',')[0].trim())}">${whole}</button>`);
}

function updateStoryReviewSidebar(){
  const m=storyReview.manifest;if(!m||state.projectId!==m.projectId)return;
  $('#active-project-name').textContent=m.projectName;
  $('#active-project-kind').textContent=m.viewedManuscript?`Viewing: ${m.revisionLabel} · ${m.viewedManuscript.narrativeWordCount.toLocaleString()} ${m.viewedManuscript.wordCountBasis==='recorded-reading-target'?'narrative':'legacy'} words · ${storyReviewSectionCounts(m.viewedManuscript)}${m.readingTarget&&!m.viewingIntendedDraft?` · Intended target: ${m.readingTarget.revisionLabel}`:''} · ${m.manuscripts.length} readable journal snapshots · ${state.projects.find(p=>p.id===m.projectId)?.version_count??0} native manuscript records`:`${m.revisionLabel} review snapshot`;
}
function ensureStoryReviewBindings(){
  if(storyReview.initialized)return;storyReview.initialized=true;
  $('#story-review-project').addEventListener('change',e=>{location.hash=storyReviewLink({project:e.target.value,pin:null,chapter:null,card:null,finding:null,block:null});});
  $('#story-review-revision').addEventListener('change',e=>{location.hash=storyReviewLink({pin:e.target.value,chapter:null,block:null});});
  $('#story-review-search').addEventListener('input',renderStoryReviewNavigation);
  $('#story-review-refresh').addEventListener('click',()=>routeStoryReview(true));
  $('[data-view="read-review"]').addEventListener('click',()=>{if(!storyReview.routingView)openIntendedStoryReview();});
  $('#story-return-current').addEventListener('click',openIntendedStoryReview);
  $('#story-open-current').addEventListener('click',()=>{const preview=storyReview.manifest.previewEntry;if(preview)location.hash=storyReviewLink({pin:preview.priorCompleteManuscriptEventId,chapter:'chapter-01',card:null,finding:null,block:null,note:null,focus:null});else openIntendedStoryReview();});
  $('#story-open-preview').addEventListener('click',()=>{const m=storyReview.manifest;location.hash=storyReviewLink({pin:m.narrativeDraftEntry&&m.readingTarget?.manuscriptEventId===m.narrativeDraftEntry.manuscriptEventId?m.readingTarget.manuscriptEventId:m.previewEntry.manuscriptEventId,chapter:'chapter-01',card:null,finding:null,block:null,note:null,focus:null});});
  $('#story-open-original').addEventListener('click',()=>{location.hash=storyReviewLink({pin:storyReview.manifest.manuscripts[0]?.eventId,chapter:'chapter-01',card:null,finding:null,block:null,note:null,focus:null});});
  $('#story-toggle-context').addEventListener('click',()=>{if(storyReview.contextOpen)hideStoryReviewContext();else showStoryReviewContext('card');});
  $('[data-view="manuscript"]').addEventListener('click',()=>openStoryReviewProject(state.projectId));
  $('#story-context-card').addEventListener('click',()=>{if(storyReview.note)location.hash=storyReviewLink({note:null,focus:storyReview.card?null:'wisdom'});else showStoryReviewContext('card');});
  $('#story-context-notes').addEventListener('click',()=>showStoryReviewContext('notes'));
  new ResizeObserver(updateStoryReviewReadingOffset).observe($('#story-reading-target'));
  $$('.nav-item:not([data-view="read-review"]):not([data-view="story-foundry"])').forEach(b=>b.addEventListener('click',()=>{if(!state.capabilities)refreshAll();}));
}
async function initStoryReview(){
  ensureStoryReviewBindings();
  if(storyReview.initializing)return storyReview.initializing;
  storyReview.initializing=(async()=>{
    const data=await api('/v1/projects');storyReview.projects=data.items;state.projects=data.items;
    $('#story-review-project').innerHTML='<option value="">Choose a project</option>'+data.items.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
    const entries=await Promise.all(data.items.map(async p=>{try{return {project:p,manifest:await api(`/v1/projects/${encodeURIComponent(p.id)}/critique-journal/reader`,{cache:'no-store'})};}catch{return null;}}));
    const pinned=entries.filter(e=>e?.manifest.selectedManuscriptEventId);storyReview.entries=pinned;
    $('#story-project-entry').innerHTML=pinned.length?'<b>Read the current draft</b>'+pinned.map(e=>`<p><a href="#read-review/${esc(e.project.id)}/${esc(e.manifest.selectedManuscriptEventId)}/chapter-01">${esc(e.project.name)} · Intended reading draft: ${esc(e.manifest.readingTarget?.revisionLabel||e.manifest.revisionLabel)} · ${e.manifest.readingTarget?.narrativeWordCount?.toLocaleString()||''} narrative words</a><small> · ${e.manifest.manuscripts.length} readable journal snapshots; ${e.project.version_count} native manuscript records. Reading target is not acceptance.</small></p>`).join(''):'<p>No journal manuscript is pinned yet.</p>';
    if(!storyReview.project)storyReview.project=storyReviewParts()[0]||pinned[0]?.project.id||data.items[0]?.id||null;
    if(storyReviewParts().length)await routeStoryReview();
  })().catch(error=>{$('#story-review-status').textContent=`Read & review unavailable: ${error.message}`;});
  return storyReview.initializing;
}
async function bootStoryReview(){
  await initStoryReview();
  if(storyReviewParts().length){await routeStoryReview();return true;}
  const legacy=location.hash.slice(1).split('/');
  if(legacy[0]==='critique')return openStoryReviewCritique(...legacy.slice(1).map(decodeURIComponent));
  if(!location.hash){const selected=storyReview.entries.find(e=>e.project.id===state.projectId&&e.manifest.readingTarget)||storyReview.entries.find(e=>e.manifest.readingTarget);if(selected)return openStoryReviewProject(selected.project.id);}
  return false;
}
async function routeStoryReview(force=false){
  const parts=storyReviewParts();if(!parts.length&&!force)return;
  const [project,pin,chapter,card,finding,block,note,focus]=parts;
  const token=++storyReview.load;
  $('.reader-history-menu').open=false;
  if($('#view-read-review').hidden){storyReview.routingView=true;$('[data-view="read-review"]').click();storyReview.routingView=false;}
  storyReview.project=project||storyReview.project;storyReview.card=card||null;storyReview.finding=finding||null;storyReview.block=block||null;storyReview.note=/^[A-Z][A-Z0-9]{0,15}$/.test(note||'')?note:null;storyReview.focus=['initial-reviews','reassessments','proposals','wisdom'].includes(focus)?focus:null;
  if(!storyReview.project)return;
  $('#story-review-status').textContent='Loading the pinned manuscript and linked Wisdom review…';
  try{
    const root=storyReviewRoot();const manifest=await api(root+'/reader'+(pin?'/'+encodeURIComponent(pin):''),{cache:'no-store'});if(token!==storyReview.load)return;
    storyReview.manifest=manifest;storyReview.pin=manifest.selectedManuscriptEventId;
    state.projectId=storyReview.project;localStorage.setItem('hapa-wisdom-project',storyReview.project);updateStoryReviewSidebar();
    $('#health-label').textContent=`Local review ready · ${manifest.summary.pinnedCards} source Cards`;
    $('#story-review-project').value=storyReview.project;
    $('#story-review-revision').innerHTML=manifest.manuscripts.map(m=>`<option value="${esc(m.eventId)}">${esc(m.revisionLabel)} · ${m.eventId===manifest.readingTarget?.manuscriptEventId?'INTENDED READING DRAFT':'Historical / other snapshot'} · ${m.chapterCount} chapters</option>`).join('');$('#story-review-revision').value=storyReview.pin||'';
    if(!storyReview.pin){$('#story-review-prose').innerHTML='<p>This project has no pinned manuscript.</p>';return;}
    storyReview.chapter=manifest.chapters.find(c=>c.id===chapter)?.id||manifest.chapters.find(c=>!c.frontMatter)?.id||manifest.chapters[0].id;
    if(!storyReview.card&&['initial-reviews','reassessments'].includes(storyReview.focus)){const reviewCard=manifest.cards.find(c=>c.cardId==='NAR-001')||manifest.cards[0];storyReview.card=reviewCard?.cardId||null;storyReview.finding=reviewCard?.findingEventId||null;}
    if(!storyReview.card)storyReview.finding=null;
    const s=manifest.summary;
    $('#story-review-summary').innerHTML=[[manifest.viewedManuscript.chapterCount,'chapters'],[manifest.viewedManuscript.interludeCount,'interludes'],[s.assessedCardsForSelectedRevision,`source Cards assessed for ${manifest.revisionLabel}`],[s.selectedRevisionResponses,`responses to ${manifest.revisionLabel}`],[s.selectedRevisionMissingResponses,`findings of ${manifest.revisionLabel} missing a response`],[s.selectedRevisionMissingHumanDecisions,`findings of ${manifest.revisionLabel} awaiting human decision`],[s.selectedRevisionOutstandingFindings,`assessments of ${manifest.revisionLabel} awaiting a response or human decision`],[s.pinnedCards,'source Cards'],[s.findingRecords,'assessment records'],[s.assessmentsForSelectedRevision,`assessments of ${manifest.revisionLabel}`],[s.responses,'responses'],[s.humanDecisions,'human decisions'],[s.outstandingFindings,'findings awaiting a response or human decision'],[s.exactPassageLinks,'exact context links'],[s.unresolvedAnchors,'unresolved references']].map(([n,t])=>`<span><b>${n}</b> ${esc(t)}</span>`).join('');
    $('#story-review-description').textContent=`${manifest.projectName} · ${manifest.revisionLabel} · private pinned manuscript for review. Read a chapter, choose its passage marker, and inspect the applied Card and recoverable rationale beside it.`;
    $('#story-review-unresolved').innerHTML=manifest.unresolvedAnchors.map(u=>`<p><a href="${esc(storyReviewLink({card:u.cardId,finding:u.findingEventId,block:null}))}">${esc(u.cardId)}</a> · ${esc(typeof u.proposal_reference==='string'?u.proposal_reference:JSON.stringify(u.proposal_reference))}: ${esc(u.reason||'Exact location unresolved.')}</p>`).join('')||'<p>No unresolved revision references recorded.</p>';
    $('#story-review-unresolved').innerHTML+=manifest.unlocatedEvidence.length?`<p>${manifest.unlocatedEvidence.length} assessment evidence references have no unique exact location in this snapshot.</p>`+manifest.unlocatedEvidence.map(u=>`<p><a href="${esc(storyReviewLink({card:u.cardId,finding:u.findingEventId,block:null}))}">${esc(u.cardId)}</a> · ${esc(u.reason)}</p>`).join(''):'';
    renderReadingTarget();renderStoryReviewEditorial();
    renderStoryReviewNavigation();
    const data=await api(`${root}/reader/${encodeURIComponent(storyReview.pin)}/chapters/${encodeURIComponent(storyReview.chapter)}`,{cache:'no-store'});if(token!==storyReview.load)return;
    storyReview.chapterData=data;renderStoryReviewProse();renderStoryReviewNotes();
    $('#story-review-status').textContent=`${manifest.revisionLabel} source snapshot · ${manifest.sha256}. ${s.assessmentsForSelectedRevision?`${s.assessmentsForSelectedRevision} assessments bind this exact revision.`:'Reassessment of this revision is pending; earlier scores remain labeled with their original manuscript.'}`;
    if(storyReview.card){await loadStoryReviewCard(storyReview.card,storyReview.finding,token);}else renderUnselectedStoryReview();
    if(token!==storyReview.load)return;
    if(storyReview.focus==='proposals'){const proposal=$('#story-author-response-summary')||$('#story-review-editorial [data-editorial-proposal]');if(proposal){proposal.open=true;const complete=$('#story-author-response-proposal');if(complete)complete.open=true;await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));}$('#story-review-editorial').scrollIntoView({behavior:'instant',block:'start'});}
    else if(storyReview.block)document.getElementById(storyReview.block)?.scrollIntoView({behavior:'instant',block:'center'});else if(!storyReview.note)$('#view-read-review-title').scrollIntoView({behavior:'instant',block:'start'});
    storyReview.readyLoad=token;
  }catch(error){if(token===storyReview.load)$('#story-review-status').textContent=`Read & review unavailable: ${error.message}`;}
}
function renderStoryReviewNavigation(){
  const m=storyReview.manifest;if(!m)return;
  $('#story-review-chapters').innerHTML=m.chapters.map(c=>`<button type="button" data-story-chapter="${esc(c.id)}" aria-current="${c.id===storyReview.chapter}">${esc(c.title)}<small>${c.cardIds.length} Cards with exact locations</small></button>`).join('');
  $$('#story-review-chapters button').forEach(b=>b.addEventListener('click',()=>{location.hash=storyReviewLink({chapter:b.dataset.storyChapter,block:null,focus:null});}));
  const search=$('#story-review-search').value.toLowerCase();
  $('#story-review-cards').innerHTML=m.cards.filter(c=>`${c.cardId} ${c.name}`.toLowerCase().includes(search)).map(c=>`<button type="button" data-story-card="${esc(c.cardId)}" aria-pressed="${c.cardId===storyReview.card}"><b>${esc(c.cardId)}</b> ${esc(c.name)}<small>${c.exactAnchorCount?`${c.exactAnchorCount} exact context links`:'Book-level comparison; no exact marker'}</small></button>`).join('');
  $$('#story-review-cards button').forEach(b=>b.addEventListener('click',()=>{const card=m.cards.find(c=>c.cardId===b.dataset.storyCard);location.hash=storyReviewLink({card:card.cardId,finding:card.findingEventId,block:null,focus:null});}));
}
function renderStoryReviewProse(){
  const data=storyReview.chapterData;let notes=false;let html=`<details class="reader-meta"><summary>${esc(data.revisionLabel)} · exact chapter provenance</summary><p>${esc(data.textSha256)}</p></details>`;
  for(const b of data.blocks){
    if(b.kind==='heading'&&b.title.toLowerCase()==='source notes'&&!notes){notes=true;html+='<details class="reader-source-notes"><summary>Source notes and register boundaries</summary>';}
    const linked=data.annotations.filter(a=>a.start<b.end&&a.end>b.start);
    const tag=b.kind==='heading'?'h'+Math.min(5,b.level+2):b.kind==='code'?'pre':'p';
    const value=b.kind==='heading'?esc(b.title):b.kind==='code'?esc(b.text.replace(/^```[^\n]*\n/,'').replace(/\n```$/,'')):storyReviewProseText(b.text);
    html+=`<${tag} id="${esc(b.id)}" class="reader-block ${b.id===storyReview.block?'is-selected':''}">${value}${linked.length?`<span class="reader-markers">${[...new Set(linked.map(a=>a.cardId))].map(id=>`<button type="button" data-passage-card="${esc(id)}" data-passage-block="${esc(b.id)}">${esc(id)} · inspect Wisdom</button>`).join('')}</span>`:''}</${tag}>`;
  }
  if(notes)html+='</details>';
  $('#story-review-prose').innerHTML=html;
  $$('#story-review-prose [data-reader-source-note]').forEach(b=>b.addEventListener('click',()=>{const m=storyReview.manifest,note=(m.narrativeDraft||m.preview)?.sourceNotes.find(n=>n.path===b.dataset.readerSourceNote);if(note)location.hash=storyReviewLink({note:(m.narrativeDraft?'SOURCE':'PREVIEW')+note.chapterNumber.toUpperCase(),focus:null});}));
  $$('#story-review-prose [data-reader-reference]').forEach(b=>b.addEventListener('click',()=>{location.hash=storyReviewLink({note:b.dataset.readerReference,focus:null});}));
  $$('#story-review-prose [data-passage-card]').forEach(b=>b.addEventListener('click',()=>{const block=data.blocks.find(p=>p.id===b.dataset.passageBlock);const matches=data.annotations.filter(a=>a.cardId===b.dataset.passageCard&&a.start<block.end&&a.end>block.start);const a=matches.find(a=>a.kind==='assessment-evidence')||matches[0];location.hash=storyReviewLink({card:b.dataset.passageCard,finding:a.findingEventId,block:b.dataset.passageBlock,note:null});}));
}
async function loadStoryReviewCard(card,finding,token){
  $('#story-review-inspector').innerHTML='<p>Loading the exact Card and its review history…</p>';
  const detail=await api(`${storyReviewRoot()}/cards/${encodeURIComponent(card)}`,{cache:'no-store'});if(token!==storyReview.load)return;
  storyReview.detail=detail;const findings=detail.history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind));
  const chosen=findings.find(f=>f.eventId===finding)||findings.findLast(f=>f.data.manuscriptEventId===storyReview.pin)||findings.at(-1);storyReview.finding=chosen?.eventId||null;
  const comparisonPin=chosen?.data.source.wrapper.assessmentPhase==='independent-new-candidate'?chosen.data.manuscriptEventId:storyReview.manifest.cards.find(c=>c.cardId===card)?.reassessmentManuscriptEventId||storyReview.manifest.readingTarget?.manuscriptEventId||storyReview.pin;
  detail.comparison=chosen?await api(`${storyReviewRoot()}/reader/${encodeURIComponent(comparisonPin)}/comparisons/${encodeURIComponent(chosen.eventId)}`,{cache:'no-store'}):null;if(token!==storyReview.load)return;
  renderStoryReviewInspector(chosen);renderStoryReviewNavigation();
}
function renderUnselectedStoryReview(){
  const m=storyReview.manifest;$('#story-review-inspector').innerHTML='<h3>Wisdom beside the text</h3><p>No critique is selected. Read the manuscript, or choose a Card to inspect its original/current passage evidence.</p>'+`<label>Choose a Wisdom Card<select id="story-review-card-select"><option value="">Choose a Card</option>${m.cards.map(c=>`<option value="${esc(c.cardId)}">${esc(c.cardId)} · ${esc(c.name)}</option>`).join('')}</select></label>`;
  $('#story-review-card-select').addEventListener('change',e=>{if(e.target.value)location.hash=storyReviewLink({card:e.target.value,finding:null,block:null,note:null,focus:null});});
}
function storyReviewComparisonLink(location,finding){
  return storyReviewLink({pin:location.manuscriptEventId,chapter:location.chapterId,card:storyReview.card,finding,block:location.blockId,note:null,focus:null});
}
function renderStoryReviewComparison(c){
  if(!c)return '<p>Passage comparison is unavailable.</p>';
  if(c.mode==='independent-new-candidate')return `<p class="reader-notice">Independent assessment of ${esc(c.assessedVersion.revisionLabel)}. Reading ${esc(storyReview.manifest.revisionLabel)}.</p><details class="reader-version-comparison" open><summary>Exact assessed manuscript evidence</summary><p>${storyReviewText(c.alignmentLimit)}</p>${c.assessedEvidence.map(e=>`<article><blockquote>${storyReviewText(e.quote)}</blockquote>${e.location?`<p><a data-reader-assessed-context href="${esc(storyReviewComparisonLink(e.location,c.findingEventId))}">Read assessed passage · ${esc(e.location.chapterTitle)}</a></p><details><summary>Exact surrounding context</summary><p>${storyReviewText(e.location.context)}</p></details>`:`<p>${esc(e.status)}; no exact location claimed.</p>`}</article>`).join('')}<h4>Referenced prior judgments</h4>${c.priorReviews.map(p=>`<p><a data-reader-prior-review href="${esc(storyReviewLink({pin:p.version.manuscriptEventId,card:storyReview.card,finding:p.findingEventId,block:null,note:null,focus:null}))}">${esc(p.version.revisionLabel)} · historical quality ${esc(p.quality)}, priority ${esc(p.priority)}</a></p>`).join('')}</details>`;
  const m=storyReview.manifest,currentFinding=c.currentAssessmentEventIds?.at(-1)||m.cards.find(card=>card.cardId===storyReview.card)?.findingEventId;
  let html=`<p class="reader-notice">This critique assesses ${c.assessedVersion.manuscriptEventId===c.original.manuscriptEventId?'the original draft':'the current rewritten draft'} · ${esc(c.assessedVersion.revisionLabel)}. Reading ${esc(m.revisionLabel)}.</p><details class="reader-version-comparison" open><summary>Original draft ${esc(c.original.revisionLabel)} ↔ ${c.current?.manuscriptEventId===m.readingTarget?.manuscriptEventId?'Current rewritten draft':'Compared revised draft'} ${esc(c.current?.revisionLabel||'unavailable')} · exact passage context</summary>`;
  html+=`<p class="reader-current-context-reason">${storyReviewText(c.currentContextReason||c.alignmentLimit)}</p>`;
  if(c.relatedCurrentContexts.length)html+='<nav class="reader-current-context-links" aria-label="Verified related current passages"><b>Current related passages</b>'+c.relatedCurrentContexts.map(pair=>`<a data-reader-current-context href="${esc(storyReviewComparisonLink(pair.current,pair.findingEventId||currentFinding))}" title="${esc(pair.current.chapterTitle)} · ${esc(pair.label)}">${esc(pair.current.chapterId.replace('chapter-','Ch. '))}</a>`).join('')+'</nav>';
  html+=c.originalEvidence.map(item=>`<article><h4>Original quoted evidence</h4><blockquote>${storyReviewText(item.quote)}</blockquote>${item.originalLocation?`<p>${esc(item.originalLocation.chapterTitle)} · <a href="${esc(storyReviewComparisonLink(item.originalLocation,c.originalFindingEventId))}">Read original passage in its chapter</a></p><details><summary>Exact original surrounding context</summary><p>${storyReviewText(item.originalLocation.context)}</p></details>`:`<p>Original quote is ${esc(item.originalStatus)}; no unique location is claimed.</p>`}${item.currentLocation?`<h4>Current rewritten draft: exact retained passage</h4><p>${storyReviewText(item.currentLocation.context)}</p><a href="${esc(storyReviewComparisonLink(item.currentLocation,currentFinding))}">Read the exact current passage</a>`:'<p>Current rewritten draft: no direct match for this quotation. Related revision context below is not a claimed replacement.</p>'}</article>`).join('')||'<p>This critique supplies no exact original quotation. Read the original chapter or inspect its complete evidence in the critique.</p>';
  html+=c.relatedCurrentContexts.length?'<details><summary>Exact related current quotations and surrounding context</summary>'+c.relatedCurrentContexts.map(pair=>`<article><h4>Related current context</h4><p>${esc(pair.label)}. Direct replacement alignment is unclaimed.</p><p>${storyReviewText(pair.current.context)}</p><a href="${esc(storyReviewComparisonLink(pair.current,pair.findingEventId||currentFinding))}">Read related current context · ${esc(pair.current.chapterTitle)}</a></article>`).join('')+'</details>':'';
  return html+'</details>';
}
function renderStoryReviewInspector(finding){
  storyReviewDeferred.clear();
  const detail=storyReview.detail,m=storyReview.manifest;let responseBundleId=null;
  const snapshot=detail.cardSnapshots.find(s=>s.catalogEventId===finding?.data.catalogEventId)||detail;const card=snapshot.cardSnapshot;
  let html=`<label>Wisdom Card lens<select id="story-review-card-select">${m.cards.map(c=>`<option value="${esc(c.cardId)}" ${c.cardId===detail.cardId?'selected':''}>${esc(c.cardId)} · ${esc(c.name)}</option>`).join('')}</select></label>`+storyReviewLazy('Full source Card, protocol and citations',()=>`<h3>${esc(detail.cardId)} · ${esc(card.name)}</h3><p>Source Card · ${esc(card.revision.revisionId)}</p>`+storyReviewValue(card)+`<p>Snapshot ${esc(snapshot.cardSnapshotDigest)}</p>`);
  if(finding){
    const d=finding.data;const original=m.manuscripts.find(p=>p.eventId===d.manuscriptEventId);
    html+=`<p class="reader-review-stage">${storyReview.focus==='initial-reviews'?'Initial Card reviews':storyReview.focus==='reassessments'?'Current draft reassessments':'Selected Card review'}</p>`+renderStoryReviewComparison(detail.comparison);
    html+=`<label>Assessment history<select id="story-review-finding">${detail.history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind)).map(e=>`<option value="${esc(e.eventId)}" ${e.eventId===finding.eventId?'selected':''}>#${e.sequence} · ${esc(e.kind)} · ${esc(m.manuscripts.find(p=>p.eventId===e.data.manuscriptEventId)?.revisionLabel||e.data.manuscriptSha256.slice(0,10))}</option>`).join('')}</select></label><p>${esc(d.reportedActor.label)}</p><p class="reader-notice">Assessment of ${esc(original?.revisionLabel||d.manuscriptSha256)}. Reading ${esc(m.revisionLabel)}.${d.manuscriptEventId!==storyReview.pin?(m.cards.find(c=>c.cardId===detail.cardId)?.assessmentManuscriptEventId===storyReview.pin?' A revised-draft reassessment is available in Assessment history.':' Revised-draft reassessment is still pending.'):''}</p><p>Quality ${esc(d.vector.quality_score)} · priority ${esc(d.outputs['priority score'])} · confidence ${esc(d.vector.confidence)}</p>`;
    const responses=detail.history.filter(e=>e.kind==='response-added'&&e.data.findingEventId===finding.eventId);const decisions=detail.history.filter(e=>e.kind==='decision-recorded'&&e.data.findingEventId===finding.eventId);
    html+=`<p id="story-review-selected-response-status">This assessment: ${responses.length} responses · ${decisions.length} human action decisions.${!responses.length?' Response pending. Earlier responses remain linked to their original assessment.':!decisions.length?' Human decision pending. A response does not resolve this finding or apply prose.':''}</p>`;
    const machineResponses=responses.filter(e=>{try{return JSON.parse(e.data.rationale).schemaVersion==='hapa.editorial-author-response-receipt.v1';}catch{return false;}});
    if(machineResponses.length)responseBundleId=JSON.parse(machineResponses.at(-1).data.rationale).sourceBundleEventId;
    if(machineResponses.length)html+=`<section id="story-selected-machine-response"><h4>Machine-authored response to this critique</h4>${machineResponses.map(e=>storyReviewHistoryRationale(e)+`<p>Saved response event ${esc(e.eventId)}</p>`).join('')}</section>`;
    html+=`<details id="story-assessment-content"><summary>Read critique of ${esc(original?.revisionLabel)} · diagnosis, action, preserve and success test</summary>`;
    for(const name of ['Diagnosis','one recommended action','preserve note','success test'])html+=`<div class="reader-output"><h4>${esc(name)}</h4>${storyReviewValue(d.outputs[name])}</div>`;
    html+=storyReviewLazy('Full assessment vector, evidence and uncertainty',()=>storyReviewValue(d.vector))+'</details>';
    if(d.source.wrapper.packetEventId)html+=`<details id="story-review-source-packet"><summary>Complete original critique packet · metadata, audits and all findings</summary><p>Exact UTF-8 source · SHA-256 ${esc(d.source.sha256)}. Reported assessment; human approval is unclaimed.</p><pre data-packet-content>Open to load the immutable packet.</pre></details>`;
    if(d.source.wrapper.reportEventId)html+=`<details id="story-review-source-report"><summary>Complete original public critique report</summary><p>Exact source · SHA-256 ${esc(d.source.wrapper.reportSha256)}</p><pre data-packet-content>Open to load the immutable report.</pre></details>`;
    if(responseBundleId)html+=`<details id="story-review-source-response-bundle"><summary>Complete original response/proposal source bundle</summary><pre data-packet-content>Open to load the immutable public response documents.</pre></details>`;
    const anchors=m.annotations.filter(a=>a.cardId===detail.cardId);
    html+='<h4>Linked passages in this manuscript</h4><div class="reader-links">'+(anchors.map(a=>`<a href="${esc(storyReviewLink({chapter:a.chapterId,card:a.cardId,finding:a.findingEventId,block:storyReview.chapterData.chapter.id===a.chapterId?storyReview.chapterData.blocks.find(b=>b.start<a.end&&b.end>a.start)?.id:null}))}" data-reader-anchor="${esc(a.id)}">${esc(m.chapters.find(c=>c.id===a.chapterId)?.title||a.chapterId)} · ${esc(a.kind)}</a>`).join('')||'<p>No exact candidate marker is linked. The whole-book revision comparison is preserved; literal action completion remains unclaimed.</p>')+'</div>';
    html+='<details><summary>Responses and recoverable history</summary><div class="reader-history">'+detail.history.map(e=>`<article><b>#${e.sequence} · ${esc(e.kind)}</b><p>${esc(e.actorId==='human:authenticated-operator'?'Authenticated human operator':e.actorId==='requester:local-cli'?'Assistant/local requester':e.actorId)} · ${esc(e.recordedAt)}</p>${e.data.summary?`<p>${storyReviewText(e.data.summary)}</p>`:''}${e.kind==='response-added'||e.kind==='action-proposed'||e.kind==='decision-recorded'?storyReviewHistoryRationale(e):''}${e.kind==='decision-recorded'?`<p>Human decision: ${esc(e.data.decision)}</p>`:''}${storyReviewLazy('Immutable event and lineage receipt',()=>`<pre>${esc(JSON.stringify(e,null,2))}</pre>`)}</article>`).join('')+'</div></details>';
    html+=storyReviewLazy('Baseline → revised manuscript diff',()=>detail.diffs.map(d=>`<pre>${esc(d.diff)}</pre>`).join('')||'<p>No revision comparison recorded.</p>')+`<p><a href="#journal/${esc(m.projectId)}/${esc(detail.cardId)}/${esc(finding.eventId)}">Open full journal record</a></p>`;
    html+=`<form id="story-review-response"><h4>Add your response</h4><label>Response summary<textarea name="summary" required maxlength="20000"></textarea></label><label>Public rationale<textarea name="rationale" required maxlength="20000"></textarea></label><label>Your decision<select name="decision"><option value="">Response only; decision pending</option><option value="accept">Accept proposed action</option><option value="reject">Reject proposed action</option><option value="defer">Defer proposed action</option></select></label><p>Appends as the authenticated human operator. An action decision does not accept manuscript prose.</p><button type="submit">Append response</button><p id="story-review-response-status" role="status"></p></form>`;
  }else html+='<p>No assessment is recorded for this source Card.</p>';
  $('#story-review-inspector').innerHTML=html;
  bindStoryReviewDeferred();
  for(const [selector,eventId] of [['#story-review-source-packet',finding?.data.source.wrapper.packetEventId],['#story-review-source-report',finding?.data.source.wrapper.reportEventId],['#story-review-source-response-bundle',responseBundleId]]){
    const packet=$(selector);
    packet?.addEventListener('toggle',async()=>{if(!packet.open||packet.dataset.loaded)return;packet.dataset.loaded='loading';const output=packet.querySelector('[data-packet-content]');try{const e=await api(`${storyReviewRoot()}/events/${encodeURIComponent(eventId)}`,{cache:'no-store'});output.textContent=e.data.content;packet.dataset.loaded='true';}catch(error){output.textContent=`Source read failed: ${error.message}. Close and reopen to retry.`;delete packet.dataset.loaded;}});
  }
  $('#story-review-card-select').addEventListener('change',e=>{const chosen=m.cards.find(c=>c.cardId===e.target.value);location.hash=storyReviewLink({card:chosen.cardId,finding:chosen.findingEventId,block:null,focus:null});});
  $('#story-review-finding')?.addEventListener('change',e=>{location.hash=storyReviewLink({finding:e.target.value});});
  $$('#story-review-inspector [data-reader-anchor]').forEach(link=>link.addEventListener('click',async e=>{e.preventDefault();const a=m.annotations.find(a=>a.id===link.dataset.readerAnchor);const data=await api(`${storyReviewRoot()}/reader/${encodeURIComponent(storyReview.pin)}/chapters/${encodeURIComponent(a.chapterId)}`);const block=data.blocks.find(b=>b.start<a.end&&b.end>a.start);location.hash=storyReviewLink({chapter:a.chapterId,card:a.cardId,finding:a.findingEventId,block:block?.id||null});}));
  $('#story-review-response')?.addEventListener('submit',appendStoryReviewResponse);
}
async function appendStoryReviewResponse(event){
  event.preventDefault();const form=event.currentTarget,button=form.querySelector('button'),status=$('#story-review-response-status');button.disabled=true;
  const data={findingEventId:storyReview.finding,summary:form.elements.summary.value,rationale:form.elements.rationale.value,supersedesEventId:null};const choice=form.elements.decision.value;const fingerprint=JSON.stringify({project:storyReview.project,data,choice});
  try{
    if(storyReview.pending?.fingerprint!==fingerprint){const key='reader-response-'+crypto.randomUUID();const commands=[{schemaVersion:'hapa.critique-journal-command.v1',kind:'response-added',idempotencyKey:key,data}];if(choice){const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify({key,project:storyReview.project})));const id='critique-'+[...new Uint8Array(bytes)].map(b=>b.toString(16).padStart(2,'0')).join('').slice(0,32);commands.push({schemaVersion:'hapa.critique-journal-command.v1',kind:'decision-recorded',idempotencyKey:'decision-'+key,data:{...data,decision:choice,responseEventId:id}});}storyReview.pending={fingerprint,commands};}
    status.textContent='Appending your response to immutable history…';const result=await api(storyReviewRoot(),{method:'POST',body:JSON.stringify({commands:storyReview.pending.commands})});if(result.ok!==true)throw new Error('Append was not confirmed');await routeStoryReview(true);$('#story-review-response-status').textContent=`Saved · ${result.appended} appended, ${result.deduplicated} deduplicated.`;
  }catch(error){status.textContent=`Append not confirmed: ${error.message}. Your text is retained; retry uses the same keys.`;}finally{button.disabled=false;}
}
document.addEventListener('DOMContentLoaded',initStoryReview);
window.addEventListener('hashchange',()=>{if(storyReview.initializing)routeStoryReview();});
