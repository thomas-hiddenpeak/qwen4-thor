import type { Resource, StreamEvent } from './consumer.mjs';

type Result = Extract<Resource['output'][number], { type: 'program_output' }>;
// @ts-expect-error Every result identifies the parent program call.
const missingParent: Result = { type: 'program_output', id: 'out', result: 'x', status: 'completed' };

type Finished = Extract<StreamEvent, { type: 'response.output_item.done' }>;
declare const child: Extract<Finished['item'], { type: 'code_interpreter_call' }>;
// @ts-expect-error The public Python child does not carry the program's call ID.
child.call_id;
// @ts-expect-error The public Python child has no caller property.
child.caller;

type CodeTool = Extract<Resource['tools'][number], { type: 'code_interpreter' }>;
// @ts-expect-error Only direct and programmatic are public caller modes.
const badMode: NonNullable<CodeTool['allowed_callers']> = ['unknown'];
