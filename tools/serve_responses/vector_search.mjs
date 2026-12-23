/** Single-request native vector search. Losing a reply never authorizes another search. */
import {prepareVectorSearch} from './stream_client.mjs';
import {responseText, singleWriteClient} from './write_client.mjs';

export async function searchVectorStoreOnce(client, storeId, request, {signal} = {}) {
  if (typeof storeId !== 'string' || !/^vs_[A-Za-z0-9_-]{1,125}$/.test(storeId)) {
    throw new TypeError('Expected a vector store ID');
  }
  const body = structuredClone(request);
  const read = prepareVectorSearch(body);
  // Bypass the SDK page iterator. Reject pagination before exposing any hit.
  const wire = await singleWriteClient(client).post('/vector_stores/'+storeId+'/search', {body, signal}).asResponse();
  return read(await responseText(wire));
}
