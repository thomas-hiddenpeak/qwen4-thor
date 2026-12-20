import OpenAI from 'openai';
import {readConversationItemPage} from '../client/write_client.mjs';

declare const client: OpenAI;
const processedIds: string[] = [];
const page = await readConversationItemPage(client, 'conv_a', {
  order:'asc', limit:2, include:['file_search_call.results'], processedIds,
  signal:new AbortController().signal,
});
const more: boolean = page.has_more;
const itemType: string = page.data[0].type;
processedIds.push(...page.data.map(item => item.id));
// @ts-expect-error A bare cursor cannot replace the committed ID list.
await readConversationItemPage(client, 'conv_a', {after:'item_a'});
// @ts-expect-error Responses selectors are unavailable on this path.
await readConversationItemPage(client, 'conv_a', {beta:true});
// @ts-expect-error The list must preserve processing order.
await readConversationItemPage(client, 'conv_a', {processedIds:new Set(processedIds)});
