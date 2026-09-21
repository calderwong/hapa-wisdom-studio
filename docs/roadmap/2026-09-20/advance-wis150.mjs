import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-150-real-ai-loop-gate';
const nextId='wis-051-relationship-network';
const reportUrl=new URL('WIS-150-FULL-SEMANTIC-LOOP.md',import.meta.url);
const receiptUrl=new URL('wis150-full-semantic-loop-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[{label:'Full semantic loop gate',href:reportPath},{label:'Machine-readable verification receipt',href:receiptPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis150-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Passed the scoped full semantic Writers Studio release gate at implementation revision dff06f32ec50655ca9e4a32b9cd824cce889ea27 with evidence committed at e3de9595959d463b215f61721d950a8a4d159bd4. A fresh current-source production oMLX probe reached qwen38-flash-next revision 2615fc0e976e65c2f3b55daca3a948f1cdc5b9f8 through adapter 1.8.0 and passed independent Card/routing, semantic-distillation, Card-answer, Storyboard and bounded-Writer contracts in 142.039s. The full suite passed 1,210 tests in 284.740s; seven named API/CLI lineage-parity tests passed in 7.284s; the current-source deterministic smoke imported and validated 160 Cards, ingested a synthetic manuscript, produced 160 answers, created a three-Card inert proposal and 175 append-only events in 0.662331s. Novel-scale, recovery, security, performance and UI truth-state evidence is mapped to current tests and inherited sealed reports. Operational closure uses Calder-authorized proxy authority and performed no live database, accepted-head, canon, Card source or external mutation. Production Registry/Hermes/oMLX Avatar independence is successor WFL-002; repeated real Hermes comparison is WFL-008; genuine human blind judgment is WFL-012. No literary/canon/Avatar claim is fabricated. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Full semantic Writers Studio loop gate passed',summary:'The current source passed fresh live oMLX capability canaries, full regression, named lineage parity and deterministic smoke with explicit proxy/human/Avatar boundaries. Development queue rank 28, the relationship network, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);const events=await readEvents(projectId);const originalBytes=await readFile(projectEventsPath(projectId));const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Full semantic loop card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('Relationship network card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis150-receipt.json':'advance-wis150-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
