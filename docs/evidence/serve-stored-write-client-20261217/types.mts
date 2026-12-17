import type OpenAI from 'openai';

import {recoverStoredWrite} from '../../../tools/serve_responses/stream_client.mjs';
declare const client: OpenAI;
const options = {key:'k',capabilities:{}};
const reply = await recoverStoredWrite(client, '/v1/conversations', {metadata:{a:'值'}}, options);
if (reply.object==='list') {
  const key: string|undefined = reply.data[0]?.id;
  const ended: false = reply.has_more;
} else {
  const key: string = reply.id;
}
// @ts-expect-error key must be present
await recoverStoredWrite(client, '/v1/conversations', {}, {capabilities:{}});
// @ts-expect-error original JSON cannot contain a replay flag
await recoverStoredWrite(client, '/v1/conversations', {q4t_replay_only:true}, options);
