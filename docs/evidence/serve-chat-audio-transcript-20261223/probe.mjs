// Run only the selected tree's public client. Keep the original inputs for comparison.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';

const c = await import(pathToFileURL(resolve('tools/examples/js/chat_client.mjs')));
const rows = {};
for (const [label, [packet, sse, tool]] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const msg = packet.choices[0].message, audio = msg.audio, ref = { id: audio.id };
  const history = [{role: 'user', content: 'hi'}, msg];
  const turn = c.parseCompletion(tool);
  turn.message.audio = audio;
  const results = { [turn.message.tool_calls[0].id]: 'done' };
  const final = c.parseCompletion({ ...packet, choices: [{ ...packet.choices[0],
    message: { role: 'assistant', content: 'ok' } }] });
  Object.assign(final.message, msg);
  const inputs = [packet, tool, history, turn.message, final.message], before = structuredClone(inputs);
  const checks = [];
  function probe(path, run, expected) {
    try {
      assert.deepEqual(run(), expected);
      rows[label + '/' + path] = 'ok';
    } catch (error) {
      if (!(error instanceof c.ProtocolError) || !error.message.includes('transcript')) throw error;
      rows[label + '/' + path] = 'rejected';
    }
  }
  probe('json', () => c.parseJsonWire(Buffer.from(JSON.stringify(packet))).result.message.audio, audio);
  probe('sse', () => c.parseSseWire(Buffer.from(sse)).result.message.audio, audio);
  probe('request', () => c.makeRequest(history).messages.at(-1).audio, ref);
  probe('schema', () => c.withJsonSchema({ messages: history }, { type: 'object' }).messages.at(-1).audio, ref);
  probe('final', () => c.appendFinal([], final).at(-1).audio, ref);
  probe('receipt', () => c.validateOutputReceipts({
    audio: {voice: 'ryan', format: 'wav'}, modalities: ['audio'] }, final), undefined);
  probe('prepare', () => c.prepareToolCalls(turn, { read_record(value) { checks.push(value); } })[0].arguments, {});
  probe('results', () => c.appendToolResults([], turn, results)[0].audio, ref);
  probe('errors', () => c.appendToolErrors([], turn, results)[0].audio, ref);
  if (checks.length) assert.deepEqual(checks, [{}]);
  rows[label + '/callbacks'] = checks.length;
  assert.deepEqual(inputs, before);
  const projected = [{ ...msg, audio: ref }];
  assert.deepEqual(c.makeRequest(projected).messages, projected);
}
console.log(JSON.stringify(rows));
