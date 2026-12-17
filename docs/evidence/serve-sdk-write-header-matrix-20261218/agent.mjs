import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const plan = JSON.parse(readFileSync(0, 'utf8'));
const root = process.argv[2];
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(plan.sdk, 'node-' + version);
const reports = {async: {}};
for (const c of plan.cases) {
  const attempts = [];
  const client = new OpenAI({
    baseURL:'https://q4t.invalid/v1', apiKey:'fixture', maxRetries:2,
    fetch:async (url, args) => {
      assert.equal(args.method, 'POST');
      assert.equal(String(url), 'https://q4t.invalid' + c.path);
      const headers = new Headers(args.headers);
      assert.equal(headers.get('openai-beta'), 'agents=v1');
      assert.equal(headers.get('idempotency-key'), c.key);
      assert.deepEqual(JSON.parse(args.body), c.body);
      const count = headers.get('x-stainless-retry-count');
      assert.equal(count, String(attempts.length));
      assert.ok(attempts.length < 2);
      attempts.push({count,key:c.key,path:new URL(url).pathname,
        body_sha256:createHash('sha256').update(args.body).digest('hex')});
      if (attempts.length === 1) throw new Error('lost first response');
      const h = {'content-type':'application/json'};
      if (c.status === 202) h['content-length'] = '0';
      if (c.status === 409) h['x-should-retry'] = 'false';
      return new Response(c.reply,{status:c.status,headers:h});
    }
  });
  async function submit() {
    const key = c.key ? {'Idempotency-Key':c.key} : {};
    if (plan.access === 'generic')
      return client.post(c.path.slice(3),{body:c.body,headers:{'OpenAI-Beta':'agents=v1',...key}});
    const agents = client.beta.agents;
    if (c.name === 'prewarm') return agents.environments.create({...c.body,...key});
    if (c.name === 'create') return agents.sessions.create(c.body);
    if (c.name === 'update') return agents.sessions.update(plan.session,c.body);
    return agents.sessions.events.create(plan.session,{...c.body,...key});
  }
  let outcome;
  if (c.status === 409) {
    await assert.rejects(submit, e => e.status === 409 && e.code === 'stored_write_outcome_unknown');
    outcome = '409/stored_write_outcome_unknown';
  } else {
    const reply = await submit();
    if (c.status === 201) {
      assert.equal(reply.id,JSON.parse(c.reply).id);
      outcome = '201/' + reply.id;
    } else {
      assert.equal(c.status,202);
      assert.ok(reply == null || reply === '');
      outcome = '202/accepted';
    }
  }
  assert.equal(attempts.length,2);
  assert.deepEqual(attempts[1],{...attempts[0],count:'1'});
  reports.async[c.name] = {attempts,outcome};
}
console.log(JSON.stringify({version,access:plan.access,reports}));
