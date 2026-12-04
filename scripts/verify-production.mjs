// Verify an isolated production runtime without reading local credentials or user data.
import { mkdtemp, cp, symlink, rm, readFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { spawn } from 'node:child_process';
import { createServer } from 'node:net';
import {randomBytes} from 'node:crypto';
import assert from 'node:assert/strict';
import { internalCredential, stagePythonApi, startPythonApi, usePythonApi } from './python-backend-runtime.mjs';
const root = fileURLToPath(new URL('../', import.meta.url));
const staging = await mkdtemp(join(tmpdir(), 'scrapetx-production-'));
let child, gateway, log = '';
try {
  // Stage the same runtime source directories as the Docker image.
  const dockerfile = await readFile(join(root, 'Dockerfile'), 'utf8');
  const copies = [...dockerfile.matchAll(/^COPY (server|shared|fixtures\/docking) (\.\/\S+)$/gm)];
  for (const [, source, target] of copies) await cp(join(root, source), join(staging, target), { recursive: true });
  await cp(join(root, 'package.json'), join(staging, 'package.json'));
  await cp(join(root, 'dist'), join(staging, 'dist'), { recursive: true });
  await symlink(join(root, 'node_modules'), join(staging, 'node_modules'), 'dir');
  async function availablePort() {
    const socket = createServer();
    await new Promise(resolve => socket.listen(0, '127.0.0.1', resolve));
    const port = socket.address().port;
    await new Promise(resolve => socket.close(resolve));
    return port;
  }
  const port = await availablePort();
  const legacyPort = usePythonApi ? await availablePort() : port;
  const shared = { PATH: process.env.PATH, NODE_ENV: 'production', HOST: '127.0.0.1' };
  const credential = internalCredential();
  child = spawn(process.execPath, ['server/index.js'], { cwd: staging, env: { ...shared, PORT: String(legacyPort),
    ...(usePythonApi ? { SCRAPETX_LEGACY_PRIVATE: '1', SCRAPETX_INTERNAL_TOKEN: credential } : {}),
  }, stdio: ['ignore','pipe','pipe'] });
  child.stdout.on('data', b => { log += b; }); child.stderr.on('data', b => { log += b; });
  if (usePythonApi) {
    await stagePythonApi(root, staging);
    gateway = startPythonApi({ root, cwd: staging, port, env: { ...shared,
      SCRAPETX_LEGACY_URL: 'http://127.0.0.1:' + legacyPort, SCRAPETX_INTERNAL_TOKEN: credential,
    } });
    gateway.stderr.on('data', b => { log += b; });
    gateway.on('error', e => { log += e.code || e.name; });
  }
  const base = `http://127.0.0.1:${port}`;
  for (let i = 0; i < 80; i++) {
    if (child.exitCode !== null || gateway && (gateway.exitCode !== null || !gateway.pid)) throw Error('Production failed to start:\n' + log);
    try { if ((await fetch(base + '/api/health')).ok) break; } catch {}
    await new Promise(resolve => setTimeout(resolve, 100));
  }
  for (const route of ['/projects','/projects/screening','/research-workflow','/scientific-report','/concepts','/notebooks','/notebooks/example','/library?folder=example&tab=notebooks']) {
    const page = await fetch(base + route);
    assert.equal(page.status, 200); assert.match(await page.text(), /<div id="root">/);
  }
  for (const method of ['GET','POST']) {
    const response = await fetch(base + '/api/not-a-route', { method });
    assert.equal(response.status, 404); assert.match(response.headers.get('content-type'), /application\/json/);
  }
  assert.equal((await fetch(base + '/assets/missing.js')).status, 404);
  const logo = await fetch(base + '/source-logos/scholar.ico');
  assert.equal(logo.status, 200); assert.equal(logo.headers.get('x-content-type-options'), 'nosniff');
  assert.equal((await fetch(base + '/api/library')).status, 401);
  assert.equal((await fetch(base + '/api/health', { headers: { Origin: 'https://unrelated.example' } })).status, 403);
  if (usePythonApi) {
    const direct = 'http://127.0.0.1:' + legacyPort;
    assert.equal((await fetch(direct + '/api/health')).status, 401);
    assert.equal((await fetch(direct + '/api/health', { headers: { 'X-Scrapetx-Internal': credential } })).status, 200);
  }
  // History deletion removes all duplicate queries, not just the visible listing,
  // while retaining another workspace and independent saved source records.
  const owner=randomBytes(32).toString('hex'),other=randomBytes(32).toString('hex');
  const call=async(token,method,path,data)=>{const r=await fetch(base+path,{method,headers:{'Content-Type':'application/json','X-Workspace-Token':token},body:data?JSON.stringify(data):undefined});assert.ok(r.ok,await r.clone().text());return r.json();};
  const query='bacteria (antibiotic), data & safety';
  for(const id of ['a','b']) await call(owner,'PUT','/api/records/searches/'+id,{query,source:'crossref'});
  await call(owner,'PUT','/api/records/searches/c',{query:'unrelated',source:'pubmed'});
  await call(other,'PUT','/api/records/searches/a',{query});
  await call(owner,'PUT','/api/records/papers/kept',{title:'Saved source'});
  await call(owner,'DELETE','/api/history/a');
  assert.equal((await call(owner,'GET','/api/history')).length,1);
  assert.equal((await call(other,'GET','/api/history')).length,1);
  await call(owner,'DELETE','/api/history');
  assert.equal((await call(owner,'GET','/api/history')).length,0);
  assert.equal((await call(owner,'GET','/api/library')).length,1);
  assert.equal((await fetch(base+'/api/history',{method:'DELETE'})).status,401);
  console.log('PASS: permanent history deletion, duplicate removal, workspace isolation and saved-source preservation.');
  const notebook={id:'notebook-test',type:'research-notebook',title:'Production smoke notebook',document:{type:'doc',content:[{type:'paragraph',content:[{type:'text',text:'Saved research context'}]}]},sources:[{evidenceId:'S1',title:'Source',url:'https://example.com/source',abstract:'Source abstract'}]};
  await call(owner,'PUT','/api/records/notes/notebook-test',notebook);
  await call(owner,'PUT','/api/records/reviews/folder-test',{id:'folder-test',type:'library-collection',name:'Project folder',itemKeys:['note:notebook-test']});
  assert.deepEqual((await call(owner,'GET','/api/records/notes/notebook-test')).document,notebook.document);
  assert.deepEqual((await call(owner,'GET','/api/records/reviews/folder-test')).itemKeys,['note:notebook-test']);
  assert.equal((await fetch(base+'/api/records/notes/notebook-test',{headers:{'X-Workspace-Token':other}})).status,404);
  console.log('PASS: notebook documents, source metadata, folder membership, and workspace isolation.');
  await call(owner,'PUT','/api/records/projects/shared-a',{type:'research-project',title:'Shared research',papers:{}});
  const linkedResponse=await fetch(base+'/api/drafts/project-draft',{method:'PUT',headers:{'Content-Type':'application/json','X-Workspace-Token':owner,'X-Research-Project':'shared-a'},body:JSON.stringify({title:'Project draft',content:'Saved evidence-based writing'})});
  assert.equal(linkedResponse.status,200);
  assert.deepEqual((await call(owner,'GET','/api/records/drafts/project-draft')).projectIds,['shared-a']);
  await call(owner,'PUT','/api/records/drafts/project-draft',{title:'Edited draft',content:'Still in original project'});
  assert.deepEqual((await call(owner,'GET','/api/records/drafts/project-draft')).projectIds,['shared-a']);
  await call(owner,'POST','/api/project-items/notes/notebook-test',{projectId:'shared-a'});
  assert.deepEqual((await call(owner,'GET','/api/records/notes/notebook-test')).projectIds,['shared-a']);
  const foreign=await fetch(base+'/api/records/notes/foreign-project',{method:'PUT',headers:{'Content-Type':'application/json','X-Workspace-Token':other,'X-Research-Project':'shared-a'},body:JSON.stringify({title:'Must not save'})});
  assert.equal(foreign.status,400);
  console.log('PASS: shared project creation, draft association, legacy autosaves, explicit notebook attachment and project workspace isolation.');
  const config = await (await fetch(base + '/api/config')).json();
  assert.equal(config.cloud, false, 'Production smoke must not use real cloud credentials');
  const scientific = await call(owner, 'GET', '/api/scientific/status');
  assert.equal(scientific.ready, false);
  assert.equal((await fetch(base + '/api/scientific/jobs')).status, 401);
  console.log('PASS: isolated ' + (usePythonApi ? 'FastAPI' : 'Express') + ' production startup, deep links, provider assets, JSON API 404s, asset 404s, workspace-token and origin checks.');
} finally {
  await Promise.all([gateway, child].filter(process => process?.pid && process.exitCode === null && process.signalCode === null).map(process => {
    const exited = new Promise(resolve => process.once('exit', resolve));
    process.kill('SIGTERM');
    return exited;
  }));
  await rm(staging, { recursive: true, force: true });
}
