// File-based synthetic UI checks. No server, browser, subprocess or real mail.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'web/story-foundry.js'), 'utf8');
const panel = fs.readFileSync(path.join(root, 'web/story-foundry-panel.html'), 'utf8').trim();
const index = fs.readFileSync(path.join(root, 'web/index.html'), 'utf8');
assert.ok(index.includes(panel), 'inline panel must match standalone template');
assert.match(panel, /id="foundry-send-kindle"[^>]*disabled/);
assert.match(panel, /not arrival on your Kindle/);
assert.ok(panel.indexOf('id="foundry-kindle-form"') < panel.indexOf('id="foundry-body"'));
assert.match(source, /bindFoundryDelivery\(\);/);
assert.match(source, /syncFoundryDelivery\(force\);/);
const nodes = new Map();
function node() {
  const classes = new Set();
  return {textContent:'',innerHTML:'',value:'',checked:false,disabled:false,hidden:false,attrs:{},listeners:{},
    setAttribute(k,v){this.attrs[k]=v;},
    addEventListener(type,listener){this.listeners[type]=listener;},
    classList:{toggle(name,on){if(on)classes.add(name);else classes.delete(name);},contains:name=>classes.has(name)}};
}
for(const id of ['complete-draft','completion-status','completion-refresh','send-kindle','kindle-refresh','kindle-save','kindle-recipients','kindle-sender','kindle-auto','kindle-status','kindle-deliveries','kindle-empty','kindle-saved','kindle-form'])nodes.set('#foundry-'+id,node());
function $(id){assert.ok(nodes.has(id),'Unexpected DOM access (would risk notes): '+id);return nodes.get(id);}
const listeners = new Map();let serial = 0;
const context=vm.createContext({$,Response,console,crypto:{randomUUID:()=>`synthetic-key-${++serial}`},browserCsrfToken:()=> 'synthetic-csrf',esc:value=>String(value).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),window:{addEventListener(type,listener){listeners.set(type,listener);}}});
vm.runInContext(source+'\nglobalThis.ui={foundry,foundryDelivery,deliveryEntry,deliveryFormValues,renderFoundryDelivery,refreshFoundryDelivery,syncFoundryDelivery,mutateFoundryDelivery,bindFoundryDelivery};',context);
const ui=context.ui, calls=[];
const settings=(digest='settings-a')=>({recipients:['reader@example.test'],senderEmail:'sender@example.test',automaticCompletedDrafts:false,settingsDigest:digest});
const status=(project='project-a',config=settings(),deliveries=[])=>({projectId:project,settings:config,deliveries,counts:{},transport:{kind:'codex-gmail',nativeSender:false}});
const json=(value,code=200)=>new Response(JSON.stringify(value),{status:code,headers:{'Content-Type':'application/json'}});
function ready(project='project-a'){
  ui.foundry.project=project;ui.foundry.routing=false;ui.foundry.data={projectId:project,counts:{chapters:2,writtenChapters:2}};
  ui.foundry.selected='chapter-02';ui.foundry.revision='old-revision';ui.foundry.drafts={'note-chapter-02':'A valuable unfinished note'};
}
function installFetch(responder){calls.length=0;context.fetch=async(url,options={})=>{calls.push({url,options,body:options.body?JSON.parse(options.body):null});return responder(url,options,calls.length);};}
const noteState=()=>JSON.stringify([ui.foundry.selected,ui.foundry.revision,ui.foundry.drafts]);
async function main(){
  ui.bindFoundryDelivery();ui.bindFoundryDelivery();
  assert.ok($('#foundry-send-kindle').listeners.click);
  ui.renderFoundryDelivery();assert.equal($('#foundry-send-kindle').disabled,true);
  ready();const notes=noteState();
  installFetch(()=>json(status('project-a',null)));
  await ui.refreshFoundryDelivery();
  assert.equal(calls.length,1);assert.equal(calls[0].options.method,'GET');assert.equal(calls[0].options.credentials,'same-origin');assert.equal(calls[0].options.cache,'no-store');
  assert.equal($('#foundry-send-kindle').disabled,true);assert.equal($('#foundry-kindle-save').disabled,false);
  // No discovery or queue mutation is hidden inside a read/refresh.
  await ui.refreshFoundryDelivery();assert.equal(calls.length,2);assert.ok(calls.every(c=>c.options.method==='GET'));
  $('#foundry-kindle-recipients').value='one@example.test, two@example.test\nthree@example.test';
  $('#foundry-kindle-sender').value=' sender@example.test ';
  $('#foundry-kindle-auto').checked=true;
  $('#foundry-kindle-form').listeners.input();
  let saved;
  installFetch((url,options)=>{saved=JSON.parse(options.body);return json({ok:true,projection:status('project-a',{...saved,settingsDigest:'settings-new'})});});
  await ui.mutateFoundryDelivery('config');
  assert.equal(calls[0].url,'/v1/projects/project-a/story-delivery/config');assert.equal(calls[0].options.method,'POST');assert.equal(calls[0].options.headers['X-Hapa-CSRF'],'synthetic-csrf');
  assert.deepEqual(saved.recipients,['one@example.test','two@example.test','three@example.test']);assert.equal(saved.senderEmail,'sender@example.test');assert.equal(saved.automaticCompletedDrafts,true);assert.equal(saved.expectedSettingsDigest,null);
  assert.equal(ui.deliveryEntry().draft,null);assert.equal($('#foundry-send-kindle').disabled,false);
  ui.foundry.data.counts.writtenChapters=1;ui.renderFoundryDelivery();assert.equal($('#foundry-send-kindle').disabled,true);
  await ui.mutateFoundryDelivery('enqueue');assert.equal(calls.length,1);
  ready();ui.foundry.routing=true;ui.renderFoundryDelivery();assert.equal($('#foundry-send-kindle').disabled,true);ui.foundry.routing=false;
  // The in-flight operation is frozen to its starting project and double clicks are ignored.
  let release;
  installFetch(()=>new Promise(resolve=>{release=resolve;}));
  const queuing=ui.mutateFoundryDelivery('enqueue');assert.equal($('#foundry-send-kindle').disabled,true);
  await ui.mutateFoundryDelivery('enqueue');assert.equal(calls.length,1);
  assert.deepEqual(Object.keys(calls[0].body),['idempotencyKey']);
  ready('project-b');ui.renderFoundryDelivery();
  release(json({ok:true,queuedCount:1,projection:status()}));await queuing;
  assert.equal(calls[0].url,'/v1/projects/project-a/story-delivery/enqueue');assert.equal(ui.deliveryEntry('project-b').data,null);
  assert.equal($('#foundry-kindle-sender').value,'');assert.equal($('#foundry-send-kindle').disabled,true);
  ready();ui.renderFoundryDelivery();assert.match($('#foundry-kindle-status').textContent,/Queued 1 EPUB delivery/);
  assert.equal(noteState(),notes);
  // An uncertain network failure never retries. Mutation stays blocked until explicit GET refresh.
  installFetch(()=>{throw new Error('Connection interrupted');});
  await ui.mutateFoundryDelivery('enqueue');const uncertainKey=calls[0].body.idempotencyKey;
  assert.equal(calls.length,1);assert.equal($('#foundry-send-kindle').disabled,true);assert.match($('#foundry-kindle-status').textContent,/not confirmed/);
  await ui.mutateFoundryDelivery('enqueue');assert.equal(calls.length,1);
  installFetch(()=>json(status()));await ui.refreshFoundryDelivery();assert.equal(calls.length,1);
  installFetch(()=>json({ok:true,queuedCount:0,deduplicatedCount:1,projection:status()}));await ui.mutateFoundryDelivery('enqueue');
  assert.equal(calls[0].body.idempotencyKey,uncertainKey);assert.match($('#foundry-kindle-status').textContent,/already has a delivery record/);
  // Status refresh keeps unsaved settings, notes, selected chapter and revision.
  $('#foundry-kindle-recipients').value='unsaved@example.test';$('#foundry-kindle-form').listeners.input();
  installFetch(()=>json(status()));await ui.refreshFoundryDelivery();assert.equal($('#foundry-kindle-recipients').value,'unsaved@example.test');assert.equal(noteState(),notes);
  let prevented=false;listeners.get('beforeunload')({preventDefault(){prevented=true;}});assert.equal(prevented,true);
  ready('project-b');ui.renderFoundryDelivery();assert.equal($('#foundry-kindle-recipients').value,'');
  ready();ui.renderFoundryDelivery();assert.equal($('#foundry-kindle-recipients').value,'unsaved@example.test');
  // A definitive settings conflict gets a new key and the refreshed expected digest.
  installFetch(()=>json({code:'delivery_stale_settings',error:'Settings changed elsewhere'},409));await ui.mutateFoundryDelivery('config');const rejectedKey=calls[0].body.idempotencyKey;
  installFetch(()=>json(status('project-a',settings('newer-digest'))));await ui.refreshFoundryDelivery();
  installFetch(()=>json({ok:true,projection:status('project-a',settings('saved-digest'))}));await ui.mutateFoundryDelivery('config');
  assert.notEqual(calls[0].body.idempotencyKey,rejectedKey);assert.equal(calls[0].body.expectedSettingsDigest,'newer-digest');
  // Late read responses from a previous project cannot populate the new project form.
  installFetch(()=>new Promise(resolve=>{release=resolve;}));const reading=ui.refreshFoundryDelivery();
  ready('project-b');ui.renderFoundryDelivery();release(json(status()));await reading;assert.equal($('#foundry-kindle-sender').value,'');
  ready();
  const states=['queued','sending','sent','failed','unknown','cancelled'];
  const deliveries=states.map((state,index)=>({recipient:'reader@example.test',filename:'<unsafe>.epub',chapterCount:2,status:state,queuedAt:'2026-01-02T03:04:05Z',error:index===3?'<script>bad</script>':undefined}));
  installFetch(()=>json(status('project-a',settings(),deliveries)));await ui.refreshFoundryDelivery();
  const html=$('#foundry-kindle-deliveries').innerHTML;
  for(const text of ['Queued — awaiting writing workflow email connection','Sending through Gmail','Sent by Gmail','Not sent','Send outcome unknown','Cancelled'])assert.ok(html.includes(text));
  assert.ok(html.includes('&lt;unsafe&gt;.epub'));assert.ok(!html.includes('<script>'));assert.ok(html.includes('Check Gmail'));
  // Only a typed auth/CSRF preflight rejection may renew and repeat once.
  let requests=0,sessions=0;
  installFetch(url=>{if(url==='/session/first-party'){sessions++;return new Response('');}requests++;return requests===1?json({code:'csrf_validation_failed'},403):json({ok:true,queuedCount:1,projection:status()});});
  await ui.mutateFoundryDelivery('enqueue');assert.equal(requests,2);assert.equal(sessions,1);
  assert.deepEqual(calls[0].body,calls[2].body);
  installFetch(()=>json({error:'Server failure'},500));await ui.mutateFoundryDelivery('enqueue');assert.equal(calls.length,1);
  assert.equal(noteState(),notes);
  console.log(JSON.stringify({ok:true,checks:['template-parity','GET-never-enqueues','settings-payload-and-csrf','complete-book-gate','single-inflight-request','frozen-project','ambiguous-failure-block','stable-explicit-retry-key','settings-conflict-refresh','unsaved-settings-and-notes-preserved','late-read-isolation','safe-status-rendering','mail-not-device-truth','bounded-auth-renewal']}));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
