import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdirSync, mkdtempSync, readFileSync, renameSync, rmSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { fileURLToPath } from 'node:url';
import { loadSdk } from '../../serve_protocol/sdk.mjs';
import { ChatReleaseLookup, ReleaseLookupError, ResponsesReleaseLookup } from './response_project_receipt.mjs';

function hasCode(code) {
  return error => error instanceof ReleaseLookupError && error.code === code &&
    !error.message.includes('private note') && !error.message.includes(work);
}

const root = fileURLToPath(new URL('../../../', import.meta.url));

// Keep the envelope valid while changing only the polling ID.
function replacePollId(pin, id) {
  execFileSync('python3', ['-IB', '-c', [
    'import sys, json; sys.path.insert(0, ".")',
    'from pathlib import Path',
    'from tools.examples import response_project_receipt as lookup',
    'path = Path(sys.argv[1]); row = lookup._load(path)',
    'path.rename(path.with_name("first"))',
    'lookup._save(path, dict(row, id=json.loads(sys.argv[2])))',
  ].join('\n'), pin, JSON.stringify(id)], { cwd: root });
}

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
    return { async asResponse() {
      const response = await fetch(url, { method: body ? 'POST' : 'GET', body: JSON.stringify(body),
        headers: config.headers, signal: config.signal, ...config.fetchOptions });
      if (response.status === 409) {
        const { error } = await response.json();
        throw Object.assign(new Error(error.message), { status: response.status, code: error.code });
      }
      return response;
    } };
  }
  return { ...opts, _options: opts, buildURL: path => opts.baseURL + path + (opts.defaultQuery ? '?a=b' : ''),
    chat: { completions: {
      create: (body, config) => run('/chat/completions', undefined, config, body),
    } },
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
      return fixture.onGet?.(resource) ?? Response.json(resource);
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
  for (const field of ['user', 'prompt_cache_key']) {
    test('unexpected ' + field + ' cannot authorize a read or recreate the call, beta=' + beta, async t => {
      const f = setup(t, { beta });
      f.onCall = call => Response.json({ ...call, [field]: 'unrelated' });
      await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
      for (const name of ['claim', 'result', 'final', 'call-id']) {
        assert.ok(!existsSync(join(f.directory, name)));
      }
      f.onCall = null;
      const proof = await f.job().resume(f);
      assert.equal(proof.publication_revision, 792);
      assert.deepEqual(await f.job().resume({}), proof);
      assert.deepEqual(f.requests, ['call-create', 'call-lookup', 'answer-create']);
    });
  }

  test('proof only neither repairs a pin nor sends a GET, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onAnswer = data => data.slice(0, 4).join('');
    await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
    const pin = join(f.directory, 'answer-id');
    await assert.rejects(f.job().resume(), hasCode('lookup_no_proof'));
    renameSync(pin, join(f.directory, 'saved-pin'));
    await assert.rejects(f.job().resume({ capabilities: null }), hasCode('lookup_no_proof'));
    assert.ok(!existsSync(pin));
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    const proof = await f.job().resume(f);
    assert.deepEqual(await f.job().resume({}), proof);
    assert.deepEqual(await f.job().resume(), proof);
    assert.deepEqual(await f.job().resume({ capabilities: null }), proof);
    await assert.rejects(f.job({ tenant: 'other' }).resume({}), hasCode('lookup_invalid'));
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('rotated call stops before claiming a read, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const key = f.client.apiKey;
    f.onCall = () => { f.client.apiKey = 'changed'; };
    await assert.rejects(f.job().start(f), /scope changed/);
    assert.ok(!existsSync(join(f.directory, 'claim')));
    f.onCall = null;
    f.client.apiKey = key;
    assert.equal((await f.job().resume(f)).publication_revision, 792);
    assert.deepEqual(f.requests, ['call-create', 'call-lookup', 'answer-create']);
  });

  test('rotated EOF cannot publish or hand off a proof, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const original = f.client.project;
    f.onAnswer = data => new ReadableStream({
      pull(controller) {
        if (data.length) controller.enqueue(Buffer.from(data.shift()));
        else {
          f.client.project = 'changed';
          controller.close();
        }
      },
    }, { highWaterMark: 0 });
    await assert.rejects(f.job().start(f), /scope changed/);
    assert.ok(existsSync(join(f.directory, 'answer-id')));
    assert.ok(!existsSync(join(f.directory, 'final')));
    f.client.project = original;
    const proof = await f.job().resume(f);
    const cached = f.job().resume(f);
    f.client.project = 'changed';
    await assert.rejects(cached, /scope changed/);
    f.client.project = original;
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('structured answer with a late error requires a single GET, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onAnswer = data => data.join('') + 'data: [DONE]\n\n: ping\n\n' +
      'event: error\ndata: {"type":"error","message":"private note"}\n\n';
    await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    assert.ok(!existsSync(join(f.directory, 'final')));
    const saved = readFileSync(join(f.directory, 'result'));
    const proof = await f.job().resume(f);
    assert.equal(proof.publication_revision, 792);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(readFileSync(join(f.directory, 'result')), saved);
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('late error cannot turn a failed terminal into a successful GET, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const end = f.frames.at(-1);
    end.type = 'response.failed';
    end.response = { ...end.response, status: 'failed', completed_at: null,
      error: { code: 'server_error', message: 'private note' } };
    f.onAnswer = data => data.join('') + 'data: {"error":{"message":"late","code":"error"}}\n\n';
    await assert.rejects(f.job().start(f), hasCode('lookup_remote'));
    assert.ok(!existsSync(join(f.directory, 'final')));
    const history = readFileSync(join(f.directory, 'answer-history'));
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    assert.deepEqual(readFileSync(join(f.directory, 'answer-history')), history);
    assert.ok(!existsSync(join(f.directory, 'final')));
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('missing first terminal output preserves the original lookup key, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onCall = call => Response.json({ ...call, status: 'cancelled', completed_at: null, output: null });
    await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
    for (const name of ['result', 'call-end', 'claim']) {
      assert.ok(!existsSync(join(f.directory, name)));
    }
    f.onCall = null;
    assert.equal((await f.job().resume(f)).publication_revision, 792);
    assert.deepEqual(f.requests, ['call-create', 'call-lookup', 'answer-create']);
  });

  test('first terminal without a call stays final, beta=' + beta, async t => {
    for (const denied of [true, false]) {
      const f = setup(t, { beta });
      const expected = denied ? 'lookup_refused' : 'lookup_no_call';
      f.onCall = call => Response.json(denied ? { ...call, output: [{
        type: 'message', role: 'assistant', status: 'completed', id: 'msg_denied',
        content: [{ type: 'refusal', refusal: 'private note' }],
      }] } : { ...call, status: 'cancelled', completed_at: null, output: [] });
      await assert.rejects(f.job().start(f), hasCode(expected));
      f.onCall = null;
      await assert.rejects(f.job().resume(f), hasCode(expected));
      assert.deepEqual(f.requests, ['call-create']);
      assert.ok(!existsSync(join(f.directory, 'claim')));
      assert.ok(!existsSync(join(f.directory, 'final')));
      assert.ok(!readFileSync(join(f.directory, 'result'), 'utf8').includes('private note'));
    }
  });

  test('cut at an answer event boundary stops before GET, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onAnswer = data => data.slice(0, 5).join('');
    await assert.rejects(f.job().start(f));
    const path = join(f.directory, 'answer-events');
    const prefix = readFileSync(path);
    const end = 32 + 36 + prefix.readUInt32BE(32);
    assert.ok(end < prefix.length);
    writeFileSync(path, prefix.subarray(0, end));
    await assert.rejects(f.job().resume(f), hasCode('lookup_unresolved'));
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    assert.ok(!existsSync(join(f.directory, 'final')));
    writeFileSync(path, prefix);
    assert.equal((await f.job().resume(f)).publication_revision, 792);
    writeFileSync(path, prefix.subarray(0, 32));
    await assert.rejects(f.job().resume(f), hasCode('lookup_unresolved'));
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('answer polling distinguishes an absent file from a null ID, beta=' + beta, async t => {
    const f = setup(t, { beta });
    f.onAnswer = data => data.slice(0, 2).join('');
    await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
    const pin = join(f.directory, 'answer-id');
    const original = readFileSync(pin);
    replacePollId(pin, null);
    const invalid = readFileSync(pin);
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    assert.deepEqual(readFileSync(pin), invalid);
    assert.ok(!existsSync(join(f.directory, 'final')));
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    renameSync(pin, join(f.directory, 'bad-pin'));
    const proof = await f.job().resume(f);
    assert.equal(proof.publication_revision, 792);
    assert.deepEqual(readFileSync(pin), original);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
  });

  test('offline release proof preserves the integer revision, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const proof = await f.job().start(f);
    const path = join(f.directory, 'final');
    execFileSync('python3', ['-IB', '-c', [
      'import sys; sys.path.insert(0, ".")',
      'from pathlib import Path',
      'from tools.examples import response_project_receipt as lookup',
      'path = Path(sys.argv[1]); row = lookup._load(path)',
      'path.rename(path.with_name("original-final"))',
      'row["answer"]["publication_revision"] = float(row["answer"]["publication_revision"])',
      'lookup._save(path, row)',
    ].join('\n'), path], { cwd: root });
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    renameSync(join(f.directory, 'original-final'), path);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
  });

  test('pending handoff checks identity after saving the ID, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const project = f.client.project;
    const pin = join(f.directory, 'call-id');
    Object.defineProperty(f.client, 'project', { configurable: true,
      get: () => existsSync(pin) ? 'changed' : project });
    f.onCall = call => Response.json({ ...call, status: 'queued', output: [], usage: null, completed_at: null });
    await assert.rejects(f.job().start(f), /scope changed/);
    assert.ok(existsSync(pin));
    assert.ok(!existsSync(join(f.directory, 'claim')));
    Object.defineProperty(f.client, 'project', { value: project, writable: true });
    assert.equal((await f.job().resume(f)).publication_revision, 792);
    assert.deepEqual(f.requests, ['call-create', 'call-get', 'answer-create']);
  });

  test('verified polling protects both turns across peer restarts, beta=' + beta, async t => {
    const f = setup(t, { beta });
    const pending = (row, status) => Response.json({...row, status, completed_at:null, usage:null, output:[]});
    f.onCall = row => pending(row, 'in_progress');
    await assert.rejects(f.job().start(f), e => e.name === 'ResponsePending');
    const history = () => readFileSync(join(f.directory, 'call-poll-history'));
    const initial = history();
    f.call.created_at++;
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    assert.deepEqual(history(), initial);
    assert.ok(!existsSync(join(f.directory, 'claim')));
    f.call.created_at--;
    f.onAnswer = data => data.slice(0, 2).join('');
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    f.onGet = row => pending(row, 'in_progress');
    await assert.rejects(f.job().resume(f), e => e.name === 'ResponsePending');
    f.onGet = row => pending(row, 'queued');
    await assert.rejects(f.job().resume(f), hasCode('lookup_invalid'));
    assert.ok(!existsSync(join(f.directory, 'final')));
    f.onGet = null;
    const proof = await f.job().resume(f);
    assert.equal(proof.publication_revision, 792);
    assert.deepEqual(await f.job().resume(), proof);
    assert.deepEqual(f.requests, ['call-create','call-get','call-get','answer-create',
      'answer-get','answer-get','answer-get']);
  });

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
    const pin = join(f.directory, 'call-id');
    const original = readFileSync(pin);
    replacePollId(pin, 'resp_other');
    await assert.rejects(f.job().resume(f), hasCode('lookup_unresolved'));
    writeFileSync(pin, original);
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
      await assert.rejects(f.job().resume(f), hasCode('lookup_busy'));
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
    'idempotency-key', 'Host', 'X-Stainless-Retry-Count'].map(k => ({ defaultHeaders: { [k]: 'other' } }));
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

if (sdk) for (const beta of [false, true]) {
  test('shared query changes during project lookup keep the original target, beta=' + beta, async t => {
    const defaultQuery = {};
    const f = setup(t, {beta, defaults:{defaultQuery}});
    const copy = f.client.withOptions.bind(f.client);
    let built = 0;
    f.client.withOptions = opts => {
      const sender = copy(opts);
      const build = sender.buildRequest.bind(sender);
      sender.buildRequest = async (...args) => {
        built++;
        defaultQuery.after = 'other';
        try {
          return await build(...args);
        } finally {
          delete defaultQuery.after;
        }
      };
      return sender;
    };
    const proof = await f.job().start(f);
    assert.equal(proof.publication_revision, 792);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    assert.equal(built, 2);
  });
}

test('recheck defaults added by the SDK copy before recording any intent', async t => {
  const f = setup(t);
  f.client.buildHeaders = () => {};
  f.client.withOptions = () => clientFor(() => assert.fail('unexpected request'),
    {defaultHeaders:{'x-stainless-retry-count':'7'}});
  await assert.rejects(f.job().start(f), /identity or routing header/);
  assert.equal(existsSync(f.directory), false);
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

const chatSample = JSON.parse(execFileSync('python3', ['-IB', '-c', [
  'import sys,json; sys.path.insert(0,".")',
  'from tools.examples.test_response_project_receipt import RecordedChat',
  'c=RecordedChat(); c.structured()',
  'print(json.dumps(dict(options=c.options, caps=c.caps, requests=c.requests, wire=c.wire)))',
].join('\n')], { cwd: root, maxBuffer: 2 << 20 }));

function chatSetup(t) {
  const temp = mkdtempSync(join(work, 'chat-js-'));
  t.after(() => rmSync(temp, { recursive: true }));
  const directory = join(temp, 'operation');
  const { options, caps, requests, wire } = structuredClone(chatSample);
  const log = [];
  const f = { directory, log, wire, settings: { capabilities: caps }, abort: new AbortController() };
  f.job = (changes, defaults) => {
    const client = clientFor(async (url, init) => {
      assert.equal(String(url), 'https://q4t.invalid/v1/chat/completions');
      assert.equal(init.redirect, 'error');
      assert.equal(init.method, 'POST');
      const headers = new Headers(init.headers);
      if (sdk) assert.equal(headers.get('x-stainless-retry-count'), '0');
      const body = JSON.parse(init.body);
      const name = (body.stream ? 'tool' : 'answer') + (body.q4t_replay_only ? '-lookup' : '-first');
      const key = headers.get('idempotency-key');
      assert.deepEqual(body, JSON.parse(requests[name].body));
      assert.ok(key.endsWith(body.stream ? '-call' : '-answer'));
      log.push([name, key]);
      const opts = { headers: { 'Content-Type': requests[name].headers['content-type'] } };
      const raw = wire[name];
      if (f.empty) return new Response(null, { status: f.empty });
      if (f.fault === 'rotate') client.apiKey = 'changed';
      if (f.fault === 'partial') return new Response(raw.slice(0, 20), opts);
      if (f.fault === 'conflict') return new Response(wire.missing, { status: 409 });
      if (f.fault === 'redirect') return new Response('', { status: 308, headers: { location: url } });
      if (f.fault === 'length') opts.headers['Content-Length'] = '3';
      if (f.fault === 'lost' && !body.stream) throw new Error('lost answer');
      if (f.fault === 'cut') {
        return new Response(new ReadableStream({
          start(controller) {
            controller.enqueue(Buffer.from(raw.split(/\r?\n\r?\n/)[0] + '\n\n'));
          },
          pull() { f.abort.abort(); },
        }), opts);
      }
      return new Response(raw, opts);
    }, defaults);
    return new ChatReleaseLookup(directory, client, { ...options, structured: true, ...changes });
  };
  return f;
}

test('Chat proof only preserves a pending history until explicit recovery', async t => {
  const f = chatSetup(t);
  const proof = await f.job().start(f.settings);
  const tip = join(f.directory, 'answer-tip');
  const pending = tip + '.next';
  renameSync(tip, pending);
  await assert.rejects(f.job().resume({}), hasCode('lookup_unresolved'));
  assert.ok(!existsSync(tip) && existsSync(pending));
  renameSync(join(f.directory, 'final'), join(f.directory, 'prior'));
  await assert.rejects(f.job().resume({ capabilities: null }), hasCode('lookup_no_proof'));
  assert.ok(!existsSync(tip) && existsSync(pending));
  assert.deepEqual(await f.job().resume(f.settings), proof);
  assert.deepEqual(await f.job().resume({}), proof);
  assert.deepEqual(f.log.map(([name]) => name), ['tool-first', 'answer-first', 'answer-lookup']);
});

test('Chat claimed tool stream must match before lookup and local reopening', async t => {
  const f = chatSetup(t);
  f.fault = 'lost';
  await assert.rejects(f.job().start(f.settings));
  f.fault = undefined;
  const path = join(f.directory, 'received');
  const original = join(f.directory, 'original');
  const other = f.wire['tool-lookup'].replace(/"id":"call_[^"]+"/, '"id":"call_other"');
  assert.notEqual(other, f.wire['tool-lookup']);
  for (const count of [2, 3]) {
    renameSync(path, original);
    execFileSync('python3', ['-IB', '-c', [
      'import sys; sys.path.insert(0, ".")',
      'from pathlib import Path',
      'from tools.examples import response_project_receipt as lookup',
      'op = Path(sys.argv[1])',
      'events = lookup._ChatEvents(op, lookup._load(op / "intent"))',
      'events.create()',
      'for line in sys.stdin.buffer.read().splitlines(keepends=True): events(line)',
    ].join('\n'), f.directory], { cwd: root, input: other });
    await assert.rejects(f.job().resume(f.settings), hasCode('lookup_invalid'));
    assert.equal(f.log.length, count);
    renameSync(original, path);
    assert.equal((await f.job().resume(f.settings)).publication_revision, 792);
  }
  assert.deepEqual(f.log.map(([name]) => name), ['tool-first', 'answer-first', 'answer-lookup']);
});

test('Chat first refusal and interrupted call remain local across restarts', async t => {
  for (const partial of [false, true]) {
    const f = chatSetup(t);
    const rows = f.wire['tool-lookup'].split('\r\n\r\n').slice(0, -2).map(s => JSON.parse(s.slice(6)));
    const choice = rows[1].choices[0];
    if (partial) choice.delta.tool_calls[0].function.arguments = '{';
    else choice.delta = { refusal: 'private note' };
    rows.at(-2).choices[0].finish_reason = partial ? 'length' : 'stop';
    f.wire['tool-first'] = rows.map(row => 'data: ' + JSON.stringify(row) + '\r\n\r\n').join('') + 'data: [DONE]\r\n\r\n';
    const code = hasCode(partial ? 'lookup_no_call' : 'lookup_refused');
    await assert.rejects(f.job().start(f.settings), code);
    await assert.rejects(f.job().resume({ capabilities: null }), code);
    assert.deepEqual(f.log.map(([name]) => name), ['tool-first']);
    assert.ok(!existsSync(join(f.directory, 'claim')));
    assert.ok(!existsSync(join(f.directory, 'final')));
    renameSync(join(f.directory, 'call-end'), join(f.directory, 'lost'));
    await assert.rejects(f.job().resume(f.settings), hasCode('lookup_unresolved'));
    assert.equal(f.log.length, 1);
  }
});

test('Chat detects a missing tool event before sending or reading', async t => {
  const f = chatSetup(t);
  f.wire['tool-first'] = f.wire['tool-first'].split('\r\n\r\n').slice(0, 2).join('\r\n\r\n') + '\r\n\r\n';
  await assert.rejects(f.job().start(f.settings));
  const path = join(f.directory, 'received');
  const prefix = readFileSync(path);
  const end = 32 + 36 + prefix.readUInt32BE(32);
  assert.ok(end < prefix.length);
  writeFileSync(path, prefix.subarray(0, end));
  await assert.rejects(f.job().resume(f.settings), hasCode('lookup_unresolved'));
  assert.equal(f.log.length, 1);
  assert.ok(!existsSync(join(f.directory, 'claim')));
  writeFileSync(path, prefix);
  assert.equal((await f.job().resume(f.settings)).publication_revision, 792);
  writeFileSync(path, prefix.subarray(0, 32));
  await assert.rejects(f.job().resume({}), hasCode('lookup_unresolved'));
  assert.deepEqual(f.log.map(([name]) => name), ['tool-first', 'tool-lookup', 'answer-first']);
});

test('Chat keeps one key per turn across lookup and local proof', async t => {
  const f = chatSetup(t);
  f.fault = 'partial';
  await assert.rejects(f.job().start(f.settings));
  assert.equal(readFileSync(join(f.directory, 'received')).length, 32);
  for (const changes of [{ structured: false }, { tenant: 'other' }]) {
    await assert.rejects(f.job(changes).resume(f.settings));
  }
  assert.equal(f.log.length, 1);
  f.fault = 'lost';
  await assert.rejects(f.job().resume(f.settings));
  assert.ok(existsSync(join(f.directory, 'result')));
  assert.ok(!existsSync(join(f.directory, 'final')));
  f.fault = undefined;
  const proof = await f.job().resume(f.settings);
  assert.equal(proof.publication_revision, 792);
  await assert.rejects(f.job({}, { apiKey: 'other' }).resume({}));
  assert.deepEqual(await f.job().resume({}), proof);
  assert.deepEqual(f.log.map(([n]) => n), ['tool-first', 'tool-lookup', 'answer-first', 'answer-lookup']);
  assert.equal(new Set(f.log.map(([, key]) => key)).size, 2);
});

test('Chat cancellation, bad length, conflict or key change cannot commit a tool', async t => {
  for (const fault of ['cut', 'length', 'conflict', 'rotate', 'redirect']) {
    const f = chatSetup(t);
    f.fault = fault;
    await assert.rejects(f.job().start({ ...f.settings, signal: f.abort.signal }),
      fault === 'cut' ? { name: 'AbortError' } : undefined);
    assert.ok(!existsSync(join(f.directory, 'claim')));
    assert.equal(f.log.length, 1);
    f.fault = undefined;
    assert.equal((await f.job().resume(f.settings)).publication_revision, 792);
    assert.deepEqual(f.log.map(([n]) => n), ['tool-first', 'tool-lookup', 'answer-first']);
  }
});

test('Chat rejects implicit SDK routing before writing an intent', async t => {
  const f = chatSetup(t);
  for (const opts of [{ project: 'other' }, { defaultQuery: { beta: 'true' } },
    { defaultHeaders: { 'IDEMPOTENCY-KEY': 'other' } }, { defaultHeaders: { 'x-stainless-retry-count': '7' } },
    { baseURL: 'https://q4t.invalid' }]) {
    await assert.rejects(f.job({}, opts).start(f.settings));
  }
  assert.ok(!existsSync(f.directory));
  assert.equal(f.log.length, 0);
});

test('Chat unresolved local read does not send an answer or repeat the tool', async t => {
  const f = chatSetup(t);
  f.fault = 'lost';
  await assert.rejects(f.job().start(f.settings));
  rmSync(join(f.directory, 'result'));
  await assert.rejects(f.job().resume(f.settings), hasCode('lookup_unresolved'));
  assert.deepEqual(f.log.map(([name]) => name), ['tool-first', 'answer-first']);
});

test('Chat lookup errors retain decisions and never expose private text', async t => {
  for (const fault of ['refused', 'mismatch', 'invalid']) {
    const f = chatSetup(t);
    const wire = JSON.parse(f.wire['answer-first']);
    const message = wire.choices[0].message;
    if (fault === 'mismatch') message.content = '{"publication_revision":793}';
    else Object.assign(message, { content: null, refusal: 'private note' });
    if (fault === 'invalid') wire.model = 'other';
    f.wire['answer-first'] = JSON.stringify(wire);
    await assert.rejects(f.job().start(f.settings), hasCode('lookup_' + fault));
    assert.deepEqual(f.log.map(([name]) => name), ['tool-first', 'answer-first']);
    if (fault !== 'invalid') {
      await assert.rejects(f.job().resume(f.settings), hasCode('lookup_unresolved'));
      assert.equal(f.log.at(-1)[0], 'answer-lookup');
    }
    assert.ok(!existsSync(join(f.directory, 'final')));
  }
  for (const unknown of ['private note', '__proto__', null, ['lookup_refused']]) {
    assert.ok(hasCode('lookup_failed')(new ReleaseLookupError(unknown)));
  }
});

test('SDK status errors retain their original code on Chat and Responses', async t => {
  const chat = chatSetup(t);
  chat.fault = 'conflict';
  await assert.rejects(chat.job().start(chat.settings), error => !(error instanceof ReleaseLookupError) &&
    error.status === 409 && error.code === 'stored_write_outcome_unknown');
  assert.equal(chat.log.length, 1);
  for (const beta of [false, true]) {
    const f = setup(t, { beta });
    f.onCall = () => Response.json({ error: { message: 'conflict', code: 'lookup_refused' } }, { status: 409 });
    await assert.rejects(f.job().start(f), error => !(error instanceof ReleaseLookupError) &&
      error.status === 409 && error.code === 'lookup_refused');
    assert.deepEqual(f.requests, ['call-create']);
  }
});

test('In-band errors cannot supply a local lookup code or error text', async t => {
  const error = { code: 'lookup_refused', message: 'private note' };
  const chat = chatSetup(t);
  chat.wire['tool-first'] = 'data: ' + JSON.stringify({ error }) + '\n\n';
  await assert.rejects(chat.job().start(chat.settings), hasCode('lookup_remote'));
  assert.equal(chat.log.length, 1);
  assert.ok(!existsSync(join(chat.directory, 'claim')));
  assert.equal((await chat.job().resume(chat.settings)).publication_revision, 792);
  assert.deepEqual(chat.log.map(([name]) => name), ['tool-first', 'tool-lookup', 'answer-first']);
  assert.equal(chat.log[0][1], chat.log[1][1]);
  for (const beta of [false, true]) {
    const f = setup(t, { beta });
    const event = { type: 'error', sequence_number: 0, ...error };
    f.onAnswer = () => 'event: error\ndata: ' + JSON.stringify(event) + '\n\n';
    await assert.rejects(f.job().start(f), hasCode('lookup_remote'));
    assert.deepEqual(f.requests, ['call-create', 'answer-create']);
    assert.ok(!existsSync(join(f.directory, 'final')));
  }
});

test('Legacy errors use the checked prefix or the original answer key on reopen', async t => {
  for (const cut of [0, 5, 9]) {
    const f = setup(t, { beta: cut !== 0 });
    const fault = 'event: message\r\ndata: {"\\u0065rror":\r\ndata: ' +
      '{"message":"private note","code":"lookup_refused"},"response_id":"resp_untrusted"}\r\n\r\n';
    f.onAnswer = data => data.slice(0, cut).join('') + fault;
    await assert.rejects(f.job().start(f), hasCode('lookup_remote'));
    assert.equal(existsSync(join(f.directory, 'answer-id')), cut !== 0);
    assert.ok(!existsSync(join(f.directory, 'final')));
    const saved = readFileSync(join(f.directory, 'result'));
    f.onAnswer = null;
    const proof = await f.job().resume(f);
    assert.equal(proof.response_id, f.answer.id);
    assert.deepEqual(await f.job().resume(f), proof);
    assert.deepEqual(readFileSync(join(f.directory, 'result')), saved);
    assert.deepEqual(f.requests, ['call-create', 'answer-create', cut ? 'answer-get' : 'answer-lookup']);
  }
  const f = setup(t);
  f.onAnswer = () => 'data: {"error":{"message":"private note","code":true}}\n\n';
  await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
  assert.ok(!existsSync(join(f.directory, 'final')));
});

test('Damaged intent and empty 200 or 204 are invalid without a second send', async t => {
  for (const status of [200, 204]) {
    for (const mode of ['chat', 'ordinary', 'beta']) {
      const chat = mode === 'chat';
      const f = chat ? chatSetup(t) : setup(t, { beta: mode === 'beta' });
      if (chat) f.empty = status;
      else f.onCall = () => new Response(null, { status });
      await assert.rejects(f.job().start(chat ? f.settings : f), hasCode('lookup_invalid'));
      const path = join(f.directory, 'intent');
      const original = readFileSync(path, 'utf8');
      const changed = original.replace(/"sha256":"[a-f0-9]{64}"/, '"sha256":"' + '0'.repeat(64) + '"');
      assert.notEqual(original, changed);
      writeFileSync(path, changed);
      await assert.rejects(f.job().resume(chat ? f.settings : f), hasCode('lookup_invalid'));
      assert.equal((chat ? f.log : f.requests).length, 1);
      assert.ok(!existsSync(join(f.directory, 'claim')));
    }
  }
});

for (const beta of [false, true]) {
  test('Responses lookup errors after an interrupted answer, beta=' + beta, async t => {
    for (const fault of ['refused', 'mismatch', 'invalid']) {
      const f = setup(t, { beta });
      f.onAnswer = frames => frames.slice(0, 2).join('');
      await assert.rejects(f.job().start(f), hasCode('lookup_invalid'));
      if (fault === 'mismatch') {
        f.answer.output[0].content[0].text = '{"publication_revision":793}';
      } else {
        f.answer.output.unshift({ type: 'message', id: 'msg_note', role: 'assistant', status: 'completed',
          phase: 'commentary', content: [{ type: 'refusal', refusal: 'private note' }] });
        if (fault === 'invalid') f.answer.model = 'other';
      }
      await assert.rejects(f.job().resume(f), hasCode('lookup_' + fault));
      assert.deepEqual(f.requests, ['call-create', 'answer-create', 'answer-get']);
      assert.ok(!existsSync(join(f.directory, 'final')));
    }
  });
}
