// Read a project release through a ChatKit upload and reopen the browser history.
import assert from 'node:assert/strict';
import {createHash} from 'node:crypto';
import {mkdirSync, readFileSync, writeFileSync} from 'node:fs';
import {join} from 'node:path';
import {loadSdk} from '../serve_protocol/sdk.mjs';

let input = '';
for await (const chunk of process.stdin) {
  input += chunk;
  assert.ok(Buffer.byteLength(input) <= 16384);
}
const plan = JSON.parse(input);
const base = new URL(plan.base);
assert.equal(base.protocol, 'https:');
assert.equal(base.hostname, '127.0.0.1');
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const source = readFileSync(plan.release);
assert.equal(sha(source), plan.release_sha256);
const {publication_revision: revision, desired} = JSON.parse(source).publication;
assert.ok(Number.isSafeInteger(revision));
const document = Buffer.from(JSON.stringify({publication_revision: revision, desired}));
const picture = readFileSync(new URL('../../tests/fixtures/file_images/original.png', import.meta.url));
const calls = [];
const wire = [];
mkdirSync(plan.out, {mode: 0o700});
function capture(operation, raw) {
  writeFileSync(join(plan.out, calls.length + '-' + operation + '.wire'), raw, {flag: 'wx'});
}
async function transport(input, init) {
  const url = new URL(input.url ?? input);
  assert.equal(url.origin, base.origin);
  assert.ok(url.pathname.startsWith('/v1/') && calls.length < 18);
  const response = await fetch(input, init);
  const trace = response.headers.get('x-request-id');
  assert.match(trace, /^req-[a-f0-9]{32}$/);
  calls.push({path: url.pathname, status: response.status, trace});
  return response;
}
const {OpenAI, version} = loadSdk(plan.sdk);
const client = apiKey => new OpenAI({baseURL: plan.base, apiKey, maxRetries: 0,
  timeout: 65000, fetch: transport});
const owner = client(plan.key);
const workflow = await owner.beta.agents.create({
  model: plan.model, reasoning: {effort: 'none'},
  instructions: 'Read the attached project registration record. Return its publication revision.',
  text: {verbosity: 'low', format: {type: 'json_schema', schema: {type: 'object',
    properties: {revision: {type: 'integer'}}, required: ['revision'], additionalProperties: false}}}
});
const session = user => owner.beta.chatkit.sessions.create({
  user, workflow: {id: workflow.id}, rate_limits: {max_requests_per_1_minute: 40},
  chatkit_configuration: {automatic_thread_titling: {enabled: false},
    file_upload: {enabled: true, max_files: 2, max_file_size: 1}}
});
const reader = await session('release-reader');
const sibling = await session('other-reader');
async function browser(grant, operation, params, expected = 200) {
  const form = params instanceof FormData;
  const headers = {Authorization: 'Bearer ' + grant.client_secret};
  if (!form) headers['Content-Type'] = 'application/json';
  const response = await transport(plan.base + (form ? '/chatkit/attachments' : '/chatkit'), {
    method: 'POST', headers, signal: AbortSignal.timeout(75000),
    body: form ? params : JSON.stringify({type: operation, params})
  });
  const raw = await response.text();
  capture(operation, raw);
  assert.equal(response.status, expected, operation + ' ' + raw.slice(0, 140));
  if (operation === 'threads.create') {
    assert.match(response.headers.get('content-type'), /text\/event-stream/);
    const events = raw.split(/\r?\n/).filter(l => l.startsWith('data: '))
      .map(l => JSON.parse(l.slice(6)));
    assert.ok(events.length && !events.some(e => e.type === 'error'));
    wire.push({operation, events});
    return events;
  }
  const data = JSON.parse(raw);
  wire.push({operation, status: expected, data});
  return data;
}
async function upload(name, mime, bytes) {
  const form = new FormData();
  form.set('file', new File([bytes], name, {type: mime}));
  const file = await browser(reader, 'upload', form);
  assert.ok(file.id && !Object.hasOwn(file, 'thread_id'));
  return file;
}
const doc = await upload('thor-registration.txt', 'text/plain', document);
const image = await upload('scene.png', 'image/png', picture);
assert.match(image.preview_url, /^data:image\/png;base64,/);
const tag = {type: 'input_tag', id: 'record', text: 'Release',
  data: {source: 'registration', annotation: null}};
const events = await browser(reader, 'threads.create', {input: {
  attachments: [doc.id, image.id], inference_options: {model: plan.model},
  content: [tag, {type: 'input_text', text: ' What is the publication_revision in the attached record?'}]
}});
const thread = events.find(e => e.type === 'thread.created').thread.id;
const done = events.filter(e => e.type === 'thread.item.done').map(e => e.item);
const user = done.find(i => i.type === 'user_message');
assert.deepEqual(user.attachments, [{...doc, thread_id: thread}, {...image, thread_id: thread}]);
assert.deepEqual(user.inference_options, {model: plan.model});
assert.deepEqual(user.content[0], {...tag, interactive: false});
function answerFrom(items) {
  const text = items.find(i => i.type === 'assistant_message').content.map(c => c.text).join('');
  try {
    return {text, value: JSON.parse(text)};
  } catch {
    return {text, value: null};
  }
}
const mixed = answerFrom(done);
const identity = {thread_id: thread};
const first = await browser(reader, 'threads.get_by_id', identity);
assert.deepEqual(first.items.data, done);
const documentEvents = await browser(reader, 'threads.create', {input: {
  attachments: [doc.id], inference_options: {},
  content: [{type: 'input_text', text: '请查看我上传的本机服务登记单，告诉我设备当前安装的发行版本号。'}]
}});
const secondThread = documentEvents.find(e => e.type === 'thread.created').thread.id;
assert.notEqual(secondThread, thread);
const secondDone = documentEvents.filter(e => e.type === 'thread.item.done').map(e => e.item);
const secondUser = secondDone.find(i => i.type === 'user_message');
assert.deepEqual(secondUser.attachments, [{...doc, thread_id: secondThread}]);
assert.deepEqual(secondUser.inference_options, {});
const documentAnswer = answerFrom(secondDone);
for (const file of [doc, image]) {
  assert.deepEqual(await browser(reader, 'attachments.delete', {attachment_id: file.id}), {});
  await assert.rejects(owner.files.retrieve(file.id), error => error.status === 404);
}
const page = await browser(reader, 'items.list', {...identity, order: 'asc'});
const reopened = await browser(reader, 'threads.get_by_id', identity);
assert.deepEqual(page, first.items);
assert.deepEqual(reopened, first);
const managedResponse = await owner.beta.chatkit.threads.listItems(thread, {order: 'asc'}).asResponse();
assert.equal(managedResponse.status, 200);
const managedRaw = await managedResponse.text();
capture('management.items', managedRaw);
const managed = JSON.parse(managedRaw);
const management = managed.data.find(i => i.id === user.id);
assert.deepEqual(management.attachments, [{...doc, preview_url: null}, image]);
assert.deepEqual(management.inference_options, {model: plan.model, tool_choice: null});
assert.deepEqual(managed.data.map(i => i.id), done.map(i => i.id));
wire.push({operation: 'management.items', data: managed.data});
await browser(sibling, 'threads.get_by_id', identity, 404);
await assert.rejects(client(plan.other).beta.chatkit.threads.retrieve(thread), e => e.status === 404);
const result = await owner.chat.completions.create({model: plan.model, temperature: 0, max_tokens: 16,
  chat_template_kwargs: {enable_thinking: false},
  messages: [{role: 'user', content: 'Compute 17 plus 25. Reply only with the number.'}]});
const chat = result.choices[0].message.content.trim();
assert.equal(chat, '42');
assert.equal(calls.length, 18);
assert.equal(new Set(calls.map(c => c.trace)).size, 18);
const receipt = {sdk: version, revision, mixed, documentAnswer, chat, thread, secondThread, item: user.id,
  uploads: [doc.id, image.id], document_sha256: sha(document), image_sha256: sha(picture),
  deleted: 2, peer_status: 404, browser_and_management_scope_checked: true, calls, wire};
writeFileSync(join(plan.out, 'client-result.json'), JSON.stringify(receipt), {flag: 'wx'});
assert.deepEqual(documentAnswer.value, {revision});
process.stdout.write(JSON.stringify(receipt));
