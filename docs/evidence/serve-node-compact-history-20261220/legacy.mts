import type {CompactWindowItem} from './stream_client.mjs';

export function localTarget(item: CompactWindowItem): string | undefined {
  if (item.type !== 'local_shell_call_output') return undefined;
  return item.call_id ?? item.id;
}

const legacy: CompactWindowItem = {type: 'local_shell_call_output', id: 'op', output: 'ok'};
const explicit: CompactWindowItem = {...legacy, id: 'done', call_id: 'op'};
// @ts-expect-error Only an absent field falls back to the original item ID.
const invalid: CompactWindowItem = {...legacy, call_id: null};
if (localTarget(legacy) !== 'op' || localTarget(explicit) !== 'op') throw Error('local result');

function source(item: CompactWindowItem): string | undefined {
  if (item.type !== 'web_search_call') return undefined;
  return item.action?.type === 'find_in_page' ? item.action.pattern : item.results?.[0].source_website_url;
}
const image = {type: 'image_result', image_url: 'i', source_website_url: 's', thumbnail_width: 34} as const;
const web: CompactWindowItem = {type: 'web_search_call', id: 'ws', status: 'incomplete', results: [image]};
const find: CompactWindowItem = {...web, action: {type: 'find_in_page', url: 'u', pattern: 'abc'}};
// @ts-expect-error An image requires its source URL.
const incomplete: CompactWindowItem = {...web, results: [{type: 'image_result', image_url: 'i'}]};
// @ts-expect-error Omitted and null actions have different meanings.
const empty: CompactWindowItem = {...web, action: null};
if (source(web) !== 's' || source(find) !== 'abc') throw Error('web history');
