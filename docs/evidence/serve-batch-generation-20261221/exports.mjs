import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const [old, next] = await Promise.all(process.argv.slice(2).map(p => import(pathToFileURL(p))));
const fixture = file => readFileSync(new URL('../serve-batch-business-20261111/' + file, import.meta.url), 'utf8');
const request = JSON.parse(fixture('chat-input.jsonl').split('\n')[0]).body;
const body = JSON.parse(fixture('chat-output.wire')).response.body;
assert.deepEqual(Object.keys(next).sort(), [...Object.keys(old), 'validateOutputReceipts'].sort());
const parsed = next.parseCompletion(body);
assert.deepEqual(parsed, old.parseCompletion(body));
assert.equal(parsed.message.content, '42');
next.validateOutputReceipts(request, parsed);
assert.throws(() => next.validateOutputReceipts({...request, logprobs: true}, parsed), next.ProtocolError);
