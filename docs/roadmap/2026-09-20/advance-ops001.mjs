import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';
const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(x=>x!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const report=new URL('OPS-001-RUNTIME-LINEAGE.md',import.meta.url);
const reportPath=decodeURIComponent(report.pathname);
const digest=createHash('sha256').update(await readFile(report)).digest('hex');
const links=[{label:'OPS-001 runtime lineage receipt',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString(),prefix='wisdom-drain-ops001-v1';
const event=(key,type,task,payload)=>({id:prefix+'-'+key,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-21'},payload});
const candidates=[
 event('start','task_moved','OPS-001',{to:'in_progress'}),
 event('evidence','task_comment','OPS-001',{body:'Verified continuation root/branch/commit, Desktop main ancestry, running :8812 cwd/command, active database digest/integrity/counts, provider-config binding, oMLX process/model list, and pinned release relationship without exposing credentials or mutating runtime. Report SHA-256 '+digest+'.'}),
 event('done','task_moved','OPS-001',{to:'done'}),
 event('ux001-ready','task_moved','UX-001',{to:'ready'}),
 event('checkpoint','checkpoint','OPS-001',{title:'Board drain started: runtime lineage reconciled',summary:'OPS-001 complete. Continuation source is the 29-commit feature worktree at e8385cf; live :8812 loaded application-equivalent b0c22ed against the recorded evaluation database and oMLX qwen38-flash-next config. Desktop main stays an unmodified baseline. UX-001 is now Ready. No merge, restart, deployment, database write or provider inference occurred.',reportSha256:digest,nextReady:['wis-122-backup-restore','UX-003','UX-001']})
];
const config=await readProjectConfig(projectId),events=await readEvents(projectId),bytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(e=>[e.id,e]));
for(const c of candidates){const old=byId.get(c.id);if(old&&(old.type!==c.type||old.task_id!==c.task_id||JSON.stringify(old.payload)!==JSON.stringify(c.payload)))throw new Error('collision '+c.id);}
const pending=candidates.filter(c=>!byId.has(c.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(t=>t.id==='OPS-001')?.column!=='done')throw new Error('OPS-001 not Done in projection');
if(preview.tasks.find(t=>t.id==='UX-001')?.column!=='ready')throw new Error('UX-001 not Ready in projection');
if(apply){
 if(!(await readFile(projectEventsPath(projectId))).equals(bytes))throw new Error('board changed; rerun');
 for(const c of pending)await appendEvent(projectId,c);
}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256:digest,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((o,t)=>(o[t.column]=(o[t.column]||0)+1,o),{}),ready:final.tasks.filter(t=>t.column==='ready').map(t=>t.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-ops001-receipt.json':'advance-ops001-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));

