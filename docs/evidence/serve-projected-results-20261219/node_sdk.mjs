import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const {OpenAI, version} = loadSdk(process.argv[2], process.argv[3]);
const pages = JSON.parse(readFileSync(0, 'utf8'));
const observed = {};
let expected, source;
const sdk = new OpenAI({
  baseURL: 'https://q4t.invalid/v1', apiKey: 'fixture', maxRetries: 0,
  fetch: async (input, init) => {
    const req = new Request(input, init);
    if (req.method === 'GET') {
      assert.equal(req.url, 'https://q4t.invalid/v1/' + expected);
      return Response.json(pages[source].value);
    }
    assert.equal(req.method, 'POST');
    assert.equal(req.url, 'https://q4t.invalid/v1/responses');
    observed[source].wire.push(await req.json());
    return Response.json({object:'response', id:'resp_result', status:'completed', model:'cpu', output:[]});
  }
});
for (source of ['input', 'conversation']) {
  let page;
  if (source === 'input') {
    expected = 'responses/resp_fixture/input_items?order=asc';
    page = await sdk.responses.inputItems.list('resp_fixture', {order:'asc'});
  } else {
    expected = 'conversations/conv_fixture/items?order=asc';
    page = await sdk.conversations.items.list('conv_fixture', {order:'asc'});
  }
  observed[source] = {saved:page.data, wire:[]};
  for (const mode of ['explicit', 'omitted', 'null', 'reversed']) {
    const input = structuredClone(page.data);
    if (mode !== 'explicit') {
      for (const row of input.slice(2)) {
        if (mode === 'null') row.call_id = null;
        else delete row.call_id;
      }
    }
    if (mode === 'reversed') [input[2], input[3]] = [input[3], input[2]];
    await sdk.responses.create({model:'cpu', input});
  }
}
console.log(JSON.stringify({version, observed}));
