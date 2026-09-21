import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-059-diagnostic-heatmaps';
const nextId='WFL-001';
const reportUrl=new URL('WIS-059-DIAGNOSTIC-HEATMAPS.md',import.meta.url);
const receiptUrl=new URL('wis059-diagnostic-heatmaps-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[{label:'Diagnostic heatmap verification',href:reportPath},{label:'Machine-readable verification receipt',href:receiptPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis059-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Passed the scoped diagnostic-heatmaps card at implementation revision b566b45ab878a9ec78d2fdd544237fec33f885cf with evidence committed at 201bcbc. The authenticated read-only projection renders exact hierarchy units across pacing, attention, emotion, cognitive-load, voice, and continuity without synthesizing a literary score. Every cell exposes its truth-preserving evidence state, value or null, confidence and basis, caveat, baseline authority, evidence references, and exact source-span receipt. Deterministic source proxies remain labeled proxies; reader author-intent, provider prediction, and attributed human observation remain distinct; voice requires human-confirmed attribution; continuity zero requires exact sealed-model coverage. Unknowns are null and visibly Not measured, never zero. Genre families select Studio-authored navigation ranges explicitly labeled not research standards or quality targets. A focused suite passed 42 tests in 5.479s and an upstream-store suite passed 36 tests in 4.103s; JSON, Python, Node and diff checks passed. Live disposable-fixture verification at port 8831 showed the six-metric table, a pacing cell with exact confidence/baseline/caveat/span, exact Scene 1 navigation, and a viewport-bounded 390x844 dialog with horizontal overflow contained inside the table region. No manuscript, accepted-head, analysis, memory, canon, production or external state was mutated; no literary/canon or hidden-reader-state claim is made. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Evidence-aware diagnostic heatmaps passed',summary:'Six truth-preserving diagnostic families, per-cell uncertainty and caveats, genre-context navigation ranges, exact source receipts, accessible table fallback and responsive behavior passed on current source. Development queue rank 30, WFL contract reuse and integration-gap audit, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);const events=await readEvents(projectId);const originalBytes=await readFile(projectEventsPath(projectId));const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Diagnostic heatmaps card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('WFL-001 not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis059-receipt.json':'advance-wis059-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
