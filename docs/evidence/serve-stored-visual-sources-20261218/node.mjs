import { readFileSync } from 'node:fs';
import { resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
const { restoreStoredMessages, ProtocolError } = await import(
    pathToFileURL(resolve('tools/examples/js/chat_client.mjs')));
const { completion, cases } = JSON.parse(readFileSync(0, 'utf8'));
const decisions = {};
for (const [label, page] of Object.entries(cases)) {
  try {
    restoreStoredMessages(completion, [page], {expectedCount:1});
    decisions[label] = true;
  } catch (error) {
    if (!(error instanceof ProtocolError)) throw error;
    decisions[label] = error.message;
  }
}
console.log(JSON.stringify(decisions));
