import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('WIS-099-AGENT-TELEMETRY.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'WIS-099 agent telemetry evidence',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis099-v1';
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
  event('evidence','task_comment','wis-099-agent-telemetry',{body:`Implemented one read-only project-scoped body-free telemetry projection shared by API, CLI and Activity UI. It reuses sealed Card-run provenance, current Experience events and provider readiness; reports provider/model identity, elapsed availability, a published 5000 ms slow threshold, project cost-to-gain, calibration, regression, and explicit ready/slow/degraded/offline/unavailable states. Token counts remain unavailable because no trusted receipt exists; none are inferred. Prompt bodies, source prose, provider responses, credentials and absolute custody paths are omitted. Hapa Wisdom Studio owns its records/projection; Hapa Telemetry Node is an optional subscriber, not a runtime dependency. 73 focused telemetry/job/Experience/provider/security/authority tests passed in 18.971s; JS, JSON, Python compilation and diff checks passed. Live isolated Activity verification rendered all six metrics and the quality boundary; at 390x844 the grid was one column with zero dialog overflow. Evidence is engineering/operator-proxy, not genuine human literary judgment. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','wis-099-agent-telemetry',{to:'done'}),
  event('next-start','task_moved','hapa-app-hapa-wisdom-studio-stack-parity-check',{to:'in_progress'}),
  event('checkpoint','checkpoint','wis-099-agent-telemetry',{title:'Project agent telemetry complete',summary:'WIS-099 is Done. API, CLI and Activity now share a project-scoped, body-free, read-only telemetry projection with explicit unknowns and runtime failure states. Prompt/source secrets remain absent, cost-to-gain is project bounded, and Hapa Telemetry Node is optional rather than a runtime dependency. Development queue rank 14, the applicable-stack parity audit, is now active.',reportSha256,nextActive:['hapa-app-hapa-wisdom-studio-stack-parity-check'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='wis-099-agent-telemetry')?.column!=='done')throw new Error('wis-099-agent-telemetry not Done in projection');
if(preview.tasks.find(task=>task.id==='hapa-app-hapa-wisdom-studio-stack-parity-check')?.column!=='in_progress')throw new Error('stack parity check not In Progress in projection');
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
await writeFile(new URL(apply?'advance-wis099-receipt.json':'advance-wis099-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
