'use strict';
// Inert design prototype. No fetch, storage, provider execution or project writes.
const $ = selector => document.querySelector(selector);
const work = $('#work');
const dialog = $('#dialog');
const state = {page:'write', card:'NAR-007', equipped:'NAR-007', job:'idle', accepted:false, selected:[true,false], detailTrigger:null, scope:'write'};
const cards = [
{id:'NAR-007',name:'Causal Chain Integrity',question:'Can the reader follow why this choice causes what happens next?',guard:'Preserve ambiguity that serves the story. Do not invent motivations.',family:'Narrative craft',source:'Real Card name; illustrative description'},
{id:'DEMO-02',name:'Character intention',question:'Is the character pursuing something the reader can understand?',guard:'Keep the character’s distinctive contradictions.',family:'Character',source:'Synthetic example Card'},
{id:'DEMO-03',name:'Promise and payoff',question:'Which expectation is introduced, advanced or fulfilled?',guard:'An unresolved promise can be intentional.',family:'Narrative craft',source:'Synthetic example Card'},
{id:'DEMO-04',name:'Point of view',question:'Who perceives this moment, and what can they know?',guard:'Do not flatten purposeful distance or uncertainty.',family:'Character',source:'Synthetic example Card'},
{id:'DEMO-05',name:'Scene movement',question:'What is different by the end of the scene?',guard:'Quiet changes matter too.',family:'Narrative craft',source:'Synthetic example Card'},
{id:'DEMO-06',name:'World consequence',question:'Does the setting change the available choices?',guard:'Do not add rules unsupported by the source.',family:'World',source:'Synthetic example Card'},
{id:'DEMO-07',name:'Voice preservation',question:'Does a proposed edit still sound like this narrator?',guard:'Fluency is not the same as a distinctive voice.',family:'Revision',source:'Synthetic example Card'},
{id:'DEMO-08',name:'Reader orientation',question:'Can the reader locate the action without excess explanation?',guard:'Protect deliberate disorientation.',family:'Revision',source:'Synthetic example Card'},
{id:'DEMO-09',name:'Time and sequence',question:'Are story time and telling order distinguishable?',guard:'A nonlinear order is not inherently an error.',family:'Narrative craft',source:'Synthetic example Card'},
{id:'DEMO-10',name:'Meaningful uncertainty',question:'Which unknown is drawing the reader onward?',guard:'Avoid explaining every mystery.',family:'Narrative craft',source:'Synthetic example Card'},
{id:'DEMO-11',name:'Relationship pressure',question:'How does this exchange change obligation or trust?',guard:'A relationship is more than a sentiment score.',family:'Character',source:'Synthetic example Card'},
{id:'DEMO-12',name:'Revision restraint',question:'What is the smallest useful change?',guard:'Preserve the source when there is no evidenced gain.',family:'Revision',source:'Synthetic example Card'}
];
const esc = value => String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const announce = text => { $('#announcement').textContent=text; };
const heading = (eyebrow,title,subtitle,actions='') => '<div class="page-heading"><div><div class="eyebrow">'+eyebrow+'</div><h1>'+title+'</h1><p>'+subtitle+'</p></div>'+actions+'</div>';
function openDialog(title,body){
 state.detailTrigger=document.activeElement; $('#dialog-title').textContent=title; $('#dialog-body').innerHTML=body;
 if(!dialog.open)dialog.showModal();
}
dialog.addEventListener('close',()=>{if(state.detailTrigger?.isConnected)state.detailTrigger.focus();});
$('#close-dialog').onclick=()=>dialog.close();
function route(page,focus=true){
 state.page=page;
 document.querySelectorAll('[data-page]').forEach(button=>{if(button.dataset.page===page)button.setAttribute('aria-current','page');else button.removeAttribute('aria-current');});
 work.innerHTML=pages[page](); work.scrollTop=0;
 bind[page]?.();
 if(focus)work.focus();
 announce('Workspace: '+page);
}
const sourceText = 'Mara turned off the lamp. A boat crossed the reef below. She put the key in her pocket and left the tower.';
function writePage(){return '<section class="page">'+heading('WRITE / SCENE 03','The signal','A bounded scene. One useful next step.', '<button id="choose-card" class="hapa-btn">Choose a Card</button>')+
'<div class="split"><article class="canvas" aria-label="Selected source scene"><div class="meta"><span>SOURCE · CHAPTER 3</span><span>'+ (state.accepted?'DEMO MAIN v13':'DEMO MAIN v12')+'</span></div><div class="prose"><h2>The signal</h2><p>The lighthouse had kept its promise for eighty years. At dusk, even in summer, someone climbed the stairs and turned its eye toward the sea.</p><p>That evening, the stairs were wet. Mara carried the lantern with both hands, though the flame had gone out halfway up.</p><p class="highlight">'+(state.accepted?'Mara turned off the lamp, trusting the darkness to hide the boat as it crossed the reef below. She put the key in her pocket and left the tower.':sourceText)+'</p><p>At the bottom of the steps she stopped to listen. Beyond the harbor wall, a bell rang twice.</p></div><div class="inline-note">Selected scope: highlighted passage · three sentences. Surrounding paragraphs are read-only context in this demo.</div></article>'+
'<aside class="inspector" aria-label="Scene guidance"><section class="hapa-panel"><p class="micro">NEXT USEFUL ACTION</p><h2>Make the cause visible</h2><p>Try one focused reading of the selected passage. A result will become a proposal you can compare.</p><div class="row"><span>Selected Card</span><b>'+esc(state.equipped)+'</b></div><div class="row"><span>Working set</span><b>1 of 3</b></div><button class="hapa-btn primary" id="start">Preview analysis</button><p style="margin-top:12px;font-size:11px">Demo only. Your source stays unchanged.</p></section><section class="hapa-panel"><p class="micro">WHAT TO PROTECT</p><h3>Mara’s motive can stay ambiguous.</h3><p>Clarify the relationship between her action and the boat without explaining her whole plan.</p><button class="subtle" id="source-evidence">See source evidence →</button></section><section class="hapa-panel"><span class="badge">2 example changes</span><h3 style="margin-top:12px">A proposal is waiting</h3><p>Compare exact words and accept only the change you want.</p><button id="open-review" class="subtle">Open review →</button></section></aside></div></section>';}
function detailMarkup(card){return '<article class="hapa-card library-detail" data-card-type="protocol" data-granularity="detail" data-state="selected"><span class="badge info">'+esc(card.id)+'</span><h2>'+esc(card.name)+'</h2><p>'+esc(card.question)+'</p><button class="hapa-btn primary" id="equip">Use this Card · return to scene</button><h3>Protect</h3><p>'+esc(card.guard)+'</p><h3>Evidence strength</h3><span class="badge">Usefulness not measured</span><p style="margin-top:12px">This prototype makes no literary-quality claim.</p><h3>Why it appears</h3><p>Browsing '+esc(card.family)+'. Selecting a Card does not execute a model or accept a change.</p><details class="receipt"><summary>Source &amp; technical receipt</summary><dl><dt>Source</dt><dd>'+esc(card.source)+'</dd><dt>Owner</dt><dd>Design prototype</dd><dt>Updated</dt><dd>2026-09-20</dd><dt>Revision</dt><dd>demo-v1 · no runtime binding</dd></dl></details></article>';}
function cardsPage(){return '<section class="page">'+heading('CARDS','Find a useful technique','Choose with context. Your working set stays small.')+
'<div class="toolbar"><label for="search">Find a Card</label><input id="search" type="search" placeholder="Search name, question or family" autocomplete="off"><label for="family">Family</label><select id="family"><option>All families</option><option>Narrative craft</option><option>Character</option><option>Revision</option><option>World</option></select><span id="results-count" class="badge info">12 demo records</span></div><div class="split library-layout"><div class="collection" id="collection" aria-label="Searchable Card collection" tabindex="0"></div><aside class="inspector" id="card-detail" aria-label="Selected Card"></aside></div></section>';}
function renderCards(){
 const q=$('#search').value.toLowerCase(),family=$('#family').value;
 const filtered=cards.filter(c=>(c.name+' '+c.id+' '+c.question+' '+c.family).toLowerCase().includes(q)&&(family==='All families'||c.family===family));
 $('#results-count').textContent=filtered.length+' of 12 demo records';
 $('#collection').innerHTML=filtered.length?filtered.map(c=>'<button class="hapa-card record" data-card-type="protocol" data-granularity="mini" data-state="'+(state.card===c.id?'selected':'idle')+'" data-card="'+c.id+'" aria-pressed="'+(state.card===c.id)+'"><span class="id">'+c.id+' · '+c.family+'</span><h3>'+c.name+'</h3><p>'+c.question+'</p><small>'+c.source+'</small></button>').join(''):'<div class="empty"><h2>No matching Cards</h2><p>Your collection is still here. Try fewer filters.</p><button id="clear-search">Clear filters</button></div>';
 $('#clear-search')?.addEventListener('click',()=>{$('#search').value='';$('#family').value='All families';renderCards();$('#search').focus();});
 document.querySelectorAll('[data-card]').forEach(button=>button.onclick=()=>selectCard(button.dataset.card));
 const selected=cards.find(c=>c.id===state.card);
 $('#card-detail').innerHTML=detailMarkup(selected);bindEquip();
}
function bindEquip(){document.querySelectorAll('#equip').forEach(button=>button.onclick=()=>{state.equipped=state.card;if(dialog.open)dialog.close();route('write');announce(state.equipped+' selected. Returned to scene; no run started.');});}
function selectCard(id){
 state.card=id;
 document.querySelectorAll('[data-card]').forEach(button=>{const selected=button.dataset.card===id;button.dataset.state=selected?'selected':'idle';button.setAttribute('aria-pressed',String(selected));});
 const card=cards.find(c=>c.id===id),markup=detailMarkup(card);
 if(matchMedia('(max-width:899px)').matches){openDialog('Selected Card',markup);bindEquip();}
 else{$('#card-detail').innerHTML=markup;$('#card-detail').scrollTop=0;bindEquip();}
 announce(card.name+' selected. Detail available.');
}
function storyPage(){return '<section class="page">'+heading('STORY','What the scene establishes','Facts, inferences and open questions stay distinct.')+'<div class="split"><div class="canvas" style="padding:12px 20px"><table class="story-table"><thead><tr><th>Record</th><th>Evidence</th><th class="secondary-col">Scope</th></tr></thead><tbody><tr><td><button data-story="Mara’s action">Mara’s action</button></td><td><span class="badge info">Recorded source</span></td><td class="secondary-col">Scene 03</td></tr><tr><td><button data-story="The boat’s passage">The boat’s passage</button></td><td><span class="badge info">Recorded source</span></td><td class="secondary-col">Scene 03</td></tr><tr><td><button data-story="A hidden motive">A hidden motive</button></td><td><span class="badge memory">Inference</span></td><td class="secondary-col">Unreviewed</td></tr></tbody></table><div class="inline-note" style="margin-top:20px">The table is the primary accessible view. Graph and timeline views will use these same records and source links.</div></div><aside class="inspector" id="story-inspector"><section class="hapa-panel"><p class="micro">SELECT A STORY RECORD</p><h2>Start with its source</h2><p>Inspect what the text establishes before considering an interpretation.</p></section></aside></div></section>';}
function evidence(title='Source evidence'){
 const content='<span class="badge info">Synthetic source · Main v12</span><blockquote>'+esc(sourceText)+'</blockquote><p>Owner: design fixture. Scope: Chapter 3, scene 03, paragraph 3. No real manuscript or memory source is accessed.</p><div class="inline-note">The cause linking the lamp and the boat is an interpretation. The source does not establish Mara’s intention.</div><button id="back-scene" class="hapa-btn primary" style="margin-top:20px">Open scene</button>';
 openDialog(title,content);$('#back-scene').onclick=()=>{dialog.close();route('write');};
}
function reviewPage(){return '<section class="page">'+heading('REVIEW / PROPOSAL 01','Keep the changes you mean','Example proposal · based on Main v12 · source unchanged until a demo decision.')+
(state.accepted?'<section class="hapa-panel"><span class="badge success">Demo decision recorded</span><h2 style="margin-top:16px">One selected change accepted into sample v13</h2><p>The other hunk was not applied. This is in-memory prototype state; no manuscript was written.</p><div class="actions"><button id="view-accepted" class="primary">View sample v13</button><button id="undo">Undo demo decision</button></div></section>':
'<div class="review-body"><section class="hapa-panel"><div class="hunk-head"><h3>01 · Connect the action to its consequence</h3><label><input id="hunk-0" type="checkbox" '+(state.selected[0]?'checked':'')+'>Include change 1</label></div><div class="diff"><article><p class="micro">BASELINE · MAIN v12</p><p>Mara turned off the lamp. <del>A boat crossed the reef below.</del></p></article><article class="proposed"><p class="micro">PROPOSED · NOT ACCEPTED</p><p>Mara turned off the lamp<ins>, trusting the darkness to hide the boat as it crossed the reef below.</ins></p></article></div><p style="margin-top:16px">Reason: makes the immediate cause legible. Risk: adds an intention that is not established in the source.</p><button id="review-evidence" class="subtle">Inspect evidence and interpretation →</button></section><section class="hapa-panel"><div class="hunk-head"><h3>02 · Add an emotional explanation</h3><label><input id="hunk-1" type="checkbox" '+(state.selected[1]?'checked':'')+'>Include change 2</label></div><div class="diff"><article><p class="micro">BASELINE · MAIN v12</p><p>She put the key in her pocket and left the tower.</p></article><article class="proposed"><p class="micro">PROPOSED · NOT ACCEPTED</p><p>She put the key in her pocket and left the tower<ins>, ashamed of what she had done.</ins></p></article></div><div class="inline-note" style="margin-top:16px">Voice/canon warning: invents Mara’s emotional state. This change starts deselected.</div></section><div class="review-actions"><div><strong id="selection-summary">1 of 2 changes selected</strong><p>Creates a new sample version. Original remains available.</p></div><div class="actions"><button id="defer">Defer proposal</button><button id="accept" class="hapa-btn primary">Accept selected · demo</button></div></div></div>')+'</section>';}
function updateSelection(){
 state.selected=[$('#hunk-0').checked,$('#hunk-1').checked];
 const n=state.selected.filter(Boolean).length;$('#selection-summary').textContent=n+' of 2 changes selected';$('#accept').disabled=n===0;
}
function learnPage(){return '<section class="page">'+heading('LEARN / EXPERIMENTS','Test one idea','A small comparison before a bigger claim.')+
'<div class="steps"><span class="active">01 Set up</span><span>02 Run</span><span>03 Compare</span><span>04 Record evidence</span></div><div class="split"><section class="canvas"><h2>Does a causal bridge help this scene?</h2><p class="muted">Compare the same source with and without one Card. Every output remains a proposal.</p><div class="form-grid"><label>Source<select><option>The signal · Main v12 · selected passage</option></select></label><label>Selected technique<select><option>NAR-007 · Causal Chain Integrity</option></select></label><label>Comparison<select><option>No Card ↔ NAR-007</option></select></label><label>Repeats per arm<select id="repeats"><option value="2">2 · four writer calls maximum</option><option value="1">1 · two writer calls maximum</option></select></label></div><div class="inline-note" style="margin:24px 0">Protected dimensions: voice, causal preservation and unsupported invention. A fluency gain cannot cancel a safety failure.</div><button id="experiment-start" class="hapa-btn primary">Preview experiment</button></section><aside class="inspector"><section class="hapa-panel"><p class="micro">LOCAL BUDGET</p><div class="row"><span>Concurrency</span><b>1</b></div><div class="row"><span>Wall-time ceiling</span><b>20 minutes</b></div><div class="row"><span>Background campaigns</span><b>Off</b></div><p style="margin-top:12px">Illustrative limits. Production preflight must validate exact context, output and reviewer-call ceilings.</p></section><section class="hapa-panel"><span class="badge">Uncalibrated</span><h3 style="margin-top:14px">No quality rating yet</h3><p>Real human judgments, held-out data and uncertainty are needed before making efficacy claims.</p><button id="blind-demo" class="subtle">Explore blind comparison →</button></section></aside></div></section>';}
const pages={write:writePage,story:storyPage,cards:cardsPage,review:reviewPage,learn:learnPage};
const bind={
write(){ $('#choose-card').onclick=()=>route('cards');$('#start').onclick=()=>preflight('write');$('#source-evidence').onclick=()=>evidence();$('#open-review').onclick=()=>route('review');},
cards(){renderCards();$('#search').oninput=renderCards;$('#family').onchange=renderCards;},
story(){document.querySelectorAll('[data-story]').forEach(button=>button.onclick=()=>evidence(button.dataset.story));},
review(){
 if(state.accepted){$('#view-accepted').onclick=()=>route('write');$('#undo').onclick=()=>{state.accepted=false;$('#version').textContent='Main · v12 (demo undo)';$('#save-state').textContent='✓ Demo reset';route('review');};return;}
 $('#hunk-0').onchange=updateSelection;$('#hunk-1').onchange=updateSelection;updateSelection();
 $('#review-evidence').onclick=()=>evidence('Why this edit needs judgment');
 $('#defer').onclick=()=>{openDialog('Proposal deferred','<p>The sample proposal stays available for later. No prose changed. Production will preserve the decision actor and reason in its receipt.</p>');};
 $('#accept').onclick=()=>{const n=state.selected.filter(Boolean).length;openDialog('Confirm sample decision','<p>Accept '+n+' selected change'+(n===1?'':'s')+' into the sample branch?</p><div class="inline-note">This demonstrator supports accepting change 1 only. Change 2 is intentionally flagged as unsupported invention.</div><button id="confirm-accept" class="primary" style="margin-top:20px" '+(state.selected[0]&&!state.selected[1]?'':'disabled')+'>Accept change 1 · in-memory demo</button>');$('#confirm-accept').onclick=()=>{state.accepted=true;$('#version').textContent='Main · v13';$('#save-state').textContent='✓ Demo decision only';dialog.close();route('review');announce('One change accepted into sample v13. No file changed.');};};
},
learn(){ $('#experiment-start').onclick=()=>preflight('learn');$('#blind-demo').onclick=blindDemo;}
};
function preflight(scope){
 state.scope=scope;
 openDialog(scope==='learn'?'Preview bounded experiment':'Preview bounded analysis','<span class="badge">No execution in this prototype</span><div class="row"><span>Source</span><b>The signal · Main v12</b></div><div class="row"><span>Card</span><b>'+esc(state.equipped)+'</b></div><div class="row"><span>Runtime</span><b>Local oMLX · illustrative binding</b></div><div class="row"><span>Authority</span><b>Proposal only</b></div><div class="row"><span>Scope</span><b>One selected passage</b></div><p style="margin-top:20px">Production checks exact capability, model revision, source digest and token/time budget here. No automatic fallback or source replacement.</p><button id="simulate" class="primary">Start simulated run</button>');
 $('#simulate').onclick=()=>{state.job='queued';$('#run-count').textContent='1';showActivity();announce('Demo run queued. No model called.');};
}
const jobStates={
idle:['No active run','A run will appear here when you start a simulated analysis.',0],
queued:['Queued','Waiting for local inference. Source remains unchanged.',0],
running:['Running · 2 of 3 units complete','Elapsed: illustrative 24 seconds. No estimated finish time claimed.',2],
partial:['Partial · 2 results saved, 1 failed','Successful results are preserved. Retry targets the failed unit only.',2],
'stop-requested':['Stop requested','Waiting for acknowledgement. The model may still be working.',2],
cancelled:['Stopped · partial results preserved','A confirmed cancellation is different from a stop request.',2],
offline:['Local AI unavailable','Your draft is safe. Writing and saved evidence remain available.',0],
stale:['Source changed','This proposal references an older version. Acceptance must wait for a new comparison.',3],
succeeded:['Proposal ready','Generation is complete. Source text is still unchanged.',3]
};
function showActivity(){
 const [title,message,progress]=jobStates[state.job];
 openDialog('Activity & recovery','<span class="badge '+(['partial','offline','stale'].includes(state.job)?'error':'info')+'">SIMULATED STATE</span><h2 style="margin-top:18px">'+title+'</h2><p>'+message+'</p><progress max="3" value="'+progress+'" aria-label="Simulated units complete"></progress><div class="row"><span>Scope</span><b>The signal · Main v12</b></div><div class="row"><span>Saved source changes</span><b>None</b></div><label for="demo-state">Explore a state</label><select id="demo-state">'+Object.entries(jobStates).map(([key,[label]])=>'<option value="'+key+'" '+(key===state.job?'selected':'')+'>'+label+'</option>').join('')+'</select><div class="actions" style="margin-top:20px">'+(state.job==='queued'?'<button id="advance" class="primary">Simulate progress</button>':'')+(['running','partial'].includes(state.job)?'<button id="stop-run">Request stop · demo</button>':'')+(state.job==='partial'?'<button id="retry-run" class="primary">Retry failed unit · demo</button>':'')+(state.job==='stop-requested'?'<button id="confirm-stop">Simulate stop acknowledgement</button>':'')+(state.job==='succeeded'?'<button id="result" class="primary">Review proposal</button>':'')+'</div><details class="receipt"><summary>Technical receipt</summary><p>demo-run-001 · attempt '+(state.job==='partial'?'1':'1')+' · UI-only state. No durable run, provider call or cancellation request exists.</p></details>');
 $('#demo-state').onchange=event=>{state.job=event.target.value;showActivity();announce(jobStates[state.job][0]);};
 const change=key=>()=>{state.job=key;showActivity();announce(jobStates[key][0]);};
 $('#advance')?.addEventListener('click',change('running'));$('#stop-run')?.addEventListener('click',change('stop-requested'));$('#retry-run')?.addEventListener('click',change('running'));$('#confirm-stop')?.addEventListener('click',change('cancelled'));
 $('#result')?.addEventListener('click',()=>{dialog.close();route('review');});
}
function blindDemo(){
 openDialog('Blind comparison · illustrative','<p>Model and treatment identities stay hidden until a judgment is recorded. This demo uses synthetic alternatives.</p><blockquote><b>Variant A</b><br>Mara turned off the lamp. A boat crossed the reef below.</blockquote><blockquote><b>Variant B</b><br>Mara turned off the lamp, trusting the darkness to hide the boat as it crossed the reef below.</blockquote><label for="judgment">Your judgment</label><select id="judgment"><option value="">Choose…</option><option>A works better</option><option>B works better</option><option>Tie</option><option>Cannot judge</option></select><button id="seal" class="primary" style="margin-top:20px">Record demo judgment and reveal</button>');
 $('#seal').onclick=()=>{if(!$('#judgment').value){$('#judgment').focus();announce('Choose a judgment first.');return;}const judgment=$('#judgment').value;openDialog('Demo judgment recorded','<span class="badge">Uncalibrated · local UI only</span><p style="margin-top:16px">'+esc(judgment)+'</p><p>A: baseline sample. B: illustrative causal bridge. No real human-calibration dataset or quality rating was created.</p>');};
}
function runtime(){
 openDialog('Runtime & capability','<span class="badge info">Illustrative readiness panel</span><div class="row"><span>Runtime</span><b>oMLX · local</b></div><div class="row"><span>Model</span><b>Exact ID shown at runtime</b></div><div class="row"><span>Bounded writing</span><b>Demo ready</b></div><div class="row"><span>Avatar Registry seats</span><b>Not bound in demo</b></div><div class="row"><span>Literary quality</span><b>Not measured</b></div><p style="margin-top:20px">Production shows current canary timestamp and exact model revision. Provider readiness alone does not prove independent Avatar participation or writing quality.</p>');
}
$('#activity').onclick=showActivity;$('#runtime').onclick=runtime;
$('#settings').onclick=()=>openDialog('Settings & recovery','<p>Production settings group model/capability configuration, identity and privacy, complete-project export, and backup/restore. Restore previews project/version effects before writing.</p><div class="inline-note">This design prototype cannot read or alter a database, model configuration or source file.</div>');
$('#reset').onclick=()=>{if(dialog.open)dialog.close();Object.assign(state,{card:'NAR-007',equipped:'NAR-007',job:'idle',accepted:false,selected:[true,false]});$('#version').textContent='Main · v12';$('#save-state').textContent='✓ Sample saved';$('#run-count').textContent='0';route('write');};
document.querySelectorAll('[data-page]').forEach(button=>button.onclick=()=>route(button.dataset.page));
document.addEventListener('keydown',event=>{if(event.key==='/'&&!dialog.open&&!/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName)&&state.page==='cards'){event.preventDefault();$('#search').focus();}});
route('write',false);

