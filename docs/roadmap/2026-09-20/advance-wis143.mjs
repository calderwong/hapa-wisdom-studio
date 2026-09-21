import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const reportUrl=new URL('WIS-143-REWRITE-REVIEW.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[
  {label:'wis-143 rewrite review receipt',href:reportPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis143-v1';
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
  event('evidence','task_comment','wis-143-rewrite-review-merge-ui',{body:`Completed the trusted rewrite-review UI over the existing authoritative rewrite, partial-merge, Sentinel and accepted-head systems. The joined surface renders readable numbered prose hunks, semantic impact and unknowns, Sentinel findings, affected Story Objects, append-only revision/rollback lineage, provider/Card/Mode custody, Tool Authority records and exact receipts. Safe actions reuse the existing API/CLI workflows. Exact partial selection now requires an eligible current server gate, applicable and non-stale preview, undecided proposal and at least two prose spans. A disposable eligible fixture was exercised in the real browser: one hunk rendered, exact head matched, one-span partial selection was disabled, edit and whole-change routing reached their exact existing surfaces, no overflow or console errors were observed. Focused 35-test and full 137-test suites pass. Fixture/proxy evidence only; no production mutation, genuine human literary judgment, canon claim or quality improvement claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved','wis-143-rewrite-review-merge-ui',{to:'done'}),
  event('next-start','task_moved','wis-071-opportunity-workflow',{to:'in_progress'}),
  event('checkpoint','checkpoint','wis-143-rewrite-review-merge-ui',{title:'Trusted rewrite review verified',summary:'wis-143 is Done with readable exact diffs, joined trust evidence, safe existing-workflow routing, multi-span partial gating, stale-baseline protection and accepted-head authority regression coverage. wis-071 opportunity workflow is now active as the next Stage 1 card. Literary quality remains unmeasured and no genuine human review is claimed.',reportSha256,nextActive:['wis-071-opportunity-workflow'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id==='wis-143-rewrite-review-merge-ui')?.column!=='done')throw new Error('wis-143 not Done in projection');
if(preview.tasks.find(task=>task.id==='wis-071-opportunity-workflow')?.column!=='in_progress')throw new Error('wis-071 not In Progress in projection');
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
await writeFile(new URL(apply?'advance-wis143-receipt.json':'advance-wis143-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
