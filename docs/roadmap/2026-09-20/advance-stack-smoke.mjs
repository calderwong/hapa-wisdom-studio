import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-stack-002-smoke-receipt';
const reportUrl=new URL('WIS-STACK-002-SMOKE-RECEIPT.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'Canonical smoke receipt evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-stack-smoke-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Normalized the existing deterministic eight-check smoke to hapa.wisdom-smoke-receipt.v1 with stable source-bound run_id, timestamps and total duration, per-step durations/data/errors, task and artifact summaries, error list, schema registration, and explicit no-provider/no-Avatar/no-head/no-canon/no-external-write provenance. Legacy checks and catalogImport remain. A fresh successful CLI fixture passed 8/8, imported 160 Cards, created two task/two artifact summaries, and had zero errors in 0.632057s. A missing-catalog fixture exited 1 with the same schema, exact failed step, no false tasks/artifacts, and no leaked absolute path. 30 focused CLI/core/package/parity/security tests passed in 12.236s; schema, JSON, compilation and diff checks pass. Synthetic engineering evidence only; no quality or production claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved','wis-stack-001-in-app-docs',{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Canonical smoke receipt complete',summary:'The deterministic smoke now uses the Hapa structured receipt while preserving its eight checks and compatibility detail. Success and sanitized failure paths are verified. The remaining parity successor, the bounded in-app docs viewer, is active.',reportSha256,nextActive:['wis-stack-001-in-app-docs'],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('smoke card not Done');
if(preview.tasks.find(task=>task.id==='wis-stack-001-in-app-docs')?.column!=='in_progress')throw new Error('docs card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-stack-smoke-receipt.json':'advance-stack-smoke-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
