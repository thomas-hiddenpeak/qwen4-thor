import type OpenAI from 'openai';
import {createEmbeddings, createModeration} from '../client/write_client.mjs';

export async function checkResults(client: OpenAI, model: string, signal: AbortSignal) {
  const options = {expectedModel: model, signal};
  const vectors = await createEmbeddings(client, {model, input: ['a', 'b']}, options);
  const values: string | number[] = vectors.data[0].embedding;
  const count: number = vectors.usage.prompt_tokens;
  await createEmbeddings(client, {model, input: [[1], [2]], dimensions:32, encoding_format:'base64'});
  const verdict = await createModeration(client, {input: ['a', 'b']}, options);
  const flags: boolean[] = verdict.results.map(row => row.flagged);
  await createModeration(client, {model, input: [{type:'text', text:'one group'}]});
  return {values, count, flags};
}

function invalid(client: OpenAI) {
  // @ts-expect-error mixed token IDs and text
  createEmbeddings(client, {model:'m', input:[1,'b']});
  // @ts-expect-error an image URL requires the nested object
  createModeration(client, {input:[{type:'image_url',image_url:'bad'}]});
}
