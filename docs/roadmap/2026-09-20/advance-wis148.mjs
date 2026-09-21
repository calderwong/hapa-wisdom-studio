import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-148-avatar-failure-recovery';
const nextId='wis-150-real-ai-loop-gate';
const reportUrl=new URL('WIS-148-AVATAR-FAILURE-RECOVERY.md',import.meta.url);
const receiptUrl=new URL('wis148-avatar-failure-recovery-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[{label:'Avatar failure recovery evidence',href:reportPath},{label:'Operational verification receipt',href:receiptPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis148-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Implemented the missing common run-status integration at source revision 8348e39f913ad27af2a8eeef58d6226a0c733243 and recorded evidence at 6eeaaf7056c503c3edb7974527720191f4e30cdb. Global Activity now counts unresolved Avatar Councils without requiring a selected writing project, distinguishes active/cancellation-requested/partial/materialization-pending/retry-eligible/successor-created states, suppresses resolved failed parents from permanent attention inflation, fails closed on status-load errors, and navigates directly to the exact Council recovery card. Exact committed runtime at 127.0.0.1:8829 browser tab 22 displayed 1 attention-needed run for avatarcouncil-600136013bda248d30e91561: 2/3 verified seats, one failed seat, no Council seal, partial accepted No, Retry Eligible, link-existing-replacement-jobs next action, and remote cancellation confirmed No. The button moved keyboard focus to that exact recovery card. 38 focused UI/core/API/CLI/recovery tests passed in 2.369s, including retry idempotency, timeout, confirmed cancellation evidence, append-only tamper refusal and exactly-once restart recovery. No accepted-head/canon/Story/Card Experience/external mutation or literary-quality claim. Production Registry/Hermes/oMLX recovery remains explicitly owned by WFL-002. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Avatar failure recovery integrated and verified',summary:'Failed and partial Councils are now visible in common Activity with exact lineage, fail-closed attention, recovery choices, direct navigation, idempotent successor linking and restart safety. Development queue rank 27, the full semantic Writers Studio loop gate, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);const events=await readEvents(projectId);const originalBytes=await readFile(projectEventsPath(projectId));const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Avatar failure recovery card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('Full semantic loop gate not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis148-receipt.json':'advance-wis148-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
