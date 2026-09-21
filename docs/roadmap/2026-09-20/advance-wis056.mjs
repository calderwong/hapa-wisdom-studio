import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-056-pov-knowledge-matrix';
const nextId='wis-117-portable-export';
const reportUrl=new URL('WIS-056-POV-KNOWLEDGE-MATRIX.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'POV and knowledge matrix evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis056-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Implemented the authenticated read-only POV and knowledge workspace over the append-only knowledge/belief ledger. The table-first matrix keeps narrator, focalizer, character and reader distinct at one exact temporal point; empty cells explicitly mean no recorded state. Exact access IDs, identity/temporal/source/provenance/digest receipts are inspectable. Narrator/focalizer and reader/focalizer gaps remain structural attention candidates, not literary defects or reader-response claims. Explicit withholds state is protected; deception requires human attestation and no automated lie/empathy claim is made. Conflict tickets are review-only and never auto-resolved. Closed project-scoped list/model/history/state/irony/ticket/replay routes, exact source revalidation and zero-write replay are implemented. 31 focused tests passed in 5.434s after the responsive fix, plus 45 broader server/security/release regressions. Live proof showed 4 claims, 9 access states, all four lanes, 5 perspective identities, 1 protected POV candidate, 1 dramatic-irony candidate, 3 conflict tickets, exact source navigation and replay. At 390x844 document/story/panel containment was 375/375, 375/375 and 341/341; only the intentional matrix scroller was wider. Browser warnings/errors were zero. Synthetic fixture and operational-proxy evidence only; no genuine human literary/usability, confirmed POV-defect, actual reader-response, empathy, lie-detection, canon, real-model-quality or Avatar claim. Implementation commit 5312b21. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'POV and knowledge matrix complete',summary:'The evidence-bound point-in-time matrix now separates narrator, focalizer, character and reader, keeps missing state explicit, protects withholding, exposes bounded structural candidates and conflict lineage, validates exact source jumps, and proves zero-write recovery. Development queue rank 21, portable project/Card/story-state/case export, is active next.',reportSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('POV knowledge matrix card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('portable export card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis056-receipt.json':'advance-wis056-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
