import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const [tree, pkg, release] = process.argv.slice(2);
const {default: OpenAI} = await import(pathToFileURL(resolve(pkg, 'index.mjs')));
const {version} = JSON.parse(readFileSync(resolve(pkg, 'package.json')));
const {readCompactWindow, inspectCompactArchive, ResponseStreamProtocolError} =
  await import(pathToFileURL(resolve(tree, 'tools/serve_responses/stream_client.mjs')));
const rows = JSON.parse(readFileSync(0, 'utf8'));
let wire, selected, count = 0;
const client = new OpenAI({apiKey:'fixture', maxRetries:0, baseURL:'https://q4t.invalid/v1',
  fetch:async (url, options) => {
    ++count;
    assert.equal(String(url), 'https://q4t.invalid/v1/responses/compact');
    assert.equal(new Headers(options.headers).get('openai-beta'), selected ? 'responses_multi_agent=v1' : null);
    return new Response(wire, {headers:{'content-type':'application/json'}});
  }});
const values = {};
for (const {name, raw, request} of rows) {
  wire = raw;
  for (selected of [true, false]) {
    const headers = selected ? {'OpenAI-Beta':'responses_multi_agent=v1'} : {};
    const pending = client.post('/responses/compact', {body:request, headers, redirect:'error'});
    const saved = new Response(wire, {headers:{'content-type':'application/json'}});
    const options = {multiAgent:selected};
    const valid = release === 'new' && selected;
    for (const [mode, read] of [['read', () => readCompactWindow(pending, options)],
                                  ['archive', () => inspectCompactArchive(saved, options)]]) {
      if (valid) assert.deepEqual(await read(), JSON.parse(raw));
      else await assert.rejects(read(), ResponseStreamProtocolError);
      values[[name,selected,mode].join('/')] = valid;
    }
    assert.equal(saved.bodyUsed, false);
  }
}
assert.equal(count, rows.length*2);
console.log(JSON.stringify({version, count, values}));
