import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-051-relationship-network';
const nextId='wis-059-diagnostic-heatmaps';
const reportUrl=new URL('WIS-051-RELATIONSHIP-NETWORK.md',import.meta.url);
const receiptUrl=new URL('wis051-relationship-network-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[{label:'Relationship network verification',href:reportPath},{label:'Machine-readable verification receipt',href:receiptPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis051-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Passed the scoped relationship-network card at implementation revision 823bed866028b3d94e68d4a441834a7906280a8e with evidence committed at 9d8accd. The authenticated read-only Character network preserves exact Story Edge IDs, endpoint Character revision IDs, current versus superseded status, creation time, supersession lineage, actors, evidence and extracted time references. Perspective-specific knowledge-model beliefs remain a separate exact overlay and are never inferred onto an edge. The table-first native-control UI provides labeled search, facet/history/perspective filters, disclosures, endpoint buttons, loading/error/retry/empty states and responsive internal table scrolling. A focused suite passed 35 tests in 4.824s; JSON, Node syntax and diff checks passed. Live disposable-fixture verification showed one current and one historical edge, Mara Vale's exact belief overlay, endpoint navigation to Jon Gray, authenticated 200 and unauthenticated 401 behavior, and a viewport-bounded 390x844 dialog with table overflow contained internally. No Story Edge, knowledge, accepted-head, canon, production or external data was mutated; no literary/canon quality claim is made. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Version-aware Character relationship network passed',summary:'Exact current/historical relationship lineage, separate perspective beliefs, accessible table-first navigation and responsive behavior passed on current source. Development queue rank 29, diagnostic heatmaps, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);const events=await readEvents(projectId);const originalBytes=await readFile(projectEventsPath(projectId));const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Relationship network card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('Diagnostic heatmaps card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis051-receipt.json':'advance-wis051-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
