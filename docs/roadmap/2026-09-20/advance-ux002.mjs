import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('UX-002-SELECTION-INSPECTOR.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'UX-002 selection inspector receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-ux002-v1';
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
  event('evidence','task_comment','UX-002',{body:`Implemented the reusable visible-selection/evidence-inspector pattern with Cards as the first full migration, Story record detail/sheet reuse, and Patch Preview request-generation guarding. Browser-verified a 20,883px deepest-list Card selection with simultaneous resident detail, 160 shown/matching/total count, 390x844 native sheet, title focus, exact Escape focus restore, no root overflow, and empty console errors against actual local API data on an isolated SQLite copy. Focused 19-test UI suite passes. Story fixture had zero records, so Story migration is source/contract evidence and is not mislabeled as a record walkthrough. No live :8812 mutation. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','UX-002',{to:'done'}),
  event('backup-start','task_moved','wis-122-backup-restore',{to:'in_progress'}),
  event('checkpoint','checkpoint','UX-002',{title:'Visible selection and evidence inspector verified',summary:'UX-002 is Done with actual-API Cards browser evidence on an isolated database copy, shared Story implementation, and guarded Review selection. The first full Cards migration preserves exact selection at deepest list scroll, opens accessible narrow sheets, restores precise focus, rejects stale responses, and presents practical meaning before provenance. wis-122 backup/restore is now active as the next dependency-critical card. Live :8812 remains unchanged.',reportSha256,nextActive:['wis-122-backup-restore'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='UX-002')?.column!=='done')throw new Error('UX-002 not Done in projection');
if(preview.tasks.find(task=>task.id==='wis-122-backup-restore')?.column!=='in_progress')throw new Error('wis-122 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-ux002-receipt.json':'advance-ux002-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
