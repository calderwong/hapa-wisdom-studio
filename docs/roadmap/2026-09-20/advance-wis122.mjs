import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('WIS-122-WORKSPACE-RECOVERY.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'wis-122 workspace recovery receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis122-v1';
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
  event('evidence','task_comment','wis-122-backup-restore',{body:`Implemented closed whole-workspace ZIP64 backup, verification, fresh restore, and bounded projection rebuild. A 4-test focused suite preserves nonzero accepted heads, rejected decisions, source pointers and content artifacts; corrupt artifacts fail before destination writes. The 49-test recovery regression suite passes. A read-only online backup of the running :8812 52,506,624-byte database produced a verified 14,120,631-byte archive, restored to an isolated fresh destination with exact custody equivalence, integrity ok, zero foreign-key errors, and unchanged source ledger. Live source contained no rejected decisions or content artifacts, so those nonzero preservation claims remain fixture evidence. No live mutation, production restore, literary-quality claim, or canon change. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','wis-122-backup-restore',{to:'done'}),
  event('review-start','task_moved','wis-143-rewrite-review-merge-ui',{to:'in_progress'}),
  event('checkpoint','checkpoint','wis-122-backup-restore',{title:'Complete workspace recovery verified',summary:'wis-122 is Done with sealed complete-workspace custody, fail-closed corruption reporting, fresh restore, bounded projection rebuild, nonzero fixture preservation, and a read-only running-workspace drill. wis-143 rewrite review is now active as the next P0 usable-core card. The running :8812 source remained unchanged.',reportSha256,nextActive:['wis-143-rewrite-review-merge-ui'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='wis-122-backup-restore')?.column!=='done')throw new Error('wis-122 not Done in projection');
if(preview.tasks.find(task=>task.id==='wis-143-rewrite-review-merge-ui')?.column!=='in_progress')throw new Error('wis-143 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-wis122-receipt.json':'advance-wis122-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
