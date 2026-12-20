import {prepareVectorSearch, type VectorSearchRequest} from '../../../tools/serve_responses/stream_client.mjs';
import {searchVectorStoreOnce} from '../../../tools/serve_responses/vector_search.mjs';
declare const client: {withOptions(...args: never[]): unknown};
const request: VectorSearchRequest = {query:['项目记录'],ranking_options:{score_threshold:0.5}};
const read = prepareVectorSearch(request);
const result = await searchVectorStoreOnce(client, 'vs_demo', request);
const more: false = result.has_more;
const content: string = result.data[0].content[0].text;
const cursor: null = read('{}').next_page;
// @ts-expect-error native searches never accept a page cursor
await searchVectorStoreOnce(client, 'vs_demo', {...request,after:'a'});
// @ts-expect-error rewrite is boolean
prepareVectorSearch({query:'query', rewrite_query:'true'});
