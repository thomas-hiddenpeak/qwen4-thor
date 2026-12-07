import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
import { gunzipSync } from 'node:zlib';

const [directory, fixture, version, install, repo] = process.argv.slice(2);
const {loadSdk} = await import(pathToFileURL(resolve(repo, 'tools/serve_protocol/sdk.mjs')));
const {OpenAI} = loadSdk(install, version);
const sha = bytes => createHash('sha256').update(bytes).digest('hex');
const report = JSON.parse(readFileSync(resolve(directory, 'managed.json')));
const archive = readFileSync(resolve(directory, 'managed-wires.json.gz'));
assert.equal(sha(archive), report.wire_archive_sha256);
const wire = JSON.parse(gunzipSync(archive));
const word = readFileSync(fixture);
const model = 'qwen3.8-flash-next';
const expected = 'Real second paragraph';
const input = data => [{role: 'user', content: [{type: 'input_file', filename: 'word.doc',
  file_data: 'data:application/msword;base64,' + data.toString('base64')}]}];
const results = {};
for (const [role, record] of Object.entries(report.packages)) {
  const steps = ['corrupt', 'count', 'document', 'audio', 'continuation', 'free-text'];
  const seen = [];
  const meta = record.outcomes;
  async function respond(url, options) {
    const name = steps[seen.length];
    const route = ['audio', 'continuation'].includes(name) ? 'chat/completions' :
      name === 'count' ? 'responses/input_tokens' : 'responses';
    assert.equal(String(url), 'https://example.invalid/v1/' + route);
    assert.equal(options.method, 'POST');
    const body = JSON.parse(options.body);
    if (name === 'continuation') assert.deepEqual(body.messages, record.continuation_messages);
    else if (name !== 'audio') {
      const bytes = Buffer.from(body.input[0].content[0].file_data.split(',')[1], 'base64');
      assert.deepEqual(bytes, name === 'corrupt' ? word.subarray(0, 32) : word);
    }
    const bytes = Buffer.from(wire[role + '/' + name], 'base64');
    assert.equal(bytes.length, record.responses[name].bytes);
    assert.equal(sha(bytes), record.responses[name].sha256);
    seen.push(name);
    const type = name === 'audio' && meta.audio_format === 'pcm16' ? 'text/event-stream' : 'application/json';
    return new Response(bytes, {status: name === 'corrupt' ? 400 : 200,
      headers: {'content-type': type, 'x-request-id': 'replay-' + name}});
  }
  const sdk = new OpenAI({baseURL: 'https://example.invalid/v1', apiKey: 'replay', maxRetries: 0, fetch: respond});
  await assert.rejects(() => sdk.responses.create({model, input: input(word.subarray(0,32))}),
    e => e.status === 400 && e.code === 'invalid_file_document');
  const counted = (await sdk.responses.inputTokens.count({model,input: input(word)})).input_tokens;
  const document = await sdk.responses.create({model,input: input(word)});
  assert.equal(counted,421);
  assert.equal(document.usage.input_tokens,counted);
  assert.deepEqual(JSON.parse(document.output_text),{paragraph: expected});
  const stream = meta.audio_format === 'pcm16';
  const completion = await sdk.chat.completions.create({model,stream,modalities:['audio'],
    audio:{voice:'ryan',format:meta.audio_format},messages:[{role:'user',content:expected}]});
  let audio, text, id, usage;
  if (stream) {
    const parts = [], finishes = [], usages = [];
    for await (const chunk of completion) {
      if (chunk.usage) usages.push(chunk.usage);
      for (const choice of chunk.choices) {
        if (choice.finish_reason) finishes.push(choice.finish_reason);
        if (choice.delta.audio) parts.push(choice.delta.audio);
      }
    }
    assert.deepEqual(finishes,['stop']);
    assert.equal(usages.length,1);
    usage=usages[0];
    const ids=parts.filter(p => p.id).map(p => p.id);
    assert.equal(ids.length,1);
    id=ids[0];
    text=parts.map(p => p.transcript ?? '').join('');
    audio=Buffer.concat(parts.filter(p => p.data).map(p => Buffer.from(p.data,'base64')));
  } else {
    assert.equal(completion.choices[0].message.content,null);
    assert.equal(completion.choices[0].finish_reason,'stop');
    const spoken=completion.choices[0].message.audio;
    id=spoken.id; text=spoken.transcript; audio=Buffer.from(spoken.data,'base64');
    usage=completion.usage;
  }
  assert.ok(usage.completion_tokens_details.audio_tokens>0);
  assert.deepEqual([text,sha(audio),audio.length],[expected,meta.audio_sha256,meta.audio_bytes]);
  assert.deepEqual(record.continuation_messages[0],{role:'assistant',content:null,audio:{id}});
  const follow=await sdk.chat.completions.create({model,messages:record.continuation_messages});
  assert.equal(follow.choices[0].message.content,expected);
  const answer=await sdk.responses.create({model,input:input(word)});
  assert.equal(answer.output_text,expected);
  assert.equal(answer.status,'completed');
  assert.deepEqual(seen,steps);
  results[role]={responses:seen.length,count:counted,used:document.usage.input_tokens,free_text:answer.output_text,
    continued:follow.choices[0].message.content,audio_sha256:sha(audio),audio_bytes:audio.length,format:meta.audio_format};
}
console.log(JSON.stringify({sdk:'node-'+version,archive_sha256:sha(archive),results}));
