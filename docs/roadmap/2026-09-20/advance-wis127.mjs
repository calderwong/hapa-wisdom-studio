import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-127-real-novel-pilot';
const nextId='wis-138-live-avatar-council';
const reportUrl=new URL('WIS-127-REAL-NOVEL-PILOT.md',import.meta.url);
const receiptUrl=new URL('wis127-real-novel-pilot-report.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[
  {label:'Real-novel pilot evidence',href:reportPath},
  {label:'Body-free ten-cycle receipt',href:receiptPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis127-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Executed NAR-007 revision cardrev-410bb41f4fde409b for ten comparable, ordered, non-overlapping spans of an operator-owned private real novel under Calder authorization calder-thread-2026-09-20-operational-proxy-v1. The body-free receipt binds the run to implementation revision 8d12d6d5ee43061ee3a3923e94cbb342c3cedcfe: 10/10 cycles completed, 10 Card-run records, 10 Card Experience events, 10 proposal-only transactions, 10 proposals, 6 opportunity tickets and 20 lineage events; accepted head, manuscript versions, head decisions and Story Objects had zero delta. Provider and Avatar invocation counts were zero. Total elapsed was 0.794344s, mean 77.295ms, maximum 88.638ms; four cycles had no evidence span. A verified private bundle fresh-restored with equivalent custody, integrity_check=ok and zero foreign-key findings. The real drill exposed a cross-project shared-Card traversal flaw; bf81114 restricts projectless descendants to project-owned lineage and adds an adversarial regression. 66 focused/integration tests passed in 18.015s. Operational proxy review accepted mechanics and friction only. Genuine human author literary review, literary benefit, reader-effect quality and canon judgment remain explicitly absent/unmeasured and were not fabricated. Evidence report SHA-256 ${reportSha256}; pilot receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Private real-novel pilot completed',summary:'Ten body-free NAR-007 cycles completed on an isolated immutable-source clone with proposal-only lineage, unchanged accepted state, fresh-restore proof and explicit operational-versus-literary evidence boundaries. Development queue rank 24, the live Avatar council, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('real-novel pilot card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('live Avatar council card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis127-receipt.json':'advance-wis127-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
