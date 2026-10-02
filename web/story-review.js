/* Readable source text and review lineage use the canonical journal API/writer. */
const storyReview={project:null,pin:null,chapter:null,card:null,finding:null,block:null,note:null,routingView:false,manifest:null,chapterData:null,detail:null,projects:[],pending:null,load:0,initialized:false,initializing:null};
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
const storyReviewLink=(changes={})=>{const s={...storyReview,...changes};return '#read-review/'+[s.project,s.pin,s.chapter,s.card,s.finding,s.block,s.note].map(v=>encodeURIComponent(v||'')).join('/');};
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
  if(receipt.schemaVersion==='hapa.editorial-alternative-receipt.v1')return `<p>${storyReviewText(receipt.rationale)}</p>`+storyReviewLazy(`${receipt.changeId} · proposed before/after (unapplied)`,()=>storyReviewAlternative(receipt));
  if(receipt.schemaVersion==='hapa.editorial-plan-receipt.v1')return storyReviewLazy('Read the unapplied p0001 editorial plan',()=>storyReviewDocument(receipt.planText));
  if(receipt.schemaVersion==='hapa.editorial-document-part.v1')return storyReviewLazy(`Unapplied comparison document · part ${receipt.part}/${receipt.parts}`,()=>storyReviewDocument(receipt.text));
  if(receipt.schemaVersion==='hapa.editorial-response-receipt.v1')return `<p>${storyReviewText(receipt.rationale)}</p><p>Proposed alternatives: ${esc(receipt.changeIds.join(', '))}. Human decision pending.</p>`;
  return `<p>${storyReviewText(event.data.rationale)}</p>`;
}
function renderStoryReviewEditorial(){
  const section=$('#story-review-editorial'),proposals=storyReview.manifest.editorialProposals||[];section.hidden=!proposals.length;
  section.innerHTML='<h3>Unapplied editorial proposals</h3>'+proposals.map((p,i)=>`<details data-editorial-proposal="${i}"><summary>${esc(p.proposalId)} · ${p.alternatives.length} alternatives · machine proposals, awaiting decision</summary><div></div></details>`).join('');
  section.querySelectorAll('[data-editorial-proposal]').forEach(detail=>detail.addEventListener('toggle',()=>{
    if(!detail.open||detail.dataset.loaded)return;const p=proposals[Number(detail.dataset.editorialProposal)];detail.dataset.loaded='true';const body=detail.querySelector('div');
    body.innerHTML=`<p class="reader-notice">Unapplied · unaccepted · unreassessed. The selected manuscript stays unchanged.</p>${p.plan?`<h4>Editorial plan</h4>${storyReviewDocument(p.plan.planText)}<p>${esc(p.plan.countsLimit)}</p>`:'<p>Plan record is missing.</p>'}`+p.alternatives.map((a,i)=>`<details data-editorial-change="${i}"><summary>${esc(a.changeId)} · Chapter ${esc(a.chapter)} · ${esc(a.rationale)}</summary><div></div></details>`).join('')+`<details data-editorial-comparison><summary>Read the full original before/after comparison</summary><div></div></details><p>Proposal source ${esc(p.sourceSha256)}. Every record remains in canonical append-only history.</p>`;
    body.querySelectorAll('[data-editorial-change]').forEach(d=>d.addEventListener('toggle',()=>{if(d.open&&!d.dataset.loaded){d.querySelector('div').innerHTML=storyReviewAlternative(p.alternatives[Number(d.dataset.editorialChange)]);d.dataset.loaded='true';}}));
    body.querySelector('[data-editorial-comparison]').addEventListener('toggle',event=>{const d=event.currentTarget;if(d.open&&!d.dataset.loaded){d.querySelector('div').innerHTML=p.beforeAfterText?storyReviewDocument(p.beforeAfterText):'<p>Comparison document is missing or incomplete; no replacement text inferred.</p>';d.dataset.loaded='true';}});
  }));
}

function openIntendedStoryReview(){
  const target=storyReview.manifest?.readingTarget;const link=storyReviewLink({pin:target?.manuscriptEventId||null,chapter:'chapter-01',card:null,finding:null,block:null,note:null});
  if(location.hash===link)routeStoryReview(true);else location.hash=link;
}
function renderReadingTarget(){
  const m=storyReview.manifest,t=m.readingTarget;
  $('#story-reading-target-label').innerHTML=t?`<h3>Intended reading draft: ${esc(t.revisionLabel)}</h3><p><b>${t.narrativeWordCount.toLocaleString()} narrative words · ${t.chapterCount} chapters</b> · ${esc(t.stage)}</p><p class="reading-view-state">${m.viewingIntendedDraft?'You are reading the intended current draft.':`You are viewing a historical/other snapshot: ${esc(m.revisionLabel)}. The intended reading draft remains ${esc(t.revisionLabel)}.`}</p><small>Reading intent only. Human approval and canon acceptance remain separate.</small>`:'<h3>No intended reading target selected</h3><p>This project currently shows a pinned snapshot.</p>';
  $('#story-return-current').hidden=!t||m.viewingIntendedDraft;
  updateStoryReviewReadingOffset();
  $('#story-reading-timeline').innerHTML=m.historyTimeline.map(item=>`<li><a href="${esc(storyReviewLink({pin:item.manuscriptEventId,chapter:'chapter-01',card:null,finding:null,block:null,note:null}))}">${esc(item.kind==='initial-draft'&&item.revisionLabel==='r0004'?'Initial draft · about 10k words':item.kind==='initial-critiques'?`${item.count} initial Card reviews`:item.kind==='intended-draft'?`Rewritten ${item.revisionLabel} · ${item.wordCount.toLocaleString()} words`:item.kind==='reassessments'?`${item.count} reassessments`:`${item.count} unapplied alternatives`)}</a></li>`).join('');
}
function updateStoryReviewReadingOffset(){
  const banner=$('#story-reading-target');
  $('#view-read-review').style.setProperty('--story-reading-offset',`${parseFloat(getComputedStyle(banner).top)+banner.offsetHeight+14}px`);
}
function showStoryReviewContext(mode){
  $('#story-context-notes-body').hidden=mode!=='notes';$('#story-review-inspector').hidden=mode==='notes';
  $('#story-context-card').setAttribute('aria-pressed',String(mode!=='notes'));$('#story-context-notes').setAttribute('aria-pressed',String(mode==='notes'));
}
function renderStoryReviewNotes(){
  const data=storyReview.chapterData;const index=data.blocks.findIndex(b=>b.kind==='heading'&&b.title.toLowerCase()==='source notes');
  const notes=index<0?[]:data.blocks.slice(index+1);$('#story-context-notes-body').innerHTML=`<h3>Chapter notes & references</h3><p>Exact notes in ${esc(data.revisionLabel)} · ${esc(data.chapter.title)}</p>`+notes.map(b=>`<article id="reader-note-${esc(b.id)}" class="reader-note">${storyReviewDocument(b.text)}</article>`).join('')+(notes.length?'':'<p>This chapter contains no source-notes section. Card sources remain in the Wisdom panel.</p>');
  if(storyReview.note){showStoryReviewContext('notes');const note=notes.find(b=>new RegExp('(^|[^A-Za-z0-9])'+storyReview.note+'([^A-Za-z0-9]|$)').test(b.text));if(note){const e=document.getElementById('reader-note-'+note.id);e.classList.add('is-selected');const panel=e.closest('.story-review-inspector');panel.scrollTop+=e.getBoundingClientRect().top-panel.getBoundingClientRect().top-60;}else $('#story-context-notes-body').innerHTML+=`<p>Reference ${esc(storyReview.note)} is not located in this chapter’s pinned notes. No external source match is inferred.</p>`;}else showStoryReviewContext('card');
}
function storyReviewProseText(text){
  return storyReviewText(text).replace(/\[([A-Z][A-Z0-9]*\d(?:\s*,\s*[A-Z][A-Z0-9]*\d)*)\]/g,(whole,ids)=>`<button type="button" class="reader-reference-link" data-reader-reference="${esc(ids.split(',')[0].trim())}">${whole}</button>`);
}

function updateStoryReviewSidebar(){
  const m=storyReview.manifest;if(!m||state.projectId!==m.projectId)return;
  $('#active-project-name').textContent=m.projectName;
  $('#active-project-kind').textContent=m.readingTarget?`Intended: ${m.readingTarget.revisionLabel} · ${m.readingTarget.narrativeWordCount.toLocaleString()} words${m.viewingIntendedDraft?'':` · Viewing ${m.revisionLabel}`}`:`${m.revisionLabel} review snapshot · ${m.chapters.filter(c=>!c.frontMatter).length} chapters`;
}
function ensureStoryReviewBindings(){
  if(storyReview.initialized)return;storyReview.initialized=true;
  $('#story-review-project').addEventListener('change',e=>{location.hash=storyReviewLink({project:e.target.value,pin:null,chapter:null,card:null,finding:null,block:null});});
  $('#story-review-revision').addEventListener('change',e=>{location.hash=storyReviewLink({pin:e.target.value,chapter:null,block:null});});
  $('#story-review-search').addEventListener('input',renderStoryReviewNavigation);
  $('#story-review-refresh').addEventListener('click',()=>routeStoryReview(true));
  $('[data-view="read-review"]').addEventListener('click',()=>{if(!storyReview.routingView)openIntendedStoryReview();});
  $('#story-return-current').addEventListener('click',openIntendedStoryReview);
  $('#story-context-card').addEventListener('click',()=>{if(storyReview.note)location.hash=storyReviewLink({note:null});else showStoryReviewContext('card');});
  $('#story-context-notes').addEventListener('click',()=>showStoryReviewContext('notes'));
  new ResizeObserver(updateStoryReviewReadingOffset).observe($('#story-reading-target'));
  $$('.nav-item:not([data-view="read-review"])').forEach(b=>b.addEventListener('click',()=>{if(!state.capabilities)refreshAll();}));
}
async function initStoryReview(){
  ensureStoryReviewBindings();
  if(storyReview.initializing)return storyReview.initializing;
  storyReview.initializing=(async()=>{
    const data=await api('/v1/projects');storyReview.projects=data.items;state.projects=data.items;
    $('#story-review-project').innerHTML='<option value="">Choose a project</option>'+data.items.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');
    const entries=await Promise.all(data.items.map(async p=>{try{return {project:p,manifest:await api(`/v1/projects/${encodeURIComponent(p.id)}/critique-journal/reader`,{cache:'no-store'})};}catch{return null;}}));
    const pinned=entries.filter(e=>e?.manifest.selectedManuscriptEventId);
    $('#story-project-entry').innerHTML=pinned.length?'<b>Read the current draft</b>'+pinned.map(e=>`<p><a href="#read-review/${esc(e.project.id)}/${esc(e.manifest.selectedManuscriptEventId)}/chapter-01">${esc(e.project.name)} · Intended reading draft: ${esc(e.manifest.readingTarget?.revisionLabel||e.manifest.revisionLabel)} · ${e.manifest.readingTarget?.narrativeWordCount?.toLocaleString()||''} narrative words</a></p>`).join(''):'<p>No journal manuscript is pinned yet.</p>';
    if(!storyReview.project)storyReview.project=storyReviewParts()[0]||pinned[0]?.project.id||data.items[0]?.id||null;
    if(storyReviewParts().length)await routeStoryReview();
  })().catch(error=>{$('#story-review-status').textContent=`Read & review unavailable: ${error.message}`;});
  return storyReview.initializing;
}
async function bootStoryReview(){await initStoryReview();}
async function routeStoryReview(force=false){
  const parts=storyReviewParts();if(!parts.length&&!force)return;
  const [project,pin,chapter,card,finding,block,note]=parts;
  const token=++storyReview.load;
  if($('#view-read-review').hidden){storyReview.routingView=true;$('[data-view="read-review"]').click();storyReview.routingView=false;}
  storyReview.project=project||storyReview.project;storyReview.card=card||null;storyReview.finding=finding||null;storyReview.block=block||null;storyReview.note=/^[A-Z][A-Z0-9]{0,15}$/.test(note||'')?note:null;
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
    if(!storyReview.card)storyReview.card=manifest.chapters.find(c=>c.id===storyReview.chapter)?.cardIds[0]||manifest.cards.find(c=>c.cardId==='NAR-001')?.cardId||manifest.cards[0]?.cardId||null;
    const s=manifest.summary;
    $('#story-review-summary').innerHTML=[[manifest.chapters.filter(c=>!c.frontMatter).length,'chapters'],[s.pinnedCards,'source Cards'],[s.findingRecords,'assessment records'],[s.assessmentsForSelectedRevision,`assessments of ${manifest.revisionLabel}`],[s.responses,'responses'],[s.humanDecisions,'human decisions'],[s.outstandingFindings,'findings awaiting a response or human decision'],[s.exactPassageLinks,'exact context links'],[s.unresolvedAnchors,'unresolved references']].map(([n,t])=>`<span><b>${n}</b> ${esc(t)}</span>`).join('');
    $('#story-review-description').textContent=`${manifest.projectName} · ${manifest.revisionLabel} · private pinned manuscript for review. Read a chapter, choose its passage marker, and inspect the applied Card and recoverable rationale beside it.`;
    $('#story-review-unresolved').innerHTML=manifest.unresolvedAnchors.map(u=>`<p><a href="${esc(storyReviewLink({card:u.cardId,finding:u.findingEventId,block:null}))}">${esc(u.cardId)}</a> · ${esc(typeof u.proposal_reference==='string'?u.proposal_reference:JSON.stringify(u.proposal_reference))}: ${esc(u.reason||'Exact location unresolved.')}</p>`).join('')||'<p>No unresolved revision references recorded.</p>';
    $('#story-review-unresolved').innerHTML+=manifest.unlocatedEvidence.length?`<p>${manifest.unlocatedEvidence.length} assessment evidence references have no unique exact location in this snapshot.</p>`+manifest.unlocatedEvidence.map(u=>`<p><a href="${esc(storyReviewLink({card:u.cardId,finding:u.findingEventId,block:null}))}">${esc(u.cardId)}</a> · ${esc(u.reason)}</p>`).join(''):'';
    renderReadingTarget();renderStoryReviewEditorial();
    renderStoryReviewNavigation();
    const data=await api(`${root}/reader/${encodeURIComponent(storyReview.pin)}/chapters/${encodeURIComponent(storyReview.chapter)}`,{cache:'no-store'});if(token!==storyReview.load)return;
    storyReview.chapterData=data;renderStoryReviewProse();renderStoryReviewNotes();
    $('#story-review-status').textContent=`${manifest.revisionLabel} source snapshot · ${manifest.sha256}. ${s.assessmentsForSelectedRevision?`${s.assessmentsForSelectedRevision} assessments bind this exact revision.`:'Reassessment of this revision is pending; earlier scores remain labeled with their original manuscript.'}`;
    if(storyReview.card){await loadStoryReviewCard(storyReview.card,storyReview.finding,token);}else $('#story-review-inspector').innerHTML='<h3>Wisdom beside the manuscript</h3><p>Choose a passage marker or a Card. Every source Card and finding remains available, including those with only a book-level comparison.</p>';
    if(token!==storyReview.load)return;
    if(storyReview.block)document.getElementById(storyReview.block)?.scrollIntoView({behavior:'instant',block:'center'});else if(!storyReview.note)$('#view-read-review-title').scrollIntoView({behavior:'instant',block:'start'});
    storyReview.readyLoad=token;
  }catch(error){if(token===storyReview.load)$('#story-review-status').textContent=`Read & review unavailable: ${error.message}`;}
}
function renderStoryReviewNavigation(){
  const m=storyReview.manifest;if(!m)return;
  $('#story-review-chapters').innerHTML=m.chapters.map(c=>`<button type="button" data-story-chapter="${esc(c.id)}" aria-current="${c.id===storyReview.chapter}">${esc(c.title)}<small>${c.cardIds.length} Cards with exact locations</small></button>`).join('');
  $$('#story-review-chapters button').forEach(b=>b.addEventListener('click',()=>{location.hash=storyReviewLink({chapter:b.dataset.storyChapter,block:null});}));
  const search=$('#story-review-search').value.toLowerCase();
  $('#story-review-cards').innerHTML=m.cards.filter(c=>`${c.cardId} ${c.name}`.toLowerCase().includes(search)).map(c=>`<button type="button" data-story-card="${esc(c.cardId)}" aria-pressed="${c.cardId===storyReview.card}"><b>${esc(c.cardId)}</b> ${esc(c.name)}<small>${c.exactAnchorCount?`${c.exactAnchorCount} exact context links`:'Book-level comparison; no exact marker'}</small></button>`).join('');
  $$('#story-review-cards button').forEach(b=>b.addEventListener('click',()=>{const card=m.cards.find(c=>c.cardId===b.dataset.storyCard);location.hash=storyReviewLink({card:card.cardId,finding:card.findingEventId,block:null});}));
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
  $$('#story-review-prose [data-reader-reference]').forEach(b=>b.addEventListener('click',()=>{location.hash=storyReviewLink({note:b.dataset.readerReference});}));
  $$('#story-review-prose [data-passage-card]').forEach(b=>b.addEventListener('click',()=>{const block=data.blocks.find(p=>p.id===b.dataset.passageBlock);const matches=data.annotations.filter(a=>a.cardId===b.dataset.passageCard&&a.start<block.end&&a.end>block.start);const a=matches.find(a=>a.kind==='assessment-evidence')||matches[0];location.hash=storyReviewLink({card:b.dataset.passageCard,finding:a.findingEventId,block:b.dataset.passageBlock,note:null});}));
}
async function loadStoryReviewCard(card,finding,token){
  $('#story-review-inspector').innerHTML='<p>Loading the exact Card and its review history…</p>';
  const detail=await api(`${storyReviewRoot()}/cards/${encodeURIComponent(card)}`,{cache:'no-store'});if(token!==storyReview.load)return;
  storyReview.detail=detail;const findings=detail.history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind));
  const chosen=findings.find(f=>f.eventId===finding)||findings.findLast(f=>f.data.manuscriptEventId===storyReview.pin)||findings.at(-1);storyReview.finding=chosen?.eventId||null;
  renderStoryReviewInspector(chosen);renderStoryReviewNavigation();
}
function renderStoryReviewInspector(finding){
  storyReviewDeferred.clear();
  const detail=storyReview.detail,m=storyReview.manifest;
  const snapshot=detail.cardSnapshots.find(s=>s.catalogEventId===finding?.data.catalogEventId)||detail;const card=snapshot.cardSnapshot;
  let html=`<label>Wisdom Card lens<select id="story-review-card-select">${m.cards.map(c=>`<option value="${esc(c.cardId)}" ${c.cardId===detail.cardId?'selected':''}>${esc(c.cardId)} · ${esc(c.name)}</option>`).join('')}</select></label><h3>${esc(detail.cardId)} · ${esc(card.name)}</h3><p class="reader-badge">Source Card · ${esc(card.revision.revisionId)}</p>`+storyReviewLazy('Full source Card, protocol and citations',()=>storyReviewValue(card)+`<p>Snapshot ${esc(snapshot.cardSnapshotDigest)}</p>`);
  if(finding){
    const d=finding.data;const original=m.manuscripts.find(p=>p.eventId===d.manuscriptEventId);
    html+=`<label>Assessment history<select id="story-review-finding">${detail.history.filter(e=>['assessment-imported','assessment-corrected','reassessment-imported'].includes(e.kind)).map(e=>`<option value="${esc(e.eventId)}" ${e.eventId===finding.eventId?'selected':''}>#${e.sequence} · ${esc(e.kind)} · ${esc(m.manuscripts.find(p=>p.eventId===e.data.manuscriptEventId)?.revisionLabel||e.data.manuscriptSha256.slice(0,10))}</option>`).join('')}</select></label><p>${esc(d.reportedActor.label)}</p><p class="reader-notice">Assessment of ${esc(original?.revisionLabel||d.manuscriptSha256)}. Reading ${esc(m.revisionLabel)}.${d.manuscriptEventId!==storyReview.pin?(m.cards.find(c=>c.cardId===detail.cardId)?.assessmentManuscriptEventId===storyReview.pin?' A revised-draft reassessment is available in Assessment history.':' Revised-draft reassessment is still pending.'):''}</p><p>Quality ${esc(d.vector.quality_score)} · priority ${esc(d.outputs['priority score'])} · confidence ${esc(d.vector.confidence)}</p>`;
    const responses=detail.history.filter(e=>e.kind==='response-added'&&e.data.findingEventId===finding.eventId);const decisions=detail.history.filter(e=>e.kind==='decision-recorded'&&e.data.findingEventId===finding.eventId);
    html+=`<p id="story-review-selected-response-status">This assessment: ${responses.length} responses · ${decisions.length} human action decisions.${!responses.length?' Response pending. Earlier responses remain linked to their original assessment.':''}</p>`;
    for(const name of ['Diagnosis','one recommended action','preserve note','success test'])html+=`<div class="reader-output"><h4>${esc(name)}</h4>${storyReviewValue(d.outputs[name])}</div>`;
    html+=storyReviewLazy('Full assessment vector, evidence and uncertainty',()=>storyReviewValue(d.vector));
    const anchors=m.annotations.filter(a=>a.cardId===detail.cardId);
    html+='<h4>Linked passages in this manuscript</h4><div class="reader-links">'+(anchors.map(a=>`<a href="${esc(storyReviewLink({chapter:a.chapterId,card:a.cardId,finding:a.findingEventId,block:storyReview.chapterData.chapter.id===a.chapterId?storyReview.chapterData.blocks.find(b=>b.start<a.end&&b.end>a.start)?.id:null}))}" data-reader-anchor="${esc(a.id)}">${esc(m.chapters.find(c=>c.id===a.chapterId)?.title||a.chapterId)} · ${esc(a.kind)}</a>`).join('')||'<p>No exact candidate marker is linked. The whole-book revision comparison is preserved; literal action completion remains unclaimed.</p>')+'</div>';
    html+='<h4>Responses and recoverable history</h4><div class="reader-history">'+detail.history.map(e=>`<article><b>#${e.sequence} · ${esc(e.kind)}</b><p>${esc(e.actorId==='human:authenticated-operator'?'Authenticated human operator':e.actorId==='requester:local-cli'?'Assistant/local requester':e.actorId)} · ${esc(e.recordedAt)}</p>${e.data.summary?`<p>${storyReviewText(e.data.summary)}</p>`:''}${e.kind==='response-added'||e.kind==='action-proposed'||e.kind==='decision-recorded'?storyReviewHistoryRationale(e):''}${e.kind==='decision-recorded'?`<p>Human decision: ${esc(e.data.decision)}</p>`:''}${storyReviewLazy('Immutable event and lineage receipt',()=>`<pre>${esc(JSON.stringify(e,null,2))}</pre>`)}</article>`).join('')+'</div>';
    html+=storyReviewLazy('Baseline → revised manuscript diff',()=>detail.diffs.map(d=>`<pre>${esc(d.diff)}</pre>`).join('')||'<p>No revision comparison recorded.</p>')+`<p><a href="#critique/${esc(m.projectId)}/${esc(detail.cardId)}/${esc(finding.eventId)}">Open full journal record</a></p>`;
    html+=`<form id="story-review-response"><h4>Add your response</h4><label>Response summary<textarea name="summary" required maxlength="20000"></textarea></label><label>Public rationale<textarea name="rationale" required maxlength="20000"></textarea></label><label>Your decision<select name="decision"><option value="">Response only; decision pending</option><option value="accept">Accept proposed action</option><option value="reject">Reject proposed action</option><option value="defer">Defer proposed action</option></select></label><p>Appends as the authenticated human operator. An action decision does not accept manuscript prose.</p><button type="submit">Append response</button><p id="story-review-response-status" role="status"></p></form>`;
  }else html+='<p>No assessment is recorded for this source Card.</p>';
  $('#story-review-inspector').innerHTML=html;
  bindStoryReviewDeferred();
  $('#story-review-card-select').addEventListener('change',e=>{const chosen=m.cards.find(c=>c.cardId===e.target.value);location.hash=storyReviewLink({card:chosen.cardId,finding:chosen.findingEventId,block:null});});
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
