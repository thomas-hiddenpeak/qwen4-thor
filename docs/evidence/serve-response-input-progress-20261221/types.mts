import OpenAI from 'openai';
import {readResponseInputPage} from '../client/write_client.mjs';

declare const client: OpenAI;
const ids: readonly string[] = ['tool_x','message_y'];
const page = await readResponseInputPage(client, 'resp_x', {
  processedIds:ids, order:'asc', limit:2, beta:true, multiAgent:true,
});
const next = [...ids,...page.data.map(item => item.id)];
if (page.has_more) {
  await readResponseInputPage(client, 'resp_x', {processedIds:next,after:page.last_id});
  await readResponseInputPage(client, 'resp_x', {after:page.last_id});
}
// @ts-expect-error IDs are ordered strings.
await readResponseInputPage(client, 'resp_x', {processedIds:[true]});
// @ts-expect-error Pass the list, not a single cursor.
await readResponseInputPage(client, 'resp_x', {processedIds:'item'});
// @ts-expect-error Null is not a progress list.
await readResponseInputPage(client, 'resp_x', {processedIds:null});
