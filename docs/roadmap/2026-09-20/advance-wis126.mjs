import {readFile,writeFile} from 'node:fs/promises';
import {createHash} from 'node:crypto';
import {appendEvent,deriveState,readEvents,readProjectConfig,projectEventsPath} from '/Users/calderwong/Documents/Codex/2026-05-27/can-you-generate-me-some-concept/hapa-overwatch-kanban/src/overwatch-core.mjs';

const apply=process.argv.includes('--apply');
if(process.argv.slice(2).some(value=>value!=='--apply'))throw new Error('Only --apply is accepted.');
const projectId='hapa-app-hapa-wisdom-studio';
const cardId='wis-126-documentation-release';
const nextId='wis-127-real-novel-pilot';
const reportUrl=new URL('WIS-126-RELEASE-DOCUMENTATION.md',import.meta.url);
const reportPath=decodeURIComponent(reportUrl.pathname);
const reportSha256=createHash('sha256').update(await readFile(reportUrl)).digest('hex');
const links=[{label:'Release documentation evidence',href:reportPath},{label:'Live board',href:'http://127.0.0.1:5181/?project='+projectId}];
const stamp=new Date().toISOString();
const prefix='wisdom-drain-wis126-v1';
const event=(key,type,task,payload)=>({id:`${prefix}-${key}`,project_id:projectId,ts:stamp,actor:'Overwatch',type,task_id:task,parent_event_id:null,visibility:'project',links,protocol:{truthStatus:'verified_event',recordOwner:'hapa-overwatch-kanban',source:'board-drain-goal-2026-09-20'},payload});
const candidates=[
  event('evidence','task_comment',cardId,{body:`Published a release-coherent documentation surface for operator, author, agent, schema, API/CLI/UI, recovery and contributor audiences at implementation revision 582f30f7114aa8008ed3499c4327cfac84769343. A machine contract verifies all eight entry points against the executable CLI parser, hapa-node interface keys, eight representative schemas, safe-fixture boundaries, explicit known gaps and the exact in-app Guide allowlist. The runbook now exposes current whole-workspace and private/public project-bundle create, verify, fresh-restore and drill commands. IMPLEMENTATION_STATUS no longer overclaims full-prompt completion and separates the earlier bounded MWP release slice from the active board. 32 documentation/package/authenticated-route/workspace/project-recovery tests passed in 6.038s. Exact-revision loopback health returned HTTP 200 and ok=true; browser tab 19 visibly verified the new Guide entries, release truth vocabulary, incomplete-board gaps, recovery commands, repository-relative digest provenance and no page-level horizontal overflow at 1265px. Receipt digest 7c4415beadb74235195e21f2a2c4d7e5ed36cd14c74f91c8f083795858913698. Operational proxy review covers mechanics, wording, provenance, recovery and layout only. Genuine human literary/canon review and documentation usability quality remain unmeasured. Report SHA-256 ${reportSha256}.`}),
  event('done','task_moved',cardId,{to:'done'}),
  event('next-start','task_moved',nextId,{to:'in_progress'}),
  event('checkpoint','checkpoint',cardId,{title:'Release documentation reconciled',summary:'All eight release audiences have public, source-linked entry points verified against current commands, interface keys, schemas and recovery behavior. Truth labels and open gaps are explicit. Development queue rank 23, the bounded real-novel pilot, is active next; operational simulation must remain separate from absent genuine author literary judgment.',reportSha256,nextActive:[nextId],nextReady:[]}),
];
const config=await readProjectConfig(projectId);
const events=await readEvents(projectId);
const originalBytes=await readFile(projectEventsPath(projectId));
const byId=new Map(events.map(item=>[item.id,item]));
for(const candidate of candidates){const prior=byId.get(candidate.id);if(prior&&(prior.type!==candidate.type||prior.task_id!==candidate.task_id||JSON.stringify(prior.payload)!==JSON.stringify(candidate.payload)))throw new Error(`collision ${candidate.id}`);}
const pending=candidates.filter(item=>!byId.has(item.id));
const preview=deriveState(config,[...events,...pending]);
if(!preview.roadmap.dependencyHealth.ok)throw new Error(JSON.stringify(preview.roadmap.dependencyHealth));
if(preview.tasks.find(task=>task.id===cardId)?.column!=='done')throw new Error('documentation release card not Done');
if(preview.tasks.find(task=>task.id===nextId)?.column!=='in_progress')throw new Error('real-novel pilot card not In Progress');
if(apply){if(!(await readFile(projectEventsPath(projectId))).equals(originalBytes))throw new Error('board changed; rerun');for(const candidate of pending)await appendEvent(projectId,candidate);}
const final=deriveState(config,apply?await readEvents(projectId):[...events,...pending]);
const receipt={ok:true,apply,reportSha256,eventsAppended:apply?pending.length:0,pendingEvents:apply?0:pending.length,totalTasks:final.tasks.length,columns:final.tasks.reduce((result,task)=>(result[task.column]=(result[task.column]||0)+1,result),{}),active:final.tasks.filter(task=>task.column==='in_progress').map(task=>task.id),ready:final.tasks.filter(task=>task.column==='ready').map(task=>task.id),dependencyHealth:final.roadmap.dependencyHealth};
await writeFile(new URL(apply?'advance-wis126-receipt.json':'advance-wis126-dry-run.json',import.meta.url),JSON.stringify(receipt,null,2)+'\n');
console.log(JSON.stringify(receipt,null,2));
