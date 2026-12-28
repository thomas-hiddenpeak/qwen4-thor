/** Compile against the published declarations. No SDK call runs here. */
import {
  ResponsePending, ResponseStreamCursor, cancelBackgroundResponse,
  recoverStoredResponse, replayStoredResponse, resumeStoredResponse,
  retrieveStoredResponse,
} from '../../../tools/serve_responses/stream_client.mjs';

export async function continuePending(
  client: Parameters<typeof retrieveStoredResponse>[0] & Parameters<typeof cancelBackgroundResponse>[0]
    & Parameters<typeof recoverStoredResponse>[0] & Parameters<typeof resumeStoredResponse>[0],
  request: {background: true; stream: true}, notice: ResponsePending, key: Uint8Array,
  idempotencyKey: string, capabilities: object,
) {
  const auth = {key, scope:'tenant/operation'};
  const responseId = notice.response_id;
  const token: string = notice.checkpoint(auth);
  const pending = ResponsePending.fromCheckpoint(token, {...auth, responseId});
  const cursor = new ResponseStreamCursor(responseId);
  const known = {pending, responseId, beta:true};
  // Each closure represents a separate caller decision.
  const actions = {
    key: () => recoverStoredResponse(client, request, {...known, key:idempotencyKey, capabilities}),
    get: () => retrieveStoredResponse(client, request, known),
    cancel: () => cancelBackgroundResponse(client, request, known),
    resume: () => resumeStoredResponse(client, request, {pending, cursor, beta:true}),
    replay: () => replayStoredResponse(client, request, {pending, cursor, beta:true}),
  };
  // @ts-expect-error A serialized token must be restored with its original scope and key.
  const bad = () => retrieveStoredResponse(client, request, {responseId, pending:token});
  void bad;
  return actions;
}
