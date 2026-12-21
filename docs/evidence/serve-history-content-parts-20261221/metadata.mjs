// Feed the original history pages to the production reader without network I/O.
import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {readConversationItemPage} from '../../../tools/serve_responses/write_client.mjs';

const results = [];
for (const {name,reply,include} of JSON.parse(readFileSync(0,'utf8'))) {
  let calls = 0;
  const baseURL = 'https://q4t.invalid/v1';
  const client = {withOptions:() => ({baseURL, buildURL:path => baseURL+path,
    request() { assert.fail(); }, get() {
      ++calls;
      return {asResponse:async () => Response.json(reply)};
    }})};
  try {
    const page = await readConversationItemPage(client,'conv_A',{include});
    assert.deepEqual(page,reply);
    results.push(true);
  } catch (e) {
    assert(e instanceof TypeError && /history/.test(e.message), name+' '+String(e));
    results.push(false);
  }
  assert.equal(calls,1);
}
console.log(JSON.stringify(results));
