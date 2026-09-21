import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('UX-003-ACTIVITY-RECOVERY.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'UX-003 Activity and recovery receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-ux003-v1';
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
  protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-21'},
  payload,
});
const candidates=[
  event('start','task_moved','UX-003',{to:'in_progress'}),
  event('evidence','task_comment','UX-003',{body:`Implemented a global native Activity/recovery surface over existing readiness/provider/Avatar/AI-job contracts. Browser-verified capability stages, unmeasured quality, exact run ID/scope/counts/elapsed/heartbeat, failed retry scope, responsive 390x844 layout, fresh-page persistence without duplication, and storage-outage draft retention against an isolated SQLite backup. Focused 18-test UI/API/orchestrator suite passes. No live :8812 restart, provider verification, Avatar activation, prose acceptance, canon or Card Experience mutation. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','UX-003',{to:'done'}),
  event('ux001-start','task_moved','UX-001',{to:'in_progress'}),
  event('checkpoint','checkpoint','UX-003',{title:'Shared Activity and recovery UI verified',summary:'UX-003 is Done with current-code browser evidence on an isolated copy: truthful capability stages, persistent run/recovery detail, explicit stop/restart/stale/partial/offline states, responsive layout, no duplicate job on fresh page, and unsaved draft retention through storage outage. UX-001 is now the active usable-core implementation card; wis-122 remains Ready in parallel. Live :8812 remains unchanged.',reportSha256,nextActive:['UX-001'],nextReady:['wis-122-backup-restore']}),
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
if(preview.tasks.find(task=>task.id==='UX-003')?.column!=='done')throw new Error('UX-003 not Done in projection');
if(preview.tasks.find(task=>task.id==='UX-001')?.column!=='in_progress')throw new Error('UX-001 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-ux003-receipt.json':'advance-ux003-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
