import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('UX-005-USABILITY-VERIFICATION.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'UX-005 usability verification',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-ux005-v1';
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
  event('evidence','task_comment','UX-005',{body:`Executed all ten UI_SPEC walkthroughs across current integrated browser fixtures and API/CLI tests. Fixed explicit blind abstention, 44px narrow controls/disclosures, compact Activity accessible naming, storage-failure/draft-retention language, and a global truth key for proposal, accepted, verified capability, and unmeasured quality. Live checks covered first-screen orientation, 1440x900 deep keyboard Card selection, 390x844 selection-sheet Escape/focus restore, 200%-zoom-equivalent layout, exact NAR-007 scope/guardrail, sealed blind choices, and an intentional storage outage that retained the exact source draft. Current recovery, stop/checkpoint, trusted partial/head authority, blind sealing and project/auth parity passed 116 tests in 20.923s. No document overflow; smallest visible mobile control was 44px; browser console was clean. Evidence is automated/operator-proxy, not genuine user usability or literary judgment. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','UX-005',{to:'done'}),
  event('next-start','task_moved','wis-099-agent-telemetry',{to:'in_progress'}),
  event('checkpoint','checkpoint','UX-005',{title:'Usable-core verification complete',summary:'UX-005 is Done. All ten core walkthroughs now have integrated engineering evidence, four concrete accessibility/truth/recovery defects were fixed, responsive and keyboard gates pass, and current UI/API/CLI authority regressions remain green. Genuine external-user comprehension and literary quality remain explicitly unmeasured. Development queue rank 13, wis-099 agent telemetry, is now active.',reportSha256,nextActive:['wis-099-agent-telemetry'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='UX-005')?.column!=='done')throw new Error('UX-005 not Done in projection');
if(preview.tasks.find(task=>task.id==='wis-099-agent-telemetry')?.column!=='in_progress')throw new Error('wis-099-agent-telemetry not In Progress in projection');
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
await writeFile(new URL(apply?'advance-ux005-receipt.json':'advance-ux005-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
