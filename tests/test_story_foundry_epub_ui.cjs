// File-based, synthetic UI check; no server, browser, subprocess or real data.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const root = path.resolve(__dirname, '..');
const source = fs.readFileSync(path.join(root, 'web/story-foundry.js'), 'utf8');
const panel = fs.readFileSync(path.join(root, 'web/story-foundry-panel.html'), 'utf8').trim();
assert.ok(fs.readFileSync(path.join(root, 'web/index.html'), 'utf8').includes(panel));
const nodes = new Map();
const downloads = [], releases = [];
function node() { return {textContent:'', disabled:false, attrs:{}, classes:new Set(), setAttribute(k,v){this.attrs[k]=v;}, classList:{add(){},remove(){}}}; }
for (const id of ['#foundry-download-epub', '#foundry-epub-status']) nodes.set(id, node());
const context = vm.createContext({
  $, Response, Blob, console, setTimeout:callback=>{releases.push(callback);},
  URL:{createObjectURL:()=> 'blob:synthetic', revokeObjectURL:url=>assert.equal(url,'blob:synthetic')},
  document:{body:{appendChild(){}},createElement:()=>({click(){downloads.push(this.download);},remove(){}})},
});
function $(id) { assert.ok(nodes.has(id), `Unexpected DOM access: ${id}`); return nodes.get(id); }
vm.runInContext(source+'\nglobalThis.ui = {foundry, foundryEpubReady, updateFoundryEpubButton, foundryEpubFilename, foundryEpubResponse, downloadFoundryEpub};', context);
const ui = context.ui;
function ready(project='project-a') {
  ui.foundry.project=project;
  ui.foundry.data={projectId:project,title:'Synthetic book',counts:{chapters:2,writtenChapters:2}};
  ui.foundry.routing=false;
  ui.foundry.epubBusy=false;
}
function epub(name='synthetic.epub') {
  return new Response('synthetic epub bytes',{headers:{'Content-Type':'application/epub+zip','Content-Disposition':`attachment; filename="${name}"`,'X-Story-Chapters':'2'}});
}
function error(status,code) { return new Response(JSON.stringify({code,error:'Synthetic rejection'}),{status,headers:{'Content-Type':'application/json'}}); }
async function main() {
  ui.updateFoundryEpubButton();
  assert.equal($('#foundry-download-epub').disabled,true);
  ui.foundry.project=undefined;ui.updateFoundryEpubButton();assert.equal($('#foundry-download-epub').disabled,true);
  ready();ui.updateFoundryEpubButton();assert.equal($('#foundry-download-epub').disabled,false);
  ui.foundry.data.counts.writtenChapters=1;ui.updateFoundryEpubButton();assert.equal($('#foundry-download-epub').disabled,true);
  ready();ui.foundry.routing=true;ui.updateFoundryEpubButton();assert.equal($('#foundry-download-epub').disabled,true);
  assert.equal(ui.foundryEpubFilename('attachment; filename="../../unsafe.exe"'),'_.._unsafe.exe.epub');
  assert.equal(ui.foundryEpubFilename("attachment; filename*=UTF-8''Caf%C3%A9.epub"),'Café.epub');
  assert.equal(ui.foundryEpubFilename("attachment; filename=plain.epub; filename*=UTF-8''%oops"),'plain.epub');
  ready();let pending, calls=[];
  context.fetch=(url,options)=>{calls.push({url,options});return new Promise(resolve=>{pending=resolve;});};
  ui.foundry.selected='chapter-02';ui.foundry.revision='earlier-revision';ui.foundry.drafts={'note-chapter-02':'Unsaved note'};
  const task=ui.downloadFoundryEpub();
  assert.equal($('#foundry-download-epub').disabled,true);
  await ui.downloadFoundryEpub();assert.equal(calls.length,1);
  // A user can change projects while the first project's request is in flight.
  ui.foundry.project='project-b';
  pending(epub());await task;
  assert.equal(calls[0].url,'/v1/projects/project-a/story-foundry/book.epub');
  assert.equal(calls[0].options.credentials,'same-origin');
  assert.equal(downloads.at(-1),'synthetic.epub');
  assert.match($('#foundry-epub-status').textContent,/2 saved chapters/);
  assert.equal(ui.foundry.selected,'chapter-02');assert.equal(ui.foundry.revision,'earlier-revision');
  assert.equal(ui.foundry.drafts['note-chapter-02'],'Unsaved note');
  assert.equal($('#foundry-download-epub').disabled,true); // The newly selected project is not loaded.
  let gets=0,sessions=0;
  context.fetch=async url=>{if(url==='/session/first-party'){sessions++;return new Response('');}gets++;return gets===1?error(401,'authentication_required'):epub();};
  await ui.foundryEpubResponse('/original/book.epub');assert.equal(gets,2);assert.equal(sessions,1);
  gets=0;sessions=0;
  context.fetch=async url=>{if(url==='/session/first-party'){sessions++;return new Response('');}gets++;return error(401,'authentication_required');};
  await assert.rejects(ui.foundryEpubResponse('/original/book.epub'),/Synthetic rejection/);assert.equal(gets,2);assert.equal(sessions,1);
  gets=0;
  context.fetch=async()=>{gets++;return error(500,'server_error');};
  await assert.rejects(ui.foundryEpubResponse('/original/book.epub'),/Synthetic rejection/);assert.equal(gets,1);
  ready();context.fetch=async()=>new Response('not a book',{headers:{'Content-Type':'text/html'}});
  const before=downloads.length;await ui.downloadFoundryEpub();assert.equal(downloads.length,before);
  assert.match($('#foundry-epub-status').textContent,/did not return an EPUB/);assert.equal($('#foundry-download-epub').disabled,false);
  context.fetch=async()=>new Response('',{headers:{'Content-Type':'application/epub+zip'}});
  await ui.downloadFoundryEpub();assert.equal(downloads.length,before);assert.match($('#foundry-epub-status').textContent,/empty/);
  releases.forEach(callback=>callback());
  console.log(JSON.stringify({ok:true,checks:['template-parity','availability','safe-filename','frozen-project-and-drafts','single-auth-renewal','no-server-error-retry','binary-failure-recovery']}));
}
main().catch(error=>{console.error(error);process.exitCode=1;});
