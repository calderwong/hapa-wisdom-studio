import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('UX-001-WORKSPACE-SHELL.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'UX-001 workspace shell receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-ux001-v1';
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
  event('evidence','task_comment','UX-001',{body:`Implemented five labeled workspaces over all twelve preserved view IDs/hooks, persistent project/document/scene/branch/version/save context, contextual resume, deep-link and per-project view persistence, and one Save locally / Discard / Stay guard for project, creation, and revision-branch transitions. Browser-verified exact draft preservation/restore on an isolated SQLite copy, 390x844 and 640x700 responsive layouts without root overflow, and an empty console error log. Focused 16-test UI suite passes; sandboxed full discovery was interrupted and is not claimed as passing. No live :8812 restart or data mutation. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','UX-001',{to:'done'}),
  event('ux002-start','task_moved','UX-002',{to:'in_progress'}),
  event('checkpoint','checkpoint','UX-001',{title:'Five-workspace shell and persistent context verified',summary:'UX-001 is Done with current-code browser evidence on an isolated database copy: five labeled workspaces, all twelve existing view routes/hooks, persistent source/version/save context, first-screen work utility, deep links, narrow/200%-equivalent access, and guarded unsaved transitions. UX-002 is now active; wis-122 remains Ready in parallel. Live :8812 remains unchanged.',reportSha256,nextActive:['UX-002'],nextReady:['wis-122-backup-restore']}),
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
if(preview.tasks.find(task=>task.id==='UX-001')?.column!=='done')throw new Error('UX-001 not Done in projection');
if(preview.tasks.find(task=>task.id==='UX-002')?.column!=='in_progress')throw new Error('UX-002 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-ux001-receipt.json':'advance-ux001-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
