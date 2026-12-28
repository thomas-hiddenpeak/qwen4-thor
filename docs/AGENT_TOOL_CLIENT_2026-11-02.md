# Chat 工具客户端

[rev796 的两份登记包](evidence/serve-tool-registration-20261224/registration/README.md)支持已存 Chat 的历史标识和条件读写。复用完成 ID 时须核对历史标识，旧记录缺少身份时继续使用唯一完成 ID。

## 找回未收到 ID 的 Chat

按[组合表](evidence/serve-stored-write-matrix-20261218/matrix.csv)选择 `/v1/chat/completions` 和 `lookup_sync` 或 `lookup_async`。仅查询时关闭自动重试。已删除、缺少键记录或其他租户的答复均不能触发自动重建。

[项目查询示例](evidence/serve-project-turn-recovery-20261217/README.md)会在连续中断后保留已核对且信息更完整的工具事件。保留整个私有目录。单份 `received` 文件上限 1 MiB，替换时需为新旧两份留足空间。冲突时停止分派并核对原操作。旧任务可续接，无法补回过去未保存的片段。

如果在断线前已收到完整的 Chat SSE 事件，用[新客户端](evidence/serve-chat-prefix-recovery-20261217/README.md)查询时传入原始正文前缀 `received_sse` 或 `receivedSse`。客户端在返回完整回答前核对已收事件，末尾未分发的半个事件不计。省略参数时无法核对旧片段。校验失败时不要执行工具。已知 ID 可用原有 GET，按键查询需创建回执。[rev794 主备包](evidence/serve-combined-delivery-20261217/registration/README.md)均支持该能力，rev792 不支持。

[完整源码和独立包 `49b10851fe16`](evidence/serve-chat-diagnostic-prefix-20261221/README.md)支持核对带原生服务错误的已收前缀。首次错误仍会抛出。已收到完整选择时，按原键或已知 ID 显式查询，保留从开头起的连续原文，含错误及其可选结束标记。无完整选择时保留原文，省略前缀参数。再次报错、查回冲突或诊断后有额外生成时停止并对账。

新建两轮发行记录查询可取[独立查询包](SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)，另备原始记录。跨进程恢复时使用原包或原检出中的 [ChatReleaseLookup](evidence/serve-chat-project-recovery-20261217/README.md)。首次运行用 `start`，重启后用相同操作目录、租户、入口和凭据调用 `resume`。收到 `UnresolvedRead` 或 409 时先核对进度，不创建新操作。

使用[独立包](evidence/serve-chat-receipt-client-20261217/README.md)时，首次发送调用 `create_stored_completion` 或 `createStoredCompletion`。未收到完成 ID 时，使用 `recover_stored_completion` 或 `recoverStoredCompletion`，传入同一租户的能力声明、原键和原请求。遇到 409 时保留未知，禁止自动创建。要求服务声明创建回执，升级前未记录回执的请求不能补查。流从头重建，分派工具前需核对原片段和本地工具执行记录。

调用严格函数前检查[字符串格式和字面量](evidence/serve-reader-formats-20261216/README.md)。发现格式不符时停止派发。回填错误的选项只允许保留无法解析的原始参数，不会绕过已解析值的声明检查。

接入时先[选择和核验客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。下文的单项归档分别记录当时的测试版本。需要检查旧任务时，保留创建任务时使用的源码和原始回包。

## 让 Chat 原样返回文本

[独立包 cda5b83c0f4d](evidence/serve-chat-raw-output-20261221/README.md) 的 Python `complete` 和 Node `chat` 接受两种输入。
两端均需在发送前明确给出 `model`，便于核对回包。已有完整提示时直接传请求对象，保留换行和空格。示例只展示请求体。

```json
{"model":"qwen3.8-flash-next","prompt":"今天的版本是","stream":false}
```

`prompt` 是非空字符串。不要同时传 `messages`、工具或模板选项，显式 null 也算传入。
此时省略 `parse_response` 或传 false。需要消息模板时改用 `messages` 并显式设为 false。
Python 可用 `make_request(messages, [], parse_response=False)`，Node 可用 `makeRequest(messages, { parse_response: false })`。
保留普通函数声明仅用于渲染模板。需要派发工具、拆出推理字段或使用 JSON 约束时，请用默认解析模式的消息请求。

原样模式只把标签当作正文，即使看起来像工具调用也不能执行。离线读回包时，仍须用 `validate_tool_selection` 或 `validateToolSelection` 核对原请求。
存储时另加 `store: true`，按上文保存原键、生成选项、原始 SSE 片段和历史标识。查回时保留原来的输入形式。
原始提示在已存消息页中表现为一条用户消息。请勿把这条消息改作原请求重新提交。
回退到 `73d5328861a9` 时仅用已解析的消息请求新建任务，原样请求保留原记录和新版读取器。

## 从已存 Chat 恢复输入历史

用原请求[核对本轮工具声明和选择](SDK_METHOD_COMPATIBILITY.md#核对-chat-工具选择)。历史里出现旧式函数，不会使本轮的现代工具接受空选择。恢复检查失败时保留当前记录，暂停工具派发。

如启用了 `logprobs`，请把正文、拒答与候选项的[对数概率](SDK_METHOD_COMPATIBILITY.md#核对-chat-对数概率)连同原始 SSE 一起保留。收到的完整事件无效时，恢复前先核对记录，避免重新执行工具。

请保留原始回包，用同一版读取器[核对生成字段](SDK_METHOD_COMPATIBILITY.md#核对-chat-生成字段)。回填工具时沿用原调用 ID 和参数字符串，音频回复通过到期字段检查后再按 ID 续聊。

带引用的消息请先[核对原文和位置](SDK_METHOD_COMPATIBILITY.md#核对-chat-引用位置)。恢复时保留原有正文与拒答的交错顺序，提前移除拒答可能让同一位置指向另一段话。

一次读取期间请[保持同一项目与传输配置](SDK_METHOD_COMPATIBILITY.md#从同一项目读取-chat-历史)。
默认头改变导致中断时，先恢复原项目环境，再按原记录核对。不要拼接两次调用的未核实页。

用 `stored_turn` 或 `storedTurn` 恢复整轮时，传入保留字段存在性的原请求。
使用请求构造器时，保存构造后实际发送的 `messages`。独立包 [73d5328861a9](evidence/serve-chat-stored-turn-wire-20261221/README.md)
和同版 Python SDK 助手先核对原件，再生成续答消息。保留 `tool_calls` 的缺省、null 和空数组差别，
推理字段的空别名也须与原件一致。发送历史语音时只保留音频 ID。

如果原请求中已找不到 `messages` 和 `prompt`，请传入事先保存的 `expected_history_id` 或 `expectedHistoryId`。
只有完成 ID 或消息数量时，整轮恢复会在首次 GET 前停止。可单独查看详情和消息页，先核实归属再处理工具。
同一输入可能生成不同答案，建议总是同时保存创建时的历史标识。

检查正文时也要保留显式空值。
例如旧式 `{"role":"function","name":"read","content":null}` 明确返回空结果，去掉 `content` 会丢失必填字段。
[独立包 5bad7f73ba83](evidence/serve-chat-stored-presence-20261220/README.md) 会在发出 GET 前拒绝这类缺失。
遇到错误应找回原始请求和历史标识。不得猜测补值、重发请求或执行尚未核对的工具。

独立包 `9dadaf19ed9e` 的 [Chat 历史引用](evidence/serve-chat-citation-history-20261218/README.md)按整包预算校验。生成结果仍限每条消息 4,096 条引用。Node 发送前也计入对象键、预检外层和恢复标记。请求总计最多 65,536 个 JSON 键和值。

独立包 `ffe175d965f1` 的 [Chat 元数据写入查回](evidence/serve-sdk-chat-receipts-20261218/README.md)复用普通 Chat 读取规则，检查每个选择项、消息、工具调用、结束原因和用量，并保留原回复顺序。保留完整解包目录。协议错误时原写入可能已生效，保留原键核对目标，不自动补写。

独立包 `ade4bd532cc4` 的 [会话追加查回](evidence/serve-sdk-reference-receipts-20261218/README.md)核对引用条目的必填字段、消息、媒体与工具结果。ID 相同但回包残缺时，Python 和 Node 均报告协议错误。首次写入可能已生效。保留原键并检查会话状态，不自动补写。

独立包 `5cd82af47d1f` 的 [Responses 查询、后台取消、会话和 Chat 元数据查回](evidence/serve-sdk-replay-redirects-20261218/README.md)遇到 HTTP 重定向时在首次响应后停止。同版仓库的 Evals 写入查回也有这项保护。直接配置最终服务地址。不要在 Node 的 `fetchOptions` 中覆盖请求方法、正文、请求头和取消信号。取消中断后先按原 ID 读取状态。

独立包 `b428eaac668c` 对 [Responses 查回、读取和后台取消](evidence/serve-response-control-targets-20261218/README.md)检查 SDK 的隐式查询参数。Python 还会核对 HTTP 客户端给会话和 Chat 写入查回附加的参数。服务地址可含网关路径前缀。省略基础地址中的查询串和片段、SDK 默认查询和 Python HTTP 客户端的默认 `params`。读取需要的额外字段时用 `retrieval_include` 或 `retrievalInclude`。

独立包 `8965e0303fce` 在[查回会话和 Chat 写入](evidence/serve-client-control-receipts-20261218/README.md)前拦截 SDK 附加的查询参数。Python 客户端还会校验能力、配置、预检和取消确认的正文长度。可使用带前缀的服务地址。基础地址不要带查询串或片段，也不要给 SDK 设置默认查询参数。传入原写入的完整目标、键和正文。

收到 `409 stored_chat_history_changed` 时停止读取，保留原标识，核对记录的归属。不要去掉条件重新取页或分派工具。可查[首次读取与元数据冲突](evidence/serve-stored-write-matrix-20261218/README.md)。

独立包 `bbd385eaf801` 可[按原条件查回 Chat 元数据写入](evidence/serve-chat-metadata-readback-20261217/README.md)。Python 和 Node 保留完整查询串，默认 Chat 读取也核对可见的响应长度。查回时使用原始 POST 目标、原键和原始元数据。查询串的百分号编码也要保留。409 或断线时禁止去掉条件重试。

独立包 `0e46c62c7934` 提供 Python `with_history_id=True` 和 Node `withHistoryId: true`，按需返回回答和历史标识。[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。检查 `/v1/capabilities` 中的 `stored_chat.history.create` 和 `keyed_replay`。保存 `X-Q4T-Chat-History`，从首次读取起传 `q4t_history_id`。SSE 响应头只标识拟保存的记录，收到成功终态和 EOF 或核对查回结果后再使用回答。代理需透传该响应头，跨域时在允许的来源下显式暴露它。

下面两段分别演示同一流程。先保存原始 `store=true` 请求和唯一幂等键，`caps` 为已核对的服务能力。把返回的 ID 和历史标识一起存入业务记录。

```python
saved = api.create_stored_completion(
    request, key=key, capabilities=caps, with_history_id=True)
turn = api.stored_turn(saved["completion"].id, request,
                       expected_history_id=saved["history_id"])
```

```js
const saved = await api.createStoredCompletion(request, {
  key, capabilities: caps, withHistoryId: true,
});
const turn = await api.storedTurn(saved.completion.id, request, {
  expectedHistoryId: saved.historyId,
});
```

需要按键查回时分别使用 `recover_stored_completion` 和 `recoverStoredCompletion`。可用同一开关取得历史标识。已知可信标识时再传 `expected_history_id` 或 `expectedHistoryId`。未收到标识、标识不匹配或流不完整时不能据此重发创建。默认不启用新返回格式。使用 rev794 的主备包时，仍须为每轮生成使用唯一完成 ID。

[Python SDK 同步和异步助手](evidence/serve-sdk-stored-turn-20261217/README.md)支持 `restore_stored_turn` 和 `restore_stored_turn_async`。详情、消息页和缩页重试共用时间预算，核对原始输入后才返回回答。异步入口需 Python 3.11 及以上。同步入口在分块之间及返回前检查预算，无法抢占忽略超时的底层传输。这两个入口随仓库源码交付，依赖服务端历史标识。独立包 `467bd399f2b6` 保持不变。使用 rev794 时，仍须使用唯一完成 ID。

独立包 `467bd399f2b6` 在恢复整轮 Chat 时[核对调用方保存的原始输入](evidence/serve-stored-turn-inputs-20261217/README.md)。首次读取前发生同名重建时，能识别不同的提问、工具调用及结果。请传入实际发送的 `messages` 或原始字符串 `prompt`，客户端会在读取前留存副本并推导消息数。显式条数冲突会在发出 GET 前失败。缺少这两项时无法核对原始输入。输入相同的两次生成仍需用已保存的历史标识区分。组合读取依赖新版服务。使用 rev794 时，继续使用唯一完成 ID。

独立包 `a83d51109b99` 的 Python `stored_turn` 和 Node `storedTurn` 可一次读取匹配的回答与输入。
原请求须启用 `store`。两种调用都会先读取详情，再把详情标识带到每一页，共用一次读取时限。
若此前已经确认目标，请把保存的标识作为 `expected_history_id` 或 `expectedHistoryId` 传入。
未提供标识时，首次读取只能确定当时的记录。旧记录没有标识时组合读取会失败。

```python
turn = api.stored_turn(completion_id, request, expected_count=len(request["messages"]))
answer, inputs, tag = turn["completion"], turn["messages"], turn["history_id"]
```

```js
const { completion, messages, historyId } = await api.storedTurn(
  completionId, request, { expectedCount: request.messages.length },
);
```

先核对 `/v1/capabilities` 的 `stored_chat.history`。详情 GET 返回 `X-Q4T-Chat-History`，在后续各页、详情、元数据 POST 和 DELETE 的查询串中带上 `q4t_history_id`。代理必须透传条件和响应头。收到 `409 stored_chat_history_changed` 时丢弃部分结果并核实目标，不要去掉条件自动重发。该条件只区分记录，无法识别同一记录的元数据版本。未带条件的首次请求仍按当前 ID 执行。[实机回包及 SDK 对照](evidence/serve-chat-history-guard-20261217/README.md)

自定义传输需保留正确的响应长度。发现字节数不符时，读取端会中止整段恢复。请先核对传输层是否改变了正文或丢失了部分响应。

只要允许删除后复用完成 ID，请使用 `require_history_id=True` 或 `requireHistoryId: true`。严格模式要求每一页都有 `X-Q4T-Chat-History`，缺少标识的旧记录也会被拒绝。默认允许全程无标识的旧服务，发现标识变化、出现、丢失或重复都会中止。恢复失败时丢弃已读部分，核实目标记录后从头读取。不要把两次历史中的工具调用和结果拼在一起。

参数不是可执行对象时，可保留带 ID 的原始调用，用错误结果关闭这一轮。不要调用工具。无 ID 的旧历史中，参数字符串必须能按原生规则解析为对象。这一区分也适用于跨页恢复。[边界和反例](evidence/serve-chat-argument-budgets-20261216/README.md)

恢复时核对音频格式与跨页数量、文件来源、内联编码和缓存标记。文件授权及解码仍由服务端负责。

整段历史合计最多 8 个图片或视频项。视频按原始分段计数，帧必须内联。音频另计。读取器只检查图片地址和编码，不访问外部图片。

使用[当前独立包](evidence/serve-sdk-beta-recovery-20261219/README.md)或对应源码。以下示例中 api 是已配置的 ChatClient，原请求以 store=true 保存了六条输入。实际调用请传自己的消息数。没有可靠计数时省略该参数。

```python
messages = api.stored_messages(completion_id, page_size=3, expected_count=6)
```

```js
const messages = await api.storedMessages(completionId, {
  pageSize: 3, expectedCount: 6,
});
```

已有原始 JSON 分页时，按升序交给 Python 的 `restore_stored_messages(completion_id, pages, expected_count=6)` 或 Node 的 `restoreStoredMessages(completionId, pages, { expectedCount: 6 })`。使用从头开始的完整 q4t 消息页，保留原始数值精度。只返回输入消息，不会补入这次生成的答案、调用工具或自动提交新请求。续聊时由应用核实并按需追加已生成的回答及后续消息，重新指定所需请求选项。旧任务继续按原账本恢复。

在线读取按升序分页，共用一个网络时限，每页 1 至 100 条。最多还原 4,096 条，累计限 32 MiB，Node 单次 GET 另限 8 MiB。发起新请求时仍适用原请求大小限制。两端按记录 ID 和序号核对行标识，检查内容投影和跨页工具结果。发现异常不会返回部分历史。若服务恰在合法前缀上提前报告结束，只有提供独立的原始消息数才能查出少行。消息标识不能证明内容可信，媒体和文件引用仍需有效授权。

如需在收到明确的分页内存拒绝时自动减小每页条数，可启用[缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)。默认关闭。

```python
messages = api.stored_messages(completion_id, expected_count=6, shrink_on_pressure=True)
```

```js
const messages = await api.storedMessages(completionId, {
  expectedCount: 6, shrinkOnPressure: true, signal,
});
```

缩页沿用最后核验的游标、总时限和剩余字节额度。页长永不回升，整段最多缩小五次。只有完整的 `503 chat_page_memory_exhausted` 可以触发此行为。若服务禁止重试、要求等待或只剩一条，客户端会直接报告错误。原始消息数未知时省略计数参数。

读取时收到 `503 chat_page_memory_exhausted` 表示当前页展开余量不足。保留原始 completion_id，待余量恢复后再调用读取入口。可缩小每页条数。若是 `object_reply_memory_exhausted`，存储帧可能在分页前就已超过可用余量。两种情况都不要重发原 Chat 或工具操作。见[实机续聊及中断回放](evidence/serve-chat-page-memory-20261216/README.md)。[rev792 主备包](evidence/serve-storage-guard-release-20261216/README.md)均按展开后的页面预留余量，rev790 尚未包含此检查。

## Chat 工具回填前的 ID 和名称检查

Python 和 Node 现按原生历史规则检查调用 ID、现代函数名、自定义工具名和旧式函数名。旧版会放行无法回填的调用。新版在工具执行前整批拒绝，错误反馈和恢复也不能绕过检查。

现代调用 ID 和现代函数名各限 256 个 UTF-8 字节。函数名可用中文和点号，不能含 ASCII 控制符、DEL 或尖括号。旧式函数和自定义工具名只接受 1 至 64 个 ASCII 字母、数字、下划线或连字符。不要截断、替换或重新生成标识。若已有调用日志因此变为 `RECORDS_INVALID`，先向业务端核对工具执行状态，避免重新派发。 [独立包与原生对照](evidence/serve-chat-tool-identity-20261216/README.md)

## 工具调用前的用量核对

[独立客户端](evidence/serve-chat-detail-20261215/README.md)在读取 Chat JSON、SSE 和恢复原始回包时检查用量明细。可省略明细，提供时须为对象。文本、图像和缓存写入等计数须为非负整数，各自不超过对应总量。计数超过 2⁵³−1 或数字仅因浮点舍入看似整数时拒绝。用量记录损坏时不要执行工具或自动补交请求。保留原始报文和日志供核对。

## 推理字段、思考预算和预测用量

Python 的 `ChatClient.complete` 与 Node 的 `ChatClient.chat` 会逐个核对候选。设置 `include_reasoning=false` 后不接受返回推理文本。显式指定 `reasoning_field` 时，如有推理内容，字段名必须一致。未指定时兼容原有两个名称。这些检查发生在完整响应交付前，无法撤回已写到原始报文记录器的数据。

返回用量时，`thinking_token_budget` 须与回包预算上限一致。零是明确的上限，省略或 null 表示没有预算。仅在非空 `prediction` 对象下接受成对的预测计数，计数可以为零。输入审核直接拦截时没有生成用量。输出审核拦截仍保留已发生的用量。流式请求如需核对计数，请开启 `stream_options.include_usage`。

离线读取时，Python 可在解析原始响应后调用 `validate_output_receipts(request, result)`。工具选择、身份和候选数仍须分别核对。优先通过高层客户端使用。rev784 的随包客户端尚未包含这项校验。

## 候选概率和工具恢复

需要概率时设 `logprobs: true`，需要备选 token 时再设 `top_logprobs`，范围为 0 至 20。Python、Node 的高层客户端会逐个核对正文与拒答的概率、备选数上限和请求开关。工具日志恢复同样要求匹配，任何一个候选冲突都不能继续执行工具。只调用 Python 的 `read_json` 或 `read_sse` 时，请保留原请求并在选择候选前调用 `validate_logprobs_receipt(request, result)`。原始 token 字节可能跨越显示边界。[回放和升级记录](evidence/serve-chat-logprobs-binding-20261215/README.md)

## 语音与工具回填

使用 Python `ChatClient.complete` 或 Node `ChatClient.chat` 请求语音时，请在 `modalities` 列出所需模式并提供 `audio` 选项。请求文字和语音时，各候选的转写应与正文或拒答一致。只请求语音时，带音频的助手消息应有 `content: null`。纯工具回合可以没有语音。收到协议错误时请保留原始请求和回包，先核对结果，不自动执行或重发。

分开解析已保存报文时，Python 可在 `read_json` 或 `read_sse` 后调用 `validate_audio_receipt(request, result)`，再选择候选。只有拿到原请求才能确认用户选择了语音。[回包对照与工具恢复](evidence/serve-chat-audio-binding-20261215/README.md)

## 请求和客户端等待时间

Chat 与预检请求可以省略 `request_timeout_ms`。提供时须为 1 至 10,800,000 的整数毫秒值，不能用 `null`、布尔值或字符串。Python 和 Node 请求构造器默认写入 120,000。流式选项与取消凭据在预检和正式发送前执行相同检查。恢复旧工具日志时会复核保存的请求参数，不会因请求已经结束而自动重发。

Python `ChatClient.complete` 为网络交互预留 10 秒，未给请求预算时使用 120 秒加这段余量。显式设置更短的 `timeout`（秒）会提前截止。预检最多等待 30 秒。Node `timeoutMs` 独立控制整次调用，默认仍为 120,000 毫秒。两个客户端允许显式设置最多 10,810 秒网络等待。若要等待长请求，在发起调用前分别配置请求预算和客户端上限。rev782 随包 Python 仍限 20 分钟，随包 Node 可能发出错误参数。[边界与回放](evidence/serve-chat-deadline-20261214/README.md)

执行工具建议使用新版源码的 Python `ChatClient.complete` 或 Node `ChatClient.chat`。rev782 包内客户端可能接受与工具选择冲突的回包。使用 `read_json`、`read_sse`、`parseJsonWire` 或 `parseSseWire` 直接解析时，须另存发送时的请求，再调用 `validate_tool_selection(request, result)` 或 `validateToolSelection(request, result)`。随后对选中的候选使用业务方提供的工具及参数校验器。[工具选择与历史记录复核](evidence/serve-chat-selection-20261214/README.md)

Thor 在 rev754 的主包和独立回退包中都验证了 Chat 工具回填。客户端从助手消息的 `tool_calls` 取得调用 ID 和参数，执行已注册的工具，随后把助手原消息和带同一 `tool_call_id` 的 `role: "tool"` 结果放进下一次请求。流式调用应等到完整终态和 EOF 再执行工具。两份发行包均实际调用项目录音工具，从回填的录音答出“交易”。两次独立的限预算流式请求也收到了完整终态。[发行与回退](evidence/serve-chat-usage-contract-20261211/issued.json) · [真实请求与用量](evidence/serve-chat-usage-contract-20261211/managed.json) · [各版 SDK 接入说明](SDK_METHOD_COMPATIBILITY.md)

## Python 多候选日志的写入与恢复

使用 Python 保存多候选工具对话时，先落盘请求、原始响应和完整响应记录。应用按业务决定一个候选，在持有日志写锁期间先保存选择，再处理该候选。下面的 `reply` 是 `ChatClient.complete` 返回的完整多候选结果，`wire` 是同一轮按顺序保存的完整响应字节，`index` 是明确选择的零基索引。

```python
from tool_recovery import choice_receipt, save_receipt

save_receipt(directory / f"round-{turn:02d}-choice.json",
             choice_receipt(reply, wire, index))
selected = reply.select(index)
```

每轮只能写入一次选择。写入失败时停止该轮处理。若中断发生在选择之前，`inspect_recovery` 返回 `CHOICE_REQUIRED` 和候选总数，保留上一轮历史。随后由原应用核对并持久化选择。没有选择时不能生成计划，工具已启动且结果不明时也不能重试。单候选保持原有流程。[多候选恢复记录](evidence/serve-chat-choice-recovery-20261214/README.md)

## Python 在派发前拒绝整批工具

适用于持有写锁、已保存完整请求、提交记录、原始响应和解析结果的应用。
本轮还没有执行计划，也没有启动任何调用时，才能走这个分支。先按业务审核整批，
为每个调用 ID 准备一项 `errors` 反馈。旧式函数用名称作键。
单候选使用 `selected = reply` 和 `index = None`。多候选先按上节保存选择。
需要反馈损坏的参数时，解析和选择均传 `preserve_tool_arguments=True`。

```python
from chat_client import append_tool_errors
from tool_recovery import rejection_receipt, save_receipt

prefix = f"round-{turn:02d}-"
request_wire = (directory / (prefix + "request.json")).read_bytes()
wire = (directory / (prefix + "wire.bin")).read_bytes()
decision = rejection_receipt(request_wire, wire, errors, index=index)
save_receipt(directory / (prefix + "plan.json"), decision)
history = append_tool_errors(history, selected, decision["errors"])
save_receipt(directory / (prefix + "history.json"), history)
```

拒绝和执行共用一个只能新建的计划文件。保存失败立即停止，不能切换到执行分支。
摘要用于核对原件和误改，目录和写入方仍须可信。未写成的拒绝不能单凭历史推断。
保留原目录及配套的客户端源码，停止写入后按[中断对账说明](SDK_METHOD_COMPATIBILITY.md#项目工具中断后逐项对账)检查。
示例程序不会替应用做拒绝决定。已启动的工具即使报错也要按实际结果记账。

## Node 客户端保存 Chat 原始响应

源码客户端的 `api.chat(request, { signal, sink })` 会按接收顺序把字节交给可选的 `sink`。每次调用收到独立的 `Buffer`，可以保存、修改或转移其所有权。客户端核对 SDK 解析结果、工具参数和 SSE 终态时使用原始字节。完整响应上限为 8 MiB，异步写入变慢时同一上限仍覆盖 SDK 读取。 [客户端实现](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/examples/js/chat_client.mjs)

调用方取消或达到 `timeoutMs` 时，本次调用会拒绝，即使 `sink` 或自定义 Fetch 仍在等待。异常的 `capture` 保留已经读取的原始前缀和 `transport_eof`，客户端不会重试生成。回调自身已发起的文件或网络写入由应用收尾。只从成功返回的完整响应提取和执行工具。 [合同与失败反例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/examples/js/test_chat_client.mjs)

Node SDK 7.47.0 与 6.34.0 各通过 8 项定向合同。每版经本机 HTTP 回放 8 次，使用 rev754 两个受管服务已经保存的工具 JSON 与 SSE 原文，逐字核对 `read_project_audio` 调用及回答。源码客户端可单独使用。此项已随后续版本交付。 [原始回包与摘要](evidence/serve-chat-usage-contract-20261211/managed.json)

## 2026 年 11 月 2 至 3 日的开发与验收记录

当时默认 a3fd64a3/49c7c631，已交付[SRV-05a字段/隐藏](SERVE_STAGE_B2A_RESULT_2026-11-03.md)
和[SRV-05b真实预算](SERVE_THINKING_HTTP_RESULT_2026-11-03.md)。项目客户端
`make_request(..., thinking_token_budget=16)`设置预算，None省略；OpenAI
Python SDK通过`extra_body={"thinking_token_budget": 16}`传入。JSON直连
可使用同名顶层字段。usage校验reasoning_tokens=consumed+forced，
强制原生边界最多14 token且占总输出额度；隐藏不减少计量。
`make_request(..., stop=["END"])`设置停止串，OpenAI Python SDK直接使用
`stop`参数。最多4串，每串256 UTF-8字节，None省略、[]禁用；active stop
不能与严格输出/state cache组合。匹配含隐藏推理，截断工具仍错误；
见[文本停止交付](SERVE_TEXT_STOP_RESULT_2026-11-03.md)。
以下旧默认和验收数字仅属历史开发快照。

后续有界业务验收已通过，见[结果与证据](CHAT_BUSINESS_ACCEPTANCE_2026-11-02.md)。
830694ce现已成为默认程序，两head安装健康通过、GPU已释放，见
[交付与回退](CHAT_DELIVERY_2026-11-02.md)。客户端22项、恢复13项及
真实工具往返已验证；以下“未执行”等时态保留此前开发快照。

后续更新：当前代码已增加能力查询门、持久日志与只读恢复判定；
客户端合同增至22项，全部未执行。当前demo需要提供capabilities接口
的新候选；本页以下19项与354b20ae为初版开发记录，最新接入/验证
命令以[聊天接入准备](CHAT_INTEGRATION_PREP_2026-11-02.md)为准。

## 范围与状态

2026-11-02 用户要求 vLLM 工作期间安排其他开发、不测试。本阶段选择
标准 messages agent 接入，基于396a401的待验收输出协议；不改推理引擎、
聊天模板、部署程序或业务服务。只进行源码开发及Python语法编译，
不执行CPU测试、模拟HTTP、真实HTTP、模型加载或自动CI。

冻结范围：标准库客户端统一读取非流式与SSE；完整重组正文、推理、
按index排列的工具调用；只有finish、usage、DONE及EOF完整才交出响应。
工具参数在应用执行前全部解码并交给显式注册的校验器；完整assistant
消息与tool_call_id结果回填到下一轮历史。提供有界只读lookup示例与
离线合同用例，待设备有可用窗口后统一验收。

不增加强制工具选择、约束解码、通用JSON Schema验证、工具自动重试、
多agent调度或SDK全兼容声明。既有raw缓存示例和冻结验收入口不改写。

当前状态：实现与19项离线合同用例已准备，仅Python语法编译完成，
**所有运行检查未执行**。编译不等于协议或业务通过。服务端候选仍为
本阶段的354b20ae；后续[工具历史关联](CHAT_TOOL_HISTORY_2026-11-02.md)
候选b4f04236包含该输出协议。两者均待验收，默认0c5ab1de/sidecar
e6fdd13b不变。

## 接口与职责

普通和已存 Chat 的完整响应可读 `metadata` 业务标签，多选择结果也保留标签。在 Python 中，缺失或显式为空的标签都返回 `None`；Node 保留缺失和 `null` 的区别。新写入的工具日志使用 v3，恢复时还会核对标签。[原件与恢复合同](evidence/serve-task-source-upgrade-20261214/README.md)

完整响应可读 `created`（Unix 秒）和 `service_tier`（实际采用的服务档位）。例如请求带 `priority` 时，回包仍可能给出 `default`。多选择结果和 Python 的 `select(i)` 都保留这些值；流式响应有多个不同的非空档位时，客户端报告协议错误。没有档位的旧回包在 Python 中得到 `None`，在 Node 中保持字段缺失。v2 回执校验创建时间和服务档位，v1 按当时写出的字段恢复。[客户端与旧任务验收](evidence/serve-chat-envelope-20261214/README.md)

Chat 返回音频时，Python 和 Node 的完整响应均可从 `message.audio` 读取 Base64 数据、转写、ID 和有效期。使用 `append_final` 或 `appendFinal` 续写会话，客户端会把音频投影为 `{"id": "audio_…"}`，已接收的完整响应仍可保存或播放。流式响应在结束标记和用量均到齐后才返回。[实机音频回放](evidence/serve-chat-audio-readers-20261207/summary.json)

[chat_client.py](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/examples/chat_client.py)只用Python标准库，要求
Python 3.11或更新版本。面向本项目的单choice、greedy、解析messages
协议；不是通用OpenAI SDK，也不直接适配当前vLLM业务端点。

| 接口 | 行为 |
|---|---|
| `make_request(messages, tools, ...)` | 深拷贝完整历史和工具定义；每次生成新的request_id/cancel_token；可显式复用session_id |
| `ChatClient.capabilities(...)` | 显式GET并检查能力/模型，可固定协议与模板摘要；失败不自动降级或生成 |
| `ChatClient(base_url).complete(body)` | 一次HTTP POST，支持origin或`/v1`地址；返回统一Completion；不自动重试或跟随重定向 |
| `read_sse` / `read_json` | 可独立消费响应；保留content、reasoning_content、JSON字符串arguments及usage |
| `prepare_tool_calls(completion, validators)` | 按名称白名单解码和校验整个调用批次；返回执行计划，不执行工具 |
| `append_tool_results(history, completion, results)` | 按调用 ID 回填字符串或一组有序的 `type=text` 段。按需开启[原生简写](SDK_METHOD_COMPATIBILITY.md#chat-工具结果的原生文本简写)。旧式函数按名称回填字符串或显式 `None`。每个调用恰好一个结果 |
| `append_tool_errors(history, completion, errors)` | 把应用提供的逐调用反馈写入历史，保留助手原始参数字符串与关联 ID |
| `append_final(history, completion)` | 仅stop且没有工具调用时追加最终回答；length保留在响应里但不自动提交 |
| `ChatClient.cancel(body)` | 显式使用原请求凭据发送取消；202仅表示接受取消请求 |

源码客户端支持向模型反馈错误参数。Python 可对 `complete`、`read_json` 或
`read_sse` 显式传 `preserve_tool_arguments=True`，多选结果选取该错误分支时也传给
`select`。Node 对 `chat`、`parseJsonWire` 或 `parseSseWire` 使用
`{preserveToolArguments: true}`，随后调用 `appendToolErrors`。两种语言都要求已完整结束的工具回合和逐项对应的结果。业务执行仍须经 `prepare_tool_calls` 或 `prepareToolCalls` 校验整批。磁盘恢复读取器会核对已完成的分段文本和旧式空结果，只有启动回执的调用仍需人工核实。[客户端和原始业务回放](evidence/serve-chat-tool-history-20261214/README.md)

工具定义仍由应用提供。默认输出JSON解析拒绝重复键、NaN/Infinity、数组型
arguments及无效UTF-8；工具参数保留精确数值，arguments 原文可读。执行计划和启动回执也保留十进制精度，恢复时按 JSON 类型核对参数。[数值与恢复验收](evidence/serve-chat-journal-numbers-20261214/README.md)
工具参数的业务校验由注册的纯validator负责：成功返回None，失败抛
异常，布尔返回值不当作通过。不把服务器的类型转换当作
完整schema保证。客户端不执行模型生成的shell、模块名或网络地址。

SSE支持CRLF/LF、注释、多个data行，以及按index交错到来的函数名称/
arguments片段。工具id须在首个片段给出，后续不能改变；同一响应id、
model和choice index必须一致。请求 `stream_options.include_usage=true` 时要求独立 usage 尾帧；任何错误、重复
终态、缺失DONE、DONE之后的数据或EOF前断开均失败。重开磁盘日志时按当时保存的请求判断用量是否必需。不提供提前执行
工具的增量回调；`sink`只用于保存原始响应字节。

响应默认最多32MiB，单个SSE事件8MiB，最多128次工具调用；超过即失败。
请求最多16MiB。Python 在解析地址、建立连接、TLS 和读取响应时共用同一网络截止时间。
客户端无法抢占正在执行的回调。应用还需限制业务总时长和工具执行时间。
客户端不会自动重试或断点续跑，也不保证工具副作用的事务性。

历史辅助函数返回新列表，完整保留assistant reasoning_content和
function.arguments原文，不把推理重复拼入content。模板重新渲染仍可能
改变分词前缀；复用session_id不是缓存命中保证，按usage观察实际结果。

## 只读工具往返示例

新任务可从[工具仓源码](SDK_METHOD_COMPATIBILITY.md#工具仓源码客户端)运行。
该检出支持 `python3 -IB tools/examples/agent_tools_demo.py --help`。
下面的 `-B` 写法也可在原引擎检出使用。演示只读固定样例，按真实资料查询时选择
`project_query.py`。命令行使用获准的本机免密入口。需鉴权的项目查询请传入已配置的客户端。

[agent_tools_demo.py](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/examples/agent_tools_demo.py)演示应用如何
显式校验并执行本地只读lookup，再把`{"code":"831907"}`作为工具结果
提交给模型。默认最多4次生成请求、8次工具调用；正常任务为工具请求
加最终回答两轮。每轮默认512输出tokens，可用`--max-tokens`选择
1～512（统一验收固定256），120秒服务端截止。没有后续请求
预算时不执行本轮工具，length/解析失败/HTTP错误均停止。

工具注册、参数校验与读取RECORDS在示例里清晰分开；批次内任一未知
函数或非法参数，会在整个执行计划交出前拒绝。业务工具需要由应用
实现授权、幂等与副作用恢复；本例只有进程内字典读取。

以下命令会真实发送模型请求。先在业务空闲窗口启动已交付服务，
让完整验证阶段持有共享GPU锁，并把地址改为该服务端点。
脚本不会自行启动服务。

```bash
python3 -B tools/examples/agent_tools_demo.py \
  --base-url http://127.0.0.1:18096/v1 \
  --directory .q4t-work/agent-tool-demo-01
```

地址必填，不默认指向当前8000业务端口；脚本不启动、停止或替换服务。
用`--thinking`保留思考往返，`--no-stream`选非流式。服务显式启用私有
会话缓存时可加`--session-cache`，脚本生成一次session_id并跨轮复用；
没有启用服务缓存时不要加此参数。模型名可用`--model`显式指定。

输出目录必须是`.q4t-work`内的新目录，已有目录拒绝重跑。目录权限
显式0700、文件0600；每轮请求包含取消凭据，应按私有会话材料保存。
在字节限额内保留生成响应原始字节、完整响应对象、调用计划、每个
工具开始/结果记录及完整历史；HTTP错误保留最多64KiB错误正文。
仅最终任务完成写completed.json。失败保留failed.json及已有现场，
不自动重新执行已经开始的请求或工具。历史文件不是自动恢复入口。

## 待执行验证与边界

[test_chat_client.py](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/examples/test_chat_client.py)提供19项离线
合同定义，接入公共host CTest的`q4t_agent_tool_client_contracts`。
覆盖实际报文字段的SSE/JSON一致性、交错分片、UTF-8、结束顺序、EOF
异常、限额、参数与大整数、历史不变、请求凭据、显式取消、只读工具
往返及失败不执行工具；HTTP部分使用内存响应/替身，禁止真实网络。

当前没有执行该脚本、CTest、模拟HTTP、客户端示例或真实模型请求；
也没有重新配置CMake，以免触发其中的进程能力探测。只对三个Python
文件调用`compile(source, filename, "exec")`，不导入或执行其内容。
构建/源码身份记录见[开发证据](evidence/agent-tool-client-20261102/README.md)。

后续先执行离线合同，再安排真实客户端工具往返；与服务端协议验收
共同协调业务空闲窗口、共享GPU锁和有界预算。原服务端21生成/10负例/
3启动计划保留，本轮不自动扩大或执行该计划。两项开发快照均未部署，
未宣称工具成功率、模型质量、缓存收益或性能验收通过。
