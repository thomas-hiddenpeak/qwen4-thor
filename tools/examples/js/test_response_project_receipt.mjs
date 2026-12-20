import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadSdk } from '../../serve_protocol/sdk.mjs';
import { ResponsesReleaseLookup } from './response_project_receipt.mjs';

const root = fileURLToPath(new URL('../../../', import.meta.url));
const work = join(root, '.q4t-work');
mkdirSync(work, { recursive: true });
const sample = JSON.parse(execFileSync('python3', ['-IB', '-c', [
  'import sys,json; sys.path.insert(0,".")',
  'from tools.examples.test_response_project_receipt import RecordedResponses',
  'c=RecordedResponses(); c.structured()',
  'print(json.dumps(dict(options=c.options, caps=c.caps, call=c.call, answer=c.answer, frames=c.events())))',
].join('\n')], { cwd: root }));

// CI runs without npm. The six-version matrix runs the same assertions with
// each pinned SDK, using only an in-process fetch and no network sockets.
const sdk = process.env.Q4T_LOOKUP_SDK_DIR && loadSdk(process.env.Q4T_LOOKUP_SDK_DIR,
  process.env.Q4T_LOOKUP_SDK_VERSION);

function clientFor(fetch, defaults) {
  const opts = { apiKey: 'sample-only', baseURL: 'https://q4t.invalid/v1', fetch, ...defaults };
  if (sdk) return new sdk.OpenAI(opts);
  function run(path, query, config, body) {
    const url = new URL(opts.baseURL + path);
    url.search = new URLSearchParams(query);
    assert.equal(config.maxRetries, 0);
    return { asResponse: () => fetch(url, { method: body ? 'POST' : 'GET', body: JSON.stringify(body),
      headers: config.headers, signal: config.signal, ...config.fetchOptions }) };
  }
  return { ...opts, _options: opts, buildURL: path => opts.baseURL + path + (opts.defaultQuery ? '?a=b' : ''),
    responses: {
      create: (body, config) => run('/responses', config.query, config, body),
      retrieve: (id, query, config) => run('/responses/' + id, query, config),
    } };
}

function setup(t, { beta = false, defaults } = {}) {
  const temp = mkdtempSync(join(work, 'lookup-js-'));
  t.after(() => rmSync(temp, { recursive: true }));
  const directory = join(temp, 'operation');
  const { call, answer, frames, options, caps } = structuredClone(sample);
  const requests = [];
  const saved = new Map();
  const fixture = { directory, requests, call, answer, frames, capabilities: caps };
  const client = clientFor(async (target, init) => {
    const url = new URL(target);
    assert.equal(init.redirect, 'error');
    assert.equal(url.search, beta ? '?beta=true' : '');
    const headers = new Headers(init.headers);
    if (sdk) assert.equal(headers.get('x-stainless-retry-count'), '0');
    if (init.method === 'GET') {
      const resource = [call, answer].find(item => url.pathname === '/v1/responses/' + item.id);
      assert.ok(resource);
      requests.push(resource === call ? 'call-get' : 'answer-get');
      return Response.json(resource);
    }
    assert.equal(url.pathname, '/v1/responses');
    const body = JSON.parse(init.body);
    const key = headers.get('Idempotency-Key');
    const { turn, job } = body.metadata;
    assert.equal(key, job + '-' + turn);
    assert.equal('beta' in body, false);
    if (body.q4t_replay_only) {
      assert.deepEqual(body, { ...saved.get(key), q4t_replay_only: true });
    } else {
      assert.ok(!saved.has(key));
      saved.set(key, body);
    }
    requests.push(turn + (body.q4t_replay_only ? '-lookup' : '-create'));
    if (!body.stream) {
      call.metadata = body.metadata;
      return fixture.onCall?.(call) ?? Response.json(call);
    }
    assert.deepEqual(body.text.format.schema, body.tools[0].output_schema);
    answer.metadata = body.metadata;
    for (const frame of frames) if (frame.response) frame.response.metadata = body.metadata;
    const data = frames.map(e => 'event: ' + e.type + '\r\ndata: ' + JSON.stringify(e) + '\r\n\r\n');
    return new Response(fixture.onAnswer?.(data) ?? data.join(''),
      { headers: { 'content-type': 'text/event-stream' } });
  }, defaults);
  fixture.job = (changes = {}) => new ResponsesReleaseLookup(directory, client,
    { ...options, beta, structured: true, ...changes });
  fixture.client = client;
  return fixture;
}

for (const beta of [false, true]) {
  test('pending ID, typed answer, offline reopen, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onCall = call => Response.json({ ...call, status: 'queued', output: [], usage: null, completed_at: null });
    await assert.rejects(f.job().start(f), e => e.name === 'ResponsePending' && e.response_id === f.call.id);
    for (const change of [{ beta: !beta }, { structured: false }, { tenant: 'other' }]) {
      await assert.rejects(f.job(change).resume(f));
    }
    const proof = await f.job().resume(f);
    assert.equal(proof.publication_revision, 792);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(f.requests, ['call-create', 'call-get', 'answer-create']);
    assert.ok(!readFileSync(join(f.directory, 'intent'), 'utf8').includes('sample-only'));
    f.client.apiKey = 'changed-only';
    await assert.rejects(f.job().resume(f));
  });

  test('lost response, marked lookup, abort after first frame, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onCall = () => { throw new Error('lost'); };
    await assert.rejects(f.job().start(f));
    f.onCall = null;
    const abort = new AbortController();
    let stopped = false;
    f.onAnswer = data => new ReadableStream({
      start(controller) { controller.enqueue(Buffer.from(data[0])); },
      cancel() { stopped = true; },
    });
    const reply = f.job().resume({ ...f, signal: abort.signal });
    try {
      for (let n = 0; !existsSync(join(f.directory, 'answer-id')); n++) {
        assert.ok(n < 500);
        await new Promise(resolve => setTimeout(resolve, 10));
      }
      await assert.rejects(f.job().resume(f), /in progress/);
    } finally {
      abort.abort();
      await assert.rejects(reply, { name: 'AbortError' });
    }
    assert.equal(stopped, true);
    assert.ok(!existsSync(join(f.directory, 'final')));
    assert.equal((await f.job().resume(f)).response_id, f.answer.id);
    assert.deepEqual(f.requests, ['call-create', 'call-lookup', 'answer-create', 'answer-get']);
  });
}

test('overrides cannot start, resume or obtain an offline proof', async t => {
  const f = setup(t);
  const variants = ['aUthORIZATION', 'OpenAI-Organization', 'OpEnAI-PrOJect', 'openai-beta',
    'idempotency-key', 'Host'].map(k => ({ defaultHeaders: { [k]: 'other' } }));
  variants.push({ defaultHeaders: new Headers({ 'OpenAI-Project': 'other' }) },
    { defaultHeaders: [['OpenAI-Project', 'other']] }, { apiKey: async () => 'other' });
  let attempts = 0;
  for (const phase of ['start', 'resume', 'local']) {
    if (phase === 'resume') {
      f.onCall = () => { throw new Error('lost'); };
      await assert.rejects(f.job().start(f));
      f.onCall = null;
    } else if (phase === 'local') {
      await f.job().resume(f);
    }
    for (const defaults of variants) {
      const other = clientFor(() => { attempts++; throw new Error('unexpected request'); }, defaults);
      // A rotating SDK client may expose its previously resolved token.
      other.apiKey = f.client.apiKey;
      const job = new ResponsesReleaseLookup(f.directory, other, { ...sample.options, structured: true });
      await assert.rejects(job[phase === 'start' ? 'start' : 'resume'](f),
        /static SDK credential|identity or routing header/);
      assert.equal(existsSync(f.directory), phase !== 'start');
    }
  }
  assert.equal(attempts, 0);
});

test('default query or fetch override refused before new intent', async t => {
  for (const defaults of [{ defaultQuery: { a: 'b' } }, { fetchOptions: { method: 'DELETE' } }]) {
    const f = setup(t, { defaults });
    await assert.rejects(f.job().start(f));
    assert.equal(existsSync(f.directory), false);
    assert.deepEqual(f.requests, []);
  }
});

test('redirect, duplicate JSON key or wrong type never authorizes a read', async t => {
  for (const onCall of [() => Response.redirect('https://q4t.invalid/other', 307),
    call => new Response('{"id":"bad",' + JSON.stringify(call).slice(1),
      { headers: { 'content-type': 'application/json' } }),
    call => new Response(JSON.stringify(call))]) {
    const f = setup(t);
    f.onCall = onCall;
    await assert.rejects(f.job().start(f));
    assert.equal(existsSync(join(f.directory, 'claim')), false);
    assert.deepEqual(f.requests, ['call-create']);
  }
});

test('duplicate key, changed ID, trailing event or incomplete SSE leaves no proof', async t => {
  for (const onAnswer of [
    data => data.join('').replace('data: {', 'data: {"type":"bad",'),
    data => data.join('').replace(sample.answer.id, 'resp_other'),
    data => data.join('') + data[0],
    data => data.join('') + 'data: {',
  ]) {
    const f = setup(t);
    f.onAnswer = onAnswer;
    await assert.rejects(f.job().start(f));
    assert.equal(existsSync(join(f.directory, 'final')), false);
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
  }
});
