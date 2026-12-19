import OpenAI from 'openai';
import {ResponseStreamCursor, resumeStoredResponse, recoverStoredResponse, retrieveStoredResponse, cancelBackgroundResponse} from './stream_client.mjs';
import {singleWriteClient} from './write_client.mjs';

declare const client: OpenAI;
const body = {input: 'Q', background: true} as const;
const opts = {key: 'original', capabilities: {}, beta: true, multiAgent: true, responseId: 'resp_a'};
void recoverStoredResponse(client, body, opts);
void retrieveStoredResponse(client, body, {...opts, retrievalInclude: ['web_search_call.results']});
void cancelBackgroundResponse(client, body, opts);
void singleWriteClient(client).post('/responses?beta=true', {body});
// @ts-expect-error a string must not select a beta endpoint
void recoverStoredResponse(client, body, {...opts, beta: 'true'});
// @ts-expect-error a number must not select a beta endpoint
void retrieveStoredResponse(client, body, {...opts, beta: 1});
// @ts-expect-error use a boolean selector
void cancelBackgroundResponse(client, body, {...opts, beta: null});

const cursor = new ResponseStreamCursor('resp_a', 0);
void resumeStoredResponse(client, {...body, stream: true}, {cursor, beta: true});
// @ts-expect-error use the cursor to select the response
void resumeStoredResponse(client, body, {responseId: 'resp_a', beta: true});
