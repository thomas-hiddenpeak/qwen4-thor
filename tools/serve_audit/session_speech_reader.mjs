// Consume the native session stream and Speech byte stream using the selected official SDK.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

import {readAudio} from '../serve_audio/client.mjs';
import {singleWriteClient} from '../serve_responses/write_client.mjs';

const cfg = JSON.parse(readFileSync(0, 'utf8'));
const sdk = resolve(process.argv[2]);
const pkg = JSON.parse(readFileSync(resolve(sdk, 'package.json')));
assert.equal(pkg.name, 'openai');
assert.equal(cfg.sdk, 'node-' + pkg.version);
const {default: OpenAI, toFile} = await import(pathToFileURL(resolve(sdk, 'index.mjs')));
const base = new URL(cfg.base);
assert.deepEqual([base.protocol, base.hostname, base.pathname], ['https:', '127.0.0.1', '/v1']);
mkdirSync(cfg.output, {mode: 0o700});
const rows = [];
const writes = [];
const beta = {'OpenAI-Beta': 'agents=v1'};
const digest = bytes => createHash('sha256').update(bytes).digest('hex');

async function bytes(stream) {
  const chunks = [];
  let count = 0;
  for await (const chunk of stream) {
    count += chunk.byteLength;
    assert.ok(count <= 2 << 20);
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

function client(key, role) {
  const capture = async (input, init) => {
    const req = new Request(input, init);
    if (req.url === 'data:,' && req.method === 'GET') return fetch(req);
    const slot = rows.length + 1;
    assert.ok(slot <= 4 + Number(cfg.control));
    const url = new URL(req.url);
    assert.equal(url.origin, base.origin);
    assert.equal(req.headers.get('authorization'), 'Bearer ' + key);
    const body = Buffer.from(await req.clone().arrayBuffer());
    assert.ok(body.length < 2 << 20);
    writeFileSync(resolve(cfg.output, slot + '.request'), body, {flag: 'wx'});
    const res = await fetch(req, {redirect: 'error'});
    rows.push({method: req.method, path: url.pathname, query: url.search.slice(1), role,
      request_media: req.headers.get('content-type'), beta: req.headers.get('openai-beta'),
      accept: req.headers.get('accept'), lang: req.headers.get('x-stainless-lang'),
      version: req.headers.get('x-stainless-package-version'), status: res.status,
      trace: res.headers.get('x-request-id'), media: res.headers.get('content-type')?.split(';')[0]});
    writes.push(bytes(res.clone().body).then(buffer =>
      writeFileSync(resolve(cfg.output, slot + '.wire'), buffer, {flag: 'wx'})));
    return res;
  };
  return new OpenAI({apiKey: key, baseURL: cfg.base, fetch: capture, timeout: 100000, maxRetries: 0});
}

const owner = client(cfg.owner, 'owner'), peer = client(cfg.peer, 'peer');
const named = Boolean(owner.beta.agents);
const stream = named
  ? (await owner.beta.agents.sessions.create(cfg.session)).withResultCollection()
  : await owner.post('/agents/sessions', {body: cfg.session, stream: true, headers: beta});
const events = [];
for await (const event of stream) {
  assert.ok(events.length < 256);
  events.push(event);
}
assert.equal(events.at(-1)?.type, 'agent.session.idle');
let final = null;
if (named) {
  const result = await stream.finalResult();
  final = {session: result.session_id, turn: result.turn.id, text: result.output_text};
}
const session = events.at(-1).session.id;
let error;
await assert.rejects(named ? peer.beta.agents.sessions.retrieve(session) :
  peer.get('/agents/sessions/' + session, {headers: beta}), exc => {
    error = {kind: exc.constructor.name, code: exc.code};
    return exc instanceof OpenAI.NotFoundError && exc.status === 404;
  });
const response = await singleWriteClient(owner).audio.speech.create(cfg.speech);
const wire = await bytes(response.body);
const {audio:wav} = await readAudio(response, 'speech', cfg.speech, wire);
const file = await toFile(wav, 'speech.wav', {type: 'audio/wav'});
const request = {...cfg.asr, file};
const pending = singleWriteClient(owner).audio.transcriptions.create(request);
const original = (await pending.asResponse()).clone();
const checked = await readAudio(original, 'transcriptions', request, await bytes(original.body));
const transcript = await pending;
assert.equal(transcript.text, checked.text);
const answer = cfg.control ? (await owner.chat.completions.create(cfg.chat)).choices[0].message.content : null;
await Promise.all(writes);
console.log(JSON.stringify({sdk: cfg.sdk, named, events, final, error, speech_sha256: digest(wire),
  wav_sha256: digest(wav), transcript: transcript.text, control: answer, requests: rows}));
