import { recoverStoredWrite, type StoredToolItem } from './tools/serve_responses/stream_client.mjs';
declare const client: Parameters<typeof recoverStoredWrite>[0];
const call = { type:'computer_call', id:'a', call_id:'c', status:'completed',
  actions:[{type:'move', x:1, y:0}, {type:'double_click', x:1, y:1, keys:null}, {type:'screenshot'}],
  pending_safety_checks:[{id:'check', code:null}] } as const;
const result = { type:'computer_call_output', id:'o', call_id:'c', status:'failed',
  output:{type:'computer_screenshot', file_id:'f'}, acknowledged_safety_checks:[{id:'check'}] } as const;
const originals: readonly StoredToolItem[] = [call, result,
  {...result, id:'p', output:{type:'computer_screenshot'}},
  {...result, id:'q', output:{type:'computer_screenshot', image_url:'https://example.invalid/shot'}}];
await recoverStoredWrite(client, '/v1/conversations/conv_a/items',
  {items:originals.map(({id}) => ({id}))}, {key:'lookup', capabilities:{}, storedToolItems:originals});
// @ts-expect-error A screenshot cannot designate both a file and a URL.
const both: StoredToolItem = {...result, output:{...result.output,image_url:'AQ=='}};
// @ts-expect-error The public safety check must retain its ID.
const missing: StoredToolItem = {...call, pending_safety_checks:[{message:'required'}]};
// @ts-expect-error A pointer coordinate cannot be a Boolean.
const bad: StoredToolItem = {...call, actions:[{type:'move', x:false, y:1}]};
// @ts-expect-error Explicit null is not a redacted URL.
const empty: StoredToolItem = {...result, output:{type:'computer_screenshot', image_url:null}};
