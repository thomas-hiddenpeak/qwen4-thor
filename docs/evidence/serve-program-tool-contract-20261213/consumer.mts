import type {Response, ResponseStreamEvent} from 'openai/resources/responses/responses.mjs';
import type {ProgramResponse, ProgramStreamEvent} from './stream_client.mjs';

type Resource = ProgramResponse<Response>;
type Output = Resource['output'][number];
type Event = ProgramStreamEvent<ResponseStreamEvent>;
type Callable = Extract<Resource['tools'][number],
  {type: 'function'|'custom'|'shell'|'apply_patch'|'code_interpreter'|'mcp'}>;

export function modes(tool: Callable) {
  return tool.allowed_callers;
}

export function inspect(item: Output) {
  switch (item.type) {
    case 'function_call':
    case 'custom_tool_call':
    case 'shell_call':
    case 'shell_call_output':
    case 'apply_patch_call':
    case 'apply_patch_call_output':
      return item.caller?.type === 'program' ? item.caller.caller_id : null;
    case 'program':
      return item.call_id;
    default:
      return null;
  }
}

export function resource(response: Resource) {
  const defs = response.tools.flatMap(tool => {
    if (tool.type !== 'namespace') return [];
    return tool.tools.map(child => ({
      name: child.name, allowed: child.allowed_callers,
      output: child.type === 'function' ? child.output_schema : null,
    }));
  });
  const choice = response.tool_choice;
  return {refs: response.output.map(inspect), defs,
    explicitProgram: choice != null && typeof choice === 'object' && choice.type === 'programmatic_tool_calling'};
}

export function event(value: Event) {
  if (value.type === 'response.output_item.added' || value.type === 'response.output_item.done')
    return inspect(value.item);
  if (value.type === 'response.completed') return resource(value.response);
  return null;
}

export type {Resource, Event};
