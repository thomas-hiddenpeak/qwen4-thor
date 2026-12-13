import type {Resource} from './consumer.mjs';

declare let fn: Extract<Resource['tools'][number], {type: 'function'}>;
declare let found: Extract<Resource['output'][number], {type: 'tool_search_output'}>;
declare let child: Extract<typeof found.tools[number], {type: 'namespace'}>['tools'][number];
declare let call: Extract<Resource['output'][number], {type: 'custom_tool_call'}>;
declare let shell: Extract<Resource['tools'][number], {type: 'shell'}>;

// @ts-expect-error Async is an optional boolean.
fn.async = 'later';
// @ts-expect-error Discovered definitions use the same flag types.
child.defer_loading = 1;
// @ts-expect-error Discovered callers must be valid modes.
child.allowed_callers = ['external'];
// @ts-expect-error The output flag also uses a boolean.
call.async = 'yes';
// @ts-expect-error Shell declarations do not have an async flag.
shell.async = true;
