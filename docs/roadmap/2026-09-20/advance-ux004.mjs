import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('UX-004-GUIDED-CHANGE.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'UX-004 guided change receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-ux004-v1';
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
  event('evidence','task_comment','UX-004',{body:`Implemented the complete exact-passage guided loop: Unicode source offsets/version/digests; NAR-007 plus up to two companion Cards; honest runtime/privacy/budget/authority preflight; persisted existing Card-run and proposal-decision routes; plan accept/defer/reject; and direct handoff to the existing exact-diff, partial-selection, rollback, Sentinel, Tool Authority and accepted-head workbench. No route or truth store was added. A disposable browser fixture created run run-3ab1ea7b26fe42c6, transaction revision-df2a387ffc594c3c and proposal proposal-d0be64834922471c, accepted only the plan, preserved source, and completed the Review handoff with no browser warnings/errors. At 390x844 the full-screen dialog had no horizontal overflow and every visible control measured at least 44px. 101 targeted regressions pass, including current provider/oMLX contracts. oMLX qualification is inherited pinned evidence, not a fresh live literary-quality test; optional Hermes/Avatar/media owners do not gate the flow. Fixture/proxy evidence only; no genuine human literary judgment, accepted-head movement, canon mutation or quality claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','UX-004',{to:'done'}),
  event('next-start','task_moved','UX-005',{to:'in_progress'}),
  event('checkpoint','checkpoint','UX-004',{title:'Exact passage now reaches trusted review',summary:'UX-004 is Done. One exact stable-unit passage can be sealed, preflighted with NAR-007 and up to three Cards, run through the existing authoritative Card contract, decided without changing prose, and handed to the trusted exact-diff/partial/accepted-head Review path. The narrow dialog is responsive and keyboard-focus recoverable. UX-005 is active for all ten UI_SPEC walkthroughs and the complete usability/accessibility verification matrix. Human literary quality remains unmeasured.',reportSha256,nextActive:['UX-005'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='UX-004')?.column!=='done')throw new Error('UX-004 not Done in projection');
if(preview.tasks.find(task=>task.id==='UX-005')?.column!=='in_progress')throw new Error('UX-005 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-ux004-receipt.json':'advance-ux004-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
