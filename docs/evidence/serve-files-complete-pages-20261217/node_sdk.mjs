import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';

const root = pathToFileURL(process.argv[2] + '/');
const {iterFilePages} = await import(new URL('tools/serve_responses/files_client.mjs', root));
const {loadSdk} = await import(new URL('tools/serve_protocol/sdk.mjs', root));
const {OpenAI, version} = loadSdk(process.argv[3], process.argv[4]);
const reports = {async:{}};
for (const [name, parts] of Object.entries(JSON.parse(readFileSync(0)))) {
  const limit = name === 'full' ? 10000 : 1;
  let reads = 0, closed = 0, gets = 0;
  const client = new OpenAI({apiKey:'mock', baseURL:'https://offline.invalid/v1',
    fetch: async (target, init) => {
      assert.equal(++gets, 1);
      assert.equal(init.method, 'GET');
      const url = new URL(target);
      assert.equal(url.pathname, '/v1/files');
      assert.deepEqual(Object.fromEntries(url.searchParams), {limit:String(limit), order:'desc'});
      const headers = {'content-type':'application/json; charset=utf-8'};
      if (name === 'range') headers['content-range'] = 'bytes 0-40/128';
      if (name === 'media') headers['content-type'] += ', text/plain';
      const stream = new ReadableStream({
        pull(ctrl) {
          if (reads === parts.length) { ++closed; ctrl.close(); }
          else ctrl.enqueue(Buffer.from(parts[reads++], 'hex'));
        },
        cancel() { ++closed; },
      }, {highWaterMark:0});
      return new Response(stream, {headers, status:name === 'partial' ? 206 : 200});
    }});
  let result = 0;
  try {
    for await (const page of iterFilePages(client, {limit})) {
      if (['single','split','exact'].includes(name)) assert.equal(page.data[0].filename, '资料-🐉.bin');
      result += page.data.length;
    }
  } catch (error) {
    if (!(error instanceof TypeError || error instanceof SyntaxError)) throw error;
    result = 'rejected';
  }
  assert.equal(closed,1);
  reports.async[name] = {result, reads, gets, closed};
}
console.log(JSON.stringify({version,reports}));
