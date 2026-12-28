# 官方 SDK 的流式兼容记录

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

[rev796 签封服务](evidence/serve-signed-service-20261224/README.md)的两份主备包都已验证 Python 同步、异步和 Node 的 beta 创建查回、续流和取消。另用两包真实的[项目资料流](evidence/serve-tool-registration-20261224/registration/project-stream-sdks.json)做六版本离线回放。下面按各自版本保留先前证据。

### Responses beta 从首事件恢复

在 rev794 的私有服务中，[同步 Python](evidence/serve-beta-live-20261219/README.md)和
[异步 Python 与 Node](evidence/serve-beta-async-20261220/README.md)分别验证过收到事件 0 后断流，
待后台生成结束再替换入口。续读请求须保留 `beta=true`、`stream=true` 与 `starting_after=0`。
两种 SDK 的查询字段顺序不同，均能取到原终态。取包和调用方式见[断点续读](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。

### 工具流接入

[推理与截断选项核对](evidence/serve-reasoning-receipt-20261217/README.md)覆盖工具交接、直返、进度快照、终态、断流查回与后缀续读。省略的字段由服务或模板决定，应用须保存原请求。

[委派回答](evidence/serve-agent-result-readers-20261216/README.md)按调用者和目标核对本轮可见子任务消息。显式设置 `multi_agent` 的流须用原版本续读，或单独查询同 ID 的已存结果。不要重新发起生成。

[托管工具读取](evidence/serve-hosted-output-readers-20261216/README.md)按命令序号检查标准输出、标准错误与退出状态。续读只核对可见片段，协议冲突时停止派发。

[文件检索的完成事件](evidence/serve-file-search-receipts-20261216/README.md)须与终态或同 ID 查询的内容一致。回放与补查选用相同的 include，遇到冲突保留最后可信位置。

Python [分块响应检查](evidence/serve-http-framing-20261216/README.md)还要求合法的块长与结束行。存在冲突的传输边界时，即使已经收到 DONE 也保留未知结果。

[Chat 工具回包](evidence/serve-chat-reply-integrity-20261216/README.md)若带 Content-Range 或冲突的 Content-Type，即使正文出现 DONE 也不能据此执行工具。捕获字节保留作排查。

[工具发现事件](evidence/serve-discovery-bindings-20261216/README.md)的开始、结束和最终快照须保持同一组约束。以完整原请求核对终态后再派发。断流时沿用最后已核实的游标。

[跨进程续读](evidence/serve-response-checkpoint-20261216/README.md)保留已核实的序号、进度、输出标记、模板版本和校验摘要。恢复失败时保留原记录。不要自动退回数字游标。签名无法防止重放旧记录，应用须原子保存最新位置和按调用 ID 去重的执行记录。参见[两种语言的接入示例](../tools/serve_responses/README.md#cross-process-checkpoints)。

[游标与工具授权](evidence/serve-tool-policy-resume-20261216/README.md)在接收下一段流之前拒绝改写原请求中的工具规则或审批。原生进度快照和终态还需回显显式选择及限制，只有 ID 的通知可省略这些字段。

[程序调用选择](evidence/serve-program-choice-20261216/README.md)在回查和续读时继续限制直接调用。回查验证失败时保留已核对的进度，未核验的工具事件不推进公开游标。

[程序媒体结果](evidence/serve-program-media-reader-20261216/README.md)在各处回包一致时仍核对时间戳、内联帧和数据类型。失败后保留此前的游标，修复来源后按原 ID 续读。

[Responses 回显核验](evidence/serve-response-format-identity-20261216/README.md)覆盖直返、创建和执行中快照、终态、断线续读和同 ID 查回。同一对象可保存格式摘要，持久化数字游标的应用需保留原请求。

[Responses 历史工具验证](evidence/serve-reader-history-20261216/README.md)覆盖可见压缩窗口与本地历史副本。将相同的 `tool_history` 或 `toolHistory` 传给读取和工具筛选入口。

请先[选择和核验客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。下文各阶段的包与回执用于核对相应版本。读取器升级后仍需传入原请求，并用业务账本确认工具是否已经执行。

[引用与中断恢复](evidence/serve-client-citation-history-20261216/README.md)覆盖旧投影、缺少原请求和只读回部分事件的场景。若已收到的引用、消息归属或工具标识与最终结果不符，停止派发并保留原响应 ID。未收到的内容仍需通过原始回包和业务证据核实。

### Responses 写入未确认

[独立读取器](evidence/serve-response-terminal-diagnostics-20261216/README.md)会在推进终态游标前检查错误码、消息、未完成原因及互斥字段。收到矛盾回包时，保留响应 ID 和最后核验的游标，向同一客户的原存储查询。精简事件可能缺少诊断，不能据此推断操作成功。

收到 `object_commit_unknown` 时，保存原响应 ID 和工具账本，通过同一客户读取原对象，避免再次创建任务或派发工具。前台流在写入结果未知时可返回 `error`。后台创建成功后，读取可能返回 HTTP 200 且 `status=failed`。执行中断的公开字段是 `error.code=server_error` 和 `error.type=background_execution_interrupted`。已经提交的成功结果仍可读回。[rev792 主备复核](evidence/serve-storage-guard-release-20261216/README.md)已覆盖[写入结果未知时的检查点诊断](evidence/serve-response-reconcile-memory-20261216/README.md)。升级前的 rev790 缺少此项修复。

### 委派回答的分数

[委派回答的 token 概率](evidence/serve-agent-probabilities-20261215/README.md)验证 Python 与 Node 的完整读取、断点与补查。创建时选择 `message.output_text.logprobs` 或设定正数 `top_logprobs`。读取已存结果时仍须显式选择 include。增量和正文 done 事件省略 token 字节，内容部件和最终消息保留字节。旧服务没有记录的子代理分数无法补出。

### 完成、截断和诊断片段

[Responses 终态一致性和截断回放](evidence/serve-message-terminal-20261215/README.md)记录了终态校验的原始用例。子代理耗尽预算可以先于主回答完成。出现冲突时停止依赖该结果的动作，按原游标核对。失败和取消可以保留未结束的诊断内容。对原生预算截断，仍需核对收到的文本、概率、结束事件与取回结果。

### 主回答的结构化正文

[子代理结束后的主回答和结构化读取](evidence/serve-structured-agent-answer-20261215/README.md)中的接口继续可用。SDK 的 output_text 可汇总多位发言者。传回原始结构化请求，Python 用 `response_structured_text(resource, request=body)`，Node 用 `responseStructuredText(resource, { request: body })`。拿到字符串后再按业务数值精度解析。合法无答案轮次返回 None 或 null，协议错误会抛出异常。对截断终态也检查汇总正文。Python 优先检查 SDK 原字段。Node 需要核对取回的原始汇总正文时，使用[原始查询回调](../tools/serve_responses/README.md#visible-answers-and-resumable-streams)。rev788 的旧写入器可能混写历史消息，独立客户端无法恢复已经丢失的边界。

### 交错出现的正文和引用

[交错引用与消息归属](evidence/serve-client-citation-order-20261215/README.md)的检查保留在新版独立包中。允许在引用之后继续输出同一段正文，按 Unicode 字符数核对引用出现时可见的范围。原生子代理的消息和拒答事件带有 agent.agent_name，读取器会将其与输出项及取回结果比对。断流后用同一 ID 查询可核验已见事件，不能据此断言缺失部分的原始顺序。

### 区分服务端已完成的函数与客户端调用

[托管函数与客户端调用](evidence/serve-managed-stream-pairs-20261215/README.md)给出独立包、示例及 TypeScript 声明。托管操作可以用相邻的 function_call 和 function_call_output 一次发布。Python 用 `response_client_calls`，Node 用 `responseClientCalls`。传入原请求和已核验结果，可以区分同名直接调用和托管操作。保留最后核验的游标。该筛选入口不负责 Shell、补丁或 MCP 审批，也不会代替应用账本。

### 已存 Responses 的完整流和续读

[Responses 文本、引用与音频回放](evidence/serve-response-replay-content-20261215/README.md)覆盖六版 SDK 的本机 HTTP 查询与断点续读。若后端在发送前发现正文、引用、语音或其他已存事件冲突，流请求会收到 503 和 response_state_invalid。保留已核验的游标和响应 ID，用普通 GET 及业务账本核实后续动作。使用旧版 rev788 时仍需应用侧校验。

[内建工具与托管操作回放](evidence/serve-response-replay-builtins-20261215/README.md)在 Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 上核对了 MCP、Shell、Python 与检索的回放。存储中的代码分片冲突即使在游标之前也会使流读取失败。托管子代理操作和技能读取由服务一次发布，收到完整函数项时无需自行再执行。[rev790 已包含回放校验](evidence/serve-responses-group-20261215/registration/conditions.json)。

[Responses 已存流回放核对](evidence/serve-response-replay-integrity-20261215/README.md)已在主线完成。服务端核对 `starting_after` 之前的事件。收到 `503 response_state_invalid` 时保留原 ID 和最后通过的位置，停止派发该流的工具，按同一租户 GET 读取原结果并核对工具账本。普通查询成功仍需确认工具是否已执行。rev788 两包只能由客户端额外核对。rev790 的服务端会在回放前检查。

### rev790 已包含的流进度校验

rev788 后的 [Python 与 Node 独立读取器](evidence/serve-responses-lifecycle-20261215/README.md)核验 Responses 序号与进度。Python 四版同步、异步和 Node 两版均保留原始流、正常未完成响应与干净截断查询。序号或快照损坏时不自动 GET，复用同一游标还能拒绝跨中断的重复进度。数字位置单独恢复只能核验后续序号与可见事件。升级前使用 rev788 的客户可单独更新读取器。

### rev786 的独立客户端

[独立客户端](evidence/serve-readers-standalone-20261215/README.md)可以和 rev786 一起使用。Responses 按原请求检查 [MCP 选择与审批](evidence/serve-response-mcp-policy-20261215/README.md)、[调用结果](evidence/serve-response-mcp-result-20261215/README.md)及[推理正文与引用](evidence/serve-response-terminal-20261215/README.md)，出现矛盾时保留已提交的游标。Assistants 核对[消息分片、拒答和文件引用](evidence/serve-assistant-content-20261215/README.md)，保留合法的未完成消息。Python SDK 可能在索引损坏时先抛出 IndexError。读取器保留此异常，调用方应丢弃局部结果。rev786 随包版尚无这些新增校验。

### Responses 项目查询与结构化结果

Responses 源码读取器现校验结构化答案的字段值与嵌套约束。六版 SDK 每版通过 8 个正常对照，拒绝 32 个类型错误的副本，120 个工具参数案例与游标不变。[项目查询的 43 帧与恢复记录](evidence/serve-response-schema-values-20261215/README.md)

JSON Schema 模式按初始请求检查字段类型、对象与数组内容、局部引用、枚举、长度和数值约束。纯 JSON 对象模式只要求合法对象。[新版读取器](evidence/serve-reader-formats-20261216/README.md)还会核对 9 种字符串格式与锚定字面量，通用正则由原生服务检查。版本和引用的真实性需按业务原件核对。rev784 随包版只检查根键。

### 工具参数与调用交接

Responses 源码读取器在提交游标前校验函数参数。六版 SDK 各保留 20 个正常案例、拒绝 100 个异常副本，44 个历史用量案例逐项一致。rev784 的实际调用正确，随包客户端尚缺这项校验。 [项目资料工具与回放](evidence/serve-function-arguments-20261215/README.md)

传入初始请求，读取器会保存已声明的参数约束。延迟发现使用最初声明，历史程序按其已有封存处理。拒绝的流保持原游标。MCP 审批和 Assistants 待执行函数也要求参数为单个 JSON 对象。应用仍应检查完整业务约束、权限及去重。[检查边界](../tools/serve_responses/README.md#function-arguments)

### Responses 的用量与续读

Responses 源码读取器在交出工具调用或提交游标前核对词元总数、缓存读写和推理用量。六版 SDK 各保留 20 个正常对照，拒绝 200 个异常副本，35 个历史案例逐项一致。rev784 的原始计数正确，随包读取器仍接受异常副本。 [用量与工具回放](evidence/serve-responses-usage-reader-20261215/README.md)

缺少终态时，调用方可显式按同一响应 ID 查询。读到错误计数不会自动重试或提交该终态。进度、失败和取消可保留空用量。没有创建时间、完成时间、缓存控制及用量字段的精简投影无法证明消费数量。早期无缓存控制的回包可缺少缓存写计数。

Chat 源码客户端在交出工具调用、结构化答案或恢复待执行工具前核对声明的字段值。Python 与两版 Node SDK 分别拒绝 20 个异常副本，保留 7 个对照及 47 个既有结果。22 份异常日志未交出工具，4 种旧任务状态显式迁移后保持不变。[回放与迁移](evidence/serve-chat-schema-values-20261215/README.md)

Python 与 Node 高层入口拼接 SSE 后核对全部候选。原有[根字段检查](evidence/serve-chat-structured-receipt-20261215/README.md)扩展到递归对象、数组、可空分支、枚举、精确数值和锚定字面量。函数参数按提交时的声明检查，显式关闭严格模式时保留建议语义。拒答和截断保持原有处理。[新版读取器](evidence/serve-reader-formats-20261216/README.md)会检查 9 种字符串格式。通用正则继续由原生服务验证。应用执行工具前仍需授权。

托管工具流需保留原请求及公开游标。源码读取器在返回终态之前核对搜索阶段、MCP 参数、解释器代码和命令，恢复时对完整输出重新核算可见调用总数。Python SDK 只含 ID 的进度帧也可继续读取。已核验 416 个中断位置。审核授权仍由调用方决定。[真实回包与反例](evidence/serve-hosted-call-budget-20261214/README.md)

Responses 函数和自定义调用需要将含有非空 `tools` 的原请求传给源码读取器。读取器按输出位置和 ID 关联首帧、分片、完成事件和最终项。程序子调用可能在首帧给出参数，历史结束事件可能没有名称。只对已完成的响应考虑分发工具，并由应用核对参数、权限和去重。按 `call_id` 回填结果。若发生中断，应从公开游标继续读取同一响应。[接入示例](../tools/serve_responses/README.md#function-and-custom-tool-results) · [九份工具记录与断流恢复](evidence/serve-response-call-identity-20261214/README.md)

请求 Responses 语音时，给读取器传含 `q4t_audio` 的原始选项。它会校验 24 kHz 单声道 PCM16、摘要、助手消息与转录，以及收到的音频和转录事件。成功前游标保留在未核验片段之前。只读后缀不能证明已经跳过的片段。取消和预算耗尽时可以有未完成的音频事件，不应将其当作完整录音。[Python 和 Node 示例](../tools/serve_responses/README.md#spoken-responses) · [录音、异常样本与 24 个中断位置](evidence/serve-response-audio-reader-20261214/README.md)

使用 Responses 审核策略时，Python 传入 `read_response_terminal(stream, request=body, cursor=cursor)` 或 `await read_response_terminal_async(stream, request=body, cursor=cursor)`。Node 使用 `await readResponseTerminal(stream, { request: body, cursor })`。在终态通过前不要按中间事件执行工具。已知响应 ID 且流正常耗尽时可以选用一次存储查询，查询结果也要通过原请求的审核检查。

使用旧数字游标的应用同时保留 `response_id`、`sequence_number`、`saw_output` 和原审核及预热选项。恢复时用 `ResponseStreamCursor(id, seq, saw_output=seen)` 或 `new ResponseStreamCursor(id, seq, seen)`。旧游标缺少前段输出记录，必须验证完整拦截过程时应从头读取已存事件。审核不通过不会提交终态游标或重发创建请求。rev780 上需加载新版源码读取器。[真实回包与断流反例](evidence/serve-response-review-20261214/README.md)

Assistants 客户端可从 `tools/serve_responses/stream_client` 读取同一轮 Run 的最终消息。Python 用 `read_assistant_messages(stream)` 或 `await read_assistant_messages_async(stream)`，Node 用 `await readAssistantMessages(stream)`。三种入口都保留正常完成和中断时的实际 SDK 消息；工具等待或生成前取消返回空列表。须从流的开始读取。旧服务若漏发已开始消息的结束事件，读取器会报告错误。源码修复支持四版 Python、两版 Node，rev774 的主包与独立回退包均已携带该修复。 [客户端源码与逐版本回包](evidence/serve-assistant-client-readers-20261213/README.md)

程序化 Python 执行时可以从 `response.code_interpreter_call.interpreting` 取得子调用 ID。读取后台响应可见 `interpreting` 和空输出。取消完成后，按响应 ID 查询得到 `cancelled`，子调用为 `incomplete`。使用已保存的游标续流时，随包终态读取器可通过同一响应 ID 取回取消结果。四版 Python 和两版 Node SDK 使用实机上的原始请求结果完成了这条链。 [客户端版本与读回证据](evidence/serve-program-python-progress-20261212/README.md)

Responses 的 Python 同步、异步与 Node 读取器可以在取消或空续读后，按原 ID 查询一次持久终态。六个官方 SDK 的 18 种调用组合通过原生 CPU 读取接口完成 126 次 GET，均保留完整结果、用量及最后收到的序号。跨客户查询均返回原 SDK 的 404。rev744 已发行的客户端可手动查询，源码新增了可选回调。 [兼容矩阵与请求回执](evidence/serve-responses-stored-terminal-20261211/stored-lookup.json)

ChatKit 在 `response.output_text.done` 时发送一个 `assistant_message.content_part.done`。该事件携带完整文本及空引用数组。引用单独发送，`thread.item.done` 含完整引用。旧日志若只含 `response.content_part.done`，仍可从该事件读取文本和当时保存的引用。六条实测消息的完整投影共有 243 个浏览器事件，另对截至文本结束的前缀核对了 237 个。 [固定上游与逐消息回执](evidence/serve-chatkit-content-terminal-20261209/terminal.json) 两条原生 TLS 流另有 84 个助手消息事件与同一转换器逐项吻合，Node 6.34.0 和 7.47.0 均读回了持久化引用。 [实机回包](evidence/serve-chatkit-content-terminal-20261209/business.json)

两份原生服务的代码解释器流已由四版 Python 和两版 Node SDK 逐字段复读。12 次本机 HTTP 回放共读 216 帧，验证了代码分片、执行状态、终态日志选择和调用 ID。59 种标准事件中，有原始 SSE 字节的从 38 种增至 43 种。连同既有 SDK 捕获和服务日志，已有任一实测证据的仍为 48 种。 可运行 `python3 -m tools.serve_audit.interpreter_event_evidence` 从两份原始流复核矩阵。 [逐事件与 SDK 明细](evidence/serve-responses-interpreter-visibility-20261209/events/matrix.csv) · [校验摘要](evidence/serve-responses-interpreter-visibility-20261209/events/receipt.json)

Chat 客户端遇到 `finish_reason=length` 时保留已收到的工具标识、名称和参数文本，包括未写完的 JSON。Python 和 Node 均可展示这次截断。只有 `tool_calls` 或 `function_call` 终态才接受工具执行和回填，普通最终消息要求 `stop`。 实机对照中 66 个 token 返回截断，67 个 token 返回正常工具调用。 [原始 JSON 与 SSE](evidence/serve-chat-tool-budget-20261209/business.json)

Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 均通过了两条实机流式路径。rev602 的转写流含两个说话人的分段，末事件的文本、分段、时长和用量与同一录音的普通响应一致。rev604 的标准 Responses 流含完整的代码解释器调用，以 `response.completed` 结束，随后读回的输出与流终态一致。逐客户端保留了原始请求 ID、发行版本与回执摘要。 [逐请求记录](evidence/serve-issued-stream-matrix-20261205/issued-streams.json)

隔离网关故障、监护进程切换到已登记的 rev690 后，四版 Python 与两版 Node 均以 `assistant.audio.id` 引用切换前生成的真实语音。`chat.completions.create(stream=true)` 在六版中各返回 9 个文本增量，拼接结果与原转写完全一致，均有一次 `stop`、相同的 109 个输入 token 和一个 `[DONE]`。该记录验证新建的续聊流。 [回执与原始流](evidence/serve-stored-audio-sdk-20261205/observations.json) · [逐方法矩阵](evidence/serve-stored-audio-sdk-20261205/matrix.csv)

显式配置的上游不可用时，新在线查询返回 web_search_provider_unavailable。已有来源仍在保留期内时，external_web_access=false 的请求可使用它；故障后的 Responses SSE 终态含原页面引用。 [实机记录](evidence/serve-mediawiki-search-20261202/configured-outage.json)

托管故障后可按原 ID 读取带引用的 Responses，并按 sequence_number 续流。Python 2.8.1 与 Node 6.34.0 收到 in-memory，其他四版收到 in_memory。离线把新版原始响应直接交给 Python 2.8.1 严格解析时保留了两条失败记录。 [实机记录](evidence/serve-mediawiki-search-20261202/managed.json)

### Chat 流的可选用量

随包 Python 的 `ChatClient.complete` 与 Node 的 `ChatClient.chat` 接收标准的 `model`、`messages`、`stream: true`。省略 `stream_options`、提供空值或设置 `include_usage: false` 时，完整回答的 `usage` 可以为 `None`／`null`。指定 `include_usage: true` 时，缺少用量块会引发协议错误。两种模式均要求每个 choice 完成、收到 `[DONE]` 并到达传输末尾。

便捷请求构造器默认请求用量。直接解析底层字节时，Python 使用 `read_sse_chunks(chunks, require_usage=False)`，Node 使用 `parseSseWire(raw, { requireUsage: false })`，与原请求的选项对应。 [客户端安装与 HTTP 回放](evidence/serve-chat-optional-usage-20261209/installed.json)

主包和独立回退包均已用官方 Node SDK 7.47 读取服务端默认生成的工具流，再由随包 Python 客户端回填同一调用 ID；两包均据实返回项目记录中的发行号 722。 [业务回包及结算](evidence/serve-chat-optional-usage-20261209/business.json)

### 推理请求的重试与结果核对

如不允许重复提交，请按[单次写入用法](SDK_METHOD_COMPATIBILITY.md#单次写入)同时禁用重试和 HTTP 跳转。以下为允许重试时的服务行为。

原生入口与可选 nginx 入口在以下三种场景返回相同的客户端合同。四版 Python SDK（2.8.1、2.33.0、3.42.1、3.55.1）和两版 Node SDK（6.34.0、7.47.0）均已通过真实 HTTP 核对。来自两种入口的 12 次转交后中断均只到达上游一次。 [六版重试回执](evidence/serve-inference-http-errors-20261127/sdk-retries-six-20261201.json)

| 入口返回错误时的状态 | HTTP 与错误码 | SDK 行为 |
|---|---|---|
| 请求在转交前触发配额 | `429 gateway_rate_limit`，附 `Retry-After: 1` | 开启重试后，配额恢复时可以成功提交。 |
| 服务正在恢复，请求尚未转交 | `503 service_recovering`，附 `Retry-After: 1` | 开启重试后，服务就绪时可以成功提交。 |
| 上游已收到写请求，随后应答中断 | `503 service_binding_unavailable`，附 `X-Should-Retry: false` | 即使允许一次自动重试，六个 SDK 都只发送了一次 POST。业务执行结果仍待核对。 |

客户端收到错误响应时可以通过请求 ID 关联服务记录。如果连接在收到任何 HTTP 响应前断开，客户端无法读取重试提示；对已取得对象 ID 的操作，可以先按 ID 查询状态再决定是否重发。正在消费 SSE 时，已取得的响应 ID 和事件序号可用于支持断点续读的 Responses 接口。 [重试实测](evidence/serve-inference-http-errors-20261127/sdk-retries.json) · [真实工具调用和续读](evidence/serve-inference-http-errors-20261127/foreground.json)

供应商通过托管 shell 的只读 HTTPS 端点返回 401 时，源码版在尚未发送响应头的 `502 shell_resource_failed` 上附带 `X-Should-Retry: false`。上述六版 SDK 使用默认设置均只提交一次，公开错误正文与 rev770 完全相同。短时 503、429、带限流提示的 403 在供应商恢复后均重试成功。流已开始时仍通过原 SSE 终态报告错误。使用 rev770 安装包时，若业务要求凭据被拒后只提交一次，可按请求配置 Python `client.with_options(max_retries=0)` 或 Node 的 `{ maxRetries: 0 }`；该配置也会关闭该请求遇到临时故障时的自动重试。 [原生 TLS 对照与工具执行](evidence/serve-shell-provider-retry-20261213/README.md)

### 独立压缩的 HTTP 窗口与 Python SDK

`POST /v1/responses/compact` 返回的用户消息包含原始 ID、状态、角色和输入内容。原样回填整个 `output` 可在同一客户范围内恢复加密摘要。官方 HTTP 合同与项目合同均已用包含真实 MCP 拒绝记录的 7 项窗口核对。

Python 2.33.0 和 3.55.1 的高层严格 `responses.compact` 都拒绝窗口里的两条用户消息。旧候选中，2.33.0 还拒绝第 5 项的结构化 MCP 错误。两版均可用公开的 `client.post("/responses/compact", cast_to=dict[str, Any], body=request)` 读取完整响应。调用方若需要逐字段验证，可对返回值校验发行包中的压缩响应合同。[验证记录](evidence/serve-compact-window-identities-20261127/cpu.json)

Python 2.33.0 和 3.55.1 均可使用官方高层入口的 `responses.with_raw_response.compact(...).http_response.json()` 直接读取完整窗口。两版返回的 HTTP 字节均与各自的原生记录相同；显式 `.parse()` 仍有前述类型限制。7 项错误窗口反例被拒绝。[原始响应验证](evidence/serve-compact-window-identities-20261127/sdk-raw.json)

压缩窗口已按 Python SDK 版本返回 MCP 拒绝错误。2.33.0 收到可无损还原的 JSON 字符串，3.55.1 收到结构化对象。两种窗口均通过项目合同，同一客户原样重放可恢复摘要；另一客户和修改过的决定均被拒绝。旧版只在加密窗口之前还原该字符串。两个 SDK 目前剩下相同的用户消息严格类型限制。[压缩重放记录](evidence/serve-compact-window-identities-20261127/mcp-replay.json)

需要强类型时，已有 OpenAI Python SDK 的应用可以导入项目提供的类型。将包含项目 `tools` 的目录加入客户端 Python 路径即可。下面是一次请求的完整调用。

```python
from tools.serve_responses.compact_client import CompactWindow

window = client.post("/responses/compact", cast_to=CompactWindow, body=request)
resumed = client.responses.create(model=model, input=window.to_dict()["output"])
```

独立压缩回填后，较早历史的摘要位于未改动的后续消息之前。模型明确拒绝生成摘要时返回 HTTP 502 和 `compaction_refused`；输出预算耗尽时为 `compaction_incomplete`。两种错误均不会签发压缩窗口。[定向验证](evidence/serve-compact-window-identities-20261127/chronology.json)

在创建 `OpenAI` 客户端时启用 `_strict_response_validation=True`，或对高层 `with_raw_response.compact` 的返回值使用 `CompactWindow.model_validate(raw.http_response.json(), strict=True)`。2.33.0 和 3.55.1 都能把全部 7 项按 SDK 类型读取，序列化后和原始 JSON 完全相同。验证覆盖两条用户消息、工具清单、审批请求与决定、失败的工具调用和加密摘要。[双版本验证](evidence/serve-compact-window-identities-20261127/typed-client.json)

Node SDK 7.47.0 的默认 `responses.compact` 能读回完整 JSON。若将默认返回的输出项数组传给 `responses.create`，TypeScript 5.9.3 的严格编译会报 TS2769。q4t 返回的窗口可原样用作输入，客户端可用下面的类型声明。类型参数仅在编译期生效。带有 MCP 拒绝记录和视频附件的两份原生窗口已用于本机 HTTP 验证，续答请求的输入逐字段等于原窗口。[Node SDK 验证](evidence/serve-compact-window-identities-20261127/node-sdk.json)

```typescript
import type { CompactedResponse, ResponseInputItem } from 'openai/resources/responses/responses';

type CompactWindow = Omit<CompactedResponse, 'output'> & {
  output: (ResponseInputItem & {id: string})[];
};
const window = await client.post<CompactWindow>('/responses/compact', {body: request});
const resumed = await client.responses.create({model, input: window.output});
```

### 较早 Python SDK 读取程序化工具

Python 2.8.1 的严格 `responses.retrieve` 不能解析较晚加入的 `program` 项和 `programmatic_tool_calling` 工具。其通用 `client.get(path, cast_to=dict[str, Any])` 可读取两种原生资源。订阅时使用 `stream=True`、`stream_cls=openai.Stream[dict[str, Any]]`、`options={"params": {"stream": "true"}, "headers": {"Accept": "text/event-stream"}}`，续读将 `starting_after` 加入 `params`。2.8.1 和 3.55.1 均完整读取两份真实记录的 144 和 6 个事件以及两个后缀，程序代码、工具定义和调用者字段逐项等于原件。3.55.1 的高层严格入口也通过。[程序化工具读取记录](evidence/serve-mcp-error-sdk-20261127/program-sdk-read.json)

### Responses 的 MCP 错误表示

原生 TLS 下，Python 2.8.1 严格客户端批准读取项目文档，并用另一次审批拒绝同一工具。实际只读取文档一次。旧客户端完整收下拒绝结果的 38 个事件，3.55.1 读回原响应、错误对象和相同事件，两侧均从第 6 号游标续读 31 个事件。四次跨客户读取均返回 404。模型启动一次，用时 53.7 秒；下一步验证配置和托管恢复。[业务短验](evidence/serve-mcp-error-sdk-20261127/business.json)

稳定版 Python 1.80.0 至 3.0.x 将 `mcp_call.error` 定义为字符串。读取 Responses 及其 SSE 时，q4t 将整个错误对象编码为 JSON 文本，保留异常类型、内容和嵌套字段。Python 3.1.0 起和没有协商版本的客户端读取对象。成功调用的空错误保持原值。持久资源和事件均保留同一份结构化错误。[上游类型变更](https://github.com/openai/openai-python/commit/f38355ecdf69b231be218e572f591ce7f389a211)

旧版 Python SDK 2.8.1 严格模式已可读取实际被拒绝的 MCP 调用，并完整回放 38 个事件。错误正文中的代码和消息可逐字段还原。3.42.1、3.55.1 仍收到结构化错误，三个版本也都能读取成功调用的 54 个事件。原生新建事件与落盘记录保持对象形式。程序化工具的旧版客户端兼容和真实 TLS 发行验收仍待推进。[CPU 验证](evidence/serve-mcp-error-sdk-20261127/cpu.json)

### Responses 的缓存驻留字段

原生 TLS 网关用一次模型启动完成严格客户端验收，用时 41.4 秒。旧版客户端读到了原先报错的历史响应。新旧客户端分别查询发行记录，各自回答 558；互换客户端后，GET 正文和 SSE 事件仅缓存驻留字段的拼写不同。旧版和新版异步客户端还在正文中段关闭连接，分别从同一游标取回 18 个后续事件。七次跨客户读取均返回 404。默认服务保持停止。下一步验证发行包交接。[业务验收](evidence/serve-response-cache-retention-20261127/business.json)

稳定版 Python SDK 从 2.8.0 到 2.32.x 使用 `in-memory`，2.33.0 起使用 `in_memory`。原生入口按 SDK 自带的语言和版本头选择 JSON 和 SSE 响应的拼写，`Vary` 声明两项请求头。两种输入写法对应同一缓存策略，`24h` 可跨版本使用。没有版本信息的客户端收到当前拼写。持久记录和事件日志统一使用 `in_memory`。SDK 版本仅用于响应表示。[上游修正](https://github.com/openai/openai-python/commit/f9d2d1359688a6247ecba858fc687173c480c9c8)

Responses 已按客户端版本处理缓存驻留字段。Python SDK 2.8.1 严格模式可读取原先解析失败的历史响应；2.8.1、3.42.1、3.55.1 的默认与严格模式共六组均可交给 Node 续读。五份新响应跨版本创建、重启后读取，落盘记录的 SHA-256 全部一致。CPU 验证已完成，原生 TLS 真实模型和发行待验。[CPU 验证](evidence/serve-response-cache-retention-20261127/cpu.json)

### 成功响应的跨客户端游标续读

官方 AsyncOpenAI 2.8.1、3.42.1 和 3.55.1 严格模式均在两份真实历史回答的正文中段关闭了流。每次创建新客户端，使用原游标分别收回 14 和 18 个事件，逐片拼回原文。高级接口取得相同终态，其他客户从同一游标读取均返回 404。此次使用 CPU 回放服务。[异步验收](evidence/serve-response-cache-retention-20261127/async-cursor.json)

两份真实成功响应通过原生 CPU HTTP 服务交给官方 SDK。Node 7.47.0 从 Python 提供的游标 14 和 17 分别读到余下 14 和 18 个事件；重启测试服务后得到相同正文，越界游标返回 400，其他客户读取返回 404。Python 三个版本的六种配置中五种通过。2.8.1 严格模式在 GET 解析时报缓存枚举错误，已保存三份原始响应的定位证据。以上为修复前的记录。[兼容记录](evidence/serve-video-layer-composition-20261127/sdk-cursor.json)

Node 的底层迭代器用服务端游标读取后续事件；高级接口 `finalResponse()` 读取全部事件来重建最终对象，并向监听器交付游标之后的事件。两条路径的序号、文本增量、消息 ID 与终态均与原流一致。两个客户端收到的原始 GET 正文已逐字节核对。

### Managed Agents 会话的配额失败

Node 7.47.0 经原生 HTTPS 开启会话事件订阅。发送第二个回合返回 202，订阅随后收到 `agent.session.turn.failed`，错误码为 `rate_limit_exceeded`。会话回到 `idle`，配额窗口恢复后使用同一会话得到 42。[设备验收](evidence/serve-responses-errors-20261126/agent-turn-http.json)

| Python SDK | 客户端入口 | 默认模式和严格模式的结果 |
|---|---|---|
| 3.42.1、3.55.1 | `beta.agents.sessions` | 会话、轮次、轮次列表和五个事件的公开字段一致。另一客户查询该轮次得到 404。 |
| 2.8.1 | 通用 `get` 与 `openai.Stream` | 同样的 JSON、事件和 404 可读。此版没有 `beta.agents.sessions` 类型化入口。 |

旧版通用调用须带 `OpenAI-Beta: agents=v1`。传入 `cast_to=dict[str, Any]`，订阅时另传 `stream=True`、`stream_cls=openai.Stream[dict[str, Any]]` 和 `Accept: text/event-stream`。2.8.1 默认模式在收到合法的会话 JSON 后，使用裸 `dict` 会抛出 `ValueError`。通用调用返回普通字典。[可运行的客户端示例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_audit/agent_turn_quota_sdk.py)

Python 验证使用原设备业务的对象副本。原生 HTTP 处理器重新读取四份响应，事件投影与 Node 当时收到的五个事件逐项核对 ID 和类型。使用相应版本的解释器运行 `python -I -B tools/serve_audit/agent_turn_quota_sdk.py`，加 `--strict` 可复核该 SDK 的严格模式。[六组验证结果](evidence/serve-responses-errors-20261126/agent-quota-python.json)

### 工具响应的严格客户端

三版严格 Python SDK 读取了五份真实工具响应。普通函数的 JSON、成功 MCP 的 JSON 和 SSE 均通过。原普通函数是未开启流的后台请求，重放按合同返回 400。2.8.1 在失败 MCP 的错误对象和程序化工具类型上仍无法解析。3.42.1、3.55.1 均通过相应 JSON 和 SSE。旧版错误字段保留全部内容转为 JSON 字符串后，独立 SDK 实验可读回原错误和 38 个事件，原生实现待补。[原始记录和类型定义](evidence/serve-response-cache-retention-20261127/tool-sdk-audit.json)

### Assistants Runs 与工具回填

实测任务让模型调用 `get_release`，从项目发布记录取出版本号 460，按原工具调用 ID 回填并取得最终答案。下表对应同一个真实任务。[原生 TLS 验收](evidence/serve-assistants-20261124/runs.json)

| 操作 | Node 7.47.0 访问原生 TLS | Python 2.8.1、3.42.1、3.55.1 解析留存响应 |
|---|---|---|
| 创建 Run 的流 | 9 个事件，终态为 `requires_action` | 默认和严格模式逐字段一致，可取得原工具调用 ID、函数名及参数 |
| 回填工具结果的流 | 13 个事件，终态为 `completed`，消息正文为 460 | 两种模式均读到原工具步骤完成事件、工具输出与最终消息 |
| 八项 JSON 操作 | 留存 36 个成功响应体，包含创建、查询、取消、列表、更新和步骤读取 | 三版严格类型检查已覆盖这批响应。历史记录只保留了成功状态范围 |
| 错误请求 | 三次错误回填均为 400，跨客户读取 Run 和步骤均为 404，执行中写线程为 409 | 本次 Python 回放只使用了成功请求的数据 |

Python 的 `get_final_run_steps()` 只收集本次订阅收到创建事件的步骤。回填订阅中可从 `thread.run.step.completed` 取得前一个订阅已建立的工具步骤，也可以用 `runs.steps` 按 ID 查询。[JSON 回放](evidence/serve-stored-message-projection-20261125/python-resource-replay.json) · [流回放、版本和输入摘要](evidence/serve-assistants-20261124/python-streams.json)

在留有原始验收目录的设备上，用对应版本 OpenAI Python SDK 的解释器执行下列命令。脚本先检查回执与原始事件的摘要，再把 22 组已解析的事件名和数据编码为 SSE，交给 SDK 的公开流接口。添加 `--strict` 可检查该版本的严格响应验证选项。

```sh
python -I -B tools/serve_audit/assistant_run_sdk.py --workspace /path/to/acceptance-workspace
```

### 后台 Responses 断流后从原 ID 续读

使用随包读取器时，将 `ResponseStreamCursor` 保存在调用方。下表记录六版官方 SDK 在同一份原生 HTTP 回包上的异常。Python 同步与异步、`create(stream=True)` 与 `responses.stream` 的结果相同。 [20 组逐入口记录](evidence/serve-responses-stream-recovery-20261210/http.json)

| SDK | TCP 断流后抛出的异常 | 收到 `object_commit_unknown` 后的错误对象 |
|---|---|---|
| Python 2.8.1、2.33.0 | `RemoteProtocolError` | 读取器的 `ResponseStreamError` 含响应 ID 和错误事件序号 |
| Python 3.42.1、3.55.1 | `APIConnectionError` | 同上 |
| Node 6.34.0 | `create` 抛出 `TypeError`，`stream` 抛出 `OpenAIError` | 读取器的 `ResponseStreamError` 含响应 ID 和错误事件序号 |
| Node 7.47.0 | `create` 抛出 `TypeError`，`stream` 抛出 `OpenAIError` | SDK 抛出 `APIError`，响应 ID 和最后确认序号可从游标读取 |

Python 的同步和异步终态读取器以及 Node 的 `readResponseTerminal` 遇到缺少类型、类型为空或类型为非字符串的事件，会抛出项目的协议异常并保留已取得的响应 ID。带有新类型名的中间事件可继续读取。三个入口均已回放同一份 111 帧的原始压缩流。 [回放与反例](evidence/serve-response-event-type-20261212/after.json)

这份写入结果未知的回包在第 16 号事件报错，所有游标都保留了第 15 号事件。显式查询原 ID 可核对写入结果。主包和独立回退包也各从真实后台工具请求的第 2 号事件续读成功。 [Python 与 Node 调用示例](SDK_METHOD_COMPATIBILITY.md#按原响应-id-恢复中断的流) · [双包 HTTP 记录](evidence/serve-responses-stream-recovery-20261210/packaged.json)

### Responses 失败回包

失败资源和终态事件使用官方枚举表达错误类别。例如，前台生成中途被显式取消，客户收到 `response.failed`、`error.code = server_error` 和 `error.type = explicit_cancel`。原消息保留。正常取消后台作业继续返回 `status = cancelled` 和空错误。内部恢复逻辑按原始故障名分流。

原生 CPU 程序输出的 5 个事件和对应 JSON 已用 Python 2.8.1、3.42.1、3.55.1 的默认和严格模式重放。三个 SDK 的错误模型均拒绝原来的 `explicit_cancel` 公开代码。读取历史持久记录时按同一规则投影，原记录仍可由旧包读取。[测试数据与摘要](evidence/serve-responses-errors-20261126/cpu.json)

```sh
python -I -B tools/serve_audit/response_failure_replay.py --strict
```

真实 TLS 短验一次启动，用时 37.324 秒。Python 3.55.1 严格模式读取旧 Beta 故障、重复取消并从原游标续读，均返回 200。实际前台生成取消后，已编号的正文增量全部送达，最后一个事件为 response.failed。三个响应正文和两个解码后的失败终态均通过官方 HTTP 及本地合同校验。其他客户读取得到 404；原会话续答和独立 Chat 均回答 42。下一步验证主、轻配置接续以及主包与回退包恢复。[验收记录](evidence/serve-responses-errors-20261126/business.json)

Node 7.47.0 对同一份原生五事件流分别使用 responses.create 的异步迭代器与 responses.stream().finalResponse()。两者均保留失败终态、工具调用 ID 和未完成参数，GET 与终态一致。按游标 3 恢复时只送达序号 4，游标 4 处没有新事件；两次均能取得完整的失败对象。复验命令为 `node tools/serve_audit/response_failure_replay.mjs <SDK安装目录>`。[Node 回放](evidence/serve-responses-errors-20261126/node-aggregate.json)

rev530 已发行 Responses 失败分类、取消流序号和旧 Beta 工具输出修复。分别终止模型并触发主网关致命退出后，严格客户端均用原 ID 和游标读回相同的失败正文与终态，跨客户访问为 404，独立 Chat 答 42。主包与回退包各用同一组 36 份实际回包及终态校验封包合同。默认意图保持 STOPPED，发行启动模型 0 次，13 份客户与恢复记录保持完整。[发行与回退记录](evidence/serve-responses-errors-20261126/delivery.json)

### 获取失败流的最终结果

| SDK 与调用 | 收到 response.failed 后 |
|---|---|
| Python 2.8.1、3.42.1、3.55.1，responses.stream().get_final_response() | 抛出 RuntimeError。迭代事件时读取 event.response，或使用 responses.retrieve(id)。 |
| Node 7.47.0，responses.stream().finalResponse() | 返回 status 为 failed 的响应，保留未完成的工具参数。 |

两端的高级恢复方法均拉取完整事件流，再按 starting_after 向调用方分发。游标已在终态时，Python 客户端可用 GET 读取已存结果。[六种 Python 配置](evidence/serve-responses-errors-20261126/python-aggregate.json) · [Node 回放](evidence/serve-responses-errors-20261126/node-aggregate.json)

## Responses 压缩进度与逐事件验证

Python 2.8.1 和 2.33.0 会把 `response.compaction.compacting` 构造成 `ResponseAudioDeltaEvent`，但实例里的 `type` 仍是原始标签。2.8.1 还缺少嵌套压缩输出项类型。需要按类分派时，项目读取器为这两个版本补齐进度和输出项类型。3.42.1 和 3.55.1 直接使用各自 SDK 的事件联合类型。四版都从同一条 111 帧的 Thor 流读到了相同的进度索引、项 ID 和最终加密内容。[原始流](evidence/serve-compaction-business-20261109/automatic.wire) · [源代码](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/serve_responses/compact_client.py)

```python
from openai import Stream
from tools.serve_responses.compact_client import CompactStreamEvent

raw = client.responses.with_raw_response.create(model=model, input=prompt, stream=True)
with raw.parse(to=Stream[CompactStreamEvent]) as stream:
    for event in stream:
        if event.type == "response.compaction.compacting":
            print(event.item_id, event.output_index, event.sequence_number)
```

逐事件表使用 12 条既有 Thor 记录。10 条保留原始 SSE，另外两条分别从已保存的解释器 SDK 事件和失败响应的持久化日志重新装帧。四版 Python 和两版 Node 通过公开的 `responses.create(stream=True)` 各读取全部记录，共 72 个本机 HTTP 请求。另有四个请求验证项目压缩读取器。每个结果都与源事件核对类型、序号和传输字段。对于记录中的 `error`，Node 7.47.0 抛出保留原始错误码和消息的 API 异常，其余五版返回事件。JavaScript 记录的是运行时对象。[源记录和摘要](evidence/serve-responses-event-coverage-20261209/sources.json) · [兼容矩阵](evidence/serve-responses-event-coverage-20261209/matrix.csv) · [验证回执](evidence/serve-responses-event-coverage-20261209/receipt.json)

主包和独立回退包各自封存了相同的读取器。隔离的 Python 进程从每包实际的 `engine/clients` 路径导入模块，四版 SDK 分别重放原始 111 帧，共 8 个额外的本地 HTTP 请求。每次观察到的类型和载荷都与源码回执逐项相同。[封包与读取回执](evidence/serve-responses-event-coverage-20261209/sealed-readers.json)

这批 12 条记录覆盖 44/59 种事件。其余 15 种涉及 Responses 音频与转录（4）、图像生成（4）、MCP 失败（2）、shell 命令与输出（5）。这些行显示 `no_capture`。在仓库根目录运行以下命令可用已经发布的回执重建矩阵。

```bash
python3 -m tools.serve_audit.response_event_matrix --summary
python3 -m tools.serve_audit.response_event_matrix
```

## 工具事件与跨版本历史回放

直接调用离线托管 shell 时，四个 Python 版本用下文的 `CompatibleStreamEvent`，两个 Node 版本用官方读取器。已验证它们按原响应 ID 得到相同的 stdout/stderr 增量、结束载荷和 call_id。 [实测回包与客户端](evidence/serve-hosted-shell-output-20261212/README.md)

在 TypeScript 客户端中可从 `tools/serve_responses/stream_client.mjs` 导入 `CompatibleResponseStreamEvent`，将官方的 `ResponseStreamEvent` 作为类型参数。它为旧版官方 SDK 补齐压缩进度和本地命令事件，保留新版的原生类型。Node 6.34 原声明会在分派 `response.compaction.compacting` 时报 TS2678。6.34.0 与 7.47.0 的新消费者分别从同一条 Thor 原始 SSE 读完 111 帧，均读到序号 3 的压缩项及同一终态。该份 TypeScript 夹具覆盖 49 个事件标签，均通过两版的编译检查。 [可编译示例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-node-compaction-type-20261212/consumer.mts) · [编译与回放结果](evidence/serve-node-compaction-type-20261212/node.json)

rev762 的原生 TLS 入口已读回两条历史工具流。按原序号续读分别得到 9 帧和 33 帧，与完整流的后缀逐帧一致。MCP 拒绝记录保留原调用 ID 和 `mcp_approval_denied` 错误，另一租户读取两条记录均返回 404。该次读回把原始 HTTP 覆盖提高到 49/59。 [当前逐事件矩阵](evidence/serve-stored-tool-wire-20261212/matrix.csv) · [设备回执](evidence/serve-stored-tool-wire-20261212/device.json)

加入音频、转录和托管 shell 输出后，六版 SDK 矩阵已有 55/59 种原始 SSE。Python 2.8.1 和 2.33.0 的旧类型保留 shell 字段；需要按类型分派的调用方可使用 `CompatibleStreamEvent`。 [完整矩阵](evidence/serve-audio-shell-event-matrix-20261213/matrix.csv) · [逐版结果](evidence/serve-audio-shell-event-matrix-20261213/summary.json)

Node SDK 6.34.0 的类型联合缺少本地命令的新增、分片和完成事件。源码中的 `ResponseStreamEventWithShellCommands` 可用于接收官方迭代器并按标签分派。7.47.0 已声明的事件类型会原样保留。两版均通过 TypeScript 5.9.3 严格编译，并从同一份原生 HTTP 流读回命令字符串及其索引。rev774 的主包和独立回退包均携带这份声明。 [可编译示例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-stored-tool-wire-20261212/commands.mts) · [两版编译与执行结果](evidence/serve-stored-tool-wire-20261212/typescript.json) · [双包文件摘要](evidence/serve-assistants-terminal-release-20261213/registration/packages.json)

```typescript
import type { ResponseStreamEvent } from 'openai/resources/responses/responses.mjs';
import type { ResponseStreamEventWithShellCommands } from './tools/serve_responses/stream_client.mjs';

type Event = ResponseStreamEventWithShellCommands<ResponseStreamEvent>;
const events: AsyncIterable<Event> = await client.responses.create({ model, input, stream: true });
for await (const event of events) {
  if (event.type === 'response.shell_call_command.delta') {
    console.log(event.output_index, event.command_index, event.delta);
  }
}
```

原 SDK 记录分别保留了 35 帧本地工具调用和 38 帧 MCP 调用失败。工具的命令分片能按命令索引拼回终态，失败的 MCP 项能按 ID 对回最终响应。12 月 9 日的四版 Python、两版 Node 回放覆盖这两条记录。 [历史矩阵](evidence/serve-response-tool-event-readers-20261209/matrix.csv) · [来源与原回执摘要](evidence/serve-response-tool-event-readers-20261209/sources.json)

在两版旧 Python SDK 上，本地命令的新增、分片和结束事件都可能被构造成音频事件。跨版本回放还有两个影响终态的字段。历史响应保留当时的 `in-memory` 或 `in_memory`，MCP 的错误可能是早期字符串或后来的结构化对象。项目的 `CompatibleStreamEvent` 保留原值与嵌套项类型。四版 Python 对两条原始记录的全部 73 帧均通过严格校验，又各用公开流式接口读取两次。读取器可识别冻结目录里的 59 个标签；托管 shell 的两个输出事件目前只有数据合同用例。[完整回执](evidence/serve-response-tool-event-readers-20261209/receipt.json) · [严格校验用例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_responses/test_compact_client.py)

```python
from openai import Stream
from tools.serve_responses.compact_client import CompatibleStreamEvent

raw = client.responses.with_raw_response.create(model=model, input=prompt, stream=True)
with raw.parse(to=Stream[CompatibleStreamEvent]) as stream:
    for event in stream:
        if event.type == "response.shell_call_command.delta":
            print(event.output_index, event.command_index, event.delta)
```

两份独立原生封包中的实际读取器分别通过四版 Python 验证。每版从每包实际导入模块，各读取压缩、命令和 MCP 失败三条录制，24 个 HTTP 请求的内容与类型均逐帧相同。[封包回执](evidence/serve-response-tool-event-readers-20261209/sealed-readers.json)

从原始回包、SDK 观察和上一版矩阵复核当前结果可运行 `python3 -IB docs/evidence/serve-stored-tool-wire-20261212/verify.py`。12 月 9 日的历史统计可用 `python3 -m tools.serve_audit.tool_event_evidence --summary` 查看。

## 保存的命名空间和函数参数事件

使用 `CompatibleStreamEvent` 读取已保存的跨版本事件时，函数名可能只在相应的 `function_call` 输出项上。参数结束帧带有 `output_index` 和 `item_id`，可据此匹配输出项。发送方提供的函数名会原样保留。Python 2.8.1 也能读取 `namespace` 中的自定义工具、语法和名称。3.42.1 和 3.55.1 继续返回各自 SDK 原有的函数参数结束事件类。

四版 Python 各校验了 14 份记录中的 666 帧。665 帧可以严格解析并保留传输字段。一份后台作业的内部日志含有原始错误码 `background_execution_interrupted`，四版公共类型都拒绝这一帧。已有原生公开失败响应返回 `server_error`，四版都能严格读取。另用三个已保存的设备响应和这份公开失败响应做了 16 次本机 HTTP 回放，每版收到 182 帧。[严格校验与回放](evidence/serve-historical-event-types-20261209/receipt.json)

### 可选 MCP 工具目录失败

主包和独立回退包分别由 Python 2.8.1 与 3.55.1 发出 Responses 流式请求。两次都收到了 `response.mcp_list_tools.failed`，按响应 ID 读回原失败项，工具执行次数为零。各自随后在同一代模型上通过 Chat 回答 42。两个原始流又经六版 SDK 的 12 个 HTTP 请求读取，四版 Python 的项目读取器另经 8 个请求校验原始字段。累计观测 49/59 种事件，10 种仍缺实机回包。[逐项对照](evidence/serve-optional-mcp-isolation-20261209/matrix.csv) · [实机记录](evidence/serve-optional-mcp-isolation-20261209/business.json)

合并可选 MCP 目录故障和代码解释器的原始事件后，六版 SDK 的 354 个对照项中，59 种事件有 44 种保留直接 SSE、49 种有实测记录。10 种仍缺实测回包。 [累计逐项对照](evidence/serve-responses-interpreter-visibility-20261209/events/combined.csv) · [两组回包的来源](evidence/serve-responses-interpreter-visibility-20261209/events/combined.json)

## 程序化 Code Interpreter

[rev768](evidence/serve-container-count-release-20261212/issued.json) 提供直接 Code Interpreter、凭据隔离和修复后的工具输入计数。[rev770 主备两包](evidence/serve-python-runtime-release-20261212/issued.json)已交付程序化 Python 子调用。

Node 6.34.0 可在运行时读取这类响应，其 TypeScript 输出联合缺少 `program` 与 `program_output`。源码客户端可从 `tools/serve_responses/stream_client.mjs` 用 `import type` 导入 `ProgramResponse<Response>` 与 `ProgramStreamEvent<ResponseStreamEvent>`，在详情、输出项和终态事件里按标签读取程序及 Python 子调用。Node 7.47.0 可以直接使用其 SDK 原类型。两版严格编译的消费者均读取同一项目内容和 36 帧，四种错误写法均被编译器拒绝。 [消费者](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-program-python-sdk-20261212/node-types/consumer.mts) · [逐版结果](evidence/serve-program-python-sdk-20261212/node-types/node.json)

程序化 Python 的同一份真实响应已由四版 Python 和两版 Node 默认读取器读出，36 帧连续。Python 2.8.1 和 2.33.0 的原生严格类型各拒绝 7 帧，随包程序化类型可读详情与全部 36 帧，也能拒绝缺少父调用 ID 的反例。 [六版回放](evidence/serve-program-python-sdk-20261212/README.md)

声明授权 programmatic 时，程序可以调用 `tools.code_interpreter({code})`，返回 `{logs, error}`。公共 Python 项包含标准的 `id`、`container_id`、`code`、`outputs` 和 `status`。客户端按标准 include 选项读取日志，使用原程序前缀续跑时服务端核对既有结果。Python 3.55.1 与 Node 7.47.0 对同一真实响应完成读回与回放。 [实测](evidence/serve-program-python-20261212/README.md)
