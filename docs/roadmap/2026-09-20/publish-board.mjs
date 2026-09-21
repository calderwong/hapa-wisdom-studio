import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {fileURLToPath} from 'node:url';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const args=process.argv.slice(2);
if(args.some(arg=>arg!=='--apply'))throw new Error('Only --apply is accepted. Default is dry-run.');
const apply=args.includes('--apply'), root=fileURLToPath(new URL('.',import.meta.url));
const plan=JSON.parse(await readFile(new URL('board-plan.json',import.meta.url),'utf8'));
const baseline=JSON.parse(await readFile(new URL('board-before.json',import.meta.url),'utf8'));
const prefix='wisdom-path-20260920-v1';
const plannedById=new Map([...plan.revisions,...plan.newCards].map(task=>[task.id,task]));
if(plannedById.size!==73)throw new Error('Expected 65 distinct revisions and eight distinct new cards');
for(const task of plannedById.values())for(const dependency of task.dependsOn){
 const parent=plannedById.get(dependency);
 if(parent&&parent.rank>=task.rank)throw new Error('Queue rank precedes prerequisite: '+task.id+' '+dependency);
}
const stamp=new Date().toISOString();
const digests={};
for(const file of ['README.md','UI_SPEC.md','CARD_MAP.md','board-plan.json','VERIFICATION.md','prototype/index.html','prototype/prototype.css','prototype/prototype.js']){
 digests[file]=createHash('sha256').update(await readFile(new URL(file,import.meta.url))).digest('hex');
}
const links=[
 {label:'Development path and scope',href:root+'README.md'},
 {label:'UI interaction contracts',href:root+'UI_SPEC.md'},
 {label:'Complete card map',href:root+'CARD_MAP.md'},
 {label:'Focused live UI audit',href:root+'../../audits/2026-09-20-wisdom-studio.md'},
 {label:'Prototype and verification',href:root+'VERIFICATION.md'},
 {label:'Inert interaction prototype',href:'http://127.0.0.1:8814/prototype/'}
];
const make=(project,key,type,task,payload)=>({id:prefix+'-'+key,project_id:project,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'user-request-reprioritize-and-define-clean-ui'},payload});
const project=plan.projectId;
const candidates=[];
for(const row of plan.newCards){
 const {id,phase,rank,rationale,column,...fields}=row;
 candidates.push(make(project,id+'-created','task_created',id,{...fields,column:column==='done'?'backlog':column,node:'hapa-wisdom-studio'}));
 if(column==='done'){
  candidates.push(make(project,id+'-evidence','task_comment',id,{body:'Completed design pass only: dated live-source audit; complete 65-card reconciliation; eight new enabling/design cards; concrete interaction spec; synthetic browser-verified prototype. Production UI is unchanged. See linked verification and plan artifacts.'}));
  candidates.push(make(project,id+'-done','task_moved',id,{to:'done'}));
 }
}
for(const row of plan.revisions){
 const {id,phase,rank,rationale,column,owner,...fields}=row;
 const before=baseline.tasks.find(task=>task.id===id);
 candidates.push(make(project,id+'-updated','task_updated',id,{...fields}));
 candidates.push(make(project,id+'-rationale','task_comment',id,{body:'Development-path rank '+rank+'. '+rationale+' Original title, acceptance, dependencies and state are preserved in board-before.json and event history. This is a scoped plan revision; partial implementation is retained.'}));
 if(owner!==before.owner)candidates.push(make(project,id+'-owner','task_assigned',id,{owner}));
 if(id==='wis-091-local-inference')candidates.push(make(project,id+'-closure-evidence','task_comment',id,{body:'Reconciled as already implemented: reports/mwp-073-final-release/2026-09-20/final-release.json records omlx-local / qwen38-flash-next configured, reachable, compatible and verified with five canaries. tests.test_providers covers local endpoint/auth, offline/error and version attestation; tests.test_provider_contract and tests.test_provider_qualification cover bounded contracts/context. Fresh 50-test provider/recovery subset passes (VERIFICATION.md). This does not claim quality superiority or mandatory use of LLaDA.'}));
 if(id==='WFL-000')candidates.push(make(project,id+'-proxy-decision','task_comment',id,{body:'Calder requested reprioritization and previously authorized operational proxy review. Scope decision recorded in README.md: local manual bounded experiments first, owned/synthetic source, protected quality dimensions, max eight writer/eight evaluator calls, one inference job, 20-minute envelope, exact capability/context preflight, no new continuous campaign or profile deployment authorization. Genuine human calibration remains separate. Planning accepted by operational proxy, not a genuine literary judgment.'}));
 if(column!==before.column)candidates.push(make(project,id+'-state','task_moved',id,{to:column}));
}
candidates.push(make(project,'roadmap-checkpoint','checkpoint',null,{title:'Task-first Wisdom Studio development path',summary:'All 65 baseline open cards reconciled. Two existing cards closed with scoped evidence; eight shared enabling/design cards added, one design card Done. 70 remain open. Original 120 Done cards unchanged. Ready queue: OPS-001, UX-003, wis-122. Existing July in-progress cards requeued, not erased. Five-workspace UI specification and inert prototype published.',digests,wip:plan.policy}));
const guild='hapa-app-hapa-design-system';
const findings=[
['01','P1','Wisdom Studio: task-first navigation and first-screen utility','UX-001','web/index.html:40; web/index.html:280; web/styles.css:211'],
['02','P1','Wisdom Studio: immediately visible selected-record detail','UX-002','web/styles.css:188; web/styles.css:211; web/app.js:3126; web/app.js:3184'],
['03','P1','Wisdom Studio: detail-fetch and operational status patterns','UX-003','web/app.js:95; web/app.js:3168'],
['04','P2','Wisdom Studio: shared tokens, control targets and readable density','UX-005','web/styles.css:2; web/styles.css:38; web/styles.css:188']
];
const guildCandidates=findings.map(([suffix,priority,title,ownerCard,evidence])=>make(guild,'guild-'+suffix,'task_created','DG-WIS-20260920-'+suffix,{title,priority,column:'backlog',owner:'Green',node:'hapa-wisdom-studio',lane:'Client audits',tags:['design-audit','wisdom-studio','roadmap-2026-09-20'],description:'Focused live/source audit finding. Implementation owner is '+ownerCard+' on '+project+'. This card tracks audit verification, not duplicate implementation. Evidence: '+evidence+'.',acceptance:['Linked Studio implementation meets UI_SPEC.md contract.','Append a new dated production re-audit with browser evidence; do not claim the prototype fixed the live app.'],dependsOn:[],evidenceRequirements:[evidence,'docs/audits/2026-09-20-wisdom-studio.md']}));
guildCandidates.push(make(guild,'guild-audit-message','message',null,{scope:'design_audit',body:'Focused Wisdom Studio audit: 5/10 C at b0c22ed. Four evidence-linked findings filed and cross-linked to Studio implementation owners. Task-first five-space spec and synthetic prototype published. Production app unchanged; re-audit after UX-005.'}));
const bundles=[];
for(const [id, proposed] of [[project,candidates],[guild,guildCandidates]]){
 const config=await readProjectConfig(id),events=await readEvents(id);
 const eventBytes=await readFile(projectEventsPath(id));
 const existing=new Map(events.map(event=>[event.id,event]));
 for(const item of proposed){
  const previous=existing.get(item.id);
  if(previous&&(previous.type!==item.type||previous.task_id!==item.task_id||JSON.stringify(previous.payload)!==JSON.stringify(item.payload)))throw new Error('Idempotency collision: '+item.id);
 }
 const pending=proposed.filter(item=>!existing.has(item.id));
 const before=deriveState(config,events);
 if(id===project&&!events.some(event=>event.id.startsWith(prefix))){
  if(events.length!==plan.baselineEventCount||before.tasks.length!==plan.baselineTasks)throw new Error('Board changed since snapshot. Reconcile before applying.');
  for(const t of baseline.tasks){
   const current=before.tasks.find(task=>task.id===t.id);
   for(const key of ['title','description','column','priority','owner','acceptance','dependsOn','tags'])if(JSON.stringify(t[key])!==JSON.stringify(current[key]))throw new Error('Concurrent change: '+t.id+' '+key);
  }
 }
 const after=deriveState(config,[...events,...pending]);
 if(!after.roadmap.dependencyHealth.ok)throw new Error(id+': '+JSON.stringify(after.roadmap.dependencyHealth));
 if(id===project){
  const currentOpen=baseline.tasks.filter(task=>task.column!=='done').map(task=>task.id).sort();
  const revised=plan.revisions.map(task=>task.id).sort();
  if(JSON.stringify(currentOpen)!==JSON.stringify(revised))throw new Error('Incomplete open-card coverage');
  for(const old of baseline.tasks.filter(task=>task.column==='done')){
   const projected=after.tasks.find(task=>task.id===old.id);
   for(const key of ['title','description','column','priority','owner','acceptance','dependsOn','tags'])if(JSON.stringify(old[key])!==JSON.stringify(projected[key]))throw new Error('Prior Done task changed: '+old.id);
  }
  for(const planned of [...plan.revisions,...plan.newCards]){
   const projected=after.tasks.find(task=>task.id===planned.id);
   for(const key of ['title','column','priority','owner','acceptance','dependsOn'])if(JSON.stringify(planned[key])!==JSON.stringify(projected[key]))throw new Error('Projection mismatch: '+planned.id+' '+key);
  }
 }
 bundles.push({id,config,events,eventBytes,pending,after});
}
if(apply){
 // Read all exact event bytes again before the first append; never overwrite history.
 for(const bundle of bundles)if(!(await readFile(projectEventsPath(bundle.id))).equals(bundle.eventBytes))throw new Error('Concurrent event append; re-run dry-run before applying.');
 for(const bundle of bundles)for(const item of bundle.pending)await appendEvent(bundle.id,item);
}
const results=[];
for(const bundle of bundles){
 const events=apply?await readEvents(bundle.id):[...bundle.events,...bundle.pending];
 const state=deriveState(bundle.config,events);
 const finalBytes=await readFile(projectEventsPath(bundle.id));
 if(apply&&!finalBytes.subarray(0,bundle.eventBytes.length).equals(bundle.eventBytes))throw new Error('Event-history prefix changed');
 if(!state.roadmap.dependencyHealth.ok)throw new Error('Post-apply dependency health failure');
 results.push({projectId:bundle.id,totalTasks:state.tasks.length,columns:state.tasks.reduce((sum,t)=>(sum[t.column]=(sum[t.column]||0)+1,sum),{}),eventsAppended:apply?bundle.pending.length:0,pendingEvents:apply?0:bundle.pending.length,existingEventPrefixPreserved:true,dependencyHealth:state.roadmap.dependencyHealth,ready:state.tasks.filter(t=>t.column==='ready').map(t=>t.id)});
}
const receipt={ok:true,apply,baselineCoverage:65,priorDonePreserved:120,promptDonePreserved:42,newCards:8,guildFindings:4,digests,results};
await writeFile(new URL(apply?'publication-receipt.json':'publication-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
