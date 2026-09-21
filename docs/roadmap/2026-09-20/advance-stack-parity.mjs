import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='hapa-app-hapa-wisdom-studio-stack-parity-check';
const reportUrl=new URL('STACK-PARITY-AUDIT.md',import.meta.url);
const machineUrl=new URL('../../../reports/stack-parity/2026-09-20/stack-parity.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const machinePath=decodeURIComponent(machineUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const machineSha256=createHash('sha256').update(await readFile(machineUrl)).digest('hex');
const links=[
  {label:'Applicable stack parity audit',href:reportPath},
  {label:'Machine-readable parity report',href:machinePath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-stack-parity-v1';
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
const followups=[
  event('docs-created','task_created','wis-stack-001-in-app-docs',{
    taskId:'wis-stack-001-in-app-docs',
    title:'Add a bounded in-app documentation viewer',
    description:'Complete the Hapa node minimum with a same-origin, read-only documentation viewer over an explicit public-doc allowlist. Reuse repository Markdown as source; do not add arbitrary filesystem reads, private custody paths, bearer authority, or a second documentation store.',
    column:'backlog',owner:'Green',priority:'P2',node:'hapa-wisdom-studio',lane:'Docs / Roadmap',milestone:'Stage 1 · Usable core',estimate:3,
    tags:['protocol','documentation','ui','stack-parity','roadmap-2026-09-20'],
    acceptance:['An explicit public-doc allowlist is shared by UI/API and desktop package.','The browser can navigate README and focused docs with provenance, loading, empty and error states.','No arbitrary path, private manuscript, credential, absolute custody path or mutation authority is exposed.','Narrow, keyboard and reduced-motion behavior is verified.'],
    dependsOn:[cardId],evidenceRequirements:['API/UI/package tests plus one isolated live browser walkthrough.'],
  }),
  event('smoke-created','task_created','wis-stack-002-smoke-receipt',{
    taskId:'wis-stack-002-smoke-receipt',
    title:'Normalize the deterministic smoke receipt',
    description:'Preserve the current deterministic smoke coverage while returning the Hapa standard ok/run_id/steps_results/duration/errors/provenance envelope. Keep backwards-compatible check detail where useful and perform no provider, Avatar, accepted-head, canon or external write.',
    column:'backlog',owner:'Red',priority:'P2',node:'hapa-wisdom-studio',lane:'Testing',milestone:'Stage 1 · Usable core',estimate:1,
    tags:['protocol','smoke','cli','stack-parity','roadmap-2026-09-20'],
    acceptance:['Successful smoke has ok, run_id, steps_results, task/artifact summaries, durations, errors and provenance.','Failure returns non-zero with machine-readable failed-step detail.','Existing deterministic coverage and zero provider/Avatar participation are preserved.','Schema, CLI and tests consume the same receipt.'],
    dependsOn:[cardId],evidenceRequirements:['CLI fixture receipt, schema validation and focused regression output.'],
  }),
];
const candidates=[
  ...followups,
  event('evidence','task_comment',cardId,{body:`Audited actual Hapa Protocol applicability at source revision 343d61c4dbfa4010d1fdb7b7c44eb72b30cdbf4b. Python core, loopback API, JSON CLI, browser UI, SQLite, local macOS desktop lifecycle, automated tests and the optional oMLX adapter are applicable and shipped. Unity has no manifest, dependency, interface, package, project or source evidence and is non-applicable; no Unity client was invented. Two real partial minimums became explicit successor cards: wis-stack-001-in-app-docs and wis-stack-002-smoke-receipt. The machine report has zero untracked gaps. 63 applicable-stack tests passed in 19.455s; fresh health, capabilities and deterministic smoke probes succeeded with all 8 smoke checks and 160 Cards. The current smoke shape itself evidences the receipt follow-up. Hapa Protocol standards and the exact repo root were reviewed and recorded. No model/literary/production claim is implied. Report SHA-256 ${reportSha256}; machine report SHA-256 ${machineSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved','wis-stack-002-smoke-receipt',{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Applicable stack parity audited',summary:'The parity card is Done with exact shipped/applicable/non-applicable classifications. Unity is a false-positive inventory signal, not a product requirement. Two explicit protocol-minimum follow-ups were created; the smaller canonical smoke-receipt fix is active before the docs viewer and remaining roadmap.',reportSha256,machineSha256,nextActive:['wis-stack-002-smoke-receipt'],nextReady:[]}),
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
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('stack parity card not Done');
if(preview.tasks.find(task=>task.id==='wis-stack-001-in-app-docs')?.column!=='backlog')throw new Error('docs follow-up missing');
if(preview.tasks.find(task=>task.id==='wis-stack-002-smoke-receipt')?.column!=='in_progress')throw new Error('smoke follow-up not In Progress');
if(apply){
  if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');
  for(const candidate of pending)await appendEvent(projectId,candidate);
}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,machineSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-stack-parity-receipt.json':'advance-stack-parity-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
