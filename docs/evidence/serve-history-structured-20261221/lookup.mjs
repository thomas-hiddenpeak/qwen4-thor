import assert from 'node:assert/strict';
import {readFileSync} from 'node:fs';
import {resolve} from 'node:path';
import {pathToFileURL} from 'node:url';

const {options,cases} = JSON.parse(readFileSync(0, 'utf8'));
const {recoverStoredWrite,ResponseStreamProtocolError} =
  await import(pathToFileURL(resolve(process.argv[2], 'tools/serve_responses/stream_client.mjs')));
for (const [row,valid] of cases) {
  const page = {object:'list',data:[row],first_id:row.id,last_id:row.id,has_more:false};
  const request = {items:[{id:row.id}]};
  let sent = 0;
  const lookup = recoverStoredWrite({async post(path, opts) {
    ++sent;
    assert.equal(path, '/conversations/conv_x/items');
    assert.deepEqual(opts.body, {...request,q4t_replay_only:true});
    return page;
  }}, '/v1/conversations/conv_x/items', request, options);
  if (valid) assert.deepEqual(await lookup,page);
  else await assert.rejects(lookup,ResponseStreamProtocolError);
  assert.equal(sent,1);
}
