// Synthetic, file-based map proof. No browser, network, server, subprocess or real data.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.resolve(__dirname,'..'),source=fs.readFileSync(path.join(root,'web/story-foundry.js'),'utf8');
const panel=fs.readFileSync(path.join(root,'web/story-foundry-panel.html'),'utf8').trim();
assert.ok(fs.readFileSync(path.join(root,'web/index.html'),'utf8').includes(panel));
assert.match(panel,/data-foundry-tab="map">Concept map/);
const nodes=new Map(),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function node(){return {innerHTML:'',textContent:'',hidden:false,value:'',dataset:{},listeners:{},addEventListener(k,f){(this.listeners[k]??=[]).push(f);}};}
for(const id of ['group','type','truth','query','list','count','more','connections','more-edges'])nodes.set('#foundry-map-'+id,node());
const detail=node();detail.innerHTML='Unsaved record form';nodes.set('#foundry-detail',detail);
const context=vm.createContext({console,esc,$:id=>nodes.get(id)||null});
vm.runInContext(source+'\nglobalThis.ui={foundry,foundryMap,foundryMapState,foundryMapModel,foundryMapScope,foundryMapMatches,foundryMapKind,renderFoundryMap,renderFoundryMapConnections,updateFoundryMap,bindFoundryMap,bindFoundryFormDraft,renderFoundryDiscussion,renderFoundryDetail};',context);
const ui=context.ui;
const rec=(id,type,fields={},links=[])=>({id,type,title:id,content:'',order:1,status:'planned',fields,links});
const hostile='<img src=x onerror=alert(1)>';
const records=[
 rec('concept','concept',{graphGroup:'m2m-next-pass',truthLabel:'inference',relationships:[{targetId:'song',relation:'draws from '+hostile,rationale:'Interpretation '+hostile,truthLabel:'inference',evidence:[{sourceId:'source',locator:'Turn 2',quote:hostile}]},{targetId:'character',relation:'embodied by',truthLabel:'proposal'}],songIds:['song']},['song','character','source']),
 rec('song','song',{sourceIds:['ancestry:external-seed','world-rules:external']}),rec('character','character',{relationships:[{characterId:'legacy-character',relationship:'Legacy dossier text'}]}),
 rec('chapter','chapter'),rec('scene','plan',{kind:'scene-proposal',graphGroup:'m2m-next-pass',truthLabel:'proposal',relationships:[{targetId:'concept',relation:'explores',truthLabel:'proposal'},{targetId:'chapter',relation:'might follow',truthLabel:'proposal'}],chapterIds:['chapter']},['concept','chapter']),
 rec('source','source',{graphGroup:'m2m-next-pass',truthLabel:'source-evidence'}),rec('unrelated','plan'),
 rec('bad','concept',{graphGroup:'other',relationships:[{targetId:'missing',relation:'absent'},{relation:'malformed'}]})
];
ui.foundry.project='project-a';ui.foundry.tab='map';ui.foundry.data={records,notes:[]};ui.foundry.selected='chapter';ui.foundry.drafts={'note-chapter':'Keep this quiet moment'};
const original=JSON.stringify(records),model=ui.foundryMapModel(),scope=ui.foundryMapScope(model,'m2m-next-pass');
const alternatives=ui.foundryMapModel([rec('a','concept',{relationships:[{targetId:'b',relation:'supports',truthLabel:'proposal',rationale:'One reading'},{targetId:'b',relation:'supports',truthLabel:'inference',rationale:'Another reading'}]}),rec('b','song')]);assert.equal(alternatives.edges.length,2,'different claims must not collapse into one relation');
assert.equal(model.edges.filter(e=>e.from==='concept'&&e.to==='song').length,1,'typed and generic links must not duplicate explicit edge');
assert.equal(model.invalid,2,'legacy relationships are not mislabeled malformed graph edges');
assert.equal(ui.foundryMapKind(records.find(r=>r.id==='scene')),'scene');
assert.equal(scope.invalid,0,'unrelated malformed group must not pollute this view');
assert.ok(scope.ids.has('chapter'));assert.ok(scope.ids.has('character'));assert.ok(!scope.ids.has('unrelated'));
assert.ok(scope.edges.some(e=>e.from==='scene'&&e.to==='chapter'),'incoming scene is visible without revising chapter');
const settings=ui.foundryMapState();settings.group='m2m-next-pass';
let html=ui.renderFoundryMapConnections(model,scope,settings);
assert.match(html,/Leads here/);assert.ok(!html.includes('malformed or unresolved')); assert.match(html,/#story-foundry\/project-a\/map\/scene/);
ui.foundry.selected='concept';html=ui.renderFoundryMapConnections(model,scope,settings);
assert.ok(html.includes('&lt;img'));assert.ok(!html.includes('<img'));assert.match(html,/Interpretation/);assert.match(html,/Source pointers/);assert.match(html,/Turn 2/);
assert.match(html,/<details class="foundry-map-relationship-list"><summary>/);assert.match(html,/leave a note/);
assert.match(html,/Record association/);assert.match(html,/no evidentiary claim/);
ui.renderFoundryMap();ui.bindFoundryMap();ui.bindFoundryMap();assert.equal(nodes.get('#foundry-map-query').listeners.input.length,1,'rebinding detail must not multiply graph listeners');
const beforeDraft=JSON.stringify(ui.foundry.drafts);settings.type='song';settings.query='not matching';settings.truth='proposal';ui.updateFoundryMap();
assert.match(nodes.get('#foundry-map-list').innerHTML,/Selected · outside filters/);assert.match(nodes.get('#foundry-map-list').innerHTML,/\/map\/concept/);
assert.equal(detail.innerHTML,'Unsaved record form');assert.equal(JSON.stringify(ui.foundry.drafts),beforeDraft);assert.equal(ui.foundry.selected,'concept');
assert.equal(JSON.stringify(records),original,'projection must not modify saved records');
// Project-specific filters and stable note record IDs preserve discussion custody.
ui.foundry.project='project-b';assert.equal(ui.foundryMapState().query,'');ui.foundry.project='project-a';assert.equal(ui.foundryMapState().query,'not matching');
assert.match(ui.renderFoundryDiscussion('chapter'),/Keep this quiet moment/);assert.match(ui.renderFoundryDiscussion('chapter'),/data-record="chapter"/);
// Bound rendering is explicit and progressively exposes every matching node/edge.
settings.type='all';settings.query='';settings.truth='all';settings.group='all';
ui.foundry.data.records=Array.from({length:100},(_,i)=>rec('node-'+i,'concept'));ui.foundry.selected='node-99';ui.updateFoundryMap();
assert.equal((nodes.get('#foundry-map-list').innerHTML.match(/class="foundry-map-node"/g)||[]).length,81);assert.equal(nodes.get('#foundry-map-more').hidden,false);
settings.limit=160;ui.updateFoundryMap();assert.equal(nodes.get('#foundry-map-more').hidden,true);
const many=[rec('hub','concept',{relationships:Array.from({length:55},(_,i)=>({targetId:'target-'+i,relation:'references',truthLabel:'proposal'}))}),...Array.from({length:55},(_,i)=>rec('target-'+i,'song'))];
const manyModel=ui.foundryMapModel(many);ui.foundry.selected='hub';settings.edgeLimit=40;
html=ui.renderFoundryMapConnections(manyModel,ui.foundryMapScope(manyModel,'all'),settings);assert.match(html,/49 more in the relationship list/);assert.match(html,/Show 15 more connections/);
settings.edgeLimit=80;html=ui.renderFoundryMapConnections(manyModel,ui.foundryMapScope(manyModel,'all'),settings);assert.ok(!html.includes('id="foundry-map-more-edges"'));
// Oversized graph fields are visible as omissions, with a native detail route.
many[0].mapMetadataOmitted=['relationships'];const omitted=ui.foundryMapModel(many);
html=ui.renderFoundryMapConnections(omitted,ui.foundryMapScope(omitted,'all'),settings);assert.match(html,/metadata too large/);
// On the map, bulky metadata stays collapsed while prose and discussion remain available.
ui.foundry.project='project-a';ui.foundry.tab='map';
const selected={...rec('map-record','concept',{summary:'Useful story context',evidence:['long source metadata']}),content:'Readable proposal',wordCount:2,revisionId:'r1',revisionNumber:1,recordedAt:'2026-01-01T00:00:00Z',recordDigest:'digest'};
ui.foundry.data.records=[selected];ui.foundry.detail={record:selected,history:[selected],comparisons:[],answers:[]};
html=ui.renderFoundryDetail();assert.match(html,/<details class="foundry-record-context"><summary>Record context &amp; source evidence<\/summary>/);
assert.ok(html.indexOf('Readable proposal')<html.indexOf('foundry-record-context'));assert.match(html,/Notes &amp; discussion on this record|Notes & discussion on this record/);
ui.foundry.tab='world';html=ui.renderFoundryDetail();assert.match(html,/<section class="foundry-record-context">/);
ui.foundry.tab='map';
// Unsaved revision forms survive navigation and retain their original optimistic digest.
function form(){return {dataset:{},elements:Object.fromEntries(['title','content','status','reason'].map(k=>[k,{value:k}])),listeners:{},addEventListener(k,f){this.listeners[k]=f;}};}
let edit=form();ui.bindFoundryFormDraft(edit,'edit-chapter',['title','content','status','reason'],'old-head');edit.elements.content.value='Unsaved revision';edit.listeners.input();
let restored=form();ui.bindFoundryFormDraft(restored,'edit-chapter',['title','content','status','reason'],'new-head');assert.equal(restored.elements.content.value,'Unsaved revision');assert.equal(restored.dataset.expectedDigest,'old-head');
ui.foundry.project='project-b';let other=form();ui.bindFoundryFormDraft(other,'edit-chapter',['title','content','status','reason'],'other-head');assert.equal(other.elements.content.value,'content');
assert.match(fs.readFileSync(path.join(root,'web/story-foundry.css'),'utf8'),/prefers-reduced-motion/);
assert.match(source,/Explore connections/);
console.log(JSON.stringify({ok:true,checks:['panel-parity','explicit-typed-link-dedupe','legacy-relations-compatible','incoming-edges','group-isolation','scene-proposal-role','escaped-evidence','association-labels','single-control-bind','selected-outside-filters','filters-preserve-form-DOM','project-filter-isolation','existing-discussion-target','bounded-nodes-and-edges','visible-omissions','collapsed-map-metadata-and-readable-discussion','revision-draft-and-old-digest-preserved']}));
