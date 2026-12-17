import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const p = JSON.parse(readFileSync(0, 'utf8'));
const root = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(p.sdk, 'node-' + version);
const reports = {async:{}};
for (const name of p.cases) {
  const attempts = [];
  const key = name === 'prewarm' ? p.sdk + '-async' : null;
  const method = ['session','artifact'].includes(name) ? 'DELETE' : 'POST';
  const path = p.paths[name], body = p.bodies[name];
  const origin = method === 'DELETE' ? p.sessions : p.workspaces;
  assert.ok(origin.startsWith('https://127.0.0.1:'));
  const client = new OpenAI({
    baseURL:origin+'/v1', apiKey:p.token, maxRetries:2, timeout:5000,
    fetch:async (url, opts) => {
      assert.equal(String(url),origin+path);
      assert.equal(opts.method,method);
      const h = new Headers(opts.headers);
      assert.equal(h.get('openai-beta'),'agents=v1');
      assert.equal(h.get('idempotency-key'),key);
      assert.deepEqual(opts.body ? JSON.parse(opts.body) : undefined,body);
      const count = h.get('x-stainless-retry-count');
      assert.equal(count,String(attempts.length));
      assert.ok(attempts.length < 2);
      const attempt = {method,path,key,count,sha256:createHash('sha256').update(opts.body||'').digest('hex')};
      attempts.push(attempt);
      if (attempts.length === 1 && !key) throw new Error('lost before dispatch');
      const res = await fetch(url,opts);
      const data = await res.clone().json();
      const stop = res.headers.get('x-should-retry');
      Object.assign(attempt,{status:res.status, stop:stop ? [stop] : [],
        result:key ? data.id : data.error.code});
      if (attempts.length === 1) {
        await res.arrayBuffer();
        assert.equal(res.status,201);
        throw new Error('lost acknowledgement');
      }
      return res;
    },
  });
  function submit() {
    if (p.access === 'generic') {
      const headers = {'OpenAI-Beta':'agents=v1'};
      if (key) headers['Idempotency-Key'] = key;
      return body ? client.post(path.slice(3),{body,headers}) : client.delete(path.slice(3),{headers});
    }
    const a = client.beta.agents;
    if (key) return a.environments.create({...body,'Idempotency-Key':key});
    if (name === 'file') return a.environments.files.create(p.environment_id,body);
    if (name === 'session') return a.sessions.delete(p.session_id);
    return a.sessions.artifacts.delete(p.id,{session_id:p.session_id});
  }
  let result;
  if (key) {
    result = (await submit()).id;
    assert.ok(result.startsWith('environment_'));
    assert.deepEqual(attempts.map(a=>a.result),[result,result]);
    assert.deepEqual(attempts.map(a=>a.status),[201,201]);
  } else {
    result = 'stored_write_outcome_unknown';
    await assert.rejects(submit,e=>e.status===409 && e.code===result);
    assert.deepEqual(attempts[1].stop,['false']);
  }
  assert.equal(attempts.length,2);
  assert.equal(attempts[0].sha256,attempts[1].sha256);
  reports.async[name] = {attempts,result};
}
console.log(JSON.stringify({version,access:p.access,reports}));
