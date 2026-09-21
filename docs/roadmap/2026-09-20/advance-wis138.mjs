import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-138-live-avatar-council';
const nextId='wis-141-storyboard-workbench';
const liveSuccessor='WFL-002';
const reportUrl=new URL('WIS-138-OBSERVABLE-AVATAR-COUNCIL.md',import.meta.url);
const receiptUrl=new URL('wis138-avatar-council-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[
  {label:'Observable Avatar Council evidence',href:reportPath},
  {label:'Synthetic lifecycle receipt',href:receiptPath},
  {label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId},
];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis138-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Verified the existing observable Avatar Council implementation at exact source revision cc716614c192ea60b9412ba51e58a78edbb14b27. A synthetic in-memory Hermes lifecycle persisted one independently sealed 3/3 Council and one failed 2/3 Council. Every visible seat carries distinct Registry actor, logical role and Card role, provider/model, capability, status, duration, Tool Authority, independent output seal and bounded result/failure. Dissent remains separately attributable across score, action kind and guardrail risk; the partial Council retains two positions, reports the failed seat, accepts no partial result and refuses sealing. API and CLI roster digests match exactly. A four-seat Council is refused before write; 11 authority audits were recorded. 52 executor/Council/API/CLI/UI/recovery/separation tests passed in 15.731s. Exact-build browser tab 20 rendered both expanded Councils, six seat cards, one visible failure, recovery choices and no document overflow at 1265px. Installed-system inspection found Registry 8737 offline, no Hermes/oMLX listener at 8001 and zero live Avatar bindings/jobs. Therefore production Avatar participation is not claimed: ${liveSuccessor} explicitly succeeds this card for live Registry/Hermes/oMLX binding, while WFL-003 owns real canaries. No literary quality, genuine human review, accepted-head, canon, Story Object or Card Experience mutation is claimed. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('successor-link','task_comment',liveSuccessor,{body:`Explicit residual inherited from wis-138: production Avatar participation remains unverified. The installed Studio reported Registry credentials configured but endpoint 8737 offline, no Hermes/oMLX listener at 8001, zero Avatar bindings/jobs/events/outputs, and avatarParticipation not-probed. WIS-138 fixture/browser evidence proves the observable Council contract only. WFL-002 must discover and pin the current Registry identity, hardened Hermes profile, oMLX runtime/model, credentials and live lifecycle probe before any real Avatar claim.`}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Observable Avatar Council contract verified',summary:'Successful, dissenting, and failed Council seats are independently attributable and fail closed across core, API, CLI, browser and recovery surfaces. Live Registry/Hermes/oMLX participation remains an explicit WFL-002 deployment successor rather than a fabricated result. Development queue rank 25, the synchronized Storyboard workbench, is active next.',reportSha256,receiptSha256,nextActive:[nextId],linkedSuccessors:[liveSuccessor],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('observable Avatar Council card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('Storyboard workbench card not In Progress');
if(preview.tasks.find(task=>task.id===liveSuccessor)?.column==='done')throw new Error('live Avatar successor already Done unexpectedly');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),linkedSuccessors:[liveSuccessor],dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis138-receipt.json':'advance-wis138-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
