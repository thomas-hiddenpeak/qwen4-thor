// Pinned SDK contracts using Fetch fixtures and recorded replies over loopback.
import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { once } from 'node:events';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { fileURLToPath } from 'node:url';
import { test } from 'node:test';
import { gunzipSync } from 'node:zlib';
import { loadSdk } from '../../serve_protocol/sdk.mjs';
import { validateRead } from './project_profile.mjs';
import { ChatClient, restoreStoredMessages, MAX_EVENT_BYTES, MAX_RESPONSE_BYTES, ProtocolError, RemoteError, parseJson, parseJsonWire, parseSseWire,
  validateToolSelection, prepareToolCalls, appendToolResults, appendToolErrors, appendFinal, makeRequest, validateCapabilities,
  ExactJsonNumber, parseCompletion, stringifyJson, withJsonSchema } from './chat_client.mjs';

const { OpenAI } = loadSdk(process.env.Q4T_NODE_SDK_DIR, process.env.Q4T_NODE_SDK_VERSION);
const MODEL = 'qwen3.8-flash-next', ID = 'js-unit', HEX = 'a'.repeat(64);
const WAV = 'UklGRjgAAABXQVZFZm10IBAAAAABAAEAgD4AAIA+AAABAAgAZGF0YRQAAACAgICAgICAgICAgICAgICAgICAgA==', MP3_HEADER = '//OYxAAhgG6oP08A';
const COUNTS = { prompt_tokens: 10, completion_tokens: 2, total_tokens: 12 };
const request = stream => makeRequest([{ role: 'user', content: 'q' }], {
  stream, request_id: ID, cancel_token: HEX, max_completion_tokens: 128 });
function readRequest(stream, legacy = false, type = 'function') {
  const read = { name: 'read' };
  return { ...request(stream), ...(legacy ? { functions: [read] } : { tools: [{ type, [type]: read }] }) };
}
function event(delta, finish = null) {
  return { id: ID, model: MODEL, object: 'chat.completion.chunk', created: 42,
    choices: [{ index: 0, delta, finish_reason: finish, logprobs: null }], usage: null };
}
function streamEvents() {
  return [event({ role: 'assistant', content: '' }), event({ content: '中文710003' }),
    event({}, 'stop'), { id: ID, model: MODEL, object: 'chat.completion.chunk', created: 42,
      choices: [], usage: COUNTS }];
}
function encode(events, done = true) {
  return Buffer.from(': keep-alive\r\n\r\n' + events.map(e => 'data: ' + JSON.stringify(e) + '\r\n\r\n').join('') +
    (done ? 'data: [DONE]\r\n\r\n' : ''));
}
function jsonResponse(message = { role: 'assistant', content: '中文710003' }, finish = 'stop') {
  return { id: ID, model: MODEL, created: 42, object: 'chat.completion', usage: COUNTS,
    choices: [{ index: 0, message, finish_reason: finish, logprobs: null }] };
}
function storedTrace() {
  const path = new URL('../../../docs/evidence/serve-chat-mixed-history-20261212/http.json.gz', import.meta.url);
  const rows = JSON.parse(gunzipSync(readFileSync(path)));
  return { id: rows[3].path.split('/')[4], pages: rows.slice(3, 5).map(r => JSON.parse(r.body)),
    source: rows[1].request.messages };
}

test('stored Chat recovers exact input, including interleaved refusal and completed tool call', async () => {
  const { id, pages, source } = storedTrace();
  const original = structuredClone(pages);
  const history = restoreStoredMessages(id, pages, { expectedCount: 6 });
  assert.deepEqual(makeRequest(history).messages, source);
  history[3].tool_calls[0].id = 'edited';
  assert.deepEqual(pages, original);
  const urls = [];
  const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/api/v1', apiKey: 'fixture',
    fetchImpl: async (url, init) => {
      const i = urls.length;
      urls.push(url);
      assert.equal(init.method, 'GET');
      assert.equal(new Headers(init.headers).get('Authorization'), 'Bearer fixture');
      const path = new URL(url);
      assert.equal(path.pathname, '/api/v1/chat/completions/' + id + '/messages');
      assert.deepEqual(Object.fromEntries(path.searchParams), { order: 'asc', limit: '7',
        ...(i ? { after: pages[0].last_id } : {}) });
      return Response.json(pages[i]);
    } });
  assert.deepEqual(await api.storedMessages(id, { pageSize: 7 }), source);
  assert.equal(urls.length, 2);
});

test('keep the original transport and path prefix for this turn only', async () => {
  const {id, pages, source} = storedTrace();
  const seen = [], tag = 'a'.repeat(32);
  const api = new ChatClient(OpenAI, {baseURL:'https://q4t.invalid/one/v1', apiKey:'fixture',
    fetchImpl:async url => {
      const i = seen.length;
      seen.push(new URL(url).pathname);
      api.baseURL = 'https://q4t.invalid/two/v1';
      api.fetchImpl = async () => { throw new Error('other transport'); };
      return Response.json(i ? pages[i-1] : {...jsonResponse(),id}, {headers:{'X-Q4T-Chat-History':tag}});
    }});
  const turn = await api.storedTurn(id,{...request(true),request_id:id,store:true,messages:source});
  assert.deepEqual(turn.messages,source);
  assert.equal(seen.length,3);
  assert.ok(seen.every(p=>p.startsWith('/one/v1/')));
  assert.equal(api.baseURL,'https://q4t.invalid/two/v1');
});

test('stop before Fetch if SDK headers change between message pages', async () => {
  const {id,pages} = storedTrace();
  const prior = process.env.OPENAI_ORG_ID;
  let sent = 0;
  try {
    process.env.OPENAI_ORG_ID = 'first';
    const api = new ChatClient(OpenAI,{apiKey:'fixture',fetchImpl:async () => {
      process.env.OPENAI_ORG_ID = 'second';
      return Response.json(pages[sent++]);
    }});
    await assert.rejects(api.storedMessages(id),/stored Chat request headers changed/);
    assert.equal(sent,1);
  } finally {
    if (prior === undefined) delete process.env.OPENAI_ORG_ID;
    else process.env.OPENAI_ORG_ID = prior;
  }
});

test('storedTurn checks the detail identity before delivering any messages', async () => {
  const { id, pages, source } = storedTrace(), a = '0'.repeat(32), b = 'b'.repeat(32);
  const input = { ...request(true), request_id: id, store: true, messages: source };
  for (const [expectedHistoryId, tags, ok] of [
    [undefined, [a, a, a], true], [a, [a, a, a], true], [undefined, [undefined], false],
    [a, [b], false], [undefined, [a, undefined], false], [a, [a, b], false], [a, [a, a, b], false],
  ]) {
    const paths = [];
    const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
      fetchImpl: async (url, init) => {
        const i = paths.length;
        paths.push([init.method, new URL(url).searchParams.get('q4t_history_id')]);
        return Response.json(i ? pages[i - 1] : { ...jsonResponse(), id }, {
          headers: tags[i] ? { 'X-Q4T-Chat-History': tags[i] } : {} });
      } });
    const partial = { ...input };
    delete partial.messages;
    await assert.rejects(api.storedTurn(id, partial, { expectedCount: source.length }),
      /original input or history ID/);
    assert.equal(paths.length, 0);
    const turn = api.storedTurn(id, expectedHistoryId ? partial : input, { expectedHistoryId });
    if (ok) {
      const { completion, messages, historyId } = await turn;
      assert.equal(completion.message.content, '中文710003');
      assert.equal(historyId, a);
      assert.deepEqual(messages, source);
    } else await assert.rejects(turn, /stored Chat history/);
    assert.deepEqual(paths, tags.map((_, i) => ['GET', i || expectedHistoryId ? a : null]));
    for (const options of [{ expectedHistoryId: 'bad' }, { pageSize: 0 }, { expectedCount: false }])
      await assert.rejects(api.storedTurn(id, input, options), ProtocolError);
    assert.equal(paths.length, tags.length);
  }
});

test('storedTurn distinguishes missing original content from explicit null before GET', async () => {
  let calls = 0;
  const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
    fetchImpl: async () => { calls++; throw new Error('unexpected GET'); } });
  const legacy = { role: 'assistant', function_call: { name: 'read', arguments: '{}' } };
  const bodies = [{}, { reasoning: 'r' }, { reasoning_content: 'r', refusal: null },
    { tool_calls: [], audio: null, function_call: null }, { tool_calls: null }]
    .map(fields => [{ role: 'assistant', ...fields }]);
  bodies.push([legacy, { role: 'function', name: 'read' }]);
  for (const role of ['user', 'system', 'developer', 'tool']) {
    bodies.push([{ role }], [{ role, content: null }]);
  }
  for (const messages of bodies) {
    const original = structuredClone(messages);
    await assert.rejects(api.storedTurn(ID, { ...request(false), store: true, messages },
      { expectedHistoryId: 'a'.repeat(32) }), /stored Chat input content/);
    assert.deepEqual(messages, original);
  }
  assert.equal(calls, 0);
});

test('storedTurn checks input identity and exact arguments before returning the answer', async () => {
  const { id, pages, source } = storedTrace();
  const input = { ...request(true), request_id: id, store: true };
  delete input.messages;
  const first = pages[0].data[0], prompt = first.content;
  const single = { ...pages[0], data: [first], last_id: first.id, has_more: false };
  let calls = 0;
  const read = (parts, fields, mutate, options) => {
    const replies = [{ ...jsonResponse(), id }, ...parts];
    const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
      fetchImpl: async () => {
        calls++;
        mutate?.();
        return new Response(stringifyJson(replies.shift()), {
          headers: { 'Content-Type': 'application/json', 'X-Q4T-Chat-History': 'a'.repeat(32) } });
      } });
    const base = Object.hasOwn(fields, 'prompt') ? { model: MODEL, store: true, request_id: id } : input;
    return api.storedTurn(id, { ...base, ...fields }, options);
  };
  for (const fields of [{ messages: source, prompt }, { prompt: null }, { messages: null },
    { messages: [] }, { messages: [null] }]) await assert.rejects(read([], fields), ProtocolError);
  await assert.rejects(read([], { messages: source }, undefined, { expectedCount: 1 }), ProtocolError);
  assert.equal(calls, 0);
  assert.deepEqual((await read([single], { prompt })).messages, source.slice(0, 1));
  await assert.rejects(read([single], { prompt: 'wrong' }), /input mismatch/);
  await assert.rejects(read([single], { messages: source }), /incomplete/);

  const messages = structuredClone(source);
  messages[0].name = messages[1].refusal = null;
  delete messages[3].content;
  const saved = structuredClone(messages);
  assert.deepEqual((await read(pages, { messages })).messages, source);
  assert.deepEqual(messages, saved);
  for (const change of [{ tool_calls: null }, { reasoning: 'R', reasoning_content: null },
    { reasoning_content: 'R', reasoning: null }]) {
    const wire = structuredClone(pages), exact = structuredClone(source);
    Object.assign(wire[0].data[1], change);
    Object.assign(exact[1], change);
    const normalized = structuredClone(exact);
    for (const [key, value] of Object.entries(change)) if (value === null) delete normalized[1][key];
    assert.deepEqual((await read(wire, { messages: exact })).messages, normalized);
    await assert.rejects(read(wire, { messages: normalized }), /input mismatch/);
    await assert.rejects(read(pages, { messages: exact }), /input mismatch/);
  }
  const before = calls;
  const audio = { id: 'audio_example', expires_at: 42, data: 'AQ==', transcript: 'hi' };
  await assert.rejects(read([], { messages: [{ role: 'assistant', audio }] }), /audio reference/);
  assert.equal(calls, before);
  messages[4].content = 'different result';
  await assert.rejects(read(pages, { messages }, () => { messages[4].content = source[4].content; }),
    /input mismatch/);

  const args = { n: 9007199254740993n, flag: true, d: new ExactJsonNumber('0.30000000000000001') };
  pages[1].data[1].tool_calls[0].function.arguments = args;
  const fn = messages[3].tool_calls[0].function;
  fn.arguments = { flag: true, d: new ExactJsonNumber('30000000000000001e-17'), n: args.n };
  await read(pages, { messages });
  for (const change of [{ n: 9007199254740992n }, { flag: 1 }, { d: 0.3 }]) {
    fn.arguments = { ...args, ...change };
    await assert.rejects(read(pages, { messages }), /input mismatch/);
  }
});

test('stored Chat detects same-ID recreation and missing or ambiguous page tags', async () => {
  const { id, pages, source } = storedTrace(), a = 'a'.repeat(32);
  for (const [tags, strict, ok] of [
    [[a, a], true, true], [[], false, true], [[], true, false], [[a, 'b'.repeat(32)], false, false],
    [[a], false, false], [[undefined, a], false, false], [[a, a + ', ' + a], false, false],
    [[a.toUpperCase()], false, false], [[''], false, false],
  ]) {
    let i = 0;
    const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
      fetchImpl: async () => {
        const tag = tags[i];
        return Response.json(pages[i++], { headers: tag === undefined ? {} : { 'X-Q4T-Chat-History': tag } });
      } });
    const result = api.storedMessages(id, { requireHistoryId: strict });
    if (ok) assert.deepEqual(await result, source);
    else await assert.rejects(result, /stored Chat history/);
  }
});

test('stored Chat shrinks only the refused page between a tool call and its result', async () => {
  const { id, pages, source } = storedTrace();
  const rows = pages.flatMap(page => page.data), calls = [];
  const api = new ChatClient(OpenAI, { baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture',
    fetchImpl: async (url, init) => {
      assert.equal(init.method, 'GET');
      const query = new URL(url).searchParams;
      calls.push([Number(query.get('limit')), query.get('after')]);
      if (calls.length === 2)
        return Response.json({ error: { code: 'chat_page_memory_exhausted' } }, { status: 503 });
      const data = calls.length === 1 ? rows.slice(0, 4) : [rows[calls.length + 1]];
      return Response.json({ object: 'list', data, first_id: data[0].id,
        last_id: data.at(-1).id, has_more: calls.length < 4 });
    } });
  assert.deepEqual(await api.storedMessages(id, {
    pageSize: 4, expectedCount: 6, shrinkOnPressure: true,
  }), source);
  assert.deepEqual(calls, [[4, null], [4, rows[3].id], [1, rows[3].id], [1, rows[4].id]]);
});

test('stored media checks sources and cache markers before replay', () => {
  const { id, pages } = storedTrace();
  const item = pages[0].first_id;
  const restore = part => {
    const row = { id: item, role: 'user', content: null, content_parts: [part] };
    const page = { object: 'list', first_id: item, last_id: item, data: [row], has_more: false };
    assert.deepEqual(restoreStoredMessages(id, [page]), [{ role: 'user', content: [part] }]);
  };
  const marker = { mode: 'explicit', ttl: '12h' };
  const audio = { type: 'input_audio', input_audio: { data: WAV, format: 'wav' } };
  restore({ ...audio, prompt_cache_breakpoint: marker });
  const prefix = Buffer.from('494433040010000000015833444904001000000001', 'hex');
  const mpeg = Buffer.from(MP3_HEADER, 'base64');
  const replay = (...chunks) => restore({ type: 'input_audio',
    input_audio: { format: 'mp3', data: Buffer.concat(chunks).toString('base64') } });
  replay(prefix, mpeg);
  for (const chunks of [[prefix], [prefix, Buffer.from('fLaCabcdefghijk')],
    [prefix, Buffer.from('fff16270163ffc01484006f9', 'hex')],
    [prefix.subarray(0, -1), Buffer.from('0'), mpeg], [Buffer.from('ID3'), Buffer.alloc(9)]])
    assert.throws(() => replay(...chunks), ProtocolError);
  restore({ type: 'file', file: { file_id: 'f-1', filename: '资料.pdf' } });
  restore({ type: 'file', file: { file_data: 'data:application/pdf;base64,AAA=' } });
  for (const file of [{}, { file_id: 'f', file_data: 'AQ==' }, { file_id: 'f', filename: '中'.repeat(342) },
    { file_id: 'f/1' }, { file_data: 'AAB=' }, { file_data: 'data:x,AQ==' },
    { file_data: 'data:application/pdf;base64,' }, { filename: 'a.pdf', file_data: 'UEsDBA==' }])
    assert.throws(() => restore({ type: 'file', file }), ProtocolError);
  for (const input_audio of [{ format: 'ogg', data: WAV }, { format: 'mp3', data: 'AB==' },
    { format: 'wav', data: WAV, extra: null }, { format: 'wav', data: 'AQ==' },
    { format: 'wav', data: MP3_HEADER }, { format: 'mp3', data: WAV },
    { format: 'wav', data: WAV.slice(0, -4) }, { format: 'mp3', data: '//EAAAAAAAAAAAAA' }])
    assert.throws(() => restore({ type: 'input_audio', input_audio }), ProtocolError);
  for (const bad of [null, {}, { ...marker, ttl: null }, { ...marker, mode: 'implicit' }])
    assert.throws(() => restore({ ...audio, prompt_cache_breakpoint: bad }), ProtocolError);
});

test('stored files and explicit images share expansion slots across pages', () => {
  const { id, pages } = storedTrace();
  const file = { type: 'file', file: { file_data: 'JVBERi0=' } };
  const image = { type: 'image_url', image_url: { url: 'https://example.invalid/image.png' } };
  for (const page of pages) page.data = page.data.map(row => ({
    id: row.id, role: 'user', content: null, content_parts: [file],
  }));
  const rows = pages.flatMap(page => page.data);
  rows[0].content_parts = Array(32 - rows.length).fill(file);
  rows.at(-1).content_parts.push(image);
  assert.equal(restoreStoredMessages(id, pages).length, rows.length);
  rows.at(-1).content_parts.push(file);
  assert.throws(() => restoreStoredMessages(id, pages), /too many stored file sources/);
});

test('visual limit counts sources across pages instead of projected frames', () => {
  const { id, pages } = storedTrace();
  const url = 'data:image/png;base64,AQ==';
  const image = { type: 'image_url', image_url: { url } };
  const audio = { type: 'input_audio', input_audio: { data: MP3_HEADER, format: 'mp3' } };
  for (const page of pages) page.data = page.data.map(row => ({
    id: row.id, role: 'user', content: null, content_parts: [image, audio],
  }));
  const last = pages.at(-1).data.at(-1);
  const clip = { video_frames: Array(32).fill(url) };
  last.original_content_parts = [image, audio, image, clip];
  last.content_parts.push(...Array(33).fill(image));
  assert.deepEqual(restoreStoredMessages(id, pages).at(-1).content, last.original_content_parts);
  last.original_content_parts.push(image);
  last.content_parts.push(image);
  assert.throws(() => restoreStoredMessages(id, pages), e => e instanceof ProtocolError && e.message === 'too many stored visual items');
});

test('stored video keeps exact times and checks raw frames', () => {
  const { id, pages } = storedTrace();
  const item = pages[0].first_id;
  const still = { type: 'image_url', image_url: { url: 'YQ==' } };
  const clip = { video_frames: ['YQ==', 'YQ=='] };
  const row = { id: item, role: 'user', content: null, content_parts: [still, still],
    original_content_parts: [clip] };
  const page = { object: 'list', first_id: item, last_id: item, data: [row], has_more: false };
  const restore = () => restoreStoredMessages(id, [page])[0].content;
  for (const times of [[new ExactJsonNumber('5e-324'), 86400], [0, new ExactJsonNumber('86399.999999999999')]]) {
    clip.video_timestamps = times;
    assert.deepEqual(restore(), [clip]);
  }
  for (const times of [[0, new ExactJsonNumber('86400.000000000001')], [new ExactJsonNumber('1e-600'), 1],
    [new ExactJsonNumber('-1e-600'), 1], [1, new ExactJsonNumber('1.00000000000000001')]]) {
    clip.video_timestamps = times;
    assert.throws(restore, ProtocolError);
  }
  delete clip.video_timestamps;
  const raw = 'UklGRg==';
  const webp = { type: 'image_url', image_url: { url: 'data:image/webp;base64,' + raw } };
  clip.video_frames[1] = raw;
  row.content_parts[1] = webp;
  assert.throws(restore, ProtocolError);
  row.original_content_parts = [{ image_url: raw }];
  row.content_parts = [webp];
  assert.deepEqual(restore(), [{ image_url: raw }]);
});

test('stored images and video frames have distinct source formats', () => {
  const { id, pages } = storedTrace();
  const item = pages[0].first_id;
  const restore = (url, frame = false) => {
    const part = { type: 'image_url', image_url: { url } };
    const row = { id: item, role: 'user', content: null, content_parts: [part] };
    if (frame) {
      row.original_content_parts = [{ video_frames: [url, url] }];
      row.content_parts.push(part);
    }
    const page = { object: 'list', first_id: item, last_id: item, data: [row], has_more: false };
    return restoreStoredMessages(id, [page]);
  };
  const limit = 'https://a/' + '界'.repeat(2727) + 'z';
  for (const url of ['https://example.invalid/a@b', limit, 'data:image/webp;base64,AA==']) {
    assert.equal(restore(url)[0].content[0].image_url.url, url);
    assert.throws(() => restore(url, true), ProtocolError);
  }
  for (const url of ['https://user@host', 'https:///empty', 'http://host/a b', 'http://host/a\\b',
    limit + 'z', 'data:image/png;base64,', 'data:image/png;base64,AB==',
    'data:image/svg+xml;base64,AA==', 'AAB=', 'file:///bad'])
    assert.throws(() => restore(url), ProtocolError);
});

test('stored argument limits keep identified errors only', () => {
  const { id, pages } = storedTrace();
  const fn = { name: 'read', arguments: '{"x":' + '['.repeat(64) + ']'.repeat(64) + '}' };
  function restore(call, link = {}) {
    const messages = [{ role: 'assistant', content: null, tool_calls: [call] },
      { role: 'tool', content: 'rejected', ...link }];
    const split = messages.map((msg, i) => {
      const key = pages[0].data[i].id;
      return { object: 'list', first_id: key, last_id: key, has_more: i === 0,
        data: [{ ...msg, id: key, content_parts: null }] };
    });
    assert.deepEqual(restoreStoredMessages(id, split), messages);
  }
  restore({ type: 'function', id: 'a', function: fn }, { tool_call_id: 'a' });
  for (const call of [fn, { type: 'function', function: fn }])
    assert.throws(() => restore(call), ProtocolError);
});

test('offline history restores the measured page', () => {
  const { id, pages, source } = storedTrace();
  const rows = pages[1].data, refresh = structuredClone(rows);
  refresh[2].content = 'later';
  let reads = 0;
  pages[1] = { ...pages[1], get data() { return ++reads === 1 ? rows : refresh; } };
  assert.deepEqual(restoreStoredMessages(id, pages), source);
  assert.equal(reads, 1);
  reads = 0;
  rows[2].tool_call_id = 'wrong';
  assert.throws(() => restoreStoredMessages(id, pages), ProtocolError);
  assert.equal(reads, 1);
});

test('audio limit spans stored pages', () => {
  const { id, pages } = storedTrace();
  const audio = { type: 'input_audio', input_audio: { data: MP3_HEADER, format: 'mp3' } };
  for (const page of pages) page.data = page.data.map(row => ({
    id: row.id, role: 'user', content: null, content_parts: [audio],
  }));
  const last = pages.at(-1).data.at(-1).content_parts;
  last.push(audio, audio);
  assert.equal(restoreStoredMessages(id, pages).length, 6);
  last.push(audio);
  assert.throws(() => restoreStoredMessages(id, pages), ProtocolError);
});

test('stored Chat rejects reordered or incomplete pages and unrelated tool results', () => {
  const { id, pages } = storedTrace();
  const read = (data, options) => restoreStoredMessages(id, data, options);
  for (const invalid of [[], [pages[0]], pages.toReversed(), [...pages, ...pages], [pages[0], ...pages],
    [{ ...pages[0], first_id: 'foreign' }, pages[1]]]) assert.throws(() => read(invalid), ProtocolError);
  assert.throws(() => restoreStoredMessages('another', pages), ProtocolError);
  assert.throws(() => read([{ ...pages[0], has_more: false }], { expectedCount: 6 }), ProtocolError);
  for (const [page, index, edit] of [[1, 2, { tool_call_id: 'orphan' }], [0, 1, { content: 'changed' }],
    [0, 1, { name: 7 }], [0, 1, { reasoning: 'x', reasoning_content: 'y' }]]) {
    const changed = structuredClone(pages);
    Object.assign(changed[page].data[index], edit);
    assert.throws(() => read(changed), ProtocolError);
  }
});

test('stored Chat failures and cancellation never return a partial page or retry', async () => {
  const { id, pages } = storedTrace();
  const body = JSON.stringify(pages[0]);
  let attempts = 0;
  const api = new ChatClient(OpenAI, { fetchImpl: async () => {
    if (++attempts === 1) return Response.json(pages[0]);
    return Response.json({ error: { message: 'gone' } }, { status: 404 });
  } });
  for (const [key, options] of [['../x', {}], [id, { pageSize: false }], [id, { expectedCount: 4097 }]])
    await assert.rejects(api.storedMessages(key, options), ProtocolError);
  await assert.rejects(api.storedMessages(id, { signal: AbortSignal.abort() }));
  assert.equal(attempts, 0);
  await assert.rejects(api.storedMessages(id), { status: 404 });
  assert.equal(attempts, 2);
  for (const reply of [Response.json(pages[0], { status: 201 }), new Response(body),
    new Response('{"has_more":false,' + body.slice(1), { headers: { 'content-type': 'application/json' } })]) {
    const wrong = new ChatClient(OpenAI, { fetchImpl: async () => reply });
    await assert.rejects(wrong.storedMessages(id), ProtocolError);
  }
});

test('saved audio verifies exact expiry before projecting the ID', () => {
  const audio = {id:'audio_one',data:'AQ==',transcript:'hi'};
  const messages = [{role:'assistant',content:null,audio}];
  for (const expiry of [42n,new ExactJsonNumber('420e-1'),Number.MAX_SAFE_INTEGER]) {
    audio.expires_at = expiry;
    assert.deepEqual(makeRequest(messages).messages[0].audio,{id:audio.id});
    assert.equal(audio.expires_at,expiry);
  }
  for (const token of ['0','1e-400','42.00000000000000001','9007199254740992']) {
    audio.expires_at = new ExactJsonNumber(token);
    assert.throws(() => makeRequest(messages), /audio expiry/);
  }
});

test('exact integer citation tokens retain their spelling in saved input', () => {
  const citation = {url:'x:doc', title:'', start_index:1n, end_index:new ExactJsonNumber('20e-1')};
  const messages = [{role:'assistant', content:'北🌱', annotations:[{type:'url_citation',url_citation:citation}]}];
  const original = stringifyJson(messages);
  assert.equal(stringifyJson(makeRequest(messages).messages), original);
  assert.equal(citation.start_index, 1n);
  assert.equal(citation.end_index.lexeme, '20e-1');
  for (const token of ['0e2147483647','-0e-2147483648']) {
    citation.start_index = new ExactJsonNumber(token);
    assert.equal(stringifyJson(makeRequest(messages).messages), stringifyJson(messages));
  }
  for (const token of ['1.00000000000000001','1e-400','-1e-400','3.0','9007199254740993',
    '0e2147483648','-0e-2147483649']) {
    citation.start_index = new ExactJsonNumber(token);
    assert.throws(() => makeRequest(messages), /citation offsets/);
  }
});

test('historical citations use request capacity while JSON and split SSE keep the generation bound', () => {
  const { id, pages, source } = storedTrace();
  const ref = { type: 'url_citation', url_citation: { url: 'x:doc', title: '', start_index: 0, end_index: 1 } };
  const refs = Array(4097).fill(ref);
  pages[0].data[1].annotations = source[1].annotations = refs;
  const restored = restoreStoredMessages(id, pages);
  assert.deepEqual(restored, source);
  const body = withJsonSchema(makeRequest(restored), { type: 'object' });
  assert.deepEqual(JSON.parse(stringifyJson(body)).messages.slice(0, -1), source.slice(0, -1));
  assert.ok(body.messages.at(-1).content.startsWith(source.at(-1).content));
  refs[4096] = { ...ref, url_citation: { ...ref.url_citation, url: 'relative' } };
  assert.throws(() => restoreStoredMessages(id, pages), /citation URI/);
  assert.throws(() => makeRequest(source), /citation URI/);
  refs[4096] = ref;
  for (const n of [4096, 4097]) {
    const msg = { role: 'assistant', content: '答', annotations: refs.slice(0, n) };
    const events = streamEvents();
    events.splice(2, 0, event({ annotations: refs.slice(0, 4096) }), event({ annotations: refs.slice(4096, n) }));
    for (const parse of [() => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg)))),
      () => parseSseWire(encode(events))]) {
      if (n === 4096) assert.deepEqual(parse().result.message.annotations, msg.annotations);
      else assert.throws(parse, /annotation/);
    }
  }
});

test('citation URI must survive tool dispatch, feedback and split SSE', () => {
  const limit = 'x:' + '界'.repeat(2730);
  const ref = { url: limit, title: '', start_index: 1, end_index: 2 };
  const annotations = [{ type: 'url_citation', url_citation: ref }];
  const call = { id: 't', type: 'function', function: { name: 'lookup', arguments: '{}' } };
  const msg = { role: 'assistant', content: '答🌱', annotations, tool_calls: [call] };
  const read = () => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))).result;
  const parsed = read();
  assert.deepEqual(appendToolResults([], parsed, { t: 'ok' })[0], msg);
  for (const bad of [limit + 'a', '/docs', 'x:bad\tline', 'x:\x7f', '1x:a', 'bad_1:t']) {
    ref.url = bad;
    assert.throws(read, ProtocolError);
    const events = [event({ role: 'assistant', content: msg.content }), event({ annotations }),
      event({ tool_calls: [{ index: 0, ...call }] }), event({}, 'tool_calls'), streamEvents().at(-1)];
    assert.throws(() => parseSseWire(encode(events)), ProtocolError);
    const altered = { ...parsed, message: msg };
    assert.throws(() => prepareToolCalls(altered, { lookup() { assert.fail(); } }), ProtocolError);
    for (const append of [appendToolResults, appendToolErrors])
      assert.throws(() => append([], altered, { t: 'review' }), ProtocolError);
  }
});

test('citation URI in saved assistant parts retains Unicode offsets', () => {
  const ref = { url: 'q4t+test.1-a:资料', title: '🌱', start_index: 1, end_index: 3 };
  const content = [{ type: 'text', text: '甲🌱' }, { type: 'refusal', refusal: '乙' }];
  const history = [{ role: 'assistant', content, annotations: [{ type: 'url_citation', url_citation: ref }] }];
  const prior = structuredClone(history);
  assert.deepEqual(makeRequest(history).messages, prior);
  assert.deepEqual(history, prior);
  for (const patch of [{ end_index: 4 }, { url: 'relative' }, { url: 'x:y\n' }]) {
    Object.assign(ref, patch);
    assert.throws(() => makeRequest(history), ProtocolError);
    Object.assign(ref, prior[0].annotations[0].url_citation);
  }
  assert.deepEqual(makeRequest([{ role: 'assistant', content: null, annotations: [] }]).messages[0].annotations, []);
});

test('audio matches requested projection and spoken choices', async () => {
  const audio = { id: 'audio_one', expires_at: 42, transcript: '早安', data: 'AAEC/w==' };
  const msg = { role: 'assistant', content: '早安', audio };
  const spoken = { ...request(false), modalities: ['audio', 'text'], audio: { voice: 'ryan', format: 'pcm16' } };
  const only = { ...spoken, modalities: ['audio'] };
  const refusal = { ...msg, content: null, refusal: '早安' };
  let wire;
  const api = new ChatClient(OpenAI, { fetchImpl: async () =>
    new Response(JSON.stringify(wire), { headers: { 'content-type': 'application/json' } }) });
  for (const [body, message, finish, valid] of [
    [spoken, msg, 'stop', true], [spoken, refusal, 'stop', true],
    [spoken, { ...refusal, refusal: 'no' }, 'stop', false],
    [only, { ...msg, content: null }, 'stop', true], [only, msg, 'stop', false],
    [spoken, { ...msg, content: null }, 'stop', false],
    [spoken, { ...msg, content: 'different' }, 'length', false],
    [spoken, { ...msg, audio: null }, 'stop', false],
    [spoken, { ...msg, content: null, audio: null }, 'content_filter', true],
    [spoken, msg, 'content_filter', false], [request(false), msg, 'stop', false],
    [{ ...spoken, modalities: ['audio', 'audio'] }, msg, 'stop', false],
    [{ ...request(false), modalities: ['audio'] }, msg, 'stop', false],
    [{ ...spoken, modalities: null }, msg, 'stop', false],
  ]) {
    wire = jsonResponse(message, finish);
    if (valid) assert.deepEqual((await api.chat(body)).message, message);
    else await assert.rejects(api.chat(body), ProtocolError);
  }
  wire = jsonResponse();
  wire.usage = { ...COUNTS, completion_tokens_details: { audio_tokens: 1 } };
  await assert.rejects(api.chat(request(false)), /audio usage/);
});

test('audio capture cannot rewrite requested modalities', async () => {
  const body = { ...request(true), modalities: ['text', 'audio'], audio: { voice: 'ryan', format: 'pcm16' } };
  const api = new ChatClient(OpenAI, { fetchImpl: async () =>
    new Response(encode(streamEvents()), { headers: { 'content-type': 'text/event-stream' } }) });
  await assert.rejects(api.chat(body, { sink: () => {
    body.modalities.splice(1);
    delete body.audio;
  } }), /missing requested Chat audio/);
  assert.deepEqual(body.modalities, ['text']);
});

test('saved reasoning alias projects only a shadowing null', () => {
  const user = { role: 'user', content: 'query' };
  for (const [key, other] of [['reasoning', 'reasoning_content'], ['reasoning_content', 'reasoning']]) {
    for (const text of ['trace_17', '']) {
      const msg = { role: 'assistant', content: 'ok', [key]: text, [other]: null };
      const saved = [user, msg], original = structuredClone(saved);
      const expected = { role: 'assistant', content: 'ok', [key]: text };
      assert.deepEqual(makeRequest(saved).messages, [user, expected]);
      assert.deepEqual(withJsonSchema({ messages: saved }, { type: 'object' }).messages[1], expected);
      assert.deepEqual(appendFinal([user], { message: msg, finish_reason: 'stop' }).at(-1), expected);
      const turn = { message: { ...msg, content: null, tool_calls: [
        { id: 'call-0', type: 'function', function: { name: 'lookup', arguments: '{}' } }] }, finish_reason: 'tool_calls' };
      const receipt = structuredClone(turn);
      for (const append of [appendToolResults, appendToolErrors]) {
        const out = append(saved, turn, { 'call-0': 'ok' });
        assert.deepEqual(out[1], expected);
        assert.ok(!Object.hasOwn(out[2], other));
        assert.equal(out[2][key], text);
      }
      assert.deepEqual(turn, receipt);
      assert.deepEqual(saved, original);
    }
  }
  for (const [reasoning, reasoning_content] of [['a', 'b'], ['x', 'x'], [null, null], [null, false]]) {
    const saved = [user, { role: 'assistant', content: 'ok', reasoning, reasoning_content }];
    assert.deepEqual(makeRequest(saved).messages, saved);
  }
});

test('saved assistant audio is projected on every followup path', () => {
  const audio = { id: 'audio_voice', expires_at: 42, transcript: '你好', data: 'AQ==' };
  const user = { role: 'user', content: [{ type: 'input_audio', input_audio: { format: 'wav', data: 'Ag==' } }] };
  const saved = [user, { role: 'assistant', content: null, audio, tool_calls: null },
    { role: 'assistant', content: 'ok', audio: null }];
  const original = structuredClone(saved);
  const expected = [user, { role: 'assistant', content: null, audio: { id: audio.id } }, saved[2]];
  const projected = makeRequest(saved).messages;
  assert.deepEqual(projected, expected);
  assert.deepEqual(makeRequest(projected).messages, expected);
  const schema = withJsonSchema({ messages: saved }, { type: 'object' });
  assert.deepEqual(schema.messages.slice(1), expected.slice(1));
  const turn = { message: { role: 'assistant', content: null, tool_calls: [
    { id: 'call-0', type: 'function', function: { name: 'lookup', arguments: '{}' } }] }, finish_reason: 'tool_calls' };
  for (const append of [appendToolResults, appendToolErrors]) {
    const result = append(saved, turn, { 'call-0': 'finished' });
    assert.deepEqual(result.slice(0, saved.length), expected);
    assert.equal(result.at(-1).tool_call_id, 'call-0');
  }
  const final = { message: { role: 'assistant', content: 'ok' }, finish_reason: 'stop' };
  assert.deepEqual(appendFinal(saved, final).slice(0, -1), expected);
  projected[1].audio.id = 'audio_changed';
  assert.deepEqual(saved, original);
});

test('complete transcript checked before projection and tool validation', () => {
  const full = '界'.repeat(Math.floor((1 << 20) / 3)) + 'x';
  const audio = { id: 'audio_ok', expires_at: 42, transcript: full, data: 'AQ==' };
  const saved = [{ role: 'assistant', content: null, audio }];
  assert.deepEqual(makeRequest(saved).messages[0].audio, { id: 'audio_ok' });
  const turn = { message: { ...saved[0], tool_calls: [
    { id: 'call-0', type: 'function', function: { name: 'lookup', arguments: '{}' } }] }, finish_reason: 'tool_calls' };
  const checks = [];
  for (const text of ['', 'a\0b', full + 'x']) {
    audio.transcript = text;
    assert.throws(() => makeRequest(saved), /transcript/);
    assert.throws(() => prepareToolCalls(turn, { lookup(args) { checks.push(args); } }), /transcript/);
    assert.equal(turn.message.audio.transcript, text);
  }
  assert.deepEqual(checks, []);
});

test('saved audio cannot hide invalid fields behind a valid id', () => {
  const good = { id: 'audio_ok', expires_at: 42, transcript: 'hi', data: 'AQ==' };
  for (const audio of [{}, false, { id: 'bad' }, { id: 'audio_ok', data: 'AQ==' }, { ...good, extra: null },
    { ...good, data: '!' }, { ...good, expires_at: 0 }, { ...good, transcript: false }, { ...good, id: 'audio_' }])
    assert.throws(() => makeRequest([{ role: 'assistant', content: null, audio }]), ProtocolError);
});

test('empty modern list on a legacy call is only omitted in history', () => {
  const legacy = { role: 'assistant', content: null, function_call: { name: 'read', arguments: '{}' } };
  const saved = [{ ...legacy, tool_calls: [] }, { role: 'function', name: 'read', content: 'ok' }];
  const parse = msg => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'function_call')))).result;
  const turn = parse(saved[0]);
  assert.deepEqual(appendToolResults([], turn, {read: 'ok'}), [legacy, saved[1]]);
  assert.deepEqual(makeRequest(saved).messages, [legacy, saved[1]]);
  assert.deepEqual(turn.message.tool_calls, []);
  assert.deepEqual(saved[0].tool_calls, []);
  const normal = [{ role: 'assistant', content: 'done', tool_calls: [] }];
  assert.deepEqual(makeRequest(normal).messages, normal);
  for (const invalid of [[{id: 'a', type: 'function', function: legacy.function_call}], {}, false, '']) {
    const both = [{ ...legacy, tool_calls: invalid }, saved[1]];
    assert.deepEqual(makeRequest(both).messages, both);
    assert.throws(() => parse(both[0]), ProtocolError);
  }
});

test('nullable response tool calls project to request history', () => {
  const parse = (msg, finish) => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, finish)))).result;
  for (const extra of [{ content: '交易' }, { refusal: 'denied' },
    { audio: { id: 'audio_one', expires_at: 42, transcript: '交易', data: 'AQ==' } }]) {
    const msg = { role: 'assistant', content: null, ...extra };
    const reply = parse({ ...msg, tool_calls: null }, 'stop');
    const projected = appendFinal([], reply)[0];
    assert.deepEqual(reply.message, { ...msg, tool_calls: null });
    assert.deepEqual(projected, msg.audio ? { ...msg, audio: { id: msg.audio.id } } : msg);
  }
  const legacy = { role: 'assistant', content: null, function_call: { name: 'read', arguments: '{}' } };
  const turn = parse({ ...legacy, tool_calls: null }, 'function_call');
  assert.deepEqual(appendToolResults([], turn, { read: 'ok' }),
    [legacy, { role: 'function', name: 'read', content: 'ok' }]);
  const saved = [{ ...legacy, tool_calls: null }, { role: 'function', name: 'read', content: 'ok' }];
  assert.deepEqual(makeRequest(saved).messages, [legacy, saved[1]]);
  assert.equal(saved[0].tool_calls, null);
  for (const [value, finish] of [[null, 'tool_calls'], [false, 'stop'], ['', 'stop'], [{}, 'stop']]) {
    assert.throws(() => parse({ role: 'assistant', content: 'x', tool_calls: value }, finish), ProtocolError);
  }
  const deltas = streamEvents();
  deltas[1] = event({ tool_calls: null });
  assert.throws(() => parseSseWire(encode(deltas)), ProtocolError);
});

test('Chat business labels preserve null and count Unicode characters', () => {
  const parse = metadata => parseJsonWire(Buffer.from(JSON.stringify({ ...jsonResponse(), metadata }))).result;
  assert.equal(Object.hasOwn(parse(undefined), 'metadata'), false);
  for (const metadata of [null, {}, { ['🚀'.repeat(64)]: '中'.repeat(512) },
    Object.fromEntries(Array.from({ length: 16 }, (_, i) => [String(i), '']))])
    assert.deepEqual(parse(metadata).metadata, metadata);
  for (const metadata of [[], { x: false }, { x: '中'.repeat(513) }, { ['🚀'.repeat(65)]: '' },
    Object.fromEntries(Array.from({ length: 17 }, (_, i) => [String(i), '']))])
    assert.throws(() => parse(metadata), ProtocolError);
});

test('response creation time and actual service tier survive JSON and interleaved SSE choices', () => {
  const parse = value => parseJsonWire(Buffer.from(JSON.stringify(value))).result;
  for (const tier of ['auto', 'default', 'flex', 'scale', 'priority', 'fast', null]) {
    const result = parse({ ...jsonResponse(), created: 0, service_tier: tier });
    assert.equal(result.created, 0);
    assert.equal(result.service_tier, tier);
  }
  assert.equal(Object.hasOwn(parse(jsonResponse()), 'service_tier'), false);
  const timestamp = token => parseJsonWire(Buffer.from(
    JSON.stringify({ ...jsonResponse(), created: '__STAMP__' }).replace('"__STAMP__"', token))).result.created;
  assert.equal(timestamp('1.0'), 1);
  assert.equal(timestamp('1e3'), 1000);
  assert.throws(() => timestamp('1.000000000000000000000000000001'), ProtocolError);
  for (const fields of [{ created: false }, { created: null }, { created: 1.5 },
    { service_tier: 'unknown' }, { service_tier: { tier: 'flex' } }])
    assert.throws(() => parse({ ...jsonResponse(), ...fields }), ProtocolError);
  const events = streamEvents();
  for (const packet of events.slice(0, -1)) packet.choices.push({ ...packet.choices[0], index: 1 });
  events[0].service_tier = null;
  events.at(-1).service_tier = 'flex';
  const result = parseSseWire(encode(events)).result;
  assert.equal(result.choices.length, 2);
  assert.equal(result.created, events[0].created);
  assert.equal(result.service_tier, 'flex');
  for (const fields of [{ created: 43 }, { service_tier: 'priority' }])
    assert.throws(() => parseSseWire(encode([{ ...events[0], ...fields }, ...events.slice(1)])), ProtocolError);
});

test('Chat audio JSON and SSE preserve bytes and transcript, and history uses the ID', () => {
  const audio = { id: 'audio_turn-1', expires_at: 42, transcript: '早安', data: 'AAEC/w==' };
  for (const content of [null, audio.transcript]) {
    const msg = { role: 'assistant', content, audio };
    const left = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg)))).result;
    const frames = [event({ role: 'assistant', content }), event({ audio: { id: audio.id } }),
      event({ audio: { transcript: '早', data: 'AA' } }),
      event({ audio: { transcript: '安', data: 'EC/w==' } }), event({ audio: { expires_at: 42 } }),
      event({}, 'stop'), { ...event({}), choices: [], usage: COUNTS }];
    const right = parseSseWire(encode(frames)).result;
    assert.deepEqual(left.message, msg);
    assert.deepEqual(right.message, msg);
    const history = [{ role: 'user', content: '问候' }];
    assert.deepEqual(appendFinal(history, right),
      [...history, { role: 'assistant', content, audio: { id: audio.id } }]);
    assert.deepEqual(right.message.audio, audio);
    assert.equal(history.length, 1);
  }
});

test('SDK normalization of an omitted finish reason is limited to the audio expiry delta', async () => {
  const frames = [event({ role: 'assistant', content: null }),
    event({ audio: { id: 'audio_test', data: 'AA==', transcript: '好' } }),
    event({ audio: { expires_at: 42 } }), event({}, 'stop'),
    { ...event({}), choices: [], usage: COUNTS }];
  delete frames[2].choices[0].finish_reason;
  const wire = encode(frames);
  await assert.rejects(client(wire, { stream: true }).api.chat(request(true)), /unexpected Chat audio/);
  const body = { ...request(true), modalities: ['audio'], audio: { voice: 'ryan', format: 'pcm16' } };
  const result = await client(wire, { stream: true }).api.chat(body);
  assert.deepEqual(result.raw, wire);
  assert.equal(result.message.audio.expires_at, 42);
  assert.ok(!Object.hasOwn(parseSseWire(wire).events[2].choices[0], 'finish_reason'));
  delete frames[0].choices[0].finish_reason;
  await assert.rejects(client(encode(frames), { stream: true }).api.chat(body),
    /missing finish_reason/);
});

test('Chat audio rejects changed metadata, damaged data and incomplete streams', () => {
  const audio = { id: 'audio_one', expires_at: 42, transcript: 'hello', data: 'AQ==' };
  for (const change of [{ id: 'other' }, { id: 'audio_a\n' }, { expires_at: true },
    { expires_at: 2 ** 53 }, { data: 'AQ==@@' }, { data: 'AR==' }, { data: '' },
    { transcript: null }, { unknown: 0 }]) {
    const msg = { role: 'assistant', content: null, audio: { ...audio, ...change } };
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg)))), ProtocolError);
  }
  const frames = parts => [event({ role: 'assistant' }), ...parts.map(a => event({ audio: a })),
    event({}, 'stop'), { ...event({}), choices: [], usage: COUNTS }];
  for (const delta of [{ id: 'audio_conflict' }, { expires_at: 41 }, {}, { other: 1 }])
    assert.throws(() => parseSseWire(encode(frames([audio, delta]))), ProtocolError);
  for (const field of Object.keys(audio)) {
    const { [field]: missing, ...partial } = audio;
    assert.throws(() => parseSseWire(encode(frames([partial]))), ProtocolError);
  }
  assert.throws(() => parseSseWire(encode(frames([audio]), false)), ProtocolError);
});

test('Chat usage checks prompt and completion details before accepting JSON or streamed results', () => {
  const prompt = { text_tokens: 6, image_tokens: 4, cache_write_tokens: 5, cached_tokens: 3 };
  const counts = { ...COUNTS, prompt_tokens_details: prompt, completion_tokens_details: { text_tokens: 2 } };
  const json = usage => parseJsonWire(Buffer.from(JSON.stringify({ ...jsonResponse(), usage }))).result;
  const stream = usage => {
    const events = streamEvents();
    events.at(-1).usage = usage;
    return parseSseWire(encode(events)).result;
  };
  for (const read of [json, stream]) {
    assert.deepEqual(read(counts).usage, counts);
    for (const [side, keys, limit] of [['prompt_tokens_details', Object.keys(prompt), 10],
      ['completion_tokens_details', ['text_tokens'], 2]]) {
      assert.throws(() => read({ ...counts, [side]: null }), ProtocolError);
      for (const key of keys) {
        for (const bad of [null, -1, true, 0.1, '1', limit + 1]) {
          assert.throws(() => read({ ...counts, [side]: { [key]: bad } }), ProtocolError);
        }
      }
    }
    assert.throws(() => read({ ...counts, prompt_tokens: 2 ** 53, total_tokens: 2 ** 53 + 2 }), ProtocolError);
  }
  const raw = JSON.stringify({ ...jsonResponse(), usage: counts });
  const token = n => parseJsonWire(Buffer.from(raw.replace('"text_tokens":2', '"text_tokens":' + n)));
  assert.deepEqual(token('20e-1').result.usage, counts);
  for (const bad of ['2.000000000000000001', '1e-1000']) assert.throws(() => token(bad), ProtocolError);
});

test('audio-only usage preserves counts and rejects inconsistent synthesis detail', () => {
  const counts = { prompt_tokens: 20, completion_tokens: 10, total_tokens: 30,
    completion_tokens_details: { audio_tokens: 6 }, prompt_tokens_details: { audio_tokens: 2 },
    q4t_audio_synthesis: { input_tokens: 3, output_tokens: 7 } };
  const read = usage => parseJsonWire(Buffer.from(JSON.stringify({ ...jsonResponse(), usage }))).result;
  assert.deepEqual(read(counts).usage, counts);
  for (const change of [
    { completion_tokens_details: { audio_tokens: 8 } }, { prompt_tokens_details: { audio_tokens: 21 } },
    { q4t_audio_synthesis: { input_tokens: 21, output_tokens: 7 } },
    { q4t_audio_synthesis: { input_tokens: true, output_tokens: 7 } },
    { q4t_audio_synthesis: { input_tokens: 3 } },
    { q4t_thinking_budget: { limit: 1, consumed: 0, forced_closure_tokens: 0 } },
  ]) assert.throws(() => read({ ...counts, ...change }), ProtocolError);
});

test('preparation and thinking usage in JSON and SSE', () => {
  const fixture = new URL('../../../tests/fixtures/chat_usage_accounting.json', import.meta.url);
  const cases = JSON.parse(readFileSync(fixture, 'utf8'));
  const readJson = usage => parseJsonWire(Buffer.from(JSON.stringify({ ...jsonResponse(), usage }))).result;
  const readSse = usage => {
    const frames = streamEvents();
    frames.at(-1).usage = usage;
    return parseSseWire(encode(frames)).result;
  };
  for (const read of [readJson, readSse]) {
    assert.deepEqual(read(cases.usage).usage, cases.usage);
    for (const [name, patch] of Object.entries({ ...cases.invalid_shape, ...cases.inconsistent_counts }))
      assert.throws(() => read({ ...cases.usage, ...patch }), ProtocolError, name);
  }
});

function client(bytes, { status = 200, stream = false, timeoutMs = 5000, apiKey,
  extraHeaders = [],
  contentType = stream ? 'text/event-stream' : 'application/json' } = {}) {
  const requests = [];
  return { requests, api: new ChatClient(OpenAI, { timeoutMs, apiKey,
    fetchImpl: async (url, init) => {
      requests.push({ url: String(url), ...init });
      // Split every byte, including UTF-8 scalars and SSE/JSON delimiters.
      return new Response(new ReadableStream({ start(controller) {
        for (let i = 0; i < bytes.length; i++) controller.enqueue(bytes.subarray(i, i + 1));
        controller.close();
      } }), { status, headers: [['content-type', contentType], ['x-request-id', 'trace-unit'], ...extraHeaders] });
    } }) };
}

function creationOptions() {
  const file = new URL('../../../docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json', import.meta.url);
  const capabilities = JSON.parse(JSON.parse(readFileSync(fileURLToPath(file), 'utf8')).raw);
  capabilities.application_state = { stored_chat_creation_receipt: {
    header: 'Idempotency-Key', requires_store: true, claim_before_preparation: true,
    lookup_field: 'q4t_replay_only', lookup_value: true, retention_seconds: 86400,
    replay: 'stored_completion', stream: 'reconstructed_deltas',
    missing_receipt: 'stored_write_outcome_unknown',
  } };
  return { key: '!' + '~'.repeat(254), capabilities };
}

test('SDK operation headers are never shared by new Chat transactions', async () => {
  for (const name of ['Idempotency-key','x-STAINLESS-retry-count']) {
    const defaults = new Headers([[name,'7']]);
    class Preconfigured extends OpenAI {
      constructor(options) { super({...options, defaultHeaders:defaults}); }
    }
    let calls = 0;
    const api = new ChatClient(Preconfigured, {apiKey:'fixture',fetchImpl:async () => {
      calls++;
      throw new Error('unexpected send');
    }});
    const input = {...request(false),store:true};
    for (const method of ['chat','createStoredCompletion','recoverStoredCompletion']) {
      await assert.rejects(api[method](input,method==='chat'?{}:creationOptions()), /operation headers/);
    }
    await assert.rejects(api.preflight(input), /operation headers/);
    await assert.rejects(api.cancel(input), /operation headers/);
    assert.equal(calls,0);
    assert.equal(defaults.get(name),'7');
  }
});

test('stored Chat creation and explicit recovery keep the same key and request', async () => {
  for (const stream of [true, false]) {
    const input = { ...request(stream), store: true };
    const original = structuredClone(input);
    for (const lookup of [false, true]) {
      const wire = stream ? encode(streamEvents()) : Buffer.from(JSON.stringify(jsonResponse()));
      const { api, requests } = client(wire, { stream });
      const options = creationOptions();
      const answer = lookup ? await api.recoverStoredCompletion(input, { ...options, completionId: ID })
        : await api.createStoredCompletion(input, options);
      assert.equal(answer.message.content, '中文710003');
      assert.equal(requests.length, 1);
      assert.equal(requests[0].method, 'POST');
      assert.equal(requests[0].url, 'http://127.0.0.1:8080/v1/chat/completions');
      assert.equal(new Headers(requests[0].headers).get('idempotency-key'), options.key);
      assert.deepEqual(JSON.parse(requests[0].body), lookup ? { ...original, q4t_replay_only: true } : original);
      assert.deepEqual(input, original);
    }
  }
});

test('Chat framing does not depend on history selection', async () => {
  for (const stream of [false, true]) {
    const input = { ...request(stream), store: true };
    const wire = stream ? encode(streamEvents()) : Buffer.from(JSON.stringify(jsonResponse()));
    for (const delta of [-1, 0, 1]) {
      for (const method of ['chat', 'createStoredCompletion', 'recoverStoredCompletion',
        ...(stream ? [] : ['storedCompletion'])]) {
        const { api, requests } = client(wire, { stream, extraHeaders: [['content-length', String(wire.length + delta)]] });
        const result = method === 'storedCompletion' ? api.storedCompletion(ID, input)
          : method === 'chat' ? api.chat(input) : api[method](input, creationOptions());
        if (delta) await assert.rejects(result, /response length/);
        else assert.equal((await result).message.content, '中文710003');
        assert.equal(requests.length, 1);
      }
    }
  }
});

test('creation history requires one header and a complete answer before use', async () => {
  const tag = 'ab'.repeat(16);
  for (const stream of [false, true]) {
    const input = { ...request(stream), store: true };
    const wire = stream ? encode(streamEvents()) : Buffer.from(JSON.stringify(jsonResponse()));
    const make = (tags, length = wire.length, data = wire) => client(data, { stream, extraHeaders: [
      ...tags.map(t => ['x-q4t-chat-history', t]), ['content-length', String(length)],
    ] });
    for (const method of ['chat', 'createStoredCompletion', 'recoverStoredCompletion']) {
      const options = { ...(method === 'chat' ? {} : creationOptions()), withHistoryId: true };
      const send = ({ api }) => api[method](input, options);
      const answer = await send(make([tag]));
      assert.equal(answer.historyId, tag);
      assert.equal(answer.completion.message.content, '中文710003');
      for (const tags of [[], [tag, tag], ['A'.repeat(32)], ['bad']]) {
        const fixture = make(tags);
        await assert.rejects(send(fixture), ProtocolError);
        assert.equal(fixture.requests.length, 1);
      }
      await assert.rejects(send(make([tag], wire.length + 1)), ProtocolError);
      await assert.rejects(send(make([tag], wire.length - 6, wire.subarray(0, -6))));
    }
    const options = { ...creationOptions(), expectedHistoryId: tag };
    assert.equal((await make([tag]).api.recoverStoredCompletion(input, options)).message.content, '中文710003');
    await assert.rejects(make(['b'.repeat(32)]).api.recoverStoredCompletion(input, options), ProtocolError);
    const { api, requests } = make([tag]);
    await assert.rejects(api.chat({ ...input, store: false }, { withHistoryId: true }), ProtocolError);
    await assert.rejects(api.createStoredCompletion(input, options), ProtocolError);
    await assert.rejects(api.recoverStoredCompletion(input, { ...options, expectedHistoryId: 'bad' }), ProtocolError);
    assert.equal(requests.length, 0);
  }
});

test('Chat score recovery rejects underflow before GET or replay', async () => {
  const input = {...request(true),store:true,logprobs:true,top_logprobs:1};
  const parts = streamEvents(), saved = jsonResponse();
  const alt = {token:'A',bytes:[65],logprob:-1};
  const scores = {content:[{...alt,logprob:0,top_logprobs:[alt]}],refusal:null};
  saved.choices[0].logprobs = scores;
  parts[1].choices[0].logprobs = scores;
  const prefix = encode(parts.slice(0,2),false).toString();
  for (const lookup of [false,true]) {
    const {api,requests} = client(lookup ? encode(parts) : Buffer.from(JSON.stringify(saved)),{stream:lookup});
    const recover = receivedSse => lookup ?
      api.recoverStoredCompletion(input,{...creationOptions(),receivedSse}) :
      api.storedCompletion(ID,input,{receivedSse});
    for (const raw of ['1e-400','-1e-400','true','1e-30','-1e309']) {
      for (const original of ['0','-1']) {
        const seen = Buffer.from(prefix.replace('"logprob":'+original,'"logprob":'+raw));
        await assert.rejects(recover(seen),ProtocolError);
      }
    }
    assert.equal(requests.length,0);
    const near = Buffer.from(prefix.replace('"logprob":-1','"logprob":-0.99999999999999999'));
    assert.deepEqual((await recover(near)).logprobs,scores);
    const changed = Buffer.from(prefix.replace('"logprob":-1','"logprob":-0.75'));
    await assert.rejects(recover(changed),/conflicts/);
    assert.equal(requests.length,2);
  }
  for (const key of ['index','bytes','logprob']) {
    assert.throws(() => parseJson('{"'+key+'":-0.99999999999999999}'),ProtocolError);
    assert.throws(() => stringifyJson({[key]:-1.5e20}),ProtocolError);
  }
  for (const literal of ['-0.99999999999999999','-9007199254740993','-1e-400']) {
    const exact = new ExactJsonNumber(literal);
    alt.logprob = exact;
    if (literal === '-1e-400') assert.throws(() => parseCompletion(saved),ProtocolError);
    else assert.equal(parseCompletion(saved).logprobs.content[0].top_logprobs[0].logprob,Number(literal));
    assert.equal(alt.logprob,exact);
  }
});

test('Chat integer wire limits include interrupted events', async () => {
  const input = {...request(true),store:true}, parts = streamEvents();
  const body = JSON.stringify(jsonResponse()), events = encode(parts);
  const {api} = client(events,{stream:true});
  for (const [token,valid] of [['0.0E+2147483647',true],['-0.0e-2147483648',true],
    ['0.0E+2147483648',false],['-0e-2147483649',false],
    ['0.'+'0'.repeat(16382),true],['0.'+'0'.repeat(16383),false]]) {
    const raw = bytes => Buffer.from(bytes.toString().replace('"index":0','"index":'+token));
    const receivedSse = raw(encode(parts.slice(0,1),false));
    const recover = () => api.recoverStoredCompletion(input,{...creationOptions(),receivedSse});
    if (valid) {
      parseJsonWire(raw(body));
      parseSseWire(raw(events));
      await recover();
    } else {
      assert.throws(() => parseJsonWire(raw(body)),ProtocolError);
      assert.throws(() => parseSseWire(raw(events)),ProtocolError);
      await assert.rejects(recover(),ProtocolError);
    }
  }
});

test('Chat recovery compares signed zeros in timestamps, usage and token bytes', async () => {
  const input = {...request(true),store:true,logprobs:true};
  const parts = streamEvents();
  for (const part of parts) part.created = 0;
  const token = {token:'A',logprob:-0.1234567890123456,bytes:[0],top_logprobs:[]};
  parts[1].choices[0].logprobs = {content:[token],refusal:null};
  parts.at(-1).usage = {...COUNTS,prompt_tokens_details:{cached_tokens:0}};
  const response = encode(parts);
  const prefix = Buffer.from(response.toString().replace('"created":0','"created":-0.0')
    .replace('"bytes":[0]', '"bytes":[-0.0]').replace('"cached_tokens":0','"cached_tokens":-0.0'));
  const {api} = client(response,{stream:true});
  const read = receivedSse => api.recoverStoredCompletion(input,{...creationOptions(),receivedSse});
  assert.equal((await read(prefix)).created,0);
  for (const [a,b] of [['"bytes":[-0.0]', '"bytes":[1]'],['"cached_tokens":-0.0','"cached_tokens":1']]) {
    await assert.rejects(read(Buffer.from(prefix.toString().replace(a,b))),/conflicts/);
  }
});

test('Chat recovery compares signed zero citation positions by value', async () => {
  const input = {...request(true),store:true};
  const annotations = [{type:'url_citation',url_citation:{url:'x:doc',title:'',start_index:0,end_index:1}}];
  const parts = streamEvents();
  parts[1].choices[0].delta.annotations = annotations;
  const msg = {role:'assistant', content:'中文710003', annotations};
  const signed = raw => Buffer.from(raw.toString().replace('"start_index":0','"start_index":-0.0'));
  for (const lookup of [true,false]) {
    const response = lookup ? encode(parts) : Buffer.from(JSON.stringify(jsonResponse(msg)));
    for (const reverse of [false,true]) {
      const {api} = client(reverse ? signed(response) : response, {stream:lookup});
      const recover = receivedSse => lookup ?
        api.recoverStoredCompletion(input,{...creationOptions(),receivedSse}) :
        api.storedCompletion(ID,input,{receivedSse});
      for (const size of [2,3]) {
        const raw = encode(parts.slice(0,size),false);
        const prefix = reverse ? raw : signed(raw);
        const saved = Buffer.from(prefix);
        assert.equal((await recover(prefix)).message.content,msg.content);
        assert.deepEqual(prefix,saved);
        const wrong = Buffer.from(raw.toString().replace('"start_index":0','"start_index":1'));
        await assert.rejects(recover(wrong),/conflicts/);
      }
    }
  }
});

test('Chat recovery compares complete received events before returning a replay or a GET', async () => {
  const input = { ...request(true), store: true };
  const parts = [event({ role: 'assistant' }), event({ content: '中' })];
  const prefix = encode(parts, false);
  const complete = encode(streamEvents());
  const diagnostic = { error: { message: 'busy', type: 'server_error', code: 'busy', param: null } };
  assert.throws(() => parseSseWire(encode([...parts, diagnostic])), RemoteError);
  for (const lookup of [true, false]) {
    const { api, requests } = client(lookup ? complete : Buffer.from(JSON.stringify(jsonResponse())),
      { stream: lookup });
    function recover(receivedSse) {
      requests.length = 0;
      return lookup ? api.recoverStoredCompletion(input, { ...creationOptions(), receivedSse })
        : api.storedCompletion(ID, input, { receivedSse });
    }
    for (const captured of [prefix, Buffer.concat([prefix, Buffer.from('data: '), Buffer.of(0xe4)]), complete,
      encode([...parts, diagnostic], false), encode([...parts, diagnostic]), encode([...streamEvents(), diagnostic])]) {
      const answer = await recover(captured);
      assert.equal(answer.message.content, '中文710003');
      assert.equal(requests.length, 1);
    }
    for (const captured of [encode([parts[0], event({ content: '文' })], false),
      encode([parts[0], event({ content: '文' }), diagnostic]),
      encode([parts[0], event({ content: '中' }, 'stop')], false),
      encode([parts[0], event({ refusal: '中' })], false),
      encode([parts[0], event({ reasoning: '中' })], false),
      encode([{ ...parts[0], created: 43 }], false),
      encode([{ ...parts[0], service_tier: 'flex' }], false),
      Buffer.from(complete.toString().replace('"stop"', '"length"'))]) {
      await assert.rejects(recover(captured), /conflicts/);
      assert.equal(requests.length, 1);
    }
    for (const captured of [Buffer.alloc(0), Buffer.from('data: {'), encode([], false),
      encode([diagnostic]), encode([...parts, diagnostic, diagnostic]), encode([...parts, diagnostic, parts[0]]),
      Buffer.concat([encode([...parts, diagnostic], false), Buffer.from([58, 32, 255, 13, 10])]),
      encode([...parts, { ...diagnostic, choices: [] }]),
      encode([...parts, { error: { ...diagnostic.error, param: 9 } }]),
      Buffer.concat([complete, encode([diagnostic], false)]),
      Buffer.concat([prefix, Buffer.from('data: }\n\n')]), encode([{ ...parts[0], id: 'wrong' }], false),
      Buffer.concat([complete, Buffer.from('data: {')])]) {
      await assert.rejects(recover(captured), ProtocolError);
      assert.equal(requests.length, 0);
    }
  }
});

test('received Chat tool identity and argument prefixes are pinned before awaiting the GET', async () => {
  const call = { id: 'c', type: 'function', function: { name: 'read', arguments: '{"q":1}' } };
  const answer = jsonResponse({ role: 'assistant', content: null, tool_calls: [call] }, 'tool_calls');
  const input = { ...readRequest(true), store: true };
  const { api } = client(Buffer.from(JSON.stringify(answer)));
  for (const [id, args, valid] of [['c', '{"q":', true], ['d', '{"q":', false], ['c', '{"x":', false]]) {
    const tool = { ...call, id, index: 0, function: { name: 'read', arguments: args } };
    const captured = encode([event({ role: 'assistant', tool_calls: [tool] })], false);
    const result = api.storedCompletion(ID, input, { receivedSse: captured });
    captured.fill(0);
    if (valid) assert.deepEqual((await result).message.tool_calls, [call]);
    else await assert.rejects(result, /conflicts/);
  }
});

test('only filtered empty SSE output matches null GET content', async () => {
  const input = { ...request(true), store: true };
  function recover(content, finish, seen) {
    const value = jsonResponse({ role: 'assistant', content }, finish);
    const { api } = client(Buffer.from(JSON.stringify(value)));
    const receivedSse = encode([event({ role: 'assistant', content: seen }), event({}, finish)], false);
    return api.storedCompletion(ID, input, { receivedSse });
  }
  assert.equal((await recover(null, 'content_filter', '')).message.content, null);
  await assert.rejects(recover(null, 'stop', ''), /conflicts/);
  await assert.rejects(recover('x', 'content_filter', ''), /conflicts/);
  await assert.rejects(recover(null, 'content_filter', 'x'), /conflicts/);
});

test('invalid Chat creation capability, key or request never sends', async () => {
  const { api, requests } = client(Buffer.from(JSON.stringify(jsonResponse())));
  const input = { ...request(false), store: true };
  const options = creationOptions();
  for (const send of ['createStoredCompletion', 'recoverStoredCompletion']) {
    for (const key of [undefined, null, '', ' ', ',', 'a,b', 'a\n', 'é', 'a'.repeat(256)])
      await assert.rejects(api[send](input, { ...options, key }), ProtocolError);
    for (const field of ['header', 'requires_store', 'claim_before_preparation', 'lookup_field',
      'lookup_value', 'replay', 'stream', 'missing_receipt']) {
      const bad = structuredClone(options);
      delete bad.capabilities.application_state.stored_chat_creation_receipt[field];
      await assert.rejects(api[send](input, bad), ProtocolError);
    }
    for (const patch of [{store:false}, {store:1}, {model:'other'}, {q4t_replay_only:false}, {q4t_replay_only:true}])
      await assert.rejects(api[send]({ ...input, ...patch }, options), ProtocolError);
  }
  await assert.rejects(api.recoverStoredCompletion(input, { ...options, completionId: 'other' }), ProtocolError);
  await assert.rejects(api.recoverStoredCompletion(input, { ...options, signal: AbortSignal.abort() }));
  assert.equal(requests.length, 0);
});

test('Chat receipt checks generated identity and never creates on lookup failure', async () => {
  const input = { ...request(false), store: true };
  delete input.request_id;
  delete input.cancel_token;
  const id = 'chatcmpl-auto-' + 'a'.repeat(32);
  for (const [received, completionId] of [[id, undefined], [id, id], [ID, undefined],
    [id, 'chatcmpl-auto-' + 'b'.repeat(32)]]) {
    const { api, requests } = client(Buffer.from(JSON.stringify({ ...jsonResponse(), id: received })));
    const result = api.recoverStoredCompletion(input, { ...creationOptions(), completionId });
    if (received === id && (!completionId || completionId === id)) assert.equal((await result).id, id);
    else await assert.rejects(result, ProtocolError);
    assert.equal(requests.length, 1);
  }
  const missing = client(Buffer.from('{"error":{"code":"stored_write_outcome_unknown"}}'), { status: 409 });
  await assert.rejects(missing.api.recoverStoredCompletion(input, creationOptions()), {status:409});
  assert.equal(missing.requests.length, 1);
  const cut = client(encode(streamEvents(), false), { stream: true });
  await assert.rejects(cut.api.recoverStoredCompletion({ ...request(true), store:true }, creationOptions()), ProtocolError);
  assert.equal(cut.requests.length, 1);
});

test('raw Chat keeps literal tool markup and refuses parsed fields', async () => {
  const content = '<think>分析</think><tool_call>lookup</tool_call>';
  const input = { model: MODEL, prompt: '  raw\n', store: true };
  const fn = { name: 'read', arguments: '{}' };
  const tools = [{ type: 'function', function: { name: 'read' } }];
  const raw = makeRequest([{ role: 'user', content: 'q' }],
    { parse_response: false, tools, stream: false, request_id: ID, cancel_token: HEX });
  for (const body of [input, { ...input, parse_response: false }, raw]) {
    const reply = jsonResponse({ role: 'assistant', content });
    const run = client(Buffer.from(JSON.stringify(reply)));
    assert.deepEqual((await run.api.chat(body)).message, reply.choices[0].message);
    assert.deepEqual(JSON.parse(run.requests[0].body), body);
    for (const patch of [{ refusal: 'no' }, { reasoning: 'r' }, { reasoning_content: 'r' },
      { tool_calls: [{ type: 'function', id: 'a', function: fn }] }, { function_call: fn }]) {
      const finish = patch.tool_calls ? 'tool_calls' : patch.function_call ? 'function_call' : 'stop';
      const wrong = jsonResponse({ role: 'assistant', content: null, ...patch }, finish);
      if (finish === 'tool_calls') {
        const { result } = parseJsonWire(Buffer.from(JSON.stringify(wrong)));
        assert.throws(() => validateToolSelection(body, result), ProtocolError);
      }
      await assert.rejects(client(Buffer.from(JSON.stringify(wrong))).api.chat(body), ProtocolError);
    }
  }
  const run = client(Buffer.from(''));
  for (const patch of [{ prompt: '' }, { prompt: null }, { messages: null }, { tools: null },
    { parse_response: true }, { tool_choice: null }, { include_reasoning: false }]) {
    await assert.rejects(run.api.chat({ ...input, ...patch }), ProtocolError);
  }
  assert.equal(run.requests.length, 0);
});

test('raw Chat stream keeps empty reasoning fields distinct from null', () => {
  for (const name of ['reasoning', 'reasoning_content']) {
    for (const value of ['', null]) {
      const events = streamEvents();
      events.splice(1, 0, event({ [name]: value }));
      const { result } = parseSseWire(encode(events));
      if (value === null) {
        assert.equal(Object.hasOwn(result.message, name), false);
        validateToolSelection({ prompt: 'q' }, result);
      } else {
        assert.equal(result.message[name], '');
        assert.throws(() => validateToolSelection({ prompt: 'q' }, result), ProtocolError);
      }
    }
  }
});

test('stored completion uses one GET and checks the original output contract', async () => {
  const input = { ...request(true), store: true };
  const read = (payload, options) => client(Buffer.from(JSON.stringify(payload)), { apiKey: 'fixture', ...options });
  const { api, requests } = read(jsonResponse());
  const result = await api.storedCompletion(ID, input);
  assert.equal(result.message.content, '中文710003');
  assert.equal(requests.length, 1);
  assert.equal(requests[0].method, 'GET');
  assert.equal(requests[0].url, 'http://127.0.0.1:8080/v1/chat/completions/' + ID);
  assert.equal(requests[0].body == null, true);
  assert.equal(new Headers(requests[0].headers).get('authorization'), 'Bearer fixture');
  for (const patch of [{id:'wrong'}, {model:'wrong'}, {usage:null}, {choices:[]},
    {object:'chat.completion.chunk'}]) {
    await assert.rejects(read({...jsonResponse(), ...patch}).api.storedCompletion(ID, input), ProtocolError);
  }
  const tool = jsonResponse({role:'assistant',content:null,tool_calls:[
    {id:'call_1',type:'function',function:{name:'read',arguments:'{}'}}]}, 'tool_calls');
  const rules = {...readRequest(true),store:true};
  const recovered = await read(tool).api.storedCompletion(ID, rules);
  assert.equal(recovered.message.tool_calls[0].function.name, 'read');
  for (const patch of [{n:2},{tools:[]},{tool_choice:'none'}]) {
    await assert.rejects(read(tool).api.storedCompletion(ID, {...rules,...patch}), ProtocolError);
  }
  for (const opts of [{status:206},{contentType:'text/event-stream'},{extraHeaders:[['content-range','bytes 0-9/10']]}]) {
    await assert.rejects(read(jsonResponse(), opts).api.storedCompletion(ID, input), ProtocolError);
  }
  for (const id of ['', 'a/b', 'a?b', 'a\n', 'a'.repeat(129), null]) {
    await assert.rejects(api.storedCompletion(id, {model:MODEL,store:true}), ProtocolError);
  }
  for (const patch of [{store:false},{request_id:'wrong'},{parse_response:null},
    {parse_response:false,tool_choice:'auto'}]) {
    await assert.rejects(api.storedCompletion(ID, {...input,...patch}), ProtocolError);
  }
  await assert.rejects(api.storedCompletion(ID, input, {signal:AbortSignal.abort()}));
  assert.equal(requests.length, 1);
  const absent = read({error:{code:'object_not_found'}}, {status:404});
  await assert.rejects(absent.api.storedCompletion(ID, input), {status:404});
  assert.equal(absent.requests.length, 1);
  assert.equal(absent.requests[0].method, 'GET');
});

test('thinking limit, visible field and prediction counters belong to the submitted Chat', async () => {
  const frames = streamEvents();
  frames[1].choices[0].delta.reasoning = 'sample';
  frames.at(-1).usage = { ...COUNTS, completion_tokens_details: { reasoning_tokens: 1 },
    q4t_thinking_budget: { limit: 0, consumed: 0, forced_closure_tokens: 1 } };
  const body = { ...request(true), thinking_token_budget: 0, reasoning_field: 'reasoning' };
  const run = req => client(encode(frames), { stream: true }).api.chat(req);
  assert.ok(await run(body));
  assert.ok(await run({ ...body, thinking_token_budget: new ExactJsonNumber('0.00') }));
  for (const change of [{ thinking_token_budget: false }, { thinking_token_budget: 1 },
    { thinking_token_budget: null }, { include_reasoning: false },
    { reasoning_field: 'reasoning_content' }]) {
    await assert.rejects(run({ ...body, ...change }), ProtocolError);
  }
  frames.pop();
  assert.ok(await run({ ...body, stream_options: { include_usage: false } }));
  await assert.rejects(run({ ...body, stream_options: {}, include_reasoning: false }), ProtocolError);

  const json = jsonResponse();
  const ask = req => client(Buffer.from(JSON.stringify(json))).api.chat(req);
  const pred = { ...request(false), max_tokens: 128, prediction: { type: 'content', content: '' } };
  delete pred.max_completion_tokens;
  await assert.rejects(ask(pred), ProtocolError);
  json.usage = { ...COUNTS, completion_tokens_details: { accepted_prediction_tokens: 0,
    rejected_prediction_tokens: 0 } };
  assert.ok(await ask(pred));
  await assert.rejects(ask({ ...pred, prediction: null }), ProtocolError);
});

test('stream null uses JSON and the parsed request mode is checked before sending', async () => {
  const wire = Buffer.from(JSON.stringify(jsonResponse()));
  const base = request(false);
  delete base.stream;
  for (const mode of [{}, { stream: false }, { stream: null }]) {
    for (const options of [{}, { stream_options: null }]) {
      const body = { ...base, ...mode, ...options };
      const run = client(wire);
      assert.equal((await run.api.chat(body)).message.content, '中文710003');
      assert.deepEqual(JSON.parse(run.requests[0].body), body);
    }
    const run = client(wire);
    await assert.rejects(run.api.chat({ ...base, ...mode, stream_options: {} }), ProtocolError);
    assert.equal(run.requests.length, 0);
  }
  for (const patch of [...[0, 1, '', 'false', [], {}].map(stream => ({ stream })),
    { parse_response: null }, { parse_response: 1 }, { messages: 'q' }]) {
    const run = client(wire);
    await assert.rejects(run.api.chat({ ...base, ...patch }), ProtocolError);
    assert.equal(run.requests.length, 0);
  }
  assert.equal(Object.hasOwn(makeRequest(base.messages, { stream: null }), 'stream_options'), false);
  assert.throws(() => makeRequest(base.messages, { stream: false, stream_options: {} }), ProtocolError);
});

test('explicit parallel functions use IDs even for one named call', async () => {
  for (const streaming of [false, true]) {
    const base = readRequest(streaming, true);
    const enabled = {...base, parallel_tool_calls:true};
    const named = {...enabled, function_call:{name:'read'}};
    const calls = toolMessage().tool_calls;
    function read(body, items) {
      const finish = items.length ? 'tool_calls' : 'function_call';
      const message = items.length ? {tool_calls:items} : {function_call:calls[0].function};
      const delta = items.length ? {tool_calls:items.map((item, index) => ({index, ...item}))} : message;
      const bytes = streaming ? encode([event({role:'assistant', ...delta}),
        event({}, finish), streamEvents().at(-1)]) :
        Buffer.from(JSON.stringify(jsonResponse({role:'assistant', content:null, ...message}, finish)));
      return client(bytes, {contentType:streaming ? 'text/event-stream' : 'application/json'}).api.chat(body);
    }
    const result = await read(enabled, calls);
    assert.deepEqual(appendToolResults([], result, {b:'B', a:'A'}).slice(-2), [
      {role:'tool', tool_call_id:'a', content:'A'}, {role:'tool', tool_call_id:'b', content:'B'}]);
    assert.equal((await read(named, [calls[0]])).finish_reason, 'tool_calls');
    for (const controls of [base, {...base, parallel_tool_calls:false}]) {
      assert.equal((await read(controls, [])).finish_reason, 'function_call');
      await assert.rejects(read(controls, [calls[0]]), ProtocolError);
    }
    for (const controls of [named, {...enabled, function_call:'none'},
      {...enabled, parallel_tool_calls:null}, {...enabled, tools:[]}]) {
      await assert.rejects(read(controls, calls), ProtocolError);
    }
    await assert.rejects(read(enabled, []), ProtocolError);
  }
});

test('offline raw Chat obeys tool controls even for a plain text terminal', () => {
  const { result } = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse())));
  const { messages, tools } = readRequest(false);
  for (const base of [{parse_response:false}, {parse_response:false, messages}]) {
    validateToolSelection({...base, tools}, result);
    for (const extra of [{tool_choice:'auto'}, {parallel_tool_calls:false}, {functions:[{name:'read'}]},
      {tools:[{type:'function', function:{name:'read', strict:true}}]},
      {tools:[{type:'custom', custom:{name:'read'}}]}])
      assert.throws(() => validateToolSelection({...base, ...extra}, result), ProtocolError);
  }
  validateToolSelection({prompt:'q'}, result);
  assert.throws(() => validateToolSelection({prompt:'q', tools}, result), ProtocolError);
});

test('Chat rejects malformed current controls before submission, lookup or dispatch', async () => {
  const fn = readRequest(false).tools[0], custom = { type:'custom', custom:{ name:'read' } };
  const rich = { type:'function', function:{name:'read', description:'lookup'} };
  const old = { role:'assistant', function_call:{name:'old',arguments:'{}'} };
  const base = { ...readRequest(false), store:true, messages:[
    old, {role:'function', name:'old', content:null}, {role:'user', content:'q'}] };
  const raw = Buffer.from(JSON.stringify(jsonResponse(toolMessage(), 'tool_calls')));
  const { result } = parseJsonWire(raw), { api, requests } = client(raw);
  for (const patch of [
    {tool_choice:null}, {tools:null, functions:[]},
    {tools:null, functions:[fn.function], function_call:rich.function},
    {tool_choice:rich}, {tool_choice:{...fn, custom:custom.custom}},
    {tool_choice:{type:'allowed_tools', allowed_tools:{mode:'auto', tools:[rich]}}},
    {tool_choice:{type:'allowed_tools', allowed_tools:{mode:'auto', tools:[fn], extra:null}}},
    {tools:[fn, custom]}, {tools:[{...fn, extra:null}]},
    {tools:[{...fn, function:{name:'read', strict:1}}]},
    {tools:[{...fn, function:{name:'read', parameters:null}}]},
    {tools:[{...fn, function:{name:'read', parameters:new ExactJsonNumber('2')}}]},
    {tools:[{...fn, function:{name:'read', parameters:{properties:new ExactJsonNumber('1')}}}]},
    {tools:Array.from({length:129}, (_, i) => ({type:'function', function:{name:'f' + i}}))},
  ]) {
    const input = {...base, ...patch};
    assert.throws(() => validateToolSelection(input, result), ProtocolError);
    await assert.rejects(api.chat(input), ProtocolError);
    await assert.rejects(api.createStoredCompletion(input, creationOptions()), ProtocolError);
    await assert.rejects(api.recoverStoredCompletion(input, creationOptions()), ProtocolError);
    await assert.rejects(api.storedCompletion(ID, input), ProtocolError);
  }
  assert.equal(requests.length, 0);
});

test('tool compilation and legacy selection follow the current turn', () => {
  const fn = readRequest(false).tools[0], tools = [fn, {type:'function', function:{name:'查资料'}}];
  const msg = toolMessage();
  msg.tool_calls.length = 1;
  const reply = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))).result;
  const final = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse()))).result;
  validateToolSelection({tools}, reply);
  for (const tool_choice of ['none', {type:'allowed_tools', allowed_tools:{mode:'auto', tools:[]}}])
    validateToolSelection({tools, tool_choice}, final);
  for (const controls of [{tool_choice:fn}, {parallel_tool_calls:false},
    {response_format:{type:'json_object'}}, {tool_choice:'required'}])
    assert.throws(() => validateToolSelection({tools, ...controls}, reply), /constrained/);
  const legacy = {functions:[fn.function], tools:null, tool_choice:null};
  const old = {role:'assistant', content:null, function_call:msg.tool_calls[0].function};
  const raw = Buffer.from(JSON.stringify(jsonResponse(old, 'function_call')));
  validateToolSelection(legacy, parseJsonWire(raw).result);
  validateToolSelection({...legacy, parallel_tool_calls:true}, reply);
  assert.throws(() => validateToolSelection(legacy, reply), ProtocolError);
});

test('selection binds the original request to the whole batch before dispatch', async () => {
  const raw = Buffer.from(JSON.stringify(jsonResponse(toolMessage(), 'tool_calls')));
  const other = {type:'function', function:{name:'other'}};
  const declared = [...readRequest(false).tools, other];
  for (const fields of [{}, {tools:[]}, {tools:declared, tool_choice:'none'},
    {tools:declared, parallel_tool_calls:false}, {tools:declared, tool_choice:other},
    {tools:declared, tool_choice:declared[0]}, {functions:[{name:'read'}]},
    {tools:[{type:'custom', custom:{name:'read'}}]}, {tools:declared, tool_choice:{
      type:'allowed_tools', allowed_tools:{mode:'auto', tools:[other]}}}]) {
    const run = client(raw);
    const body = structuredClone({...request(false), ...fields});
    await assert.rejects(run.api.chat(body, {sink() {
      if (body.tool_choice?.allowed_tools) body.tool_choice.allowed_tools.tools.push(declared[0]);
      body.tools = declared;
      body.parallel_tool_calls = true;
      delete body.tool_choice;
    }}), error => error instanceof ProtocolError && error.capture[0].raw.equals(raw));
    assert.equal(run.requests.length, 1);
  }
});

test('a required call applies to each successful choice and allows refusal and partial output', async () => {
  const body = {...readRequest(false), tool_choice:'required'};
  for (const [msg, finish] of [[{role:'assistant', content:null, refusal:'denied'}, 'stop'],
    [{role:'assistant', content:''}, 'content_filter'], [toolMessage(),'length']]) {
    const result = await client(Buffer.from(JSON.stringify(jsonResponse(msg,finish)))).api.chat(body);
    assert.equal(result.finish_reason, finish);
    assert.throws(() => prepareToolCalls(result, {read() {}}), ProtocolError);
  }
  const batch = jsonResponse(toolMessage(), 'tool_calls');
  batch.choices.push({...jsonResponse().choices[0], index:1});
  await assert.rejects(client(Buffer.from(JSON.stringify(batch))).api.chat({...body,n:2}),
    /missing required tool call/);
});

test('only the requested HTTP success contract can return a tool turn or model list', async () => {
  const tool = toolMessage();
  for (const [raw, stream, call] of [
    [Buffer.from(JSON.stringify(jsonResponse(tool, 'tool_calls'))), false, api => api.chat(readRequest(false))],
    [encode([event({ role: 'assistant', tool_calls: tool.tool_calls.map((call, index) => ({ ...call, index })) }),
      event({}, 'tool_calls'), streamEvents().at(-1)]), true, api => api.chat(readRequest(true))],
    [Buffer.from(JSON.stringify({ object: 'list', data: [{ id: MODEL }] })), false, api => api.models()],
  ]) {
    const type = stream ? 'text/event-stream' : 'application/json';
    const valid = client(raw, { contentType: type + '; charset=utf-8' });
    await call(valid.api);
    assert.equal(valid.requests.length, 1);
    for (const [status, contentType, extraHeaders] of [[201, type], [202, type], [206, type],
      [200, stream ? 'text/plain' : 'application/problem+json'],
      [200, type, [['Content-Range', 'bytes 0-9/1000']]],
      [200, type + '; charset=utf-8', [['Content-Type', 'text/plain']]],
      [200, type + '; charset=utf-8, text/plain']]) {
      const run = client(raw, { status, contentType, extraHeaders });
      await assert.rejects(call(run.api), error => {
        const capture = error.capture?.[0];
        return error instanceof ProtocolError && capture?.status === status && capture.raw.equals(raw) &&
          capture.transport_eof && capture.automatic_retry === false;
      });
      assert.equal(run.requests.length, 1);
    }
  }
});

test('a falsy error field cannot be mixed with a successful JSON or stream event', () => {
  for (const error of [null, false, 0, '']) {
    const response = { ...jsonResponse(toolMessage(), 'tool_calls'), error };
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(response))), ProtocolError);
    const events = streamEvents();
    events.at(-1).error = error;
    assert.throws(() => parseSseWire(encode(events)), ProtocolError);
  }
});

test('Chat checks both credentials before Fetch and permits an omitted pair', async () => {
  for (const stream of [false, true]) {
    const bytes = stream ? encode(streamEvents()) : Buffer.from(JSON.stringify(jsonResponse()));
    const base = request(stream);
    delete base.request_id;
    delete base.cancel_token;
    const ok = client(bytes, { stream });
    assert.equal((await ok.api.chat(base)).id, ID);
    assert.deepEqual(JSON.parse(ok.requests[0].body), base);
    for (const patch of [{ request_id: ID }, { cancel_token: HEX },
      { request_id: null, cancel_token: null },
      ...['', 'x'.repeat(129), 'a\n', 'chatcmpl-auto-x', 'cmpl-auto-y', 1]
        .map(request_id => ({ request_id, cancel_token: HEX })),
      ...[null, true, '0'.repeat(63), 'A'.repeat(64)]
        .map(cancel_token => ({ request_id: ID, cancel_token }))]) {
      const run = client(bytes, { stream });
      await assert.rejects(run.api.chat({ ...base, ...patch }), /cancellation credentials/);
      await assert.rejects(run.api.preflight({ ...base, ...patch }), /cancellation credentials/);
      assert.equal(run.requests.length, 0);
    }
  }
});

test('request deadline follows the native integer range independently of the transaction timer', async () => {
  const base = request(false);
  const bytes = Buffer.from(JSON.stringify(jsonResponse()));
  assert.equal(makeRequest(base.messages).request_timeout_ms, 120000);
  for (const value of [1, 1200001, 10800000, 1n, new ExactJsonNumber('108e5')]) {
    const run = client(bytes, { timeoutMs: 5000 });
    const body = makeRequest(base.messages, { ...base, request_timeout_ms: value });
    await run.api.chat(body);
    assert.equal(run.api.timeoutMs, 5000);
    assert.equal(JSON.parse(run.requests[0].body).request_timeout_ms, Number(value));
  }
  const run = client(bytes, { timeoutMs: 10810000 });
  for (const value of [null, false, true, -1, 0, 1.5, '1', [], {}, 10800001,
    new ExactJsonNumber('1.0000000000000001'), new ExactJsonNumber('10800000.0000000001')]) {
    const body = { ...base, request_timeout_ms: value };
    assert.throws(() => makeRequest(base.messages, body), /invalid request deadline/);
    await assert.rejects(run.api.chat(body), /invalid request deadline/);
    await assert.rejects(run.api.preflight(body), /invalid request deadline/);
  }
  await assert.rejects(run.api.preflight({ ...base, stream: false, stream_options: {} }), /stream_options/);
  assert.equal(run.requests.length, 0);
  assert.throws(() => client(bytes, { timeoutMs: 10810001 }), /invalid total deadline/);
});

test('explicit cancel projects only the original credentials and accepts the native 202', async () => {
  const bytes = Buffer.from('{"cancel_requested":true}');
  const { api, requests } = client(bytes, { status: 202, contentType: 'application/json; charset=utf-8' });
  const body = { ...request(true), request_id: 'a'.repeat(128) };
  const pending = api.cancel(body);
  body.cancel_token = '1'.repeat(64);
  body.request_id = 'reused';
  assert.deepEqual(await pending, { cancel_requested: true });
  assert.equal(requests.length, 1);
  assert.equal(new URL(requests[0].url).pathname, '/v1/requests/cancel');
  assert.equal(requests[0].method, 'POST');
  assert.deepEqual(JSON.parse(requests[0].body), { request_id: 'a'.repeat(128), cancel_token: HEX });
});

test('cancel rejects ambiguous success and never retries a failed request', async () => {
  const good = '{"cancel_requested":true}';
  for (const [status, raw, contentType] of [[200, good], [202, good, 'text/plain'],
    [404, '{"error":{"code":"request_not_found"}}'], [503, '{"error":{"code":"unavailable"}}'],
    ...['{"status":"cancelling"}', '{"cancel_requested":false}', '{"cancel_requested":1}',
      '{"cancel_requested":false,"cancel_requested":true}', '{"cancel_requested":true,"error":null}',
      '{"cancel_requested":true,"request_id":"other"}', '{}', 'null'].map(value => [202, value])]) {
    const { api, requests } = client(Buffer.from(raw), { status, contentType });
    await assert.rejects(api.cancel(request(false)), error =>
      status >= 400 ? error.status === status : error instanceof ProtocolError);
    assert.equal(requests.length, 1);
  }
});

test('cancel fails locally on invalid credentials or local abort', async () => {
  const { api, requests } = client(Buffer.from('{}'), { status: 202 });
  const body = request(false);
  for (const value of [null, {}, ...['', 1, 'a.', 'a'.repeat(129), 'cmpl-auto-1', 'chatcmpl-auto-2']
    .map(request_id => ({ ...body, request_id })),
  ...['0'.repeat(63), 'A'.repeat(64), true].map(cancel_token => ({ ...body, cancel_token }))]) {
    await assert.rejects(api.cancel(value), ProtocolError);
  }
  await assert.rejects(api.cancel(body, { signal: AbortSignal.abort() }), /aborted/);
  assert.equal(requests.length, 0);
});

test('Chat charges JSON keys, preflight envelope and recovery marker before network I/O', async () => {
  const valueCount = x => x === null || typeof x !== 'object' ? 1 :
    1 + Object.values(x).reduce((sum, v) => sum + valueCount(v) + (Array.isArray(x) ? 0 : 1), 0);
  const input = { ...request(false), store: true, messages: [{ role: 'user', content: [] }] };
  const padding = input.messages[0].content;
  // A type-less text part costs three values. Adjust the remainder with name and user.
  for (const field of ['name', 'user']) {
    if ((65536 - valueCount(input)) % 3 === 0) break;
    (field === 'user' ? input : input.messages[0])[field] = 'test';
  }
  const part = { text: 'a' };
  padding.push(...Array((65536 - valueCount(input)) / 3).fill(part));
  assert.equal(valueCount(input), 65536);
  assert.doesNotThrow(() => stringifyJson(input));
  const { api, requests } = client(Buffer.from(JSON.stringify(jsonResponse())));
  await assert.rejects(api.preflight(input), /JSON complexity/);
  await assert.rejects(api.recoverStoredCompletion(input, creationOptions()), /JSON complexity/);
  padding.push(part);
  assert.throws(() => stringifyJson(input), /JSON complexity/);
  await assert.rejects(api.chat(input), /JSON complexity/);
  assert.equal(requests.length, 0);
  padding.pop();
  await api.chat(input);
  assert.equal(requests.length, 1);
  assert.deepEqual(JSON.parse(requests[0].body), input);
});

test('read-only preflight distinguishes exact, pre-ASR and unbound historical plans', async () => {
  const path = new URL('../../../docs/evidence/serve-chat-audio-projection-fix-20261118/http-02-preflight.wire', import.meta.url);
  const old = JSON.parse(readFileSync(path));
  const req = { model: 'voice', messages: [{ role: 'user', content: [{ type: 'input_audio' }] }] };
  const current = { ...old, model: MODEL, requested_model: 'voice', protocol_source_sha256: HEX };
  async function check(plan, input = req, options = {}) {
    const { api, requests } = client(Buffer.from(JSON.stringify(plan)));
    try {
      return await api.preflight(input, { includePrompt: true, includeTokenIds: true, ...options });
    } finally {
      assert.equal(requests.length, 1);
      assert.equal(new URL(requests[0].url).pathname, '/v1/chat/preflight');
      assert.deepEqual(JSON.parse(requests[0].body), { request: input, include_prompt: true, include_token_ids: true });
    }
  }
  assert.deepEqual(await check(old), old);
  assert.deepEqual(await check(current, req, { protocolSha256: HEX }), current);
  const exact = { object: 'q4t.chat.preflight', profile: old.profile, model: MODEL, protocol_source_sha256: HEX,
    requested_model: 'voice', prompt_tokens: 2, prompt: 'text', token_ids: [1, 2], execution_guaranteed: false };
  assert.deepEqual(await check(exact, { model: 'voice', prompt: 'text' }), exact);
  for (const change of [{ input: { ...old.input, tokens: 0 } }, { checks: { ...old.checks, gpu_executed: 0 } },
    { audio: { parts: 2, transcribed: false } }, { token_ids: [] }, { prompt_tokens: 12288 }, { admission: {} },
    { execution_guaranteed: true }, { output: { ...old.output, reserved_tokens: true } }, { model: MODEL }])
    await assert.rejects(check({ ...old, ...change }), ProtocolError);
  await assert.rejects(check(old, {}), ProtocolError);
  await assert.rejects(check(old, req, { protocolSha256: HEX }), ProtocolError);
  await assert.rejects(check(current, req, { protocolSha256: 'b'.repeat(64) }), ProtocolError);
  await assert.rejects(check({ ...current, requested_model: 'another' }), ProtocolError);
  for (const extra of [{ token_ids: [1] }, { prompt_bytes: 9 }, { moderation: { scores_executed: true } },
    { file_preparation: { snapshots_persisted: false, model_steps: 1 } }, { admission: { slot_reserved: true } }])
    await assert.rejects(check({ ...exact, ...extra }, { model: 'voice' }), ProtocolError);
});

test('preflight preserves signed 64-bit seeds and large requested token previews', async () => {
  const req = { model: MODEL, prompt: 'q', seed: 9223372036854775807n };
  const plan = { object: 'q4t.chat.preflight', profile: 'q4t-preflight-v1', model: MODEL,
    protocol_source_sha256: HEX, execution_guaranteed: false, sampling: { seed: null },
    prompt_tokens: 70000, token_ids: Array(70000).fill(42) };
  const api = new ChatClient(OpenAI, { fetchImpl: async (_, init) => {
    assert.match(init.body, /"seed":922337203685477580[67][,}]/);
    return Response.json({ ...plan, sampling: { seed: JSON.rawJSON('9223372036854775807') } });
  } });
  const result = await api.preflight(req, { includeTokenIds: true });
  assert.equal(result.token_ids.length, 70000);
  assert.equal(result.sampling.seed.lexeme, '9223372036854775807');
  await assert.rejects(api.preflight({ ...req, seed: req.seed - 1n }, { includeTokenIds: true }), /seed mismatch/);
});

function toolMessage() {
  return { role: 'assistant', content: null, tool_calls: ['a', 'b'].map(id => ({ id,
    type: 'function', function: { name: 'read', arguments: JSON.stringify({ path: 'docs/MODEL.md', start_line: 1, line_count: 8 }) } })) };
}

test('default Chat streams return complete calls with no fabricated usage', async () => {
  const call = toolMessage().tool_calls[0];
  const events = [event({ role: 'assistant' }), event({ tool_calls: [{ index: 0, ...call }] }),
    event({}, 'tool_calls')];
  const wire = encode(events);
  const base = { model: MODEL, messages: [{ role: 'user', content: 'q' }], tools: readRequest(true).tools, stream: true };
  for (const fields of [{}, { stream_options: null }, { stream_options: {} },
    { stream_options: { include_usage: false } }, { stream_options: { include_obfuscation: false } }]) {
    const body = { ...base, ...fields };
    const run = client(wire, { stream: true });
    const result = await run.api.chat(body);
    assert.deepEqual(JSON.parse(run.requests[0].body), body);
    assert.equal(result.usage, null);
    assert.deepEqual(result.message.tool_calls, [call]);
    assert.equal(result.id, ID);
  }
  for (const fields of [{ stream_options: { include_usage: true } }, { request_id: 'different' }]) {
    await assert.rejects(client(wire, { stream: true }).api.chat({ ...base, ...fields }), ProtocolError);
  }
  const counted = { ...base, stream_options: { include_usage: true } };
  const pending = client(wire, { stream: true }).api.chat(counted);
  counted.stream_options.include_usage = false;
  await assert.rejects(pending, ProtocolError);
  for (const options of [{ include_usage: 0 }, { include_obfuscation: null }, { unknown: true }]) {
    const run = client(wire, { stream: true });
    await assert.rejects(run.api.chat({ ...base, stream_options: options }), ProtocolError);
    assert.equal(run.requests.length, 0);
  }
  assert.throws(() => parseSseWire(wire), ProtocolError);
  for (const partial of [encode(events, false), encode(events.slice(0, -1))])
    assert.throws(() => parseSseWire(partial, { requireUsage: false }), ProtocolError);
});

test('optional stream usage still checks counts and non-stream completions', () => {
  const frames = streamEvents().slice(0, -1);
  for (const frame of frames) frame.choices.push({ ...frame.choices[0], index: 1 });
  const read = events => parseSseWire(encode(events), { requireUsage: false }).result;
  assert.equal(read(frames).choices.length, 2);
  assert.equal(read(frames).usage, null);
  const terminal = streamEvents().at(-1);
  assert.deepEqual(read([...frames, terminal]).usage, COUNTS);
  assert.throws(() => read([...frames, { ...terminal, usage: { total_tokens: 0 } }]), ProtocolError);
  assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify({ ...jsonResponse(), usage: null }))), ProtocolError);
});

test('SSE framing accepts CR, LF, CRLF and one initial BOM', () => {
  const original = encode(streamEvents());
  const expected = parseSseWire(original);
  assert.deepEqual(parseSseWire(original.subarray(0, -1)), expected);
  const frames = original.toString().split('\r\n\r\n').slice(0, -1);
  for (const endings of [['\r'], ['\n'], ['\r\n'], ['\r', '\r\n', '\n']]) {
    const body = '\uFEFF' + frames.map((frame, i) =>
      frame + endings[i % endings.length].repeat(2)).join('');
    assert.deepEqual(parseSseWire(Buffer.from(body)), expected);
    const last = endings[(frames.length - 1) % endings.length];
    assert.throws(() => parseSseWire(Buffer.from(body.slice(0, -last.length))), ProtocolError);
  }
  for (const prefix of ['\uFEFF\uFEFF', ':ok\r\r\uFEFF'])
    assert.throws(() => parseSseWire(Buffer.concat([Buffer.from(prefix), original])), ProtocolError);
});

test('SSE event limit counts original BOM and delimiter bytes', () => {
  const original = encode(streamEvents());
  for (const ending of ['\r', '\n', '\r\n']) {
    const prefix = '\uFEFF:';
    const padding = 'x'.repeat(MAX_EVENT_BYTES - Buffer.byteLength(prefix) - 2 * ending.length);
    const wire = extra => Buffer.concat([Buffer.from(prefix + padding + extra + ending.repeat(2)), original]);
    assert.equal(parseSseWire(wire('')).result.message.content, '中文710003');
    assert.throws(() => parseSseWire(wire('x')), ProtocolError);
  }
});

test('Chat stream obfuscation preserves SDK deltas and explicit request options', async () => {
  const events = streamEvents();
  for (const value of events) if (value.choices.length) value.obfuscation = 'a1'.repeat(127);
  const wire = encode(events);
  assert.equal(parseSseWire(wire).result.message.content, '中文710003');
  for (const padding of [true, false]) {
    const body = request(true);
    body.stream_options.include_obfuscation = padding;
    const { api, requests } = client(wire, { stream: true });
    const result = await api.chat(body);
    assert.equal(result.message.content, '中文710003');
    assert.deepEqual(result.usage, COUNTS);
    assert.deepEqual(JSON.parse(requests[0].body).stream_options,
      { include_usage: true, include_obfuscation: padding });
  }
});

test('refusal JSON and streaming SDK preserve history and actual probabilities', async () => {
  const message = { role: 'assistant', content: null, refusal: '不能提供✅' };
  const probability = { token: '不能提供✅', logprob: -0.5, bytes: [...Buffer.from('不能提供✅')], top_logprobs: [] };
  const json = jsonResponse(message);
  json.choices[0].logprobs = { content: null, refusal: [probability] };
  const delta = event({ refusal: message.refusal });
  delta.choices[0].logprobs = json.choices[0].logprobs;
  const terminal = event({}, 'stop');
  terminal.choices[0].logprobs = { content: null, refusal: [] };
  const events = [event({ role: 'assistant', content: '' }), delta, terminal,
    { ...event({}), choices: [], usage: COUNTS }];
  const left = client(Buffer.from(JSON.stringify(json)));
  const right = client(encode(events), { stream: true });
  await assert.rejects(client(encode(events), { stream: true }).api.chat(request(true)),
    /unexpected Chat logprobs/);
  const a = await left.api.chat({ ...request(false), logprobs: true });
  const b = await right.api.chat({ ...request(true), logprobs: true });
  assert.deepEqual(a.message, b.message);
  assert.deepEqual(b.logprobs, json.choices[0].logprobs);
  assert.deepEqual(appendFinal([], b), [message]);
  assert.throws(() => prepareToolCalls(b, {}), ProtocolError);
});

test('length preserves modern, custom and legacy tool output without authorizing a turn', async () => {
  for (const [type, input] of [['function', '{"key":"audit"}'], ['function', '{"key":'],
    ['custom', 'READ docs/'], ['legacy', '{"key":"audit"}'], ['legacy', '{"key":']]) {
    const payload = type === 'custom' ? { name: 'read', input } : { name: 'read', arguments: input };
    const call = { id: 'call-0', type, [type]: payload };
    const fields = type === 'legacy' ? { function_call: payload } : { tool_calls: [call] };
    const delta = type === 'legacy' ? fields : { tool_calls: [{ index: 0, ...call }] };
    const json = Buffer.from(JSON.stringify(jsonResponse({ role: 'assistant', content: null, ...fields }, 'length')));
    const wire = encode([event({ role: 'assistant', content: '' }), event(delta),
      event({}, 'length'), streamEvents().at(-1)]);
    for (const [bytes, stream] of [[json, false], [wire, true]]) {
      const result = await client(bytes, { stream }).api.chat(request(stream));
      assert.equal(result.finish_reason, 'length');
      for (const [key, value] of Object.entries(fields)) assert.deepEqual(result.message[key], value);
      let validations = 0;
      const registry = { read: () => { validations++; } };
      assert.throws(() => prepareToolCalls(result, registry, registry), ProtocolError);
      assert.throws(() => appendToolResults([], result, { [type === 'legacy' ? 'read' : call.id]: 'answer' }), ProtocolError);
      assert.throws(() => appendFinal([], result), ProtocolError);
      assert.equal(validations, 0);
    }
  }
});

test('the length terminal still requires typed arguments and a consistent tool identity', () => {
  const functionCall = { id: 'a', type: 'function', function: { name: 'read', arguments: '{"path":' } };
  const read = (calls, finish) => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(
    { role: 'assistant', content: null, tool_calls: calls }, finish))));
  assert.throws(() => read([functionCall], 'tool_calls'), ProtocolError);
  assert.throws(() => read([functionCall, functionCall], 'length'), ProtocolError);
  assert.throws(() => read([{ ...functionCall, function: { name: 'read', arguments: null } }], 'length'), ProtocolError);
  assert.throws(() => read([{ ...functionCall, function: { name: 'read', arguments: '{}' } }], 'stop'), ProtocolError);
});

test('refusal truncation or mixed tool output cannot be executed', async () => {
  const events = [event({ role: 'assistant', content: '' }), event({ refusal: '不能' }),
    event({}, 'length'), { ...event({}), choices: [], usage: COUNTS }];
  const fixture = client(encode(events), { stream: true });
  const partial = await fixture.api.chat(request(true));
  assert.equal(partial.message.refusal, '不能');
  assert.throws(() => appendFinal([], partial), ProtocolError);
  assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(
    jsonResponse({ ...toolMessage(), refusal: 'no' }, 'tool_calls')))), ProtocolError);
  assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(
    jsonResponse({ role: 'assistant', content: null, refusal: false })))), ProtocolError);
});

test('SSE cannot redirect a started tool on receipt, dispatch or prefix recovery', async () => {
  for (const kind of ['function', 'custom', 'legacy']) {
    const key = kind === 'custom' ? 'input' : 'arguments';
    const finish = kind === 'legacy' ? 'function_call' : 'tool_calls';
    const defs = [{ name: 'read' }, { name: 'read_more' }];
    const body = { ...request(true), store: true, ...(kind === 'legacy' ? { functions: defs } :
      { tools: defs.map(item => ({ type: kind, [kind]: item })) }) };
    function parts(first, second) {
      return [event({ role: 'assistant' }), ...[first, second].map((payload, index) =>
        event(kind === 'legacy' ? { function_call: payload } :
          { tool_calls: [{ index: 0, ...(index ? {} : { id: 'c', type: kind }), [kind]: payload }] }))];
    }
    const wire = parts => encode([...parts, event({}, finish), streamEvents().at(-1)]);
    const prefix = parts({ [key]: '{', name: 'read' }, { name: '_more', [key]: '}' });
    const bytes = wire(prefix);
    const { result } = parseSseWire(bytes);
    let count = 0;
    const registry = { read: () => { count++; }, read_more: () => { count++; } };
    assert.throws(() => prepareToolCalls(result, registry, registry), /name changed/);
    assert.equal(count, 0);
    assert.throws(() => validateToolSelection(body, result, { preserveToolArguments: true }), /name changed/);
    const { api, requests } = client(bytes, { stream: true });
    await assert.rejects(api.chat(body), /name changed/);
    assert.equal(requests.length, 1);
    await assert.rejects(api.storedCompletion(ID, body, { receivedSse: encode(prefix, false) }), /name changed/);
    assert.equal(requests.length, 1);
    for (const valid of [
      parts({ name: 'read', [key]: '' }, { [key]: '{}', name: '_more' }),
      parts({ name: 'rea', [key]: '{' }, { name: 'd_more', [key]: '}' }),
      parts({ name: 'read_more', [key]: '{' }, { name: '', [key]: '}' })]) {
      const accepted = await client(wire(valid), { stream: true }).api.chat(body);
      assert.equal(prepareToolCalls(accepted, registry, registry)[0].name, 'read_more');
    }
  }
});

test('Chat GET and replay keep both name boundaries until dispatch', async () => {
  for (const kind of ['function', 'legacy', 'custom']) {
    const key = kind === 'custom' ? 'input' : 'arguments';
    const finish = kind === 'legacy' ? 'function_call' : 'tool_calls';
    const defs = [{ name: 'read_more' }];
    const body = { ...request(true), store: true, ...(kind === 'legacy' ? { functions: defs } :
      { tools: defs.map(item => ({ type: kind, [kind]: item })) }) };
    const fields = (payload, index) => kind === 'legacy' ? { function_call: payload } :
      { tool_calls: [{ ...(index === undefined ? {} : { index: 0 }),
        ...(index === 1 ? {} : { id: 'c', type: kind }), [kind]: payload }] };
    const parts = (first, suffix) => [event({ role: 'assistant' }),
      event(fields({ name: first, [key]: '{' }, 0)), event(fields({ name: suffix, [key]: '}' }, 1))];
    const receivedSse = encode(parts('read', '_more'), false);
    const replay = encode([...parts('read_', 'more'), event({}, finish), streamEvents().at(-1)]);
    const msg = { role: 'assistant', content: null, ...fields({ name: 'read_more', [key]: '{}' }) };
    for (const lookup of [false, true]) {
      const { api } = client(lookup ? replay : Buffer.from(JSON.stringify(jsonResponse(msg, finish))),
        { stream: lookup });
      const result = lookup ? await api.recoverStoredCompletion(body, { ...creationOptions(), receivedSse }) :
        await api.storedCompletion(ID, body, { receivedSse });
      let count = 0;
      const check = () => { count++; };
      for (const name of lookup ? ['read', 'read_'] : ['read']) {
        const registry = { [name]: check, read_more: check };
        assert.throws(() => prepareToolCalls(result, registry, registry), /name changed/);
      }
      assert.equal(count, 0);
      prepareToolCalls(result, { read_more: check }, { read_more: check });
      assert.equal(count, 1);
    }
  }
});

test('Chat GET only binds a name boundary to its original choice', async () => {
  const input = { ...request(true), store: true, n: 2,
    tools: [{ type: 'function', function: { name: 'read_more' } }] };
  const call = { id: 'one', type: 'function', function: { name: 'read_more', arguments: '{}' } };
  const saved = jsonResponse({ role: 'assistant', content: null, tool_calls: [call] }, 'tool_calls');
  saved.choices.unshift({ ...saved.choices[0], index: 1 });
  const events = [event({ role: 'assistant' }),
    event({ tool_calls: [{ ...call, index: 0, function: { name: 'read', arguments: '{' } }] }),
    event({ tool_calls: [{ index: 0, function: { name: '_more', arguments: '}' } }] })];
  for (const e of events) e.choices[0].index = 1;
  const { api } = client(Buffer.from(JSON.stringify(saved)));
  const result = await api.storedCompletion(ID, input, { receivedSse: encode(events, false) });
  let count = 0;
  const registry = { read: () => { count++; }, read_more: () => { count++; } };
  assert.throws(() => prepareToolCalls(result.choices[1], registry), /name changed/);
  assert.equal(count, 0);
  prepareToolCalls(result.choices[0], registry);
  assert.equal(count, 1);
});

test('SSE tool name evidence stays with the correct choice and blocks the whole batch', () => {
  const calls = ['{}', '{'].map((args, index) => ({ index, id: 'c' + index, type: 'function',
    function: { name: 'read', arguments: args } }));
  const events = [event({ role: 'assistant' }), event({ tool_calls: calls }),
    event({ tool_calls: [{ index: 1, function: { name: '_more', arguments: '}' } }] }),
    event({}, 'tool_calls')];
  for (const e of events) e.choices[0].index = 1;
  events[0].choices.push(event({ role: 'assistant', content: 'ok' }, 'stop').choices[0]);
  const { result } = parseSseWire(encode(events), { requireUsage: false });
  assert.equal(result.choices[0].message.content, 'ok');
  let count = 0;
  const registry = { read: () => { count++; }, read_more: () => { count++; } };
  assert.throws(() => prepareToolCalls(result.choices[1], registry), /name changed/);
  assert.equal(count, 0);
});

test('legacy function JSON and incremental SSE SDK roundtrip', async () => {
  const fn = { name: 'read', arguments: '{"path":"中国/MODEL.md"}' };
  const message = { role: 'assistant', content: null, function_call: fn };
  const events = [event({ role: 'assistant', content: '' }),
    event({ function_call: { name: 're', arguments: '{' } }),
    event({ function_call: { name: 'ad', arguments: '"path":"中国/' } }),
    event({ function_call: { arguments: 'MODEL.md"}' } }), event({}, 'function_call'),
    { ...event({}), choices: [], usage: COUNTS }];
  const left = client(Buffer.from(JSON.stringify(jsonResponse(message, 'function_call'))));
  const right = client(encode(events), { stream: true });
  const a = await left.api.chat(readRequest(false, true)), b = await right.api.chat(readRequest(true, true));
  assert.deepEqual(a.message, b.message);
  const calls = prepareToolCalls(b, { read: value => { assert.equal(value.path, '中国/MODEL.md'); } });
  assert.equal(calls[0].call_id, 'read');
  assert.deepEqual(appendToolResults([], b, { read: '真实记录' }).at(-1),
    { role: 'function', name: 'read', content: '真实记录' });
  assert.throws(() => appendToolResults([], b, { wrong: 'x' }), ProtocolError);
  assert.throws(() => appendFinal([], b), ProtocolError);
});

test('legacy function partial cancellation and mismatched terminal never execute', async () => {
  const partial = [event({ role: 'assistant', content: '' }),
    event({ function_call: { name: 'read', arguments: '{}' } })];
  for (const events of [partial, [...partial, event({}, 'tool_calls')],
      [...partial, event({}, 'stop')], [...partial, { error: { message: 'cancelled',
        type: 'server_error', code: 'cancelled', param: null } }]]) {
    const run = client(encode(events), { stream: true });
    await assert.rejects(run.api.chat(request(true)));
  }
  assert.throws(() => parseSseWire(encode([...partial, event({}, 'function_call'),
    { ...event({}), choices: [], usage: COUNTS }], false)));
});

test('JSON and SSE SDK interpretation agrees with strict captured bytes', async () => {
  const raw = Buffer.from(JSON.stringify(jsonResponse())), sse = encode(streamEvents());
  const left = client(raw), right = client(sse, { stream: true });
  const chunks = [];
  const a = await left.api.chat(request(false)), b = await right.api.chat(request(true), { sink: b => chunks.push(b) });
  assert.equal(a.message.content, '中文710003'); assert.deepEqual(a.message, b.message);
  assert.deepEqual(a.usage, b.usage); assert.deepEqual(Buffer.concat(chunks), sse);
  assert.deepEqual(b.raw, sse); assert.equal(right.requests.length, 1);
  assert.equal(JSON.parse(right.requests[0].body).request_id, ID);
  assert.equal(right.requests[0].redirect, 'error');
});

test('SDK models discovery uses one GET with no unsupported query', async () => {
  const models = { object: 'list', data: [{ id: MODEL, object: 'model', created: 42, owned_by: 'q4t' }] };
  const run = client(Buffer.from(JSON.stringify(models)));
  assert.deepEqual((await run.api.models()).models, models);
  assert.equal(new URL(run.requests[0].url).search, ''); assert.equal(run.requests[0].method, 'GET');
});

test('explicit API key reaches only the request and is absent from client serialization', async () => {
  const apiKey = 'explicit-client-key', run = client(Buffer.from(JSON.stringify(jsonResponse())), { apiKey });
  await run.api.chat(request(false));
  assert.equal(new Headers(run.requests[0].headers).get('authorization'), 'Bearer ' + apiKey);
  assert.equal(run.requests.length, 1);
  assert.ok(!JSON.stringify(run.api).includes(apiKey));
});

test('optional connection settings reject ambiguity and malformed keys before requests', () => {
  for (const apiKey of ['', 'x\r\nInjected: y', '含空格', 'x'.repeat(4097)])
    assert.throws(() => new ChatClient(OpenAI, { apiKey }), ProtocolError);
  for (const options of [{ caFile: 'unused', fetchImpl: async () => {} },
    { connectHost: '127.0.0.1', fetchImpl: async () => {} }])
    assert.throws(() => new ChatClient(OpenAI, options), ProtocolError);
  assert.throws(() => new ChatClient(OpenAI, { caFile: 'unused' }), /CA requires HTTPS/);
  assert.throws(() => new ChatClient(OpenAI, { connectHost: 'host.invalid' }), /connection IP required/);
});

test('capability validation binds protocol and template identities', async () => {
  const file = new URL('../../../docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json', import.meta.url);
  const caps = JSON.parse(JSON.parse(readFileSync(fileURLToPath(file), 'utf8')).raw);
  assert.equal(validateCapabilities(caps, MODEL, caps.protocol_source_sha256).model, MODEL);
  const current = structuredClone(caps);
  current.template.message_profile = 'qwen3.8-openai-v3';
  assert.equal(validateCapabilities(current, MODEL).template.message_profile, 'qwen3.8-openai-v3');
  current.template.message_profile = 'unreviewed';
  assert.throws(() => validateCapabilities(current, MODEL), ProtocolError);
  assert.throws(() => validateCapabilities(caps, MODEL, '0'.repeat(64)), ProtocolError);
  const run = client(Buffer.from(JSON.stringify(caps)));
  assert.equal((await run.api.capabilities()).model, MODEL);
});

test('v4 discovery binds only declared Chat aliases to the served model', async () => {
  const file = new URL('../../../docs/evidence/serve-preflight-20261103/execution-final/business/candidate-mtp/capabilities.json', import.meta.url);
  const caps = JSON.parse(JSON.parse(readFileSync(file, 'utf8')).raw);
  caps.template.message_profile = 'qwen3.8-openai-v4';
  caps.chat.refusal_output = { profile: 'q4t-refusal-v1', chat_json: true, chat_sse: true };
  caps.model_aliases = ['project/voice', '中文', 'a"b\\c', 'a'.repeat(256)];
  for (const name of [MODEL, ...caps.model_aliases])
    assert.equal(validateCapabilities(caps, name, caps.protocol_source_sha256, caps.template.reference_sha256).model, MODEL);
  for (const model_aliases of [null, 'project/voice', {}, [MODEL], ['a', 'a'], ['a b'], ['a\x7f'], [''],
    [42], ['界'.repeat(86)], Array.from({length: 33}, (_, i) => String(i))])
    assert.throws(() => validateCapabilities({ ...caps, model_aliases }, MODEL), ProtocolError);
  for (const name of ['voice', 'project%2Fvoice', 'qwen3-asr-0.6b'])
    assert.throws(() => validateCapabilities(caps, name), ProtocolError);
  for (const patch of [{ chat_json: 1 }, { chat_sse: false }, { profile: 'unknown' }]) {
    const bad = structuredClone(caps);
    Object.assign(bad.chat.refusal_output, patch);
    assert.throws(() => validateCapabilities(bad, 'project/voice'), /refusal/);
  }
  assert.throws(() => validateCapabilities(caps, '中文', undefined, '0'.repeat(64)), /template/);
  for (const tool_choice of ['auto', ['auto', 1]])
    assert.throws(() => validateCapabilities({ ...caps, tools: { ...caps.tools, tool_choice } }, MODEL), /tools/);
  let count = 0;
  const api = new ChatClient(OpenAI, { model: '中文', protocolSha256: caps.protocol_source_sha256,
    templateSha256: caps.template.reference_sha256, fetchImpl: async (url, init) => {
      assert.equal(new URL(url).pathname, '/v1/capabilities');
      assert.equal(init.method, 'GET');
      count++;
      return Response.json(caps);
    } });
  assert.deepEqual(await api.capabilities(), caps);
  assert.equal(count, 1);
});

for (const [name, raw] of [
  ['duplicate object keys', '{"a":1,"a":2}'], ['nested duplicate keys', '{"b":{"a":1,"a":2}}'],
  ['near integer rounding', '{"n":2.0000000000000000001}'], ['unsafe integer', '{"n":9007199254740992}'],
  ['nonfinite number', '{"n":1e999}'], ['unpaired surrogate', '{"s":"\\ud800"}'],
  ['trailing document', '{}{}'], ['trailing comma', '{"a":1,}']]) {
  test('strict JSON rejects ' + name, () => assert.throws(() => parseJson(raw)));
}
test('strict JSON accepts exact integral exponents and harmless prototype keys', () => {
  assert.equal(parseJson('{"n":20e-1}').n, 2);
  assert.equal(parseJson('{"__proto__":{"x":true}}').__proto__.x, true);
  assert.equal({}.x, undefined);
});

const corruptions = {
  'missing DONE': events => encode(events, false),
  'missing usage': events => encode(events.slice(0, -1)),
  'duplicate usage': events => encode([...events, events.at(-1)]),
  'choice after finish': events => encode([...events.slice(0, 3), event({ content: 'late' }), events[3]]),
  'changed ID': events => { events[1].id = 'other'; return encode(events); },
  'changed created': events => { events[1].created++; return encode(events); },
  'changed model': events => { events[1].model = 'other'; return encode(events); },
  'mixed reasoning fields': events => { events[1].choices[0].delta = { reasoning: 'x', reasoning_content: 'x' }; return encode(events); },
  'duplicate role': events => { events[1].choices[0].delta.role = 'assistant'; return encode(events); },
  'data after DONE ignored by SDK': events => Buffer.concat([encode(events), encode([event({ content: 'late' })], false)]),
  'partial last frame': events => encode(events).subarray(0, -2),
  'usage arithmetic': events => { events.at(-1).usage = { ...COUNTS, total_tokens: 999 }; return encode(events); },
};
for (const [name, mutate] of Object.entries(corruptions)) {
  test('reject complete-looking SSE with ' + name, async () => {
    const raw = mutate(streamEvents()), run = client(raw, { stream: true });
    await assert.rejects(run.api.chat(request(true)), error => {
      assert.ok(error instanceof Error); assert.deepEqual(error.capture[0].raw, raw); return true;
    });
    assert.equal(run.requests.length, 1);
  });
}

test('tool result text parts and legacy null use the original call association', () => {
  const msg = toolMessage(), modern = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))).result;
  const marker = { mode: 'explicit', ttl: '12h' };
  const parts = [{ type: 'text', text: '' }, { type: 'text', text: '资料\n', prompt_cache_breakpoint: marker }];
  const history = appendToolResults([], modern, { b: parts, a: 'first' });
  assert.deepEqual(history.slice(1), [{ role: 'tool', tool_call_id: 'a', content: 'first' },
    { role: 'tool', tool_call_id: 'b', content: parts }]);
  marker.ttl = '30m';
  assert.equal(history[2].content[1].prompt_cache_breakpoint.ttl, '12h');
  for (const bad of [null, [], Array(1), {}, [null], [{ text: 'no type' }], [{ type: 'image_url' }],
    [{ type: 'text', text: '\ud800' }], [{ type: 'text', text: 1 }], [{ type: 'text', text: '', x: 0 }],
    [{ type: 'text', text: '', prompt_cache_breakpoint: null }]])
    assert.throws(() => appendToolResults([], modern, { a: parts, b: bad }), ProtocolError);
  const legacy = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse({ role: 'assistant', content: null,
    function_call: msg.tool_calls[0].function }, 'function_call')))).result;
  for (const content of [null, '', '记录'])
    assert.deepEqual(appendToolResults([], legacy, { read: content })[1], { role: 'function', name: 'read', content });
  for (const values of [{}, { read: parts }, { read: undefined }, { read: null, extra: null }])
    assert.throws(() => appendToolResults([], legacy, values), ProtocolError);
});

test('native tool text shorthand keeps omitted fields and validates every part', () => {
  const msg = toolMessage();
  msg.tool_calls[1] = {type:'custom', id:'b', custom:{name:'read',input:'raw'}};
  const turn = parseCompletion(jsonResponse(msg,'tool_calls'));
  const parts = [{text:''}, {text:'资料😀',prompt_cache_breakpoint:{mode:'explicit'}}, {type:'text',text:'tail'}];
  const values = {b:parts,a:parts}, options = {nativeTextParts:true};
  for (const append of [appendToolResults,appendToolErrors]) {
    assert.throws(() => append([],turn,values),ProtocolError);
    const batch = append([],turn,values,options);
    assert.deepEqual(batch.slice(1).map(row => row.tool_call_id),['a','b']);
    assert.deepEqual(batch.slice(1).map(row => row.content),[parts,parts]);
    let reads = 0;
    const once = {get text() { return ++reads === 1 ? 'version' : null; }};
    assert.deepEqual(append([],turn,{...values,b:[once]},options)[2].content,[{text:'version'}]);
    assert.equal(reads,1);
    const indexed = [];
    let indexReads = 0;
    Object.defineProperty(indexed,0,{enumerable:true,get() {
      return ++indexReads === 1 ? {text:'record'} : null;
    }});
    assert.deepEqual(append([],turn,{...values,b:indexed},options)[2].content,[{text:'record'}]);
    assert.equal(indexReads,1);
    delete batch[1].content[1].prompt_cache_breakpoint.mode;
    assert.deepEqual(batch[2].content[1],parts[1]);
    for (const bad of [{type:null,text:'x'},{type:undefined,text:'x'},{text:1},{},{text:'',extra:true},
      Object.defineProperty({text:'x'},'type',{value:null}),Object.defineProperty({},'text',{value:'x'}),
      {text:'x',type:''},{text:'x',prompt_cache_breakpoint:null}])
      assert.throws(() => append([],turn,{...values,b:[...parts,bad]},options),ProtocolError);
    for (const bad of [null, {nativeTextParts:1},{nativeTextParts:'true'},{nativeTextParts:null},{extra:true}])
      assert.throws(() => append([],turn,values,bad),ProtocolError);
    const legacy = parseCompletion(jsonResponse({role:'assistant',content:null,
      function_call:msg.tool_calls[0].function}, 'function_call'));
    assert.throws(() => append([],legacy,{read:parts},options),ProtocolError);
  }
});

test('Chat tool identity matches history for all three dialects', () => {
  const edge = '界'.repeat(85) + 'A';
  for (const [kind, name] of [['function', edge], ['custom', 'c'.repeat(64)], ['legacy', 'l-'.repeat(32)]]) {
    const legacy = kind === 'legacy', finish = legacy ? 'function_call' : 'tool_calls';
    const payload = { name, ...(kind === 'custom' ? { input: '' } : { arguments: '{}' }) };
    const call = { id: edge, type: kind, [kind]: payload };
    const message = { role: 'assistant', content: null,
      ...(legacy ? { function_call: payload } : { tool_calls: [call] }) };
    const read = () => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(message, finish)))).result;
    const result = read(), key = legacy ? name : edge, validators = { [name]: () => {} };
    assert.equal(prepareToolCalls(result, validators, validators)[0].call_id, key);
    assert.deepEqual(appendToolResults([], result, { [key]: 'ok' })[0], message);

    function frames(end) {
      const first = { ...payload, name: name.slice(0, -1) }, last = { name: name.slice(-1) + end };
      const parts = legacy ? [{ function_call: first }, { function_call: last }] :
        [{ tool_calls: [{ ...call, index: 0, [kind]: first }] }, { tool_calls: [{ index: 0, [kind]: last }] }];
      return encode([event({ role: 'assistant' }), ...parts.map(p => event(p)),
        event({}, finish), streamEvents().at(-1)]);
    }
    assert.deepEqual(parseSseWire(frames('')).result.message, message);
    for (const end of ['x', '\n', '<'])
      assert.throws(() => parseSseWire(frames(end), { preserveToolArguments: true }), ProtocolError);
    for (const bad of [name + 'a', 'a\n', 'a<', 'b>', 'a\x7f', kind === 'function' ? 'a\x00' : '界']) {
      payload.name = bad;
      assert.throws(read, ProtocolError);
    }
    payload.name = name;
    if (!legacy) {
      call.id += 'a';
      assert.throws(read, ProtocolError);
      assert.throws(() => parseSseWire(frames('')), ProtocolError);
    }
  }
});

test('Chat tool identity precedes dispatch and feedback', () => {
  const result = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(toolMessage(), 'tool_calls')))).result;
  const id = '🧰'.repeat(64) + 'x';
  result.message.tool_calls[1].id = id;
  let checked = 0;
  assert.throws(() => prepareToolCalls(result, { read() { checked++; } }), ProtocolError);
  assert.equal(checked, 0);
  for (const append of [appendToolResults, appendToolErrors])
    assert.throws(() => append([], result, { a: 'ok', [id]: 'ok' }), ProtocolError);
  const name = 'search.records';
  result.message.tool_calls.splice(1);
  result.message.tool_calls[0].function.name = name;
  validateToolSelection({ tools: [{ type: 'function', function: { name } }] }, result);
  assert.throws(() => validateToolSelection({ functions: [{ name }], parallel_tool_calls: true }, result),
    ProtocolError);
});


test('opaque argument limit uses UTF-8 bytes', () => {
  const msg = toolMessage(), fn = msg.tool_calls[1].function;
  fn.arguments = '😀'.repeat(4 * 1024 * 1024);
  const result = { message: msg, finish_reason: 'tool_calls' };
  const feedback = { a: 'batch skipped', b: 'invalid arguments' };
  assert.deepEqual(appendToolErrors([], result, feedback)[0], msg);
  fn.arguments += 'x';
  assert.throws(() => appendToolErrors([], result, feedback),
    e => e instanceof ProtocolError && e.message === 'tool argument byte limit');
});

test('embedded function limits apply before validating a batch', () => {
  const nested = n => '{"p":' + '['.repeat(n) + ']'.repeat(n) + '}';
  const wide = n => '{"p":[' + Array(n).fill('0').join(',') + ']}';
  // Root object, key and array count as three values.
  for (const [raw, valid] of [[nested(63), true], [nested(64), false],
    [wide(65533), true], [wide(65534), false], ['{"\\ud800":1}', false], ['{"p":"\\udc00"}', false],
    ['{"p":"\\q"}', false], ['{"\\u0":1}', false]]) {
    const msg = toolMessage(), finish = 'tool_calls';
    msg.tool_calls[1].function.arguments = raw;
    const calls = msg.tool_calls.map((call, index) => ({ ...call, index }));
    const events = [event({ role: 'assistant' }), event({ tool_calls: calls }), event({}, finish), streamEvents().at(-1)];
    const wire = Buffer.from(JSON.stringify(jsonResponse(msg, finish)));
    for (const read of [opts => parseJsonWire(wire, opts).result, opts => parseSseWire(encode(events), opts).result]) {
      let checked = 0;
      const validators = { read() { checked++; } };
      if (valid) {
        prepareToolCalls(read(), validators);
        assert.equal(checked, 2);
        continue;
      }
      assert.throws(read, ProtocolError);
      const result = read({ preserveToolArguments: true });
      assert.throws(() => prepareToolCalls(result, validators), ProtocolError);
      assert.equal(checked, 0);
      assert.deepEqual(appendToolErrors([], result, { a: 'batch skipped', b: 'invalid arguments' })[0], msg);
    }
  }
});

test('JSON and SSE preserve invalid argument text for feedback with dispatch disabled', async () => {
  const msg = toolMessage(), opts = { preserveToolArguments: true };
  msg.tool_calls[1].function.arguments = '{"路径":';
  for (const legacy of [false, true]) {
    const finish = legacy ? 'function_call' : 'tool_calls';
    const payload = legacy ? { function_call: msg.tool_calls[1].function } : { tool_calls: msg.tool_calls };
    const input = { role: 'assistant', content: null, ...payload };
    const delta = legacy ? payload : { tool_calls: msg.tool_calls.map((call, index) => ({ index, ...call })) };
    const events = [event({ role: 'assistant' }), event(delta), event({}, finish), streamEvents().at(-1)];
    const feedback = legacy ? { read: 'invalid arguments' } : { a: 'batch skipped', b: 'invalid arguments' };
    for (const streaming of [false, true]) {
      const wire = streaming ? encode(events) : Buffer.from(JSON.stringify(jsonResponse(input, finish)));
      await assert.rejects(client(wire, { stream: streaming }).api.chat(readRequest(streaming, legacy)), ProtocolError);
      const run = client(wire, { stream: streaming }), result = await run.api.chat(readRequest(streaming, legacy), opts);
      assert.equal(run.requests.length, 1);
      assert.deepEqual(result.message, input);
      let checked = 0;
      assert.throws(() => prepareToolCalls(result, { read: () => { checked++; } }), ProtocolError);
      assert.equal(checked, 0);
      assert.throws(() => appendToolResults([], result, feedback), ProtocolError);
      assert.deepEqual(appendToolErrors([], result, feedback), [input, ...Object.entries(feedback).map(([id, content]) =>
        legacy ? { role: 'function', name: id, content } : { role: 'tool', tool_call_id: id, content })]);
      for (const bad of [{}, { ...feedback, wrong: 'x' }])
        assert.throws(() => appendToolErrors([], result, bad), ProtocolError);
    }
    assert.throws(() => parseSseWire(encode(events, false), opts), ProtocolError);
    const partial = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(input, 'length'))), opts).result;
    assert.throws(() => appendToolErrors([], partial, feedback), ProtocolError);
    for (const [bad, reason] of [[{ ...input, refusal: 'no' }, finish], [input, 'stop'],
      [{ role: 'assistant', content: null, function_call: { name: 'read', arguments: null } }, 'function_call']])
      assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(bad, reason))), opts), ProtocolError);
  }
});

test('split tool deltas produce one complete validated batch', async () => {
  const msg = toolMessage(), events = [event({ role: 'assistant', content: '' })];
  for (const [index, call] of msg.tool_calls.entries()) {
    events.push(event({ tool_calls: [{ index, id: call.id, type: call.type, function: { name: 'read', arguments: call.function.arguments.slice(0, 5) } }] }));
    events.push(event({ tool_calls: [{ index, function: { arguments: call.function.arguments.slice(5) } }] }));
  }
  events.push(event({}, 'tool_calls'), { ...streamEvents().at(-1) });
  const run = client(encode(events), { stream: true }), result = await run.api.chat(readRequest(true));
  const checked = [];
  const planned = prepareToolCalls(result, { read: args => { assert.equal(args.path, 'docs/MODEL.md'); checked.push(args); } });
  assert.equal(checked.length, 2); assert.deepEqual(planned.map(p => p.call_id), ['a', 'b']);
  const history = appendToolResults(request(true).messages, result, { b: 'second', a: 'first' });
  assert.deepEqual(history.slice(-2).map(m => m.tool_call_id), ['a', 'b']);
  assert.throws(() => appendToolResults([], result, { a: 'only' }), ProtocolError);
  assert.throws(() => appendFinal([], result), ProtocolError);
});

test('tool continuations distinguish omitted identity and payload from explicit nulls', async () => {
  for (const type of ['function', 'custom']) {
    const key = type === 'function' ? 'arguments' : 'input';
    const first = { index: 0, id: 'a', type, [type]: { name: 'read', [key]: '{' } };
    const last = { index: 0, [type]: { [key]: '}' } };
    const frame = tool => event({ tool_calls: [tool] });
    const wire = tool => encode([event({ role: 'assistant' }), frame(first), frame(last),
      frame(tool), event({}, 'tool_calls'), streamEvents().at(-1)]);
    for (const continuation of [{ index: 0 }, { index: 0, id: 'a', type, [type]: {} }]) {
      const reply = await client(wire(continuation), { stream: true }).api.chat(readRequest(true, false, type));
      assert.deepEqual(reply.message.tool_calls, [{ id: 'a', type, [type]: { name: 'read', [key]: '{}' } }]);
    }
    for (const bad of [null, { index: 0, id: null }, { index: 0, type: null }, { index: 0, [type]: null },
      { index: 0, id: 'b' }, { index: 0, type: type === 'function' ? 'custom' : 'function' }]) {
      const raw = wire(bad);
      for (const preserveToolArguments of [false, true])
        assert.throws(() => parseSseWire(raw, { preserveToolArguments }), ProtocolError);
      const run = client(raw, { stream: true });
      await assert.rejects(run.api.chat(readRequest(true, false, type)), error => {
        assert.ok(error instanceof ProtocolError);
        assert.deepEqual(error.capture[0].raw, raw);
        assert.equal(error.capture[0].automatic_retry, false);
        return true;
      });
      assert.equal(run.requests.length, 1);
    }
  }
});

test('invalid choices fail as protocol errors before indexing a tool batch', () => {
  for (const invalid of [null, { index: null }, { index: {} }]) {
    const reply = jsonResponse(toolMessage(), 'tool_calls');
    reply.choices.push(invalid);
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(reply))), ProtocolError);
    const events = streamEvents();
    events[1].choices.push(invalid);
    assert.throws(() => parseSseWire(encode(events)), ProtocolError);
  }
});

test('whole batch validation rejects a later unknown tool before execution', () => {
  const msg = toolMessage(); msg.tool_calls[1].function.name = 'unregistered';
  const result = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))).result;
  let executions = 0;
  assert.throws(() => { const plan = prepareToolCalls(result, { read: () => {} });
    for (const _ of plan) executions++; }, ProtocolError);
  assert.equal(executions, 0);
});

for (const [name, mutate] of [
  ['duplicate ID', msg => { msg.tool_calls[1].id = 'a'; }],
  ['incomplete argument', msg => { msg.tool_calls[0].function.arguments = '{"a":'; }],
  ['wrong terminal', msg => { msg.tool_calls = []; }]]) {
  test('tool completion rejects ' + name, () => {
    const msg = toolMessage(); mutate(msg);
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))));
  });
}

test('fractional tool argument retains its lexeme and fails an integer-only tool', () => {
  const msg = toolMessage();
  const literal = '1.0000000000000000001';
  msg.tool_calls[0].function.arguments =
    `{"path":"docs/MODEL.md","start_line":${literal},"line_count":1}`;
  const result = parseJsonWire(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls')))).result;
  const calls = prepareToolCalls(result, { read: () => {} });
  assert.ok(calls[0].arguments.start_line instanceof ExactJsonNumber);
  assert.equal(calls[0].arguments.start_line.lexeme, literal);
  assert.throws(() => prepareToolCalls(result, { read: validateRead }), ProtocolError);
});

for (const status of [400, 503]) {
  test('SDK HTTP ' + status + ' error retains code/param with zero retries', async () => {
    const raw = Buffer.from(JSON.stringify({ error: { message: 'invalid request', type: 'invalid_request_error', code: 'invalid_request', param: 'unknown' } }));
    const run = client(raw, { status });
    await assert.rejects(run.api.chat(request(false)), error => {
      assert.ok(error instanceof OpenAI.APIError); assert.equal(error.status, status);
      assert.equal(error.code, 'invalid_request'); assert.equal(error.param, 'unknown'); return true;
    });
    assert.equal(run.requests.length, 1);
  });
}

test('an open stream respects the total deadline and cannot complete or dispatch', async () => {
  let submissions = 0;
  const api = new ChatClient(OpenAI, { timeoutMs: 50, fetchImpl: async (_, init) => {
    submissions++;
    return new Response(new ReadableStream({ start(controller) {
      controller.enqueue(encode([event({ role: 'assistant', content: '' })], false));
      init.signal.addEventListener('abort', () => { try { controller.error(new Error('aborted transport')); } catch {} }, { once: true });
    } }), { headers: { 'content-type': 'text/event-stream' } });
  } });
  await assert.rejects(api.chat(request(true)));
  assert.equal(submissions, 1);
});

function registeredChatWires() {
  const dir = new URL('../../../docs/evidence/serve-chat-usage-contract-20261211/', import.meta.url);
  const capture = readFileSync(new URL('managed.http.json.gz', dir));
  const receipt = JSON.parse(readFileSync(new URL('managed.json', dir)));
  assert.equal(createHash('sha256').update(capture).digest('hex'), receipt.wire_archive_sha256);
  return JSON.parse(gunzipSync(capture));
}

function deferred() {
  let resolve, reject;
  const promise = new Promise((yes, no) => { resolve = yes; reject = no; });
  return { promise, resolve, reject };
}

async function replayChat(t, wires, timeoutMs = 2000) {
  const requests = [];
  const server = createServer((req, res) => {
    req.resume();
    req.once('end', () => {
      const wire = wires[requests.length];
      requests.push([req.method, req.url]);
      if (wire === undefined) { res.writeHead(500); res.end(); return; }
      res.writeHead(200, { 'content-type': wire.startsWith('data:') ? 'text/event-stream' : 'application/json' });
      res.end(wire);
    });
  });
  server.listen(0, '127.0.0.1');
  await once(server, 'listening');
  t.after(() => new Promise(resolve => { server.close(resolve); server.closeAllConnections(); }));
  return { requests, api: new ChatClient(OpenAI, { timeoutMs,
    baseURL: 'http://127.0.0.1:' + server.address().port + '/v1' }) };
}

const capturedRequest = stream => ({ model: MODEL, messages: [{ role: 'user', content: '项目查询' }],
  tools: [{ type: 'function', function: { name: 'read_project_audio' } }],
  stream, ...(stream ? { stream_options: { include_usage: true } } : {}) });

test('capture writes cannot change the recorded tool call, SSE answer or returned bytes', async t => {
  const records = registeredChatWires();
  for (const [role, row] of Object.entries(records)) {
    const wires = [row.request_tool, role === 'primary' ? row.budget_answer : row.audio_answer];
    const { api, requests } = await replayChat(t, wires);
    const retained = [];
    const sink = async bytes => {
      assert.ok(Buffer.isBuffer(bytes));
      assert.equal(bytes.buffer.byteLength, bytes.byteLength);
      const writable = role === 'primary' ? bytes : Buffer.from(structuredClone(bytes.buffer, { transfer: [bytes.buffer] }));
      retained.push(writable); writable.fill(0);
    };
    const calls = await api.chat(capturedRequest(false), { sink });
    const [call] = prepareToolCalls(calls, { read_project_audio: args => assert.deepEqual(args, {}) });
    assert.equal(call.name, 'read_project_audio');
    const followup = capturedRequest(true);
    if (role === 'primary') followup.thinking_token_budget = 0;
    const answer = await api.chat(followup, { sink });
    assert.equal(answer.message.content.trim(), role === 'primary' ? '710003' : '交易');
    for (const bytes of retained) bytes.fill(1);
    assert.deepEqual(calls.raw, Buffer.from(wires[0]));
    assert.deepEqual(answer.raw, Buffer.from(wires[1]));
    assert.deepEqual(requests, Array(2).fill(['POST', '/v1/chat/completions']));
  }
});

for (const mode of ['deadline', 'caller abort']) {
  test('a stalled capture sink releases the Chat transaction on ' + mode, async t => {
    const row = registeredChatWires().primary;
    const stream = mode === 'caller abort';
    const { api, requests } = await replayChat(t, [stream ? row.budget_answer : row.request_tool, row.request_tool],
      stream ? 5000 : 300);
    const entered = deferred(), held = deferred();
    const cancel = new AbortController(), reason = Object.freeze(new Error('caller stopped recording'));
    let writes = 0, forcedRelease = false;
    const rescue = setTimeout(() => { forcedRelease = true; held.resolve(); }, 2500);
    try {
      const failed = assert.rejects(api.chat(capturedRequest(stream), { signal: cancel.signal,
        sink() { writes++; entered.resolve(); return held.promise; } }), error => {
        assert.match(error.message, stream ? /transaction aborted/ : /deadline/);
        if (stream) assert.equal(error.cause, reason);
        assert.equal(error.capture.length, 1);
        assert.equal(error.capture[0].status, 200);
        assert.ok(error.capture[0].raw.length > 0);
        assert.equal(error.capture[0].transport_eof, false);
        assert.equal(error.capture[0].automatic_retry, false);
        return true;
      });
      await Promise.race([entered.promise, failed]);
      if (stream) cancel.abort(reason);
      await failed;
      assert.equal(forcedRelease, false);
      const recovered = await api.chat(capturedRequest(false));
      assert.equal(recovered.finish_reason, 'tool_calls');
      assert.deepEqual(requests, Array(2).fill(['POST', '/v1/chat/completions']));
      assert.equal(writes, 1);
    } finally {
      clearTimeout(rescue);
      if (writes) held.reject(new Error('late capture write')); else held.resolve();
    }
  });
}

test('a slow capture cannot defer the total response byte limit while the SDK reads ahead', async () => {
  const entered = deferred(), held = deferred();
  const api = new ChatClient(OpenAI, { timeoutMs: 2000, fetchImpl: async () =>
    new Response(new ReadableStream({ start(output) {
      output.enqueue(Buffer.from(' '));
      entered.promise.then(() => { output.enqueue(Buffer.alloc(MAX_RESPONSE_BYTES, 32)); output.close(); });
    } }), { headers: { 'content-type': 'application/json' } }) });
  let forcedRelease = false;
  const rescue = setTimeout(() => { forcedRelease = true; held.resolve(); }, 2500);
  try {
    await assert.rejects(api.chat(capturedRequest(false), { sink() { entered.resolve(); return held.promise; } }),
      error => error instanceof ProtocolError && error.message === 'response byte limit' &&
        error.capture.length === 1 && error.capture[0].raw.toString() === ' ' && !error.capture[0].transport_eof);
    assert.equal(forcedRelease, false);
  } finally { clearTimeout(rescue); held.resolve(); }
});

test('a capture write failure preserves its cause and the original wire prefix', async () => {
  const wire = Buffer.from(JSON.stringify(jsonResponse()));
  const run = client(wire);
  const reason = Object.freeze(new Error('recording unavailable'));
  await assert.rejects(run.api.chat(request(false), { sink(bytes) { bytes.fill(0); throw reason; } }),
    error => error.cause === reason && error.capture[0].raw.equals(wire.subarray(0, 1)) &&
      !error.capture[0].transport_eof && !error.capture[0].automatic_retry);
  assert.equal(run.requests.length, 1);
});

test('a structured HTTP error cancels a pending capture with the SDK status intact', async () => {
  const raw = Buffer.from(JSON.stringify({ error: { message: 'wrong field', code: 'invalid_request',
    type: 'invalid_request_error', param: 'unknown' } }));
  const run = client(raw, { status: 400 });
  const held = deferred();
  let forcedRelease = false;
  const rescue = setTimeout(() => { forcedRelease = true; held.resolve(); }, 1500);
  try {
    await assert.rejects(run.api.chat(request(false), { sink() { return held.promise; } }), error =>
      error instanceof OpenAI.APIError && error.status === 400 && error.param === 'unknown' &&
      !error.capture[0].transport_eof && !error.capture[0].automatic_retry);
    assert.equal(forcedRelease, false);
  } finally { clearTimeout(rescue); held.resolve(); }
  assert.equal(run.requests.length, 1);
});

test('a cancelled custom Fetch discards and closes a late response', { timeout: 5000 }, async () => {
  const entered = deferred(), transport = deferred(), closed = deferred();
  const late = new Response(new ReadableStream({ cancel: closed.resolve }));
  const cancel = new AbortController(), reason = Object.freeze(new Error('stop'));
  let writes = 0, attempts = 0, forcedRelease = false;
  const api = new ChatClient(OpenAI, { fetchImpl() { attempts++; entered.resolve(); return transport.promise; } });
  const rescue = setTimeout(() => { forcedRelease = true; transport.resolve(late); }, 1500);
  try {
    const failed = assert.rejects(api.chat(request(false), { signal: cancel.signal, sink() { writes++; } }), error =>
      error.cause === reason && error.capture.length === 1 && error.capture[0].raw.length === 0 &&
      error.capture[0].status === undefined && !error.capture[0].transport_eof && !error.capture[0].automatic_retry);
    await Promise.race([entered.promise, failed]);
    cancel.abort(reason);
    await failed;
    assert.equal(forcedRelease, false);
    clearTimeout(rescue);
    transport.resolve(late);
    assert.equal((await closed.promise).cause, reason);
    assert.equal(attempts, 1);
    assert.equal(writes, 0);
  } finally { clearTimeout(rescue); transport.resolve(late); }
});

test('a cancelled SDK action cannot return success after reading the complete response', async () => {
  const wire = Buffer.from(JSON.stringify(jsonResponse()));
  const { api, requests } = client(wire);
  const entered = deferred(), action = deferred(), cancel = new AbortController();
  let forcedRelease = false;
  const rescue = setTimeout(() => { forcedRelease = true; action.resolve(); }, 1500);
  try {
    const failed = assert.rejects(api.transaction(async (sdk, signal) => {
      const value = await sdk.chat.completions.create(request(false), { signal });
      entered.resolve();
      await action.promise;
      return value;
    }, { signal: cancel.signal }), error => /transaction aborted/.test(error.message) &&
      error.capture[0].transport_eof && error.capture[0].raw.equals(wire));
    await Promise.race([entered.promise, failed]);
    cancel.abort();
    await failed;
    assert.equal(forcedRelease, false);
    assert.equal(requests.length, 1);
  } finally { clearTimeout(rescue); action.resolve(); }
});

test('reasoning and cached usage are checked independently of visible content', () => {
  const response = jsonResponse();
  response.usage = { ...COUNTS, completion_tokens_details: { reasoning_tokens: 2 },
    q4t_thinking_budget: { limit: 1, consumed: 1, forced_closure_tokens: 1 },
    prompt_tokens_details: { cached_tokens: 5 } };
  assert.equal(parseJsonWire(Buffer.from(JSON.stringify(response))).result.usage.prompt_tokens, 10);
  response.usage.q4t_thinking_budget.forced_closure_tokens = 2;
  assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(response))), ProtocolError);
});

test('request creation uses fresh independent cancellation credentials', () => {
  const a = makeRequest(request(false).messages), b = makeRequest(request(false).messages);
  assert.notEqual(a.request_id, b.request_id); assert.notEqual(a.cancel_token, b.cancel_token);
  assert.match(a.cancel_token, /^[0-9a-f]{64}$/); assert.equal(a.stream_options.include_usage, true);
});

test('sampling logprobs survive JSON and interleaved choices SSE', async () => {
  const probability = { token: '中', logprob: -0.5, bytes: [228, 184, 173],
    top_logprobs: [{ token: '中', logprob: -0.5, bytes: [228, 184, 173] }] };
  const probabilities = { content: [probability], refusal: null };
  const value = jsonResponse();
  value.choices = [0, 1].map(index => ({ index, message: { role: 'assistant', content: '中' },
    finish_reason: 'stop', logprobs: probabilities }));
  const events = [];
  for (const index of [1, 0]) {
    const frame = event({ role: 'assistant', content: '' });
    frame.choices[0].index = index; events.push(frame);
  }
  for (const index of [0, 1]) {
    const frame = event({ content: '中' });
    frame.choices[0].index = index; frame.choices[0].logprobs = probabilities; events.push(frame);
    const terminal = event({}, 'stop'); terminal.choices[0].index = index; events.push(terminal);
  }
  events.push({ ...events[0], choices: [], usage: COUNTS });
  const a = client(Buffer.from(JSON.stringify(value)));
  const b = client(encode(events), { stream: true });
  const json = await a.api.chat({ ...request(false), n: 2, logprobs: true, top_logprobs: 1 });
  const sse = await b.api.chat({ ...request(true), n: 2, logprobs: true, top_logprobs: 1 });
  assert.deepEqual(json.choices, sse.choices);
  assert.deepEqual(json.choices[0].logprobs.content[0].bytes, [228, 184, 173]);
  assert.equal(a.requests.length, 1); assert.equal(b.requests.length, 1);
  assert.throws(() => prepareToolCalls(sse, {})); // Explicit choice selection required.
});

test('probabilities respect original request, every choice and refusal channel', async () => {
  const alternative = { token: 'x', logprob: -1, bytes: [120] };
  const row = { token: 'no', bytes: [110, 111], logprob: -0.5, top_logprobs: [alternative] };
  const value = jsonResponse({ role: 'assistant', content: null, refusal: 'no' });
  value.choices[0].logprobs = { content: null, refusal: [row] };
  const send = async options => {
    const c = client(Buffer.from(JSON.stringify(value)));
    try { return await c.api.chat({ ...request(false), ...options }); }
    finally { assert.equal(c.requests.length, 1); }
  };
  const body = { logprobs: true, top_logprobs: 2 };
  assert.deepEqual((await send(body)).logprobs.refusal, [row]);
  for (const options of [{}, { logprobs: false }, { logprobs: true },
    { logprobs: true, top_logprobs: 0 }, { logprobs: 1, top_logprobs: 2 }]) {
    await assert.rejects(send(options), /logprobs/);
  }
  value.choices.push({ ...value.choices[0], index: 1 });
  for (const invalid of [null, { content: [row], refusal: null }, { content: null, refusal: [] }]) {
    value.choices[1].logprobs = invalid;
    await assert.rejects(send({ ...body, n: 2 }), /logprobs/);
  }
});

test('sampling rejects duplicate/missing choices and incomplete choice terminals', () => {
  for (const indices of [[0, 0], [1], [0, 2]]) {
    const value = jsonResponse();
    value.choices = indices.map(index => ({ ...value.choices[0], index }));
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(value))));
  }
  const events = streamEvents();
  const extra = event({ role: 'assistant', content: 'unfinished' }); extra.choices[0].index = 1;
  events.splice(2, 0, extra);
  assert.throws(() => parseSseWire(encode(events)));
});

test('sampling validates probability values, UTF8 fragments and alternatives', () => {
  const value = jsonResponse();
  const valid = { content: [{ token: '�', logprob: -9999, bytes: [228], top_logprobs: [] }], refusal: null };
  value.choices[0].logprobs = valid;
  assert.deepEqual(parseJsonWire(Buffer.from(JSON.stringify(value))).result.logprobs, valid);
  for (const corrupt of [p => p.content[0].logprob = 1, p => p.content[0].bytes = [256],
    p => p.content[0].top_logprobs = Array(21).fill({ token: 'x', logprob: -1, bytes: [120] })]) {
    value.choices[0].logprobs = structuredClone(valid); corrupt(value.choices[0].logprobs);
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(value))));
  }
});

test('sampling client rejects fewer choices than requested', async () => {
  const run = client(Buffer.from(JSON.stringify(jsonResponse())));
  await assert.rejects(run.api.chat({ ...request(false), n: 2 }), /choice count/);
  assert.equal(run.requests.length, 1);
});

test('prediction usage survives real SDK JSON/SSE assembly', async () => {
  const counts = { prompt_tokens: 10, completion_tokens: 7, total_tokens: 17,
    completion_tokens_details: { reasoning_tokens: 1, accepted_prediction_tokens: 4,
      rejected_prediction_tokens: 2 } };
  const data = jsonResponse(); data.usage = counts;
  const events = streamEvents(); events.at(-1).usage = counts;
  const json = parseJsonWire(Buffer.from(JSON.stringify(data)));
  const sse = parseSseWire(encode(events));
  assert.deepEqual(json.result, sse.result);
  assert.equal(json.result.usage.completion_tokens, 7);
  const predicted = stream => {
    const body = request(stream);
    delete body.max_completion_tokens;
    return { ...body, max_tokens: 128, prediction: { type: 'content', content: '中文710000' } };
  };
  const actual = await client(Buffer.from(JSON.stringify(data))).api.chat(predicted(false));
  const actualStream = await client(encode(events), { stream: true }).api.chat(predicted(true));
  assert.deepEqual(actual.usage, counts);
  assert.deepEqual(actualStream.usage, counts);
});

test('prediction inconsistent counts fail closed', () => {
  for (const pair of [[-1, 0], [0, true], [2, 2], [undefined, 0]]) {
    const data = jsonResponse();
    data.usage = { ...COUNTS, completion_tokens_details: { reasoning_tokens: 0,
      accepted_prediction_tokens: pair[0], rejected_prediction_tokens: pair[1] } };
    assert.throws(() => parseJsonWire(Buffer.from(JSON.stringify(data))), ProtocolError);
  }
});

test('tool stream provisional fragments cannot complete before terminal and EOF', async () => {
  let controller, completed = false;
  const api = new ChatClient(OpenAI, { timeoutMs: 2000, fetchImpl: async () =>
    new Response(new ReadableStream({ start(c) { controller = c; } }),
      { headers: { 'content-type': 'text/event-stream' } }) });
  const msg = toolMessage();
  const first = event({ tool_calls: [{ index: 0, id: 'a', type: 'function',
    function: { name: 'read', arguments: '{"path":"docs/' } }] });
  const result = api.chat(readRequest(true)).then(value => { completed = true; return value; });
  while (!controller) await new Promise(resolve => setTimeout(resolve, 1));
  controller.enqueue(encode([event({ role: 'assistant', content: '' }), first], false));
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(completed, false);
  controller.enqueue(encode([event({ tool_calls: [{ index: 0, function: {
    arguments: 'MODEL.md","start_line":1,"line_count":8}' } }] })], false));
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(completed, false);
  controller.enqueue(encode([event({}, 'tool_calls'), streamEvents().at(-1)]));
  await new Promise(resolve => setTimeout(resolve, 10));
  assert.equal(completed, false);
  controller.close();
  const actual = await result;
  assert.equal(completed, true);
  assert.deepEqual(actual.message.tool_calls, [msg.tool_calls[0]]);
});

test('tool stream later error invalidates all earlier complete fragments', async () => {
  const msg = toolMessage(), events = [event({ role: 'assistant', content: '' })];
  for (const [index, call] of msg.tool_calls.entries()) {
    events.push(event({ tool_calls: [{ index, id: call.id, type: 'function',
      function: { name: call.function.name, arguments: '' } }] }));
    for (const argumentsPart of call.function.arguments)
      events.push(event({ tool_calls: [{ index, function: { arguments: argumentsPart } }] }));
  }
  events.push({ error: { code: 'structured_output_incomplete', message: 'output budget exhausted' } });
  const run = client(encode(events), { stream: true });
  let executions = 0;
  await assert.rejects(async () => {
    const value = await run.api.chat(readRequest(true));
    for (const _ of prepareToolCalls(value, { read: () => {} })) executions++;
  });
  assert.equal(executions, 0);
  assert.equal(run.requests.length, 1);
});

test('custom raw input survives SDK mixed JSON/SSE and explicit validators', async () => {
  const input = 'READ "中国"\n</tool_call>\\😀\0';
  const calls = [{ id: 'c0', type: 'custom', custom: { name: 'read', input } },
    { id: 'f1', type: 'function', function: { name: 'noop', arguments: '{}' } }];
  const msg = { role: 'assistant', content: null, tool_calls: calls };
  const events = [event({ role: 'assistant', content: '' }),
    event({ tool_calls: [{ index: 0, id: 'c0', type: 'custom', custom: { name: 'read', input: '' } }] })];
  for (const c of input) events.push(event({ tool_calls: [{ index: 0, custom: { input: c } }] }));
  events.push(event({ tool_calls: [{ index: 1, ...calls[1] }] }), event({}, 'tool_calls'), streamEvents().at(-1));
  const tools = [{ type: 'custom', custom: { name: 'read' } }, { type: 'function', function: { name: 'noop' } }];
  const streamed = await client(encode(events), { stream: true }).api.chat({ ...request(true), tools });
  assert.deepEqual(streamed.message, msg);
  const json = { id: ID, object: 'chat.completion', model: MODEL, created: 42,
    choices: [{ index: 0, message: msg, logprobs: null, finish_reason: 'tool_calls' }], usage: COUNTS };
  const full = await client(Buffer.from(JSON.stringify(json))).api.chat({ ...request(false), tools });
  assert.deepEqual(full.message, streamed.message);
  const plan = prepareToolCalls(streamed, { noop: () => {} }, { read: value => { assert.equal(value, input); } });
  assert.deepEqual(plan[0], { call_id: 'c0', type: 'custom', name: 'read', input });
  assert.throws(() => prepareToolCalls(streamed, { noop: () => {}, read: () => {} }), ProtocolError);
  const history = appendToolResults([], streamed, { c0: 'record', f1: 'done' });
  assert.deepEqual(history[0], msg);
  assert.deepEqual(history.slice(1).map(v => v.tool_call_id), ['c0', 'f1']);
});

test('custom streaming rejects type mutation and partial terminal', async () => {
  const prefix = [event({ role: 'assistant', content: '' }),
    event({ tool_calls: [{ index: 0, id: 'c0', type: 'custom', custom: { name: 'read', input: 'partial' } }] })];
  const mutation = event({ tool_calls: [{ index: 0, type: 'function', function: { arguments: '{}' } }] });
  for (const rows of [prefix, [...prefix, mutation], [...prefix, event({}, 'length'), streamEvents().at(-1)]]) {
    let count = 0;
    await assert.rejects(async () => {
      const result = await client(encode(rows), { stream: true }).api.chat(request(true));
      for (const _ of prepareToolCalls(result, {}, { read: () => {} })) count++;
    });
    assert.equal(count, 0);
  }
});

test('custom project DSL validates without executing arbitrary input', async () => {
  const { parseCustomRead } = await import('./project_profile.mjs');
  assert.deepEqual(parseCustomRead('READ docs/MODEL.md 1 16'), { path: 'docs/MODEL.md', start_line: 1, line_count: 16 });
  for (const value of ['READ docs/MODEL.md 1 81', 'READ /etc/passwd 1 8',
    'READ docs/MODEL.md 1 8\n', 'READ docs/MODEL.md 1 8; ls']) assert.throws(() => parseCustomRead(value));
});


test('schema-v2 exact numeric data survives actual SDK serialization and tool response', async () => {
  const argumentsText = '{"n":1e400,"tiny":1e-400,"x":0.30000000000000001,"i":9007199254740993}';
  const msg = { role: 'assistant', content: null, tool_calls: [{ id: 'x', type: 'function',
    function: { name: 'read', arguments: argumentsText } }] };
  const run = client(Buffer.from(JSON.stringify(jsonResponse(msg, 'tool_calls'))));
  const schema = { type: 'object', properties: { n: { type: 'number', enum: [
    new ExactJsonNumber('1e400'), new ExactJsonNumber('1e-400'),
    new ExactJsonNumber('0.30000000000000001'), 9007199254740993n] } },
    required: ['n'], additionalProperties: false };
  const body = withJsonSchema({ ...request(false), tools: [{ type: 'function', function: { name: 'read' } }],
    tool_choice: 'required' }, schema);
  const result = await run.api.chat(body);
  assert.equal(run.requests.length, 1);
  const encoded = run.requests[0].body;
  assert.match(encoded, /"enum":\[1e400,1e-400,0\.30000000000000001,9007199254740993\]/);
  const captured = parseJson(encoded, { exactNumbers: true });
  assert.equal(captured.response_format.json_schema.schema.properties.n.enum[0].lexeme, '1e400');
  assert.equal(result.message.tool_calls[0].function.arguments, argumentsText);
  const [call] = prepareToolCalls(result, { read: args => {
    assert.ok(args.n instanceof ExactJsonNumber);
    assert.equal(args.x.lexeme, '0.30000000000000001');
  } });
  assert.equal(stringifyJson(call.arguments), argumentsText);
  assert.throws(() => new ExactJsonNumber('NaN'), ProtocolError);
  assert.throws(() => new ExactJsonNumber('1]'), ProtocolError);
  assert.throws(() => parseJson('{"x":1,"x":2}', { exactNumbers: true }), ProtocolError);
});

test('structured Chat checks completed content against the submitted root keys', async () => {
  const schema = { $ref: '#/%24defs/a~1b~0', $defs: { 'a/b~': { type: 'object',
    properties: { answer: { type: 'number' } }, required: ['answer'], additionalProperties: false } } };
  const body = withJsonSchema(request(false), schema);
  for (const content of [null, '[]', '1e400', '{}', '{"answer":1,"other":2}', '{}{}',
    '{"answer":0,"\\u0061nswer":2}', '{"answer":"\\ud800"}', '{"answer":"\\x"}']) {
    const run = client(Buffer.from(JSON.stringify(jsonResponse({ role: 'assistant', content }))));
    await assert.rejects(run.api.chat(body), ProtocolError);
    assert.equal(run.requests.length, 1);
  }
  for (const [content, finish, extra] of [['{"answer":9007199254740993}', 'stop', {}],
    [null, 'stop', { refusal: 'no' }], ['{"answer":', 'length', {}]]) {
    const raw = JSON.stringify(jsonResponse({ role: 'assistant', content, ...extra }, finish));
    assert.equal((await client(Buffer.from(raw)).api.chat(body)).message.content, content);
  }
});

test('structured value contract matches Python and preserves numeric lexemes', async () => {
  const fixture = new URL('../../../tests/fixtures/chat_schema_values.json', import.meta.url);
  for (const [name, rule, valid, invalid] of JSON.parse(readFileSync(fixture))) {
    const schema = { type: 'object', properties: { v: rule }, required: ['v'],
      $defs: { 'a/b~': { type: 'number', minimum: 2 } } };
    const body = withJsonSchema(request(false), schema);
    for (const value of [...valid, ...invalid]) {
      const content = '{"v":' + value + '}';
      const run = client(Buffer.from(JSON.stringify(jsonResponse({ role: 'assistant', content }))));
      const promise = run.api.chat(body);
      if (valid.includes(value)) assert.equal((await promise).message.content, content, name);
      else await assert.rejects(promise, ProtocolError, name + ' ' + value);
      assert.equal(run.requests.length, 1);
    }
  }
});

test('schema formats apply before tool dispatch', () => {
  const folder = new URL('../../../tests/fixtures/schema_formats/', import.meta.url);
  for (const { file } of JSON.parse(readFileSync(new URL('identity.json', folder))).files) {
    if (file === 'LICENSE') continue;
    for (const group of JSON.parse(readFileSync(new URL(file, folder)))) {
      const rule = { type: 'string', format: group.schema.format };
      const parameters = { type: 'object', properties: { value: rule }, required: ['value'] };
      const body = readRequest(false);
      Object.assign(body.tools[0].function, { strict: true, parameters });
      for (const { data, valid, description } of group.tests) {
        if (typeof data !== 'string') continue;
        const fn = { name: 'read', arguments: JSON.stringify({ value: data }) };
        const message = { role: 'assistant', content: null,
          tool_calls: [{ id: 'c', type: 'function', function: fn }] };
        const answer = { message, finish_reason: 'tool_calls' };
        if (valid) validateToolSelection(body, answer);
        else assert.throws(() => validateToolSelection(body, answer, { preserveToolArguments: true }),
          /arguments do not match/, description);
      }
    }
  }
});

test('strict tool parameters apply to legacy calls and error feedback before dispatch', async () => {
  for (const legacy of [true, false]) {
    const body = readRequest(false, legacy);
    const spec = legacy ? body.functions[0] : body.tools[0].function;
    spec.strict = true;
    spec.parameters = { type: 'object', properties: { n: { const: 9007199254740993n } }, required: ['n'] };
    const fn = { name: 'read', arguments: '{"n":9007199254740992}' };
    const msg = { role: 'assistant', content: null, ...(legacy ? { function_call: fn } :
      { tool_calls: [{ id: 'c', type: 'function', function: fn }] }) };
    const run = () => client(Buffer.from(JSON.stringify(jsonResponse(msg, legacy ? 'function_call' : 'tool_calls'))));
    for (const preserveToolArguments of [true, false])
      await assert.rejects(run().api.chat(body, { preserveToolArguments }), /arguments do not match/);
    spec.strict = false;
    await run().api.chat(body);
    spec.strict = true;
    fn.arguments = '{"n":9007199254740993}';
    await run().api.chat(body);
    delete spec.parameters;
    await assert.rejects(run().api.chat(body), ProtocolError);
    fn.arguments = '1e400';
    await assert.rejects(run().api.chat(body), ProtocolError);
  }
});

test('structured Chat validates the assembled answer across SSE fragments', async () => {
  for (const tail of ['42}', '42}{}']) {
    const events = streamEvents();
    events.splice(1, 1, event({ content: '{"answer":' }), event({ content: tail }));
    const run = client(encode(events), { stream: true });
    const promise = run.api.chat({ ...request(true), response_format: { type: 'json_object' } });
    if (tail === '42}') assert.equal((await promise).message.content, '{"answer":42}');
    else await assert.rejects(promise, ProtocolError);
    assert.equal(run.requests.length, 1);
  }
});

test('schema-v2 root references and no-user instructions preserve caller history', () => {
  const schema = { $ref: '#/$defs/root', $defs: { root: { type: 'object', additionalProperties: false } } };
  const original = { ...request(false), messages: [{ role: 'system', content: 'Brief answer' }] };
  const before = structuredClone(original);
  const result = withJsonSchema(original, schema);
  assert.deepEqual(original, before);
  assert.deepEqual(result.messages.slice(1), before.messages);
  assert.deepEqual(result.response_format.json_schema.schema, schema);
});
