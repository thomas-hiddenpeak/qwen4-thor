import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

const root = pathToFileURL(process.argv[2] + '/');
const {iterFilePages} = await import(new URL('tools/serve_responses/files_client.mjs', root));
const {loadSdk} = await import(new URL('tools/serve_protocol/sdk.mjs', root));
const {OpenAI, version} = loadSdk(process.argv[3], process.argv[4]);
const reports = {async: {}};
for (const [name, spec] of Object.entries(JSON.parse(readFileSync(0)))) {
  const trace = [], pages = [], responses = [];
  const client = new OpenAI({apiKey: 'mock', baseURL: 'https://offline.invalid/tenant/v1',
    fetch: async (target, init) => {
      const url = new URL(target);
      const step = spec.calls[trace.length];
      assert.equal(init.method, 'GET');
      assert.equal(url.pathname, '/tenant/v1/files');
      assert.equal(url.searchParams.size, Object.keys(step.query).length);
      assert.deepEqual(Object.fromEntries(url.searchParams), step.query);
      assert.ok(!init.body);
      trace.push([step.status, Object.fromEntries(url.searchParams)]);
      if (step.status === null) {
        return new Promise((resolve, reject) => {
          init.signal.addEventListener('abort', () => reject(init.signal.reason), {once: true});
          queueMicrotask(() => controller.abort());
        });
      }
      const headers = {'content-type': spec.media ?? 'application/json', 'retry-after-ms': '1'};
      if (spec.retry) headers['x-should-retry'] = spec.retry;
      const res = new Response(JSON.stringify(step.body), {status: step.status, headers});
      responses.push(res);
      return res;
    }});
  let result = 'complete';
  const controller = new AbortController();
  try {
    if (spec.raw) await client.files.list({order: 'desc', ...spec.options});
    else for await (const page of iterFilePages(client, {...spec.options, signal: controller.signal})) {
      pages.push(structuredClone(page));
      if (spec.mutate) {
        Object.assign(page, {last_id: 'caller', has_more: false});
        Object.assign(page.data.at(-1), {id:'changed', created_at:2 ** 52});
      }
      if (spec.result === 'stop') { result = 'stop'; break; }
      if (spec.result === 'cancel') controller.abort();
    }
  } catch (error) {
    if (name === 'inflight' && controller.signal.aborted &&
        (error instanceof OpenAI.APIUserAbortError || error.name === 'AbortError')) result = 'interrupted';
    else if (error instanceof TypeError) result = 'invalid';
    else if (error.name === 'AbortError') result = 'cancel';
    else if (error.status) result = error.code;
    else throw error;
  }
  assert.equal(result, spec.result, name);
  assert.equal(trace.length, spec.calls.length, name);
  assert.deepEqual(pages, spec.expected, name);
  assert.ok(responses.every(r => r.bodyUsed), name);
  reports.async[name] = {trace, result, pages: pages.map(page => page.data.map(row => row.id))};
}
console.log(JSON.stringify({version, reports}));
