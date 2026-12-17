import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const {ChatClient, ProtocolError} = await import(pathToFileURL(resolve(process.argv[2], 'tools/examples/js/chat_client.mjs')));
const {default: OpenAI} = await import(pathToFileURL(resolve(process.argv[3], 'index.mjs')));
const version = JSON.parse(readFileSync(resolve(process.argv[3], 'package.json'))).version;
const cases = JSON.parse(readFileSync(0, 'utf8')), result = {};
cases.cancel = {...cases['after-tool'], outcome:'cancel', steps:cases['after-tool'].steps.slice(0,3)};
for (const [name, item] of Object.entries(cases)) {
  const controller = new AbortController(), requests = [];
  const client = new ChatClient(OpenAI, {baseURL:'https://q4t.invalid/v1', apiKey:'fixture',
    fetchImpl:async (url, init) => {
      const u = new URL(url), step = item.steps[requests.length];
      requests.push([init.method, Object.fromEntries(u.searchParams)]);
      assert.equal(init.method, 'GET');
      assert.equal(u.origin, 'https://q4t.invalid');
      assert.equal(u.pathname, '/v1/chat/completions/' + item.id + '/messages');
      assert.deepEqual([...u.searchParams].sort(), Object.entries(step.query).sort());
      if (name==='cancel' && requests.length===3) controller.abort();
      return new Response(step.body,{headers:step.headers, status:step.status});
    }});
  let outcome;
  try {
    const saved = await client.storedMessages(item.id,{pageSize:item.size,expectedCount:item.count ?? undefined,
      signal:controller.signal,shrinkOnPressure:item.shrink});
    assert.deepEqual(saved, item.original);
    outcome = 'ok';
  } catch (error) {
    if (controller.signal.aborted) outcome = 'cancel';
    else if (error.status) {
      assert.equal(error.capture?.length,1);
      assert.equal(error.capture[0].status,error.status);
      outcome = String(error.status);
    } else if (error instanceof ProtocolError || error instanceof SyntaxError) outcome = 'invalid';
    else throw error;
  }
  assert.equal(outcome, item.outcome, name);
  assert.equal(requests.length, item.steps.length, name);
  result[name] = {outcome,requests};
}
console.log(JSON.stringify({['node-'+version]:{node:result}}));
