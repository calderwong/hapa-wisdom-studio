import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('WIS-071-OPPORTUNITY-WORKFLOW.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'wis-071 opportunity workflow receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis071-v1';
const event=(key,type,task,payload)=>({
  id:`${prefix}-${key}`,
  project_id:projectId,
  ts:stamp,
  actor:'Overwatch',
  type,
  task_id:task,
  parent_event_id:null,
  visibility:'project',
  links,
  protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},
  payload,
});
const candidates=[
  event('evidence','task_comment','wis-071-opportunity-workflow',{body:`Implemented the complete append-only Observed→Eligible→Queued→Active→Trial→Validated workflow plus persistent blocked/deferred/rejected states. Exact analysis-derived unit keys enforce one Active/Trial owner; dependency readiness, queue state, author priority and age deterministically select next work. Stale tails, forged API actors, blocked dependencies, invalid jumps, lower-ranked starts and unit WIP collisions fail closed. Store, API, CLI, responsive UI inspector and read-only recovery share one projection. A disposable browser fixture completed all five transitions through visible controls, retained all five events, returned zero WIP owners and verified healthy recovery with no page overflow. The 68-test regression set passes. Fixture/proxy evidence only; no production mutation, genuine human literary judgment, accepted-head movement, canon claim or quality claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','wis-071-opportunity-workflow',{to:'done'}),
  event('next-start','task_moved','UX-004',{to:'in_progress'}),
  event('checkpoint','checkpoint','wis-071-opportunity-workflow',{title:'Append-only opportunity workflow verified',summary:'wis-071 is Done with exact nine-state workflow custody, deterministic next-action ranking, one-unit WIP enforcement, persistent negative histories, API/CLI parity, a responsive evidence inspector and replay recovery. UX-004 is now active to connect one selected passage through the complete reviewed, recoverable change journey. Quality remains unmeasured and no genuine human literary review is claimed.',reportSha256,nextActive:['UX-004'],nextReady:[]}),
];

const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){
  const prior=byId.get(candidate.id);
  if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);
}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id==='wis-071-opportunity-workflow')?.column!=='done')throw new Error('wis-071 not Done in projection');
if(preview.tasks.find(task=>task.id==='UX-004')?.column!=='in_progress')throw new Error('UX-004 not In Progress in projection');
if(apply){
  if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');
  for(const candidate of pending)await appendEvent(projectId,candidate);
}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={
  ok:true,
  apply,
  reportSha256,
  eventsAppended:apply?pending.length:0,
  pendingEvents:apply?0:pending.length,
  totalTasks:final.tasks.length,
  columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),
  active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),
  ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),
  dependencyHealth:final.roadmap.dependencyHealth,
};
await writeFile(new URL(apply?'advance-wis071-receipt.json':'advance-wis071-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
