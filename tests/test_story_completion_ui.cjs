// Synthetic completion UI proof. No server, child processes, real DB or mail.
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),vm=require('node:vm');
const root=path.resolve(__dirname,'..'),source=fs.readFileSync(path.join(root,'web/story-foundry.js'),'utf8');
const panel=fs.readFileSync(path.join(root,'web/story-foundry-panel.html'),'utf8').trim();
assert.ok(fs.readFileSync(path.join(root,'web/index.html'),'utf8').includes(panel));
assert.match(panel,/id="foundry-complete-draft"[^>]*disabled/);
assert.match(panel,/active writing workflow/);
assert.doesNotMatch(panel,/periodic|scheduler|heartbeat|next checks|Codex checks/i);
const nodes=new Map();
for(const id of ['complete-draft','completion-status','completion-refresh','send-kindle','kindle-refresh','kindle-save','kindle-recipients','kindle-sender','kindle-auto','kindle-status','kindle-deliveries','kindle-empty','kindle-saved','kindle-form']){
  nodes.set('#foundry-'+id,{textContent:'',innerHTML:'',value:'',checked:false,disabled:false,hidden:false,attrs:{},listeners:{},setAttribute(k,v){this.attrs[k]=v;},addEventListener(k,v){this.listeners[k]=v;},classList:{toggle(){}}});
}
function $(id){assert.ok(nodes.has(id),'Unexpected DOM access: '+id);return nodes.get(id);}
let serial=0,calls=[];
const context=vm.createContext({$,Response,console,crypto:{randomUUID:()=>`completion-key-${++serial}`},browserCsrfToken:()=> 'csrf-fixture',esc:v=>String(v),window:{addEventListener(){}}});
vm.runInContext(source+'\nglobalThis.ui={foundry,foundryDelivery,deliveryEntry,renderFoundryDelivery,observeFoundryCompletion,refreshFoundryCompletion,completeFoundryDraft,bindFoundryDelivery,mutateFoundryDelivery};',context);
const ui=context.ui;
const json=(v,status=200)=>new Response(JSON.stringify(v),{status,headers:{'Content-Type':'application/json'}});
const requestData=(suffix='a')=>({label:'Completed draft',expectedTailDigest:'tail-'+suffix,snapshotDigest:suffix.repeat(64),chapterDigests:{'ch-1':'chapter-one-'+suffix,'ch-2':'chapter-two-'+suffix}});
const template=(project='project-a',suffix='a')=>({schemaVersion:'hapa.story-foundry-completion-template.v1',projectId:project,data:requestData(suffix),chapterCount:2,wordCount:400});
const completion=(suffix='a',current=true)=>({...requestData(suffix),eventId:'completion-'+suffix,recordedAt:'2026-01-02T03:04:05Z',actorId:'human:authenticated-operator',current});
const deliveryStatus=(project='project-a',automatic=true)=>({projectId:project,settings:{recipients:['fixture@kindle.com'],senderEmail:'sender@example.test',automaticCompletedDrafts:automatic,settingsDigest:'settings'},deliveries:[{status:'sent',recipient:'fixture@kindle.com',filename:'older.epub',chapterCount:2,completedAt:'2026-01-01T03:04:05Z'}]});
function ready(project='project-a',saved=null,automatic=true){
  ui.foundry.project=project;ui.foundry.routing=false;ui.foundry.data={projectId:project,counts:{chapters:2,writtenChapters:2},completion:saved};
  ui.foundry.drafts={'note-ch-1':'Still thinking about this scene'};ui.foundry.selected='ch-1';ui.foundry.revision='historical-head';
  ui.deliveryEntry(project).data=deliveryStatus(project,automatic);ui.observeFoundryCompletion(ui.foundry.data);ui.renderFoundryDelivery();
}
function reset(){ui.foundryDelivery.projects.clear();ui.foundryDelivery.visibleProject=null;ready();}
function fetchWith(fn){calls=[];context.fetch=async(url,options)=>{const item={url,options,body:options.body?JSON.parse(options.body):null};calls.push(item);return fn(item,calls.length);};}
const notes=()=>JSON.stringify([ui.foundry.drafts,ui.foundry.selected,ui.foundry.revision]);
async function main(){
  ui.bindFoundryDelivery();reset();const originalNotes=notes();
  assert.ok($('#foundry-complete-draft').listeners.click);assert.equal($('#foundry-complete-draft').disabled,false);
  ready('project-a',completion());assert.equal($('#foundry-complete-draft').disabled,true);assert.match($('#foundry-completion-status').textContent,/Current saved draft marked complete.*version aaaaaaaa/);
  ready('project-a',completion('a',false));assert.equal($('#foundry-complete-draft').disabled,false);assert.match($('#foundry-completion-status').textContent,/changed since/);
  ui.foundry.data.counts.writtenChapters=1;ui.renderFoundryDelivery();assert.equal($('#foundry-complete-draft').disabled,true);
  reset();let resolveTemplate;
  fetchWith(item=>item.url.endsWith('/completion-template')?new Promise(resolve=>{resolveTemplate=resolve;}):item.url.endsWith('/complete')?json({ok:true,completion:completion(),delivery:{queuedCount:1,transportDispatched:false}}):json(deliveryStatus()));
  const pending=ui.completeFoundryDraft();assert.equal($('#foundry-complete-draft').disabled,true);assert.equal($('#foundry-send-kindle').disabled,true);assert.match($('#foundry-completion-status').textContent,/Checking the saved book/);
  await ui.completeFoundryDraft();assert.equal(calls.length,1);
  ready('project-b');resolveTemplate(json(template()));await pending;
  assert.equal(calls[0].url,'/v1/projects/project-a/story-foundry/completion-template');assert.equal(calls[1].url,'/v1/projects/project-a/story-foundry/complete');
  assert.deepEqual(calls[1].body.data,requestData());assert.equal(calls[1].options.headers['X-Hapa-CSRF'],'csrf-fixture');assert.equal(calls[1].options.credentials,'same-origin');
  assert.equal(ui.deliveryEntry('project-b').completion,null);assert.doesNotMatch($('#foundry-completion-status').textContent,/version aaaaaaaa/);
  ui.foundry.project='project-a';ui.foundry.data={projectId:'project-a',counts:{chapters:2,writtenChapters:2}};ui.renderFoundryDelivery();
  assert.match($('#foundry-completion-status').textContent,/1 EPUB delivery is queued.*one-time send/);assert.doesNotMatch($('#foundry-completion-status').textContent,/Sent by Gmail/);
  assert.match($('#foundry-kindle-deliveries').innerHTML,/Sent by Gmail.*older.epub/);assert.equal($('#foundry-complete-draft').disabled,true);assert.equal(notes(),originalNotes);
  // Read-only status independently updates completion, preserving all note fields.
  fetchWith(()=>json({projectId:'project-a',completion:completion('b',false)}));await ui.refreshFoundryCompletion();assert.equal(calls[0].options.method,'GET');assert.equal($('#foundry-complete-draft').disabled,false);assert.equal(notes(),originalNotes);
  // Disabled automatic delivery still records completion, with no invented send.
  reset();ready('project-a',null,false);
  fetchWith(item=>json(item.url.endsWith('/completion-template')?template():item.url.endsWith('/complete')?{ok:true,completion:completion(),delivery:{queuedCount:0}}:deliveryStatus('project-a',false)));
  await ui.completeFoundryDraft();assert.match($('#foundry-completion-status').textContent,/No new Kindle delivery was queued/);
  assert.equal(calls.filter(c=>c.options.method==='POST').length,1);assert.ok(calls.every(c=>!c.url.endsWith('/enqueue')));
  // A rejected preparation GET never produces a POST or blocks an explicit retry.
  reset();fetchWith(()=>json({code:'foundry_completion_incomplete',error:'Prerequisites changed'},409));await ui.completeFoundryDraft();assert.equal(calls.length,1);assert.equal($('#foundry-complete-draft').disabled,false);assert.match($('#foundry-completion-status').textContent,/Could not prepare/);
  reset();fetchWith(()=>json(template('wrong-project')));await ui.completeFoundryDraft();assert.equal(calls.length,1);assert.equal(ui.deliveryEntry().completion,null);
  // Ambiguous POST: no retry, and explicit refresh reconciles an already saved completion.
  reset();fetchWith(item=>{if(item.url.endsWith('/completion-template'))return json(template());throw new Error('Connection interrupted');});
  await ui.completeFoundryDraft();assert.equal(calls.length,2);assert.equal($('#foundry-complete-draft').disabled,true);assert.equal($('#foundry-send-kindle').disabled,true);assert.match($('#foundry-completion-status').textContent,/not confirmed.*Refresh completion status/);
  await ui.completeFoundryDraft();await ui.mutateFoundryDelivery('enqueue');assert.equal(calls.length,2);
  fetchWith(()=>json({projectId:'project-a',completion:completion()}));await ui.refreshFoundryCompletion();assert.equal(calls.length,1);assert.equal(calls[0].options.method,'GET');assert.equal($('#foundry-complete-draft').disabled,true);assert.equal(ui.deliveryEntry().requests.complete,undefined);
  // If the server did not save, a deliberate retry preserves the exact original key.
  reset();fetchWith(item=>{if(item.url.endsWith('/completion-template'))return json(template());throw new Error('Disconnected');});await ui.completeFoundryDraft();const uncertainKey=calls[1].body.idempotencyKey;
  fetchWith(()=>json({projectId:'project-a',completion:null}));await ui.refreshFoundryCompletion();
  fetchWith(item=>json(item.url.endsWith('/completion-template')?template():item.url.endsWith('/complete')?{ok:true,completion:completion(),delivery:{queuedCount:0}}:deliveryStatus()));await ui.completeFoundryDraft();assert.equal(calls[1].body.idempotencyKey,uncertainKey);
  // A definitive source conflict discards that key; a fresh snapshot gets a fresh request.
  reset();fetchWith(item=>item.url.endsWith('/completion-template')?json(template()):json({code:'foundry_completion_snapshot_changed',error:'Book changed'},409));await ui.completeFoundryDraft();const conflictKey=calls[1].body.idempotencyKey;
  fetchWith(()=>json({projectId:'project-a',completion:null}));await ui.refreshFoundryCompletion();
  fetchWith(item=>json(item.url.endsWith('/completion-template')?template('project-a','b'):item.url.endsWith('/complete')?{ok:true,completion:completion('b'),delivery:{queuedCount:0}}:deliveryStatus()));await ui.completeFoundryDraft();assert.notEqual(calls[1].body.idempotencyKey,conflictKey);assert.deepEqual(calls[1].body.data,requestData('b'));
  // A slow read started before/during completion cannot erase its confirmed snapshot.
  const version=ui.deliveryEntry().completionVersion;ui.observeFoundryCompletion({projectId:'project-a',completion:null},version-1);assert.equal(ui.deliveryEntry().completion.snapshotDigest,'b'.repeat(64));
  assert.equal(notes(),originalNotes);
  console.log(JSON.stringify({ok:true,checks:['template-parity-and-no-scheduler-copy','current-vs-changed-completion','complete-book-gate','frozen-project-and-single-click','exact-template-post-and-csrf','queue-not-send-truth','existing-mail-receipts-preserved','read-only-completion-refresh','auto-off-completion','GET-rejection-never-posts','cross-project-template-rejected','ambiguous-POST-no-retry','explicit-read-reconciliation','stable-explicit-retry-key','source-conflict-fresh-template','late-observation-isolation','notes-preserved']}));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
