import type {Resource, Event} from './consumer.mjs';
type Call = Extract<Resource['output'][number], {type:'apply_patch_call'}>;
type Child = Extract<Resource['tools'][number], {type:'namespace'}>['tools'][number];
type ChildFunction = Extract<Child,{type:'function'}>;
// @ts-expect-error Program callers must name the issuing call.
const parentless: NonNullable<Call['caller']> = {type:'program'};
// @ts-expect-error Unknown caller modes are not supported.
const invalidMode: Child['allowed_callers'] = ['other'];
// @ts-expect-error A declared output schema must be an object.
const invalidSchema: ChildFunction['output_schema'] = 'object';
type Item = Extract<Event,{type:'response.output_item.done'}>['item'];
declare const python: Extract<Item,{type:'code_interpreter_call'}>;
// @ts-expect-error A public interpreter child has its own item ID and no caller field.
python.caller;
