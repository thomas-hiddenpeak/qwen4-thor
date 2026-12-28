# Native Responses acceptance and declarations

The [registered rev796 pair](../../docs/evidence/serve-tool-registration-20261224/registration/README.md)
ships 18 client files. The seven source and type files from `0d81da1c825a` match both packages.
Use the complete standalone archives for tool follow-up and project-title examples.
The rev794 restrictions below apply to deployments pinned to that release.

Set `Idempotency-Key` on the individual operation and reuse it only for
the matching lookup. Let the SDK set `X-Stainless-Retry-Count`. Remove both
from client and HTTP defaults, including `OPENAI_CUSTOM_HEADERS`. Use the
[matching readers and write helpers](../../docs/evidence/serve-sdk-operation-headers-20261221/README.md).
A missing acknowledgement still requires reconciliation before another write.

Keep the original request with each operation. The [current reader](../../docs/SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)
checks explicit `metadata`, `store` and `background` before returning a tool
or a structured answer. An explicit null selects the native default of
`{}`, `true` and `false` respectively. Pass the entire original request for
stored recovery. A partial request can only bind the options supplied.
Keep the last verified cursor on a conflict and reconcile the operation
before using any output.

For an older background job whose implicit reasoning effort was frozen as
`xhigh`, pass the original response ID and a trusted copy of the original
queued JSON as Python `legacy_queue` or Node `legacyQueue`. Keep it local,
separate from the creation body and cursor. Supply it again on each read,
resume, cancellation and result handoff. Never derive it from a later reply.
See [effective settings and limits](../../docs/SDK_METHOD_COMPATIBILITY.md#核对生成设置).

Pass the original `tools` to [check client declarations](../../docs/evidence/serve-response-tools-echo-20261220/README.md).
Native snapshots must confirm the submitted functions, custom tools and
their public contracts, including namespace descriptions and grammars.
The reader derives valid schema defaults locally. Reloading a request may
reorder object keys. Only a generated `required` list can reorder its full
set of names. An echo
cannot replace a declaration or expand a caller's permissions. Subsequent
`additional_tools` and search results still govern the active catalog.
Item-only projections can omit the catalog. The release lookup example
requires full replies before reading a record or confirming an answer.

A [direct call](../../docs/evidence/serve-tool-lifecycle-20261220/README.md)
starts with empty input. A program publishes complete children in one step.
Never append argument bytes to a child, including after a stream interruption.
A custom item can omit the status. In an incomplete stream, wait for
the closing item event even when the argument is truncated. After a
disconnect, a stored GET can provide the partial input for diagnostics.

For [tool argument events](../../docs/evidence/serve-tool-event-name-20261220/README.md),
an omitted name is allowed. Every supplied name must match the call,
including after a numeric cursor or a stored lookup. Keep the last verified
position on a conflict. A terminal resource alone cannot certify unseen events.

For [file and web search](../../docs/evidence/serve-search-declarations-20261220/README.md),
keep the original tool order, store IDs, filters, ranking and web settings.
The response reflects the initial declarations. Apply history in order when
checking the results. Each update replaces the first slot of its exact type.
Retain the other slots. Matching declarations alone cannot establish which
index the server used. Python recovery helpers also check the original JSON
and SSE before SDK type conversions. Object-only readers see decoded fields.
Select `file_search_call.results` to check attributes against the active
filters. One declaration must explain the entire page, including the score
threshold and count. Missing attributes fail even `ne` and `nin`. Recovery
helpers reject precision loss in visible file attributes and check raw
scores before the SDK can round them across a threshold. Python keeps exact
decimal filter values and thresholds from local history. Node stops if
an operand would round. To retain the [original values](../../docs/evidence/serve-search-history-exact-20261222/README.md),
set `exactFileSearch: true` on `readResponseInputPage`, `readConversationItemPage`
or `readConversationItem`. The page helper uses `JSON.rawJSON` only for
affected filter operands and thresholds. Pass those items directly to the
matching reader. Keep the raw page for later use. Native `structuredClone`
cannot copy raw JSON tokens, and parsing them again can lose precision.

For keyed recovery, retrieval, resume and cancellation, the
[HTTP response check](../../docs/evidence/serve-response-wire-20261220/README.md)
checks the HTTP status and representation. It rejects duplicate JSON members
and checks SSE headers before consuming events. On failure keep the last
verified cursor and reconcile the original operation before any new write.

The [recovery stream reader](../../docs/evidence/serve-response-stream-end-20261221/README.md) handles one
optional `data: [DONE]` after the Responses terminal event. It reads to
HTTP body completion before confirming the terminal. A second marker, late
data or an interrupted transport leaves the result unconfirmed. Node checks
for a cancelled Fetch body even if the SDK iterator returns normally. Finish the
body at the upstream service, and apply an application deadline if it can
keep sending heartbeats. Pre-decoded iterators cannot check raw trailers.

For [File and Upload Part recovery](../../docs/SERVE_ACCESS.md#文件和分片丢失响应后的查回),
require the endpoint's creation receipts, absent in rev794. Submit with
`create_file_once` or `add_upload_part_once`. If the reply is lost, look up
with `recover_file_write` or `recover_upload_part`. Python async adds
`_async`. Node uses `createFileOnce`, `addUploadPartOnce`, `recoverFileWrite`
and `recoverUploadPart`. Save the original bytes, metadata, owner and key
per operation. Node requires a basename without slashes because the SDK
strips directories. Preserve the lookup query across proxies. A missing receipt
leaves the result unknown. Use these helpers from a single source checkout.

For a [known File ID](../../docs/SERVE_ACCESS.md#按原始长度与摘要核对文件),
use `verify_file_content` or `verifyFileContent` with the original length
and SHA-256. This streams the bytes and returns a receipt. To receive a
verified buffer, use `read_verified_file` or `readVerifiedFile` with an
explicit payload limit. Python async adds `_async`. One GET per method.
Do not publish partial content. A failed GET does not justify another upload.

Start a [new Upload](../../docs/SDK_METHOD_COMPATIBILITY.md#按创建键核对上传)
with `create_upload_once`, `create_upload_once_async` or `createUploadOnce`.
Use a new key. A pending session can have prior parts when a key is reused.
On a lost creation or completion reply, call `recover_upload_write`,
`recover_upload_write_async` or `recoverUploadWrite` with the original create
body and key. Pass the known Upload ID, or explicit null for an unknown ID.
Check the final downloaded content against the intended order.

For a lost completion reply, [verify the completed upload](../../docs/SDK_METHOD_COMPATIBILITY.md#核验丢失完成响应的上传文件)
with `verify_completed_upload`, `verify_completed_upload_async` or `verifyCompletedUpload`.
Supply the original Upload ID and SHA-256 and any known File ID. Use explicit
null for the File ID only if never received. The helper checks the current
session and streams the file before returning both receipts. This requires
creation receipts, unavailable on rev794.

For the first [Upload completion or cancellation](../../docs/SDK_METHOD_COMPATIBILITY.md#首次完成或取消上传),
pass the original creation body and Upload ID to the corresponding
single-use helper. Preserve ordered part IDs and optional MD5 on completion.
[ChatKit session cancellation](../../docs/SDK_METHOD_COMPATIBILITY.md#首次取消-chatkit-会话)
returns only the verified ID, object type, expiry and status. Keep the raw
session out of logs. On rev794 a lost reply to any of these three operations
remains unconfirmed.

To [delete a stored Response](../../docs/SDK_METHOD_COMPATIBILITY.md#首次删除已存的-response)
once, use `delete_response_once`, `delete_response_once_async` or
`deleteResponseOnce`. Retain the exact path, including `?beta=true` if used,
and the original multi-agent flag. A lost reply leaves the deletion
unconfirmed. An explicit GET can only establish current visibility.

For the [initial vector search](../../docs/SDK_METHOD_COMPATIBILITY.md#首次搜索向量库),
use `search_vector_store_once`, `search_vector_store_once_async` or
`searchVectorStoreOnce` from the full checkout. Each checks the original
query constraints and terminal page before returning hits. Searching
again can extend retention even for empty results.

After a lost vector search reply, pass the saved path to `read_vector_activity`,
`read_vector_activity_async` or `readVectorActivity`. Store timestamps cannot
identify the search. Use the [updated helper](../../docs/SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)
for Node searches. Its page and ordinary SDK methods share a single attempt.

The [standalone reader](../../docs/evidence/serve-recovery-identity-20261220/README.md)
surfaces the first 401 during keyed lookup, retrieval, resume, cancellation
and stored write reconciliation. This includes workload identity in the
tested SDKs. Recheck after SDK updates and use a static API key on rollback.

For a Batch, Eval run, Thread run or vector store file batch, send the
[initial cancellation](../../docs/SDK_METHOD_COMPATIBILITY.md#首次取消后台任务)
with `cancel_job_once`, `cancel_job_once_async` or `cancelJobOnce`.
Save the original path including parent IDs and the `/cancel` suffix.
Only a `cancelled` state indicates cancellation. Keep tracking pending
work and reconcile other terminal results. If the reply is lost, use the
[single status read](../../docs/SDK_METHOD_COMPATIBILITY.md#取消后读取一次当前状态)
in `write_client.py` or `write_client.mjs`. Supply the original client and
the saved cancellation path. One GET reports the current state only.
The read requires a 200 JSON response with unique field names. This read
and the single-write helper surface the first 401, including when using
workload identity on the tested SDK versions.
Keep the outcome unknown on errors. Do not repeat the cancellation.

Use the [beta recovery guide](../../docs/SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读) for a marked lookup, an ID read or a single cancellation. For one streaming GET, pass the original streaming body and the verified cursor to `resume_stored_response`, `resume_stored_response_async` or `resumeStoredResponse`. Set the boolean `beta` option independently of the multi-agent header. The matching [single-write helpers](../../docs/evidence/serve-sdk-operation-headers-20261221/helpers.json) are separate from the reader archive.

To read [one saved item](../../docs/SDK_METHOD_COMPATIBILITY.md#按-id-查回会话单项),
use `read_conversation_item`, `read_conversation_item_async` or
`readConversationItem` with both original IDs. Each call issues one GET.
Check nested arguments and original tool receipts before acting. A successful
lookup cannot establish the outcome of a write with a missing receipt.

For [history pages](../../docs/SDK_METHOD_COMPATIBILITY.md#历史分页的字段选择),
use the [source helpers](../../docs/evidence/serve-response-input-progress-20261221/helpers.json).
Pass all committed IDs in reading order as `processed_ids` or `processedIds`.
Keep a separate list per response, tenant and set of read options. The
helper sends only the last ID as `after` and rejects earlier IDs in a new
page. If you supply a non-null `after` as well, it must match that ID.
Passing only `after` retains the original single-cursor check.
Commit a page only after processing all its items. Keep the same progress
on errors. [Cross-page examples](../../docs/SDK_METHOD_COMPATIBILITY.md#responses-输入项分页与重取)
Check [the page contract](../../docs/SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查) before saving progress.
A malformed entry rejects the entire page. On Responses input pages only,
check visible call and program parent IDs against the 256-byte UTF-8 limit.
Computer IDs use 1–128 ASCII letters, digits, hyphens or underscores.
Server searches require a null ID, client searches a nonempty ID. Preserve
omitted function result selectors. Conversation fragments can retain longer IDs.
See the [six SDK replays](../../docs/evidence/serve-projection-20261228/README.md).
Send the original multi-agent
option independently of beta. Custom calls and results have a status on
Responses input pages and omit it on conversation pages. Both helpers
compare the two MCP approval identifiers and check all eight selectors.
The same source checkout validates queries, search actions, selected
results, sources and interpreter output entries against the stored item
schemas. It checks nested actions, screenshots, safety checks, caller and
agent identities, tool declarations and errors on each route. An MCP error
can be a string on an input page. A conversation read requires a recognized
error object or null if the field is present. Application schemas stay opaque.
Keep the original authorization and tool results. A valid URL field does
not grant permission to follow it.
[Check nested parts](../../docs/SDK_METHOD_COMPATIBILITY.md#续答前核对历史分段) before continuing from a page
or a single item. Citation offsets count Unicode code points within each
output text. Use Node 22+ with JSON.parse reviver `context.source` for
numeric checks. Both readers reject unpaired surrogates in typed text and
log probabilities that overflow or underflow to zero. Request `message.output_text.logprobs` to inspect stored scores.
Missing or masked values cannot establish the validity of the original.
A keyed append lookup can recover matching historical messages with
out-of-range scores, token bytes or citation positions for audit. The
raw response must preserve their values across SDK conversion. Check
the original and the selected projection before continuing. A historical
receipt alone cannot authorize tool execution. For this lookup, skip
standalone package `28d395280d1a`, which can reject old citation positions.
Tool result strings stay opaque.
Select web results and web action sources separately. A hidden screenshot
omits the URL, while a hidden message image retains a null URL in place
of the original address. Function and custom tool
result arrays retain their media sources. A conflicting source or an
unexpectedly visible message image rejects the whole page. Keep the last
committed cursor and tool receipts. No media is fetched or decoded.

Use a client without a default `OpenAI-Beta` header for Responses, including
its underlying HTTP transport. Set multi-agent mode on each call. Default
headers could change the lookup target even when this flag is false. Node
also rejects one-shot default header iterators to avoid consuming them.

[Referenced conversation items](../../docs/evidence/serve-conversation-public-shapes-20261218/README.md) use the append shapes for all 29 item types.
The [public history views](../../docs/evidence/serve-history-function-contract-20261221/README.md)
can also contain function results persisted by Responses. Read those with
the matching GET schema. An append using an item ID still checks its
resolved content against the destination rules.
Both readers use the generated forms for messages submitted with a replay-only append. The two write_client modules also check top-level fields on individual conversation reads and history pages. After a schema change run `python3 -IB tools/serve_responses/receipt_shapes.py` from the repository root, review both readers and both write_client modules and use `--check` to confirm the generated tables. No generator or schema file is needed in the client installation.

[Conversation tool receipts](../../docs/evidence/serve-conversation-tool-receipts-20261218/README.md) check function and custom tool fields, caller shapes, and MCP approval IDs. Results may arrive before their direct calls or in a separate archive. An ambiguous or answered direct call cannot bind another result in the same append. Recovery grants no execution rights. Program ownership still requires the sealed server state.

For [appended message references](../../docs/evidence/serve-reference-message-lookup-20261220/README.md),
pass the original public rows as `stored_message_items` in Python or
`storedMessageItems` in Node. Keep the rows from a trusted earlier read by
the same tenant. Only supply entries referenced by ID in this append.
The reader projects the saved rows using the original query and checks
their positions locally. Missing snapshots leave only ID and public shape
checks. Use separate lists for messages and tools, totaling up to 20 unique
IDs. Verify the archive before relying on these options.

For an [append by item ID](../../docs/SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果),
pass `stored_tool_items` in Python or `storedToolItems` in Node to check the original
public conversation entries locally. Keep the entries from a trusted earlier read
under the same owner. Include up to 20 distinct entries from this append. These
can be function, custom, shell, local shell or patch calls and results, MCP
approval requests and decisions, or tool search calls, results and
`additional_tools`. Keep the public defaults and resolved call IDs.
Preserve the nullable search `call_id` and original JSON arguments. Keep
the top-level function's `parameters` and `strict` fields as returned and
leave namespace members unchanged. Do not attach private MCP headers.
Use plain JSON arrays with consecutive indexes and no extra properties.
Only supplied entries are compared. Include both the proposal and the decision
to verify both. With no original entry the reader cannot infer the content behind
a reference. An archived action or result grants no permission to run it.

[Stored Chat metadata recovery](../../docs/evidence/serve-sdk-chat-receipts-20261218/README.md) checks every choice and the usage record with the bundled Chat reader. Keep the examples and Responses directories together. A protocol error leaves the write outcome uncertain. Retain the original key and inspect the resource before writing again.

[Stored write recovery](../../docs/evidence/serve-sdk-reference-receipts-20261218/README.md) checks required fields and media projections when an append references prior items. On a protocol error keep the original key and inspect the conversation before attempting another write.

For [Files and stored Chat pagination](../../docs/evidence/serve-sdk-page-targets-20261218/README.md), configure the final base URL and pass filters to the helper. Do not set default queries or override the HTTP method, headers, body or signal through Node fetchOptions. Python page readers need stream_client.py from the same checkout.

[Keyed recovery, Responses retrieval and cancellation](../../docs/evidence/serve-sdk-replay-redirects-20261218/README.md) stop on HTTP redirects. Use the final gateway address. Keep method, body, headers and signal out of Node fetchOptions. If a cancellation result is unknown, read the original ID before taking further action. The Evals helpers ship separately from the Chat and Responses archive.

For [Responses lookup, retrieval and cancellation](../../docs/evidence/serve-response-control-targets-20261218/README.md), omit SDK query defaults and Python HTTP client parameters. Keep the gateway path prefix. Put explicit GET selectors in `retrieval_include` or `retrievalInclude`.

Use the exact response ID when cancelling or deleting through a single-write client. Both ordinary and beta routes require `resp_` followed by 1 to 123 ASCII letters, digits, underscores or hyphens. The helper checks ordinary Python methods before URL interpolation. Discard the view on any error, including SDK validation before the helper runs. The [SDK error index](../../docs/evidence/serve-response-sdk-error-index-20261221/README.md) separates local failures, CPU probes and recorded replies.

For [stored write recovery](../../docs/evidence/serve-client-control-receipts-20261218/README.md), configure a clean SDK base URL without a query or fragment. Path prefixes are supported. Omit SDK query defaults even for unconditional writes. Pass the original target with its exact query to the recovery helper.

For a [guarded Chat metadata receipt](../../docs/evidence/serve-chat-metadata-readback-20261217/README.md), pass the exact original target including the `q4t_history_id` query and its original escaping. Keep the original key and metadata. After a conflict or a lost reply, never drop the condition or submit a new write.

For [conversation append receipts](../../docs/evidence/serve-recovered-item-identity-20261217/README.md), keep the exact original query and JSON body. The readers check the public item view, including tool ownership, approval decisions, attachments and redaction. Treat a mismatched receipt as unresolved. Never dispatch a tool or repeat a write on that basis.

Keep the original media fields for an appended message. The
[stored write reader](../../docs/evidence/serve-explicit-media-receipts-20261220/README.md)
checks the submitted source even if the reply hides the image URL.
An item ID alone cannot supply the hidden source. Retain the operation
and reconcile any conflicting receipt before taking further action.

For [older conversation messages](../../docs/evidence/serve-message-append-history-20261220/README.md),
keep each role, phase, type and content part as submitted. Preserve omitted
fields and explicit nulls. A lookup can recover a past non-assistant message
with a phase even when the same message would fail a new append. Keep a
conflicting write unresolved and never resubmit an edited message as recovery.
Exact lookups also retain earlier citation offsets and token scores. Validate
them separately before reusing a message. An item reference carries only an
ID and optionally a null type or `item_reference`.

For a lost conversation write or stored Chat metadata acknowledgement, use [recover_stored_write, recover_stored_write_async or recoverStoredWrite](../../docs/evidence/serve-stored-write-client-20261217/README.md). Supply the original /v1 path including its query, the JSON body, operation key and native capabilities. Each lookup sends a single marked POST and returns JSON. A missing receipt never falls back to a write.

For [cancelled stream recovery](../../docs/evidence/serve-cancelled-stream-binding-20261217/README.md), supply the original background stream request and a single-ID retrieval callback. A clean EOF can trigger one lookup. Treat a cancelled result as diagnostic, even when a tool argument looks complete.

For [JSON recovery](../../docs/SDK_METHOD_COMPATIBILITY.md#按创建键或-id-查回),
pass the original tool history, dispatch records and MCP approvals when available.
A running snapshot can already contain a published program child or MCP call.
The reader checks them against local records and accepts matching partial arguments.
Keep the exact argument string once MCP reaches `calling`. A tool search can
still have empty arguments at startup. Visible call IDs must already be unique.
When a JSON lookup raises `ResponsePending`, retain its ID and pass the
verified notice as `pending` on the next lookup, explicit cancellation,
resume or replay. Supply the same ID, tenant, selectors, original body and
tool history. The caller controls timing. A bare ID cannot establish the
previous model, timestamp or output limit.

Use [the polling examples](../../docs/SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)
to persist `q4t_rp1` checkpoints. Save them privately with the operation
and an ordered execution journal. These observations have no SSE sequence.
Only a verified JSON notice can issue one. An ID-only wrapper or manually
constructed exception cannot. Keep earlier readers with their own operations.
A rejected keyed JSON reply cannot establish a new response ID.
For [stream recovery](../../docs/SDK_METHOD_COMPATIBILITY.md#流式断点的任务归属), keep the original
request and dispatch records. A previous or dispatch ID cannot become the current ID.
Keep the same parent response or conversation through terminal events and replay.
An explicit ID can guide a fallback read. An empty cursor checks the origin before
recording the ID. Keep the last verified position if a later event conflicts.

To [cancel a known background ID once](../../docs/evidence/serve-cancel-recovery-matrix-20261217/README.md), use `cancel_background_response`, `cancel_background_response_async` or `cancelBackgroundResponse` with the original request. Confirm the tenant and target ID before calling. Pass the original local tool history and MCP approvals when available.
[Local checks](../../docs/evidence/serve-cancel-preflight-20261222/README.md) run before sending, including the format root and moderation mode.
The task may finish first. Check the actual receipt and use an explicit GET with the same ID and selectors after a lost or inconsistent reply. Never repeat the cancellation.

See the [read-only recovery examples](../../docs/evidence/serve-responses-receipt-client-20261217/README.md) for Python and Node. For a [known response ID](../../docs/evidence/serve-stored-response-read-20261217/README.md), use `retrieve_stored_response`, `retrieve_stored_response_async` or `retrieveStoredResponse` for one checked GET. Lookup by creation key requires an endpoint advertising Responses creation receipts. See [request matching](../../docs/evidence/serve-recovery-request-binding-20261217/README.md) before resuming a job without a known ID.

These development tools do not add runtime dependencies. The native engine
handles Responses and Conversations directly. The pinned OpenAI Node SDK 7.47.0
and TypeScript 5.9.3 inspect and validate the public wire contract.

Regenerate the application type graph in a private workspace, then publish its
reviewed schema and OpenAPI (the source SDK and compiler remain read-only):

```sh
node tools/serve_responses/generate_item_types.mjs \
  .q4t-work/serve-protocol-20261103/sdk \
  .q4t-work/serve-responses-20261108/schema-tool \
  .q4t-work/serve-responses-20261108/application-types.json --api
python3 -B tools/serve_responses/build_contract.py \
  --types docs/evidence/serve-input-tokens-cpu-20261110/application-types.json
python3 -B tools/serve_protocol/build_contract.py
```

The published graph above includes compact and input-token types. The initial
2026-11-08 graph lacks them and cannot regenerate the current schema. New SDK
extractions require review before replacing this source-bound graph.


## Response token usage

The Python and Node resource and terminal readers check usage before they
return an answer or a tool call. Completed and incomplete native responses
must carry usage. Failed or cancelled requests and progress events may
have null usage. If a count is present it belongs to the business response;
moderation has separate accounting.

The sum of input and output tokens must equal the total. Cached input and
new cache writes share the input budget. Reasoning tokens must fit in the
output count. Each count must be a nonnegative integer that JavaScript can
represent exactly within its safe range.

An ID or item projection with no timestamps, cache settings or usage fields
cannot establish consumption. Preserve the full response when checking
usage. Older responses that omit both cache controls can omit the write
counter. Its absence conveys no write measurement. Invalid counts raise
the existing stream protocol error, including during a same-ID lookup.
The reader leaves an invalid terminal event available for replay.

## Visible answers and resumable streams

Pass the original streaming request, including `stream: true`, to the terminal
reader. Python accepts `request=body` and Node accepts `{ request: body }`.
Keep the same options for a resumed stream. Python also accepts the SDK's
`extra_body` wrapper. Without the stream flag the existing cursor behavior
is preserved and the reader skips the stream-to-terminal text comparison.

For a completed native response the reader compares assistant message IDs,
output and content positions, text and refusal fragments, part completions
and item snapshots with the returned message. This checks the displayed
content, including JSON text. The same comparisons cover visible items
and probability fragments received before a native budget cutoff. Each
opening, closing and terminal item must report a consistent status. A
truncated child may precede a completed parent answer. Older notifications
without native timestamps may stop inside a part. The reader checks the
received interval in that case. Failure and cancellation can retain an open
diagnostic prefix. Never dispatch a tool from an unsuccessful response.

The same comparison covers reasoning text, its separately indexed summaries,
and output annotations. An annotation must match its message, content part,
position and terminal reference, including the file or container ID or the
URL and title. Text offsets count Unicode code points. A valid reference
does not establish that a source is trustworthy or accessible to the user.

For full native JSON resources, pass the creation body to validate reasoning
items and annotation ranges even without a preceding stream. Request
`reasoning.encrypted_content` on creation to receive the opaque value. For
a stored read, also select it on the GET. Pass the query selectors as
`retrieval_include` in Python or `retrievalInclude` in Node, including an
empty list when the GET omits the field. Use the same selection for an SSE
replay and its fallback lookup. The reader compares opaque values as strings.
Only the server verifies their cryptographic authenticity during continuation.

For `file_search_call.results`, the stored GET selection can reveal results
hidden during creation. Pass the original body and the actual GET selection,
including `[]` for a redacted read. Use that selection for both stream replay
and fallback. The reader compares the queries and ordered hits with the final
response. It checks the Unicode end offset of each native `[file:...]` citation.
The reader checks native file IDs and requires a consistent filename for
each ID across chunks, calls and citations in the same response. Visible
results also let it verify that the cited file appeared in an earlier hit.
That association cannot be verified when the results are hidden.

Pass the whole create body to check [effective settings](../../docs/evidence/serve-effective-settings-20261222/README.md).
On a native resource with a creation time and a model or output budget,
the reader checks known sampling, truncation, reasoning and text defaults.
The local scheduler currently reports `default` even for another requested tier.
A registered prompt can supply omitted settings. Providing a top-level field
replaces the prompt's entire field. Keep omitted fields and explicit nulls distinct.
Partial projections cannot establish all settings. Withhold the answer and
tools if the checks fail and keep the last verified cursor.

Pass the original `text` options on every direct read, stream and same-ID lookup.
The standalone readers check the submitted `format` and any explicit `verbosity`
on native progress and terminal resources, including refusals and tool-only turns.
They check the entire format as exposed by the SDK, including the schema name,
description, strictness and nested definitions. Object key order may vary.
An ID-only projection can omit the envelope. Reuse the cursor object on
disconnect to retain the format digest. Always persist the original options
alongside a numeric position, which has no record of the earlier format.

With `json_object` or `json_schema`, a completed
answer must be one JSON object. The reader checks decoded duplicate keys
at every depth, Unicode and the native JSON limits. For `json_schema` it
also snapshots the original schema and checks nested field values with
the same [structural and decimal checks](#function-arguments) used for
function calls. It returns the original SDK resource without rewriting
numbers. A refusal, cache prewarm or outstanding client
action can complete without an answer. This includes client tool discovery,
local commands, patches, function or custom calls and MCP approval requests.
A completed hosted search, program result or MCP execution alone cannot
replace the requested answer. A rejected terminal leaves the cursor
eligible for replay. The native service validates the full supported schema,
including patterns and formats. Applications still check business rules,
citations and tool permissions. Without the
original format, the reader cannot enforce these request constraints.

When a response includes subagents, SDK `output_text` can combine multiple
speakers. Use `response_structured_text(resource, request=body)` in Python
or `responseStructuredText(resource, { request: body })` in Node to get the
parent's validated JSON string with its original number spellings. Pass
the original `json_schema` or `json_object` request and the same lookup
selectors as for a resource read. A supplied aggregate must still match
all output text in order. A child's answer or refusal cannot satisfy
the parent's contract. A parent refusal, pending client action, prewarm
or unsuccessful terminal yields `None` or `null` when there is no final
answer. Invalid responses raise the usual protocol error.

An assistant message marked `phase: "commentary"` is a progress update.
Keep it in the original response, even when it contains valid JSON.
The extractor takes the single parent answer that follows the updates.
It accepts `final_answer`, a missing phase or a null phase. Updates cannot
replace a final answer or excuse a required tool. Multiple parent answers
and parent updates after an answer fail the structured check.

For a [structured project query](../../docs/evidence/serve-sdk-parsed-20261222/README.md),
use an explicit strict format with `responses.create`. Some SDK versions
select an earlier progress message for `output_parsed` or fail to parse
plain progress text. Keep the original JSON and check its final value
against the trusted record. Verify the completed program result and its
call ID against the original dispatch. Even a valid terminal cursor can
point to a failed response. On a read error keep the cursor and response
ID for recovery. Avoid issuing a second create request.

Check the terminal response before dispatching even a plain-text tool.
The readers reject a parent refusal or explicit `final_answer` alongside
a synchronous action. Unphased plain text may introduce a tool. A parent
refusal cannot be a progress update or share a message with text while
actions are pending. An independent answer or refusal may follow a group
of explicitly asynchronous calls. A child refusal belongs to that child.
On a conflict, keep the last confirmed cursor and inspect the original
operation before doing any work.
Pass the original request with `stream: true` to check actual message
contents. A lifecycle snapshot must not contain a refusal. A projected
stream without that flag can bind a visible refusal to a message, speaker
and part before tool handoff. It cannot verify the full text. Never
authorize a tool solely from such a projection.

An explicit phase seen on a message binds its index, ID and speaker until
the terminal event or same-ID lookup, including a failed turn. A numeric
cursor only covers events received on this read. Visible `created_at`
and `completed_at` must be finite numbers when present. Only the latter
may be null. These checks apply to fields retained by the SDK.

The Python reader checks the original `output_text` in SDK `model_extra`.
For Node JSON recovery use `retrieveStoredResponse`, or return the SDK
request directly from the same-ID callback. The reader checks any supplied
non-null `output_text` against visible message text and checks file search
scores from the same body before the SDK rebuilds the text. A conflict
leaves the cursor at the last verified event.

```js
const retrievalInclude = ['file_search_call.results'];
const retrieveStored = id => client.responses.retrieve(id, { include: retrievalInclude }, {
  maxRetries: 0, fetchOptions: { redirect: 'error' },
});
const resource = await readResponseTerminal(stream, {
  request: body, cursor, retrievalInclude, retrieveStored,
});
```

This example uses a static API key at the final endpoint. A custom callback
controls its own transport. Use the same route, tenant and selectors as the
original stored read. Check for independent retries in custom authentication
or proxy code.
An `async` callback or `await` can resolve the request before the reader
sees its `asResponse()` method. Parsing the body with `.json()` can round
scores. For already decoded objects, `readResponseResource` can check only
the visible fields. Preserve the original body if a separate check is needed.

Keep the original JSON. Streaming GETs, including full replay, forward an
explicit `stream_options.include_obfuscation` boolean as `include_obfuscation`.
Omitting the flag keeps the server default. A JSON GET carries no stream
options. A marked lookup uses the original body. Responses does not accept
Chat's `include_usage`. Check the [creation controls](../../docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-原请求和续流参数)
before resuming older jobs. Keep cancellation values out of logs.

For streaming recovery, use `resumeStoredResponse` in Node or
`resume_stored_response` and its async counterpart in Python. The readers
[check citation and event positions](../../docs/evidence/serve-raw-positions-20261222/README.md)
on the original wire. An offset such as `59.0` denotes the same position
as `59`. An offset of `59.00000000000000001` fails even if the SDK would
round it to `59`. Already decoded streams cannot establish this distinction.

Keep the cursor before the first unverified message or reasoning item until the terminal
passes. A clean partial stream may use the same-ID stored lookup. A saved
position inside a message checks only the received interval. To verify all
the fragments start at the beginning. Treat displayed deltas as provisional
and use the verified terminal before acting on the answer.

### Errors after HTTP 200

Use the [error and recovery table](../../docs/evidence/serve-response-stream-errors-20261221/README.md)
for ordinary and beta responses. Stored lookups and GET streams validate error
fields before SDK conversion. An error may repeat the last sequence or use
the next one. Always resume from the confirmed cursor. Preserve the original
key and verified ID on an unknown outcome. A failed or incomplete resource
cannot authorize a tool call. Node 7.47.0 can throw its own APIError before
the reader receives the event. Keep the original exception.

### Cross-process checkpoints

When the server reports `max_output_tokens`, the reader remembers that
limit even if the request omitted it or supplied `null`. A partial progress
event may omit the field. A later value must match and a full terminal must
retain it. On mismatch, keep the previous verified position and hold tool
dispatch. Do not add a resolved limit to the original request during recovery.
A numeric position or an older checkpoint cannot recover an unseen limit.
A verified same-ID fallback GET can supply the first observed limit for a
cursor. It leaves the stream position and phase unchanged. A rejected GET
cannot supply a limit. A full terminal must include an explicit request limit
even when it is the first frame.

Checkpoints with an observed limit use `q4t_rc6`. They retain the existing
identity and prompt fields, image policy and turn receipt within 512 characters.
Without a limit, a turn receipt uses `q4t_rc5`. Without either, the earlier
formats below apply. Keep existing work on the issuing reader. See
[SDK checks and rollback](../../docs/evidence/serve-output-limit-20261228/README.md).

[Response identity checks](../../docs/evidence/serve-response-checkpoint-identity-20261221/README.md)
apply during a single read even without a numbered cursor. A conflicting
progress event stops the read before any lookup. If only the image policy needs the extended format, the reader
writes `q4t_rc4` and checks the mode again on resume. It keeps the same
identity digests and prompt settings as `q4t_rc3`. The original request
and template determine the expected mode. Automatic compression starts
at two direct user images after prompt expansion. Images from resolved
history or tool results do not count. With fewer images, omitting `image`
leaves it absent from the response. Posting `image: {}` yields `disabled`.
See the [image policy matrix](../../docs/SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文).

Without an observed mode, any recorded
creation time, model, parent response or conversation causes the reader to write
`q4t_rc3`. This format retains digests of observed fields and any confirmed
prompt settings. An omitted progress field can be supplied later. A null
parent or conversation cannot become a different reference. If an identity
changes, keep the last verified position and hold dispatch. Use the original
reader for existing jobs. A rollback reader cannot open newer formats.

Keep the original request, reader version and local tool history with each
job. [The updated readers](../../docs/evidence/serve-response-resume-input-20261220/README.md)
bind the submitted JSON and local evidence to the verified position. This
includes tool result strings, media references and options that the server
may omit from a snapshot, such as the seed. Pass the effective JSON body
to the SDK resume helpers. Retain explicit nulls. Do not reformat a tool
result string between reads.

Use the signing version for outstanding jobs across upgrades and rollbacks.
Older readers can use different request digests even for `q4t_rc1`. The old version
cannot verify the additional fields. The SDK resume helpers check a verified
cursor before issuing the GET. A caller opening an SDK stream directly has
already sent the request by the time the reader checks its input.

For delegated work, both readers bind `multi_agent` to the original
request and compare the native action, target, event owner and visible
answer. A queued task invalidates its previous answer. A result carried
over from an earlier turn may have no visible message to compare.

For requests with explicit non-null `multi_agent`, finish outstanding
streams with the reader version that signed the checkpoint. This applies
in both upgrade and rollback directions across the change that added this
setting to the signature. Keep the checkpoint intact. If the response was
stored, a separate GET of the same ID can be checked with the original
request and the actual retrieval selection. Never retry the creation to
recover a stream or drop settings to make a signature match.

Use a fresh `ResponseStreamCursor()` from the start of a numbered stream.
After a disconnect, save its checkpoint privately once it has a verified
position. Load the response ID and tenant/workflow scope independently.
Keep an application secret of at least 32 random bytes across workers.
Do not use an API key or send the checkpoint to the service.

```python
# Writer after interruption. Persist the token atomically with the job.
token = cursor.checkpoint(key=secret_bytes, scope=job_scope)

# Reader in a new process. options includes the original request, tool
# history and local approval proposals used by the first reader.
saved = ResponseStreamCursor.from_checkpoint(
    token, key=secret_bytes, scope=job_scope, response_id=job_response_id)
if not saved.terminal:
    with client.responses.retrieve(job_response_id, stream=True,
                                   starting_after=saved.sequence_number) as events:
        result = read_response_terminal(events, cursor=saved, **options)
```

```js
// Writer. Use the same raw key bytes and scope for either language.
const token = cursor.checkpoint({ key, scope });

// Reader after loading the job, its trusted ID and the original options.
const saved = ResponseStreamCursor.fromCheckpoint(token, { key, scope, responseId });
if (!saved.terminal) {
  const events = await client.responses.retrieve(responseId, {
    stream: true, starting_after: saved.sequence_number,
  });
  const result = await readResponseTerminal(events, { ...options, cursor: saved });
}
```

Save the newest verified position, terminal result and per-call dispatch
ledger atomically. The token authenticates the public point and its reader
settings. It does not encrypt them or prevent replay of an older valid
record. After a verified SSE terminal, use an explicit same-ID resource
lookup for inspection. A fallback GET alone supplies no terminal sequence.

Reject invalid records and check the original request on any mismatch.
An explicit numeric cursor retains only its position and supplied output
marker. It cannot be promoted to a signed checkpoint. Replay the stored
stream from its start to establish the missing bindings. Cross-language
handoff needs matching JSON digests. If numeric formatting or key ordering
differs, verify with the original client. See the
[cross-process tests](../../docs/evidence/serve-response-checkpoint-20261216/README.md).

### Buffered Python lookup

For a stored response, pass the original stream request to the reader.
After a clean EOF without a terminal, it can check the JSON bytes of the
same-ID GET before parsing the resource. Use the buffered SDK method and
let the reader call `parse()`. Keep the original tenant, route and selectors.

```python
selectors = ["message.output_text.logprobs"]
query = {"include": selectors}
if beta:
    query["extra_query"] = {"beta": "true"}

def lookup(response_id):
    return client.responses.with_raw_response.retrieve(response_id, **query)

result = read_response_terminal(
    events, request=body, cursor=cursor, retrieval_include=selectors,
    retrieve_stored=lookup,
)
```

Use the same callback with an async client and
`await read_response_terminal_async(...)`. It returns an awaitable.
Set `max_retries=0` on the SDK client and disable HTTP redirects for this
read. Use a static credential at the final endpoint and check any independent
retry logic. A callback invocation can otherwise cause multiple HTTP requests.
This checks only the buffered GET. A decoded object cannot reveal duplicate
keys or numbers lost during conversion. For full stream validation use the
stored replay helpers. See the [SDK checks](../../docs/evidence/serve-python-raw-lookup-20261222/README.md).

### Token probabilities

For [registered prompts](../../docs/SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率), pass the retained
`prompt.version` JSON separately as Python `prompt_version` or Node `promptVersion`
to each reader and result helper. Use the version selected when the job
started. The original request overrides each supplied field, including nulls.
Keep this version with the original request and signing reader across a
restart. The cursor binds the selected version and effective score settings.
These local options never grant tool permissions or enter a recovery POST.
Without the retained version, the reader only knows the request's own options.

The first background stream uses the expanded selectors. Same-key recovery
uses the original body's explicit selectors. A positive count alone does
not expose rows on either GET. A cancellation returns the stored resource
directly. Dedicated helpers account for these differences. When passing a
recovered resource to another reader, supply the actual selectors again
as `retrieval_include` or `retrievalInclude`, including an empty list for
a hidden GET. To recheck the same cancellation reply locally, use Python
`CANCELLATION_INCLUDE` or Node `cancellationInclude` from this module.
Keep the original request and any local evidence. The cancellation helper
sends no selectors. A cancellation can expose previously hidden search
text, web sources or interpreter logs. Protect this data. Fetch web images
separately with an explicit GET and check that GET's own selectors.
See [cancellation results](../../docs/SDK_METHOD_COMPATIBILITY.md#核对取消返回的工具结果).
See the [projection table](../../docs/SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率).

Pass the original creation body to bind the requested top count and the
`message.output_text.logprobs` selector. A positive `top_logprobs` also
enables scores on creation. The server hides the scores on a stored GET
unless its query selects them. Tell the reader which projection you
retrieved. This Python example reads a stored result with scores.

```python
selectors = ["message.output_text.logprobs"]
checked = retrieve_stored_response(
    client, body, response_id=response_id, retrieval_include=selectors
)
```

Use `retrieveStoredResponse` with `retrievalInclude: selectors` in Node.
These helpers [check the original numbers](../../docs/evidence/serve-raw-probabilities-20261222/README.md)
before SDK conversion. This covers both sampled tokens and alternatives.
A score must be finite and nonpositive. A nonzero score must survive
conversion to a double. Each byte must be an integer from 0 to 255.
A previously decoded object cannot recover rounded bytes or scores.

For [foreground recovery](../../docs/evidence/serve-foreground-recovery-20261222/README.md)
pass the original creation body and the same-ID lookup callback. With
`stream: true` and an input, instructions, a previous response, a conversation, a registered prompt or `background: true`,
the reader binds operation and tool defaults before the first event.
Keep the same selectors throughout. For raw number checks use the dedicated
Python lookup helper or a [buffered Python lookup](#buffered-python-lookup).
In Node return the original SDK request.
Pass an empty list for
a GET without the selector. Omitting the option expects the original
creation projection. Use the same projection on a partial stream and its
same-ID lookup. For a stored SSE replay set `stream` to true on a copy
of the original body, even if the original creation returned JSON.

The readers compare the ordered scores and alternatives for the visible
portion of a message. Only full content snapshots carry original token
bytes. Individual tokens can split UTF-8 characters or cross parser
boundaries. The readers preserve those bytes and check them across
snapshots. They do not re-tokenize displayed text or recompute model
probabilities. The score comparison has its own 32 MiB working limit.
If a receipt is rejected, request a fresh replay from the saved cursor
with matching selectors.

## Checking computer actions

[The standalone readers](../../docs/evidence/serve-computer-actions-20261221/README.md) check an ordered
`actions` array for `computer` and one `action` within the declared display
for `computer_use_preview`. Preserve the original request and any
`pending_safety_checks`. Compare only events actually observed on a suffix.
Keep the initial tool positions and parameters separate from later
`additional_tools` updates. Use a fresh item ID. A keyed read can fail
before a response ID is confirmed. The action stays in the checked resource. The function selector cannot
authorize an action or acknowledge a safety check. On mismatch stop at the
last confirmed cursor and reconcile by ID. Server generation and screenshot
continuation are still tracked in [#1166](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1166).

## Function and custom tool results

Before dispatch, call `response_client_calls(resource, request=body)` in Python or
`responseClientCalls(resource, { request: body })` in Node. Function calls carry
`arguments`, custom calls carry `input`. A second payload field, even when null,
makes the item ambiguous. The reader also checks the 256-byte UTF-8 limit for
the call ID, tool name and namespace. Names cannot contain ASCII controls, DEL
or angle brackets. Omit the optional `async` field or pass a boolean. Python
SDK models may expose the field as `async_`. Conflicting spellings make a call
unsafe to dispatch. Pass the original SDK object or the field-preserving JSON.
Check the application ledger before executing any retrieved call.

[Check action receipts](../../docs/evidence/serve-client-action-receipts-20261221/README.md) against the original request and trusted history.
Keep failed patch results and distinguish missing output, null and empty text.
Keep the parent of a program-issued patch. A result cannot take the ID of
an unrelated item. Retain the original local shell IDs and target when present.
For computer screenshots, pass the actual GET selectors as `retrieval_include`
or `retrievalInclude`, including an empty list when the URL is hidden.
A file-only submission cannot gain a URL. A retrieved prefix can omit one.
Keep the last verified cursor on a conflict. The readers do not execute actions.
Missing history cannot establish whether a prior action ran.

The output item `id` and its argument event `item_id` have the same 256-byte
UTF-8 limit. Item IDs must be unique across a completed response, including
messages and tool calls. A call ID identifies the operation independently.
A missing or null `caller` denotes a direct call. An explicit direct caller
has only `type`. A program caller also needs its parent `caller_id`.
A completed call may omit `status`. An explicit null status cannot be
resubmitted as native input. Preserve which fields the SDK actually received.

Pass the original create body, including `model`, `previous_response_id`
or `conversation` when used, `input`, `tools`, `tool_choice`,
`max_tool_calls` and `parallel_tool_calls`, to the source readers. Keep a reusable copy of
the submitted arrays across retries.
Use Python `read_response_terminal(events, request=body, cursor=cursor)`
or Node `await readResponseTerminal(events, { request: body, cursor })`.
For a JSON result or a lookup use `read_response_resource(item, request=body)`
or `readResponseResource(item, { request: body })`.

The reader matches the requested model or alias and the conversation or
previous response ID. Supplying `input` without either reference requests a
fresh context. An ID-only progress notification can omit those fields.
Pass the known response ID as well when retrieving an existing resource.
A mismatched terminal leaves the cursor before that terminal. Resume with
the original request and the same response ID.

For [tool delivery](../../docs/evidence/serve-instructions-tools-20261222/README.md), retain the original request.
If only instructions provide input, leave `input` absent. With no prompt,
previous response, conversation, agent or session, only the submitted
catalog can authorize calls. A new input also binds the operation defaults
and the native tool limits. With a reference, pass the model, the original
source and the matching history. Partial options cannot verify every default.
A local budget for an item-only projection can still be stricter.
Preserve the last verified position and withhold dispatch on conflict.

For [stored recovery](../../docs/evidence/serve-response-tool-defaults-20261221/README.md),
pass the entire original creation body. With no registered prompt, omitted
`tool_choice` means `auto`. Do not send a null choice. Omitted or null
`parallel_tool_calls` and `max_tool_calls` echo as true and null respectively.
A registered prompt can supply omitted settings. Conflicting snapshots
stop recovery before a polling ID, tool or answer is returned. Generic
readers with only a subset of options cannot infer omitted settings.
With a recovery callback, supply the complete original stream request.
For a foreground operation, omit `background` or pass false or null.
A queue event or a saved queued cursor conflicts with that operation,
even if a projected notification contains only an ID.
The live cursor compares observed prompt settings across a cut. The
[checkpoint update](../../docs/evidence/serve-prompt-checkpoint-20261221/README.md)
uses `q4t_rc2` without identity fields, an image mode, a turn receipt or an output limit if it has seen the selector, parallelism, call limit
or inherited format type. An omitted limit differs from a null limit.
Native snapshots must retain a previously observed format. Explicit null
or unknown formats stop recovery. In Node, undefined options are absent.
The token stores the selector digest, never tool names. Without these
echoes, identity fields, an image mode, a turn receipt or an output limit the reader writes `q4t_rc1`. Keep the signing reader for
each job. Older readers cannot load `q4t_rc2`. With numeric positions or
`q4t_rc1`, compare these fields with the trusted first snapshot yourself.
Keep that snapshot for response identity and verify permissions separately.
The [prompt-aware readers](../../docs/evidence/serve-prompt-tool-dispatch-20261221/README.md)
also apply the resolved selector, parallelism and budget to the output.
A selector of `none` rules out a new direct call. A running program can
still resume its own child. Do not grant permissions from returned tool
definitions. For a fresh request without tools, a full stored snapshot
must return `tools: []`. Never submit `tools: null`.
An inherited required choice cannot be fulfilled by an ordinary text
answer alone. With zero output tokens, an empty result or just the MCP
directory can be a template prewarm if the caller omitted cache options.
An MCP target restricted to program callers requires budget for both the
program and its new MCP call even under automatic tool selection.

For a complete native stream, event numbers must be consecutive from zero
even when the caller omits the cursor. Keep the same cursor on disconnect
to retain the last verified progress state. On a numbered suffix, supply
the cursor saved before the first replayed event. A numeric position
cannot validate transitions in the unseen prefix. A protocol error stops
the read before any automatic lookup or tool dispatch. Only clean exhaustion
permits a same-ID lookup. Never resubmit a tool request to repair a stream.
Fully unnumbered projected notifications retain their limited checks.
Both rev794 packages include the Chat and Responses readers from
`4a8a30dfd0f3`. For later updates, [verify the standalone readers](../../docs/SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)
against the reviewed Git commit. Keep the original source for existing task journals.

The standalone [Python and Node readers](../../docs/evidence/serve-reasoning-receipt-20261217/README.md) also
check explicit reasoning, truncation, sampling, output limits and instructions
against full snapshots and stored results before returning tools or advancing
the cursor. Pass the trusted original request on every resume, including
after restoring a checkpoint. The current checkpoint binds their
digest without storing the original values.
A mismatch raises `ResponseStreamProtocolError`. Keep the last verified
cursor and do not retry the original write or dispatch a tool on that basis.

Before returning a completed response, these readers reconcile function and
custom calls with the received fragments, argument completion and item events.
A program child can supply its input in the added item. Older argument events
can omit the name. On interruption, read the stored stream from the saved
cursor with the same request options. It keeps pending tool data replayable.

When all tool definitions are present, the readers check the returned function
or custom tool against its family, namespace, name, async flag and allowed
caller. They check program children against a preceding active program.
Explicit direct selectors and `allowed_tools` resolve global names first,
then qualified names, then a unique bare name. An explicit empty list and
`tool_choice: "none"` both prevent direct calls in a static request.

The readers count direct function, custom, `apply_patch` and `local_shell`
calls together across the whole terminal response, including calls before
a saved cursor. Setting `parallel_tool_calls: false` permits at most one.
Selecting a single one of these tools by type and name where applicable
requires a single call. A required subset containing only such tools
requires at least one call, even when it contains just one name. The same
minimum applies to `"required"` with a complete direct-only catalog.
Program children do not count toward this limit. A hosted action
may fulfill a general requirement when the catalog includes hosted tools.
Refusals, cache prewarming and unsuccessful responses can omit the call.

A completed resource carrying an error or incomplete details is rejected.
An SSE terminal containing calls must identify itself as a response. On
validation failure, the saved cursor stays before the unverified output.

### Function arguments

The source readers check the original argument string before returning a
completed function call, an MCP approval request or a pending Assistant
action. They require one JSON object with unique decoded keys, valid Unicode
and bounded nesting, node count, number spelling and string data. They
return the SDK object unchanged. Custom tools keep their text inputs.
Unfinished responses remain available for diagnosis.

The [standalone readers](../../docs/evidence/serve-reader-implicit-arguments-20261217/README.md) apply native defaults to recognized function schemas when strictness is omitted. Omitted parameters default to an empty object. Open or unrecognized schemas retain the submitted checks.

Pass the original Responses request to bind the call to its visible
`parameters`. The readers snapshot the declaration before consuming any
events. They follow namespaces, submitted replacements and server discovery
in order. A search result that contradicts a submitted deferred declaration
fails verification even when the eventual arguments are valid.

Checks cover types, required and extra properties, nested items, local
references, `anyOf`, `const`, `enum`, lengths, numeric bounds and multiples.
Numbers in arguments retain decimal precision for these checks. The limits
in the request are only as precise as the values submitted by the caller.
With explicit `strict: false`, an unconstrained direct call can still carry
advisory arguments. The [current readers](../../docs/evidence/serve-constrained-function-arguments-20261221/README.md)
check the submitted parameters when single-call mode, tool selection,
JSON output, or another active strict or custom tool enables constraints.
An open object keeps its extra fields. After a native step, a required
choice can relax and an exhausted adapter can disappear. An outstanding
client dispatch, running program or pending server discovery keeps the
same batch under its original constraints. An overlapping file or MCP
call can be identified from the event stream, including a prefix followed
by same-ID lookup. A continuous suffix can start inside the function.
If it also skips the hosted completion, order may be unknown. When
order matters, check the full stream for that ID before dispatch.

Use [one explicit full GET](../../docs/SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) with
`replay_stored_response`, `replay_stored_response_async` or `replayStoredResponse`.
Pass the original request, cursor, local history and the same selectors.
Pass the previously read resource as `observed` when available. A terminal cursor
requires it. The reader rechecks numbered events from creation through EOF,
including the saved position and observed ordered output. Only use the result
after matching the application's execution log and permissions. Keep the
original cursor. If the complete stream is unavailable, hold dispatch.

Inherited prompt settings can tighten constraints on known functions.
They do not authorize new tools. Preserve the submitted JSON and the
last verified cursor on failure. New program children still use the declared
parameters. A resumed program can have its own
sealed schema. With opaque history or missing declarations the readers can
only check the visible contract. The [public tool list](../../docs/evidence/serve-inherited-tool-projection-20261221/README.md)
reflects the initial request even if trusted history later replaces a tool.
Arguments and results follow the active local declaration. An omitted
strict flag has one effective value on a native reply. The reader verifies
it on the initial catalog and server discovery. Only implicitly generated
required lists may be reordered. A reply cannot grant execution rights.

Keep the submitted declarations when resuming a stream. Even on failure,
truncation or cancellation, a completed server search needs its own result
in order. The readers compare visible declarations and both item events
when present. A skipped search or one awaiting client input may have no
server result. A previous response ID alone cannot prove a hidden schema.
Keep the last verified cursor on a conflict and do not reissue the search.
Client search arguments default to an object. A declared schema can also
allow an array, a scalar or explicit null. Preserve the original JSON for
numeric precision and validate it against the full schema before dispatch.

The [standalone readers](../../docs/evidence/serve-reader-formats-20261216/README.md) check
`date`, `time`, `date-time`, `duration`, `uuid`, `ipv4`, `ipv6`, `email` and
`hostname` as well as anchored literals like `^docs/MODEL\.md$`. The native
worker evaluates general regular expressions. An explicit eager declaration
remains binding with a prompt or a previous response. An unresolved reference or a standalone
seal can hide a replacement. Confirm the effective definition before dispatch.
Validate the full
application schema, tenant, paths and permissions before running a tool.
Keep exact numeric semantics when decoding the arguments for execution.
The readers bundled in rev784 predate the argument and usage checks.

### Client patch and local shell proposals

With the original request, the source readers compare each received
`apply_patch_call` operation, item ID, call ID and caller against the final
proposal. A direct patch starts in progress. The server publishes a program
child complete in both events. Keep its caller and active parent when
replaying the history.

The first `local_shell_call` event has empty command and environment fields.
The done item carries the complete argument vector, environment, user,
working directory and timeout. A conflicting final item or same-ID lookup
leaves the cursor before pending output. Check the original request again
when resuming. Earlier events outside the received suffix cannot be compared.

The readers never execute these actions. Apply your application's command,
path, environment and permission checks before dispatch. Record the result
once and associate it with the original call. Use `apply_patch_call_output`
or `local_shell_call_output` for the corresponding result.

### Tool discovery

For a self-contained request the readers begin with the eager tools.
They apply `additional_tools` and completed `tool_search_output` items in
input order. Replacing one tool in a namespace leaves its siblings available.
A complete request without any declarations cannot return a direct call.

For server searches the readers match each result to the earliest pending
search, check the requested paths against the deferred tools, then activate
the matching declarations for subsequent calls. The check covers names,
namespaces, tool kinds, caller permissions, async and deferred flags and MCP
labels. The [standalone readers](../../docs/evidence/serve-discovery-bindings-20261216/README.md)
also bind function parameters, explicit strictness, output schemas and custom
formats across added items, done items and the final response. Validate the
actual tool result in your application before submitting it.
For client searches keep the returned `call_id` and use it on the
corresponding `tool_search_output` in the next request. A mismatched pair in
self-contained input can fail before any stream read or stored lookup.

The cursor stays before pending discovery and hosted tool events until the
final response passes. Retrieval and resume check the entire output in order.
Pass the original request even when receiving only the last event.

### Shared native tool budget

Use the actual GET selection for `web_search_call.action.sources`,
`web_search_call.results` and `code_interpreter_call.outputs`. These
three choices are independent. For the native web tool the readers compare
the action, ordered pages, image metadata and visible citations. They check
the URL marker at its Unicode offsets even when a prior turn, a redirect or
a hidden page list prevents a full attribution check. They never fetch URLs.

For an interpreter call, the readers check the visibility and digest of the
native log record, including Python exceptions. For a hosted shell, they
check stdout and stderr separately, the exit code or timeout and the output
limit in Unicode code points. Direct calls bound to an existing container
must report that container. Check the outcome before acting on returned text.

Each completed hosted shell result needs an earlier matching call, even
when the response later fails. A resumed program can publish just the result
of an earlier dispatch. Pass the original request and, for referenced items,
the trusted local tool history. The readers check the visible parent, call ID,
command count, output limit and whether a timeout was possible. A prior turn
hidden behind a response ID cannot prove the original command or its limits.
The current declaration controls new programs and direct calls. Omitting the
environment selects a hosted workspace. A program keeps the same workspace
across calls and recovery. Any current shell declaration must still permit
that program and workspace. Different programs can use different containers.
On a mismatch, retain the last safe cursor and inspect the stored response
by ID. Do not repeat the command to reconstruct a receipt.

If the stream breaks before `response.output_item.done`, the readers compare
the observed command, interpreter code and shell output with the returned
resource, including failure, truncation and stored cancellation. A
`response.shell_call_output_content.done` event commits one command row.
An incomplete item can omit only the trailing uncommitted fragment. Its
visible text still counts toward output limits. Seeing the interpreter's
`in_progress` event anchors the start of its code even on numeric resume.
A terminal response must close its shell and interpreter items. A historical
hosted result that omits its limit inherits the original call's limit.
It cannot settle the same dispatch twice. Keep partial results for diagnosis only.

A cancellation, failure or truncation still requires authorization for
hosted search and interpreter calls. Their items must have a terminal
status. A failed search consumes a slot. A skipped search does not.
A visible Python child, even if interrupted, requires a slot for the
program and another for the child. A direct interpreter item also requires
admission, which alone cannot establish execution. A sealed continuation
may omit the declaration. An active declaration must allow programmatic
use and its fixed container, if any, must match the receipt.
The readers check known charges across the visible turn against the
original `max_tool_calls` and the native ceiling of 64. Search, discovery,
MCP approvals and calls, interpreter runs, hosted shell executions, programs
and agent actions share that limit. A program and its result use one slot
together. A hosted tool run by that program uses another. A resumed program
may only have a result. An MCP denial consumes a slot. Catalog listings,
skipped searches, local shell proposals and direct function or custom calls
do not consume this budget.

The readers match received phases and input fragments for MCP and interpreter
calls, shell commands and approval arguments to the final items. They can
only compare the part of a stream they receive. On a mismatch, discard the
pending action and resume using the public cursor. Only the service can
account for hidden work. Check results, permissions and schemas separately.

For MCP, keep the original request and pass it to the reader on every
retrieval. The source clients check server labels, allowed names and
read-only filters. A failed listing must be empty. A fresh proposal must
use a tool from the visible catalog. An approved continuation can refer to
an earlier proposal even after a refresh. An explicit denial cannot produce
a successful call. The reader checks listing events, tool definitions and
the terminal snapshot before committing the cursor. The read-only hint
is a filter. The service still decides whether a call is authorized.

The readers also compare the MCP output and error in a completed item
with the terminal response or same-ID lookup. A successful output can be
plain text. A tool-reported failure can carry a native result with
matching error content. A transport failure has no tool result. Both
structured errors and the legacy encoded errors are supported. When an
outcome is unknown, retrieve the existing response. Retrying the tool
could repeat work that already happened.

If the response fails, stops early or is cancelled, a remote MCP tool
may already have run. The readers still check observed listings, proposals,
arguments and final tool results against the diagnostic or same-ID lookup.
An interrupted argument can end without a result. A failure can also happen
before any decision has a receipt. Keep the cursor and the original events
on conflict. Confirm the outcome with the execution owner before retrying.

For a new direct MCP call, supply the complete request so the reader
can check the selected server, optional tool name, allowed callers and
approval policy. Approval is required by default. When both filters
match, `always` takes precedence over `never`. A decision already supplied
in the input can resume an earlier call even with `tool_choice: 'none'`.
The direct selector does not apply to actions owned by an open program.
For a visible program, the MCP declaration must permit programmatic calls.
A program can request stricter approval. It must honor required approvals.
A denial receipt must identify the corresponding approval request.
With parallel calls enabled, an independent direct MCP proposal may arrive
while a program waits for a local result. Apply the direct selection rules
to that proposal. On interruption, keep the original positions and contents
of observed tool results, including program boundaries and managed tools.
For MCP definitions in a tool search, the readers also compare the public
`allowed_tools`, `require_approval` and server description. When the request
specifies a target, native discovery must return it unchanged. A slim
projection can omit it. Only the digest is retained for comparison.

With complete visible input, a deferred MCP server becomes available through
additional declarations or a completed discovery result. A catalog alone
cannot activate it. Server discovery reinstates the initial policy for
the selected label, even after a history replacement. A prior response ID
or a sealed program can hide a prior activation. Check that history before
authorizing further work.

A different target or policy requires a matching directory. With parallel
calls, the previous batch can still publish a pending proposal or a program
child after discovery. Verify these against their previous binding. Direct
calls cannot use a stale directory to start new work. Preserve the exact
proposal for approval.

### Preparing MCP decisions

Check the tenant, deployment, actual endpoint, permission and unresolved
operations in your application first. Keep an independent snapshot of each
proposal as it was displayed. Supply only the decisions actually made.
The following example records an explicit denial. No operation is sent.

```python
from stream_client import response_mcp_decisions

reviewed = [{"proposal": shown_proposal, "approve": False, "reason": "Outside project"}]
batch = response_mcp_decisions(parent, reviewed, request=parent_body, response_id=parent_id)
body = {**next_options, "previous_response_id": parent_id, "input": batch["input"]}
local = {"mcp_approval_requests": batch["mcp_approval_requests"]}
```

```js
import { responseMcpDecisions } from './stream_client.mjs';

const reviewed = [{ proposal: shownProposal, approve: false, reason: 'Outside project' }];
const batch = responseMcpDecisions(parent, reviewed, { request: parentBody, responseId: parentId });
const body = { ...nextOptions, previous_response_id: parentId, input: batch.input };
const local = { mcpApprovalRequests: batch.mcpApprovalRequests };
```

Use the original request and the separately confirmed ID of a completed
response. Use the native Responses create body. It can supply instructions
without input. Preserve omission. A null input is invalid. Use application
IDs of 1 to 128 ASCII letters, digits, underscores or hyphens. A proposal
cannot reuse a visible input item ID, including the ID in a native compaction
envelope. Only the service authenticates the sealed content. Give each MCP server in a declaration
list a distinct label. For a GET, supply the exact retrieval selectors. Pass the
parent's history and prior approvals to the builder if needed. Supply one
to 64 reviewed items. Each snapshot must match the ID, type, server label,
name and exact argument string. Decisions use booleans. A reason may be
omitted, null or up to 65,536 UTF-8 bytes. Selected items keep the response
order. No decision is inferred for the rest. An approval already paired
with a receipt in this response cannot become pending again.

Use this example for a stored parent and a decision-only follow-up. Check
the effective tools, endpoint, budget, other pending outputs and body
before sending. Keep the next request, idempotency key and review records
together. Only the input array goes on the wire. Pass the local options to
the reader or lookup for that operation. Never run a new create on timeout.
The [six SDKs](../../docs/evidence/serve-mcp-review-submission-20261221/README.md)
were checked with isolated transports.

### Checking an MCP approval result

Keep the original execution receipt in the matching response or conversation
history (`tool_history` in Python, `toolHistory` in Node). When an approval ID
appears again, [the readers](../../docs/evidence/serve-mcp-prior-20261222/README.md)
check the recorded invocation ID, server, tool, exact arguments, terminal status
and visible result or error. A partial history cannot establish a missing result.
On conflict, retain the last confirmed cursor and reconcile the original operation
before taking any further action.

[The standalone reader](../../docs/evidence/serve-mcp-decision-echo-20261221/README.md)
checks any extra `mcp_approval_response` on a completed turn. Preserve the
submitted target, decision and reason. An absent reason, null and an empty
string remain distinct. An echoed decision cannot replace the execution
receipt. The same choice can appear in different turns under different item
IDs. Each echo must preserve its own reason and avoid known proposal IDs.
Resolved local references and inherited history may expose conflicts
but cannot issue a new approval. Keep the last confirmed position and
reconcile the original operation if an item disagrees.

Pass the submitted tools to check the server label, description, caller and
loading modes, filters and approval policy before handing off a proposal or
receipt. Preserve the original target if you need to verify it. A redacted
request cannot establish which endpoint was used. A slim event may omit the
catalog. The native declaration must exclude authorization and headers.
Keep the last verified cursor on conflict and reconcile the operation before
acting. The remote tool may already have executed.

Use the original create body for the approval turn. Keep the proposal that the
user reviewed under the same tenant and approval ID. The reader checks proposals
present in the input automatically. With `previous_response_id` or a conversation,
pass the exact proposals for this turn as a separate reader option. The option
is local. Do not add it to the HTTP body or submit the decision again on lookup.

```python
# proposal is the mcp_approval_request already reviewed by the application.
options = dict(request=body, mcp_approval_requests=[proposal])
resource = read_response_terminal(events, cursor=cursor, **options)
calls = response_client_calls(resource, **options)
```

```js
const options = { request: body, mcpApprovalRequests: [proposal] };
const resource = await readResponseTerminal(events, { ...options, cursor });
const calls = responseClientCalls(resource, options);
```

Use the same option for JSON reads, the async Python reader, structured text,
and replay. Supply one proposal per submitted decision after the last sealed
compaction. An empty list asserts that no visible decisions are pending.
The reader freezes the server label, tool name and original argument string
before iteration. Reformatting JSON changes that string. With only a decision
and no original proposal, the reader cannot verify the target or arguments.

Each visible decision needs one matching receipt in a completed response,
except for cache prewarming. Explicit denial must retain its denial error.
A failed call after approval can have an unknown outcome. Keep the original
receipt and consult the application's ledger before considering a retry.
A partial response remains diagnostic. Server-side authorization, actual
execution and the authenticity of hidden history remain server responsibilities.

### Local tool history

With a full or retained prefix before a compaction, the reader follows the
visible declarations and later replacements. When the body contains item
references or omits a sealed prefix, the application can supply its own
trusted snapshots for tool validation. Pass the same options to the terminal
reader, stored lookup validation and final call selection. Keep them out of
the API request.

For example, `body.input` contains an item reference. Retrieve `saved_item`
from the application's trusted same-tenant ledger by that exact ID.

```python
history = {"referenced_items": [saved_item]}
options = {"request": body, "tool_history": history}
response = read_response_terminal(events, cursor=cursor, **options)
calls = response_client_calls(response, **options)
```

```js
const toolHistory = { referenced_items: [savedItem] };
const options = { request: body, toolHistory };
const response = await readResponseTerminal(events, { cursor, ...options });
const calls = responseClientCalls(response, options);
```

Supply every referenced item exactly once. Use resolved items with IDs.
For a leading compaction, add `sealed_prefix` with `encrypted_content` and
`items` from the same saved record. Supply the retained items without the
seal. For encrypted reasoning, supply only the missing leading items.
Combined history is limited to 4,096 items. A mismatch fails before the
reader advances or looks up the response.

These local snapshots cannot issue an MCP approval. The caller is responsible
for their origin and completeness. Matching the ciphertext does not
authenticate a caller-provided list. Only the native service opens the
encrypted history. Without a local copy, verify hidden declarations and
permissions separately before dispatch.

For a conversation or previous response, provide `inherited` in
`tool_history` or `toolHistory`. It names that exact `conversation` or
`previous_response_id` and contains `items` in resolved order before this
request. Use `items: []` only after verifying an empty prefix. An incomplete
or later page cannot prove the original state. The reader binds the supplied
history to the cursor and applies it before visible input updates.

Keep the numeric values returned by the
[page readers](../../docs/evidence/serve-sdk-history-numbers-20261222/README.md).
Python accepts their `Decimal` values in local history. Converting them to
strings changes the JSON type and converting them to floats can lose digits.
For functions in `additional_tools` and `tool_search_output`, an omitted or
null `strict` can still make every property required. Check the effective
schema before dispatch and the result schema before submitting output.
The Node page reader stops if a numeric constraint would be rounded. Keep
the original page and cursor and verify the declaration at its original
[precision](../../docs/evidence/serve-history-declarations-20261222/README.md).
Node rejects a structured MCP error or tool listing on the page when its
numbers would change in the SDK. Preserve the raw record for reconciliation. Ordinary
Node numbers retain their usual precision limits. The page helpers ship
with the source tree separately from the streaming archive.

Stored history, item references, prompts and partial options can hide
declarations. The readers check visible activations and explicit direct
selectors, including `none`. Applications must resolve missing history,
check program ownership and validate the actual schema and permissions.
Without the original options the reader cannot enforce the request policy.

Dispatch only after a completed terminal and your application's checks for
the permitted tool, arguments, permissions and prior execution. Match each
result by `call_id` and use the corresponding `function_call_output` or
`custom_tool_call_output` input item. A name can occur in multiple namespaces.
Partial calls in unsuccessful responses are for diagnostics.

### Build tool outputs

Use [the standalone client](../../docs/evidence/serve-response-result-owners-20261221/README.md)
with the original request, a completed resource, its saved ID and your local
execution ledger. See the [Python and Node examples](../../docs/SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果).
A completed response can include earlier client results. Supply the original
input and trusted history. A keyed function or custom result must match a
unique call in a complete history, including any explicit name, namespace
and caller. If the original result is available, either known ID binds
its value, part order and visible status. An omitted function result status
defaults to completed. A missing custom result status stays unknown.
A projected result ID can recover its known call for validation only.
An unresolved reference can leave an unknown key readable, but a key
already used by another action cannot identify this function result.
Resolve it before dispatch and check the result value and execution status
against your own records. Known conflicts block the entire batch.

Supply a nonempty Python mapping or JavaScript `Map` keyed by `call_id`.
`response_tool_outputs` and `responseToolOutputs` return fresh items in call
order. They perform no dispatch, write, retry or deduplication across runs.

For a Responses follow-up, put these items in `input`. Keep the original
`conversation` or pass `previous_response_id`. Only for a direct append
to the original conversation, supply `conversation_id` or `conversationId`
to both the builder and submission checker and send up to 20 `items`.
Function outputs on the Responses route may omit image `detail` and retain
null cache markers, filenames and unused file data or URL fields.
Custom results and direct appends require the stricter
`ResponseAppendResultPart`. All routes reject null image detail and
ambiguous media sources. Preserve the actual body for recovery.

Include every outstanding synchronous function and custom call. Async
results can follow later. Only exclude a previous write using
`confirmed_call_ids` or `confirmedCallIds` after checking its receipt for
this response. A lost acknowledgement requires reconciliation first.
For a follow-up with `previous_response_id`, include the saved output of
every direct synchronous call on that parent. A confirmed sibling write
does not update the parent. Never rerun the tool to rebuild its output.
Use confirmations for results already present in the target conversation
or for asynchronous calls.
Keep the SDK selector, original request, lookup projection and local history
the same when retrieving the response and assembling its results.

When the official SDK supplies the wire body, recovery readers check the
original JSON and SSE numbers in function and structured output schemas,
tool discoveries, MCP listings and scalar or nested search arguments.
This includes discovery items in append receipts. Keep the search
declaration and execution mode unchanged. Use JSON booleans for strict,
async, deferred and parallel flags. Numeric aliases such as `794` and
`794.0` match. A decimal
that rounds to the requested value fails before dispatch. Python retains
plain integer tokens exactly. Node rejects values that cannot round-trip
through Number. Keep the original request and the last confirmed cursor.
Predecoded resources and values already rounded by the caller require
separate checks against the original bytes.

Function strings use the active local `output_schema` at the call position.
The reader checks JSON values with the same rules as structured responses.
General regex checks remain on the server. Untyped and custom results can
use plain strings. Content arrays follow the text, image and file rules.
The server resolves ownership and media. The helper preserves the caller
of a still open program. For an earlier program, supply its
[original dispatch](../../docs/SDK_METHOD_COMPATIBILITY.md#原程序的第二次工具调用).
The current tools cannot establish an earlier program's result type. Without a trusted
inherited prefix, an eager declaration alone cannot establish the result
type. A later visible activation can establish that slot. Parallel discovery
can publish a replacement before a program from the same batch starts with
the old declaration. If the output schema is ambiguous, reconcile the
program's original contract separately. Managed results and settled program
children cannot be answered again.

For regular and beta recovery the official SDK readers also check the
original operation flags, generation limits, timestamps and token counts.
An integral decimal such as `32.0` is valid. A string or a fraction that
rounds to 32 fails. Python SDK 2.x can expose zero cache writes as `0.0`
in its extension fields. The reader leaves the resource unchanged.
For sampling settings and timestamps it accepts shortest round-trip and
native double representations. Keep the last confirmed cursor on error.
See [wire checks](../../docs/SDK_METHOD_COMPATIBILITY.md#恢复时核对用量和设置).

Use `partial_append=True` in Python or `partialAppend: true` in Node
with the original conversation ID only for a direct items append.
The builder and verifier accept a subset for that write. All unanswered
calls remain candidates when inferring an omitted ID. The default still
requires every synchronous result. Keep these options out of the wire body.
See [the two clients](../../docs/SDK_METHOD_COMPATIBILITY.md#逐批保存同步工具结果).

### Reconcile a tool write

Save the original path, selector, identity, key, body and local execution
ledger before the first write. If the acknowledgement is lost, use
`verified_response_tool_submission` or `verifiedResponseToolSubmission`
with the original calling response, results, saved body and builder options.
For a conversation items append also pass the original `conversation_id`
or `conversationId`. For a follow-up use the saved `previous_response_id`
or the original conversation in the body.

These helpers only check tool-only writes against the calls, results and
parent. They return a copy in submitted order. Rebuilding in call order can
change the operation. Check the rest of the request and authorization
against trusted records. Use [one lookup](../../docs/SDK_METHOD_COMPATIBILITY.md#工具回填丢失回执)
or read the known response ID. Reconcile other message types separately.
Never repeat the write or rerun a tool to recover a lost acknowledgement.

For new results with explicit call IDs, keep direct callers as submitted
(absent, null or a direct object). A program child requires its original
program caller. Function outputs may retain matching name and namespace,
null selectors, a null item ID and the submitted lifecycle status. A global
function can use an empty namespace. To resume a program, its function result
must have completed status or use the omitted or null default. Check
that status against your own record. It cannot prove execution. Error text
still has to match the original result schema. Keep the exact body for
lookup, including spaces in result strings.

For omitted or null function IDs, pass local `submission_targets` in Python
or `submissionTargets` in Node. Set `call_ids` to independently recorded IDs
in submission order, skipping MCP approvals. Supply the complete pre-request
history, including outstanding async calls. Existing IDs and references need
trusted `stored_items` from the original owner in the destination's view.
Never include these options in the wire body.

For a fixed response parent, check the original before lookup. For an implicit
result or reference in a mutable conversation, first verify the exact saved
operation and read its receipt or response. Supply `resolved_items` from
that append receipt or that response's verified input pages, in result order.
Only the input pages retain custom result status. Check the original calls
and returned targets before committing progress or using the answer.
Keep the operation pending if the original history is incomplete, a match
is ambiguous or the actual target differs. See the
[Python and Node examples](../../docs/SDK_METHOD_COMPATIBILITY.md#省略调用-id-时如何查回).

### Read a conversation follow-up with its input pages

The [standalone follow-up package](../../docs/SDK_METHOD_COMPATIBILITY.md#工具续答独立包)
contains both readers, the follow-up helpers, their Node declarations and the license.
Select `--tool-followup` for both build and verification. Unpack it into its own directory.
The application supplies the SDK. Keep the default Chat package separate.

For a source checkout, use `tool_input_recovery.py` or `tool_input_recovery.mjs` from the same source
commit as both readers. For a direct follow-up with a known ID, pass the
trusted complete pre-write snapshot and original call targets. Keep the
same authenticated endpoint and static SDK identity. The helper reads the
response and its stored input pages in ascending order and only returns
after checking all items. Keep progress unchanged on any error. Restart
the read explicitly when appropriate. See the
[Python and Node examples](../../docs/SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填).

Keep the full parent response and the original request. An open program
retains its dispatch across the ID lookup, replay-only lookup and stream
resume. Supply the parent's original registered version when applicable.
For later calls, include `program_dispatches` in the parent's history.
Each record can carry its own `prompt_version` and `mcp_approval_requests`.
Keep original proposals separate from later approvals. A local binding can contain
private request data. Keep it out of HTTP bodies and logs.
See [program continuations](../../docs/SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件).

If the first receipt was lost, use `recover_tool_followup`,
`recover_tool_followup_async` or `recoverToolFollowup` with the same proof.
Omit the follow-up ID and pass the original `key` and `capabilities` from that
endpoint. One replay-only POST preserves the original JSON fields, including
omitted child IDs. Only a completed response proceeds to input page GETs.
Use a pending ID solely for polling. Never repeat the tool or create another
response after a conflict or disconnect. See [the key lookup examples](../../docs/SDK_METHOD_COMPATIBILITY.md#从原操作键核对续答输入).

Use `before = {previous_response_id: parentId, items: rows}` when continuing
a stored response by ID. Use `{conversation: conversationId, items: rows}`
for a mutable conversation. Save the entire parent input and output in the
default input-list view before submitting a result. The parent's own incoming
history retains its original selector, even if the follow-up uses another one.

For a late async result on the same conversation, pass the earlier writes as
`confirmed_appends` in Python or `confirmedAppends` in Node. Save the exact
`conversation`, `submitted` items body, independent `results` (dict or Map),
`targets` with ordered `call_ids` and original `receipt` for each append.
The final turn must account for all synchronous results. Include the verified
batches in `before.items` using the input view. Keep only this last submission
in the follow-up arguments. Never use a sibling write on a fixed branch.
See the [batch fields](../../docs/SDK_METHOD_COMPATIBILITY.md#核对同一轮早先追加的工具结果).

For an operation containing MCP decisions, also pass the
independently reviewed records as `mcp_decisions` in Python or `mcpDecisions`
in Node. Preserve the submitted order. Skip approval entries when listing
`call_ids`. For approvals alone, use an empty results dictionary or Map
and an empty `call_ids` array. Confirm the business result before recording progress.

### Check a follow-up containing MCP decisions

Use the same verifier for a stored Responses create containing explicit MCP
decisions, alone or with function and custom results. Use the actual submitted
array. Keep `reviewed` and the local results in separate trusted records.
The following code does no I/O. Run it before first submission and again
against the saved body before lookup.

```python
from stream_client import response_mcp_decisions, verified_response_tool_submission

parent_options = dict(request=parent_body, response_id=parent_id)
batch = response_mcp_decisions(parent, reviewed, **parent_options)
checked = verified_response_tool_submission(
    parent, results_by_call_id, submitted, **parent_options, mcp_decisions=reviewed,
)
reader_options = dict(mcp_approval_requests=batch["mcp_approval_requests"])
```

```js
import { responseMcpDecisions, verifiedResponseToolSubmission } from './stream_client.mjs';

const options = { request: parentBody, responseId: parentId };
const batch = responseMcpDecisions(parent, reviewed, options);
const checked = verifiedResponseToolSubmission(parent, resultsByCallId, submitted,
  { ...options, mcpDecisions: reviewed });
const readerOptions = { mcpApprovalRequests: batch.mcpApprovalRequests };
```

For approvals alone use an empty Python dict or Node Map. Pass the parent's
own history, GET selectors and earlier approvals in its options when needed.
Keep any synchronous results and verified acknowledgements for that parent.
An items append records history and cannot submit an approval for execution.

Keep the exact reason, including omission, null or an empty string.
`request_id` must match `approval_request_id` if present. Use new decisions
without an assigned item ID. Keep the original direct server target active.
A deferred declaration needs a completed discovery or an activation in
history. A sealed program can carry its own declaration. If both callers
are possible, retain both permissions. With a hidden directory, retain the
original read-only filter or provide the trusted directory.
The application still checks tenant, authorization, credentials, actual
deployment mappings and the remaining request settings.

Use a server built with the [mixed input fix](../../docs/evidence/serve-mcp-mixed-resume-20261221/README.md).
On rev794 use separate turns for synchronous client calls and MCP proposals.
Keep previously submitted arrays intact for lookup.

Pass `checked` and the local reader options to the original lookup or GET.
Keep the last verified cursor. Receiving a tool item alone does not advance
that cursor. The [SDK replay](../../docs/evidence/serve-mcp-mixed-resume-20261221/README.md)
checks JSON, SSE, stored GET and checkpoint resume on both routes.

### Program calls and results

Reuse the same cursor after a disconnect. It keeps a digest of the tool
declarations, choice, call limits, visible tool history and MCP approvals.
Restore the original request and trusted local history before retrying.
A cursor now binds visible call IDs, shell actions and consumption in order.
If an older cursor no longer matches, keep its original reader for that
operation or retrieve the full resource by ID and reconcile the original
events. Keep the old cursor intact.
A numeric position alone cannot recover the digest. Native responses must
echo the explicit selection and limits. See [recovery checks](../../docs/evidence/serve-tool-policy-resume-20261216/README.md).

Pass the original request to the reader, including on resume. A forced
`programmatic_tool_calling` choice excludes direct dispatch even if a
function accepts both callers. To allow both paths, list the program and
function in `allowed_tools`. An existing program can still return its
authorized children. Readers cannot undo work on the server. See the
[scope checks and deployment limits](../../docs/evidence/serve-program-choice-20261216/README.md).

The standalone [program media checks](../../docs/evidence/serve-program-media-reader-20261216/README.md)
validate tagged `program_output.result` parts, inline image signatures and
ordered timestamps before dispatch. They preserve the original string and
never fetch media. The server decodes the file. Clients still need a trusted
source for its contents.

On servers advertising `responses.programmatic_tools.inline_file_output` as
`data_url`, a program can call `file(dataURL)` with an inline base64 document
or video from an authorized tool. The VM cannot read paths, file IDs or
remote URLs. New programs use sealed state v2. Keep both active and rollback
servers able to resume v1 and v2 before enabling this build. See the
[verified handoff](../../docs/evidence/serve-program-inline-files-20261216/README.md).

Keep each `program` and `program_output` item intact when replaying input.
The source readers compare program IDs, code, fingerprint, result and status
across start and done events, the final output and any same-ID lookup. A
mismatch keeps the cursor before the pending item. Only the service can
authenticate the fingerprint and check the program's saved tool permissions.

A new program must be allowed by the current request. A previous program
can continue or return a result even with `tool_choice: "none"`. A visible
parent must precede a function or custom child and cannot dispatch again
once the result has appeared. A result with status `incomplete` also ends
the program. Check that status before using the result. Supply the same trusted
`inherited` snapshot on JSON, SSE and recovery reads. Include every prior
program, child and result in order, excluding the new request. A verified
empty history rules out prior programs. Missing pages and hidden prefixes
do not prove that a program is absent. With a resolved history the readers
reject unmatched or repeated client results, premature completion and
children of unknown or ended programs, including in interrupted turns.
The call selectors exclude children whose program has already ended.
Keep the full diagnostic record. A local shell child needs its client
result before the program can report completion. A patch cannot change
its program owner or operation between events or on recovery.
See the [two-turn checks](../../docs/evidence/serve-parent-history-20261222/README.md).

Keep the original dispatch and tool ledger. A matching program ID cannot
prove sealed permissions or authorize a result using today's declaration.
For a resumed function or custom child, pass `program_dispatches` inside
`tool_history` (Python) or `toolHistory` (Node). Use 1 to 64 trusted JSON
records with `request`, `response_id` and `response` from the original
dispatch. Each may include its own `tool_history` without nested dispatches.
Keep these records local and identical across reads, retries and assembly.
Use `inherited` for stored parents and conversations. With a complete
explicit input and no server-side history, omit `inherited`. A known
unstored parent cannot support an HTTP receipt lookup by previous ID.
See the [recorded CSV query](../../docs/evidence/serve-program-dispatch-20261222/README.md).

## Assistants Run streams

Consume a complete stream leg before using the final Run to dispatch tools.
The readers check parent IDs, message creation steps and streamed function
IDs, names and argument bytes against the pending action. When submitting
results, pass the same IDs and output strings to the reader. Include only
IDs you already know from the request or a previously verified leg.

```python
outputs = [{"tool_call_id": call.id, "output": result_text}]
with client.beta.threads.runs.submit_tool_outputs_stream(
    thread_id=thread_id, run_id=run_id, tool_outputs=outputs
) as events:
    messages = read_assistant_messages(events, thread_id=thread_id, run_id=run_id,
        assistant_id=assistant_id, tool_outputs=outputs)
    run = events.get_final_run()
```

Python async accepts the same keyword arguments on
`read_assistant_messages_async`. Node uses
`await readAssistantMessages(stream, {threadId, runId, assistantId, toolOutputs})`
and then `await stream.finalRun()`. A tool-only leg can return an empty list.
The readers preserve incomplete SDK messages. No application tool executes
inside these helpers. Without request arguments the checks are limited to
consistency within the stream. Match the requested tool policy and validate
arguments against your own function schema before dispatch.

For a complete q4t stream leg, the readers match text and refusal fragments
to each final message by message ID and content index. They also check file
citations and paths against the streamed file ID, label and Unicode character
range. Native citations must cover the matching `[file:FILE_ID]` marker.
An older empty label must point just past that marker. Repeated mentions
at distinct offsets are valid. Duplicate citation ends and duplicate export
starts within one part are rejected. These checks do not establish file
ownership. Image URL and file references are compared without fetching content.
Keep the original SDK events in order, including annotation-only deltas.
An inconsistent stream raises Python `ValueError` or Node `Error`. SDK errors
propagate unchanged. In particular, an invalid final content index may cause
the Python SDK to raise `IndexError` before yielding the message. Discard the
partial result if iteration fails.

## Spoken Responses

A client can request a spoken copy of the final assistant message when
`GET /v1/capabilities` reports `responses.audio_output.enabled`. Pass the
q4t extension through the ordinary OpenAI SDK request options.

```python
from tools.serve_responses.stream_client import ResponseStreamCursor, read_response_terminal

body = dict(
    model="qwen3.8-flash-next",
    input="Say hello.",
    stream=True,
    max_output_tokens=1600,
    extra_body={"q4t_audio": {"voice": "Ryan", "format": "pcm16"}},
)
cursor = ResponseStreamCursor()
with client.responses.create(**body) as events:
    response = read_response_terminal(events, request=body, cursor=cursor)
```

With the source readers, pass the original request to check the native audio
before using the completed resource. In Node, put `q4t_audio` in the request
body and call `await readResponseTerminal(events, { request: body, cursor })`.
For JSON or stored lookup, use `read_response_resource(item, request=body)` or
`readResponseResource(item, { request: body })`. Require a completed response
and a verified `q4t_audio` before treating the utterance as complete.

Omit the field to request text alone. A null opt-in is invalid. Use exactly
`format: "pcm16"` and a `voice` name or an object with only the `id` field.
The name or ID has 1–256 Unicode scalar values and cannot contain NUL. The
service checks voice availability and permission. Keep the full original
request. Partial options cannot establish whether speech was enabled.

A progress event or a pending GET must omit `q4t_audio`. Once speech starts,
the answer cannot grow. On interruption, match the visible PCM on Base64
quartet boundaries. A received transcript must agree with the retained
answer even after cancellation or failure.

A native audio event belongs to the final answer. Reject item and agent
selectors, deltas on done markers and data after base64 padding. The native
writer sends the complete transcript in a single delta. A cancelled or
budget-limited response can retain a PCM prefix without a complete recording.

When audio is requested, the reader keeps its public cursor before the first
unverified audio fragment or final text event until the terminal is accepted.
Resume from the saved position after a transport error. A successful suffix
check covers the received fragments and the full terminal recording. Reading
from the start is required to check every event. A clean partial stream can
use the optional same-ID lookup. Playing raw deltas before validation is the
caller's decision. The reader cannot retract audio already played.

Consume `response.audio.delta` as base64-encoded 24 kHz mono signed PCM16
little-endian audio. The deltas concatenate to the same base64 as
`response.q4t_audio.data`. The corresponding `response.audio.transcript.delta`
carries the spoken text. Each stream ends with its own `.done` event after the
native encoder confirms the waveform. A completed response includes its
transcript and SHA-256 in `q4t_audio`. A stored streaming response supports
authenticated replay with `starting_after`.

Text generation and speech codes share `max_output_tokens` and the original
client's rate lease. Tool-only, filtered and budget-incomplete turns carry
their ordinary Responses terminal state. An authorized custom voice uses
`{"id": "…"}` in place of the built-in voice name. Voice consent is checked
again at synthesis.

Both publishers accept `--check`. The graph includes standard SDK input, output,
and event shapes; a structurally valid request still requires its real executor.
Pending executors remain implementation tasks in the master plan. The schema
records reviewed wire adaptations, including SDK-only `output_text`, native error
codes, and official HTTP `usage:null` on active/cancelled responses. A successful
terminal requires actual usage.

`test_contract.py` keeps historical nonconforming wire as negative evidence and
validates new JSON/SSE without filling missing fields. The default capture contains 41 verified JSON resources and SSE events from the [creation receipt run](../../docs/evidence/serve-responses-creation-receipt-20261217/README.md). To check another capture, set
`Q4T_CURRENT_APPLICATION_WIRE` to colon-separated native capture directories and
`Q4T_TEST_OUTPUT_DIR` to a private output directory. `test_background_sdk.mjs`
uses CPU fixtures and kills only its own fixture for recovery. Real model
acceptance must run under the repository's exclusive GPU lease.

Release declarations v3 carry the application schema and a self-contained OpenAPI
document. All packaged OpenAPI references are internal; verification does not
fetch a schema service or need this source tree. SDK-derived type notices remain
in `third_party/licenses/openai-node` and travel with the package.

## Private project record preflight

The [operator guide](../../docs/evidence/serve-private-record-preflight-20261215/README.md) describes the optional fixed-URI HTTPS probe. It checks local bindings by default. Only an explicit read can issue one anonymous GET and, after a confirmed 401, one authenticated GET. The result excludes credentials, record text and private digests. Live account permissions and pagination still need provider-specific acceptance.

The [private MCP preflight](../../docs/evidence/serve-mcp-private-read-20261215/README.md) checks a configured HTTPS connector against a reviewed tool catalog and a single text resource per account. An optional second account can detect a response that belongs to the previous tenant. It uses the native worker without loading a model or executing tools. It defaults to offline validation.
