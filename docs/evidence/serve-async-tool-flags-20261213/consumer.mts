import type {Response, ResponseStreamEvent} from 'openai/resources/responses/responses.mjs';
import type {ProgramResponse, ProgramStreamEvent} from './stream_client.mjs';

export type Resource = ProgramResponse<Response>;
export type Event = ProgramStreamEvent<ResponseStreamEvent>;
type Item = Resource['output'][number];
type Tool = Resource['tools'][number];

export function flags(tool: Tool): unknown {
  switch (tool.type) {
    case 'namespace': return tool.tools.map(child => ({
      async: child.async, deferred: child.defer_loading, callers: child.allowed_callers,
      schema: child.type === 'function' ? child.output_schema : undefined,
    }));
    case 'function': return {async: tool.async, deferred: tool.defer_loading, schema: tool.output_schema};
    case 'custom': return {async: tool.async, deferred: tool.defer_loading};
    case 'mcp': return {deferred: tool.defer_loading};
    default: return null;
  }
}

export function item(value: Item): unknown {
  switch (value.type) {
    case 'function_call':
    case 'custom_tool_call': return value.async;
    case 'tool_search_output': return value.tools.map(tool => {
      // Inspect the actual discovered union before passing it to the top-level reader.
      if (tool.type === 'namespace') return tool.tools.map(child => ({
        async: child.async, deferred: child.defer_loading, callers: child.allowed_callers,
        schema: child.type === 'function' ? child.output_schema : undefined,
      }));
      return flags(tool);
    });
    case 'tool_search_call': return [value.call_id, value.execution, value.arguments];
    default: return null;
  }
}

export function resource(value: Resource) {
  return [value.tools.map(flags), value.output.map(item)];
}

export function event(value: Event) {
  if (value.type === 'response.output_item.added' || value.type === 'response.output_item.done')
    return item(value.item);
  if ('response' in value) return resource(value.response);
  return null;
}
