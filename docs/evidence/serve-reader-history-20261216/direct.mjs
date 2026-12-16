import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { pathToFileURL } from 'node:url';

const c = await import(pathToFileURL(process.argv[2] + '/stream_client.mjs'));
const results = {};
for (const [name, row] of Object.entries(JSON.parse(readFileSync(0, 'utf8')))) {
  const options = { request: row.request };
  if (process.argv[3] === 'current') options.toolHistory = row.history;
  const last = row.steps[3][1].split('\r\n').filter(line => line.startsWith('data:')).at(-1);
  const good = JSON.parse(last.slice(5)).response;
  const bad = JSON.parse(row.steps[1][1]);
  results[name] = {};
  for (const [label, result] of Object.entries({ good, bad })) {
    try {
      const calls = c.responseClientCalls(result, options);
      assert.deepEqual(calls.map(call => call.name), ['read_project_record']);
      results[name][label] = JSON.parse(calls[0].arguments).path;
    } catch (e) {
      assert.ok(e instanceof c.ResponseStreamProtocolError && e.message.includes(row.reason), e);
      results[name][label] = 'rejected';
    }
  }
}
process.stdout.write(JSON.stringify(results));
