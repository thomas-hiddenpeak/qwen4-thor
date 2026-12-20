import type {CompactedResponse} from 'openai/resources/responses/responses.mjs';
declare const window: CompactedResponse;
for (const item of window.output) {
  if (item.type === 'message' && item.role === 'user') console.log(item.id);
}
