import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-055-promise-thread-ui';
const nextId='wis-056-pov-knowledge-matrix';
const reportUrl=new URL('WIS-055-PROMISE-THREAD-UI.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'Promise thread workspace evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis055-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Implemented the read-only Promise and M.I.C.E. thread workspace over the append-only narrative-thread ledger. The table-first ledger keeps open/progress/payoff assessments distinct, labels unresolved versus missing evidence, supports hybrid types, exposes exact nesting and child-before-parent closure, and links every state to source/provenance/residual/successor records. The alternate braid uses only exact parent, scene and evidence identities. Dormant, false-promise and scale-mismatch tickets link exact thread/scene/record/evidence digests and explicitly remain deterministic metadata conclusions, not literary verdicts. Exact source open revalidates version/chunk/offset/quote/hierarchy; replay preserves the visible digest/count and performs zero writes. 48 narrative/API/UI/temporal/causality regression tests passed in 6.453s. Live loopback proof showed 5 threads, 8 immutable records, 3 unresolved, 2 payoffs, 2 nested threads, a provider hypothesis, an exact scene braid and 5 tickets; source navigation and replay passed. At 390x844 the document and Promise main had no horizontal overflow; browser warnings/errors were zero. Synthetic fixture and operational-proxy evidence only; no genuine human literary/usability, canon, real-model-quality or Avatar claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Promise and M.I.C.E. thread workspace complete',summary:'The evidence-bound narrative-thread ledger now has explicit unresolved/payoff status, hybrid and nested navigation, exact-only braid overlap, deterministic alert tickets, source revalidation and zero-write recovery. Development queue rank 20, the POV and character-knowledge matrix, is active next.',reportSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Promise thread UI card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('POV knowledge matrix card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis055-receipt.json':'advance-wis055-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
