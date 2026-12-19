import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {loadSdk} from '../../../tools/serve_protocol/sdk.mjs';

const {OpenAI, version} = loadSdk(process.argv[2], process.argv[3]);
const wire = [];
let response;
const client = new OpenAI({
  apiKey: 'fixture', baseURL: 'https://q4t.invalid/v1', maxRetries: 0,
  fetch: async (input, init) => {
    const req = new Request(input, init);
    if (req.method === 'GET') {
      assert.equal(req.url, 'https://q4t.invalid/v1/responses/resp_history');
    } else {
      assert.equal(req.method, 'POST');
      assert.equal(req.url, 'https://q4t.invalid/v1/responses');
      wire.push(await req.json());
    }
    return Response.json(response);
  }
});
for (const item of JSON.parse(readFileSync(0, 'utf8'))) {
  response = {object:'response', id:'resp_history', status:'completed',
              model:'qwen3.8-flash-next', output:[item]};
  const result = await client.responses.retrieve('resp_history');
  await client.responses.create({model:response.model, input:result.output});
}
console.log(JSON.stringify({version, wire}));
