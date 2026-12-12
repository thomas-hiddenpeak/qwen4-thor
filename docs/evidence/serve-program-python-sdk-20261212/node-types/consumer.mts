import type OpenAI from 'openai';
import type {
  Response, ResponseStreamEvent,
} from 'openai/resources/responses/responses.mjs';
import type {
  ProgramResponse, ProgramStreamEvent,
} from '../../../../tools/serve_responses/stream_client.mjs';

export type Resource = ProgramResponse<Response>;
export type StreamEvent = ProgramStreamEvent<ResponseStreamEvent>;

function summary(response: Resource) {
  const program = response.output.find(item => item.type === 'program');
  const result = response.output.find(item => item.type === 'program_output');
  const child = response.output.find(item => item.type === 'code_interpreter_call');
  const tool = response.tools.find(tool => tool.type === 'code_interpreter');
  const programTool = response.tools.some(tool => tool.type === 'programmatic_tool_calling');
  if (!program || !result || !child || !programTool || !tool?.allowed_callers?.includes('programmatic'))
    throw new Error('Missing program, child or execution mode');
  const output = child.outputs?.find(output => output.type === 'logs');
  if (program.call_id !== result.call_id || output?.logs.trim() !== result.result)
    throw new Error('Wrong parent or Python result');
  return { id: response.id, parent: program.call_id, child: child.id,
           container: child.container_id, answer: result.result };
}

async function journal(events: AsyncIterable<StreamEvent>) {
  const programItems = [];
  let frames = 0;
  let terminal: ReturnType<typeof summary> | undefined;
  for await (const event of events) {
    if (event.sequence_number !== frames++) throw new Error('Discontinuous stream');
    if (event.type === 'response.output_item.done' &&
        (event.item.type === 'program' || event.item.type === 'program_output'))
      programItems.push({ type: event.item.type, parent: event.item.call_id });
    if (event.type === 'response.completed') terminal = summary(event.response);
  }
  return { frames, programItems, terminal };
}

export async function observe(client: OpenAI, id: string) {
  const stored = await client.responses.retrieve(id, { include: ['code_interpreter_call.outputs'] });
  const stream = await client.responses.retrieve(id, { stream: true, include: ['code_interpreter_call.outputs'] });
  return { stored: summary(stored), ...await journal(stream) };
}
