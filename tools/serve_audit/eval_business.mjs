// Execute the named Evals resource on the installed SDK and retain its real HTTP reply.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {createInterface} from 'node:readline';
import {pathToFileURL} from 'node:url';
import {iterEvalPages, readEvalPage, readEvalResource} from '../serve_responses/eval_client.mjs';

const root = resolve(process.argv[2]);
const {name, version} = JSON.parse(readFileSync(resolve(root, 'package.json')));
assert.equal(name, 'openai');
const {default: OpenAI} = await import(pathToFileURL(resolve(root, 'index.mjs')));
const input = createInterface({input:process.stdin, crlfDelay:Infinity})[Symbol.asyncIterator]();
const config = JSON.parse((await input.next()).value);
assert.equal(version, config.version);
const base = new URL(config.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
let wire;
async function observe(input, init) {
  const req = new Request(input, init);
  const url = new URL(req.url);
  if (url.href === 'data:,' && req.method === 'GET') return fetch(req);
  assert.equal(url.origin, base.origin);
  assert.equal(wire, undefined);
  const response = await fetch(req);
  const mime = response.headers.get('content-type').split(';')[0];
  assert.equal(mime, 'application/json');
  wire = {method:req.method, path:url.pathname, query:url.search.slice(1), status:response.status,
          trace:response.headers.get('x-request-id'), mime, reply:await response.clone().json()};
  return response;
}
const clients = {};
for (const tenant of ['owner','peer']) {
  clients[tenant] = new OpenAI({apiKey:config[tenant], baseURL:config.base, fetch:observe,
                                timeout:30000, maxRetries:0}).evals;
}
function send(obj) { process.stdout.write(JSON.stringify(obj)+'\n'); }
send({version});
let outputPage;
let checkedOutputPages;
for await (const line of input) {
  const {op, args, params, tenant} = JSON.parse(line);
  const parts = op.replace('output_items','outputItems').split('.');
  const method = parts.pop();
  let api = clients[tenant];
  for (const component of parts) api = api[component];
  wire = undefined;
  let parsed;
  try {
    if (config.strict_reader && method !== 'delete') {
      const kind = op.startsWith('runs.output_items.') ? 'eval.run.output_item' :
        op.startsWith('runs.') ? 'eval.run' : 'eval';
      if (op === 'runs.output_items.list') {
        checkedOutputPages = iterEvalPages(kind, after => api.list(...args, {...params, after}));
        parsed = (await checkedOutputPages.next()).value;
      } else if (method === 'next_page') {
        parsed = (await checkedOutputPages.next()).value;
      } else {
        const request = api[method](...args, params);
        parsed = await (method === 'list' ? readEvalPage(kind, request) : readEvalResource(kind, request));
      }
    } else {
      const result = method === 'next_page' ? await outputPage.getNextPage() : await api[method](...args, params);
      if (op === 'runs.output_items.list') outputPage = result;
      if (op.startsWith('runs.output_items.') && (method === 'list' || method === 'next_page')) {
        assert.equal(result.hasNextPage(), result.body.has_more);
      }
      parsed = (method === 'list' || method === 'next_page') ?
        {...result.body, data:result.data, has_more:result.has_more} : result;
    }
  } catch (error) {
    if (!(error instanceof OpenAI.NotFoundError)) throw error;
    parsed = null;
  }
  assert.ok(wire?.trace);
  send({parsed,wire});
}
