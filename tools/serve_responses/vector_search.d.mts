import type {VectorSearchPage, VectorSearchRequest} from './stream_client.mjs';

/** One initial search against a native store. Returns only a complete, checked page. */
export declare function searchVectorStoreOnce(
  client: {withOptions(...args: never[]): unknown},
  storeId: string,
  request: VectorSearchRequest,
  options?: {signal?: AbortSignal},
): Promise<VectorSearchPage>;
