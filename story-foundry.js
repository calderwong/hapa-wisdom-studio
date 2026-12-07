/* Native Story Foundry. All durable changes use the Studio owner writer. */
const foundry = {project:null, tab:'overview', selected:null, data:null, detail:null, revision:null, load:0, bound:false, session:null, drafts:{}, routing:false, epubBusy:false};
const foundryTabs = {overview:'Overview',plot:'Plot',continuity:'Continuity & Wiki',system:'System & progression',map:'Concept map',chapters:'Chapters',characters:'Characters',world:'Songs & Lore',questions:'Questions',discussion:'Discussion',progress:'Progress'};
const foundryTypes = {plot:['plan','act','critique'],chapters:['chapter'],characters:['character'],world:['song','lore','concept','source'],questions:['question']};
const foundryRoot = () => `/v1/projects/${encodeURIComponent(foundry.project)}/story-foundry`;
const foundryHash = (tab='overview',record='') => '#story-foundry/'+[foundry.project,tab,record].map(v=>encodeURIComponent(v||'')).join('/');
const foundryRecords = () => foundry.data?.records || [];
const foundryRecord = id => foundryRecords().find(r=>r.id===id);
const foundryTabFor = r => foundryContinuityRecord(r)?'continuity':foundrySystemRecord(r)?'system':r?.type==='chapter'?'chapters':r?.type==='character'?'characters':r?.type==='question'?'questions':['song','lore','concept','source'].includes(r?.type)?'world':'plot';
const foundryStamp = v => new Date(v).toLocaleString(undefined,{month:'short',day:'numeric',hour:'numeric',minute:'2-digit'});
const foundryHuman = actor => actor==='human:authenticated-operator';

async function foundrySession() {
  if (!foundry.session) foundry.session=(async()=>{
    const response=await fetch('/session/first-party',{method:'POST',credentials:'same-origin',cache:'no-store',headers:{'X-Hapa-Intent':'first-party-session'}});
    if(!response.ok)throw new Error('The local writing session could not be established. Reload the Studio on its loopback address.');
  })().finally(()=>{foundry.session=null;});
  return foundry.session;
}
async function foundryApi(path, options={}, retry=true) {
  const method=options.method||'GET', headers={'Content-Type':'application/json',...(options.headers||{})};
  if(method!=='GET')headers['X-Hapa-CSRF']=browserCsrfToken();
  const response=await fetch(path,{...options,method,headers,credentials:'same-origin',cache:'no-store'});
  const result=await response.json().catch(()=>({}));
  if(retry&&((response.status===401&&result.code==='authentication_required')||(response.status===403&&result.code==='csrf_validation_failed'))){await foundrySession();return foundryApi(path,options,false);}
  if(!response.ok){const error=new Error(result.error||`Request failed (${response.status})`);error.code=result.code;throw error;}
  return result;
}
function foundryEpubReady(){const d=foundry.data;return Boolean(d&&d.projectId===foundry.project&&d.counts.chapters>0&&d.counts.writtenChapters===d.counts.chapters);}
function updateFoundryEpubButton(){
  const button=$('#foundry-download-epub');
  button.disabled=foundry.routing||foundry.epubBusy||!foundryEpubReady();
  button.textContent=foundry.epubBusy?'Preparing EPUB…':'Download EPUB';
  button.setAttribute('aria-busy',String(foundry.epubBusy));
  button.title=foundryEpubReady()?'Download the latest saved chapters, without notes or planning records. Read on Kindle using Send to Kindle.':'Finish drafting every planned chapter to download the complete sequence.';
}
function foundryEpubFilename(disposition){
  const encoded=/filename\*=UTF-8''([^;]+)/i.exec(disposition||''),plain=/filename\s*=\s*(?:"([^"]*)"|([^;]+))/i.exec(disposition||'');
  let name=plain?.[1]||plain?.[2]||'story-of-hapa.epub';
  if(encoded){try{name=decodeURIComponent(encoded[1].trim());}catch{/* Use the plain filename when encoding is malformed. */}}
  name=name.replace(/[\\/:*?"<>|\x00-\x1f\x7f]/g,'_').replace(/[\u202a-\u202e\u2066-\u2069]/g,'').replace(/^[.\s]+|[.\s]+$/g,'').slice(0,180);
  if(!name)name='story-of-hapa';
  return /\.epub$/i.test(name)?name:name+'.epub';
}
async function foundryEpubResponse(path,retry=true){
  const response=await fetch(path,{method:'GET',credentials:'same-origin',cache:'no-store',headers:{Accept:'application/epub+zip'}});
  if(!response.ok){
    const result=await response.json().catch(()=>({}));
    if(retry&&response.status===401&&result.code==='authentication_required'){await foundrySession();return foundryEpubResponse(path,false);}
    throw new Error(result.error||`EPUB download failed (${response.status}). Try again.`);
  }
  if((response.headers.get('Content-Type')||'').split(';')[0].trim().toLowerCase()!=='application/epub+zip')throw new Error('The Studio did not return an EPUB. Try the download again.');
  return response;
}
async function downloadFoundryEpub(){
  if(foundry.routing||foundry.epubBusy||!foundryEpubReady())return;
  const path=foundryRoot()+'/book.epub',title=foundry.data.title||'This story',status=$('#foundry-epub-status');
  foundry.epubBusy=true;updateFoundryEpubButton();status.classList.remove('is-error');status.textContent=`Preparing the saved chapters of ${title}…`;
  try{
    const response=await foundryEpubResponse(path),blob=await response.blob();
    if(!blob.size)throw new Error('The EPUB was empty. Try the download again.');
    const filename=foundryEpubFilename(response.headers.get('Content-Disposition')),count=response.headers.get('X-Story-Chapters'),url=URL.createObjectURL(blob),link=document.createElement('a');
    try{link.href=url;link.download=filename;document.body.appendChild(link);link.click();}finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);}
    const chapters=/^[1-9]\d*$/.test(count||'')?` · ${count} saved chapter${count==='1'?'':'s'}`:'';
    status.textContent=`Download started: ${filename}${chapters}. Open the EPUB with Send to Kindle. Notes and planning records are excluded.`;
  }catch(error){status.classList.add('is-error');status.textContent=error.message;}finally{foundry.epubBusy=false;updateFoundryEpubButton();}
}
function foundryStatus(message,error=false){const node=$('#foundry-status');node.textContent=message;node.classList.toggle('is-error',error);}
function foundryParts(){try{const p=location.hash.slice(1).split('/');return p[0]==='story-foundry'?p.slice(1).map(decodeURIComponent):null;}catch{return null;}}
function foundrySafeLink(raw){try{const u=new URL(raw,location.origin);return ['http:','https:'].includes(u.protocol)?u.href:null;}catch{return null;}}
function foundryInline(value){
  return esc(value).replace(/\[([^\]]+)\]\(([^)]+)\)/g,(_,label,url)=>{const href=foundrySafeLink(url.replaceAll('&amp;','&'));return href?`<a href="${esc(href)}" target="_blank" rel="noopener noreferrer">${label}</a>`:label;})
    .replace(/\*\*([^*]+)\*\*/g,'<strong>$1</strong>').replace(/\*([^*]+)\*/g,'<em>$1</em>').replace(/`([^`]+)`/g,'<code>$1</code>');
}
function foundryTableCells(line){
  const cells=[];let cell='',code=false;
  for(let i=0;i<line.length;i++){
    const c=line[i];
    if(c==='\\'&&line[i+1]==='|'){cell+='|';i++;continue;}
    if(c==='`')code=!code;
    if(c==='|'&&!code){cells.push(cell.trim());cell='';}else cell+=c;
  }
  cells.push(cell.trim());
  if(line.trimStart().startsWith('|'))cells.shift();
  if(line.trimEnd().endsWith('|')&&cells.at(-1)==='')cells.pop();
  return cells;
}
function foundryMarkdown(value){
  const lines=String(value||'').replaceAll('\r\n','\n').split('\n');let out=[],para=[],list=null,code=null;
  const flush=()=>{if(para.length){out.push('<p>'+foundryInline(para.join('\n')).replaceAll('\n','<br>')+'</p>');para=[];}if(list){out.push(`<${list.type}>${list.items.map(t=>'<li>'+foundryInline(t)+'</li>').join('')}</${list.type}>`);list=null;}};
  for(let i=0;i<lines.length;i++){
    const line=lines[i];
    if(line.startsWith('```')){flush();if(code){out.push('<pre><code>'+esc(code.join('\n'))+'</code></pre>');code=null;}else code=[];continue;}
    if(code){code.push(line);continue;}
    if(!line.trim()){flush();continue;}
    const heading=/^(#{1,6})\s+(.+)$/.exec(line);if(heading){flush();const n=Math.min(heading[1].length+1,4);out.push(`<h${n}>${foundryInline(heading[2])}</h${n}>`);continue;}
    if(/^\s*(---+|\*\s*\*\s*\*)\s*$/.test(line)){flush();out.push('<hr>');continue;}
    const divider=foundryTableCells(lines[i+1]||''),head=foundryTableCells(line);
    if(line.includes('|')&&head.length>1&&divider.length===head.length&&divider.every(c=>/^:?-{3,}:?$/.test(c))){
      flush();const rows=[];i+=1;
      while(i+1<lines.length&&lines[i+1].trim()&&lines[i+1].includes('|'))rows.push(foundryTableCells(lines[++i]));
      out.push('<div class="foundry-table-scroll" role="region" aria-label="Scrollable table" tabindex="0"><table><thead><tr>'+head.map(c=>'<th scope="col">'+foundryInline(c)+'</th>').join('')+'</tr></thead><tbody>'+rows.map(r=>'<tr>'+r.map(c=>'<td>'+foundryInline(c)+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>');continue;
    }
    const li=/^\s*(?:([-*])|\d+\.)\s+(.+)$/.exec(line);if(li){if(para.length)flush();const type=li[1]?'ul':'ol';if(list&&list.type!==type)flush();if(!list)list={type,items:[]};list.items.push(li[2]);continue;}
    if(line.startsWith('> ')){flush();out.push('<blockquote>'+foundryInline(line.slice(2))+'</blockquote>');continue;}
    if(list)flush();para.push(line);
  }
  flush();if(code)out.push('<pre><code>'+esc(code.join('\n'))+'</code></pre>');return out.join('');
}
function foundryValue(value){
  if(Array.isArray(value))return '<ul>'+value.map(v=>'<li>'+foundryValue(v)+'</li>').join('')+'</ul>';
  if(value&&typeof value==='object')return '<dl>'+Object.entries(value).map(([k,v])=>'<dt>'+esc(k.replace(/([a-z])([A-Z])/g,'$1 $2'))+'</dt><dd>'+foundryValue(v)+'</dd>').join('')+'</dl>';
  const ref=typeof value==='string'?foundryRecord(value):null;
  return ref?`<a href="${foundryHash(foundry.tab==='map'?'map':foundryTabFor(ref),ref.id)}">${esc(ref.title)}</a>`:`<span>${foundryInline(String(value??''))}</span>`;
}
function foundryFeatured(record) {
  if(record.type==='character')return record.id.startsWith('char-')||!record.id.startsWith('registry-')&&record.status!=='reference';
  const used=new Set(foundryRecords().filter(r=>r.type==='chapter').flatMap(r=>[...(r.fields.songIds||[]),...(r.fields.characterIds||[]),...(r.fields.conceptIds||[]),...(r.fields.loreIds||[]),...r.links]));
  return used.has(record.id)||record.status!=='reference';
}
function foundryFilterList(){
  const query=($('#foundry-filter')?.value||'').toLowerCase(),mode=$('#foundry-seed-filter')?.value||'all',plotMode=$('#foundry-plot-filter')?.value||'all';
  $$('[data-foundry-record]').forEach(a=>{const r=foundryRecord(a.dataset.foundryRecord),featured=foundryFeatured(r);a.hidden=!a.textContent.toLowerCase().includes(query)||(mode==='featured'&&!featured)||(mode==='seeds'&&featured)||(plotMode==='plans'&&r.type==='critique')||(plotMode==='findings'&&r.type!=='critique');});
}
function foundryLabel(r){return r.type==='chapter'&&!/^\d{1,3}\s*[.·:-]/.test(r.title)?`${String(r.order).padStart(2,'0')} · ${r.title}`:r.title;}
function foundryTag(r){const status=r.type==='question'?(foundry.data.pipeline.openQuestionIds.includes(r.id)?'open':'answer saved'):r.status;return `<span class="foundry-tag ${esc(status)}">${esc(status.replaceAll('-',' '))}</span>`;}
function foundryCardLink(r){return `<a class="foundry-list-link" href="${foundryHash(foundryTabFor(r),r.id)}">${esc(foundryLabel(r))}<small>${esc(r.type)} · ${esc(r.status)}${r.type==='chapter'?` · ${r.wordCount.toLocaleString()} words`:''}</small></a>`;}
function foundryReadLink(){const next=foundryRecords().find(r=>r.type==='chapter'&&['drafted','reviewed','needs-revision'].includes(r.status));return next?foundryHash('chapters',next.id):foundryHash('plot');}

/* System designs remain authored planning records, never live player statistics. */
const foundrySystemGroup='hapa-progression-v1';
const foundrySystemKinds={
  'system-rule':{title:'Rules',singular:'System rule',verb:'Understand',description:'The world’s promises, limits and tradeoffs.'},
  'character-sheet':{title:'Character sheets',singular:'Character sheet',verb:'Become',description:'Skills, experience and room to grow together.'},
  'card-design':{title:'Card library',singular:'Card design',verb:'Learn',description:'Collectible techniques, uses and combinations.'},
  'worked-encounter':{title:'Worked encounters',singular:'Worked encounter',verb:'Practice',description:'Follow choices, costs and changes through a scene.'},
  'series-progression':{title:'Series growth',singular:'Series progression',verb:'Explore',description:'New horizons across books and worlds.'}
};
const foundrySystem={projects:new Map()};
function foundrySystemRecord(r){return r?.fields?.graphGroup===foundrySystemGroup&&['plan','concept','lore'].includes(r.type);}
function foundrySystemRecords(){return foundryRecords().filter(foundrySystemRecord);}
function foundrySystemState(){
  if(!foundrySystem.projects.has(foundry.project))foundrySystem.projects.set(foundry.project,{kind:'all',query:'',limit:60});
  return foundrySystem.projects.get(foundry.project);
}
function foundrySystemMatches(r,settings){return (settings.kind==='all'||r.fields.kind===settings.kind)&&`${r.title} ${r.id} ${typeof r.fields.summary==='string'?r.fields.summary:''}`.toLowerCase().includes(settings.query.toLowerCase());}
function renderFoundrySystem(){
  const records=foundrySystemRecords(),settings=foundrySystemState();
  return `<header class="foundry-system-hero"><div><p class="foundry-kicker">A world to learn. A team to grow with.</p><h3>System &amp; progression</h3><p>Explore how abilities are learned, what Cards make possible, and how human–agent teams change through experience.</p><span class="foundry-tag">Working designs</span><p class="foundry-system-boundary">${records.length} saved planning records · Proposed fictional rules and initial sheets, open to discussion. These designs do not change the manuscript or establish runtime capabilities or canon.</p></div><ol class="foundry-system-path" aria-label="Explore the system"><li><span>01</span> Learn the rules</li><li><span>02</span> Build a shared repertoire</li><li><span>03</span> Meet a real tradeoff</li><li><span>04</span> Carry the experience forward</li></ol></header>
    <nav class="foundry-system-sections" aria-label="System design sections">${Object.entries(foundrySystemKinds).map(([kind,s])=>`<button type="button" data-foundry-system-kind="${kind}" aria-pressed="${settings.kind===kind}"><span class="foundry-system-verb">${s.verb}</span><strong>${s.title}</strong><span>${s.description}</span><small>${records.filter(r=>r.fields.kind===kind).length} records <span aria-hidden="true">↗</span></small></button>`).join('')}</nav>
    <div class="foundry-layout foundry-system-layout"><nav class="foundry-outline" aria-label="System and progression records"><h3>Design notebook</h3><label for="foundry-system-kind">Section</label><select id="foundry-system-kind"><option value="all" ${settings.kind==='all'?'selected':''}>All designs</option>${Object.entries(foundrySystemKinds).map(([k,s])=>`<option value="${k}" ${settings.kind===k?'selected':''}>${s.title}</option>`).join('')}</select><label for="foundry-system-query">Find a design</label><input id="foundry-system-query" type="search" placeholder="Skill, Card, character, encounter…" value="${esc(settings.query)}"><p id="foundry-system-count" class="foundry-status" aria-live="polite"></p><div id="foundry-system-list"></div><button id="foundry-system-more" type="button" class="ghost">Show more designs</button><a class="foundry-system-map-link" data-foundry-system-map href="${foundryHash('map',foundry.selected||'')}">Explore these connections →</a></nav><div class="foundry-detail" id="foundry-detail">${foundry.detail?renderFoundryDetail():`<div class="foundry-empty"><h3>The next layer of the story</h3><p>No system designs have been saved yet. Rules, character sheets, Card designs, worked encounters and series plans will appear here when an authored package is imported.</p><p>Each design will have its own notes and revision history.</p></div>`}</div></div>`;
}
function updateFoundrySystem(){
  if(foundry.tab!=='system')return;
  const records=foundrySystemRecords(),settings=foundrySystemState(),matching=records.filter(r=>foundrySystemMatches(r,settings));
  const shown=matching.slice(0,settings.limit),selected=records.find(r=>r.id===foundry.selected);
  if(selected&&!shown.includes(selected))shown.unshift(selected);
  $('#foundry-system-list').innerHTML=shown.map(r=>{const outside=r===selected&&!matching.includes(r),summary=typeof r.fields.summary==='string'?r.fields.summary:'';return `<a class="foundry-system-record" href="${foundryHash('system',r.id)}" ${r.id===foundry.selected?'aria-current="page"':''} data-system-kind="${esc(r.fields.kind||'other')}"><small>${esc(foundrySystemKinds[r.fields.kind]?.singular||'Planning record')} · ${esc(r.status.replaceAll('-',' '))}</small><strong>${esc(r.title)}</strong>${summary?`<span>${esc(summary.slice(0,180))}${summary.length>180?'…':''}</span>`:''}${outside?'<small>Selected · outside filters</small>':''}</a>`;}).join('')||'<p class="foundry-status">No designs match. Choose another section or clear your search.</p>';
  $('#foundry-system-count').textContent=`${matching.length} matching designs${matching.length>settings.limit?` · first ${settings.limit} shown`:''}`;
  $('#foundry-system-more').hidden=matching.length<=settings.limit;
  $$('[data-foundry-system-kind]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.foundrySystemKind===settings.kind)));
  $('#foundry-system-kind').value=settings.kind;
}
function bindFoundrySystem(){
  if(foundry.tab!=='system')return;
  $$('[data-foundry-system-map]').forEach(a=>{if(!a.dataset.bound){a.dataset.bound='true';a.addEventListener('click',()=>{foundryMapState().group=foundrySystemGroup;});}});
  const select=$('#foundry-system-kind');if(select.dataset.bound)return;select.dataset.bound='true';
  const filter=kind=>{const settings=foundrySystemState();settings.kind=kind;settings.limit=60;updateFoundrySystem();};
  select.addEventListener('change',e=>filter(e.target.value));
  $$('[data-foundry-system-kind]').forEach(b=>b.addEventListener('click',()=>{filter(b.dataset.foundrySystemKind);$('#foundry-system-list').scrollIntoView({block:'nearest'});}));
  $('#foundry-system-query').addEventListener('input',e=>{const settings=foundrySystemState();settings.query=e.target.value;settings.limit=60;updateFoundrySystem();});
  $('#foundry-system-more').addEventListener('click',()=>{foundrySystemState().limit+=60;updateFoundrySystem();});
  updateFoundrySystem();
}

/* Concept map is a read-only projection of saved associations, not inferred causality. */
const foundryMap = {projects:new Map()};
const foundryMapKinds = {concept:'Concepts',song:'Songs',character:'Characters',chapter:'Chapters',scene:'Scene proposals',plan:'Plans & arcs',source:'Sources',question:'Questions',lore:'Lore',act:'Acts',critique:'Critiques',checkpoint:'Checkpoints'};
const foundryTruthLabels = {'source-evidence':'Source evidence',inference:'Interpretation',proposal:'Proposed for next pass',fiction:'Fiction / lore',association:'Record association',unclassified:'Not classified'};
const foundryMapGroupLabel = group => ({'m2m-next-pass':'M2M · next pass','hapa-progression-v1':'Hapa · system & progression'}[group]||group);
const foundryMapDefaultGroup = model => model.groups.includes(foundrySystemGroup)?foundrySystemGroup:model.groups.includes('m2m-next-pass')?'m2m-next-pass':model.groups.at(-1)||'all';
function foundryMapState(){
  if(!foundryMap.projects.has(foundry.project))foundryMap.projects.set(foundry.project,{group:null,type:'all',truth:'all',query:'',limit:80,edgeLimit:40});
  return foundryMap.projects.get(foundry.project);
}
function foundryMapKind(r){return r?.type==='plan'&&r.fields?.kind==='scene-proposal'?'scene':r?.type||'plan';}
function foundryMapTruth(value){return Object.hasOwn(foundryTruthLabels,value)?value:'unclassified';}
function foundryMapModel(records=foundryRecords()){
  const nodes=new Map(records.map(r=>[r.id,r])),edges=[],seen=new Set(),pairs=new Set(),groups=new Set(),issues=[];
  const add=(from,to,relation,truth,rationale='',evidence=[],explicit=false,reportMissing=true)=>{
    if(typeof to!=='string'||!nodes.has(to)){if(reportMissing)issues.push({owner:from,target:to});return;}
    const key=JSON.stringify([from,to,relation,truth,rationale,evidence]);if(seen.has(key))return;seen.add(key);pairs.add(JSON.stringify([from,to]));
    edges.push({from,to,relation,truth:foundryMapTruth(truth),rationale:typeof rationale==='string'?rationale:'',evidence:Array.isArray(evidence)?evidence.filter(e=>e&&typeof e==='object'):[],explicit});
  };
  for(const r of records){
    const f=r.fields||{};
    if(typeof f.graphGroup==='string'&&f.graphGroup.length<=200)groups.add(f.graphGroup);
    const explicitTargets=new Set();
    for(const edge of Array.isArray(f.relationships)?f.relationships:[]){
      if(!edge||typeof edge.targetId!=='string'||typeof edge.relation!=='string'){if(f.graphGroup)issues.push({owner:r.id,target:edge?.targetId});continue;}
      explicitTargets.add(edge.targetId);add(r.id,edge.targetId,edge.relation,edge.truthLabel,edge.rationale,edge.evidence,true);
    }
    for(const [field,label] of Object.entries({conceptIds:'explores concept',songIds:'song connection',characterIds:'character connection',chapterIds:'chapter connection',sourceIds:'source connection',loreIds:'lore connection'})){
      for(const id of Array.isArray(f[field])?f[field]:[])if(!explicitTargets.has(id))add(r.id,id,label,'association','',[],false,Boolean(f.graphGroup));
    }
    // Generic links carry no stronger claim than an authored cross-reference.
    for(const id of Array.isArray(r.links)?r.links:[])if(!pairs.has(JSON.stringify([r.id,id])))add(r.id,id,'linked record','association');
  }
  return {nodes,edges,groups:[...groups].sort(),issues,invalid:issues.length,omitted:records.filter(r=>r.mapMetadataOmitted?.length)};
}
function foundryMapScope(model,group){
  if(group==='all')return {ids:new Set(model.nodes.keys()),edges:model.edges,invalid:model.invalid,omitted:model.omitted};
  const seeds=new Set([...model.nodes.values()].filter(r=>r.fields?.graphGroup===group).map(r=>r.id));
  const edges=model.edges.filter(e=>seeds.has(e.from)||seeds.has(e.to));
  const ids=new Set([...seeds,...edges.flatMap(e=>[e.from,e.to])]);
  return {ids,edges,invalid:model.issues.filter(e=>ids.has(e.owner)).length,omitted:model.omitted.filter(r=>ids.has(r.id))};
}
function foundryMapMatches(r,settings){
  return (settings.type==='all'||foundryMapKind(r)===settings.type)&&(settings.truth==='all'||foundryMapTruth(r.fields?.truthLabel)===settings.truth)&&`${r.title} ${r.id} ${typeof r.fields?.summary==='string'?r.fields.summary:''}`.toLowerCase().includes(settings.query.toLowerCase());
}
function foundryMapAnchor(r,extra=''){
  return `<a class="foundry-map-node" href="${foundryHash('map',r.id)}" ${r.id===foundry.selected?'aria-current="page"':''}><strong>${esc(foundryLabel(r))}</strong><small>${esc(foundryMapKinds[foundryMapKind(r)]||r.type)} · ${esc(foundryTruthLabels[foundryMapTruth(r.fields?.truthLabel)])}</small>${extra}</a>`;
}
function renderFoundryMap(){
  const model=foundryMapModel(),settings=foundryMapState();
  if(!settings.group)settings.group=foundryMapDefaultGroup(model);
  const options=(values,selected)=>Object.entries(values).map(([value,label])=>`<option value="${esc(value)}" ${value===selected?'selected':''}>${esc(label)}</option>`).join('');
  return `<header class="foundry-map-heading"><p class="foundry-kicker">Next-pass planning</p><h3>Follow an idea into the story</h3><p>Explore how a concept becomes a song, a character’s desire, or a possible scene. Open any connection to read its reasoning, then leave a note on the selected record.</p></header><div class="foundry-map-filters"><label>Planning group<select id="foundry-map-group">${options({all:'All saved records',...Object.fromEntries(model.groups.map(g=>[g,foundryMapGroupLabel(g)]))},settings.group)}</select></label><label>Record type<select id="foundry-map-type">${options({all:'All types',...foundryMapKinds},settings.type)}</select></label><label>Record & connection label<select id="foundry-map-truth">${options({all:'All labels',...foundryTruthLabels},settings.truth)}</select></label><label>Find a record<input type="search" id="foundry-map-query" placeholder="Concept, song, character, scene…" value="${esc(settings.query)}"></label></div><p class="foundry-status">Labels are the author’s distinctions between source evidence, interpretation and creative proposals. Connections are saved references; they do not certify claims or change the manuscript.</p><div class="foundry-layout foundry-map-layout"><nav class="foundry-outline" aria-label="Concept map records"><p id="foundry-map-count" class="foundry-status" aria-live="polite"></p><div id="foundry-map-list"></div><button type="button" id="foundry-map-more" class="ghost">Show more records</button></nav><div><section id="foundry-map-connections" aria-label="Selected record connections"></section><div class="foundry-detail" id="foundry-detail">${foundry.detail?renderFoundryDetail():'<div class="foundry-empty">No mapped records yet. Add a planning package to begin.</div>'}</div></div></div>`;
}
function renderFoundryMapEvidence(edge,model){
  if(!edge.evidence.length)return '';
  return `<details class="foundry-map-evidence"><summary>Source pointers (${edge.evidence.length})</summary>${edge.evidence.map(e=>{
    const source=model.nodes.get(e.sourceId);
    return `<div>${source?foundryMapAnchor(source):`<span>Unresolved source: ${esc(typeof e.sourceId==='string'?e.sourceId:'unspecified')}</span>`}${typeof e.locator==='string'?`<p>${esc(e.locator)}</p>`:''}${typeof e.quote==='string'?`<blockquote>${esc(e.quote)}</blockquote>`:''}</div>`;
  }).join('')}</details>`;
}
function renderFoundryMapConnections(model,scope,settings){
  const selected=model.nodes.get(foundry.selected);if(!selected)return '<p class="foundry-empty">Select a record to explore its connections.</p>';
  const all=scope.edges.filter(e=>e.from===selected.id||e.to===selected.id),edges=all.filter(e=>settings.truth==='all'||e.truth===settings.truth);
  const incoming=[...new Set(edges.filter(e=>e.to===selected.id).map(e=>e.from))],outgoing=[...new Set(edges.filter(e=>e.from===selected.id).map(e=>e.to))];
  const column=(ids,label)=>`<div class="foundry-map-column"><h4>${label} <span>${ids.length}</span></h4>${ids.slice(0,6).map(id=>foundryMapAnchor(model.nodes.get(id))).join('')||'<p>No connections in this view.</p>'}${ids.length>6?`<p>${ids.length-6} more in the relationship list below.</p>`:''}</div>`;
  const focusOutside=!scope.ids.has(selected.id)||!foundryMapMatches(selected,settings);
  const summary=typeof selected.fields?.summary==='string'?selected.fields.summary:'';
  return `<div class="foundry-box"><h3>Connections around ${esc(selected.title)}</h3>${summary?`<p>${esc(summary.slice(0,420))}${summary.length>420?'…':''}</p>`:''}<button type="button" id="foundry-map-read" class="ghost">Read this record &amp; leave a note ↓</button>${focusOutside?'<p class="foundry-status">Your selected record stays open outside the current filters.</p>':''}<div class="foundry-map-diagram">${column(incoming,'Leads here')}<div class="foundry-map-focus"><span aria-hidden="true">→</span>${foundryMapAnchor(selected)}<span aria-hidden="true">→</span></div>${column(outgoing,'Leads onward')}</div><p class="foundry-status">${edges.length} of ${all.length} connections shown by label. Read each arrow as the relation written below, not as implied causation.</p><details class="foundry-map-relationship-list"><summary>Read relationship explanations &amp; source pointers (${edges.length})</summary><div class="foundry-map-edges">${edges.slice(0,settings.edgeLimit).map(e=>`<article class="foundry-map-edge"><span class="foundry-tag">${esc(foundryTruthLabels[e.truth])}</span><h4><a href="${foundryHash('map',e.from)}">${esc(model.nodes.get(e.from).title)}</a> <span aria-hidden="true">→</span> ${esc(e.relation)} <span aria-hidden="true">→</span> <a href="${foundryHash('map',e.to)}">${esc(model.nodes.get(e.to).title)}</a></h4>${e.rationale?`<p>${esc(e.rationale)}</p>`:`<p class="foundry-status">${e.explicit?'No rationale recorded.':'Cross-reference from the saved record; no evidentiary claim is implied.'}</p>`}${renderFoundryMapEvidence(e,model)}</article>`).join('')||'<p>No connections match this group and label. The record remains available below.</p>'}</div>${edges.length>settings.edgeLimit?`<button type="button" id="foundry-map-more-edges" class="ghost">Show ${Math.min(40,edges.length-settings.edgeLimit)} more connections</button>`:''}</details>${scope.invalid?`<p class="foundry-status">${scope.invalid} malformed or unresolved connection references were excluded. Inspect full record metadata before relying on completeness.</p>`:''}${scope.omitted.length?`<details><summary>${scope.omitted.length} records have map metadata too large for this overview</summary><p>Open the full record below to inspect the omitted fields.</p>${scope.omitted.map(r=>foundryMapAnchor(r)).join('')}</details>`:''}</div>`;
}
function updateFoundryMap(){
  if(foundry.tab!=='map')return;
  const model=foundryMapModel(),settings=foundryMapState(),scope=foundryMapScope(model,settings.group);
  const matching=[...model.nodes.values()].filter(r=>scope.ids.has(r.id)&&foundryMapMatches(r,settings));
  const shown=matching.slice(0,settings.limit),selected=model.nodes.get(foundry.selected);
  if(selected&&!shown.some(r=>r.id===selected.id))shown.unshift(selected);
  $('#foundry-map-list').innerHTML=shown.map(r=>foundryMapAnchor(r,r===selected&&!matching.includes(r)?'<small>Selected · outside filters</small>':'')).join('')||'<p>No records match these filters.</p>';
  $('#foundry-map-count').textContent=`${matching.length} matching records${matching.length>settings.limit?` · first ${settings.limit} shown`:''}`;
  $('#foundry-map-more').hidden=matching.length<=settings.limit;
  const expanded=$('#foundry-map-connections .foundry-map-relationship-list')?.open;
  $('#foundry-map-connections').innerHTML=renderFoundryMapConnections(model,scope,settings);
  if(expanded)$('#foundry-map-connections .foundry-map-relationship-list').open=true;
  $('#foundry-map-read')?.addEventListener('click',()=>{const detail=$('#foundry-detail');detail.tabIndex=-1;detail.focus({preventScroll:true});detail.scrollIntoView({block:'start'});});
  $('#foundry-map-more-edges')?.addEventListener('click',()=>{settings.edgeLimit+=40;updateFoundryMap();});
}
function bindFoundryMap(){
  if(foundry.tab!=='map')return;
  const controls=$('#foundry-map-group');if(controls.dataset.bound)return;controls.dataset.bound='true';
  for(const [id,key,event] of [['group','group','change'],['type','type','change'],['truth','truth','change'],['query','query','input']])$('#foundry-map-'+id).addEventListener(event,e=>{const s=foundryMapState();s[key]=e.target.value;s.limit=80;s.edgeLimit=40;updateFoundryMap();});
  $('#foundry-map-more').addEventListener('click',()=>{foundryMapState().limit+=80;updateFoundryMap();});updateFoundryMap();
}

async function bootStoryFoundry(){
  bindFoundryDelivery();
  if(!foundry.bound){
    foundry.bound=true;
    $('[data-view="story-foundry"]').addEventListener('click',()=>{if(!foundryParts())location.hash=foundryHash();else routeStoryFoundry();});
    $('#foundry-tabs').addEventListener('click',event=>{const button=event.target.closest('[data-foundry-tab]');if(button)location.hash=foundryHash(button.dataset.foundryTab);});
    $('#foundry-refresh').addEventListener('click',()=>routeStoryFoundry(true));
    $('#foundry-download-epub').addEventListener('click',downloadFoundryEpub);
    $('#foundry-project').addEventListener('change',event=>{foundry.project=event.target.value;location.hash=foundryHash();});
    window.addEventListener('hashchange',()=>{if(foundryParts())routeStoryFoundry();});
    $$('.nav-item:not([data-view="story-foundry"])').forEach(b=>b.addEventListener('click',()=>{if(foundry.project)state.projectId=foundry.project;if(b.dataset.view==='read-review'&&typeof initStoryReview==='function'&&!storyReview.initializing)initStoryReview().then(openIntendedStoryReview);else if(!state.capabilities&&b.dataset.view!=='read-review')refreshAll();}));
    window.addEventListener('beforeunload',event=>{if(Object.values(foundry.drafts).some(Boolean)){event.preventDefault();event.returnValue='';}});
  }
  if(foundryParts()){await routeStoryFoundry();return true;}return false;
}
async function routeStoryFoundry(force=false){
  if(foundry.tab==='continuity')rememberContinuityNote();
  const parts=foundryParts();if(!parts)return;
  const token=++foundry.load;foundry.routing=true;renderFoundryDelivery();updateFoundryEpubButton();foundryStatus('Loading the writing room…');$('#foundry-body').setAttribute('aria-busy','true');
  $$('.nav-item').forEach(b=>{const selected=b.dataset.view==='story-foundry';b.classList.toggle('active',selected);if(selected)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
  $$('.view').forEach(v=>{const selected=v.id==='view-story-foundry';v.hidden=!selected;v.classList.toggle('active',selected);});
  $('#ai-readiness').hidden=true;
  try{
    if(!foundry.projects){await foundrySession();const projects=await foundryApi('/v1/projects');foundry.projects=projects.items;}
    foundry.project=parts[0]||foundry.project||state.projectId||foundry.projects[0]?.id;
    $('#foundry-project').innerHTML=foundry.projects.map(p=>`<option value="${esc(p.id)}">${esc(p.name)}</option>`).join('');$('#foundry-project').value=foundry.project||'';
    if(!foundry.project)throw new Error('Create a Studio writing project first.');
    syncFoundryDelivery(force);
    const tab=foundryTabs[parts[1]]?parts[1]:'overview';
    const readProjection=force||!foundry.data||foundry.data.projectId!==foundry.project, completionReadVersion=deliveryEntry().completionVersion;
    if(readProjection)foundry.data=await foundryApi(foundryRoot());
    if(token!==foundry.load)return;
    if(readProjection)observeFoundryCompletion(foundry.data,completionReadVersion);
    foundry.tab=tab;foundry.selected=parts[2]||null;foundry.detail=null;foundry.revision=null;
    $$('#foundry-tabs button').forEach(b=>{if(b.dataset.foundryTab===tab)b.setAttribute('aria-current','page');else b.removeAttribute('aria-current');});
    $('#view-story-foundry-title').textContent='Story Foundry';$('#health-label').textContent='Local writing room · saved in Wisdom Studio';
    $('#active-project-name').textContent=foundry.projects.find(p=>p.id===foundry.project)?.name||'Writing project';$('#active-project-kind').textContent='Collaborative fiction · planning & drafts';
    if(tab==='continuity'){
      await loadFoundryContinuity(force,token);
    }else if(tab==='system'){
      const items=foundrySystemRecords();
      if(!items.some(r=>r.id===foundry.selected))foundry.selected=items.find(r=>r.fields.kind==='system-rule')?.id||items[0]?.id||null;
      if(foundry.selected)foundry.detail=await foundryApi(foundryRoot()+'/records/'+encodeURIComponent(foundry.selected));
    }else if(tab==='map'){
      const model=foundryMapModel(),settings=foundryMapState();
      if(!settings.group)settings.group=foundryMapDefaultGroup(model);
      if(!model.nodes.has(foundry.selected))foundry.selected=foundryRecords().find(r=>r.type==='concept'&&(settings.group==='all'||r.fields.graphGroup===settings.group))?.id||foundryRecords().find(r=>settings.group==='all'||r.fields.graphGroup===settings.group)?.id||null;
      if(foundry.selected)foundry.detail=await foundryApi(foundryRoot()+'/records/'+encodeURIComponent(foundry.selected));
    }else if(foundryTypes[tab]){
      const items=foundryRecords().filter(r=>foundryTypes[tab].includes(r.type));
      if(!items.some(r=>r.id===foundry.selected))foundry.selected=(tab==='plot'?items.find(r=>r.type==='plan'):['characters','world'].includes(tab)?items.find(foundryFeatured):null)?.id||items[0]?.id||null;
      if(foundry.selected)foundry.detail=await foundryApi(foundryRoot()+'/records/'+encodeURIComponent(foundry.selected));
    }
    if(token!==foundry.load)return;
    renderFoundry();foundryStatus(`Saved through checkpoint ${foundry.data.tail?.sequence||0} · ${foundry.data.counts.writtenChapters} of ${foundry.data.counts.chapters} chapters drafted · ${foundry.data.counts.openQuestions} questions open`);
  }catch(error){if(token===foundry.load)foundryStatus(error.message,true);}finally{if(token===foundry.load){foundry.routing=false;updateFoundryEpubButton();renderFoundryDelivery();$('#foundry-body').setAttribute('aria-busy','false');}}
}
function renderFoundry(){
  const body=$('#foundry-body'),data=foundry.data;
  if(!data.packages.length){body.innerHTML='<div class="foundry-empty"><h3>A place to build the story together</h3><p>The first planning package has not been imported yet. Authored plans, chapters, characters and questions will appear here as soon as they are saved through Wisdom Studio.</p></div>';return;}
  if(foundry.tab==='overview')body.innerHTML=renderFoundryOverview();
  else if(foundry.tab==='map')body.innerHTML=renderFoundryMap();
  else if(foundry.tab==='system')body.innerHTML=renderFoundrySystem();
  else if(foundry.tab==='continuity')body.innerHTML=renderFoundryContinuity();
  else if(foundry.tab==='progress')body.innerHTML=renderFoundryProgress();
  else if(foundry.tab==='discussion')body.innerHTML=`<div class="foundry-box"><h3>The writing conversation</h3><p>Notes stay attached to the plan, chapter or character they concern. Use this space for the whole story.</p>${renderFoundryDiscussion(null)}</div><div class="foundry-box"><h3>Across the writing room</h3>${data.notes.filter(n=>n.recordId).slice().reverse().map(n=>renderFoundryNote(n,true)).join('')||'<p>No record-specific notes yet.</p>'}</div>`;
  else {
    const items=foundryRecords().filter(r=>foundryTypes[foundry.tab].includes(r.type));
    body.innerHTML=`${foundry.tab==='plot'?renderFoundryPlotBoard():''}<div class="foundry-layout ${foundry.tab==='chapters'?'foundry-reading':''}"><nav class="foundry-outline" aria-label="${esc(foundryTabs[foundry.tab])}"><h3>${esc(foundryTabs[foundry.tab])} <span>${items.length}</span></h3><label class="visually-hidden" for="foundry-filter">Filter ${esc(foundryTabs[foundry.tab])}</label><input id="foundry-filter" type="search" placeholder="Find in this section…">${foundry.tab==='plot'?'<label class="visually-hidden" for="foundry-plot-filter">Plot materials</label><select id="foundry-plot-filter"><option value="plans">Plans &amp; acts</option><option value="findings">Wisdom findings</option><option value="all">All records</option></select>':''}${['characters','world'].includes(foundry.tab)?`<label class="visually-hidden" for="foundry-seed-filter">Seed filter</label><select id="foundry-seed-filter"><option value="featured">${foundry.tab==='characters'?'Story cast':'Used in this story'}</option><option value="seeds">${foundry.tab==='characters'?'Registry seeds':'Other seeds'}</option><option value="all">All records</option></select>`:''}${items.map(r=>`<a data-foundry-record="${esc(r.id)}" href="${foundryHash(foundry.tab,r.id)}" ${r.id===foundry.selected?'aria-current="page"':''}>${esc(foundryLabel(r))}<small>${r.type==='question'?(data.pipeline.openQuestionIds.includes(r.id)?'Awaiting your answer':'Answer saved'):esc(r.status.replaceAll('-',' '))}</small></a>`).join('')}</nav><div class="foundry-detail" id="foundry-detail">${foundry.detail?renderFoundryDetail():`<div class="foundry-empty">No ${esc(foundryTabs[foundry.tab].toLowerCase())} have been added yet.</div>`}</div></div>`;
  }
  bindFoundryBody();
}
function renderFoundryOverview(){
  const d=foundry.data,c=d.counts,cast=foundryRecords().filter(r=>r.type==='character'&&!r.id.startsWith('registry-')).length,seeds=foundryRecords().filter(r=>r.type==='character'&&r.id.startsWith('registry-')).length,plans=foundryRecords().filter(r=>['plan','act'].includes(r.type));
  const questions=foundryRecords().filter(r=>r.type==='question'&&d.pipeline.openQuestionIds.includes(r.id)),next=d.pipeline.nextChapter;
  return `<div class="foundry-hero"><p class="foundry-kicker">A shared narrative · planning & drafts</p><h3>${esc(d.title)}</h3><p>${esc(d.summary)}</p><div class="foundry-hero-actions"><a class="foundry-link primary" href="${foundryReadLink()}">Read the narrative</a><a class="foundry-link" href="${foundryHash('plot')}">Explore the big picture</a><a class="foundry-link" href="${foundryHash('map')}">Follow the concept map</a><a class="foundry-link" href="${foundryHash('continuity')}">Open Continuity &amp; Wiki</a>${foundrySystemRecords().length?`<a class="foundry-link" href="${foundryHash('system')}">Explore the system &amp; progression</a>`:''}<a class="foundry-link" href="${foundryHash('questions')}">Answer the author’s questions</a></div></div>
    <div class="foundry-metrics">${[[c.draftWords.toLocaleString(),'words in drafted chapters'],[`${c.writtenChapters} / ${c.chapters}`,'chapters drafted'],[`${cast} + ${seeds}`,'story cast + registry seeds'],[c.openQuestions,'questions awaiting your voice']].map(([value,label])=>`<div class="foundry-metric"><strong>${value}</strong><span>${label}</span></div>`).join('')}</div>
    <div class="foundry-overview-grid"><div class="foundry-box"><h3>The shape of the story</h3>${plans.slice(0,8).map(foundryCardLink).join('')||'<p>High-level planning is being prepared.</p>'}</div><div><div class="foundry-box"><h3>Where we pick up</h3><p>${next?`Next in the linear draft: <a href="${foundryHash('chapters',next.id)}">${esc(foundryLabel(next))}</a>.`:'All planned chapters have drafted prose. Readthrough and revision can continue.'}</p><p>${d.pipeline.unresolvedPrerequisites.length?`Unfinished prerequisites: ${d.pipeline.unresolvedPrerequisites.map(esc).join(', ')}.`:'The latest saved chapters, character records and answers are ready to recover.'}</p><a class="foundry-link" href="${foundryHash('progress')}">Open progress &amp; checkpoints</a></div><div class="foundry-box"><h3>Your voice in the next pass</h3>${questions.slice(0,4).map(foundryCardLink).join('')||'<p>All current questions have answers. You can revise any answer.</p>'}</div></div></div>`;
}
function renderFoundryPlotBoard(){
  const acts=foundryRecords().filter(r=>r.type==='act'),chapters=foundryRecords().filter(r=>r.type==='chapter');
  return `<details class="foundry-box"><summary>See the plot as a chapter sequence</summary>${acts.length?acts.map(act=>`<section class="foundry-act"><h3><a href="${foundryHash('plot',act.id)}">${esc(act.title)}</a></h3>${chapters.filter(c=>c.fields.act===act.id||c.fields.act===act.title||c.links.includes(act.id)).map(foundryCardLink).join('')||'<p>Chapter links are being mapped to this act.</p>'}</section>`).join(''):chapters.map(foundryCardLink).join('')}</details>`;
}
function renderFoundryDetail(){
  const detail=foundry.detail,r=detail.history.find(h=>h.revisionId===foundry.revision)||detail.record;
  const history=detail.history,fields=Object.entries(r.fields||{}),links=r.links.map(foundryRecord).filter(Boolean);
  const foldContext=r.type==='chapter'||['map','system','continuity'].includes(foundry.tab);
  const prior=history[history.findIndex(h=>h.revisionId===r.revisionId)-1];
  const comparison=detail.comparisons.find(c=>c.afterRevisionId===r.revisionId);
  const chapters=foundryRecords().filter(x=>x.type==='chapter'),index=chapters.findIndex(x=>x.id===r.id);
  return `<header class="foundry-detail-heading"><div><span class="foundry-tag">${esc(foundrySystemRecord(r)?foundrySystemKinds[r.fields.kind]?.singular||'Planning record':r.type)}</span>${foundryTag(r)}${foundrySystemRecord(r)?`<span class="foundry-tag">${esc(foundryTruthLabels[foundryMapTruth(r.fields.truthLabel)])}</span>`:''}<h3>${esc(foundryLabel(r))}</h3></div></header>
    <div class="foundry-record-tools"><label for="foundry-revision">Revision</label><select id="foundry-revision">${history.slice().reverse().map(h=>`<option value="${esc(h.revisionId)}" ${h.revisionId===r.revisionId?'selected':''}>${h.revisionNumber===detail.record.revisionNumber?'Current · ':''}v${h.revisionNumber} · ${esc(foundryStamp(h.recordedAt))}</option>`).join('')}</select><span>${r.wordCount.toLocaleString()} words${r.type==='chapter'?' · authored draft':''}</span><a href="${foundryHash(foundry.tab,r.id)}">Link to this ${esc(r.type)}</a>${foundry.tab!=='map'?`<a ${foundry.tab==='system'?'data-foundry-system-map':''} href="${foundryHash('map',r.id)}">Explore connections</a>`:''}</div>
    ${r.revisionId!==detail.record.revisionId?'<p class="foundry-status">Viewing a preserved earlier revision. Discussion and answers below remain current.</p>':''}
    ${r.type==='chapter'&&!continuityEntry().asOfSequence&&!continuityEntry().book?`<button type="button" class="ghost" id="foundry-writing-packet" data-chapter="${esc(r.id)}">Prepare writing context</button><p id="foundry-writing-packet-status" class="foundry-status" role="status"></p>`:''}
    <article class="foundry-prose" aria-label="${esc(r.title)}">${r.content?foundryMarkdown(r.content):'<p>This chapter is planned. Its prose has not been drafted yet.</p>'}</article>
    ${r.type==='chapter'?`<nav class="foundry-page-turn" aria-label="Chapter navigation">${index>0?`<a href="${foundryHash('chapters',chapters[index-1].id)}">← ${esc(chapters[index-1].title)}</a>`:'<span></span>'}${index+1<chapters.length?`<a href="${foundryHash('chapters',chapters[index+1].id)}">${esc(chapters[index+1].title)} →</a>`:''}</nav>`:''}
    ${r.type==='question'?renderFoundryAnswer(detail):''}
    ${fields.length?`<${foldContext?'details':'section'} class="foundry-record-context">${foldContext?`<summary>${r.type==='chapter'?'Chapter intentions, characters &amp; connections':'Record context &amp; source evidence'}</summary>`:''}<div class="foundry-fields">${fields.map(([k,v])=>`<div class="foundry-field"><h4>${esc(k.replace(/([a-z])([A-Z])/g,'$1 $2').replaceAll('_',' '))}</h4>${foundryValue(v)}</div>`).join('')}</div></${foldContext?'details':'section'}>`:''}
    ${links.length?`<div class="foundry-chip-row">${links.map(l=>`<a href="${foundryHash(foundry.tab==='map'?'map':foundryTabFor(l),l.id)}">${esc(l.title)}</a>`).join('')}</div>`:''}
    ${comparison?`<details><summary>Compare v${prior.revisionNumber} → v${r.revisionNumber}</summary><pre class="foundry-diff">${esc(comparison.diff||'Prose is unchanged. Structured planning fields or status changed.')}</pre></details>`:''}
    <details><summary>Revise this record</summary><p class="foundry-status">Save an attributed revision. Earlier versions remain available.</p><form class="foundry-form" id="foundry-edit"><label>Title<input name="title" value="${esc(detail.record.title)}" required maxlength="500"></label><label>Text<textarea name="content" rows="15">${esc(detail.record.content)}</textarea></label><label>Status<select name="status">${['planned','drafting','drafted','reviewed','needs-revision','open','reference'].map(s=>`<option ${s===detail.record.status?'selected':''}>${s}</option>`).join('')}</select></label><label>Reason for this revision<input name="reason" required placeholder="What changed, and why?"></label><button class="primary" type="submit">Save a new revision</button><div class="foundry-form-status" role="status"></div></form></details>
    ${renderFoundryDiscussion(r.id)}
    <details class="foundry-sources"><summary>Saved record details</summary><p>Revision ${r.revisionNumber} · ${esc(r.actorId)} · ${esc(r.recordedAt)}</p><code>${esc(r.recordDigest)}</code><p>Fiction and working plans remain revisable. Saving here does not certify the draft’s quality or promote ecosystem canon.</p></details>`;
}
function renderFoundryAnswer(detail){
  const last=detail.answers.at(-1);
  return `<section class="foundry-answer"><h4>${last?'Your saved answer':'Your answer'}</h4>${last&&last.questionRecordDigest!==detail.record.recordDigest?'<p>The question has changed since this answer. Review and save it again if it still fits.</p>':''}<p>You can be brief, tell the longer story, or say you would rather leave this fictional. Every saved revision stays in the history.</p><form id="foundry-answer" class="foundry-form"><label for="foundry-answer-text">What would you like the author to know?</label><textarea id="foundry-answer-text" name="body" required>${esc(foundry.drafts['answer-'+detail.record.id]??last?.body??'')}</textarea><button class="primary" type="submit">${last?'Save revised answer':'Save my answer'}</button><div class="foundry-form-status" role="status"></div></form>${detail.answers.length?`<details><summary>Answer history (${detail.answers.length})</summary>${detail.answers.slice().reverse().map(a=>`<div class="foundry-note human"><small>${esc(foundryStamp(a.recordedAt))} · Your answer</small><p>${esc(a.body)}</p></div>`).join('')}</details>`:''}</section>`;
}
function renderFoundryNote(note,link=false){
  const superseded=foundry.data.notes.some(n=>n.supersedesEventId===note.eventId),ref=note.recordId?foundryRecord(note.recordId):null;
  return `<article class="foundry-note ${foundryHuman(note.actorId)?'human':''} ${superseded?'is-superseded':''}"><small>${foundryHuman(note.actorId)?'You':'Author / imported note'} · ${esc(foundryStamp(note.recordedAt))}${superseded?' · revised below':''}${note.replyToEventId?' · reply':''}</small>${link&&ref?`<p><a href="${foundryHash(foundry.tab==='map'?'map':foundryTabFor(ref),ref.id)}">${esc(ref.title)}</a></p>`:''}<p>${esc(note.body)}</p>${!link&&!superseded?`<button type="button" class="ghost" data-foundry-reply="${esc(note.eventId)}">Reply</button>${foundryHuman(note.actorId)?` <button type="button" class="ghost" data-foundry-correct="${esc(note.eventId)}">Revise my note</button>`:''}`:''}</article>`;
}
function renderFoundryDiscussion(recordId){
  const notes=foundry.data.notes.filter(n=>n.recordId===recordId);
  return `<section class="foundry-discussion"><h4>${recordId?'Notes & discussion on this record':'Whole-story discussion'}</h4>${notes.map(n=>renderFoundryNote(n)).join('')||'<p class="foundry-status">No notes yet. Leave a thought, correction, question or direction for the next pass.</p>'}<form class="foundry-form" id="foundry-note" data-record="${esc(recordId||'')}"><label>Note<textarea name="body" required placeholder="What should we keep, change, explore or remember?">${esc(foundry.drafts['note-'+(recordId||'all')]||'')}</textarea></label><input type="hidden" name="supersedesEventId"><input type="hidden" name="replyToEventId"><span id="foundry-reply-label" class="foundry-status"></span><button type="submit" class="primary">Save note</button><div class="foundry-form-status" role="status"></div></form></section>`;
}
function renderFoundryProgress(){
  const d=foundry.data,p=d.pipeline,chapters=foundryRecords().filter(r=>r.type==='chapter'),checkpoints=[...d.checkpoints,...foundryRecords().filter(r=>r.type==='checkpoint').map(r=>({label:r.title,summary:r.fields.summary||r.content||'',nextAction:r.fields.nextAction||'',recordedAt:r.recordedAt}))];
  return `<div class="foundry-overview-grid"><div><div class="foundry-box"><h3>Continue from the saved work</h3><p><b>Latest written chapter:</b> ${p.lastWrittenChapter?esc(foundryLabel(p.lastWrittenChapter)):'None yet'}</p><p><b>Next chapter:</b> ${p.nextChapter?esc(foundryLabel(p.nextChapter)):'All planned chapters have prose'}</p>${p.staleChapterIds.length?`<p><b>Earlier revisions affect:</b> ${p.staleChapterIds.map(id=>esc(foundryRecord(id)?.title||id)).join(', ')}. Read these chapters again against the changed foundations.</p>`:''}<p><b>Unfinished prerequisites:</b> ${p.unresolvedPrerequisites.length?p.unresolvedPrerequisites.map(esc).join(', '):'None for the next chapter'}</p><p>Progress is saved after each authored package or chapter revision. On resumption, the author reads these checkpoints, current character states and your latest answers before continuing. No background writer is running.</p><button class="ghost" id="foundry-verify" type="button">Verify saved history</button> <button class="ghost" id="foundry-export" type="button">Export this writing room</button><p id="foundry-verify-result" class="foundry-form-status" role="status"></p></div><div class="foundry-box"><h3>Linear chapter sequence</h3>${chapters.map(c=>`<div class="foundry-progress-line"><a href="${foundryHash('chapters',c.id)}">${esc(foundryLabel(c))}</a><small>${esc(c.status)} · ${c.wordCount.toLocaleString()} words</small></div>`).join('')}</div></div><div><div class="foundry-box"><h3>Checkpoints</h3>${checkpoints.length?checkpoints.slice().reverse().map(c=>`<article class="foundry-note"><small>${esc(foundryStamp(c.recordedAt))}</small><h4>${esc(c.label)}</h4><p>${esc(c.summary)}</p>${c.nextAction?`<p><b>Next:</b> ${esc(c.nextAction)}</p>`:''}</article>`).join(''):'<p>Each imported package is already an atomic checkpoint. Additional handoff notes can be saved below.</p>'}<form class="foundry-form" id="foundry-checkpoint"><label>Checkpoint title<input name="label" required></label><label>Where we are<textarea name="summary" required></textarea></label><label>Next action<textarea name="nextAction" required></textarea></label><button class="primary" type="submit">Save checkpoint</button><div class="foundry-form-status" role="status"></div></form></div><details class="foundry-box foundry-sources"><summary>Package history &amp; source intake</summary>${d.packages.slice().reverse().map(p=>`<h4>${esc(p.packageId)}</h4><p>${esc(p.actorLabel)} · ${esc(foundryStamp(p.recordedAt))} · ${p.recordCount} records</p><code>${esc(p.sourceDigest)}</code>${p.sources.map(s=>`<p>${esc(s.label)}</p><span>${esc(s.path)}</span><code>${esc(s.sha256)}</code>`).join('')}`).join('')}</details></div></div>`;
}
async function foundrySave(form,kind,data){
  const button=form.querySelector('button[type="submit"]'),status=form.querySelector('.foundry-form-status'),old=button.textContent;
  button.disabled=true;button.textContent='Saving…';status.classList.remove('is-error');status.textContent='Saving to Wisdom Studio…';
  // The key stays on this form across an ambiguous network failure. Exact retry is safe.
  const signature=JSON.stringify({kind,data});if(form.dataset.requestBody!==signature){form.dataset.requestBody=signature;form.dataset.requestKey='browser-'+crypto.randomUUID();}
  try{
    const result=await foundryApi(foundryRoot(),{method:'POST',body:JSON.stringify({commands:[{schemaVersion:'hapa.story-foundry-command.v1',kind,idempotencyKey:form.dataset.requestKey,data}]})});
    status.textContent='Saved. Your previous versions remain in history.';
    if(foundry.tab==='continuity'&&form.id==='foundry-note'){form.dataset.continuitySaved='true';delete (continuityEntry().noteContexts||{})[form.dataset.record||'all'];}
    const draftKey=form.dataset.draftKey;if(draftKey)delete foundry.drafts[draftKey];
    await routeStoryFoundry(true);toast('Saved in the writing room');return result;
  }catch(error){status.textContent=error.message;status.classList.add('is-error');}
  finally{button.disabled=false;button.textContent=old;}
}
function bindFoundryFormDraft(form, key, names, expectedDigest=null){
  if(!form||form.dataset.memoryBound)return;
  form.dataset.memoryBound='true';
  const scopedKey=foundry.project+':form:'+key, saved=foundry.drafts[scopedKey];
  form.dataset.draftKey=scopedKey;
  form.dataset.expectedDigest=saved?.expectedDigest??expectedDigest??'';
  if(saved)for(const name of names)form.elements[name].value=saved.values[name]??'';
  const remember=()=>{foundry.drafts[scopedKey]={values:Object.fromEntries(names.map(name=>[name,form.elements[name].value])),expectedDigest:form.dataset.expectedDigest};};
  form.addEventListener('input',remember);form.addEventListener('change',remember);form.rememberFoundryDraft=remember;
}
function bindFoundryBody(){
  $('#foundry-writing-packet')?.addEventListener('click',prepareFoundryWritingPacket);
  bindFoundryMap();
  bindFoundrySystem();
  bindFoundryContinuity();
  $('#foundry-filter')?.addEventListener('input',foundryFilterList);
  $('#foundry-seed-filter')?.addEventListener('change',foundryFilterList);
  $('#foundry-plot-filter')?.addEventListener('change',foundryFilterList);
  const plotFilter=$('#foundry-plot-filter');if(plotFilter&&foundryRecord(foundry.selected)?.type==='critique')plotFilter.value='findings';
  const seedFilter=$('#foundry-seed-filter');if(seedFilter&&foundry.selected&&!foundryFeatured(foundryRecord(foundry.selected)))seedFilter.value='all';
  foundryFilterList();
  $('#foundry-revision')?.addEventListener('change',e=>{foundry.revision=e.target.value;$('#foundry-detail').innerHTML=foundry.tab==='continuity'?renderFoundryContinuityDetail():renderFoundryDetail();bindFoundryBody();});
  const answer=$('#foundry-answer');if(answer){const key='answer-'+foundry.detail.record.id;answer.dataset.draftKey=key;answer.elements.body.addEventListener('input',()=>{foundry.drafts[key]=answer.elements.body.value;});answer.addEventListener('submit',e=>{e.preventDefault();foundrySave(answer,'answer-added',{recordId:foundry.detail.record.id,body:answer.elements.body.value,questionRecordDigest:foundry.detail.record.recordDigest,supersedesEventId:foundry.detail.answers.at(-1)?.eventId||null});});}
  const note=$('#foundry-note');if(note){const key='note-'+(note.dataset.record||'all');note.dataset.draftKey=key;note.elements.body.addEventListener('input',()=>{foundry.drafts[key]=note.elements.body.value;});note.addEventListener('submit',e=>{e.preventDefault();foundrySave(note,'note-added',{recordId:note.dataset.record||null,body:note.elements.body.value,supersedesEventId:note.elements.supersedesEventId.value||null,replyToEventId:note.elements.replyToEventId.value||null});});}
  $$('[data-foundry-reply]').forEach(b=>b.addEventListener('click',()=>{note.elements.replyToEventId.value=b.dataset.foundryReply;note.elements.supersedesEventId.value='';$('#foundry-reply-label').textContent='Replying to the selected note';note.elements.body.focus();}));
  $$('[data-foundry-correct]').forEach(b=>b.addEventListener('click',()=>{const item=foundry.data.notes.find(n=>n.eventId===b.dataset.foundryCorrect);note.elements.body.value=item.body;note.elements.supersedesEventId.value=item.eventId;note.elements.replyToEventId.value='';$('#foundry-reply-label').textContent='Saving a revision of your note';note.elements.body.focus();}));
  bindFoundryFormDraft($('#foundry-edit'),'edit-'+foundry.detail?.record.id,['title','content','status','reason'],foundry.detail?.record.recordDigest);
  bindFoundryFormDraft($('#foundry-checkpoint'),'checkpoint',['label','summary','nextAction'],foundry.data.tail?.digest);
  $('#foundry-edit')?.addEventListener('submit',e=>{e.preventDefault();const form=e.target,original=foundry.detail.record,r=Object.fromEntries(['id','type','title','content','status','order','fields','links'].map(k=>[k,original[k]]));r.title=form.elements.title.value;r.content=form.elements.content.value;r.status=form.elements.status.value;foundrySave(form,'record-revised',{record:r,expectedRecordDigest:form.dataset.expectedDigest,reason:form.elements.reason.value});});
  $('#foundry-checkpoint')?.addEventListener('submit',e=>{e.preventDefault();const f=e.target;foundrySave(f,'checkpoint-added',{label:f.elements.label.value,summary:f.elements.summary.value,nextAction:f.elements.nextAction.value,recordIds:[],expectedTailDigest:f.dataset.expectedDigest||null});});
  $('#foundry-verify')?.addEventListener('click',async e=>{const b=e.target,s=$('#foundry-verify-result');b.disabled=true;s.textContent='Verifying immutable history…';try{const r=await foundryApi(foundryRoot()+'/replay');s.textContent=r.ok?`Verified ${r.eventCount} saved events. The writing room can be rebuilt from its history.`:'History verification found a problem. Preserve the records and inspect the export.';}catch(error){s.textContent=error.message;}finally{b.disabled=false;}});
  $('#foundry-export')?.addEventListener('click',async e=>{const b=e.target,s=$('#foundry-verify-result');b.disabled=true;s.textContent='Preparing your writing-room export…';try{const r=await foundryApi(foundryRoot()+'/export'),blob=new Blob([JSON.stringify(r,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),a=document.createElement('a');a.href=url;a.download='story-foundry-'+foundry.project+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),10000);s.textContent='Export prepared with all current records and immutable history.';}catch(error){s.textContent=error.message;}finally{b.disabled=false;}});
  restoreContinuityNote();
}

/* Kindle delivery has its own projection and forms: refreshing it never redraws notes. */
const foundryDelivery = {projects:new Map(), visibleProject:null, bound:false};
function deliveryEntry(project=foundry.project) {
  if(!foundryDelivery.projects.has(project))foundryDelivery.projects.set(project,{data:null,draft:null,loading:false,busy:false,uncertain:false,version:0,notice:'',error:false,requests:{},completion:null,completionLoaded:false,completionLoading:false,completionUncertain:false,completionNotice:'',completionError:false,completionVersion:0});
  return foundryDelivery.projects.get(project);
}
const deliveryRoot = project => `/v1/projects/${encodeURIComponent(project)}/story-delivery`;
function deliveryFormValues() {
  return {recipients:$('#foundry-kindle-recipients').value.split(/[\n,]+/).map(v=>v.trim()).filter(Boolean),senderEmail:$('#foundry-kindle-sender').value.trim(),automaticCompletedDrafts:$('#foundry-kindle-auto').checked};
}
function deliverySettingsValues(settings) {
  return {recipients:settings?.recipients||[],senderEmail:settings?.senderEmail||'',automaticCompletedDrafts:Boolean(settings?.automaticCompletedDrafts)};
}
function deliveryStateLabel(status) {
  return {queued:'Queued — awaiting writing workflow email connection',sending:'Sending through Gmail',sent:'Sent by Gmail',failed:'Not sent',unknown:'Send outcome unknown',cancelled:'Cancelled'}[status]||'Delivery state unavailable';
}
function renderFoundryDelivery() {
  const project=foundry.project, entry=deliveryEntry(project), data=entry.data;
  const available=Boolean(project&&data&&data.projectId===project), pending=Boolean(foundry.routing||entry.loading||entry.completionLoading||entry.busy);
  const send=$('#foundry-send-kindle');
  send.disabled=pending||entry.uncertain||entry.completionUncertain||!available||!data.settings?.recipients?.length||!foundryEpubReady();
  send.textContent=entry.busy==='enqueue'?'Queueing EPUB…':'Send to Kindle';
  send.setAttribute('aria-busy',String(entry.busy==='enqueue'));
  send.title=entry.completionUncertain?'Refresh completion status before queueing another delivery.':entry.uncertain?'Refresh delivery status before trying again.':!data?.settings?.recipients?.length?'Save a Kindle recipient in delivery settings first.':!foundryEpubReady()?'Finish drafting every planned chapter to send the complete sequence.':'Queue the latest saved EPUB for the saved recipients.';
  $('#foundry-kindle-refresh').disabled=!project||Boolean(entry.loading||entry.busy);
  $('#foundry-kindle-save').disabled=pending||entry.uncertain||entry.completionUncertain||!available;
  for(const id of ['#foundry-kindle-recipients','#foundry-kindle-sender','#foundry-kindle-auto'])$(id).disabled=pending||entry.uncertain||entry.completionUncertain||!available;
  if(foundryDelivery.visibleProject!==project||!entry.draft){
    const values=entry.draft||deliverySettingsValues(data?.settings);
    $('#foundry-kindle-recipients').value=values.recipients.join('\n');
    $('#foundry-kindle-sender').value=values.senderEmail;
    $('#foundry-kindle-auto').checked=values.automaticCompletedDrafts;
  }
  foundryDelivery.visibleProject=project;
  const latest=data?.deliveries?.[0], status=$('#foundry-kindle-status');
  status.textContent=entry.loading?'Checking Kindle delivery…':entry.notice||(!available?'Open a project to load Kindle delivery.':latest?`${deliveryStateLabel(latest.status)} · ${latest.recipient}`:data.settings?.recipients?.length?'Ready to queue the latest saved EPUB.':'Add your Kindle address in delivery settings.');
  status.classList.toggle('is-error',entry.error);
  const list=$('#foundry-kindle-deliveries');
  list.innerHTML=(data?.deliveries||[]).slice(0,6).map(item=>`<li><strong>${esc(deliveryStateLabel(item.status))}</strong><span>${esc(item.recipient)} · ${esc(item.filename)} · ${esc(String(item.chapterCount))} chapters</span><small>${esc(foundryStamp(item.completedAt||item.queuedAt))}${item.error?` · ${esc(item.error)}`:''}${item.status==='unknown'?' · Check Gmail before arranging another send.':''}</small></li>`).join('');
  $('#foundry-kindle-empty').hidden=Boolean(data?.deliveries?.length);
  renderFoundryCompletion();
  $('#foundry-kindle-saved').textContent=entry.draft?'Unsaved delivery settings':data?.settings?(data.settings.automaticCompletedDrafts?'Completed drafts are authorized to queue automatically.':'Automatic delivery is off.'):'No delivery settings saved for this project.';
}
async function refreshFoundryDelivery(project=foundry.project) {
  if(!project)return;
  const entry=deliveryEntry(project);
  if(entry.busy||entry.loading)return;
  const version=++entry.version;
  entry.loading=true;entry.error=false;
  if(foundry.project===project)renderFoundryDelivery();
  try{
    const data=await foundryApi(deliveryRoot(project));
    if(entry.version!==version)return;
    if(data.projectId!==project)throw new Error('The delivery status belongs to a different project. Refresh to check again.');
    entry.data=data;entry.uncertain=false;entry.notice='';
    if(entry.draft&&JSON.stringify(entry.draft)===JSON.stringify(deliverySettingsValues(data.settings)))entry.draft=null;
  }catch(error){if(entry.version===version){entry.error=true;entry.notice=`Could not refresh Kindle delivery: ${error.message}`;entry.uncertain=true;}}
  finally{if(entry.version===version){entry.loading=false;if(foundry.project===project)renderFoundryDelivery();}}
}
function syncFoundryDelivery(force=false) {
  renderFoundryDelivery();
  if(foundry.project&&(force||!deliveryEntry().data))void refreshFoundryDelivery(foundry.project);
}
async function mutateFoundryDelivery(kind) {
  const project=foundry.project, entry=deliveryEntry(project);
  if(!project||foundry.routing||entry.loading||entry.completionLoading||entry.busy||entry.uncertain||entry.completionUncertain||!entry.data)return;
  if(kind==='enqueue'&&(!foundryEpubReady()||!entry.data.settings?.recipients?.length))return;
  const values=kind==='config'?deliveryFormValues():{};
  if(kind==='config')entry.draft=values;
  // A deliberate retry of an uncertain request keeps its key and original payload.
  const signature=JSON.stringify(values), previous=entry.requests[kind];
  const request=previous?.signature===signature?previous:{signature,body:{idempotencyKey:crypto.randomUUID(),...(kind==='config'?{expectedSettingsDigest:entry.data.settings?.settingsDigest||null,...values}:{})}};
  entry.requests[kind]=request;entry.version++;entry.busy=kind;entry.error=false;
  entry.notice=kind==='enqueue'?'Queueing the saved EPUB…':'Saving delivery settings…';renderFoundryDelivery();
  try{
    const result=await foundryApi(deliveryRoot(project)+'/'+kind,{method:'POST',body:JSON.stringify(request.body)});
    if(!result.ok||result.projection?.projectId!==project)throw new Error('The server did not confirm this request.');
    entry.data=result.projection;delete entry.requests[kind];entry.uncertain=false;
    if(kind==='config'){entry.draft=null;entry.notice='Kindle delivery settings saved.';}
    else entry.notice=result.queuedCount?`Queued ${result.queuedCount} EPUB ${result.queuedCount===1?'delivery':'deliveries'}; awaiting the active writing workflow’s email connection.`:'This saved EPUB already has a delivery record for the selected recipients. Check its status below.';
  }catch(error){
    entry.error=true;entry.uncertain=true;
    entry.notice=`${kind==='enqueue'?'Queueing':'Saving settings'} was not confirmed: ${error.message} Refresh delivery status before trying again. This failure was not retried automatically.`;
    // A definitive conflict needs a fresh settings digest after the explicit read refresh.
    if(['delivery_stale_settings','delivery_contract_invalid','delivery_not_configured','foundry_epub_empty','foundry_epub_incomplete','delivery_conflict'].includes(error.code))delete entry.requests[kind];
  }finally{entry.busy=false;if(foundry.project===project)renderFoundryDelivery();}
}
function bindFoundryDelivery() {
  if(foundryDelivery.bound)return;foundryDelivery.bound=true;
  $('#foundry-complete-draft').addEventListener('click',completeFoundryDraft);
  $('#foundry-completion-refresh').addEventListener('click',()=>refreshFoundryCompletion());
  $('#foundry-send-kindle').addEventListener('click',()=>mutateFoundryDelivery('enqueue'));
  $('#foundry-kindle-refresh').addEventListener('click',()=>refreshFoundryDelivery());
  $('#foundry-kindle-form').addEventListener('submit',event=>{event.preventDefault();void mutateFoundryDelivery('config');});
  $('#foundry-kindle-form').addEventListener('input',()=>{if(foundry.project){deliveryEntry().draft=deliveryFormValues();$('#foundry-kindle-saved').textContent='Unsaved delivery settings';}});
  window.addEventListener('beforeunload',event=>{if([...foundryDelivery.projects.values()].some(entry=>entry.draft)){event.preventDefault();event.returnValue='';}});
}

function observeFoundryCompletion(projection,expectedVersion) {
  const entry=deliveryEntry(projection.projectId);
  if(expectedVersion!==undefined&&expectedVersion!==entry.completionVersion)return;
  entry.completion=projection.completion||null;
  entry.completionLoaded=true;entry.completionUncertain=false;entry.completionError=false;entry.completionNotice='';
  if(entry.completion?.current&&entry.requests.complete?.body.data.snapshotDigest===entry.completion.snapshotDigest)delete entry.requests.complete;
}
function renderFoundryCompletion() {
  const entry=deliveryEntry(), completion=entry.completion, button=$('#foundry-complete-draft');
  const busy=Boolean(foundry.routing||entry.loading||entry.completionLoading||entry.busy);
  button.disabled=busy||entry.uncertain||entry.completionUncertain||!entry.completionLoaded||!foundryEpubReady()||Boolean(completion?.current);
  button.textContent=entry.busy==='complete'?'Marking draft complete…':'Mark draft complete';
  button.setAttribute('aria-busy',String(entry.busy==='complete'));
  button.title=completion?.current?'The current saved book is already marked complete.':!foundryEpubReady()?'Draft every planned chapter before marking the saved book complete.':'Mark this saved book complete; enabled Kindle delivery queues its EPUB.';
  $('#foundry-completion-refresh').disabled=!foundry.project||Boolean(entry.completionLoading||entry.busy);
  const status=$('#foundry-completion-status');
  status.classList.toggle('is-error',entry.completionError);
  status.title=completion?.snapshotDigest?`Saved completion snapshot: ${completion.snapshotDigest}`:'';
  status.textContent=entry.completionLoading?'Checking saved draft completion…':entry.completionNotice||(!entry.completionLoaded?'Loading draft completion status…':completion?.current?`Current saved draft marked complete · ${Object.keys(completion.chapterDigests||{}).length} chapters · ${foundryStamp(completion.recordedAt)} · version ${completion.snapshotDigest.slice(0,8)}`:completion?'The saved draft has changed since its last completion. Mark it complete when this revision is ready.':'The current saved draft has not been marked complete.');
}
async function refreshFoundryCompletion(project=foundry.project) {
  if(!project)return;
  const entry=deliveryEntry(project);
  if(entry.busy||entry.completionLoading)return;
  const version=entry.completionVersion;
  entry.completionLoading=true;entry.completionError=false;
  if(foundry.project===project)renderFoundryDelivery();
  try{
    const projection=await foundryApi(`/v1/projects/${encodeURIComponent(project)}/story-foundry`);
    if(projection.projectId!==project)throw new Error('Completion status belongs to a different project.');
    observeFoundryCompletion(projection,version);
  }catch(error){entry.completionUncertain=true;entry.completionError=true;entry.completionNotice=`Could not refresh completion status: ${error.message}`;}
  finally{entry.completionLoading=false;if(foundry.project===project)renderFoundryDelivery();}
}
async function completeFoundryDraft() {
  const project=foundry.project, entry=deliveryEntry(project);
  if(!project||foundry.routing||entry.loading||entry.completionLoading||entry.busy||entry.uncertain||entry.completionUncertain||!entry.completionLoaded||entry.completion?.current||!foundryEpubReady())return;
  const root=`/v1/projects/${encodeURIComponent(project)}/story-foundry`;
  entry.completionVersion++;entry.busy='complete';entry.completionError=false;entry.completionNotice='Checking the saved book before marking it complete…';
  renderFoundryDelivery();let posting=false;
  try{
    const template=await foundryApi(root+'/completion-template');
    if(template.schemaVersion!=='hapa.story-foundry-completion-template.v1'||template.projectId!==project||!template.data?.expectedTailDigest||!template.data?.snapshotDigest||!template.data?.chapterDigests)throw new Error('The server did not return a complete draft snapshot.');
    const signature=JSON.stringify(template.data), previous=entry.requests.complete;
    const request=previous?.signature===signature?previous:{signature,body:{idempotencyKey:crypto.randomUUID(),data:template.data}};
    entry.requests.complete=request;entry.completionNotice='Marking this saved book complete…';
    if(foundry.project===project)renderFoundryDelivery();
    posting=true;
    const result=await foundryApi(root+'/complete',{method:'POST',body:JSON.stringify(request.body)});
    if(!result.ok||!result.completion||result.completion.snapshotDigest!==template.data.snapshotDigest)throw new Error('The server did not confirm this completion.');
    entry.completion=result.completion;entry.completionLoaded=true;entry.completionUncertain=false;delete entry.requests.complete;
    const queued=result.delivery?.queuedCount||0;
    entry.completionNotice=`Saved draft marked complete · version ${result.completion.snapshotDigest.slice(0,8)}. `+(queued?`${queued} EPUB ${queued===1?'delivery is':'deliveries are'} queued for a one-time send by the active writing workflow through its email connection.`:result.delivery?.deduplicatedCount?'This EPUB already has Kindle delivery records; check their status below.':'No new Kindle delivery was queued.');
  }catch(error){
    entry.completionError=true;entry.completionUncertain=posting;
    entry.completionNotice=`${posting?'Draft completion was not confirmed':'Could not prepare draft completion'}: ${error.message}`+(posting?' Refresh completion status before trying again. This failure was not retried automatically.':'');
    if(['foundry_stale_revision','foundry_completion_snapshot_changed','foundry_conflict','foundry_completion_incomplete'].includes(error.code))delete entry.requests.complete;
  }finally{entry.completionVersion++;entry.busy=false;if(foundry.project===project)renderFoundryDelivery();}
  // Read-only status refresh exposes newly queued delivery records without touching notes.
  if(!entry.completionError)await refreshFoundryDelivery(project);
}

/* Continuity is an explicit, edition-bound ledger; dates never invent causality. */
const foundryContinuity={projects:new Map()};
const continuitySections={timeline:'Timeline',characters:'Character state',wiki:'Wiki',reviews:'Wisdom reviews',protocol:'Writing protocol',seeds:'Seed library'};
const continuityWikiTypes={character:'People & characters',place:'Places',skill:'Skills',mechanic:'Mechanics',term:'Key terms',faction:'Factions',culture:'Cultures',economy:'Economies',item:'Items'};
function continuityEntry(){if(!foundryContinuity.projects.has(foundry.project))foundryContinuity.projects.set(foundry.project,{section:'timeline',editionId:'',book:'',chapter:'',scene:'',asOfSequence:'',query:'',wikiType:'all',limit:60,index:null,state:null,characterId:'',cut:'reader',sequence:'',stateToken:0});return foundryContinuity.projects.get(foundry.project);}
function foundryContinuityRecord(r){return String(r?.fields?.kind||'').startsWith('continuity-')||r?.fields?.kind==='writing-protocol';}
function continuityMeta(r){return r?.fields?.continuity||{};}
function continuityQuery(s=continuityEntry(),extra={}){const p=new URLSearchParams();for(const [k,v] of Object.entries({editionId:s.editionId,asOfSequence:s.asOfSequence,book:s.book,chapter:s.chapter,scene:s.scene,...extra}))if(v!==''&&v!==null&&v!==undefined)p.set(k,String(v));return p.size?'?'+p.toString():'';}
function continuityKindSection(r){const k=r?.fields?.kind;return k==='continuity-event'||k==='continuity-scene-checkpoint'?'timeline':k==='continuity-review-manifest'?'reviews':k==='writing-protocol'||k==='continuity-protocol'||k==='continuity-edition'?'protocol':k==='continuity-seed'?'seeds':k==='continuity-wiki'?'wiki':null;}
function continuityItems(s=continuityEntry()){
  const d=s.index||{};
  if(s.section==='timeline')return [...(d.events||[]),...(d.checkpoints||[])].sort((a,b)=>{const x=continuityMeta(a).reader||{},y=continuityMeta(b).reader||{};return (x.book||0)-(y.book||0)||(x.chapter||0)-(y.chapter||0)||(x.scene||0)-(y.scene||0)||a.title.localeCompare(b.title);});
  if(s.section==='wiki'||s.section==='characters')return (d.wiki||[]).filter(r=>s.section!=='characters'||continuityMeta(r).wikiType==='character');
  if(s.section==='reviews')return d.reviews||[];
  return s.section==='protocol'?[...foundryRecords().filter(r=>r.fields.kind==='writing-protocol'||r.fields.kind==='continuity-protocol'),...(d.editions||[])]:foundryRecords().filter(r=>continuityKindSection(r)===s.section);
}
async function loadFoundryContinuity(force,token){
  const s=continuityEntry(),path=foundryRoot()+'/continuity';
  let index=await foundryApi(path+continuityQuery(s));if(token!==foundry.load)return;s.index=index;
  if(!s.editionId&&index.editions?.length){s.editionId=index.editions.find(r=>continuityMeta(r).mode==='rehearsal')?.id||index.editions[0].id;index=await foundryApi(path+continuityQuery(s));if(token!==foundry.load)return;s.index=index;}
  const selected=[...(index.editions||[]),...(index.events||[]),...(index.checkpoints||[]),...(index.wiki||[]),...(index.reviews||[]),...foundryRecords().filter(r=>['protocol','seeds'].includes(continuityKindSection(r)))].find(r=>r.id===foundry.selected);
  if(selected&&!(s.section==='characters'&&continuityMeta(selected).wikiType==='character'))s.section=continuityKindSection(selected)||s.section;
  s.selectionUnavailable=Boolean(foundry.selected&&!selected);
  if(!selected)foundry.selected=continuityItems(s)[0]?.id||null;
  if(foundry.selected){const ordinary=['writing-protocol','continuity-protocol','continuity-seed'].includes(foundryRecord(foundry.selected)?.fields.kind),detail=await foundryApi((ordinary?foundryRoot():path)+'/records/'+encodeURIComponent(foundry.selected)+(ordinary?'':continuityQuery(s)));if(token!==foundry.load)return;foundry.detail=detail;}
  if(s.section==='characters'){s.characterId=foundry.selected||'';s.state=null;if(s.characterId){const result=await foundryApi(path+'/state'+continuityQuery(s,{characterId:s.characterId,cut:s.cut,sequence:s.cut==='subjective'?s.sequence:'',book:s.cut==='subjective'?'':s.book,chapter:s.cut==='subjective'?'':s.chapter,scene:s.cut==='subjective'?'':s.scene}));if(token!==foundry.load)return;s.state=result;}}
}

function continuityReader(reader){return reader?`Book ${reader.book} · chapter ${reader.chapter} · scene ${reader.scene}`:'Reader position not recorded';}
function continuityLabel(r){const m=continuityMeta(r);return r.fields.kind==='continuity-event'?continuityReader(m.reader):r.fields.kind==='continuity-scene-checkpoint'?`Scene checkpoint · ${continuityReader(m.reader)}`:r.fields.kind==='continuity-review-manifest'?`Book ${m.book} · ${m.status||'pending'}`:continuityWikiTypes[m.wikiType]||r.fields.kind||r.type;}
function continuityRow(r,pinned=false){return `<a class="foundry-continuity-row" href="${foundryHash('continuity',r.id)}" ${r.id===foundry.selected?'aria-current="page"':''}>${pinned?'<small>Selected · outside filters</small>':''}<strong>${esc(r.title)}</strong><small>${esc(continuityLabel(r))}</small><span>${esc(r.fields.summary||'')}</span></a>`;}
function continuityMatches(r,s=continuityEntry()){const m=continuityMeta(r);return (s.section!=='wiki'||s.wikiType==='all'||m.wikiType===s.wikiType)&&[r.title,r.fields.summary,r.searchText||r.content,continuityLabel(r)].join(' ').toLowerCase().includes(s.query.toLowerCase());}
function continuityReference(id){const r=foundryRecord(id);return r?`<a href="${foundryHash(foundryTabFor(r),id)}">${esc(r.title)}</a>`:esc(id??'Unknown');}
function continuityPlain(v){if(v===null||v===undefined)return 'Unknown';if(typeof v==='object')return Array.isArray(v)?v.map(continuityPlain).join(', '):Object.entries(v).map(([k,x])=>`${k}: ${continuityPlain(x)}`).join('; ');return String(v);}
function continuityTable(headers,rows,label){return `<div class="foundry-table-scroll" role="region" aria-label="${esc(label)}" tabindex="0"><table class="foundry-continuity-table"><thead><tr>${headers.map(h=>`<th scope="col">${esc(h)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>'<tr>'+row.map(v=>'<td>'+v+'</td>').join('')+'</tr>').join('')}</tbody></table></div>`;}
function continuityDeltaAfter(d){return d.op==='remove'?'Removed':d.op==='increment'?(typeof d.expected==='number'&&typeof d.value==='number'?d.expected+d.value:'Unknown (increment '+continuityPlain(d.value)+')'):continuityPlain(d.value);}
function renderContinuityEvent(record){
  const m=continuityMeta(record),c=m.coordinates||{};
  return `<section class="foundry-box"><h3>Where this happens</h3><p>${esc(continuityReader(m.reader))}</p><dl class="foundry-continuity-coordinates">${[['Continuum / GTM',c.continuumId],['World',c.worldId],['Timeline',c.timelineId],['Place',c.placeId],['Local clock',c.localTime?.label||'Unknown']].map(([k,v])=>`<div><dt>${k}</dt><dd>${k==='Local clock'?esc(v):continuityReference(v)}</dd></div>`).join('')}</dl><p class="foundry-status">Local clocks compare only within their recorded world, timeline and unit. Story order is not elapsed time.</p>${c.clockId||c.referenceFrameId?`<p><b>Clock / reference frame:</b> ${esc(c.clockId||'Unknown')} · ${esc(c.referenceFrameId||'Unknown')}</p>`:''}${c.geo?`<p><b>Position (${esc(c.geo.frameId)}):</b> ${Object.entries(c.geo.axes||{}).map(([axis,value])=>`${esc(axis)} ${esc(continuityPlain(value))} ${esc(c.geo.units?.[axis]||'')}`).join(' · ')}</p>`:''}${c.localTime?.value!==null&&c.localTime?.value!==undefined?`<p><b>Local coordinate:</b> ${esc(c.localTime.value)} ${esc(c.localTime.unit||'')} ${c.localTime.uncertainty!==undefined?' · uncertainty '+esc(continuityPlain(c.localTime.uncertainty)):''}${c.localTime.interval?' · interval '+esc(continuityPlain(c.localTime.interval)):''}</p>`:''}${(m.participants||[]).length?continuityTable(['Character','Experienced event','Recorded subjective elapsed'],m.participants.map(p=>[continuityReference(p.characterId),esc(p.sequence),p.elapsed?`${esc(continuityPlain(p.elapsed.value))} ${esc(p.elapsed.unit)}`:'Unknown']),'Character experience order'):''}${(m.deltas||[]).length?`<h4>What changed, and why</h4>${continuityTable(['Character','Change','Before → after','Reason'],m.deltas.map(d=>[continuityReference(d.characterId),esc(`${d.field}${d.key?' · '+d.key:''} (${d.op})`),`${esc(continuityPlain(d.expected))} → ${esc(continuityDeltaAfter(d))}`,esc(d.reason)]),'Recorded state changes')}`:'<p>No state change has been recorded for this event.</p>'}${m.causes?.length?`<p><b>Recorded causes:</b> ${m.causes.map(continuityReference).join(' · ')}</p>`:''}</section>`;
}
function renderContinuityReview(record){
  const m=continuityMeta(record),a=m.assessments||[],cards=m.cards||[],book=new Set(a.filter(x=>x.scope==='book').map(x=>x.cardId)),series=new Set(a.filter(x=>x.scope==='series').map(x=>x.cardId)),pending=a.filter(x=>x.disposition==='pending').length;
  return `<section class="foundry-box"><h3>Book ${esc(m.book)} · Wisdom checkpoint</h3><div class="foundry-metrics">${[[cards.length,'pinned Cards'],[book.size,'book-scope assessments recorded'],[series.size,'series-scope assessments recorded'],[pending,'pending dispositions']].map(([v,l])=>`<div class="foundry-metric"><strong>${v}</strong><span>${l}</span></div>`).join('')}</div><p>160 Cards are required in each scope. Counts show recorded assessments; they do not certify quality, reader tests or acceptance.</p><p><b>Declared checkpoint:</b> ${esc(m.status||'pending')}. ${record.coverage?`Owner readiness: ${record.coverage.ready?'requirements satisfied':'requirements remain'}. Book ${esc(record.coverage.bookAssessed)} / 160; series ${esc(record.coverage.seriesAssessed)} / 160.`:''}</p>${a.length?`<details><summary>Card findings &amp; next actions (${a.length})</summary>${a.map(x=>`<article class="foundry-note"><h4>${esc(x.cardId)} · ${esc(x.scope)}</h4><p>${esc(x.diagnosis)}</p><p><b>Action:</b> ${esc(x.recommendedAction)}</p><p><b>Preserve:</b> ${esc(x.preserveNote)}</p><p><b>Prospective success test:</b> ${esc(x.successTest)}</p><p>${esc(x.disposition)} · ${esc(x.dispositionReason)}</p></article>`).join('')}</details>`:'<p>No assessments have been recorded. This is an empty checkpoint, not a completed review.</p>'}</section>`;
}
function continuityDisclosure(gaps){return gaps?.length?`<aside class="foundry-box foundry-continuity-disclosure" role="status"><h4>Some later information is withheld</h4><ul>${gaps.map(g=>`<li>${esc(g.reason||continuityPlain(g))}</li>`).join('')}</ul><p class="foundry-status">This cutoff may show an earlier disclosed page or partial state. Clear reader cutoffs for the current editorial view.</p></aside>`:'';}
function renderContinuityState(s=continuityEntry()){
  const d=s.state;if(!d)return '<p class="foundry-status">Choose a character with recorded continuity to inspect their state.</p>';
  const rows=Object.entries(d.state||{}).map(([k,v])=>[esc(k),v&&typeof v==='object'&&!Array.isArray(v)?Object.entries(v).map(([key,value])=>`<p>${continuityReference(key)}: ${esc(continuityPlain(value))}</p>`).join('')||'No entries recorded':esc(continuityPlain(v))]);
  return `${continuityDisclosure(d.disclosureGaps)}<section class="foundry-box"><h3>Character state at this cutoff</h3><p class="foundry-status">Replayed from explicit, versioned changes. An absent field is unknown; no level or skill is inferred from XP.</p>${rows.length?continuityTable(['State','Recorded value'],rows,'Character state'):'<p>No initial state or earned changes have been recorded at this cutoff.</p>'}${d.inheritedFrom?.length?`<details><summary>Fork inheritance · an origin, not an identity merger</summary>${d.inheritedFrom.map(origin=>`<p>From ${continuityReference(origin.characterId)} at ${continuityReference(origin.eventId)}.</p><p><b>Inherited:</b> ${esc((origin.inheritedFields||[]).join(', ')||'No fields declared')}.</p><p><b>Not inherited:</b> ${esc((origin.notInheritedFields||[]).join(', ')||'No exclusions declared')}.</p>`).join('')}</details>`:''}${d.conflicts?.length?`<div class="foundry-status is-error" role="status">${d.conflicts.length} replay conflict(s). This state requires review: ${esc(d.conflicts.map(continuityPlain).join(' · '))}</div>`:''}<nav class="foundry-page-turn" aria-label="Character event cutoff"><button type="button" class="ghost" data-continuity-step="previous" ${d.neighbors?.previous?'':'disabled'}>← Previous event</button><button type="button" class="ghost" data-continuity-step="next" ${d.neighbors?.next?'':'disabled'}>Next event →</button></nav>${d.applied?.length?`<details><summary>Why this state changed · ${d.applied.length} events</summary>${d.applied.map(e=>`<article class="foundry-note"><h4>${continuityReference(e.eventId)}</h4><small>${esc(continuityReader(e.reader))} · experienced event ${esc(e.subjectiveSequence)}</small>${(e.deltas||[]).map(x=>`<p><b>${esc(x.field)}${x.key?' · '+esc(x.key):''}:</b> ${esc(x.reason)}<br>${esc(continuityPlain(x.expected))} → ${esc(continuityDeltaAfter(x))}</p>`).join('')}</article>`).join('')}</details>`:''}</section>`;
}
function renderFoundryContinuityDetail(){
  if(!foundry.detail)return '<div class="foundry-empty">Choose an entry to read its full page, history and discussion.</div>';
  const s=continuityEntry(),r=(foundry.detail.history||[]).find(x=>x.revisionId===foundry.revision)||foundry.detail.record,m=continuityMeta(r);
  const original=foundry.detail;foundry.detail={...original,history:original.history?.length?original.history:[original.record],comparisons:original.comparisons||[],answers:original.answers||[]};let html;try{html=renderFoundryDetail();}finally{foundry.detail=original;}
  if(s.asOfSequence||s.book||s.chapter||s.scene){html=html.replace(/<details><summary>Revise this record<\/summary>[\s\S]*?<\/form><\/details>/,'');html=html.replace(/<section class="foundry-discussion">[\s\S]*?<\/section>/,'<p class="foundry-status">This cutoff view is read-only. Clear reader cutoffs and Saved revision to return to current discussion and editing.</p>');}
  return `${continuityDisclosure(foundry.detail.disclosureGaps)}${s.section==='characters'?`<div id="foundry-continuity-state-result" aria-live="polite">${renderContinuityState(s)}</div>`:''}${m.reader&&r.fields.kind==='continuity-event'?renderContinuityEvent(r):''}${r.fields.kind==='continuity-review-manifest'?renderContinuityReview({...r,coverage:s.index?.reviews?.find(x=>x.id===r.id)?.coverage}):''}${r.fields.kind==='continuity-scene-checkpoint'?`<section class="foundry-box"><h3>Scene checkpoint</h3><p>${esc(continuityReader(m.reader))} · ${esc(m.status)}</p><p>Source chapter: ${continuityReference(m.chapterId)}</p><p>Declared events: ${(m.eventIds||[]).map(continuityReference).join(' · ')||'None recorded'}</p><p>Introduced: ${(m.introducedIds||[]).map(continuityReference).join(' · ')||'None declared'}</p><p>Used: ${(m.usedIds||[]).map(continuityReference).join(' · ')||'None declared'}</p><p class="foundry-status">Readiness checks declared references and exact saved evidence; it does not scan prose for every entity.</p></section>`:''}${r.fields.truthLabel?`<p class="foundry-status">Source status: ${esc(r.fields.truthLabel)}${m.validFrom?' · available from '+esc(continuityReader(m.validFrom)):''}</p>`:''}${html}`;
}
function renderContinuityCreate(){const s=continuityEntry();if(s.section!=='wiki'||s.asOfSequence||s.book||s.chapter||s.scene||!s.editionId)return '';return `<details class="foundry-box"><summary>Add a wiki page</summary><p>A proposed page in this edition. Save useful descriptions now; add earned state and evidence through the continuity writer when those events exist.</p><form id="foundry-continuity-create" class="foundry-form"><label>Page title<input name="title" required maxlength="500"></label><label>Page type<select name="wikiType">${Object.entries(continuityWikiTypes).map(([k,v])=>`<option value="${k}">${v}</option>`).join('')}</select></label><label>Summary<input name="summary" maxlength="1000"></label><label>Page text (Markdown)<textarea name="content" rows="9" required></textarea></label><div class="foundry-continuity-cut"><label>Known from book<input name="book" type="number" min="1" required value="1"></label><label>Chapter<input name="chapter" type="number" min="1" required value="1"></label><label>Scene<input name="scene" type="number" min="1" required value="1"></label></div><button class="primary" type="submit">Save proposed wiki page</button><div class="foundry-form-status" role="status"></div></form></details>`;}
function renderFoundryContinuity(){
  const s=continuityEntry(),d=s.index||{},editions=d.editions||[],edition=editions.find(x=>x.id===s.editionId),mode=continuityMeta(edition).mode;
  return `<section class="foundry-continuity"><header class="foundry-system-hero"><div><p class="foundry-kicker">A living story reference</p><h3>Keep the world in step with the story.</h3><p>Follow events, places and people through each edition. See what a character has experienced, what they have earned, and the source behind a change.</p><p class="foundry-system-boundary">${mode==='rehearsal'?'Rehearsal edition · demonstrations and proposed rules do not rewrite the manuscript.':mode==='tracked'?'Tracked edition · recorded checkpoints validate declared references; prose is not scanned automatically.':'Choose an edition to inspect its recorded continuity.'}</p></div><ol class="foundry-system-path"><li><span>01</span> Read the writing protocol</li><li><span>02</span> Follow places, clocks &amp; experience</li><li><span>03</span> Record evidence and discuss changes</li></ol></header><nav class="foundry-continuity-nav" aria-label="Continuity workspace">${Object.entries(continuitySections).map(([k,v])=>`<button type="button" class="ghost" data-continuity-section="${k}" aria-pressed="${s.section===k}">${v}</button>`).join('')}</nav><form id="foundry-continuity-cut-form" class="foundry-continuity-controls"><label>Edition<select name="editionId"><option value="">Choose edition</option>${editions.map(r=>`<option value="${esc(r.id)}" ${r.id===s.editionId?'selected':''}>${esc(r.title)} · ${esc(continuityMeta(r).mode)}</option>`).join('')}</select></label><label>Book cutoff<input name="book" type="number" min="1" value="${esc(s.book)}" placeholder="All"></label><label>Chapter<input name="chapter" type="number" min="1" value="${esc(s.chapter)}" placeholder="All"></label><label>Scene<input name="scene" type="number" min="1" value="${esc(s.scene)}" placeholder="All"></label><label>Saved revision<input name="asOfSequence" type="number" min="1" max="${esc(foundry.data.tail?.sequence||d.tail?.sequence||1)}" value="${esc(s.asOfSequence)}" placeholder="Current" aria-describedby="continuity-history-help"></label><button class="ghost" type="submit">Apply cutoff</button></form><p id="continuity-history-help" class="foundry-status">Book/chapter/scene limits what the reader can see. Saved revision selects an earlier editorial checkpoint, not a date inside the story.${s.asOfSequence?' Historical records are read-only.':''}${['protocol','seeds'].includes(s.section)?' Protocol and source-library pages are reference material, outside the story cutoff.':''}</p>${s.section==='characters'?`<form id="foundry-continuity-state-form" class="foundry-continuity-controls"><label>Follow character<select name="characterId">${(d.wiki||[]).filter(r=>continuityMeta(r).wikiType==='character').map(r=>`<option value="${esc(r.id)}" ${r.id===s.characterId?'selected':''}>${esc(r.title)}</option>`).join('')}</select></label><label>State order<select name="cut"><option value="reader" ${s.cut==='reader'?'selected':''}>Reader order (cutoff above)</option><option value="subjective" ${s.cut==='subjective'?'selected':''}>Character experience</option></select></label><label>Experienced event<input name="sequence" type="number" min="0" value="${esc(s.sequence)}" placeholder="All recorded" aria-describedby="continuity-subjective-help"></label><button class="ghost" type="submit">Inspect state</button></form><p id="continuity-subjective-help" class="foundry-status">Character experience mode may reveal events beyond the reader cutoff; use Reader order to avoid those spoilers.</p>`:''}<p id="foundry-continuity-status" role="status" class="foundry-status">${s.selectionUnavailable?'That entry is not available in the selected edition or cutoff. Showing the available entries.':''}</p>${continuityDisclosure(d.disclosureGaps)}${d.validation?.issues?.length?`<details class="foundry-box"><summary>${d.validation.issues.length} continuity issue(s) to review</summary><ul>${d.validation.issues.map(x=>`<li>${esc(continuityPlain(x))}</li>`).join('')}</ul></details>`:''}${renderContinuityCreate()}<div class="foundry-layout foundry-continuity-layout"><nav class="foundry-outline" aria-label="${esc(continuitySections[s.section])} entries"><h3>${esc(continuitySections[s.section])}</h3><label for="foundry-continuity-search">Search this section</label><input id="foundry-continuity-search" type="search" value="${esc(s.query)}" placeholder="Title, page text, summary or type…">${s.section==='wiki'?`<label for="foundry-continuity-type">Page type</label><select id="foundry-continuity-type"><option value="all">All pages</option>${Object.entries(continuityWikiTypes).map(([k,v])=>`<option value="${k}" ${s.wikiType===k?'selected':''}>${v}</option>`).join('')}</select>`:''}<p id="foundry-continuity-count" class="foundry-status"></p><div id="foundry-continuity-list"></div><button id="foundry-continuity-more" type="button" class="ghost" hidden>Show more</button></nav><div class="foundry-detail" id="foundry-detail">${renderFoundryContinuityDetail()}</div></div></section>`;
}
function updateFoundryContinuityList(){const s=continuityEntry(),items=continuityItems(s),matches=items.filter(r=>continuityMatches(r,s)),shown=matches.slice(0,s.limit),selected=items.find(r=>r.id===foundry.selected),list=$('#foundry-continuity-list');if(!list)return;list.innerHTML=(selected&&!shown.includes(selected)?continuityRow(selected,true):'')+shown.map(r=>continuityRow(r)).join('')||'<p>No saved entries match. Nothing has been inferred or generated.</p>';$('#foundry-continuity-count').textContent=`${matches.length} matching entries`;$('#foundry-continuity-more').hidden=shown.length>=matches.length;}
async function continuityStep(direction){const s=continuityEntry(),id=s.state?.neighbors?.[direction];if(!id)return;const status=$('#foundry-continuity-status'),project=foundry.project,character=s.characterId,routeToken=foundry.load,token=++s.stateToken,base=foundryRoot()+'/continuity';status.textContent='Loading character event…';try{const detail=await foundryApi(base+'/records/'+encodeURIComponent(typeof id==='string'?id:id.eventId)+continuityQuery(s,{book:'',chapter:'',scene:''}));if(project!==foundry.project||token!==s.stateToken||routeToken!==foundry.load||character!==s.characterId||foundry.tab!=='continuity')return;const m=continuityMeta(detail.record),participant=(m.participants||[]).find(p=>p.characterId===character);if(!participant)throw new Error('That event does not contain the selected character. Refresh continuity state.');if(s.cut==='subjective')s.sequence=String(participant.sequence);else Object.assign(s,Object.fromEntries(['book','chapter','scene'].map(k=>[k,String(m.reader[k])])));await routeStoryFoundry();}catch(e){if(project===foundry.project&&token===s.stateToken)status.textContent=e.message;}}
function bindFoundryContinuity(){
  if(foundry.tab!=='continuity')return;const s=continuityEntry();
  const bind=(selector,event,fn)=>{const el=$(selector);if(el&&!el.dataset.continuityBound){el.dataset.continuityBound='true';el.addEventListener(event,fn);}};
  $$('[data-continuity-section]').forEach(b=>{if(b.dataset.continuityBound)return;b.dataset.continuityBound='true';b.addEventListener('click',()=>{s.section=b.dataset.continuitySection;s.query='';s.limit=60;foundry.selected=null;const hash=foundryHash('continuity');if(location.hash===hash)routeStoryFoundry();else location.hash=hash;});});
  bind('#foundry-continuity-search','input',e=>{s.query=e.target.value;s.limit=60;updateFoundryContinuityList();});bind('#foundry-continuity-type','change',e=>{s.wikiType=e.target.value;s.limit=60;updateFoundryContinuityList();});bind('#foundry-continuity-more','click',()=>{s.limit+=60;updateFoundryContinuityList();});
  bind('#foundry-continuity-cut-form','submit',e=>{e.preventDefault();for(const k of ['editionId','book','chapter','scene','asOfSequence'])s[k]=e.target.elements[k].value;s.stateToken++;routeStoryFoundry(true);});
  bind('#foundry-continuity-state-form','submit',e=>{e.preventDefault();for(const k of ['characterId','cut','sequence'])s[k]=e.target.elements[k].value;const hash=foundryHash('continuity',s.characterId);if(location.hash===hash)routeStoryFoundry();else location.hash=hash;});
  $$('[data-continuity-step]').forEach(b=>{if(b.dataset.continuityBound)return;b.dataset.continuityBound='true';b.addEventListener('click',()=>continuityStep(b.dataset.continuityStep));});
  const form=$('#foundry-continuity-create');if(form&&!form.dataset.continuityBound){form.dataset.continuityBound='true';bindFoundryFormDraft(form,'continuity-create-'+s.editionId,['title','wikiType','summary','content','book','chapter','scene']);form.addEventListener('submit',createContinuityWiki);}
  updateFoundryContinuityList();
}
function rememberContinuityNote(){const f=$('#foundry-note');if(!f||f.dataset.continuitySaved)return;const s=continuityEntry();s.noteContexts??={};s.noteContexts[f.dataset.record||'all']={body:f.elements.body.value,replyToEventId:f.elements.replyToEventId.value,supersedesEventId:f.elements.supersedesEventId.value,label:$('#foundry-reply-label')?.textContent||''};}
function restoreContinuityNote(){if(foundry.tab!=='continuity')return;const f=$('#foundry-note'),saved=f&&continuityEntry().noteContexts?.[f.dataset.record||'all'];if(!saved)return;for(const k of ['body','replyToEventId','supersedesEventId'])f.elements[k].value=saved[k];const label=$('#foundry-reply-label');if(label)label.textContent=saved.label;}

async function createContinuityWiki(e){
  e.preventDefault();const f=e.target,s=continuityEntry(),project=foundry.project,edition=s.editionId,base=foundryRoot(),button=f.querySelector('button[type="submit"]'),status=f.querySelector('.foundry-form-status');
  if(!edition||s.asOfSequence||button.disabled)return;
  const v=Object.fromEntries(['title','wikiType','summary','content','book','chapter','scene'].map(k=>[k,f.elements[k].value]));
  s.createIds??={};s.createIds[edition]??='continuity-wiki-'+crypto.randomUUID();const id=s.createIds[edition];
  button.disabled=true;status.textContent='Preparing the proposed wiki page…';status.classList.remove('is-error');
  try{
    const current=await foundryApi(base);if(project!==foundry.project||edition!==s.editionId)throw new Error('The project or edition changed. Return to the page draft to save it.');
    if(current.records.some(r=>r.id===id)){
      const saved=(await foundryApi(base+'/records/'+encodeURIComponent(id))).record;
      if(project!==foundry.project||edition!==s.editionId)throw new Error('The project or edition changed. Return to the page draft to review its saved version.');
      const m=continuityMeta(saved),same=saved.title===v.title&&saved.content===v.content&&saved.fields.summary===v.summary&&m.wikiType===v.wikiType&&['book','chapter','scene'].every(k=>m.validFrom[k]===Number(v[k]));
      if(!same){status.innerHTML=`This request already saved a page. Your changed form text is preserved. <a href="${foundryHash('continuity',id)}">Open the saved page</a> to review or revise it; this retry will not overwrite it.`;return;}
      delete foundry.drafts[f.dataset.draftKey];delete s.createIds[edition];status.textContent='This page is already saved. Opening its current revision…';location.hash=foundryHash('continuity',id);await routeStoryFoundry(true);return;
    }
    const record={id,type:'lore',title:v.title,content:v.content,status:'planned',order:0,links:[edition],fields:{kind:'continuity-wiki',truthLabel:'proposal',summary:v.summary,continuity:{schemaVersion:'hapa.story-continuity.v1',editionId:edition,wikiType:v.wikiType,validFrom:{book:Number(v.book),chapter:Number(v.chapter),scene:Number(v.scene)},validUntil:null,sourceRecordIds:[],references:[]}}};
    const pkg={schemaVersion:'hapa.story-foundry-package.v1',packageId:'wiki-'+id,title:current.title,summary:current.summary,records:[record],sources:[]};
    const bytes=await crypto.subtle.digest('SHA-256',new TextEncoder().encode(JSON.stringify(pkg))),sourceDigest=Array.from(new Uint8Array(bytes),b=>b.toString(16).padStart(2,'0')).join('');
    if(project!==foundry.project||edition!==s.editionId)throw new Error('The project or edition changed. Return to the page draft to save it.');
    button.disabled=false;const result=await foundrySave(f,'package-imported',{package:pkg,sourceDigest,actorLabel:'Human wiki author'});
    if(result){delete s.createIds[edition];if(foundry.project!==project)return;location.hash=foundryHash('continuity',id);}
  }catch(error){status.textContent=error.message;status.classList.add('is-error');}finally{button.disabled=false;}
}

// Explicit author retrieval; preserves all draft forms and does not write records.
async function prepareFoundryWritingPacket(event){
  const button=event.currentTarget,status=$('#foundry-writing-packet-status'),project=foundry.project,chapter=button.dataset.chapter,base=foundryRoot();
  button.disabled=true;status.textContent='Retrieving current prose, knowledge and pending review…';
  try{
    const index=await foundryApi(base+'/continuity'),editions=(index.editions||[]).filter(e=>(e.fields.continuity.books||[]).some(b=>b.chapterIds.includes(chapter)));
    if(editions.length!==1)throw new Error('Choose an exact edition through the writing-packet CLI when a chapter belongs to multiple editions.');
    const packet=await foundryApi(base+'/continuity/writing-packet?'+new URLSearchParams({editionId:editions[0].id,chapterId:chapter}));
    if(project!==foundry.project||!button.isConnected)return;
    status.textContent=packet.continuation.allowed?'Current author context prepared. Coverage is declared; this does not certify complete prose understanding.':`Review required before dependent writing: ${packet.continuation.blockers.map(x=>x.code+' ('+x.recordId+')').join('; ')}`;
    const blob=new Blob([JSON.stringify(packet,null,2)],{type:'application/json'}),url=URL.createObjectURL(blob),link=document.createElement('a');
    try{link.href=url;link.download='writing-context-'+chapter+'.json';document.body.appendChild(link);link.click();}finally{link.remove();setTimeout(()=>URL.revokeObjectURL(url),10000);}
  }catch(error){if(project===foundry.project)status.textContent=error.message;}finally{button.disabled=false;}
}
