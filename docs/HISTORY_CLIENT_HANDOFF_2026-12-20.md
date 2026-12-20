> **历史快照** · 主线 `2c368ec5f6df8df49680af48461b0cd7d8b53a92` 的原文节选。按任务签发时的摘要查找当时的检查项目、回退限制与证据。
> 新任务请读[选择和核验客户端](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)。同页链接在末尾转到现行手册。

# 2026-12-20 独立客户端历史版本与回退

## SDK 兼容矩阵第 7–50 行

当前独立包 [`180773aa8869`](evidence/serve-deferred-mcp-20261220/README.md) 按原请求、可见历史和发现顺序核对延迟加载的 MCP 服务。
回退至 [`11c16590b875`](evidence/serve-mcp-declaration-20261220/README.md) 时另查目录生效顺序、发现目标和同名策略。该版在移交 MCP 审批或回执前核对原声明。保留每轮提交的工具和审批提案，冲突时按[中断对账步骤](#整轮中断后的-mcp-对账)处理。
回退至 [`6fc2bc7726b8`](evidence/serve-response-operation-20261220/README.md) 时由应用另查 MCP 声明。该版在交出 Responses 工具或回答前核对原请求显式给出的 `metadata`、`store` 和 `background`。
三者显式为 `null` 时分别按空对象、开启和关闭核对。普通读取只比对提供的选项。按键查回仍需完整原请求，省略的选项也按缺省值检查。
首个回包就有冲突时，不能将其中的 ID 当作已经确认的任务。续流保留上次已确认的游标，先核对原请求和操作记录。
回退到 [`8758cc57df03`](evidence/serve-response-tools-echo-20261220/README.md) 时应用须另查这三项。该版会核对显式提交的函数、自定义工具及回包声明。
回退至 [`547eb39869f8`](evidence/serve-response-action-refusal-20261220/README.md) 时应用须另查声明。该版会核对拒答与明确终答。
回退至 [`49cd3d552bcc`](evidence/serve-response-resume-input-20261220/README.md) 时，应用自行核对这些冲突。该版在续读前核对原输入、工具回填和生成选项。在途任务保留签发检查点的版本。
沿用 [`5bad7f73ba83`](evidence/serve-chat-stored-presence-20261220/README.md) 的已存 Chat 正文检查，恢复时核对原请求是否允许省略正文。
该包支持 [Node 读取压缩窗口](SERVE_ACCESS.md#node-读取压缩窗口)，包括用户 ID 和工具历史。
两种语言均按[原生网页合同](evidence/serve-node-compact-history-20261220/README.md)核对会话追加查回的图片类型、来源与尺寸。
Node 查回带数字尺寸的网页历史时需支持 JSON 解析器的 `context.source`（Node 22 及以上）。
解码会改变整数值时停止，保留最后一次已确认的记录。Python 的整数字面量按原值判断。
新版 [Node 读取器](evidence/serve-compact-replay-20261220/README.md)在续接前拒绝带 `status` 的自定义调用与结果。
旧 HTTP 存档可单独交给 `inspectCompactArchive` 核对。回退至 `2529b55afa00` 后应用要自行拒绝这类字段。
再回退到 `4dd3b90b4dec` 时，请另核网页结果。遇到只有 `id` 的旧式命令结果，保留原上下文。
上述独立包的 Responses 恢复入口先[检查原始 HTTP 响应](evidence/serve-response-wire-20261220/README.md)。
普通和 beta 读取、按键查回及后台取消都要求 200 和正确的媒体类型，拒绝分段标记。JSON 需为
UTF-8 且字段名唯一，涵盖会话与已存 Chat 的写入查回。Node 额外暂存一份 JSON。
按键恢复和断点续读时，官方 SDK 的[事件流逐条核对原文](evidence/serve-sse-wire-20261220/README.md)，
包括 UTF-8、重复成员、事件名与类型、序号和完整分隔符。单条事件规范化后上限为 96 MiB。
只在流开头接受一个 BOM。完整的尾部心跳和重试控制行可以直接结束。请勿给 `[DONE]` 加上错误事件名。
失败时保留原操作、ID 和最后确认的游标，不要重发写入或执行未经核验的工具。
已读输出片段要等最终快照核验后才能推进公开游标。只提供解码后对象的适配器无法检查原文。
两轮项目资料查询使用同一提交的示例和读取器。首轮 HTTP 响应不合规时不执行工具。
回答流异常时保留操作目录，示例会按已确认的 ID 或原键恢复，避免重复查询项目记录。

回退到 `5a8b05d4b931` 后另查流式事件原文。更早的 `c0d51522cae4` 还需另查 HTTP 状态、媒体类型、分段标记和 JSON 原文。
以上四包的恢复入口沿用[六版 SDK 已验证的行为](evidence/serve-recovery-identity-20261220/README.md)，
交还首次 401，涵盖按键查回、读取、续流、后台取消和存储写入查回。遇到 401 先核对身份和
原操作的状态，不要直接重发。调用方原客户端的认证刷新策略不变。SDK 内部接口变化后需复验。
使用更早的 `c4c7f2924e38` 时用静态 API Key，工作负载身份可能重发。以上五版均可在
[会话追加查回](#会话追加查回与原结果)时核对 15 类公开原件，均在[工具发现后中断](#托管检索或执行已返回后发生中断)时核对原声明、调用与结果。
沿用 `abf5ea204622` 的[命令和补丁原件核对](#会话追加查回与原结果)。
保留 `8b83d095098b` 的[命令和解释器片段核对](#托管检索或执行已返回后发生中断)。
保留 `3d1bd144a411` 的[托管命令结果归属检查](#托管命令结果的归属)。
沿用 `259d2e7fea06` 的[结构化回答与过程消息](#结构化回答与过程消息)检查。
保留 `f4366c62ec53` 的[会话追加查回与原结果核对](#会话追加查回与原结果)。
沿用 `9e8691156593` 的[整轮中断后的 MCP 对账](#整轮中断后的-mcp-对账)及[托管工具记录核对](#托管检索或执行已返回后发生中断)。
沿用 `b0ac63a4f440` 的 [Responses 失败前消息核对](#已收到文字后响应失败)，
保留 `8f15aaca9f96` 的[非成功终态工具检查](#失败或截断时核对已见调用)。
保留 `209f4f43c681` 的 [Responses 续流输出核对](#responses-的-beta-恢复与断点续读)
和 `fcc4d7cfffaf` 的 [Chat 流式工具名称检查](#chat-流式工具的名称绑定)。可配合 rev794 使用。

## SDK 兼容矩阵第 86–108 行

[Responses 独立客户端](evidence/serve-sdk-beta-recovery-20261219/README.md) `18cf19d97828` 支持 beta 创建查回、按 ID 查询、单次取消和按游标续流。单次写入助手另取同提交源码。[SDK 兼容索引](evidence/serve-sdk-beta-recovery-20261219/sdk.csv)按方法、完整路径和版本关联[3,704 条恢复记录](evidence/serve-sdk-beta-recovery-20261219/matrix.csv)。保留前 2,774 条，新增 930 条离线观测。20 个方法仅验证了单次发送，见[丢失响应后的选择](#单次发送后如何核实结果)。六版 SDK 通过 L1，未改动设备 rev794 或主备包。参见[恢复调用示例](#responses-的-beta-恢复与断点续读)。

[Evals 独立读取器](evidence/serve-eval-wire-20261220/README.md) `98b73b2c1d2d` 按原键查回时只发一次，保留首次 401。
Python 用 [checked_eval_reads](SERVE_ACCESS.md#evals-读取与分页) 读取详情和各页，Node 用现有读取器。
六版 SDK 的 1,170 组查回、350 组读取和 72 组身份对照通过。保留[用量和评分校验](evidence/serve-eval-model-usage-20261218/README.md)的 2,310 组判定。
可配合 rev794 使用。设备主备包与 Chat、Responses 独立包均未变。回退到 `20f793f7d67a` 时改用静态密钥，并另行核验原文。

独立包 `01ffa746ff19` 统一检查[会话引用回执的 29 类公开条目](evidence/serve-conversation-public-shapes-20261218/README.md)，包括内建工具、消息标注和推理记录的嵌套字段。保留可扩展的工具参数、媒体脱敏和调用绑定。可配合 rev794 使用，设备包未替换。

独立包 `878d1ee655ef` 的[会话追加查回](evidence/serve-conversation-tool-receipts-20261218/README.md)会拒绝直接调用与结果串配、重复答复及 MCP 审批标识不一致。允许只归档结果或先给出显式结果。查回成功不授予工具执行权限。可配合 rev794 使用，设备包未替换。

独立包 `175179841a66` 的 [Chat 读取器](evidence/serve-audio-source-routing-20261218/README.md)核对标签后的音频格式，拒绝将 AAC 或 FLAC 当作 MP3。六版 SDK 的 200 组对照中，120 次误收已修正。可以独立更新读取器。实际解码仍依赖服务端。

独立包 `c27d2eaf93ed` 的 [Assistants 流式读取器](evidence/serve-assistant-file-integrity-20261218/README.md)会拒绝普通正文冒充文件引用、无效文件 ID 和重复标注。旧式空标注必须紧接对应文件标记。允许同一文件在不同位置出现。可配合 rev794 使用，设备包未替换。

独立包 `d2d0161eb736` 的 [Responses 文件检索](evidence/serve-file-search-identity-20261218/README.md)会拒绝无效文件 ID，以及同一响应内对同一文件的冲突命名。隐藏结果时仍核对标记和名称。核查引用是否来自先前命中需要选择 `file_search_call.results`。可配合 rev794 使用，设备包未替换。

独立包 `9dadaf19ed9e` 的 [Chat 历史引用](evidence/serve-chat-citation-history-20261218/README.md)按整包预算校验。生成结果仍限每条消息 4,096 条引用。Node 发送前也计入对象键、预检外层和恢复标记。请求总计最多 65,536 个 JSON 键和值。rev794 设备包未替换。

独立包 `ffe175d965f1` 的 [Chat 元数据写入查回](evidence/serve-sdk-chat-receipts-20261218/README.md)复用普通 Chat 读取规则，检查每个选择项、消息、工具调用、结束原因和用量，并保留原回复顺序。保留完整解包目录。协议错误时原写入可能已生效，保留原键核对目标，不自动补写。可独立配合 rev794，设备随包客户端未改。

独立包 `ade4bd532cc4` 的 [会话追加查回](evidence/serve-sdk-reference-receipts-20261218/README.md)核对引用条目的必填字段、消息、媒体与工具结果。ID 相同但回包残缺时，Python 和 Node 均报告协议错误。首次写入可能已生效。保留原键并检查会话状态，不自动补写。可独立配合 rev794，设备随包客户端未改。

## 有限队列第 82–109 行

**当前独立客户端**　[新包](evidence/serve-deferred-mcp-20261220/README.md) `180773aa8869` 核对延迟加载 MCP 的激活顺序和发现结果。升级和回退时保留每个在途任务的签发版本。
回退到 [`11c16590b875`](evidence/serve-mcp-declaration-20261220/README.md) 时另查目录生效顺序和搜索结果。该版核对 Responses 的 MCP 工具声明、准入与审批策略。
回退到 [`6fc2bc7726b8`](evidence/serve-response-operation-20261220/README.md) 时由应用另查 MCP 声明。该版核对显式任务标签、保存和后台选项。
回退到 [`8758cc57df03`](evidence/serve-response-tools-echo-20261220/README.md) 时由应用另查上述三项。该版在交付工具前核对函数和自定义工具的回显。
回退到 [`547eb39869f8`](evidence/serve-response-action-refusal-20261220/README.md) 时另查函数及自定义工具声明。该版会核对主助手拒答和明确终答。
回退到 [`49cd3d552bcc`](evidence/serve-response-resume-input-20261220/README.md) 时应用另查上述冲突。该版在续读前核对原输入与生成选项。项目查询的回答检查需采用当前完整源码。
回退到 [`5bad7f73ba83`](evidence/serve-chat-stored-presence-20261220/README.md) 时应用自行核对原输入和选项。该版可区分已存 Chat 的必填正文缺失和显式空值。已登记 rev794 仍须使用唯一完成 ID。
回退到 [`2f7e96524458`](evidence/serve-implicit-targets-20261220/README.md) 时应用先核实原始正文。该版查回追加结果时，会在自动匹配前检查此前的调用键与父程序。
回退到 [`cc4162a9b158`](evidence/serve-call-history-20261220/README.md) 时由应用核对追加页内的歧义。该版核对新动作与可见历史的调用 ID。
回退到 [`0665e2462fe0`](evidence/serve-structured-dispatch-20261220/README.md) 时应用自行核对跨轮调用键。该版仍检查结构化终态、待处理动作和其他输出。
回退到 [`7de5ebd670d9`](evidence/serve-compact-replay-20261220/README.md) 时应用自行核对整批输出。以上各版均在 Node 续接前拒绝带内部状态的自定义调用和结果。
回退到 [`2529b55afa00`](evidence/serve-node-compact-history-20261220/README.md) 时另查自定义工具的内部状态。该版可核对网页图片与旧式命令。
再退到 [`4dd3b90b4dec`](evidence/serve-node-compact-tools-20261220/README.md) 时，旧式命令保留原上下文，网页结果另核来源与尺寸。
上述版本及 [`23f93f8babc8`](evidence/serve-sse-wire-20261220/README.md) 均核对 Responses 恢复流的事件原文。异常时保留最后确认的游标，不执行未核验的工具。
旧包 [`5a8b05d4b931`](evidence/serve-response-wire-20261220/README.md) 须另查事件原文。这些版本的恢复入口均检查 HTTP 响应和普通 JSON，交还首次 401，支持 15 类会话原件。
更早的 [`c0d51522cae4`](evidence/serve-recovery-identity-20261220/README.md) 还要手动核对状态、媒体类型、分段标记和 JSON 原文。
更早的 [`c4c7f2924e38`](evidence/serve-appended-discovery-20261220/README.md) 在工作负载身份模式可能重发，使用该版时需改用静态 API Key。
两版均在失败、截断或取消后检查工具发现结果与可见声明，均可按原件核对会话中的命令与补丁。
两版均核对中断前的命令片段、解释器输入和历史结果。
两版均核对命令归属，区分[过程更新与结构化回答](evidence/serve-structured-phase-20261219/README.md)，
可按原记录[核对会话追加回执](evidence/serve-original-result-recovery-20261219/README.md)，
保留[中断前后的 MCP 与托管工具结果核对](evidence/serve-mcp-interrupted-20261219/README.md)、
保留[失败前已见消息](evidence/serve-failed-messages-20261219/README.md)、
[中断工具回执](evidence/serve-interrupted-call-20261219/README.md)、[进度断点续流检查](evidence/serve-responses-progress-20261219/README.md)与 [Chat 工具名称绑定](evidence/serve-chat-tool-name-20261219/README.md)。
[Chat 断流后按原键查回](evidence/serve-chat-stream-prefixes-20261220/README.md)已核对 6 组流的恢复边界。两组有实机原键查询记录，另四组为离线重建。
沿用[上版 Responses](evidence/serve-sdk-beta-recovery-20261219/README.md) 的 beta 查回、按 ID 查询、单次取消和按游标续流。
单次写入助手另取同提交源码。六版 SDK 通过 L1，未改动设备 rev794 或主备包。本地核验包摘要约 1 分钟。

## 原文同页链接

### 单次发送后如何核实结果

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)

### Responses 的 beta 恢复与断点续读

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)

### 失败或截断时核对已见调用

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#失败或截断时核对已见调用)

### 托管检索或执行已返回后发生中断

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#托管检索或执行已返回后发生中断)

### 托管命令结果的归属

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#托管命令结果的归属)

### 整轮中断后的 MCP 对账

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)

### 已收到文字后响应失败

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#已收到文字后响应失败)

### 结构化回答与过程消息

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息)

### 会话追加查回与原结果

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)

### Chat 流式工具的名称绑定

[查阅现行说明](SDK_METHOD_COMPATIBILITY.md#chat-流式工具的名称绑定)
