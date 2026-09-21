import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-117-portable-export';
const nextId='wis-126-documentation-release';
const reportUrl=new URL('WIS-117-PORTABLE-PROJECT-BUNDLES.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'Portable project bundle evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis117-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Implemented project-scoped portable ZIP64 bundles over a consistent SQLite snapshot. Relational reachability preserves referenced Cards and append-only lineage while excluding rows owned by other projects. Private scope is fresh-restore capable and explicitly includes bodies, artifact bytes and absolute source paths; public scope is redacted, metadata-only and deliberately non-restorable. Every payload member and canonical manifest is SHA-256 sealed. Restore is offline CLI-only, refuses non-fresh destinations and has no live-merge, accepted-head or canon authority. Settings requires a scope-specific verified preview before download and exposes counts, privacy consequences, manifest digest, recovery status and quality-not-measured truth. 8 focused tests passed in 1.350s; 58 broader recovery/security/accessibility/CLI/docs tests passed in 10.978s. A full-schema operational drill preserved project-dc2d65d1e0fc4e68, accepted head msv-3a7cb441db994594, 36 story-state records, 23 lineage events and exact source custody through a fresh restore with integrity ok and zero foreign-key errors. Bundle SHA-256 5ee7ec33650638eb3bca3f410ac1a4cf23415e69f76c0fdf4624e557cc9cf487. Nonzero Cards, accepted/rejected cases, artifacts, cross-project exclusion, tamper rejection and public redaction are fixture evidence because the operational source had zero rows in those categories. Browser evidence on exact committed source 23eefae verified private and public previews, preview invalidation and document containment; no download or restore was performed in browser. No literary-quality, genuine user-usability, canon, provider, external, or Avatar claim. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Portable project custody complete',summary:'Project/Card/story-state/case/source/lineage export now has explicit private and public scopes, sealed member hashes, cross-project exclusion, authenticated preview/download, offline fresh restore and live full-schema recovery proof. Development queue rank 22, release documentation reconciliation, is active next.',reportSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('portable export card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('documentation release card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis117-receipt.json':'advance-wis117-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
