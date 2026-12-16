import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { pathToFileURL } from 'node:url';

const client = await import(pathToFileURL(process.argv[2]));
function ok(action) {
  try {
    action();
    return true;
  } catch (error) {
    if (error instanceof SyntaxError) return 'SyntaxError';
    if (!(error instanceof client.ProtocolError)) throw error;
    return false;
  }
}
for await (const line of createInterface({ input: process.stdin })) {
  const { id, messages, pages, result } = JSON.parse(line);
  const saved = ok(() => {
    const out = client.restoreStoredMessages(id, pages, { expectedCount: 2 });
    assert.deepEqual(JSON.parse(JSON.stringify(out)), messages);
  });
  let count = 0;
  const ready = ok(() => client.prepareToolCalls(result, { read() { count++; } }));
  console.log(JSON.stringify([saved, ready, count]));
}
