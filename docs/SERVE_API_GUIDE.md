# Chat、Responses 与原生 API

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

[项目首页](../README.md) · [文档导航](README.md) · [设备登记](STATUS.md#当前实际默认) · [版本与限制](DELIVERY_QUEUE_2026-12-12.md)

命令从仓库根目录运行。示例涉及本机路径时，先检查对应的模型、密钥或发行包是否可用。
开发验证由[同一 GPU 租约](../AGENTS.md#硬性约定)覆盖整个阶段。历史回执只证明对应版本与场景。

[Chat 提示缓存](#chat-提示缓存) · [工具和多模态](#工具推理与多模态输入) ·
[Completions 与模型](#原生-completions-与模型目录) · [音频与实时会话](SERVE_AUDIO.md) · [SDK 组合](SDK_METHOD_COMPATIBILITY.md)

## 生成、会话与请求参数

[会话追加回执](evidence/serve-recovered-item-identity-20261217/README.md)按原始查询核对调用方、审批、工具结果与可见附件。查回报协议错误时保留操作记录，禁止据此重复写入或执行工具。仅提供引用时须由服务端确认历史内容。

首次写入前保存原始目标、正文及操作键。确认丢失时可用 [recover_stored_write 或 recoverStoredWrite](evidence/serve-stored-write-client-20261217/README.md) 一次查回会话写入或已存 Chat 元数据更新。需要最新状态时另做 GET。

当前源码读取[密集对象](evidence/serve-dense-object-reply-20261217/README.md)时，即使只查会话元数据，也可能因完整历史展开空间不足而返回 `503 object_reply_memory_exhausted`。请等待余量恢复后再查询。写入在入队前因同一原因拒绝会返回 `503 object_write_memory_exhausted`。若收到 `object_commit_unknown`，先核对持久状态或原操作键，避免重复追加。

当前源码会在解析前核对[密集 JSON 的内存余量](evidence/serve-dense-json-admission-20261217/README.md)。即使正文小于 64 KiB，大量短分段或数字也可能触发 `503 body_capacity_exhausted`。请先降低并发或等余量恢复。已有创建请求的结果不明时，保留原操作键，先只查询。

[注册音色](evidence/serve-voice-delivery-20261119/README.md)已进入默认：
真实授权与样本核验、Speech/Chat输出、历史、客户隔离与撤销，并验证
原生入口及整包恢复。已有音色可[仅启用Base合成](evidence/serve-voice-consumer-business-20261119/README.md)，
沿用原对象存储和客户ID，不要求注册用ASR/VAD/speaker；新登记需启用
这些后端。[参考音频 ICL 与实时转录](evidence/serve-icl-realtime-delivery-20261119/README.md)
已有发行记录，语音听感与相似度仍待人工验收。

独立 Guardian 与原生服务入口已完成[有界验收交付](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)：
默认包无需nginx/systemd即可提供Bearer鉴权、JSON/SSE及模型/控制器/
入口恢复；辅助监控故障保留健康业务，恢复预算和停止意图持久化。
原生恢复151项不同CPU与3启动/18Chat真实短验通过，nginx仅可选前置。
后续[原生TLS/浏览器交付](SERVE_NATIVE_ACCESS_2026-11-08.md)新增
71项不同CPU及1启动/6Chat；支持IPv4/IPv6、证书轮换、mTLS与CORS。
本机托管入口为 `build/q4t service`，状态目录为 `build/service-native-state`。
`build/q4t serve` 直接运行模型。[原生生命周期](SERVE_NATIVE_LIFECYCLE_2026-11-09.md)
提供容量配置、check/status/reload/stop 与持久发布/续接/旧代回退。
默认程序、包和元数据由发布事务共同选择；开发构建使用独立
`.q4t-work/` 目录，避免覆盖已管理的 `build/q4t`。Python控制面依赖仍保留，
长稳由用户实跑；其余兼容/恢复任务持续按总计划推进，旧包可回退。

当前默认程序（身份见[STATUS](STATUS.md)）已包含工具/推理输出解析、JSON/SSE、带ID工具
历史、按序system/developer、参与者name及refusal回填和
`/v1/capabilities`能力/模板身份查询。消息profile为
`qwen3.8-openai-v4`，无需人为补充user消息；实现与真实SDK验收见
[消息输入交付](SERVE_CHAT_INPUT_2026-11-08.md)。完整OpenAI协议
的剩余任务继续按总计划实现。

Responses 的 `truncation:auto` 已接入实际模板、分词与容量规划，
保留当前任务和工具调用组，持久历史保持完整；前台 JSON/SSE、后台
及真实文档工具闭环已验，见[实现与交付](SERVE_RESPONSES_ADVANCED_2026-11-09.md)。
`reasoning.summary` 的 concise/detailed/auto 已由本机模型独立生成真实摘要，
提供 summary item/SSE、持久回放与后台执行；共用剩余输出预算和取消，
额外模型输入/输出计入 usage/TPM，外部请求只计一次 RPM。没有实际推理
时不伪造摘要。认证加密状态已交付；实际压缩/compact 的业务已验，
发布身份及后续 Prompt/缓存/策略任务继续以该计划和 STATUS 为准。
本地版本化 Prompt 已通过针对性 CPU 和真实业务并交付；客户端可通过
`prompt:{id,version,variables}`引用，省略版本时在请求提交时固定当前默认。
原生注册接口与使用边界见上述计划，当前已交付默认身份以 STATUS 为准。

[标准生成参数](SERVE_SAMPLING_2026-11-08.md)已交付：temperature/
top_p、seed、presence/frequency penalty、logit_bias、n=1..128及真实
logprobs/top_logprobs；多choice共用请求/配额并逐项执行，JSON/SSE
可重组。Chat默认temperature=1，显式temperature=0且无附加采样约束
时保留greedy/MTP。采样使用目标logits的CPU实现，未作性能优化主张；
[prediction](SERVE_PREDICTION_2026-11-08.md)目标验证、回滚与
accepted/rejected usage已交付；其余接口与组合按总计划继续实现。
[Chat样式与流式合同](SERVE_CHAT_CONTRACT_PARITY_2026-11-16.md)已交付：
`reasoning_effort`支持none/minimal/low/medium/high/xhigh/max/null，缺省/null
为medium；none关闭原生thinking。`verbosity`的low/medium/high/null映射
实际提示，不承诺固定答案长度或计算量。流式delta默认带obfuscation，
可用`stream_options.include_obfuscation: false`关闭；padding不计token，
正文、工具参数及usage由客户端正常重组。
[标准输入归属合同](SERVE_INPUT_ATTRIBUTION_2026-11-16.md)已交付：Chat
`safety_identifier`支持string/null且限128个Unicode字符，只按客户端
作用域记录摘要，不改变鉴权或提示；`service_tier`返回实际执行的default。
Responses新请求省略/null推理级别为medium，旧queued任务恢复保留原有效
级别和归属；具体默认及回退身份以STATUS为准。


## 复用 Responses 助理历史

引用位置按每个 `output_text` 的 Unicode 码点计算。`中🌱` 的第二个字符占范围 `[1, 2)`。采样和候选 token 的字节均为 0 至 255 的整数，对数概率不大于 0。遇到 `400 invalid_request` 时按 `param` 定位原消息。旧消息可以读取，续聊前请核对并提交修正后的内容。参见[源码验收和示例](evidence/serve-history-text-metadata-20261217/README.md)。设备 rev792 尚无此项保护。

## 断线后找回已存 Chat 回答

历史含附件时使用[支持跨页核对的独立包](evidence/serve-chat-file-sources-20261217/README.md)。显式标有 `file` 和 `image_url` 的来源合计最多 32 个，使用原始消息计数。文件 ID 在下次使用时仍须通过服务端权限检查。

恢复带录音的历史时使用[已核验的独立包](evidence/serve-stored-audio-headers-20261217/README.md)。如果录音与声明的容器格式不符，客户端报 `ProtocolError`。此时请保留原始页排查，避免将残缺历史送入下一轮。

[项目查询示例](evidence/serve-project-turn-recovery-20261217/README.md)会在连续中断后保留已核对且信息更完整的工具事件。保留整个私有目录。单份 `received` 文件上限 1 MiB，替换时需为新旧两份留足空间。冲突时停止分派并核对原操作。旧任务可续接，无法补回过去未保存的片段。

如果在断线前已收到完整的 Chat SSE 事件，用[新客户端](evidence/serve-chat-prefix-recovery-20261217/README.md)查询时传入原始正文前缀 `received_sse` 或 `receivedSse`。客户端在返回完整回答前核对已收事件，末尾未分发的半个事件不计。省略参数时无法核对旧片段。校验失败时不要执行工具。已知 ID 可用原有 GET，按键查询需创建回执，设备 rev792 尚无此服务端能力。

[完整源码和独立包 `49b10851fe16`](evidence/serve-chat-diagnostic-prefix-20261221/README.md)支持核对带原生服务错误的已收前缀。首次错误仍会抛出。已收到完整选择时，按原键或已知 ID 显式查询，保留从开头起的连续原文，含错误及其可选结束标记。无完整选择时保留原文，省略前缀参数。再次报错、查回冲突或诊断后有额外生成时停止并对账。

需要跨进程恢复项目查询时，使用[完整源码的 ChatReleaseLookup](evidence/serve-chat-project-recovery-20261217/README.md)。首次运行用 `start`，重启后用相同操作目录、租户、入口和凭据调用 `resume`。收到 `UnresolvedRead` 或 409 时先核对进度，不创建新操作。

使用[独立包](evidence/serve-chat-receipt-client-20261217/README.md)时，首次发送调用 `create_stored_completion` 或 `createStoredCompletion`。未收到完成 ID 时，使用 `recover_stored_completion` 或 `recoverStoredCompletion`，传入同一租户的能力声明、原键和原请求。遇到 409 时保留未知，禁止自动创建。依赖支持创建回执的服务。设备 rev792 尚无此能力。

若已知完成 ID，可按同一租户 GET 原记录。希望在未收到 ID 时也能[按原键恢复](evidence/serve-chat-creation-receipt-20261217/README.md)，先确认代理透传且 `GET /v1/capabilities` 声明 `application_state.stored_chat_creation_receipt`。设备 rev792 不支持按键恢复。

首次发送前保存独立的 `Idempotency-Key` 和完整请求，设置 `store=true` 并关闭自动重试。断线后在同一租户用原键、原请求值和额外字段 `q4t_replay_only=true` 只查询。回执最长保留 24 小时。409 时核对业务记录，切勿自动创建新回答。SSE 从头重建，核对已收到的内容，按工具调用 ID 去重。

## 断线后找回 Responses 回答

跨进程恢复[项目查询](evidence/serve-project-answer-prefix-20261217/README.md)时保留整个私有目录。新建任务的 `answer-events` 保存最多 1 MiB 的已核对事件。文件损坏、已收片段与查询结果冲突时停止交付，核对原操作。v1 任务没有历史事件，仍按原有信息查询。

用同步 Python SDK 查询项目发行记录时，完整源码提供 [ResponsesReleaseLookup 示例](evidence/serve-project-turn-recovery-20261217/README.md#用法)。只对新操作调用一次 `start`。遇到 `ResponsePending` 或断线，按应用等待策略在原私有目录调用 `resume`。已确认 ID 时直接查询，未知时只查原键。工具已认领但无结果时需人工核实。

后台流正常结束但缺少终态事件时，传入原请求和[原 ID 查询回调](evidence/serve-cancelled-stream-binding-20261217/README.md)。读取器会检查已收到的文本和调用片段。连接抛错时由应用显式恢复。出现冲突时保留原游标和任务记录，不分派工具。

需要取消时，从可信任务记录确认租户和回答 ID。使用[单次取消](evidence/serve-cancel-recovery-matrix-20261217/README.md)。Python 调用 `cancel_background_response` 或 `cancel_background_response_async`，Node 调用 `cancelBackgroundResponse`。保留原请求中的 `background=true`。接收实际状态，断线或返回 503 后按同一 ID 查询，不再提交。

先在同一租户读取 `GET /v1/capabilities`。只有实际入口支持透传
`Idempotency-Key` 且 `responses.creation_receipt` 声明支持仅查询时才启用。
主线源码和[独立客户端](evidence/serve-recovered-item-identity-20261217/README.md)
支持这项操作，已登记的 rev792 缺少对应的服务端能力。

1. 在应用中保存唯一键、原始 JSON 正文及多代理选项。创建时传入该键，
   保持存储开启，关闭 SDK 自动重试。
2. 如果知道回答 ID，直接用 `GET /v1/responses/{response_id}` 读取。
   没有拿到 ID 时，用同一键向原创建入口发送相同正文，仅增加
   `"q4t_replay_only":true`。查询不会提交新任务。
3. 后台任务可能仍在运行。拿到 ID 后可用 [Python 或 Node 单次查询](evidence/serve-stored-response-read-20261217/README.md)。
   Python 调用 `retrieve_stored_response` 或 `retrieve_stored_response_async`，
   Node 调用 `retrieveStoredResponse`。每次返回一份 JSON 或抛出含 ID 和状态的
   `ResponsePending`，由应用决定是否继续。SSE 从保留事件开头重放，
   应用需按序号去重，并核对工具是否已派发。

使用独立客户端时，可在首次请求的 `metadata` 中保存非敏感的唯一任务标识。
重连需保留相同内容。读取器核对后台模式、元数据和显式设置，错配时抛出
`ResponseStreamProtocolError`。此时停止轮询和工具派发，按可信业务记录核对，
不要重新创建。同配置的两条回答可能无法只凭回包区分。

回执占一个对象名额，最多保留 24 小时。409 表示结果未知或键冲突，
404 表示资源不可见。两者都不能证明首次请求未执行。
详见[错误码与可恢复边界](evidence/serve-responses-creation-receipt-20261217/README.md)。

## Chat 提示缓存

[Chat 提示缓存](../src/server/prompt_cache_policy.cpp)默认采用隐式模式。
需要精确控制时，在请求顶层传 `"prompt_cache_options":{"mode":"explicit"}`，
在内容块上加 `"prompt_cache_breakpoint":{"mode":"explicit","ttl":"30m"}`。
显式模式没有断点时不读写提示缓存。Chat 请求级 TTL 为 30m，断点可选 30m 或 12h。
从 1024 token 起匹配，查找最近 80 个合格边界，每次最多写入 4 处。
缓存按客户端和键隔离，usage 报告实际恢复量。
[媒体状态复用](evidence/serve-media-state-cache-delivery-20261117/README.md)
还核对内容、完整视觉块及位置。原生 `prefix_cache_scope` 不能与标准控制混用。

以下 JSON 是 `messages` 数组中的一条用户消息。与请求顶层的 `prompt_cache_options` 配合使用。
正文为短示例，不能据此判断命中。

```json
{
  "role": "user",
  "content": [
    {"type": "text", "text": "可复用的资料", "prompt_cache_breakpoint": {"mode": "explicit", "ttl": "30m"}},
    {"type": "text", "text": "请给出摘要。"}
  ]
}
```

## 工具、推理与多模态输入

使用 `load_validators()["response_compact"]` 检查压缩请求。[旧版 MCP 字符串错误](evidence/serve-sealed-mcp-input-20261217/README.md)只有在失败调用之后还有带密文的压缩条目时才能恢复。保留原始输入，勿把合成密文用于续答。

检查[会话创建和追加](evidence/serve-conversation-batch-results-20261217/README.md)可用 `conversation_create` 和 `conversation_items_create`。有完整历史或原始调用记录时再用 `validate_stored_results`。返回 `False` 表示仍需原生服务解析，历史未知时请勿传入空列表。

若并行函数的已存结果缺少 `call_id`，请用[原结果校验入口](APPLICATION_SERVICE.md#已存函数结果的续聊)
`validate_stored_request` 一次完成正文与已知归属检查。新结果仍需明确目标或唯一的候选函数。

对声明了 `output_schema` 的函数，字符串回填要编码一个合法 JSON 值。可在创建或计数前用[同版校验器](evidence/serve-inline-output-values-20261217/README.md)检查。异步调用按发起时的约束检查，内容分段数组仍遵循消息格式。

分派 Responses 函数前请将原请求传入[独立客户端读取器](evidence/serve-reader-implicit-arguments-20261217/README.md)。省略参数声明时，默认只接受空对象。显式 `strict: false` 的直接调用仍需业务方检查字段。

当前源码按[调用时的工具类型](evidence/serve-invocation-type-20261217/README.md)冻结函数结果约束。同名自定义工具不继承函数的 `output_schema`。替换工具不改变之前发出调用的结果要求。已存入旧版的绑定维持原样。

直接提交[工具结果](evidence/serve-inline-tool-pairing-20261217/README.md)时，建议显式回传 `call_id`。并行调用可倒序返回。只有一个已完成函数匹配时才可省略 ID。异步函数未回填时需要可执行的 JSON 对象参数。

使用[动态工具](evidence/serve-inline-discovery-20261217/README.md)时，客户端搜索应以相同的 `call_id` 返回结果。只有完成的搜索结果能激活工具。历史函数可省略 `strict` 和 `parameters`。开放结果声明与严格函数参数遵循各自的规则。请配套使用同版请求声明和校验器。

当前源码在[创建和追加会话条目](evidence/serve-conversation-output-contracts-20261217/README.md)前，根据调用发出时的 `output_schema` 检查字符串结果。收到 400 `invalid_tool_output` 时，按 `items[i].output` 更正后可用原键提交。引用只指向 `items[i]`。若写入结果未知，先按原请求查回执。rev792 可能已存入错误结果，需移除该会话中的错误成员，再用新条目提交。

当前源码的 [Responses 工具白名单](evidence/serve-tool-choice-errors-20261217/README.md#客户端如何处理)接受 1 至 128 项。列表为空或模式错误时返回 400 `invalid_request`，原始列表超限返回 503 `tool_resource_exhausted`，请先修正列表再提交。设备 rev792 仍可能把这两种错误归类到 MCP。

[Responses 创建与计数](evidence/serve-responses-generation-graph-20261217/README.md#使用)会核对显式严格参数，即使工具已禁用或延迟加载。请求可省略函数的 `strict` 和 `parameters`，由服务端补齐。同名函数在不同命名空间内用 `project.read` 这类限定名选择。计数不接收 `prompt` 或 `q4t_replay_only`。

[严格函数和回答结构的发送前检查](evidence/serve-nested-chat-fields-20261217/README.md#使用)需要同一提交的配套校验器。严格对象要关闭额外属性，并把每个字段列入 `required`。可以用包含 `null` 的类型表示允许空值。非空工具白名单在编译后才筛选，名单外的严格函数也须提供合法参数结构。

[工具选择与增量流](SERVE_TOOL_STREAM_2026-11-08.md)支持
allowed_tools和严格/多调用的逐片参数；仅成功终态及EOF后执行工具。
`messages`默认解析；`parse_response: false`保留原始输出，`prompt`
始终为raw。none / required / named、禁止多调用、strict工具参数和
有限JSON Schema已验，受约束请求仍普通解码，完整校验后发布SSE内容，
已验证的停止串与缓存组合见下文。单槽媒体可与文本MTP共同加载，有视觉token的请求
使用目标模型普通解码，见[托管视觉交付](evidence/serve-managed-vision-delivery-20261116/README.md)。
范围见[应用兼容矩阵](APPLICATION_SERVICE.md)。
固定12KiB严格复制输出的真实TCP取消/写截止及后续恢复已验，见
[限定结果](SERVE_STRICT_TRANSPORT_RESULT_2026-11-03.md)；生成仍可能因
token预算不足而失败，canonical分词长度不构成生成上限。

启动增加metadata前、模型分配前、ready前的可用内存检查；默认2GiB
余量、绕过方式及[Thor四类分配计量](SERVE_STARTUP_MEMORY_RESULT_2026-11-03.md)
均有实际证据。可用量快照不是预留，cgroup限制不覆盖全部CUDA物理RAM。

助手历史同时带有 `reasoning` 和 `reasoning_content` 时，一个为字符串、另一个为
`null` 的组合在 rev782 可能被审核或 Evals 漏读。旧包请只回传有值的字段，或使用新版
Python、Node 源码客户端构造下一轮。rev784 的两份包均包含该修复。 [验证记录](evidence/serve-history-alias-projection-20261214/README.md)

`reasoning_field`可选择`reasoning`或默认`reasoning_content`；
`include_reasoning: false`隐藏已解析的推理正文，计算和usage不变。
这两个选项只支持parsed messages。历史推理字段别名、流式字段稳定、
真实只读工具回填及安装HTTP通过，见[本批结果与回退](SERVE_STAGE_B2A_RESULT_2026-11-03.md)。
`thinking_token_budget`现支持parsed messages的精确整数/null，耗尽后以真实
控制token闭合并转入答案；总输出预算优先，usage分别记录自然与强制token。
预算、MTP回退、工具/schema及缓存恢复见[本批交付](SERVE_THINKING_HTTP_RESULT_2026-11-03.md)；
接口示例见[messages客户端](AGENT_TOOL_CLIENT_2026-11-02.md)。
`stop`支持字符串或最多4串，每串256 UTF-8字节；null/[]禁用。
跨token与MTP批的停止串/尾部不会发布，JSON/SSE共用匹配，usage计至触发
停止的token。可与工具或 JSON 约束、私有和共享缓存组合使用。截断后可见值仍须通过
终态校验，残缺的工具调用不会交给客户端执行。
[组合验收与回退](evidence/serve-stop-combinations-delivery-20261117/README.md)。
`POST /v1/chat/preflight`只读返回实际token数量、输出预算和合格槽位，
`GET /v1/config`提供有效配置与来源；预检不会预留资源或保证生成成功。
媒体展开预检见[视觉v1](VISION_SERVICE_V1.md)；原文本包装格式与[真实验证证据](SERVE_PREFLIGHT_RESULT_2026-11-03.md)已公开。
`--max-inflight-requests`配置chat/preflight共同准入上限，
`--max-queued-requests`配置slot等候上限。准备完成后按容量适配FIFO授予
槽位，队列满时拒绝等待，空闲小槽仍可供不阻碍先来请求的小请求使用；
[真实队列、取消/工具恢复与回退证据](SERVE_ADMISSION_RESULT_2026-11-03.md)。
接收拒绝与首次写失败分别用固定原因计数并关联trace日志；body额度
耗尽返回`body_capacity_exhausted`。写超时、取消与断连可分别定位，
计数范围及[真实HTTP/工具恢复证据](SERVE_OBSERVABILITY_RESULT_2026-11-03.md)已公开。
最新验收限完整head，旧subset证据不自动扩张到新候选。
内存准入默认在全局MemAvailable低于2048MiB或读数失效时拒绝新工作，
达到2560MiB恢复，readyz同步；进行中的生成继续。可配置门限与恢复
余量，详见[限定业务验收与边界](SERVE_MEMORY_ADMISSION_RESULT_2026-11-03.md)。
这是提前准入，不是物理RAM硬限额或OOM保证。
登记时的运行意图见[设备状态](STATUS.md#当前实际默认)。可用资源和实际运行状态需在使用时核对。

- **文本推理**: 48 层完整 forward (36 linear_attention + 12 full_attention),
  MoE 专家使用 NVFP4 W4A4，其他路径含 BF16/FP32；Paged KV cache、greedy 与实际采样生成
- **多模态**: 27 层 ViT、独立HF数值参考、3D MRoPE；`image_url`、私有
  `video_frames` 及 MP4、MOV、WebM、MKV 文件输入。直接 serve 使用
  `--allow-media --max-seq 1`；当前托管包已启用，文本保留MTP，视觉请求
  走目标模型普通解码。实际视频、工具、冻结历史和自动恢复已验；
  正交旋转/镜像、像素比例、仿射和有限透视已校正，视频high细节可用；
  图像/视频私有缓存已交付，其余格式/后端继续补齐，硬解码和视觉并发未扩展。
  [Chat 帧格式和时间戳](SDK_METHOD_COMPATIBILITY.md#恢复-chat-视频消息)列出原始数值边界与旧包处理。
  [几何校正与回退](evidence/serve-video-affine-delivery-20261117/README.md) · [MKV 验收](evidence/serve-matroska-input-20261214/README.md)
- **MTP 推测解码**: 默认开启 T>1 batch verifier（k=3），`--no-mtp` 回退；
  默认使用完整草稿 head，`--mtp-subset-head DIR` 显式启用已验收的
  65536 行 BF16 独立草稿 head；当前合同、质量与性能边界见 STATUS
- **历史 suffix 草稿**: `--mtp-suffix` 显式启用固定 k3 历史匹配，适用于
  greedy 文本，可与两种草稿 head 配合；支持单流及已验收的1长＋3短agent
  配置。重复场景净收益、保护负点与本次用户接受范围见
  [长短agent接受决定](MTP_SUFFIX_AGENT_ACCEPTANCE_2026-10-27.md)
- **完整会话缓存**: 显式`--session-cache-dir DIR`加请求`session_id`，保存
  完整目标/草稿状态到有界SSD缓存；工具等待期间释放执行槽，槽位被其他
  请求使用后可恢复原前缀。同进程长会话范围与成本见
  [会话缓存交付](SESSION_CACHE_RESULT_2026-10-27.md)
- **专家SSD卸载**: 默认全部专家驻留，非零`--moe-resident-slots`
  显式启用配置的device槽位与SSD后备读取。Thor主机内存和GPU共用
  DRAM，CPU缓存不构成容量卸载；中转、缓存与工作集均计入统一RAM。
  与PLE是不同机制，offload研究不等于默认MTP验收，见
  [SSD offload合同](SSD_OFFLOAD_CONTRACT.md)
- **连续批处理**: token 级打包、多请求调度；已完成有界槽位和生命周期
  验证，不能据此保证所有路径均不存在状态污染
- **长上下文**: 流式 top-k QSA；当前正式单流评估覆盖 1K、4K、8K、44K、
  200K，历史 262K 运行记录不代替当前发布验收
- **资源管理**: 启动内存预算、auto-length、运行时 preflight，以及由
  配置/张量形状推导的设备预留与所有权核对；受测热缓存启动已完成
  [有界可靠性交付](STARTUP_DELIVERY_2026-10-21.md)。不保证任意
  配置或异常输入不 OOM，媒体解压等预算仍待完善
- **HTTP API**: OpenAI 风格 chat/completions 流式/非流式接口，以及模型、
  健康、指标和取消接口；支持采样、多choice和token概率，剩余OpenAI
  参数/接口按总计划继续实现
- **验证边界**: 已有数值缺陷修复、状态/故障测试和五档 HTTP 性能参考。
  [首版私有文本部署](RELEASE_TEXT_V1_2026-09-28.md)已验收；
  公网多租户与业务SLA另行验收。当前结论见 [STATUS](STATUS.md)，
  已知缺陷与未覆盖项见[交付队列](DELIVERY_QUEUE_2026-12-12.md)

## 原生 Completions 与模型目录

[候选数检查](evidence/serve-candidate-inputs-20261217/README.md)按提示数乘实际 `best_of` 计算，总数最多 128。省略或传 null 时 `best_of` 跟随 `n`。显式给出时范围为 1 至 20，至少等于 `n`，开启流式时必须与 `n` 相等。单个 token 序列算一个提示。

`POST /v1/completions`直接执行原始文本或 token ID，支持批量提示、
`n`、`best_of`、`echo`、真实提示/输出 `logprobs`、`suffix` 和 JSON/SSE。
`max_tokens=0`可只回显与计分提示；默认输出预算为16。
模型目录提供`GET /v1/models`和`GET /v1/models/{model}`，模型id按一个
URL路径参数编码。只读基础模型的删除返回403，未知模型返回404。

`q4t serve --served-model-name private/base --model-alias org/alias`可配置
公开名称和别名；`tools/serve_recovery/service.py prepare`与
`tools/serve_service/service.py prepare`也接收这两个参数并保存在启动
配置中。鉴权、配额、TLS与CORS均可使用原生入口，外部nginx仍可选。
字段/schema、当前验收边界和SDK示例见
[Completions合同](SERVE_COMPLETIONS_2026-11-08.md)及
[官方SDK接入示例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_completions/sdk.mjs)。

通过 `GET /v1/capabilities` 的 `model` 和 `model_aliases` 确认 Chat 可用名称。
旧回包只有主名时，使用该主名。模型列表还可以包含独立的语音和嵌入模型。
rev782 随包的 Node 客户端可读取 v4 模板，默认服务没有额外别名。旧版 rev780 需搭配新版源码客户端读取 v4。
持久项目任务切换主包或回退包时，先核对[主名协议的迁移方向](../tools/project_tasks/README.md#双包切换前检查)。[版本适用范围与调用示例](SDK_METHOD_COMPATIBILITY.md#chat-名称与能力发现)

## 可选原生 Responses 访问策略

`access_programs.cyber`支持标准选择及模型/客户端分离授权。可用
`--access-program-policy-file`配置本地模型策略，发行prepare用
`--access-program-policy`封装私有副本；不依赖nginx或云端服务。
本地执行以`q4t_access_program.authority=q4t-local`标识，不能当作
OpenAI Daybreak批准或私有模型。配置、恢复边界与验收进展见
[原生执行策略](SERVE_RESPONSES_EXECUTION_POLICY_2026-11-10.md#原生策略可选配置)。
