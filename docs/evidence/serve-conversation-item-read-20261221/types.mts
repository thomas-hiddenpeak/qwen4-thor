import OpenAI from 'openai';
import {readConversationItem} from '../client/write_client.mjs';

declare const client: OpenAI;
const include = ['message.input_image.image_url'] as const;
const row = await readConversationItem(client, 'conv_a', 'item_b', {
  include, signal:new AbortController().signal,
});
const id: string = row.id;
const tag: string = row.type;
const content: unknown = row.content;
// @ts-expect-error An item ID is mandatory.
await readConversationItem(client, 'conv_a');
// @ts-expect-error Only Responses supports beta.
await readConversationItem(client, 'conv_a', 'item_b', {beta:true});
// @ts-expect-error A single item cannot have a page cursor.
await readConversationItem(client, 'conv_a', 'item_b', {processedIds:['f']});
// @ts-expect-error An unverified nested value is not typed as plain text.
const text: string = row.content;
