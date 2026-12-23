// Explicitly request modern tool_calls without rewriting older conversation turns.
import { ExactJsonNumber, MAX_TOOL_CALLS, parseJson, requireValue, stringifyJson } from './chat_client.mjs';

const object = v => v !== null && typeof v === 'object' && !Array.isArray(v) && !(v instanceof ExactJsonNumber);
const fields = new Set(['name', 'description', 'parameters', 'strict']);

/**
 * Return an independent request. Only explicit parallel_tool_calls: true
 * permits a batch. Pass the resulting response to appendToolResults.
 * This never sends, retries, or validates a full schema or message history.
 */
export function migrateLegacyFunctions(request) {
  const body = parseJson(stringifyJson(request), {exactNumbers:true});
  requireValue(object(body), 'request');
  requireValue(Array.isArray(body.messages) && body.messages.length, 'messages');
  requireValue(!Object.hasOwn(body, 'parse_response') || body.parse_response === true, 'parse_response');
  for (const field of ['tools', 'tool_choice']) {
    requireValue(body[field] == null, field);
    delete body[field];
  }
  const {functions, function_call:choice} = body;
  delete body.functions;
  delete body.function_call;
  requireValue(functions != null || choice != null, 'functions');
  if (!Object.hasOwn(body, 'parallel_tool_calls')) body.parallel_tool_calls = false;
  requireValue(typeof body.parallel_tool_calls === 'boolean', 'parallel_tool_calls');
  const names = new Set();
  if (functions != null) {
    requireValue(Array.isArray(functions) && functions.length > 0 && functions.length <= MAX_TOOL_CALLS,
      'functions');
    body.tools = functions.map((fn, i) => {
      const path = `functions[${i}]`;
      requireValue(object(fn) && Object.keys(fn).every(key => fields.has(key)), path);
      requireValue(typeof fn.name === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(fn.name) &&
        !names.has(fn.name), path + '.name');
      names.add(fn.name);
      if (Object.hasOwn(fn, 'description')) requireValue(typeof fn.description === 'string', path + '.description');
      if (Object.hasOwn(fn, 'parameters')) requireValue(object(fn.parameters), path + '.parameters');
      requireValue(fn.strict == null || typeof fn.strict === 'boolean', path + '.strict');
      return {type:'function', function:fn};
    });
  }
  if (object(choice)) {
    requireValue(Object.keys(choice).length === 1 && names.has(choice.name), 'function_call.name');
    body.tool_choice = {type:'function', function:choice};
  } else if (choice != null) {
    requireValue(choice === 'none' || choice === 'auto', 'function_call');
    body.tool_choice = choice;
  }
  return body;
}
