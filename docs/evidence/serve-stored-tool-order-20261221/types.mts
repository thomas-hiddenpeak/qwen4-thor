import { replayStoredResponse, ResponseStreamCursor } from '../../../tools/serve_responses/stream_client.mjs';

declare const sdk: Parameters<typeof replayStoredResponse>[0];
declare const body: object;
declare const cursor: ResponseStreamCursor;
declare const observed: {id: string; status: 'completed'; output: unknown[]};
const reply = await replayStoredResponse<typeof observed>(sdk, body, {
  cursor, observed, beta: true, multiAgent: false, signal: new AbortController().signal,
});
const stored: true = reply.store;
const id: string = reply.id;
const output: unknown[] = reply.output;
await replayStoredResponse(sdk, body, { cursor: new ResponseStreamCursor(id, 4) });
// @ts-expect-error The target is supplied by a cursor.
await replayStoredResponse(sdk, body, { responseId: id });
// @ts-expect-error A replay never starts after a sequence.
await replayStoredResponse(sdk, body, { cursor, starting_after: 4 });
// @ts-expect-error The prior terminal must identify a response.
await replayStoredResponse(sdk, body, { cursor, observed: {} });
