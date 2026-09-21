import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-050-character-engine-ui';
const nextId='wis-053-plot-causality-ui';
const reportUrl=new URL('WIS-050-CHARACTER-ENGINE-UI.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'Character engine evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis050-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Implemented one project-scoped Character engine over existing append-only Story Object revisions, Story Edges, coreference and knowledge/belief records. Goals, needs, fears, identity commitments, coping strategies and a five-part arc append authenticated human-asserted profile revisions with optimistic concurrency; stale, cross-project, unknown-field and actor-spoof writes fail closed. Source/history stay visible; relationship counterparts and the Memory Inspector are cross-linked; linked stores, source, manuscript, accepted head and canon are read-only. 61 focused/core/API/identity/knowledge/memory/public-doc/package/parity tests passed in 15.199s. Live loopback proof appended revision 2 while retaining revision 1 and one source document/version; 390x844 rendered one column with no document overflow and keyboard selection worked. Synthetic fixture and operational-proxy profile evidence only; no genuine human literary, canon, characterization-quality, provider, Avatar or production claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Character engine and arc workspace complete',summary:'The source-linked Character resident/dossier workspace now edits append-only profiles and exposes relationships, identity, knowledge, source and revision evidence without widening authority. Development queue rank 17, causal plot/arc/subplot braid views, is active next.',reportSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('Character engine card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('causal plot UI card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis050-receipt.json':'advance-wis050-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
