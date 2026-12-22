// Same fixture as Python, with a lazy data getter at the page boundary.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';
import { resolve } from 'node:path';
const c = await import(pathToFileURL(resolve('tools/examples/js/chat_client.mjs')));
const results = {};
for (const [key, [cid, pages, later]] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const before = structuredClone([pages, later]);
  if (key.startsWith('bytes-')) {
    const bill = pages.reduce((sum, page) => sum + Buffer.byteLength(JSON.stringify(page)), 0);
    pages[1].data.at(-1).content += 'a'.repeat(2**25 - bill + Number(key.at(-1)));
  }
  let reads = 0, result;
  const second = later ? { ...pages[1], get data() { return ++reads === 1 ? pages[1].data : later; } } : pages[1];
  try {
    const messages = c.restoreStoredMessages(cid, [pages[0], second], { expectedCount: 6 });
    assert.equal(messages.length, 6);
    assert.equal(messages[4].tool_call_id, messages[3].tool_calls[0].id);
    assert.equal(messages[1].role, 'assistant');
    assert.deepEqual(messages[1].content, before[0][0].data[1].original_content_parts);
    const value = messages[2].content;
    result = [messages[4].content, Array.isArray(value) ? value[0].input_audio.data : null];
    messages[3].tool_calls[0].id = 'edited';
  } catch (error) {
    if (!(error instanceof c.ProtocolError)) throw error;
    result = 'invalid';
  }
  if (!key.startsWith('bytes-')) assert.deepEqual([pages, later], before);
  results[key] = [result, reads];
}
console.log(JSON.stringify(results));
