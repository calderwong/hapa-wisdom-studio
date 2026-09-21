import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-141-storyboard-workbench';
const nextId='wis-148-avatar-failure-recovery';
const reportUrl=new URL('WIS-141-STORYBOARD-WORKBENCH.md',import.meta.url);
const receiptUrl=new URL('wis141-storyboard-workbench-verification.json',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const receiptPath=decodeURIComponent(receiptUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const receiptSha256=createHash('sha256').update(await readFile(receiptUrl)).digest('hex');
const links=[{label:'Storyboard workbench evidence',href:reportPath},{label:'Operational verification receipt',href:receiptPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis141-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Reverified synchronized reverse-outline and durable Storyboard editing at source revision e0b1b65998065013c7c8636cb12efb92551e6456. The isolated existing proof project exposed one Scene, seven Beats, one exact artifact-backed card, seven explicit Unknown cards, four planning-only artifacts and one historical undone reorder plan. Browser tab 21 synchronized exact manuscript/version/digest/Unicode span, current Story Artifact, three semantic candidates and one sealed Card finding while leaving absent Character/plot/timeline/world links explicitly Unknown. A local edit stage was removed with Command+Z; a second stage created completed proposal-only command storywork-ui-muatzkt8-8025b7bd2455423b, one proposed revision and three chained checkpoints. Replay validated the append-only chain and outputs. Manuscript versions, sources, hierarchy manifests, Story Artifact identities and accepted head had zero delta; provider/Avatar/canon writes were absent. 44 focused tests passed in 8.191s across edit/split/merge, drag/buttons/Alt+Arrow, keyboard undo/Escape, API/CLI parity, interruption/recovery and source lineage. Exact browser layout had no horizontal overflow at 1265px. Operational mechanics only; no literary-quality or genuine-human-review claim. Report SHA-256 ${reportSha256}; receipt SHA-256 ${receiptSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Synchronized Storyboard workbench verified',summary:'Exact source selection, inert reorder plans, proposal-only edit/split/merge, keyboard undo, append-only checkpoints, replay and recovery are verified without manuscript/head/canon mutation. Development queue rank 26, Avatar Council failure recovery, is active next.',reportSha256,receiptSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);const events=await readEvents(projectId);const originalBytes=await readFile(projectEventsPath(projectId));const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Storyboard workbench card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('Avatar failure recovery card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,receiptSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis141-receipt.json':'advance-wis141-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');console.log(JSON.stringify(receipt,null,2));
