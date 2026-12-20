import OpenAI from 'openai';
import {readResponseInputPage} from '../client/write_client.mjs';

declare const client: OpenAI;
const result = await readResponseInputPage(client, 'resp_a', {
  after:'item_a', limit:1, order:'asc', beta:true, multiAgent:true,
  include:['file_search_call.results'], signal:new AbortController().signal,
});
const last: string = result.last_id;
const item: string = result.data[0].id;
if (result.has_more) await readResponseInputPage(client, 'resp_a', {after:last});
// @ts-expect-error No caller override of query serialization.
await readResponseInputPage(client, 'resp_a', {query:{}});
// @ts-expect-error The beta selector must be a boolean.
await readResponseInputPage(client, 'resp_a', {beta:'false'});
// @ts-expect-error Only a forward cursor is supported.
await readResponseInputPage(client, 'resp_a', {before:'item_a'});
