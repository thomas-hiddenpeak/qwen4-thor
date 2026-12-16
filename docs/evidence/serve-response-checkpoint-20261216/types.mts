import { ResponseStreamCursor, type ResponseCheckpointOptions } from './client/tools/serve_responses/stream_client.mjs';

declare const current: ResponseStreamCursor;
declare const options: ResponseCheckpointOptions;
declare const responseId: string;
const token: string = current.checkpoint(options);
const restored = ResponseStreamCursor.fromCheckpoint(token, { ...options, responseId });
const closed: boolean = restored.terminal;
const position: number | null = restored.sequence_number;
// @ts-expect-error The trusted response ID is required independently of the token.
ResponseStreamCursor.fromCheckpoint(token, options);
// @ts-expect-error A credential string must not be the checkpoint key.
current.checkpoint({ key: 'api-key', scope: 'task' });
// @ts-expect-error No default tenant scope.
current.checkpoint({ key: options.key });
// @ts-expect-error Terminal state is read-only.
restored.terminal = false;
