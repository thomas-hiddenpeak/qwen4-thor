import type {ResponseItem} from 'openai/resources/responses/responses.mjs';
import type {ConversationItem} from 'openai/resources/conversations/items.mjs';
import type {ProgramHistoryItem} from './stream_client.mjs';

export type Input = ProgramHistoryItem<ResponseItem>;
export type Conversation = ProgramHistoryItem<ConversationItem>;

export function inspect(item: Input | Conversation) {
  if (item.type === 'custom_tool_call' || item.type === 'function_call') return item.async;
  if (item.type === 'tool_search_output') return item.tools.flatMap(t =>
    t.type === 'namespace' ? t.tools.map(c => [c.defer_loading, c.async, c.allowed_callers,
      c.type === 'function' ? c.output_schema : undefined]) : []);
  if (item.type === 'function_call_output' || item.type === 'custom_tool_call_output')
    return item.caller?.type === 'program' ? item.caller.caller_id : null;
  return null;
}

export function historyPage(page: {data: ResponseItem[] | ConversationItem[]}) {
  return page.data.map(inspect);
}

// Type-only controls apply to both SDK versions.
type Call = Extract<Input, {type: 'custom_tool_call'}>;
declare let call: Call;
if (false) {
  // @ts-expect-error Stored calls use a boolean flag.
  call.async = 'later';
  // @ts-expect-error Callers must be direct or attributed to an identified program.
  call.caller = {type: 'program'};
}
