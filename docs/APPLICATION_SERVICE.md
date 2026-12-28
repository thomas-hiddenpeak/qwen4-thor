# 应用服务层与 OpenAI 兼容矩阵

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

> **本机 rev800** 的[设备交接](evidence/nvfp4-device-20261229/README.md)包含两种容量的验收依据、实测工具业务、故障恢复和媒体边界。
> Python 和 Node 客户端从独立渠道取得。方法统计引用上次声明核对，未对本批重新执行完整方法矩阵。
>
> **保留的 rev796** 的[两份登记包](evidence/serve-tool-registration-20261224/registration/packages.json)均包含文件创建查回、已存 Chat 条件读写、ChatKit 会话状态、媒体与工具历史修复。下文的 rev794 限制供旧环境对照。线上先核对服务声明和客户身份，查不到结果时保留未决操作。
> [交付范围与回退](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制) · [客户端搭配](SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)

### Agent 会话断线后的写入

[Agent 会话写入重试](evidence/serve-agent-session-retry-20261218/README.md)通过源码 L2。原生入口已转发重试计数。创建和更新遇到自动重试返回 409，事件只能凭相同会话、相同键和相同内容的成功回执确认。取消回执只指向原轮次。rev794 主备包尚无此保护。Agent 会话写入须关闭 SDK 和代理自动重试，断线后先查会话、轮次和条目。可用 Python 的 `client.with_options(max_retries=0)` 或 Node 的 `client.withOptions({maxRetries: 0})`。正数计数缺少匹配回执时返回 `409 stored_write_outcome_unknown`，响应头 `X-Should-Retry: false`。未标记的请求仍按新提交处理。同版原生入口和可选 nginx 配置均已验证。自有入口须透传 `X-Stainless-Retry-Count`、事件的 `Idempotency-Key` 及响应的 `X-Should-Retry`。仅看能力字段 `agent_session_write_retry` 无法排除旧入口漏传。

从[兼容矩阵](#api-兼容矩阵)查字段和行为，从[设备登记](STATUS.md#当前实际默认)查部署身份，
从[客户端版本](SDK_METHOD_COMPATIBILITY.md)查随包与独立更新。下文带 rev 的条目保留各版本验收时的结论。

### 会话删除中断

[会话删除重试保护](evidence/serve-conversation-delete-retry-20261218/README.md)通过源码 L2。两次迟到的 DELETE 均收到 409，重新加入的工具结果和更新后的会话仍可读取。模型据此回答了实际发行号 794。rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。Python 可用 `client.with_options(max_retries=0)`，Node 可用 `client.withOptions({maxRetries: 0})`。任何版本遇到中断或 `409 stored_write_outcome_unknown` 都要先按原租户读取当前状态，协调并发写入后再决定是否发起新删除。启用前检查 `conversations.delete_retry`。外部入口应透传请求头 `X-Stainless-Retry-Count` 和响应头 `X-Should-Retry`。缺失或零计数视为新的删除请求。

### 核对上传和批次文件

Python 和 Node 可以[在一次操作中固定 SDK 配置](SDK_METHOD_COMPATIBILITY.md#多步核对文件时固定客户端配置)。
请给动态凭据提供方绑定原租户。核对失败时保留原记录，恢复同一入口后重新读取。

### 上传完成响应丢失

rev794 使用原操作记录对账，保留未决状态。需要切换到另一服务包查回取消时，先确认两包通过[双向交接检查](evidence/serve-file-cancel-handoff-20261223/README.md)。支持创建回执的新版入口可用[上传文件核验](SDK_METHOD_COMPATIBILITY.md#核验丢失完成响应的上传文件)确认原会话、已知文件身份及实际内容。仅凭已完成状态不能证明文件仍可读。不要据此重交分片或执行下游操作。

### 文件列表自动缩页

可用[独立工具仓源码](SDK_METHOD_COMPATIBILITY.md#工具仓源码客户端)或原引擎检出，
保留同版 `files_client`、`write_client`、读取器及传输模块。四份客户端归档均未包含 Files 分页助手。
[容器与文件列表](SDK_METHOD_COMPATIBILITY.md#跨页读取容器与文件列表)固定一次遍历的项目配置。
Python 检出共享传输默认头变化时停止。已交付的页面仍按原游标处理，勿把中断当作结束。

使用[新版分页助手](evidence/serve-files-page-identity-20261220/README.md)时，普通密钥和工作负载身份都保留首次 401。
先核对当前租户和身份，再从已确认的游标续读。Node 使用支持 JSON 数字原文的 22 或更新版本。
`created_at` 必须是 0 至 9,007,199,254,740,991 的精确整秒。可以使用小数或指数写法。
例如 `20e-1` 表示 2 秒，而 `1e-400` 不能当作零秒。异常页不交付，也不继续请求。
退回 `e12e18ffa` 时，Node 使用普通密钥，调用方另查原始排序值。

遇到 `503 file_list_memory_exhausted` 时先[核对重试指示](evidence/serve-files-retry-directives-20261217/README.md)。`Retry-After` 的整数秒或 `Retry-After-Ms` 的整数毫秒最多等待 1 秒，单次遍历最多等待五次。等待超过 1 秒、HTTP 日期、重复或冲突的指示直接返回原错误。Python 可取消异步任务，Node 可用 `signal` 中断等待。只有观察到完整的错误正文才会缩页。

读取器先[检查成功回包](evidence/serve-files-complete-pages-20261217/README.md)再交出页面。HTTP 206、带 `Content-Range` 的 200、混合媒体类型、非法 UTF‑8 或重复 JSON 字段会停止读取。每页限额为 64 KiB 加每个 `limit` 名额 8 KiB，按解码后的正文累计。协议错误不会自动缩页或推进游标。

在仓库根目录使用现有 OpenAI 客户端。每页处理成功后再持久化 `last_id`，
重开时把最后一个成功游标作为 `after`，继续使用相同的租户、用途与排序。

```python
from tools.serve_responses.files_client import iter_file_pages, iter_file_pages_async

for page in iter_file_pages(client, purpose="user_data", limit=100):
    print([row["id"] for row in page["data"]])

async def list_ids(async_client):
    async for page in iter_file_pages_async(async_client, purpose="user_data", limit=100):
        print([row["id"] for row in page["data"]])
```

```js
import {iterFilePages} from './tools/serve_responses/files_client.mjs';

for await (const page of iterFilePages(client, {purpose: 'user_data', limit: 100})) {
  console.log(page.data.map(row => row.id));
}
```

这两个[仓库内助手](evidence/serve-file-page-recovery-20261217/README.md)仅为当前读取关闭 SDK 自带重试。收到
`503 file_list_memory_exhausted` 时，首次将页长减半并限制到最多 16 条，
此后沿用缩小后的页长，再遇同一错误继续减半。单条失败、明确禁止重试或
其他错误时直接抛出。不会自动从头读取失效游标。Node 可传 `signal` 取消。
遍历会保留已见 ID，不能保证跨请求快照。旧包 rev794 未提供此错误码。

### beta 删除与向量搜索后断线

应用可按[原 ID 查询可见性或活动时间](SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)。
404 不代表成功删除。活动时间也不能证明搜索已执行。使用新版单次写入助手以避免 Node 分页入口重发。
Responses 使用[核对原始 HTTP 响应的读取器](evidence/serve-response-wire-20261220/README.md)，以免把分段或冲突的结果当作完整回答。

### 从 Chat 回复继续请求

启用 `logprobs` 时，两端读取器在发起断线恢复请求前先核对已收完整事件的[对数概率](SDK_METHOD_COMPATIBILITY.md#核对-chat-对数概率)，拒绝非零下溢并保留正常的负数舍入。

JSON、SSE 和按键查回的元数据写入回执应使用同一套[生成字段检查](SDK_METHOD_COMPATIBILITY.md#核对-chat-生成字段)。保留完整回执，避免先转成普通浮点数而丢失序号或用量的原始精度。

### 带引用的 Chat 历史

[引用位置](SDK_METHOD_COMPATIBILITY.md#核对-chat-引用位置)按完整原文中的 Unicode 码点计算，包含交错的拒答片段。保存原始响应和消息页，使用同一版客户端恢复对话及查回元数据写入结果。

### 取消确认丢失后的任务查询

Responses 后台任务[按创建键或 ID 查回](SDK_METHOD_COMPATIBILITY.md#按创建键或-id-查回)时，保留创建时的工具和审批记录。任务运行中即可核对已发布的程序子调用和 MCP 回执。JSON 检查失败后只沿用原先已确认的任务 ID。使用[流式断点](SDK_METHOD_COMPATIBILITY.md#流式断点的任务归属)时，前序响应和原始工具派发 ID 均不能用作当前任务。核对终态和断点所属的前序响应或会话后再沿用。

[读取或按键查回前](SDK_METHOD_COMPATIBILITY.md#查回前核对本地原件)，独立客户端会先排除与前序响应、程序派发或原始回填记录的已知冲突。首次按键查回才发现 ID 冲突时，不使用该 ID。

Responses 后台任务可在[发送前核对本地记录](SDK_METHOD_COMPATIBILITY.md#发送取消前核对本地记录)。普通和 beta 入口都只尝试一次取消。回复丢失或归属不符，按原目标显式 GET，保留真实状态。

Batch、Evals 运行、Threads 运行和向量库文件批次可用[单次状态查询](SDK_METHOD_COMPATIBILITY.md#取消后读取一次当前状态)。
按原目标核对父对象与任务，区分取消、等待和其他终态。查不到时保持未知，避免重复取消。
[六版 SDK 的组合检查](evidence/serve-cancellation-readback-20261220/README.md)复用原生记录。

Batch 有产物时可[一次接收文件和索引](SERVE_ACCESS.md#一次取回-batch-文件和行索引)，再[核对 Chat 或 Responses 生成行](SERVE_ACCESS.md#核对-batch-的-chat-和-responses-生成行)。完整源码助手校验原始输入和结果字节，保留拒答与非成功终态。工具由应用授权并核对执行记录。

### ChatKit 取消后查状态

管理端在取消响应丢失后，可先检查当前服务的 `chatkit.session_status` 声明。
支持该扩展时，用签发会话的项目凭据和 `OpenAI-Beta: chatkit_beta=v1` 调用
`GET /v1/chatkit/sessions/{session_id}/status`。不带查询参数或请求正文。
服务返回 `object`、`id`、`status` 和 `expires_at`，读取不会取出会话密钥、使用浏览器额度或续期。
有效期结束后，状态元数据最多再保留 24 小时。已取消的状态在此期间仍为 `cancelled`。
跨租户和不可见的记录均返回 404。会话状态不保证密钥可用，也不能证明某次取消已执行。

直连 `serve` 时，[新版 HTTP 处理](evidence/serve-chatkit-session-cache-20261220/README.md)
在会话创建、取消和状态查询的响应中发送 `Cache-Control: no-store`，包括识别会话路径后的常规错误及固定缓冲区的 500、503。
使用可选 nginx 前置时，升级后重新生成配置。上游已给出禁存指令时，新配置不会再追加一次。
请让客户端和代理遵守此响应头。升级时清除已有缓存，避免把旧的 `active` 当成当前状态。
使用旧版直连时，显式禁用这些路径的缓存。

[源码短验](evidence/serve-chatkit-session-status-20261220/README.md)覆盖真实 TLS 取消和查回。
rev794 主备包没有此入口。按[客户端指引](SDK_METHOD_COMPATIBILITY.md#核对-chatkit-会话状态)保留未决操作，避免再次取消。

### Responses 工具用量与恢复

Python 和 Node 在交付工具、返回后台轮询状态和确认事件之前检查回包中的用量。
[托管工具用量](SDK_METHOD_COMPATIBILITY.md#恢复时核对工具用量)仅用于响应，与模型、审核用量分别核对。
rev798 没有托管计费报告，rev800 也未验收供应商计费结果，缺省仍能读取。项目不根据可见搜索动作生成账单。

### Responses 省略的推理输入

[`input_transformations`](SDK_METHOD_COMPATIBILITY.md#核对跨轮省略的推理条目)已完成源码短验。rev798 尚未包含，rev800 未完成相关主备恢复组合验收。
服务仅在 `current_turn` 确实移除历史推理时列出客户可见的原始条目 ID。
来源按归并后的消息位置判定。内部补回的私有前缀、未贡献内容的空条目和其他原因的裁剪不计入。
排队恢复核对已存事件、快照与解析后的历史。续流会核对游标之前的事件。
[独立客户端](evidence/serve-turn-client-20261228/README.md)交付工具前核对可见的省略来源和顺序。
前台 JSON 创建可按 SSE 从头查回，后续读取沿用已核验游标。后台 SSE 查回仍须在创建时指定 `stream=true`。
保留原请求、签发包与断点。仅凭前序 ID 无法重建隐藏历史。

### Responses 后台窗口的执行边界

[HTTP 后台选项](SDK_METHOD_COMPATIBILITY.md#responses-后台窗口与原键查回)已通过 L2 源码短验。rev798 尚未包含，rev800 未完成相关主备恢复组合验收。
同一客户内，已可执行的作业按 `soonest`、`2h`、`8h` 排序。同档优先接续上一次调度的关联标识。
先轮转客户，再应用偏好。当前合格队首最多让行一次。重启后不保留临时偏好和让行记录。

窗口只会缩短执行期限。仍取服务超时、适用的 Batch 截止和已存恢复期限中的更早者。
准入、取消和速率等待仍生效。窗口不保证完成时间，也不涉及云端折扣。
先在主备两端核验队列恢复和按键查回，再对外启用。回退到不识别新字段的版本前停止接收新作业，
等待在途任务结束或经确认取消。保留匹配的程序、原记录和快照处理未决操作。

### 后台回答的取消结果

取消可能返回已完成的回答，也可能返回含已完成工具的取消记录。按[回包来源](SDK_METHOD_COMPATIBILITY.md#核对取消返回的工具结果)核对文件检索、网页来源和解释器日志。
即使发起订阅时隐藏了这些字段，取消回包也可能包含原文。限制访问和日志留存。网页图片另用 GET 选择。取消状态下不派发工具。

### 取消后台任务时内存不足

独立包 `c8692a12ecbe` 在后台流结束后[核对已收片段与查询结果](evidence/serve-cancelled-stream-binding-20261217/README.md)。取消时可保留部分文本和工具参数，调用选择器不分派工具。应用须传入原请求并使用原租户。没有收齐流式事件时，查询仅核对实际观察到的片段。

当前源码可以在[大记录无法读取时](evidence/serve-owned-response-cancel-20261217/README.md)取消同租户、已受理的本进程后台任务。普通写入因余量不足在提交前被拒时，存储进程可[直接提交原检查点](evidence/serve-durable-response-cancel-20261217/README.md)并释放任务槽。收到 `503 response_cancel_pending` 和 `X-Should-Retry: false` 后停止重发。保存原 ID，稍后用相同租户显式 GET 核对结果。存储本身失能或事务提交前进程退出时，持久取消仍未确认。旧版 rev792 尚未包含这两项修复。

独立包 `c918831957b5` 支持[单次取消后台回答](evidence/serve-cancel-recovery-matrix-20261217/README.md)，保留真实终态，出错后应用可按原 ID 查询进度。若上游代理移除 `X-Should-Retry`，仍会关闭本次 SDK 自动重试。目标 ID 在发送前由应用确认。

当前源码对 `POST /v1/responses/{id}/cancel` 的[终态回包](evidence/serve-response-cancel-memory-20261217/README.md)检查可用内存。收到 `503 response_read_memory_exhausted` 和 `X-Should-Retry: false` 时，停止重发取消。余量恢复后使用原租户 `GET /v1/responses/{id}`。原任务可能已完成，也可能确实被取消。其他 503 仍可能早于取消信号。旧版 rev792 尚未包含本项检查。

### Responses 的 MCP 选择

[提交前核对 MCP](SDK_METHOD_COMPATIBILITY.md#mcp-工具目录与审批)时使用服务器标签和可选工具名。创建与计数都检查已给出的声明、调用方限制和可见目录。目录缺失、上次发现失败或更换目标与策略时，交由服务确认最新目录。请按[服务地址与参数说明](evidence/serve-mcp-targets-20261221/README.md)检查过滤后目录的全部工具。不要把只读提示当作执行或自动重试许可。

### Responses 的程序工具和函数选择

[提交前检查](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)区分程序工具和同名公开函数。选择解释器时确认允许直接调用。把容器和调用方放在声明中。混合允许列表只放选择项，创建和计数使用同样的写法。

[原生服务源码](evidence/serve-public-search-callers-20261221/README.md)在自动或禁用工具选择时也会检查解释器调用权限。搜索按类型选择。使用同名公开函数时，先声明该函数并按函数名选择。没有公开声明时不能用本次内部生成的搜索名代选。

### Responses 的搜索选择

[创建与计数的源码预检](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)按普通网页、预览网页和文件三类检查声明与选择。带日期的名称在同类内通用。服务端仍负责解析未提供的历史与实际资源。

### Responses 的 Shell 与补丁选择

源码中创建与计数共用[提交前的工具检查](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)。先声明可直接调用的工具。固定 SDK 可直接选择 `shell` 和 `apply_patch`，使用 `local_shell` 时传单项必选列表。

### Responses 的计算机操作

从[已验源码](evidence/serve-native-computer-20261221/README.md)构建的服务可声明 `computer` 有序动作或 `computer_use_preview` 单动作，支持注册、计数、流式查回和截图续答。识别截图需 `--allow-media --max-seq 1`。旧版 rev794 不含本项。
[接入方](SDK_METHOD_COMPATIBILITY.md#核对计算机动作)须逐项审阅动作、取得必要授权、核对待确认项并控制截图披露。服务和独立读取器都不操作桌面。[源码预检](SDK_METHOD_COMPATIBILITY.md#responses-提交前的工具参数检查)核对已提供的动作和回填。只给父响应 ID 时由服务解析，缺少确认或调用 ID 不符时在读图前拒绝。

### Responses 的历史消息与引用

[认领工具前核对历史归属](SDK_METHOD_COMPATIBILITY.md#工具结果的历史归属)。首轮只有用户文本时，若回包夹带无法对应的客户端工具结果，
独立读取器会拒绝整批交付。已有结果时也核对可见的正文和状态。引用尚未解析时，先用可信历史或业务记录核实。

[补丁、本地命令和计算机操作的结果](SDK_METHOD_COMPATIBILITY.md#客户端动作的结果)也要对应原调用。
查回时保留原请求、实际选择的截图字段和执行记录。核对失败时不要执行旁边的动作，也不要重发原操作。

[续答前核对消息、工具结果和引用](SDK_METHOD_COMPATIBILITY.md#续答前核对历史分段)。按键查回可保留旧版异常值供审计。需要原始概率时显式选择该字段，并与可信记录比对。

[历史分页读完再提交进度](SDK_METHOD_COMPATIBILITY.md#提交历史游标前的检查)。普通和多代理输入页均保留合法空阶段和助手的输入分段。
按原入口核对自定义工具状态。MCP 审批标识的一致性由配套校验器和源码助手检查。

Responses 存入会话的函数结果可保留图片的缺省细节和部分显式空值。
[按 ID 读取单项](SDK_METHOD_COMPATIBILITY.md#按-id-查回会话单项)和分页时使用[公开历史合同](evidence/serve-history-function-contract-20261221/README.md)。
在新会话中按 ID 引用已有结果时，服务还会按追加规则核对内容。
例如文件结果未使用的 `file_url` 为 `null` 时，原件可读，直接追加仍会失败。
此时错误定位到请求中的引用 `items[i]`，同批其他项不写入。保留原件，避免重发。

历史 `web_search_call` 需要 `id` 和 `status`。缺省 `action` 表示只保留观察，不能改写为 `null`。
`results` 可省略、为 `null` 或为图片数组。每项提供 `type: image_result`、`image_url` 和
`source_website_url`。宽、高可分别省略或为 `null`，有值时为整数。
会话查回沿用原请求的 `include`。图片结果与动作中的来源分别由 `web_search_call.results`、
`web_search_call.action.sources` 控制。屏蔽字段不代表搜索没有结果。[投影对照](evidence/serve-node-compact-history-20261220/README.md)

消息的非空 `phase` 仅供助手使用，例如 `{"role":"assistant","phase":"commentary","content":"正在查版本"}`。
最终答复用 `final_answer`。用户、开发者和系统消息省略阶段或填 `null`。重新提交时保留原有阶段。
已保存的助手文本可能以 `input_text` 而非生成的 `output_text` 返回。
[新版原生实现与声明](evidence/serve-history-phases-20261219/README.md)支持原样重交带 ID、状态和纯
`input_text` 的助手消息，以及阶段为 `null` 的其他角色公开输入。混合输入与生成片段仍会失败。
已有不合法阶段的条目可查阅，无法直接续聊。请核对原始数据，保留旧记录。
旧版创建或追加后若未收到结果，沿用原键和原正文[只查回执](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)。
即便正文含旧阶段也要原样保留，查询时只增加 `q4t_replay_only: true`。查不到回执时结果仍未知。
rev794 尚无此修复。使用已保存的合法文本时，可以在同一租户下用 `{"type":"item_reference","id":"item_…"}` 引用。

[历史元数据的按键查回](evidence/serve-message-append-history-20261220/README.md)也保留更早版本已写入的引用位置、token 概率和字节。
原键查回时不要裁剪范围、替换候选或删除分段。查回成功只确认先前的操作，续聊与新写入仍须符合当前约束。
只保存了条目 ID 时无法核对隐藏的原文。请保留原始正文和查询参数。

#### 在新一轮继续使用图片

启用媒体的[新版 Responses 源码](evidence/serve-history-attachments-20261220/README.md)允许
`user`、`assistant`、`system`、`developer` 的历史消息同时包含 `input_text` 和 `input_image`。
助手消息保留 `phase`，同一条消息中不要混入生成的 `output_text` 或拒答。按以下方式续聊。

- 已有会话可以在 `conversation` 填原会话 ID，仅提交新问题。选用个别历史条目时，传上面的 `item_reference`。
- 需要重交完整消息时，列出会话条目并传 `include=["message.input_image.image_url"]`。
  HTTP 查询参数为 `include%5B%5D=message.input_image.image_url`。同一 ID 须保留原角色、文本和图片。
  即便指定 `store: false`，同一 ID 删去全部图片或换成其他内容也会触发 409。确需发送新内容时提交新条目。
  默认页可能返回 `image_url: null`。没有有效图片来源时，改用引用或重新读取完整页。
- 计数和生成都按原请求定位超限片段。例如九张图直接排列时，最后一张对应 `input[0].content[8]`，
  即使助手带阶段、请求还设置了 `instructions` 和 `text.verbosity`。
  已继承一张图时，本轮第八张对应 `input[0].content[7]`。纯引用报到 `input[0]`，
  继承的内容本身超限会指向相应的 `conversation` 或 `previous_response_id`。
  工具返回的图片按 `input[i].output[j]` 定位。
  内嵌 PNG 的图片头损坏或宽高比超限时，也按当前请求定位。例如首条助手消息首张图的
  `input[0].content[0].image_url`。只发引用时，错误不会暴露所引用消息的内部路径。

这是 q4t 原生模板的扩展。系统和开发者消息使用各自的系统指令段，勿将不可信图片放入指令。
直接 Chat 仍只接受用户角色图片。旧版 rev794 未包含此扩展。
内嵌 PNG 和上传的 PNG 已分别实测。视频见[使用视频历史](#使用视频历史)。

#### 删除上传源后继续使用文件

[新版 Responses 源码](evidence/serve-file-history-20261220/README.md)允许把会话条目中的
助手 `input_file` 消息完整交回。保留原 `id`、`status`、角色、阶段及内容顺序。
文件片段只选一个来源。上传文件时使用 `{"type":"input_file","file_id":"file_…"}`。
上传图片时使用 `{"type":"input_image","file_id":"file_…","detail":"low"}`。
同一条输入消息可以同时包含文件、图片和输入文本。生成的文本和拒答要另放在输出消息中。

- 只用会话接口存入消息时，请保留上传源。看到条目和文件 ID 不能证明文件内容已有快照。
  此时删除文件，重新准备输入或按 ID 引用都可能收到 404。
- 本次验证的做法是在原会话中用 `store: true` 成功生成，保留会话及已绑定快照的条目。
  在同一所有者下，可继续传原会话 ID，或单独使用 `item_reference` 或完整原条目。
  删除上传源后，以上三种方式仍能从该条目读取已保存的文本和图片。
- 新条目无法仅凭已删除的文件 ID 找回原文件。省略原条目 ID 会失去该绑定。
  同 ID 删除或替换附件会返回 409。遇到 404 先核对所有者、历史是否保留和文件来源。
  请按业务保留要求管理会话与回答，删除上传源后已保存的内容可能仍然可读。

实机覆盖文本与 PNG，单页 PDF 的文字及页面图像经原生主机解析核对。rev794 未包含本次修复。

#### 使用视频历史

在启用媒体的[新版 Responses 源码](evidence/serve-video-history-20261220/README.md)上，
上传视频后用 `{"type":"input_file","file_id":"file_…"}` 作为消息的一段。
系统、开发者、助手和用户消息均可保留视频。系统和开发者消息会进入指令区，只放入可信材料。
重交助手消息时保留原阶段和内容。也可以传原条目引用，或在同一会话仅传新问题。
请勿自行构造内部帧字段 `input_video_frames`。直接 Chat 仍只在用户消息接受 `video_frames`。
[按原始秒数与帧来源核对](SDK_METHOD_COMPATIBILITY.md#恢复-chat-视频消息)后再回填。已展开的图片列表不含完整时间信息。

计数与生成均按客户端的片段位置报告媒体错误。例如先传一个视频再传八张图片，
超限位置为 `input[0].content[8]`，不会因内部插入视频说明而后移。
函数回填按 `input[i].output[j]` 定位。整条引用和继承历史分别指向引用条目及会话字段。
用 `file_id` 传入的图片发生几何错误时，错误定位到原片段。用 `image_url` 提交的图片在
像素解码失败时，错误保留 `.image_url`。计数只要求能读取尺寸等头部信息，计数成功仍可能在
实际生成时收到 `media_decode_invalid`。请检查原图，并从计数请求中去掉 `store` 等生成专用字段。
工具发现或异步派发后，续答仍沿用原片段位置。服务自行追加的内容没有客户端下标，相关错误指向 `input`。
在已有 MCP 工具目录的历史中也可用 `input_file` 传入视频。服务端查找工具后会沿用已准备的帧，
无需再次提交视频。[原生续答验证](evidence/serve-mcp-video-20261220/README.md)覆盖本地目录重开与工具发现。
单槽 HTTPS 已验证 MP4 和 WebM 的首尾颜色、原条目重用、按 ID 引用和同会话续问。
该项测试未扩大硬解码或视觉并发范围。

[Responses 历史引用和 token 元数据](evidence/serve-history-text-metadata-20261217/README.md)已在 Thor 主机通过 L2。24 条异常输入均在写入前被拒绝，26 条旧记录可读取，续聊只接受两条合法内容。52 份旧文件的哈希保持不变。按 ID 引用历史时，在提示转换前复核引用位置和字节。该次验收时设备为 rev792。

使用完整源码的[发送前校验器](evidence/serve-history-citations-20261219/README.md)检查已读消息时，
每个 `output_text` 片段独立按 Unicode 码点计数。例如 `中🌱` 长度为 2。文件引用和路径允许索引 0 至 2，
URL 和容器引用必须满足 `0 <= start_index < end_index <= 2`。不要把同一消息的其他片段长度加进来。
服务不会因校验而访问引用地址。

```python
from tools.serve_protocol.check_contract import load_validators, strict_json

validators = load_validators()
validators["responses"].validate(strict_json(raw_json))
```

计数、压缩、创建会话和追加条目分别使用 `input_tokens`、`response_compact`、`conversation_create`、
`conversation_items_create`。普通 JSON Schema 校验只覆盖静态条件。若错误位于多个可选结构中，
沿 `ValidationError.context` 查找 `validator == "x-q4t-history-citations"` 的错误，
用 `absolute_path` 定位原文中的字段。保留原始历史供核对，勿自动裁剪引用。

五个入口还检查[同一次提交的条目 ID](evidence/serve-history-item-ids-20261219/README.md)。
顶层条目的 `id` 为字符串时须由 1 至 128 个 ASCII 字母、数字、下划线或短横线组成，区分大小写。
引用和完整条目也不能共用同一 `id`。例如一次追加的数组含两条 `{"id":"saved"}`，
在 `x-q4t-history-item-ids` 下可定位到 `items[1].id`。工具调用与结果仍用相同的 `call_id` 配对。
具体条目类型决定可否省略 `id` 或传 `null`。本地检查无法确认引用是否存在或归当前用户所有。

带 `agent` 的助理历史仅适用于上述 Responses 创建、计数和压缩入口，需发送
[`OpenAI-Beta: responses_multi_agent=v1`](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)。
只传 `beta=true` 不会启用多代理。正文校验器不读取请求头，两种会话写入均不接收此类消息。
此类历史的 `output_text` 可省略 `logprobs`，显式提供时要求数组，不能传 `null`。
HTTP 返回的同类消息和输入条目页仍要求数组，无分数时为 `[]`。

### 已存函数结果的续聊

并行函数调用建议保留每条结果的 `call_id`。应用重新组装已存结果时，若省略或清空了该字段，
普通正文检查可能发现多个同名候选。若已保留同一用户原来的输入条目页或会话页，可以直接用下面的
[完整源码入口](evidence/serve-projected-results-20261219/README.md)。它内部会检查正文，无需提前对原文调用 `validate`。

```python
from tools.serve_protocol.check_contract import load_validators, strict_json
from tools.serve_protocol.response_tools import validate_stored_request

body = strict_json(raw_json)
saved = [row for row in original_page["data"] if row["type"] == "function_call_output"]
resolved = validate_stored_request(
    load_validators()["responses"], body, outputs=saved, bindings=original_bindings
)
```

`original_page` 来自同一所有者此前确认的记录，不能从待提交正文构造。`outputs` 最多包含 4,096 条完整、
ID 各异的函数结果。`bindings` 是原调用与当时 `output_schema` 的配对，只有确认当时没有约束才把对应值写为
`None`。缺少原调用记录可省略 `bindings`。追加会话时另按[历史说明](evidence/serve-conversation-batch-results-20261217/README.md)
提供 `history`。历史未知时请省略。

完整复用已存的 `function_call` 时请保留原字段。已完成状态可以省略，但补写或删除
`caller`、`async` 可能改变条目身份，即使写入的是 `null`、直接调用或 `false`。
结果正文、调用者或显式目标冲突会抛出 `ValidationError`，本地原记录不完整会抛出 `ValueError`。
返回 `False` 表示还要由服务端解析，`True` 只确认所提供记录的可见关系。校验器仅在本地副本上补齐目标。
发送时保留原正文，勿附加本地记录。计数不会保存结果，显式改动目标或正文可能直到保存原条目时才报 409。
若追加后连接中断，使用[会话追加查回](SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)
按原键核对回执。只提供本次追加涉及的原函数、自定义工具、MCP 审批、命令或补丁记录，
合计最多 20 条。命令与补丁原件需要新版独立客户端。原件只在本地比对。

### Responses 的工具历史

从会话页接续时，保留原有数值精度、原审批决定和已确认的进度。遇到[历史小数或错误详情冲突](SDK_METHOD_COMPATIBILITY.md#从带小数的历史续读)，先核对原始回包。
补充工具或工具搜索改变了函数时，按[当前生效的声明](evidence/serve-history-declarations-20261222/README.md)核对必填项。
即使没有显式指定严格模式，缺少参数的调用也可能被拒绝。回填另按结果声明检查，失败时保留已有执行回执，避免重复执行。

查项目资料时，按[检索前的历史条件和原始分数](SDK_METHOD_COMPATIBILITY.md#文件检索的历史条件和原始分数)检查可见命中。
需要区分非常接近的属性值时，Python 保留小数，Node 在读取历史页时选择[精确模式](evidence/serve-search-history-exact-20261222/README.md)。
恢复回答时，[用一次查回核对原回答和检索分数](evidence/serve-search-raw-answer-20261222/README.md)。Node 回调保留 SDK 请求对象，避免提前解析。
使用[原始流的恢复助手](evidence/serve-raw-positions-20261222/README.md)核对已存回答的引用位置。引用按各文本段的 Unicode 码点定位。
注册提示提供概率选项时，请另外保管[选中的版本原件](SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率)。查回要显示概率时还须选择 `message.output_text.logprobs`。版本原件不能代替工具声明。
项目查询的[本机生成设置](SDK_METHOD_COMPATIBILITY.md#核对生成设置)也须与创建体一致。即使版本号相同，出现采样、推理或实际档位冲突也要暂停交付并保留原回执。
升级前已按旧默认强度排队的任务还需单独传入原始排队快照。流首帧即为终态时，也在确认响应 ID 前检查默认值。
仅用指令发起新的查询时，[保留原请求](evidence/serve-instructions-tools-20261222/README.md)。省略 `input` 且没有历史来源时只能交付原来声明的工具，回包无法追加权限。
使用[流式查回回调](evidence/serve-foreground-recovery-20261222/README.md)时同时传入完整原请求。前台流收到排队状态或工具限制有变化时保留最后确认位置，暂停工具移交。
Python 同步和异步回调都可返回[官方原始查回对象](evidence/serve-python-raw-lookup-20261222/README.md)，读取器在 SDK 解析前核对同一次 GET 的原始数字，返回带请求 ID 的 SDK 资源。
需要词元级依据时，请在查回时选择[输出文本的概率](SDK_METHOD_COMPATIBILITY.md#查回生成结果的概率)，保留原始字节。
若 SDK 已舍入数字，回到原始页和原响应核对。缺少原始证据时保留游标，暂停交付该结果。

### Responses 的 MCP 审批

同一审批决定再次查回时，已存的执行结果仍属于原调用。请保留完整历史，按[中断后的对账步骤](SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)
核对。若历史只有部分参数或查回异常，保留原始记录，不能据此推断执行方尚未收到请求。

[回包另附审批决定时](SDK_METHOD_COMPATIBILITY.md#核对附加的审批决定)，读取器会比对原始决定、理由与执行回执。
内容不一致时暂停后续操作，按原审批 ID 查账。不要从附加条目推断可以再次执行。

返回 `mcp_approval_request` 后，先让有权限的用户审阅原始提案。
按[逐项审批示例](SDK_METHOD_COMPATIBILITY.md#提交-mcp-审批决定)核对服务和参数。
只提交明确作出的决定。同一提案已出现执行回执或原写入结果未知时，
暂停提交并[核实原操作](SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)。
服务源码可同时返回函数调用和 MCP 提案。按[实际写入顺序核对整组回填](SDK_METHOD_COMPATIBILITY.md#审批与函数结果同轮回填)，
同步结果须全部匹配。rev794 上请将同步函数和需审批的 MCP 分轮发起。
收到工具的流式结束事件后仍须核对响应终态，续读从最后确认位置开始。

### Responses 并行工具的图像与视频结果

Python 和 Node 可用[独立客户端按原调用组装结果](SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)。
若[回填后丢失回执](SDK_METHOD_COMPATIBILITY.md#工具回填丢失回执)，保留实际提交的数组顺序，按原操作查回。不要再次执行工具。
应用拒绝也要按原输出约束反馈。核对带明确调用 ID 的新结果时，保留直接调用方、函数选择字段和原始状态。
若[原件缺少调用 ID](SDK_METHOD_COMPATIBILITY.md#省略调用-id-时如何查回)，须有独立的调用账目和完整前序。
会话可被其他写入改变，须核对本次实际收录的条目。引用已有结果还要保存早先的原件。
查项目标题时，[按任务当时的文档版本核验](SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题)。
同名标题可能来自不同版本。核实实际输入后，用独立保存的原记录核对读取回执、正文与引用，再交付答案。
[登记多代理历史](evidence/serve-prompt-agent-20261223/README.md)时，候选服务在新建、追加和调用各步均需具名选择头。rev794 仍使用原件引用。计数提交展开后的输入和相同推理设置。

单轮与父请求支持[跨模板核对代理历史](evidence/serve-split-agent-20261223/README.md)。恢复时保留分段位置、选择头和每个引用的独立原件。工具专用续答正文仍只接受约定的回填。

[搜索历史](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史)可在模板引用旧调用，本次输入提交结果。保留搜索原件，只有完成的结果从对应位置起启用工具。模板中直接写入的搜索对仍在登记时核对。

[注册 MCP 目录](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的-mcp-目录)可来自模板顶层、开发者追加声明和已完成的搜索。审批续答核对当时的公开声明、提案和独立决定。凭据只在实时请求中提供。

[注册文件检索](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的文件检索)可和客户端函数、审批一起恢复。父轮可见命中与续答输入页分别核对。命中本身不能证明来源资料库或授予访问权限。

[注册网页搜索](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的网页搜索)可与客户端函数和审批一起恢复。来源与结果分别按原请求核对。恢复不访问网页。预览版执行时始终使用实时访问。

[注册代码解释器](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的代码解释器)可和客户端函数、审批一起恢复。保留原代码、容器声明、调用权限与日志可见性。恢复不执行历史代码。

[操作声明与程序入口](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的操作声明和程序入口)支持 shell、本地 shell、补丁、两种电脑操作声明和程序调用。保留原始顺序、环境和调用权限。查回只核对既有记录。

[函数与自定义工具](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的工具名称和选择)在实时覆盖前核对原始名称和直接调用权限。不同命名空间出现同名工具时可用 `docs.title` 指定目标，保留原命名空间说明和激活历史。

[实际提交的消息](SDK_METHOD_COMPATIBILITY.md#核对实际提交的消息)保留原件，输入页可能补全状态或隐藏媒体来源。
[模板绑定](SDK_METHOD_COMPATIBILITY.md#核对模板绑定和消息原件)在实时覆盖前核对登记字段、变量和消息。旧断点继续保留签发包。
[注册提示原件](SDK_METHOD_COMPATIBILITY.md#核对注册提示的大小)每份最多 256 KiB，父轮和续答分别核对。
[函数结果和严格参数](SDK_METHOD_COMPATIBILITY.md#核对注册函数的结果与严格参数)随原件一起保存。恢复前核对本地引用，区分开放的回填对象和显式严格参数。

[十六文件包](evidence/serve-response-local-target-title-20261223/README.md)可在应用端完成检查。核对[注册程序和多代理历史](SDK_METHOD_COMPATIBILITY.md#核对程序和多代理历史)时，保留子调用的父程序和每个条目原有的参与者。注册提示中[已结算的客户端动作](SDK_METHOD_COMPATIBILITY.md#读取注册提示中已结算的客户端动作)只作历史核对，不重新执行。应用须[区分历史与本轮 MCP 审批](SDK_METHOD_COMPATIBILITY.md#区分注册提示中的历史与本轮审批)，保留原始提案、决定和可信文档快照。

续答把[封存前文与公开输入页](SDK_METHOD_COMPATIBILITY.md#区分封存前文和公开输入页)分开核对，工具归属仍受前文声明约束。
普通 Responses 客户端按[原选择和可见目录](SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择)核对查回、取消和续读。
程序回填后按[首次派发原件](SDK_METHOD_COMPATIBILITY.md#在续答中保留程序派发原件)核对后续子调用。保留原注册版本及已确认回执。
普通函数和自定义工具的[调用归属](SDK_METHOD_COMPATIBILITY.md#核对工具调用归属)须与事件和终态一致。保留业务记录后再判断工具是否已经执行。
启用多代理时，直接函数须避开[托管操作名](SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名)。按生效目录核对，不按前缀统一拒绝。
在[候选服务的同名调用](evidence/serve-agent-custom-route-20261223/README.md)中，显式选中的自定义工具交给应用执行。
rev794 上请给新工具另取名称。查回已有调用时保留原始工具名。
查回含 `multi_agent` 的原请求时，显式空值与禁用也要保留[提交时的命名选择](SDK_METHOD_COMPATIBILITY.md#核对多代理配置和原查回选择)。
使用[独立保留的消息](SDK_METHOD_COMPATIBILITY.md#核对独立保留的历史消息)时，按 ID 引用请保留图片原件。前序响应和会话快照中的隐藏地址不能补作来源。
普通和 beta 的[工具续答核对](SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)沿用原项目的默认请求头。
遇到共享传输变更或断线，丢弃本次未核完的页，恢复原项目和传输配置后从头只读核对。
已有流式检查点时，可用[工具续答恢复助手](SDK_METHOD_COMPATIBILITY.md#从检查点续读工具续答)续读剩余事件并复查全部输入。
保留原提交、审批和选择器。最后一页核实前不交付，业务确认后再更新进度。
使用注册提示时，[分别保留父轮与续答的版本原件](SDK_METHOD_COMPATIBILITY.md#核实两轮注册提示)，核对模板消息与后续回填。
保留[模板推理及压缩历史](SDK_METHOD_COMPATIBILITY.md#保留注册提示中的推理与压缩历史)的顺序和引用原件，按当时的工具声明和选择核对结果。
查回或断线续读注册任务时，按原版本核实[缓存、压缩与访问设置](SDK_METHOD_COMPATIBILITY.md#核对注册提示的缓存压缩与访问设置)。服务端决定实际授权。
工具结果交付前，先对照原件核实[审核与预热](SDK_METHOD_COMPATIBILITY.md#核对注册提示的审核与预热)，避免把拦截或预热当作正常回答。
按[注册时的生成设置和显式覆盖](SDK_METHOD_COMPATIBILITY.md#核对注册提示的生成设置)核实读回结果。
省略 `text` 时按原版[核对输出格式](SDK_METHOD_COMPATIBILITY.md#核对继承的输出格式)。传入对象时整体覆盖。
[项目标题示例](SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题)提取答案时沿用首读的版本、原审批和工具历史。
父轮省略工具时可从原版核对客户端工具。显式列表会覆盖默认值，开发者追加的声明只影响其后的调用。
续答产生的新调用按新声明验证，旧结果仍依据原调用。执行许可和结果由应用独立保存。
回包与原版及请求确定的工具选择、并行开关、次数上限或初始列表不符时，保留原件并停止交付。
模板中的[搜索历史](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的搜索历史)须能独立配对。
只有完成的结果可以启用后续的客户端工具。
模板中的[已结算直接调用](SDK_METHOD_COMPATIBILITY.md#核对注册提示中已完成的调用)按历史原件核实，
不应再次执行。[模板内的条目引用](SDK_METHOD_COMPATIBILITY.md#核对注册提示中的条目引用)按同租户保存的独立原件核实。
已有函数结果省略调用号时也要[按条目 ID 核对原件](SDK_METHOD_COMPATIBILITY.md#按条目-id-核对已有的函数结果)。
续答模板原件和本次回填结果分开保留。未完成、程序或跨来源的调用仍需另行核实。

未收到续答 ID 时，保留原键和全部前序，使用[工具续答包](SDK_METHOD_COMPATIBILITY.md#工具续答独立包)或同版源码[查回并核实实际输入](SDK_METHOD_COMPATIBILITY.md#从原操作键核对续答输入)。
排队 ID 仅供轮询，核对通过后再交付结果。
若已保留完整前序和续答 ID，可用[只读输入页核对](SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)。
固定父响应只接受当前分支实际提交的结果，其他分支的回填不会追加到该父响应。
在原会话[逐批保存结果](SDK_METHOD_COMPATIBILITY.md#逐批保存同步工具结果)后，完整续答须收齐所有同步结果。核对时另传[早先各批的独立回执](SDK_METHOD_COMPATIBILITY.md#核对同一轮早先追加的工具结果)。
只有整批条目、顺序和原始结果均吻合后才会交出回答。
同轮 MCP 审批须另存审阅记录，按实际位置核对批准或拒绝、理由和执行回执，不能用函数调用 ID 代替审批目标。
用调用的 `call_id` 作键。值为工具字符串原文，或 `input_text`、`input_image`、`input_file` 组成的数组。
独立客户端检查可见声明与内容来源，实际文件的可用性、权限和媒体解析由服务核实。
将函数结果送给绑定会话的 Responses 时，图片可以省略 `detail`。自定义工具结果或直接追加到会话时请指定细节等级。
直接追加须给组装器传原会话 ID。详见[两种提交目标](SDK_METHOD_COMPATIBILITY.md#组装-responses-工具结果)。

同轮多个同步调用必须配齐结果。同名工具应逐条保留 `call_id`。若收到 `missing output for a tool call`，
新版源码的 `error.param` 指向首个还未回答的同步调用。显式调用和条目引用指向本次的 `input[i]`，
继承调用指向 `conversation` 或 `previous_response_id`。先按原记录核对每个 ID，补齐缺项后再提交。
有多个待答调用时，不要靠省略 ID 让服务猜测目标。异步调用可以仍处于待答状态。

生成请求使用已注册的 `prompt` 时，模板前缀不占本次 `input` 的下标。
提交条目本身格式有误时，仍可按 `input[i].id` 等原字段修正。
模板内的调用缺少结果会指向 `prompt`。若后台恢复时只剩展开后的请求，无法区分前缀，
服务会指向 `input`。计数接口不接收 `prompt`。

例如版本查询返回 `{"type":"function_call_output","call_id":"cversion","output":"{\"rev\":794}"}`，
视频查询返回 `{"type":"function_call_output","call_id":"cvideo","output":[{"type":"input_file","file_id":"file_…"}]}`。
请替换示例 ID。为版本工具绑定的 `output_schema` 校验字符串中的 JSON。媒体内容数组走独立的文件检查。
[版本与视频回填短验](evidence/serve-tool-video-20261220/README.md)覆盖错误类型、缺项、逆序回填和首次事件后断线续读。

程序发起的子调用须保留原 `caller`，建议显式保留 `call_id`。同一程序下能唯一匹配的函数结果可以省略
`call_id`，无法匹配时错误指向该字段。仅提交一个带原 ID 的结果续答时，
原程序约定的 JSON 类型不符会指向 `input[0].output`，程序归属不符会指向 `input[0]`。
程序自身的图文结果是单个 `result` 字符串。显式重交时若服务关闭了媒体，错误指向该字段。
请按原始约定修正结果，改动本轮声明无法替代原合同。
[程序化回填验证](evidence/serve-program-input-20261220/README.md)覆盖已存回答和会话。

#### 程序读取工具返回的视频

在启用媒体的新版源码上，通过 `previous_response_id` 延续已存程序。
把原子调用的 `caller` 和 `call_id` 复制到 `function_call_output`。
`output` 可按顺序包含文本文件、视频文件和文本。使用 `input_file` 与原始文件数据，
不要把服务处理过的 `input_video_frames` 当成新输入。字符串结果继续按原 `output_schema` 校验。

如果程序读取后再次调用同一工具，请从该分支的最新回答取新的调用 ID。
[存储重开和队列恢复](evidence/serve-program-child-video-20261220/README.md)已验证。
前一条用户消息也带文件时，仍按当前工具结果的快照恢复。如果单条旧结果就已超过
新的来源字节、文件数量或渲染预算，错误会指向 `previous_response_id`。
有待恢复的程序时，文件展开后的完整历史也须符合 8 MiB 上限。若文本转义导致超限，
请减少随本次结果提交的内容。程序结束后的普通续聊继续使用原有文件预算。

使用 `store=false` 时，按顺序保留原输入、程序、调用和回填。每轮完整提交，
包括原来的内联文件、`caller` 和每次调用自己的 `call_id`。计数请求省略 `store`
与 `max_output_tokens`。在[原生回放](evidence/serve-program-inline-replay-20261220/README.md)中，
程序会用实际读取的文件内容核对后续调用。为此重建先前结果时，请使用内联文件或已有快照。
核对历史调用前不会读取新文件正文或发起下载。当次新回填可以使用当前客户
已上传文件的 `file_id`。例如第一次 `read` 回填内联视频，第二次可回填已上传的文本文件。
两份结果合计使用同一请求预算。若仍有后续调用需要这份文件，建议在提交它时开启存储，
在下一轮使用 `previous_response_id` 复用快照。

如果程序读到的是 CSV，建议保留提交表格后得到的回答 ID。以该 ID 续答或计数时，
服务复用原表格和模型摘要。前台完整重交内联 CSV 时，服务须重新生成摘要，
用程序实际读到的内容核对后续调用。计数和生成是两次独立请求，各自结算实际用量。
计数时可从 [X-Q4T-Preparation 响应头](SERVE_FILE_INPUTS_2026-11-10.md#fi03-文件计数语义与实际准备用量实施中2026-11-10)
查看这部分开销。相同文件也可能因模型、预算或摘要变化而无法重放。
若出现 `invalid_program_state`，检查报错指向的调用和此前的回填，勿改用另一条分支的调用 ID。
[真实 CSV 续答与反例](evidence/serve-program-sheets-20261220/README.md)

源码版支持将上述完整历史交给 `POST /v1/responses`，同时设置
`background=true` 和 `store=true`。先等服务重建旧表格摘要，核实原调用后才返回
`queued` 和回答 ID。收到 ID 后用它查询进度。新表格的处理和最终生成由后台任务完成。
超时预算要覆盖受理前的摘要步骤。若连接在收到 ID 前断开，先按[写入恢复规则](SDK_METHOD_COMPATIBILITY.md#responses-的-beta-恢复与断点续读)
核对结果，避免重复创建。已存回答用 `previous_response_id` 续答可省去这次摘要。

全局文本容量已满时，摘要准备会返回 503 `capacity_exhausted`。
受理前若设置了 `request_id` 和 `cancel_token`，可用 `POST /v1/requests/cancel` 取消。
已返回回答 ID 后改用 `POST /v1/responses/{response_id}/cancel`。
已执行的摘要用量见 `X-Q4T-Preparation-*` 响应头。已执行步骤即使后来校验失败
也计入配额。已接收任务的终态用量包含这些 token，无需另加。入队和后台执行合计占用一次 RPM。
[后台接收和配额实测](evidence/serve-program-background-20261220/README.md)

#### 已排队的 Responses 行遇到限额变更

源码版在行校验时确定 `max_output_tokens`。省略或显式设为 `null` 时，
服务会保留当时的默认值。随后提额不会扩大该行的输出预算。若执行时已降额且无法满足原预算，
该行在错误文件中返回 `client_output_limit_exceeded`。可按 `custom_id` 选出这些行，
把上限调到当前允许范围后重新提交。其余行继续执行，无需重新提交整批。
策略发生变化且无法沿用原处理方式时，查看 `response_prepared_policy_changed`。
若已移交给后台并在首次生成前重启，服务会复核创建和排队事件里的上限。
此时降额拒绝可在原 Response 的 `status=failed` 和
`error.type=background_restore_rejected` 中查到。先核对原任务再决定是否重交。
[五行实机对照与用量](evidence/serve-batch-policy-20261220/README.md)对应新版源码，rev794 尚未包含。

#### 托管服务启动时的任务接管

使用原生控制器和支持用量交接的客户策略时，私有进程先完成生成自检、客户策略和用量恢复，
再接手持久队列。此时内层 `/readyz` 可以先就绪。判断旧任务能否继续，应通过运维端
`/v1/config` 查看 `application_startup` 中的 `responses`、`response_scanner` 和 `batches`。
交接前可见 `uninitialized`、尝试次数 0。若长期不变，核对控制器的策略及用量恢复状态，
不要重发任务或清空额度。未配置的 Webhook 和向量导入组件可保持未初始化。
直接 `serve` 无需控制器。没有用量交接通道的 nginx 兼容入口也不等待，即使后端使用 v3 或 v4 策略。
用量恢复后管理通道失联不会让已运行的任务重新等待。

#### 在 Batch 中重交程序的表格历史

源码版的 Batch 行也能将内联 CSV 随完整历史提交到 `/v1/responses`。
校验时只冻结输入，执行该行时才重建摘要。即使批次状态为 `completed`，
仍请核对 `request_counts.failed` 并按 `custom_id` 查错误文件。
先[按已知 ID 查询](SERVE_ACCESS.md#已知-batch-id-时读取任务和文件信息)，再用[结果文件索引](SERVE_ACCESS.md#按原输入核对-batch-结果文件)把两个文件的行对应回原请求。
若改过表格，后续调用验证失败会返回 400 `invalid_program_state`。
行内引用注册模板时，错误位置按原行的 `input` 编号。来自模板的错误指向 `prompt`。
已经执行的步骤计入 Batch 用量，在线用量独立。
重建旧调用已读过的结果时请使用内联内容或原有快照。给本轮的新调用回填文件时，
可在 `function_call_output.output` 数组中传 `{"type":"input_file","file_id":"…"}`。
使用同一客户上传的文件，保留到批次完成校验并进入 `in_progress`。只收到批次 ID 时还不能删除。
校验阶段固定文件的不可变引用。即使随后删除公开文件，这一行仍可在核对历史后读取原内容。
旧表格和新文件合计受同一请求预算约束。
若服务重启下调了 `max_files`，请查错误文件中该行的 `response.body.error.param`。
例如文件上限为 2 时，旧表格和两份新文件合计 3 份，第二份新文件会触发 413
`file_input_capacity_exceeded`。该行在模型准入前拒绝，其余合规行继续。
[删除后的续答和拒绝记录](evidence/serve-batch-files-20261220/README.md)适用于新版源码。

本轮仍待续跑的程序可接收下载策略允许的 `file_url`、`image_url` 和文档快捷方式。
若历史中已有对应的 `program_output`，该程序最后的回复也属于历史，不能借重交重新下载。
待续跑程序在排队期间过期会在允许下载前拒绝，错误指向该程序的 `fingerprint`。
需要重新核验表格历史时，校验阶段只记录来源和策略摘要。执行到该行并核对历史后才下载，
请保持网址有效。若要求版本固定，请先上传原始文件字节。快捷方式固定的是链接文件，
链接指向的文档可能在执行前变化。后台任务使用准备好的内容快照。
旧版已排队的行或下载策略发生变化时，这条路径只保留本地处理能力。来源被策略拒绝时，
请查看错误文件的 `param` 字段，按需更正来源并只重交失败行。
[下载次数与拒绝位置](evidence/serve-batch-network-20261220/README.md)已在本机受控站点复核。
旧版 rev794 仍请使用已存回答。[五行对照与恢复记录](evidence/serve-program-batch-20261220/README.md)

调用 ID 或先前结果错配会在准备时拒绝。程序单次子调用的参数串上限是 128 KiB。
函数按完整 JSON 字符串的字节数计，含括号和引号，超限时计数和准备都会拒绝。
仅替换上限以内的调用参数可能通过计数，
程序执行时仍会核对原调用轨迹，发现变化就停止并返回 `invalid_program_state`。

主线源码支持同步工具按完成顺序回填媒体，以 `call_id` 关联原调用。原始输入列表保留客户提交顺序。两张图片与一段视频通过原生模板、视觉顺序及源位置校验；真实 TLS 业务验证了两张图片，以及含原生助手换行的已保存会话续答。四版 Python 和两版 Node 均验证了图片回填流与列表读回。部署时按发行包及目标客户端版本核对所需组合。 [Thor 业务与客户端回执](evidence/serve-responses-parallel-media-20261213/README.md)

### Chat 工具调用与严格 Python 客户端

Python 和 Node 在请求发送和恢复前[核对本轮工具选择](SDK_METHOD_COMPATIBILITY.md#核对-chat-工具选择)。以带类型和名称的引用选择工具，把描述与参数留在声明里。使用 rev794 随包文件时，应用还需自行检查这些条件。

回填分段工具结果时，默认逐段写明 `type=text`。仅在需要保留原生省略写法时，按[Python 和 Node 示例](SDK_METHOD_COMPATIBILITY.md#chat-工具结果的原生文本简写)显式开启。错误反馈遵循同一规则，旧式函数仍用字符串或空值。

函数工具的终态消息携带 `id`、`type: function`、`function.name` 和字符串 `function.arguments`。自定义工具使用 `type: custom`、`custom.name` 和字符串 `custom.input`。SSE 通过 `index` 关联分片，后续片段可以只携带参数或输入的一部分。已存回答沿用相同的终态结构。[传输声明](serve-transport-v1.schema.json)

四版 Python SDK 启用严格响应类型校验时，内置的工具分片类型只接受 `function`。使用自定义工具且需要严格校验时，可通过官方 SDK 接收字节，再交给项目解析器。请求应包含用量终态。解析器收到完整调用、用量、`[DONE]` 与 EOF 后才返回结果。[实际 SDK 版本与回放记录](evidence/serve-chat-wire-contract-20261207/result.json)

```python
from tools.examples.chat_client import read_sse_chunks

with client.chat.completions.with_streaming_response.create(
    model=model, messages=messages, tools=tools, stream=True,
    stream_options={"include_usage": True},
) as response:
    completion = read_sse_chunks(response.iter_bytes(chunk_size=8192))
```

支持 `stream_include_usage` 的新包将 Python 读取器和传输模块放在 `engine/clients/tools/examples/`，Node 的 `chat_client.mjs` 与 `node_transport.mjs` 位于其 `js/` 子目录。Python 可将 `engine/clients` 加入 `PYTHONPATH`，Node 可直接导入已安装的 ES 模块。用引擎包的 `manifest_sha256` 运行 `service.py verify-clients` 可校验客户端文件。重新打包会保留旧包原有的客户端清单。两种读取器均支持音频转写和仅凭音频 ID 续聊。[安装验证](evidence/serve-chat-audio-readers-20261207/packages.json)

### 分页读取已存 Chat 的文件和录音

[从同一项目读取 Chat 历史](SDK_METHOD_COMPATIBILITY.md#从同一项目读取-chat-历史)可用八文件独立包。
Python SDK 的同步与异步入口另取完整源码。查回中途更改默认头可能停止本次读取，须回原项目核实。

[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。检查 `/v1/capabilities` 中的 `stored_chat.history.create` 和 `keyed_replay`。保存 `X-Q4T-Chat-History`，从首次读取起传 `q4t_history_id`。SSE 响应头只标识拟保存的记录，收到成功终态和 EOF 或核对查回结果后再使用回答。代理需透传该响应头，跨域时在允许的来源下显式暴露它。

[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。先核对 `/v1/capabilities` 的 `stored_chat.history`。详情 GET 返回 `X-Q4T-Chat-History`，在后续各页、详情、元数据 POST 和 DELETE 的查询串中带上 `q4t_history_id`。代理必须透传条件和响应头。收到 `409 stored_chat_history_changed` 时丢弃部分结果并核实目标，不要去掉条件自动重发。该条件只区分记录，无法识别同一记录的元数据版本。未带条件的首次请求仍按当前 ID 执行。

[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。外部代理须保留请求头 `X-Stainless-Retry-Count` 和响应头 `X-Should-Retry`。收到 `409 stored_write_outcome_unknown` 后请重新读取并核实业务归属。计数缺失或为零时按新请求处理，不要自动重发 DELETE。

[同名重建后恢复历史](evidence/serve-chat-incarnation-20261217/README.md)时，`restore_stored_history` 和 `restore_stored_history_async` 共用整段校验。只要允许删除后复用完成 ID，请使用 `require_history_id=True` 或 `requireHistoryId: true`。严格模式要求每一页都有 `X-Q4T-Chat-History`，缺少标识的旧记录也会被拒绝。默认允许全程无标识的旧服务，发现标识变化、出现、丢失或重复都会中止。单页读取和只有正文的离线记录无法独立发现历史切换。

完整输入恢复可开启[按需缩页](evidence/serve-chat-page-recovery-20261217/README.md)。在 `restore_stored_history` 或 `restore_stored_history_async` 上传入 `shrink_on_pressure=True`，只对本次读取禁用 SDK 的原样重试。按页展示的 `list_stored_messages` 系列保持指定页长。独立包用法见[恢复输入历史](AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)。

新版源码按[消息页编码大小和分段展开内存](evidence/serve-dense-chat-page-20261217/README.md)共同检查余量。即使只读取一条消息，分段较多时也可能收到 `503 chat_page_memory_exhausted`。保留最后成功的游标，待余量恢复后再读同一页。需要完整历史的应用应等所有页读取成功后再续聊。rev792 尚未覆盖编码较小但分段密集的情况。

`GET /v1/chat/completions/{completion_id}/messages` 保留输入角色以及
`content_parts` 里的 `file`、`input_audio`、`text` 和 `image_url`。
四版 Python 和两版 Node SDK 的默认分页接口均读回了相同的文件和录音。
四版 Python SDK 的严格消息模型只接受 assistant 角色，且其内容项、
两版 TypeScript 的内容项声明都只列出文本和图片。需要严格校验的
调用方可以读取 SDK 收到的 JSON，并按 HTTP 消息协议校验。
[官方消息协议](https://developers.openai.com/api/reference/resources/chat/subresources/completions/subresources/messages/methods/list) · [实机与 SDK 类型记录](evidence/serve-chat-media-source-errors-20261207/business.json)

```python
response = client.chat.completions.messages.with_raw_response.list(
    completion_id, order="asc", limit=20
)
page = response.http_response.json()
```

### 字典工具调用与空正文更新

rev536 已发行字典工具参数引用修复及四个可省略正文的更新入口。严格 Python 客户端按模型给出的版本读取两份真实发布记录，按原工具调用 ID 回填，流式得到受保护文件数 13。模型进程退出及网关故障切换至独立回退包后，原 Chat 和 Agent 的摘要一致，跨客户读取返回 404，独立 Chat 均答 42。发布保持 STOPPED，13 份客户与恢复状态摘要一致。[发行记录](evidence/serve-tool-map-references-20261126/delivery.json)

### QuickTime 非矩形裁剪与历史续读

rev534 已发行非矩形 QuickDraw 视频区域。主、轻配置和两个独立恢复包均能在删除上传文件后续问原视频；故障接管后返回原响应相同正文，随后补答此前未披露的右下角黄色。每个包核对 9 个原始 GET、21 个与持久记录配对的 SDK 回答和其中 15 个流序列。两个配置以原响应 ID 交接，嵌套文档中的区域视频也能逐帧还原。发布时服务意图保持 STOPPED，13 份客户与恢复状态摘要一致。轨道尺寸一致性和多轨合成仍待实现。[发行记录](evidence/serve-video-regions-20261126/delivery.json)

### QuickTime 矩形裁剪与历史续读

rev532 已发行视频矩形裁剪和 Agent 失败事件的错误类别修复。自监护替换模型和主网关致命退出切至独立回退包后，原客户都能用原 ID 读到相同的回答，并从已删除源文件的冻结视频补答左下角颜色。两份封包的合同均通过 9 个原始 GET 正文及 21 个与原生持久化记录配对的严格 SDK 回答校验，其中 15 个回答核对了实际流事件序列。发行意图保持 STOPPED，13 份客户与恢复记录的哈希一致。后续继续处理非矩形区域、小数轨道尺寸和多轨合成。[发行记录](evidence/serve-video-clipping-20261126/delivery.json)

### 失败后的 Responses 查询和续读

失败响应使用标准 error.code；error.type 保留具体故障名。前台生成取消后可用原响应 ID 与 starting_after 读取失败终态，旧版 Beta 子 Agent 的无评分输出返回空 logprobs 数组。[rev530 记录](evidence/serve-responses-errors-20261126/delivery.json)

### 旧版 SDK 的 Evals 取消

Python 2.8.1 在 Run 资源上发送 POST，新版客户端访问同一资源的 /cancel。两个入口共享所有者检查、状态和取消操作，恢复后可继续使用原 Eval 和 Run ID。[rev528 记录](evidence/serve-sdk-routes-20261126/delivery.json)

### Chat 视频帧与 H.264 文件回答

Chat 支持 video_frames 和按载荷识别的图像、帧输入。两帧 Chat、流式图像和 H.264 文件已在真实托管包上验证。模型进程退出或切换回退包后仍可按原 Responses ID 获取文件视频的回答。[rev526 记录](evidence/serve-visual-frame-parts-20261126/delivery.json)

### 普通图像回答与拒答

已解析的普通图像请求可返回 output_text。真正的拒答使用 refusal，流式客户可区分两类增量。Responses 的旧 user 字段可省略、传字符串或传 null。服务仍根据接入凭据隔离已保存的回答。[rev524 业务记录](evidence/serve-visual-answer-encoding-20261126/delivery.json)

### Responses 图像上下文

通过 Responses 的 `image.context_compression` 选择本轮输入策略。自动模式在本轮直接输入至少两张图像时开启。取回已有回答时保留生效的开关或原有省略，compact 会保留客户提交的原图与 detail。详见[省略、显式开关和恢复](SDK_METHOD_COMPATIBILITY.md#核对-responses-图像上下文)。[业务回执](evidence/serve-image-speech-recovery-20261126/delivery.json)

### 语音合成响应的媒体类型

rev522 的 `POST /v1/audio/speech` 由请求体的 `response_format` 选择编码。二进制响应按 `Accept` 选择媒体类型。官方 SDK 默认发送的 `application/octet-stream` 返回文件字节。对 Opus，显式 `audio/opus` 和通配请求采用相同的 Ogg Opus 文件封装，通配请求的响应头为 `audio/ogg`。客户端指定 `stream_format: "sse"` 时，音频字节经 `speech.audio.delta` 返回，最后收到 `speech.audio.done`。四种响应形式均在原生 TLS 入口实测。[发行及恢复回执](evidence/serve-image-speech-recovery-20261126/delivery.json)


q4t 在单台 Thor 上提供原生 LLM 推理和应用服务。总计划覆盖官方接口目录中的 157 条推理与应用路径，共 231 个必做 HTTP 方法。组织管理、云账单和微调训练由范围决定排除。逐方法对照区分接口声明和真实业务验收。[范围决定](evidence/serve-scope-decision-20261120/README.md) · [实际进展和发行身份](STATUS.md)

### 客户端版本和 Eval Run 取消

Python 3.42.1、3.55.1 与 Node 7.47.0 均可通过类型化方法发出冻结范围中 231 组 HTTP 动词和路径。Python 2.8.1 中有 107 项缺少对应的方法，另有 1 项使用历史路径。逐项表包括两个语言的调用名称。该表只检查 SDK 实际发出的请求；服务端支持状态与业务验收另见发行回执。[逐方法对照](evidence/serve-sdk-routes-20261126/methods.json)

候选版本以相同的客户身份和父级 Eval 校验处理两条取消路径。Python 2.8.1 在运行资源本身发送 POST，当前 SDK 在该资源的 `/cancel` 子路径发送 POST。两代客户端在原生 TLS 上对同一运行完成了取消与复查，另一客户读取或取消均为 404。[HTTP 记录](evidence/serve-sdk-routes-20261126/business.json)

| 开发接入 | 已验证的业务 | 客户端和部署条件 |
|---|---|---|
| Assistants SDK 轮询与分页（rev494） | 单客户只有一个生成名额时，可在运行中读取状态、消息和步骤。四类列表的非空游标取自对应对象 ID，空页返回空字符串。 | 容量切换、模型退出和独立回退包接管后，原客户端均能读取同一 Run 的历史。跨客户读取返回 404。[发行回执](evidence/serve-assistant-pagination-20261125/delivery.json) |
| Chat 语音与审核响应（rev494） | 发行 OpenAPI 覆盖音频输出、通过音频 ID 续聊，以及内容过滤结束原因和审核流式块。 | 已用原始 HTTP 与 SSE 记录核对官方和发行 schema。[语音记录](evidence/serve-chat-audio-wire-20261125/wire.json) · [审核记录](evidence/serve-chat-audio-wire-20261125/moderation.json) |
| Evals 余弦评分（rev482） | 选择 `text_similarity` 和 `evaluation_metric: "cosine"` 后，运行会用同一客户的嵌入配额计算候选文本与参考文本的相似度。分数为 0 到 1，每次评分的 token 用量记入 `per_model_usage`。 | 通过 `--embedding-model-dir` 配置 Qwen3-Embedding-0.6B，在 `/v1/capabilities` 查看启用状态。使用本地标注样本校准通过阈值。OpenAI 托管评分使用 text-embedding-3-large，两种模型的得分可能不同。[OpenAI 评分文档](https://developers.openai.com/api/docs/guides/graders) |
| Evals 英文 METEOR | rev488 已发行 | 按词对齐、词干和 WordNet 同义词计算分数；复用隔离评分进程、客户取消、截止时间和逐行工作预算。词库随包分发。[源码版 C++ 评分](evidence/native-meteor-20261224/README.md)通过定向验收，已登记版仍使用 CPython。云端的分词与词库版本未公开，该实现已与 NLTK 3.9.2 做差分。[发行回执](evidence/serve-evals-20261125/meteor-delivery.json) |
| Evals 运行报告（rev482） | 从创建、读取、列表或取消响应的 `report_url` 获取 HTML，可查看运行状态、成败计数和各评分项结果。使用同一项目的认证头访问。报告只展示前 100 项评分，完整数据仍可从页面中的两个 JSON 链接读取。 | 原生前置按已验证的 Host、协议和部署前缀生成绝对地址。匹配客户端策略的可选 nginx 前置转发外部地址。旧式匿名上游或固定外部地址的部署可在模型进程设置 `Q4T_EVAL_PUBLIC_BASE=https://llm.example/tenant`。地址只含协议、主机、可选端口与路径前缀，末尾省略斜杠。 |
| Chat 工具历史回放（rev502） | 后续请求省略工具声明时，保留历史调用中空值、布尔值、数字、数组、对象与同形字符串的区别。 | 真实资料查询中的空值和字符串经模型重启与网关换包后，保留原始参数和调用 ID。JSON 和 SSE 均返回正确类型以及 157 条资料路径。[发行回执](evidence/serve-history-argument-types-20261125/delivery.json) |
| Evals 运行取消（rev496） | 取消进入独立名额，可从繁忙客户的普通状态查询中独立准入。 | 真实 SDK、普通读槽占满、取消并发上限与恢复后的租户隔离均通过。[取消验收](evidence/serve-observation-admission-20261125/business.json) |
| 视频角色引用 | SDK 可上传命名参考片段，并按 ID 读取所属客户的元数据。保留原始编码供后续视频任务取用。 | rev498 已验证上传、按 ID 工具查询、租户隔离与损坏输入。监督器重启模型及独立回退包接管后，原角色均可读回。rev500 还支持仅启用一条视频轨的 MP4；两种容量按选中轨读取方向与时长，整份上传原片保留。视频生成待验收。[双轨与 SDK 恢复](evidence/serve-video-track-selection-20261125/delivery.json) |
| ChatKit 语音输入 | 浏览器使用有效的会话密钥向 `/v1/chatkit` 发送 `input.transcribe`，得到 `{"text":"…"}`。部署须配置原生 ASR 模型。 | rev496 已用 WAV、WebM/Opus 验证中文录音、错误处理和接管后的转写。[发行回执](evidence/serve-chatkit-composer-20261125/delivery.json) 历史读取按用户及归档窗口隔离损坏记录。恢复后可用原凭据续聊。 [真实切换](evidence/serve-chatkit-history-scope-20261207/candidate-managed.json) |
| ChatKit 消息反馈和实体提及 | rev490 已发行。浏览器保留评价与标签，管理 SDK 显示提及文本。 | 两份公开 schema 与 49 项配置迁移检查已通过。模型、持久化和恢复验收见[记录](evidence/serve-chatkit-20261125/feedback.json)。 |
| ChatKit 文档两步上传 | 浏览器调用 `attachments.create`，随后按返回地址、凭证和媒体类型 PUT 原始字节。完成前无法引用文件。有效期为 5 分钟或剩余会话时间中的较短者。 | 原生前置采用外部 Host、协议和部署前缀。自定义公开地址可设置 `Q4T_CHATKIT_PUBLIC_BASE`。原生 TLS 实机已用该文档完成两轮问答，rev492 验收了配置切换、模型重启与回退接管。[验证记录](evidence/serve-chatkit-20261125/upload.json) |
| ChatKit 图片附件 | rev516 已发行。模型根据文件 ID 读取原图，文件删除后可从冻结快照重试。真实业务记录保留了间歇拒答。 | 直接上传和两阶段上传均支持 PNG 预览。两阶段的只读地址在预约时返回，上传完成后可显示图片；预览依赖失效和会话到期已有单独验收。[发行回执](evidence/serve-chatkit-image-attachments-20261126/delivery.json) · [浏览器实测](evidence/serve-chatkit-image-attachments-20261126/reserved-previews.json) |
| ChatKit 文档直传 | 浏览器按会话配置分段上传文件，模型读取真实文件，同一线程可在删除上传源后续谈。 | 已验收权限、容量、附件删除和标准历史返回。rev478 已验收部署接管后的原附件与工具回填。两阶段文档上传见本表的「ChatKit 文档两步上传」。[业务回执](evidence/serve-chatkit-20261125/attachments.json) |
| ChatKit 会话与线程（rev478） | 官方 SDK 六项会话和线程管理操作；浏览器消息与函数结果回填、流式回答和历史分页。 | 同项目按用户、工作流及历史策略过滤。主包故障后，重新签发的用户会话可以接续原线程、附件及待回填调用。[发行回执](evidence/serve-chatkit-20261125/delivery.json) |
| Webhook | rev472 提供八项管理方法及后台 Responses、Batch 终态通知，独立 HTTPS 发送器验签、重试并可跨进程接手。 | 需部署方显式配置目的地。订阅方按稳定事件 ID 去重。默认部署关闭出站，订阅和待投递记录可以跨故障接手。[发行回执](evidence/serve-webhooks-20261124/delivery.json)。[实测回执](evidence/serve-webhooks-20261124/lifecycle.json) |
| Agents 托管工作区 | rev474 支持共享工作区、空闲挂起和检查点恢复。rev476 增加含至少两项 Files 引用的异步预热，准备期间可接入会话。 | 客户可订阅就绪或失败事件。创建成功后可删除原文件；准备任务按客户、任务轮转，源文件固定最长一小时。模型退出与独立回退后均恢复了原工作区和待回填调用，两个上传源均已删除。[发行回执](evidence/serve-webhooks-20261124/preparation-delivery.json) |
| Chat、Responses、Agents | 项目资料查询、流式工具事件、工具结果回填、子 Agent 回合及配额恢复 | API Key 区分客户。持久会话跨进程恢复；具体模型、工具及发行组合见[托管业务回执](evidence/serve-agent-workspaces-20261124/subagent-delivery.json)。 |
| Agents 定时任务 | 通过官方 SDK 管理、手动触发或定时投递任务，查询每次投递。模型可在启用 `automations` 的会话内安排唤醒。 | 当前回合等待客户端工具时，唤醒排队。rev470 验证了工具回填和到期投递跨主轻配置、模型退出及网关换包后的恢复。[发行回执](evidence/serve-agent-automations-20261124/delivery.json) |
| Assistants v2 | 注册及更新 Assistant，维护 Thread 和 Message，流式创建 Run，按工具调用 ID 回填，读取步骤、取消及恢复待回填的 Run。附件检索已读取真实发布记录。 | 使用客户 API Key 和 `OpenAI-Beta: assistants=v2`。仅可访问本客户的数据。工具回填及崩溃接手见[发行回执](evidence/serve-assistants-20261124/delivery.json)，跨轮输入预算与恢复见[rev464 发行回执](evidence/serve-skills-20261124/delivery.json)。托管代码执行见下行 rev466 回执。 |
| Code Interpreter 工作区 | Responses 和 Assistants 以 Python 读取授权项目文件、写出可下载文件，流式代码、日志与引用可读回。 | 系统 CPython 3.12 仅在隔离子进程加载；持久化文件，预载标准库。主、轻配置和故障恢复均已按原 ID 接手文件。[rev466 发行回执](evidence/serve-code-interpreter-20261124/delivery.json)。 [业务回执](evidence/serve-code-interpreter-20261124/business.json) |
| Skills 与版本 | 创建、列举、更新和删除技能，保留不可变版本，按 ZIP 或 Base64 下载，工作区可绑定固定版本。主、轻配置和进程恢复已验证版本内容。 | 原生 TLS 和 API Key 隔离客户。服务通过隔离文档工作进程读取包中的 YAML。模型执行技能仍在开发。[发行回执](evidence/serve-skills-20261124/delivery.json) |
| Containers 与容器文件 | 官方 SDK 创建和删除工作区，流式上传和下载文件，从 Files 复制发布记录；源文件删除、模型更换及回退后均可读回原内容。 | 原生 API Key 按客户隔离，使用固定的技能快照。Code Interpreter 使用隔离子进程，禁用网络，保留输出文件。工作区上限为 16 MiB，单文件上限为 8 MiB，共 256 个文件。[发行回执](evidence/serve-skills-20261124/delivery.json) |
| 实时语音翻译 | 独立短期凭据、WebSocket 与浏览器 WebRTC。可选源字幕、目标字幕；WebRTC 以真实远端音轨交付译音。 | Chromium 148 与官方 Node SDK 已实测，跨凭据 401，低额度关闭可见。rev468 主轻配置与整包恢复已验。浏览器媒体轨需要安装可选媒体包及其 Ubuntu 依赖。[恢复回执](evidence/serve-realtime-translation-20261124/delivery.json)。 | [WebSocket](evidence/serve-realtime-translation-20261124/business.json)、[WebRTC](evidence/serve-realtime-translation-20261124/browser.json) |
| 旧版 Realtime 对话与转写 | Node SDK 7.47.0 在原生 TLS 上完成中文转写、文本增量及终态；两种容量均已验证 | SDK WebSocket 助手使用 WSS，部署时为其配置原生 TLS 或可选 TLS 网关。转写须通过支持 transcription intent 的连接助手并显式传入 beta 头。[SDK 回执](evidence/serve-realtime-legacy-sessions-20261124/beta-resources.json) |
| 上传语音翻译 | 中文真实录音译为英文，JSON、纯文本、详尽 JSON、SRT 和 VTT 均已通过两种容量短验 | 配置原生 ASR；字幕还需对齐模型。`whisper-1` 是请求别名，实际后端为 Qwen ASR 和本地 Chat。[双配置回执](evidence/serve-audio-translation-20261124/profiles.json) |

#rev520 支持 Agent 会话的 JSON Schema 输出。客户端在 `agent.text.format` 提交 `type` 和 `schema`。内部 Responses 调用补入名称并启用严格约束，查询会话时返回客户提交的配置。缓存寿命更新应用于后续回合，已失败的模型输出保留在其原回合。

## Python 读取已保存的 Chat 输入

使用 AsyncOpenAI 时，下面两种[异步读取方式](evidence/serve-async-stored-history-20261217/README.md)按需选用。`client` 为已配置超时及重试次数的异步 SDK 客户端。需要限定整段读取耗时时，可在调用方用 `asyncio.wait_for` 包裹恢复操作。取消后不会返回部分历史。

~~~python
from tools.serve_chat_storage.python_client import (
    list_stored_messages_async, restore_stored_history_async, stored_messages_validator,
)

validator = stored_messages_validator()
# 仅展示一页
page = await list_stored_messages_async(client, completion_id, validator=validator,
                                        expected_count=original_input_count, order="desc", limit=20)
# 需要续聊时，从头按升序合并整段输入
history = await restore_stored_history_async(client, completion_id, validator=validator,
                                             expected_count=original_input_count, page_size=20)
~~~

[同步和异步恢复](evidence/serve-sync-stored-budget-20261217/README.md)每次只读取一页。解码后的响应正文（包括空白）和重编码 JSON 分别累计最多 32 MiB。单页读取同样限制响应正文。遇到部分响应、超额或跨页工具结果错配时，助手关闭该页并抛出错误，不返回残缺历史。

手头已有完整消息页时，可[离线还原](SDK_METHOD_COMPATIBILITY.md#离线还原已保存的-chat-消息页)。独立客户端按每页取出的同一份数据累计重编码字节、核对媒体和工具结果。使用设备随包版时先把整页保存为普通 JSON 数据，避免取值期间刷新。

单页的[游标检查](evidence/serve-stored-page-cursors-20261217/README.md)适用于完成列表和消息列表。空页必须没有后续页且两个游标都为 null。非空页的首尾 ID 必须与实际顺序一致，页内不允许重复 ID。通用 JSON Schema 库会忽略 `x-q4t-stored-page`。

使用同一提交的[校验器和分页助手](evidence/serve-stored-tool-fields-20261217/README.md)。单行校验能发现角色和工具字段错配或同批调用 ID 重复。完整工具回合仍需用 `restore_stored_history` 核对。

[消息角色和内容分段](evidence/serve-stored-message-roles-20261217/README.md)由仓库内的扩展校验器核对。用户消息可以只有媒体，助手消息允许空正文。拒答和音频 ID 不能移到其他角色的消息中。

[输入音频规则](evidence/serve-chat-audio-contract-20261217/README.md)按原始用户分段计数，每个请求最多 8 段，解码后的源文件合计最多 25 MiB。普通声明可以检查单条消息内的数量。跨消息合计、Base64 和 WAV、MP3 容器头需用对应版本的配套校验器或原生预检。已存页优先检查原始分段。多页请用 `restore_stored_history` 核对跨页数量。

展示单页时，`list_stored_messages` 会按时间顺序核对页内可见的调用和结果，保留返回顺序。跨页续聊可直接使用[完整历史入口](evidence/serve-stored-page-turns-20261216/README.md)。下面的调用只发起分页读取，返回核对过的输入历史，未包含生成的回答。

~~~python
from tools.serve_chat_storage.python_client import restore_stored_history, stored_messages_validator

history = restore_stored_history(client, completion_id, validator=stored_messages_validator(),
                                 expected_count=original_input_count, page_size=20)
~~~

助手[拒绝部分响应和错误编码](evidence/serve-stored-page-http-20261216/README.md)。引用位置按原值校验，普通整数和浮点类型保持可用。若小数无法无损转成浮点数，读取器会保留 Decimal。

仓库内的[分页辅助函数](evidence/serve-stored-page-identity-20261216/README.md)按 q4t 生成的消息 ID 逐项核对请求归属和位置。已知原始输入消息数时，将下面的 `expected_count` 设为当时的输入条数，不计生成的回答。未知时用 `None`，此时无法证明升序末尾或倒序开头未被截去。ID 仅标识位置，不能认证正文。

使用同一提交的声明和配套校验器，才能[核对展示内容与原始分段](evidence/serve-stored-projection-20261216/README.md)。若校验失败，保留上一页的成功位置，整页不用于续答。

[读取余量检查](evidence/serve-stored-completion-memory-20261216/README.md)也适用于查询完成记录和列表。收到 503 后按相同 ID 或筛选条件重试读取，避免重发生成。

仓库中的 Python 辅助函数已启用[配套校验](evidence/serve-chat-video-contract-20261216/README.md)。它按原视频计数并检查时间戳。应用合并多页时仍须核对完整历史，视觉来源合计最多 8 项。

在仓库内使用官方 Python SDK 时，可用下面的方法按发布的应用 schema 校验每一页。Python SDK 的严格响应类型把已保存输入的角色限定为 assistant；实际记录也包含用户、工具及指令角色。这个辅助函数使用 SDK 现有的鉴权、传输和分页参数，返回通过校验的原始字段。运行示例的客户端环境需要 `jsonschema`。

```python
from tools.serve_chat_storage.python_client import (
    list_stored_messages, stored_messages_validator,
)

validator = stored_messages_validator()
expected_count = None  # 已知时填写原始输入条数
page = list_stored_messages(client, completion_id, validator=validator,
                            expected_count=expected_count, order="asc", limit=20)
while True:
    for message in page["data"]:
        print(message["id"], message["role"])
    if not page["has_more"]:
        break
    page = list_stored_messages(client, completion_id, validator=validator,
                                expected_count=expected_count, order="asc",
                                limit=20, after=page["last_id"])
```

rev504 按公开字段 `refusal` 返回拒答消息。调用方原先提供拒答数组时，读取结果在 `original_content_parts` 中保留原数组；若输入还提供了独立的 `refusal` 字段，该值也予以保留。[发行回执](evidence/serve-stored-message-projection-20261125/delivery.json)

如果单个拒答片段还附有引用和语音 ID，需要保留原片段的位置。
新版 Chat 和 preflight 会把不同的转写追加在片段之后，保留原文上的引用。
旧版 rev794 不含这项修复。详见[带引用的语音续聊](SDK_METHOD_COMPATIBILITY.md#使用已有语音回答续聊)。

从完整语音回包生成历史引用或准备同轮工具时，[独立客户端](evidence/serve-chat-audio-transcript-20261223/README.md)先检查转写。使用设备随包客户端时，由应用在流结束后核对完整转写是否为非空 UTF-8、无 NUL 且最多 1 MiB。已有纯 ID 引用继续由服务按客户和有效期解析。

## 2026-11-08 文本与视觉 v1 验收范围

当时验收了文本 Chat、只读项目资料查询、工具调用、结构化输出、错误与取消，以及分阶段的运行保障与任务恢复。

视觉v1新增显式单槽no-MTP图片/工具/JSON及媒体展开配额组合；
视频方向任务、硬解码未接受，旧托管/持久任务不自动迁移。
详见[视觉矩阵](VISION_SERVICE_V1.md)及[独立结果](VISION_PRODUCTION_RESULT_2026-11-07.md)。

当前发布身份和下一项工作只在[STATUS](STATUS.md)维护；本页维护能力与
边界。原逐阶段叙述移入[历史快照](APPLICATION_SERVICE_HISTORY_2026-11-04.md)，
原结果、失败、证据和日志均保留。[SRV-20合同复核](SERVE_CONTRACT_REAUDIT_2026-11-04.md)
只核对源码与证据；后续[03c锁等待取消](SERVE_PREPARE_LOCK_RESULT_2026-11-04.md)
已新增原生/真实工具短验并交付默认。

该阶段的默认服务封装已完成[原生入口及有界自恢复](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)：
Bearer鉴权、模型/控制器/入口恢复无需nginx或systemd；Python控制面
仍保留。151项不同CPU及3启动/18Chat真实短验通过，当时登记的服务意图为 STOPPED。旧客户端、托管与持久任务仍按各自已验身份使用，
不因新服务入口交付而自动完成协议迁移或视觉恢复组合验收。

## 边界与成熟度

模型计算正确、模板一致、响应可解析、客户端可接入和工具业务正确是
五个不同层次。以下三份记录对应 2026 年 11 月 4 日的验收范围，由
[12k原生监听](SERVE_STARTUP_LISTENERS_RESULT_2026-11-04.md)、
[12l托管截止与停止](SERVE_SUPERVISOR_DEADLINES_RESULT_2026-11-04.md)和
[11k当前协议任务交接](SERVE_TASK_STARTUP_PROTOCOL_RESULT_2026-11-04.md)
分别证明。12l保留首轮监控归属错误的ENV_ABORT，采用通过业务段与定向
停止补验，不能合成为一次连续全流程成功。
固定协议cc321239的[托管组合](SERVE_CURRENT_MANAGED_RESULT_2026-11-05.md)
与[持久任务交接](SERVE_CURRENT_TASK_RESULT_2026-11-05.md)已独立短验；
旧15d7ccb1包保持，任务按已登记方向显式迁移，不会自动升级。
[可选部署profile](SERVE_BOUNDED_DEPLOYMENT_RESULT_2026-11-05.md)已有离线
检查入口；当前ELF+host域4响应/2工具通过，但压力在安全余量处停止，
活跃/排队的内存退场组合未接受。c1653470候选不替代已验41dc8fdb。

“限定已验”仅指链接结果的源码身份、运行配置、客户端版本和用例范围。
当前托管包的短验配置为单槽、8192上下文、2048预填充及独立运维端口；
不能把它扩张成208896上下文、多槽或所有可选项同时开启的组合验收。
历史证据需按依赖变化判断可复用性；版本摘要一致也不等于语义完备证明。

## 运行方式与可选能力

用户明确高级功能在执行时选择启用。基础直连开发不要求先提供LAN、
证书、来源网段或API Key；启用某项时才核对其配置、依赖和实际部署。
已有内存准入等基础保护保持默认行为，不把“可选高级部署”理解为关闭
既有保护。准备包不等于启动、安装或验收。

| 运行方式 / 能力 | 启用边界 | 已有证据与限制 |
|---|---|---|
| 本机文本Chat | 原生serve；默认loopback，不要求TLS材料 | JSON/SSE、工具与错误合同；[03c 阶段短验](SERVE_PREPARE_LOCK_RESULT_2026-11-04.md) |
| 独立运维入口 | 显式`--operations-port`，默认0；仅loopback | 公共慢头满额下运维可用；自身控制/观测仍各4额 |
| 独立Key、来源限制与可选TLS | 原生入口验证 Bearer、Host 和实际 CIDR，可自行终止 TLS 或 mTLS，外部网关按需接入 | [原生入口短验](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)；实际LAN/DNS/证书/防火墙另验，不强制nginx |
| 服务托管 / 重启 | 原生serve不隐式启动Guardian；显式新service包具有持久预算与有界恢复，旧托管包按原合同运行 | [模型/控制器/入口恢复](SERVE_NATIVE_INGRESS_RESULT_2026-11-08.md)已验；不重放旧请求，Guardian整树死亡需外层启动 |
| 部署组合/回退检查 | 显式profile prepare/check，固定包摘要 | [工具与有限结果](SERVE_BOUNDED_DEPLOYMENT_RESULT_2026-11-05.md)；只检查身份与组合，不授予业务接受；内存退场组合NO_GO |
| host记账域 | 显式host memory high/max及tasks max配置 | [02k](SERVE_HOST_ENVELOPE_RESULT_2026-11-04.md)；不覆盖全部CUDA物理RAM记账 |
| CUDA申请额度 | 原生默认auto，可显式调整`--cuda-allocation-limit-mib` | [02j2生产接线](SERVE_CUDA_QUOTA_INTEGRATION_RESULT_2026-11-04.md)；申请额度不是整机物理RAM硬限额 |
| 告警、通知与私有留存 | 显式观察器、接收器、目的地及保留策略 | [12c](SERVE_NOTIFY_RESULT_2026-11-04.md)、[12e](SERVE_RETENTION_RESULT_2026-11-04.md)等本机短验；正式渠道按需验收 |
| 持久项目任务 | 独立应用入口和显式 TLS 配置。项目任务使用自己的日志与幂等键，Chat 可显式保存对话 | [当前交接](SERVE_CURRENT_TASK_RESULT_2026-11-05.md)：已存工具结果复用、永久保键、显式兼容迁移；UNKNOWN不自动重放 |

## 项目安全记录

具备此能力的版本提供 `GET /v1/safety/alerts/{id}` 和
`GET /v1/safety/cases/{id}`。客户通过自己的 API Key 读取已审核的
告警和案例。订阅 `safety.alert.created`、`safety.warning_issued` 或
`safety.deactivation_issued` 后，通知中的 `data.id` 可用于查询。
同一记录 ID 对其他客户返回 404。

操作员在服务主机以 q4t 的运行身份提交已审核记录。对象目录选择具体服务，
`--client-id` 指定已配置的客户。输入 JSON 包含 `resource`，字段与上面的
公开响应一致。告警中的 `request_paused` 应取自实际的阻断登记结果。
案例的 `notice.type` 记录已出具的警告或停用通知。这条命令不会发起停用操作。

```bash
q4t safety publish --object-store-dir /srv/q4t/objects --client-id alpha < approved.json
```

同一个客户重复提交相同的已审核记录会得到相同回执。改变内容并沿用原 ID
会返回冲突。默认保留期从 `created_at` 起算 30 天，也可在输入外层用
`record_expires_at` 指定 Unix 秒，受对象库的保留上限约束。零数据保留告警
的 `reason` 为 null。若授权提供临时说明，同时提交
`resource.detailed_explanation` 和 `explanation_expires_at`，服务将说明存于
单独到期的对象中。说明到期后仍可读取在保留期内的告警摘要。

## API 兼容矩阵

[冻结目录](evidence/serve-scope-decision-20261120/endpoints.json)按路径划分范围。
[方法核对工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_audit/scope_methods.py)按 HTTP 方法和路径统计，
排除组织管理的微调模型删除操作。rev792 的[发行声明](serve-openapi-bundle-v1.json)
在 231 项必做方法中有 219 项匹配预期成功状态码。[未声明的 12 项](evidence/serve-storage-guard-release-20261216/issued.json)
涉及图像生成和编辑、视频生成和资产管理、内容来源检测。图片和视频输入理解另有实测。

方法声明、实际调用、SDK 流式处理和跨故障恢复分别验收。
查部署依赖和待验组合请看[有限队列](DELIVERY_QUEUE_2026-12-12.md#当前有限队列)。

六版官方 SDK 均在同一 Thor 主包上收到了两种 400 和一种 404。Chat 的温度、Responses 的嵌套 metadata 字段及未知模型都带有准确的参数名，异常的请求 ID 与 HTTP 响应头一致。每版都读到了 Chat 的流式答案 42 和唯一的 stop 终态。为区分标准和 beta 入口，同一主包另行补录 12 次 Responses 拒绝请求，查询串逐条为空。验证时设备登记为 rev670，相同主包随后登记为 rev672。能力表按方法和 SDK 版本给出 1,386 行。历史业务中有 453 个方法与版本组合观察到鉴权后的错误，加上本次为 458 个。rev660 的工具结果由四版 Python 和两版 Node 分别在模型替换与网关接管后完成续流，核对了两代对象 ID 和终态序号。未观察到的单元格留空。401 质询、受控上游重试和录制终态回放各自注明来源。 [逐方法 SDK 表](evidence/serve-inference-sdk-matrix-20261204/matrix.csv) · [实机错误与流式回执](evidence/serve-inference-sdk-matrix-20261204/business.json)

托管模型替换与独立网关回退均已验证，客户用新会话能够接手原工具调用。[rev514 发行回执](evidence/serve-chatkit-reasoning-workflow-20261126/delivery.json)

跨配置验证覆盖读回真实历史摘要、接手续签会话中的工具调用，以及两种身份隔离。主轻配置都从浏览器和管理 SDK 读到相同的公开任务，轻配置用原调用继续回答发行号 512。[验收记录](evidence/serve-chatkit-reasoning-workflow-20261126/profiles.json)

rev514 通过浏览器的 workflow 和管理 SDK 的 chatkit.task_group 提供同一份公开摘要。流式更新、终态和线程历史使用同一条目 ID。摘要步骤拒答时保留原业务答案，摘要可以为空。定向短验中，模型新生成了 1 份公开摘要。[业务回执](evidence/serve-chatkit-reasoning-workflow-20261126/business.json)

ChatKit 的管理 SDK 与浏览器 POST 共用存储。rev506 已验证 21 条消息分页，也能从原用户消息重试，保留此前上下文及附件快照，通过原线程提交新生成的工具结果。rev508 首次实现固定参考的全部 16 个浏览器操作名。新增结构化输入回填、流式和同步自定义动作，已验证同一工作流在模型和网关故障后继续。[rev508 发行回执](evidence/serve-chatkit-actions-20261125/delivery.json) [分页回执](evidence/serve-chatkit-page-defaults-20261125/business.json) [重试回执](evidence/serve-chatkit-retry-20261125/business.json) [恢复与发行](evidence/serve-chatkit-retry-20261125/delivery.json)

工作流可用 Agent metadata 的 `q4t_chatkit_structured_input_tool` 指定一个已注册函数。当该函数返回含 `inputs` 的有效提问参数时，浏览器收到带稳定 ID 的 `structured_input`，可用 `threads.add_structured_input` 回填选择或自由文本。管理 SDK 可按同一 ID 查看原函数调用及结果。历史工作流继续使用普通工具输出。该能力已在 rev508 发行。[业务回执](evidence/serve-chatkit-structured-20261125/business.json)

工作流可通过项目管理凭据上传 JSON 动作文件，并将其 Files ID 登记为 Agent metadata 的 `q4t_chatkit_actions_file`。文件中的 `actions` 是动作名到 JavaScript 源码的映射。签发 ChatKit 会话时按项目权限读取并固定代码；删除源文件后，已签发会话可继续使用该版本，新会话须有可读的部署文件。普通模型请求沿用原工作流。

动作名由浏览器提交。处理程序在项目已有的隔离 JavaScript 工作者内运行，可以从 `actionContext` 读取 `action`、`sender`、`thread`、`state`、`state_variables` 和 `streaming`。例如，登记为 `show_release` 的处理程序可使用下列代码：

```js
const value = String(actionContext.state_variables.revision);
text({widget: {type: "Card", children: [{type: "Text", value}]}});
```

工作流调用一次 `text` 提交状态和组件。同步动作返回 `updated_item` 或空值；流式动作可在工作者内调用 `progress("读取发行记录")`，浏览器收到进度后可以断开请求。每次动作最多发送 64 次实时进度，每次最多 4096 个 UTF-8 字节。结果中的 `progress` 和 `effects` 仍按原协议在提交后发出。结果可以附带 `notices`、字符串或空的 `title`，流式动作还可用 `remove_sender: true` 移除触发动作的组件。线程标题、组件和状态在同一修订上原子提交。写入冲突或无效结果在发出首条进度前返回 HTTP 错误，之后发出终止错误事件；此前已送达的进度不代表写入成功。默认 rev510 已交付上述行为。10 个 JSON 操作、6 个 SSE 操作有分操作输出合同；业务回放覆盖 12 种事件，其他线程条目及嵌套更新形态仍需验收。[发行回执](evidence/serve-chatkit-browser-output-20261125/delivery.json)[动作与合同验收](evidence/serve-chatkit-browser-output-20261125/business.json)

已登记的工作流动作可通过 `text({status: {type: "locked", reason: "等待审核"}})` 锁定线程，使用 `closed` 关闭，使用 `active` 重新接收输入。只有锁定和关闭支持可选的理由。管理 SDK 对未给出的理由返回 `reason: null`，浏览器省略该字段。公开的 `status` 控制输入，动作私有的 `state` 保存工作流数据。浏览器的 `threads.update` 继续用于修改标题。

标题和公开状态随动作在同一修订中提交。流式动作在元数据发生变化时发送一次 `thread.updated`，同步动作可用 `threads.get_by_id` 读回结果。已锁定或已关闭的线程仍可读取历史，并能运行已登记的审核动作。新增消息、从条目重试、回填客户端工具和提交结构化输入均返回 HTTP 409，错误码分别按线程状态取 `chatkit_thread_locked` 或 `chatkit_thread_closed`。重新开放后可在原线程继续会话。

rev518 为流式动作处理程序提供 `streamWidget(root)`。每次传入同一条目的完整快照。有发送者时更新原条目，新组件的 ID 由服务端生成。为文本组件设置稳定的 `id` 后，客户端可以按增量显示后续字符。下面的处理程序先显示“发行”，再补上从工作流状态读取的版本号。

```js
const card = value => ({type: "Card", children: [
  {type: "Text", id: "release", value}
]});
streamWidget(card("发行"));
streamWidget(card("发行 " + actionContext.state_variables.revision));
```

要替换单个后代组件，调用 `streamWidgetComponent("release", {type: "Text", id: "release", value: "复核通过"})`。目标取自当前动作的快照或其发送者。浏览器收到 `widget.component.updated`，事件中的 `component_id` 标明旧位置。新组件可以改用另一个 ID 或省略 ID；后续动作按更新后的树查找目标。组件 ID 冲突、目标不存在或合并后的树超过读取预算都会终止动作。

只更新组件时，处理程序正常返回即可。还需修改状态时，在结尾调用一次 `text({state: ...})`。工作者成功退出并提交线程修订后，浏览器会收到新条目的 `thread.item.done` 或已有条目的 `thread.item.replaced`。在此之前看到的快照是临时结果，若收到错误或连接中断，可重新读取线程来恢复已提交内容。`progress` 和 `streamWidget` 共用 64 帧及 512 KiB 的工作者消息预算，单个组件快照最多 64 KiB，每条进度文本最多 4096 个 UTF-8 字节。

模型替换及网关换包后均从原附件答出发行号 510。[rev512 发行回执](evidence/serve-chatkit-generation-stream-20261125/delivery.json)

真实主轻配置验证了中断回答和资料附件随原线程恢复，下一次提问得到原资料中的数值。两类越权读回均返回 404。[跨配置回执](evidence/serve-chatkit-generation-stream-20261125/profiles.json)

默认 rev512 的普通生成流公布 `stream_options.allow_cancel`。同一请求断开后，原作业结算为 `cancelled`，线程保存服务端停止时已生成的非空助手文本。续聊时模型收到一条隐藏中断说明。显式后台 Responses 的观察连接仍可断开重连以继续读取同一作业。[断开验收回执](evidence/serve-chatkit-generation-stream-20261125/cancellation.json)

默认 rev512 将来源编号按消息和内容段分别计数，同时保留 Unicode 字符位置。注册工作流的网页搜索沿用 Agent 的域名、位置、上下文大小和联网模式；浏览器可指定已注册的 web_search。已验证引用在 SSE、历史页和管理 SDK 中的各自格式。[引用与错误终态](evidence/serve-chatkit-generation-stream-20261125/business.json)

下表计入发行 OpenAPI 中的 q4t 扩展和运维接口。部署时应以实际启用的入口和模型配置为准。 [Chat schema](serve-chat-request-v1.schema.json) · [原生输入语义](serve-input-semantics-v1.json) · [发行 OpenAPI](serve-openapi-bundle-v1.json)

<!-- q4t-current-contract-counts -->

| Chat 顶层字段 | OpenAPI 路径 | HTTP 方法 |
|---:|---:|---:|
| 53 | 168 | 248 |

`/v1/responses` 上的 `POST` 创建和 `GET` WebSocket 升级各计一项方法。
`GET /v1/chatkit/sessions/{session_id}/status` 是独立的会话状态查询，计一条路径和一个方法。

总计划范围含 231 个 OpenAI 方法。rev668 的主包和回退包均为其中 219 个声明了与官方一致的 HTTP 成功状态码。按 116 组历史业务记录汇总，这 219 个方法各有六版官方 SDK 的 HTTP 回执，共 1,314 个方法与客户端版本组合。旧版 SDK 缺少类型化入口时使用其通用 HTTP 方法。可选字段、流式终态与故障恢复分别查对应业务记录。其余 12 个图像／视频生成、视频资产管理和内容来源检测方法仍待配备实际后端。 [发行声明核对](evidence/serve-model-asset-headroom-20261203/delivery.json) · [六版 SDK 业务索引](evidence/serve-prompt-voice-20261201/sdk-coverage.json)

| API / 能力 | 当前状态 | 限制与证据 / 行动 |
|---|---|---|
| POST /v1/chat/completions | 已验，子集 | 单模型；n=1..128独立choice，串行执行、同一请求生命周期 |
| GET /v1/models 与模型详情 | 原生目录已实现 | 列出服务模型、别名及已配置的嵌入、ASR、TTS 模型。`GET /v1/models/{model}` 返回登记信息，未知 ID 返回 404。删除已加载基础模型返回 403。 [目录与模型请求处理](../src/server/chat_metrics.cpp) |
| GET /v1/capabilities | 已验，Q4T 扩展 | 实现身份，不是发布或质量证明 |
| messages | 文本历史与工具回填已验 | 多条 system 或 developer 按出现顺序进入模板。用户、助手和工具保持各自角色，回填按工具调用 ID 关联。旧式 function 与自定义工具历史均有实际客户端验收。 [消息合同](SERVE_CHAT_INPUT_2026-11-08.md) · [工具历史回执](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json) |
| message.name | 已实现并短验 | JSON转义的参与者信息，4096 UTF-8字节上限；按名称取回用户信息已通过真实SDK；不作鉴权身份，tool_call_id负责工具关联 |
| prompt / parse_response=false | 已验，Q4T 扩展 | raw 文本；不解析工具或推理 |
| JSON / stream=true | 限定已验 | 首帧提前；5秒注释心跳；finish → 可选 usage → DONE；中断不能当完整响应 |
| content / reasoning_content / reasoning | 05a限定已验 | 默认reasoning_content，可用reasoning_field选择；JSON/SSE固定单字段；历史别名相等合并/冲突拒绝 |
| include_reasoning | 05a限定已验 | bool默认true；false隐藏解析出的推理，计算/usage保留；raw/unparsed与null拒绝，不是正文过滤或隐私隔离 |
| thinking_token_budget | 05b限定已验 | parsed messages精确整数0..2147483647/null；自然配额+最多14强制边界token，总输出优先；MTP预留pending后回退；不是FLOPs上限 |
| function tools / tool_call_id | 已验 | ID 唯一完整批次；文本结果可乱序归一；客户端执行 |
| tool_choice | 已验，子集组合 | auto / none / required / named；named 恰好一个调用，显式约束模式仅 parsed messages |
| 历史函数参数回填 | rev486 已发行 | 带 ID 的历史调用及旧式 function_call 可保留被工具拒绝的参数原文；后续轮次可按校验错误重新生成调用。 |
| parallel_tool_calls | 已验 | false 最多一个；true 允许多调用，不代表应用并发执行 |
| allowed_tools / 工具参数 SSE | 官方 SDK 实测 | auto 与 required 可限制允许的工具。两条并行调用各收到 15、17 个非空参数片段，客户端按索引及 ID 重组后分别读取项目资料。截断、取消均执行 0 次。 [原始业务核对](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json) |
| legacy functions / function_call | 已发行 | named 与 auto 均有实测。旧式结果可回填，同一历史可迁移到现代 tool_calls。 [兼容验收](SERVE_LEGACY_TOOLS_2026-11-08.md) |
| custom tools | 已发行 | text、regex、Lark 有真实资料读取回执。同一批次可以包含一个 custom 调用和一个 function 调用，两种结果分别绑定各自 ID。 [自定义工具验收](SERVE_CUSTOM_TOOLS_2026-11-08.md) |
| strict / JSON Schema 输出约束 | q4t-json-schema-v2 已发行 | 支持已审核范围内的本地引用、递归、anyOf 和数值约束。生成时施加 token 约束，完成时验证输出。 [支持范围与实机验收](SERVE_SCHEMA_V2_2026-11-08.md) |
| max_tokens | 已验 | 正整数；包含推理 / 模板生成 token；受上下文容量约束 |
| max_completion_tokens | 已验 | 与 max_tokens 共用生成预算；两个字段同时非空时拒绝歧义 |
| temperature / top_p / n | A03子组已验 | 0..2 / 0..1 / 1..128；默认1/1/1，实际采样；显式温度0且无额外约束保留greedy MTP |
| penalties / seed | A03子组已验 | presence/frequency -2..2，按本choice生成历史；精确signed int64 seed，逐choice独立RNG |
| stop | 约束与缓存组合已发行 | 字符串或最多 4 个停止串，每串上限 256 UTF-8 字节。可与 JSON、工具约束及状态缓存结合。命中停止串后仍须满足终态要求，半段工具调用不会进入执行。 [组合验收](SERVE_STOP_COMBINATIONS_2026-11-17.md) |
| logprobs / logit_bias | A03子组已验 | 原始模型分布，top_logprobs 0..20；词表内ID的-100..100 bias实际执行；边界token保留真实bytes |
| prediction | A03已验 | 字符串/text parts目标验证、部分回滚与accepted/rejected usage；拒绝token计入预算/配额。真实JSON/SSE/strict/bias/取消后MTP通过，见[prediction交付](SERVE_PREDICTION_2026-11-08.md) |
| response_format | 文本与结构化输出已验 | 支持 text、null、json_object、json_schema。真实资料查询已验证函数工具及随后受 schema 约束的 JSON 答案。 [文本与媒体组合](SERVE_SCHEMA_V2_2026-11-08.md) |
| stream_options.include_usage | 已验 | 各choice块usage:null，全部finish后一次汇总usage；请求logprobs时携带真实概率；中断不保证收到尾帧 |
| chat_template_kwargs | 已验，Q4T 扩展 | thinking/preserve/effort/vision ID；能力端点给出范围 |
| 未知字段与持久 Chat | 按端点校验 | Chat 拒绝未声明的顶层字段。显式 `store: true` 可保存 Chat，`metadata` 按字段数量、名称和值的长度校验。六版 SDK 均有持久 Chat 的真实请求。 [Chat schema](serve-chat-request-v1.schema.json) · [持久 Chat 回执](evidence/serve-stored-chat-sdk-20261128/business.json) |
| 错误 JSON | 已验，Q4T 错误码 | 显式输入位置param、统一封套与追踪头；01c补齐工具/控制/递归schema路径，转义键不混淆层级；无法归属输入字段的运行错误仍可null |
| SSE 错误 | 已验 | 首帧后HTTP200内error＋DONE；部分写失败直接截断，不追加第二终态 |
| POST /v1/requests/cancel / deadline | 已验，Q4T 扩展 | 202仅接受，404不证明未执行；03c准备tokenizer等待已检查自身取消，其他锁/GPU在途计算无硬抢占保证 |
| 提示缓存 | 已验，按策略复用 | Chat 默认隐式匹配。内容块通过 `prompt_cache_breakpoint` 指定显式断点。媒体要核对完整视觉块和位置。[请求规划](../src/server/prompt_cache_policy.cpp) · [媒体缓存](evidence/serve-media-state-cache-delivery-20261117/README.md) |
| request_id / session_id | 已验，Q4T 扩展 | 前者用于活跃 ID 去重，后者在显式开启私有缓存时选择同进程模型状态快照。重启后需重新预填充 |
| X-Request-Id | 已验 | 128字节受限ASCII，自动128随机位；与JSON请求/取消ID独立，不提供幂等 |
| GET /healthz、/livez、/readyz | 限定已验 | 三者语义不同；TCP连接成功不等于ready；GPU/PLE永久故障、排空、内存压力或必要内存观察失效关闭ready；辅助NVML/日志/metrics失能不据此判健康模型失效 |
| HTTP 媒体、方法与查询 | 按路由定义 | Chat 接收 JSON，文件上传接收 multipart/form-data。列表接受已声明的查询参数，未知参数和带正文的 GET 返回 400，错误方法返回 405 和 Allow。 [发行 OpenAPI](serve-openapi-bundle-v1.json) |
| 控制入口 / 慢读 | 限定已验 | 4控制连接预留；业务/观测满仍健康和有效取消；普通增量流真实EAGAIN后取消回收；不保证慢头洪泛 |
| GET /metrics / 观测入口 | 12b/12g/12l限定已验 | 公共4观测/4控制；可另启loopback运维监听，136公共慢头满时已验可用；每个入口自身仍有上限，监督器观测有总截止并响应stop |
| POST /v1/chat/preflight | SRV-07限定已验 | 共用合同/模板/分词/预算；可选prompt/IDs；不预留资源或保证执行 |
| GET /v1/config | SRV-07/02b/12b/02i限定已验 | 实际容量/来源、准入/等候、连接分区及媒体解码/函数能力；私有v1 schema/指纹随合同更新，固定消费者需选版本；不暴露模型目录/凭据 |
| 请求准入 / slot队列 / RPM/TPM | [客户端治理](SERVE_CLIENT_GOVERNANCE_DELIVERY_2026-11-05.md)限定已验 | chat/preflight共享上限；v2策略显式启用分钟请求/token额度及准备后按client轮转准入；默认策略关闭时维持容量FIFO，不保证GPU时间/时延公平或RAM预留；新service恢复等待完整分钟窗口，原生进程额度本身不持久化 |
| 内存准入 / 申请额度 | 02c至02e/02j2/02k限定已验 | MemAvailable准入、生产CUDA申请额度、可选host记账域；各有计量口径，不能合称Thor整机物理RAM硬上限 |
| 设备/host资源错误 | 02f至02i限定已验 | 已知OOM恢复，未知设备/释放错误停服，host固定错误封套，视觉加载失败拒绝启动；不覆盖所有外部库故障或物理OOM |
| 机器 schema | 随发行包提供 | Chat 字段及发行 OpenAPI 可离线读取，动态预算及约束编译由运行时检查。 [发行 OpenAPI](serve-openapi-bundle-v1.json) |
| Responses / Assistants / Batch | 已有原生实现和实机 SDK 回执 | Responses 支持存储、流式回答、工具回填。Assistants v2 有助手与线程 CRUD 验收。Batch 有文件提交、逐行结果及取消业务。依赖图像与视频生成的 Batch 行仍待对应后端。 [Responses 工具历史](evidence/serve-hosted-tool-history-20261203/business.json) · [Assistants](evidence/serve-assistants-crud-sdk-20261129-device/verification.json) · [Batch](evidence/serve-issued-batch-sdks-20261201/business.json) |
| 图片 / 视频 / 音频 | 已有输入理解和语音业务 | 图像与视频可作为输入，已验从持久化快照续问。配置相应模型后可运行语音转写、语音合成及实时通话。图像和视频生成、视频资产管理及来源检测的 12 个方法仍待实际后端。 [视频续问](evidence/serve-video-regions-20261126/delivery.json) · [语音合成](evidence/serve-prompt-voice-20261201/business.json) · [转写及文本隔离](evidence/serve-model-asset-headroom-20261203/framing-registered.json) · [实时通话](evidence/serve-live-primary-light-20261123/business.json) |
| OpenAI Python SDK | 四个版本已有真实 HTTP 回执 | 2.8.1、2.33.0、3.42.1、3.55.1 均进入逐方法成功记录。流式、错误和恢复按场景另有验证。 [逐方法索引](evidence/serve-prompt-voice-20261201/sdk-coverage.json) |
| OpenAI Node SDK | 两个版本已有真实 HTTP 回执 | 6.34.0、7.47.0 均进入逐方法成功记录。7.47.0 另有工具流、取消及结果关联的原始记录。 [逐方法索引](evidence/serve-prompt-voice-20261201/sdk-coverage.json) · [工具业务](evidence/serve-chatkit-terminal-history-20261203/chat-tool-protocol-review.json) |
| 其他 SDK / 框架 | 未验证 | 不从 Python / JS 或自有客户端通过外推 |
| 鉴权 / TLS / 多客户端隔离 | 原生入口已发行 | 可配置原生 TLS、mTLS、独立 API Key、CIDR 和 CORS／OPTIONS。浏览器 JSON、SSE 已通过原生入口验证，可按部署需要另配前置代理。 [原生 TLS 业务](evidence/serve-native-access-20261108/business-01/execution/result.json) · [原生接入发行与回退](evidence/serve-native-access-20261108/delivery-01/result.json) |


实现入口：[请求合同](../src/server/chat_contract.cpp)、
[模板](../src/server/chat_template.cpp)、[能力声明](../src/server/chat_capabilities.cpp)、
[HTTP接入](../src/server/chat_http.cpp)、[输出](../src/server/http_response.cpp)。
通过前一次响应或会话续接程序时，保留[完整的前序记录](SDK_METHOD_COMPATIBILITY.md#续答时核对程序归属)。逐项绑定父程序、子调用和结果。中断记录也要核对，避免把已经结束的程序当成待执行操作。
同一程序再次取数时，按[首次派发的工具声明](SDK_METHOD_COMPATIBILITY.md#原程序的第二次工具调用)核实新参数和结果。完整重交时保留每次调用及回填，未存储的 HTTP 响应不能用作已存父 ID。

读取程序调用后的结构化回答时，先按[客户端版本和最终消息](SDK_METHOD_COMPATIBILITY.md#读取结构化项目查询)取得原文，
再按原授权核对程序 ID、每项工具回填和业务答案。进度消息、提前结束的回答和 SDK 已解析字段不能单独触发交付。

客户端声明的函数由应用校验并执行。Responses 的托管工具由服务按配置执行，历史回传仅用于提供上下文。 [托管工具回放回执](evidence/serve-hosted-tool-history-20261203/business.json)

## 客户端与恢复边界

[Python SDK 的单次写入和查回](SDK_METHOD_COMPATIBILITY.md#为一次写入或恢复保留原项目)固定原项目与默认头。
复制 SDK 时请保留原进程环境，动态凭据要对应原租户。操作键、重试计数和 beta 选择器不能由环境补入。
八文件包可读 Responses，首次写入另取写入助手。设备限制不变。

独立包 `3d81d9677fa5` 支持[按回答 ID 查询一次](evidence/serve-stored-response-read-20261217/README.md)。后台任务还在运行时，应用可使用已保存的 ID 继续 GET。一次只发一条 GET，沿用原请求的校验，额外返回字段须按本次 GET 明确选择。`ResponsePending` 只提供 ID 与状态。

[两轮发行记录查询示例](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/tools/examples/response_project_receipt.py)可用[十四文件查询包](SDK_METHOD_COMPATIBILITY.md#两轮发行记录查询包)或完整源码。
下文以解包根目录或原检出为准。应用另备公开记录，在 `build/` 或 `.q4t-work/` 下为每项操作分配独立私有目录。
服务端需支持创建回执。应用固定服务与租户身份、公开记录的路径和摘要，不把凭据交给模型。

[项目查询错误处理](#发行记录查询的错误处理)适用于以下 Chat 和 Responses 示例，包括 beta Responses。

Chat 和 Responses 从 v4 起均核对[事件末尾](evidence/serve-project-event-tail-20261220/README.md)。
接手新任务时，配套客户端须能读取 [Chat v5](evidence/serve-chat-answer-ledger-20261222/README.md)
或 [Responses v6](evidence/serve-project-structured-20261222/README.md) 对应的目录。
Chat 工具流的 `received`、Responses 回答流的 `answer-events` 记录最后一个完整事件的摘要。
恢复或离线核对时，即使恰好从完整事件间截短，也会报 `lookup_unresolved`。
保留整个目录和原请求，核对原服务记录。不要删除文件、降级格式、换键或再读资料。
回退应用时保留能读在途目录的完整查询包或原源码，继续用它处理已建任务。
旧目录按原版本接续，无法补证过去有没有丢失完整事件。请另行保护目录和备份，
本地摘要无法识别整份事件文件连同摘要一起回退到自洽的旧副本。

以下项目查询示例固定读取 rev794 的历史发行回执，答案为 `794`。记录身份和处理请求的服务版本可以不同。新任务查询当前登记时，应将路径和 SHA-256 一起改为[当前发行回执](evidence/nvfp4-device-20261229/issued.json)的实际值，既有操作继续使用原记录。

使用同步 Python 的 [`ChatReleaseLookup`](evidence/serve-chat-answer-proof-20261220/README.md) 时，给 `ChatClient` 配置直接可达的原生 TLS 地址、CA 和密钥。
使用查询包或原检出中配套的 `tools/examples/chat_client.py`。
先取 `caps = api.capabilities(model=model)`，确认支持 `application_state.stored_chat_creation_receipt`。
同一业务只调用一次 `start`。应用重开已有任务时传入原目录、原身份和原模型，调用 `resume`。

```python
from tools.examples.response_project_receipt import ChatReleaseLookup

job = ChatReleaseLookup(
    operation_dir, api, tenant=tenant, model=model,
    record="docs/evidence/serve-combined-delivery-20261217/issued.json",
    sha256="43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83")
proof = (job.resume if recovering else job.start)(capabilities=caps)
```

新操作使用 [`chat-release-v5`](evidence/serve-chat-answer-ledger-20261222/README.md)。工具轮为 SSE，回答轮为 JSON。默认回答正文是纯数字。
回答历史写入后、最终凭据写入前中断时，请按原键查回。v5 还核对服务档位、用量、审核结果和审核计数。
即使文字相同，这些字段变动也会阻止签发。仅修改 `metadata` 或改写等值计数可以接续。
保留原目录查清差异，原结果恢复后仍可继续。回退到 `e59a8f0fe` 时，v5 目录须保留原查询客户端。
旧目录不补记当时没有核对的账目。
要让正文符合[发行记录 Schema](evidence/serve-chat-release-schema-20261220/README.md)，
在创建和每次恢复时都给 `ChatReleaseLookup` 传 `structured=True`。
服务需声明 `structured_output.available` 和 `json_schema`。回答轮只接受含整数字段
`publication_revision` 的单个对象，值必须与指定记录完全相符。返回的凭据字段不变。
切换格式会在请求前停止。保持客户端和传输配置稳定。查询在每次发送和返回时核对身份。
遇到地址或密钥变化时保留整个操作目录，按原身份核对。已收到并核验的完整回答不能用不同的查回结果替换。
已有最终凭据可以离线核对，使用原身份和格式调用 `resume(capabilities=None)`。
若升级后旧任务报 `unrelated stream event record`，保留原目录，用[能读取两种历史的客户端](evidence/serve-project-structured-20261222/README.md)接续。
旧版 Chat 曾在相同目录版本下使用两种不同的起始摘要。新版按原任务校验每一帧，保留原文件。
仍有冲突时停下核对，不要删掉历史或重新执行工具。回退到 `0b4e659c7` 时，较早的 Chat 历史须保留新版读端。
[发行号查询](evidence/serve-chat-lookup-refusal-20261220/README.md)只有在 `refusal` 缺省或为 null 时才接受正确数字。
若返回拒答字符串（含空串），同步示例报告 `Chat release lookup refused`，保留原始观察，不写入最终凭据。
旧版已经结案的凭据无法补证当时没有拒答。需要复查时请核实首份原始回答。
首次完整回答即使发行号错误也会留下摘要。
再次查回的回答有变化时，同步 Python 抛出 `UnresolvedRead`，不可换键重发或再次读取资料。
请保留整个私有目录，包括 `answer-history`、`answer-tip` 和可能存在的 `answer-tip.next`。
首次中断发生在回答正文到达前时，允许查回。已有 `final` 时在本地复核凭据，不再发出 Chat 请求。
v1、v2 的历史凭据只能证明原来记录的字段。旧任务开始写入新历史后，请保留新版程序接续。
回退时仅给新任务使用旧程序，并由应用核对回答是否改变。

**把 Chat 查询交给另一个客户端。** [实测接续](evidence/serve-chat-project-async-20261220/README.md)
沿用上述目录。使用同一份查询客户端、同一系统用户和绝对路径。保持租户、模型、记录、摘要、
回答格式、静态密钥和直接可达的 `/v1` 地址一致。同步 Chat 目录没有绑定 SDK 组织和项目，
请在专用 SDK 客户端中留空这两项，包括环境默认值。避免默认查询参数、动态密钥、额外认证、
自定义身份头和底层自动重发。示例对两轮请求关闭 SDK 重试及自动跳转。

异步 Python 把上例的 `api` 换成 `AsyncOpenAI`。新任务只调用一次
`await job.start_async(capabilities=caps)`。接手用 `await job.resume_async(capabilities=caps)`。
Node 传入配置了相同地址、CA 信任和密钥的 OpenAI 客户端。下例接手普通任务，
严格 JSON 任务需在两端始终启用 `structured`。

```js
import { ChatReleaseLookup } from './tools/examples/js/response_project_receipt.mjs';
const job = new ChatReleaseLookup(operationDir, client, {
  tenant, model, structured: false,
  record: 'docs/evidence/serve-combined-delivery-20261217/issued.json',
  sha256: '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83',
});
const proof = await job.resume({ capabilities, signal });
```

Node 新建用 `job.start({ capabilities, signal })`，可省略 `signal`。两种入口通过匿名管道把身份
和响应字节交给同版短时 Python 进程。异步 Python 使用当前解释器，Node 从可信 PATH 运行 `python3`。
目录只保留身份摘要。每次响应最多 1 MiB。取消本地等待后，等原调用退出并释放锁再接手。
若原工具读取已认领而没有结果、查不回原响应或原件不符，保留现场并对账。禁止另起相同业务。
已有最终凭据时可[只核对本地记录](#只核对项目查询凭据)。需要回退时，同版同步 Python 仍可处理原目录。

使用 `ResponsesReleaseLookup` 时，给 SDK 配置直接可达的服务地址，去掉默认查询参数。
`start` 和 `resume` 各请求均关闭 SDK 重试和自动跳转。遇到 307 或 308，保留目录，核对入口与原业务，
不要改址或换键重发。从同一查询包或同一提交取用示例和读取器。
自行集成时，给读取器传入每轮原请求中的 `metadata`、`store` 和 `background`。任何一项与回包冲突时，先核对原任务，暂停执行工具或采纳回答。
rev794 的服务端支持创建回执，主备包内的旧读取器不适用于本示例。
示例在创建操作及认领工具前检查读取器。自动查询和手工 `answer_request` 都要求回包带有匹配的函数声明，保存最终凭据前再核对。
发生冲突时保留整个目录和原响应，不要按回包改写本地约束。已存凭据不会自动补验，新旧任务各用签发时的源码和读取器。

若应用使用 Responses beta，在两轮查询开始和每次恢复时都传 `beta=True`。
默认值为 `False`，原有普通操作目录沿用原格式。不要在 SDK 的默认查询参数里加 `beta`，
也不要把它写进请求正文。选择器不控制多代理功能。

若应用需要[结构化发行号](evidence/serve-project-typed-20261220/README.md)，在构造时另传
`structured=True`。工具输出和回答使用同一个 JSON Schema，只允许一个整数字段
`publication_revision`。示例将回答与已固定记录逐值核对。调用者仍从 `proof` 取得发行号、引用、
原文件摘要及两轮 ID。省略此参数沿用纯数字回答。恢复时必须保持原有的 `beta` 和
`structured` 选择。回退前保留能读取结构化任务的源码和整个目录，旧版无法接续该任务。

```python
from tools.examples.response_project_receipt import ResponsesReleaseLookup
from tools.serve_responses.stream_client import ResponsePending

job = ResponsesReleaseLookup(
    operation_dir, client, tenant=tenant, model=model, beta=True, structured=True,
    record="docs/evidence/serve-combined-delivery-20261217/issued.json",
    sha256="43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83")
try:
    proof = (job.resume if recovering else job.start)(capabilities=capabilities)
except ResponsePending as pending:
    print(pending.response_id, pending.status)
```

`recovering` 由应用按操作记录确定。新操作只调用一次 `start`。接到待处理状态后保留整个目录，
按业务时间预算另行调用 `resume`，不要再次创建。切换入口时会在读取资料和发送请求前拒绝。
恢复已保存的流式前缀时，示例按原 ID 查询完整结果并核对前缀。
见[四版 SDK 查询真实发行号](evidence/serve-project-beta-20261220/README.md)。
回退时请保留原目录及可读取该目录的源码，普通入口只用于新任务或原普通目录。

**跨客户端接手 Responses 查询。** [异步 Python 和 Node](evidence/serve-project-async-20261220/README.md)
可接手上述同步任务。使用同一份查询客户端、同一绝对路径和同一操作系统用户。保持租户、静态 API Key、
组织、项目、服务地址、模型、入口、回答格式及固定资料完全一致。使用专用客户端，操作中不要更改配置。
通过 SDK 参数指定身份。不要使用动态密钥、额外 HTTP 认证或在 SDK 和 HTTP 默认请求头中另设
授权、组织、项目、Host、beta 及幂等键。即使只取本地成功凭据，示例也会先核对配置。
若[接收期间切换了身份](evidence/serve-project-scope-20261222/README.md)，先等待本地调用结束，让程序释放任务锁。
恢复原身份后用原目录和能力信息调用 `resume` 或 `resume_async`。首轮尚未认领时按原键查回，
已保存工具结果时复用结果，回答已有 ID 时按 ID 查询。
检测到变化不能撤销已发请求或已开始的本地步骤。不要在多个租户间共用可变客户端。

传入 `AsyncOpenAI` 时，改用 `await job.start_async(capabilities=capabilities)` 和
`await job.resume_async(capabilities=capabilities)`。捕获 `ResponsePending` 的方式相同。

Node 使用 OpenAI SDK 发送请求。以下代码从查询包或原检出根目录的 ES 模块恢复上例。
运行时需有可执行的 `python3`。示例通过匿名管道将绑定信息（含密钥）和响应字节交给
同版 Python 子进程，供其核验并访问本地资料。使用可信源码和执行路径。目录中只保存身份摘要。

```js
import { ResponsesReleaseLookup } from './tools/examples/js/response_project_receipt.mjs';
const job = new ResponsesReleaseLookup(operationDir, client, {
  tenant, model, beta: true, structured: true,
  record: 'docs/evidence/serve-combined-delivery-20261217/issued.json',
  sha256: '43ffb1a8d8b2a676c0b748c66f5c32d1151c69648b2698624019afe80527ba83',
});
const proof = await job.resume({ capabilities, signal });
```

新任务用 `job.start({ capabilities, signal })`。可省略 `signal`。遇到 `ResponsePending`，保留
`response_id` 和 `status`。若在保存轮询 ID 后检测到身份变化，通知会停止交付。用原身份重开即可按已保存的 ID 查询。
取消本地等待不会取消远端后台任务。等原调用退出、释放目录锁再接手。
若认领已写入而资料结果缺失，或查不到原创建回执，先对账。不要重复读取或自动重发。
Node 示例对每次响应限制 1 MiB，超限保留已确认进度。回退时保留目录与配套读取器，用同步 Python 接手。

### 使用 Node SDK 的多轮项目查询

应用端可按[独立客户端手册](SDK_METHOD_COMPATIBILITY.md#用-node-sdk-查询项目资料)读取核准资料。
先核对能力响应的原始字节，收到完整工具计划后才读取资料。若提交工具结果后断线，
请从原目录核对每个工具的尝试和完成记录。续答状态未知时禁止自动重发或再次执行。

### 只核对项目查询凭据

Chat 和 Responses 各在自己的原目录调用。用同版查询客户端和原身份，省略 `capabilities` 或传入
Python 的 `None`、Node 的 `null`。在当前版本上，两者都只查本地。示例仍需原客户端和可信执行环境。

| 入口 | 只核对本地 | 正常接续，可能访问服务或补写进度 |
|---|---|---|
| Python 同步 | `job.resume()` | `job.resume(capabilities=capabilities)` |
| Python 异步 | `await job.resume_async()` | `await job.resume_async(capabilities=capabilities)` |
| Node | `await job.resume({})` | `await job.resume({ capabilities })` |

仅核对时不发请求、不重新读取项目资料、不补写进度。缺少最终凭据时保留目录。
有待提交的历史记录时先核对原件，再决定是否允许正常接续。传空对象作为 `capabilities` 并不表示离线。
新建任务仍须传有效的服务能力信息。回退旧版后，空值调用仍可能有副作用。

| 复核对象 | 无最终凭据或历史未完成时 | 旧版风险 |
|---|---|---|
| [Chat](evidence/serve-chat-offline-20261223/README.md) | 无凭据时保留旧目录。有凭据但历史待提交时要求对账 | 可能补写历史文件或提交待确认的历史 |
| [Responses](evidence/serve-project-offline-20261222/README.md) | 无凭据时保留事件和 ID。有凭据但历史待提交时要求对账 | 可能按 ID 查询、补写 ID 或提交待确认的历史 |

### Responses 首轮查询和轮询记录

[Responses 首轮查询](evidence/serve-project-first-turn-results-20261221/README.md)只允许主助手调一次 `read_release_record`，可以有普通引导消息和推理。
若回包夹带其他工具的结果或代理消息，即使唯一的待办看起来正确，也会返回 `lookup_invalid`。
手工认领、首次响应、按键查回和按 ID 查询都会检查。先核实服务身份、原始请求和每条输出，再决定是否重开同一目录。
不要重新创建首轮或手工补写工具结果。旧版已交付的本地证明没有新增这一项检查。

**手动接管 Responses 查询**时保留 `prepare` 创建的整个私有目录和原 `scope`。
`original` 取回首轮请求，供查回使用。`answer_request` 接收原响应，返回第二轮请求、来源和本次是否执行读取。
只有第三项为真时才允许发起第二轮创建。取回已有结果时只按原键查询。
[同版源码](evidence/serve-project-followup-20261222/README.md)会核对认领、来源、引用和第二轮正文及请求键。
`lookup_invalid` 表示存在冲突或输入无效，保留原件核对。已认领但尚未写任一结果文件时仍可取首轮信息对账，禁止再次读取资料。
手动路径新写的 `result` 与 `result-proof` 一起保管。旧单文件任务无法识别发行号与工具值被一起替换，需按原始回执对账。

首轮曾排队时，保存整个操作目录，包括 `call-id`。同步、异步 Python 和 Node 恢复已认领的任务时，
会把[首轮响应 ID 和原操作摘要](evidence/serve-project-call-pin-20261222/README.md)与工具认领和原请求核对。
若记录彼此冲突，返回 `lookup_unresolved`，此时即使已存在 `final` 也不要交出答案。
保留全部原件并按原租户对账，不要删除轮询文件来继续。首次直接完成的旧操作可没有该文件，整份缺失时无法仅靠目录区分两者。

第二轮中断后，已有的 [`answer-id`](evidence/serve-project-answer-pin-20261222/README.md) 必须指向原操作且包含有效响应 ID。
即使文件自身校验通过，`id: null` 仍会返回 `lookup_invalid`，不会发 GET 或写入答案凭据。
若 ID 与流前缀或已存回答历史冲突，保留整个目录，包括尚未提交的 `answer-tip.next`，核对原请求和事件。
若进程在写入创建事件后、保存 ID 前退出，客户端可凭已验证的流前缀恢复 ID 并查回一次。
不要人为删除文件来触发此路径。

首轮查询若同时收到主助手的拒答或 `final_answer`，保留操作目录，停止认领和读取资料。
第二轮遇到拒答，即使另有正确的发行号，也不会保存 `final`。
回答可以先有主助手的 `commentary` 更新。只有随后唯一的主助手最终消息按所选格式给出固定发行号，
或直接给出该最终消息，才保存 `final`。最终消息允许省略阶段或给出 `null`。
过程消息中的发行号即使正确也不能单独结案。发生阶段冲突时保留目录，核对原响应。
旧版已保存的 `final` 只能证明原有字段。如需复核阶段与拒答，请查原响应。升级不会重写旧凭据或再次读取资料。

### 发行记录查询的错误处理

Python 从 `tools.examples.response_project_receipt` 导入 `release_lookup_error_code`，
在捕获查询异常后调用 `release_lookup_error_code(error)`。返回 `None` 时继续按原异常处理。
`ReleaseLookupError` 继承 `ValueError`。锁竞争和未决记录沿用 `BlockingIOError` 和 `UnresolvedRead`。
Node 从 `tools/examples/js/response_project_receipt.mjs` 导入 `ReleaseLookupError`。
先检查 `error instanceof ReleaseLookupError`，只对这类异常读取下表中的 `error.code`。
不要用消息文本或任意远端错误的同名字段作决定。

| 分类 | 调用方如何处理 |
|---|---|
| `lookup_busy` | 确认原调用已退出并释放锁，再从原目录接手 |
| `lookup_no_proof` | Chat 或 Responses 仅查本地时没有最终凭据。远端结果仍未知。需要继续时核实原任务并传原能力信息 |
| `lookup_unresolved` | 读取已认领但结果缺失，或历史无法核实。保留目录和原始回执，人工对账 |
| `lookup_refused` | 首轮已确认拒答，或回答中出现拒答。保留原结论，即使随后出现调用或正确数字也不能交付 |
| `lookup_no_call` | Chat 首轮因长度或过滤结束，或 Responses 首轮结束且没有可执行调用。核对原终止原因，禁止重发、轮询或回填 |
| `lookup_mismatch` | 回答与固定记录不符。核对原回答、资料摘要和发行号，不用后来的正确回答覆盖首份历史 |
| `lookup_invalid` | 回包或本地凭据无效，包括空正文、格式不符或凭据摘要错误。先核实身份、格式、流和原始记录 |
| `lookup_remote` | HTTP 成功后在响应体中收到服务错误。保留原始错误并核对服务端结果 |
| `lookup_failed` | 本地辅助进程报告其他失败或无法识别的分类。检查配套源码及本地存储 |

上述分类均不授权重发创建或再次读取资料。SDK 自身的 HTTP 错误、连接中断、取消、
`ResponsePending` 和配置异常保留原处理方式。辅助进程仅传递固定错误提示和分类，
直接收到的 SDK 错误仍可能含敏感内容。请勿把原响应或私有目录写入公开日志。
[六版 SDK 核对](evidence/serve-project-error-codes-20261220/README.md)列出适用入口和回退条件。

**Chat 首轮没有可执行调用时**，用[同版完整示例](evidence/serve-chat-first-decision-20261222/README.md)核对首轮终态。
`stop` 带拒答字段（包括空字符串）返回 `lookup_refused`。`length` 或 `content_filter` 返回 `lookup_no_call`，
不要执行截断的调用。无拒答的普通 `stop` 仍违反必选工具要求。只有客户端核对完整回包后才会留下决定。
请保留整个目录，特别是 `received`、`result` 和 `call-end`。各入口可离线重开。两份决定记录缺一时保留现场并对账。
旧目录只有流记录时仍需按原键核对。退回 `86ecd1fab` 时已确认的决定会显示为未决，改用新版读取原件。

**Chat 首轮已认领时**，接手前保留 `received`、`claim`、`result` 和完整回答历史。
[查询客户端](evidence/serve-chat-claim-20261222/README.md)会在按键查回答案和交出本地凭据前核对
工具流、调用 ID、消息和回填。不同分片或相符的已收前缀可以接手。内容冲突时返回 `lookup_invalid`，
v4 缺少所需流记录时返回 `lookup_unresolved`。此时请核对原件和服务记录，勿重读资料或另开任务。
新认领增加已知用量、创建时间、服务等级和审核字段的核对。旧认领没有的字段无法追溯。

**Chat 首轮工具流报错时**，保留原私有目录和首次 `lookup_remote`，确认需要接手后再调用
`resume` 或 `resume_async`。[示例按原键只查](evidence/serve-chat-lookup-errors-20261221/README.md)，
即使只有一条服务诊断也可以核对。已经收到的调用 ID、参数、结束原因和用量仍须一致。
接手遇到混合事件、无效诊断或结束后的额外数据时，请保留现场。只有核对通过并完成认领才能读取资料。

**第二轮回答流中断时**，先保留原目录、身份和选项，再调用同一查询的 `resume` 或 `resume_async`。
普通和 beta Responses 均把通过校验的旧式嵌套错误和带类型的错误归为 `lookup_remote`。
诊断损坏、两种格式混用或结束标记之后还有事件，归为 `lookup_invalid`。
即使已经看到终态，只要正文没有正常结束，就不能交付回答。
[终态后断流](evidence/serve-project-terminal-loss-20261221/README.md)时，已校验的回答状态、阶段和有序输出会约束接手查询。
若同一 ID 在查回时与历史不一致，保留原目录并核对服务记录。请勿把失败或未完成改记为成功。
终态本身无效时先返回 `lookup_invalid`，无效内容不会写入历史。旧版缺少的历史需人工核对。
失败或未完成的回答须有对应诊断和完整的输出数组。空数组可以有效，缺失输出、空值或无效条目不能代替空数组。
示例从原目录读取已确认的 ID，有 ID 时单次查询，无 ID 时用原键只查。
不要采用错误正文自带的 ID。见[双轮重开对照](evidence/serve-project-stream-lookup-20261221/README.md)。

### Responses 任务记录与手动接续

首轮已核验的[拒答和无调用终态](evidence/serve-project-call-decision-20261220/README.md)
会在操作目录保留 `result` 和 `call-end`，不产生读取凭据 `claim` 或成功凭据 `final`。
只有 `result` 不能证明已读资料。重开会在本地返回原分类。请保留两个文件和原服务记录，
缺件或冲突时人工对账。普通和 beta 的 SDK 入口以及手工传入已完成资源的入口沿用相同判定。
排队或进行中仍按原 ID 轮询。断线或无效回包无法确认终态，核实原请求后按既有规则查回。
终态需要完整的 `output` 数组与有效条目。失败需有 `error`，未完成需有 `incomplete_details`。
空数组和合法的未完成工具调用都不能授权读取。
旧程序没保存的拒答无法自动补证，升级前先对照在途任务的首次响应。

自动查询新建 `responses-release-v7` 目录。Python 同步、异步和 Node 的 `ResponsesReleaseLookup`
会在返回 `ResponsePending` 前保存该轮已核实的身份和进度。重开时只调用原操作的 `resume`。
普通和 beta 选择、租户、服务、目录、原始凭据和答案格式必须相同。只有 ID 时无法推断曾经看到的值。

* 首轮核对完成才读取项目资料。答案轮将已保存的流事件与后续查询合并核对。
  已经执行的请求退回排队、创建时间变化，或终态缺少已确认的信息时，停止交付。没有自动重试。
* 保护完整私有目录，按操作保存独立的 `poll-key`。它用于两轮断点校验，不能单独复制或公开。
  保留 `call-poll-history`、`answer-poll-history` 及相应 `-tip` 和 `-tip.next` 文件。
  重复进度不追加记录。应用信任目录所有者保留最新状态，无法检测整个目录被替换为旧快照。
* 显式恢复可以完成一项已准备好的进度写入。完整记录已落盘而 ID 文件尚未写入时，可从已核验记录找回 ID。
  发布前须逐项核对前一条已确认记录。回答轮还要核对本地事件与回答历史，存在冲突时不改写记录或发送查询。
  无能力参数的本地核对不补写文件。记录损坏、缺少必要文件或写入撕裂时保留现场，先对账。
  Node 入口抛出的通知只传递 ID 和状态，恢复记录由同一私有目录中的 Python 端管理。

[`responses-release-v6` 的回答设置](evidence/serve-project-structured-20261222/README.md)在新目录中继续核对。
收到通过校验的终态后，应用先同步私有的 `answer-history`。历史摘要保留回答 ID、状态、有序输出和
[v5 的时间、用量、审核与诊断](evidence/serve-project-restore-ledger-20261222/README.md)，另核对归属标识、
工具声明、回答格式、采样、服务档位和缓存设置。即使发行号和总用量一致，只要原记录与查回的设置冲突，
就返回 `lookup_invalid`，不写 `final`。核实原服务记录后以原身份调用 `resume`，只查原回答 ID。
既有记录相符时，过程消息之后仍可追加独立的最终消息。

保留 `answer-tip` 和可能出现的 `answer-tip.next`。同步已完成时重开可以接续提交。
出现冲突、缺件或不完整写入错误时，保留整个操作目录，核实原服务记录，不删除文件重试。
旧目录按原版本接续。v5 尚未绑定上述额外设置，v4 及更早也没有保存账目摘要。升级不能补证。
v6 及更早的目录不含轮询历史，不能追溯先前的 JSON 观察。旧任务保留签发版本和全部原始记录。
回退前为 v7 任务保留新版客户端、SDK 和完整目录。v6 读端遇到 v7 目录会在发送请求前停止。

手动管理两轮请求时按以下步骤操作。

1. 每项业务只调用一次 `prepare`，在发送前落盘。首发携带返回的 `body` 和 `Idempotency-Key`，两轮都关闭自动重试与自动跳转。
2. 如未收到回答 ID，以相同 `scope` 从 `original` 读取首轮，交给 `recover_stored_response`。未完成时按[轮询断点](SDK_METHOD_COMPATIBILITY.md#从后台轮询恢复同一条响应)保存已验证的通知，后续按原 ID 与 `pending` 读取。确认已完成后把原资源的 JSON 对象交给 `answer_request`。它核对本次工具调用，记录认领并读取一次资料。
3. 仅当返回的 `executed_now` 为真时首次发送回填。再进入时复用已保存的第二轮正文和键，只查询原结果。遇到 `UnresolvedRead`、缺失回执、身份冲突或目录损坏，保留现场核对。不得换新键重发。[实机记录与边界](evidence/serve-project-receipt-recovery-20261217/README.md)。

独立包 `dfef7aca686c` 的 Python 和 Node 客户端在[只查询原回答](evidence/serve-recovery-request-binding-20261217/README.md)时核对后台模式、业务元数据和显式设置。缺少可信 ID 时，建议在首发前写入非敏感的唯一任务标识。错配后停止接续和工具派发。

Python 同步、异步和 Node 可以按原键[只查询已存回答](evidence/serve-responses-receipt-client-20261217/README.md)。公开声明覆盖普通与多代理请求。六版 SDK 离线回放 140 次，各发送一次。传入实际服务的能力对象、原键及原始 JSON 正文。`ResponsePending` 携带原回答 ID 和状态，后续按 ID 查询，避免重复派发工具。

先核对 `GET /v1/capabilities` 的 `responses.creation_receipt` 和代理透传。在首次 `POST /v1/responses` 前保存唯一的 `Idempotency-Key` 与原请求，使用默认存储。如未收到 ID，仅在相同请求体加 `"q4t_replay_only":true`，携带原键从同一租户读取[创建回执](evidence/serve-responses-creation-receipt-20261217/README.md)。返回原资源的当前状态或从开头重放事件。回执保留 24 小时，额外占一个对象，不延长回答寿命。缺失或过期返回 409，删除后可能返回 404。两者均不应再次创建。旧版 rev792 尚无此能力。

查询 `GET /v1/capabilities` 的 `responses.creation_retry`。未携带 `Idempotency-Key` 时，对 [Responses 创建](evidence/serve-response-creation-replay-20261217/README.md)，正数 `X-Stainless-Retry-Count` 在默认存储、后台、会话、上个回答、提示模板、非空工具、多代理配置或语音输出时会收到 `409 response_creation_outcome_unknown`。如已知原 `resp_…`，在同一租户查询。首发的 `request_id` 不能当作回答 ID。

[Chat 创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)已通过 Thor L2。首发开启 `store=true` 并携带独立键，未收到 ID 也可用原键和原请求找回已保存的完整回答。只查询时加 `q4t_replay_only=true`。JSON 和重建的 SSE 都未重复生成，项目工具只读一次，找回的回答为 792。旧版 rev792 尚无此能力。先确认 `application_state.stored_chat_creation_receipt` 和代理转交 `Idempotency-Key`。每次创建多占一个私有对象，最多保留 24 小时。回执缺失、未完成或答案已删除时，显式只查询返回 409。工具按调用 ID 核对执行记录。

如果在断线前已收到完整的 Chat SSE 事件，用[新客户端](evidence/serve-chat-prefix-recovery-20261217/README.md)查询时传入原始正文前缀 `received_sse` 或 `receivedSse`。客户端在返回完整回答前核对已收事件，末尾未分发的半个事件不计。省略参数时无法核对旧片段。校验失败时不要执行工具。已知 ID 可用原有 GET，按键查询需创建回执，旧版 rev792 尚无此服务端能力。

[完整源码和独立包 `49b10851fe16`](evidence/serve-chat-diagnostic-prefix-20261221/README.md)支持核对带原生服务错误的已收前缀。首次错误仍会抛出。已收到完整选择时，按原键或已知 ID 显式查询，保留从开头起的连续原文，含错误及其可选结束标记。无完整选择时保留原文，省略前缀参数。再次报错、查回冲突或诊断后有额外生成时停止并对账。

使用[独立包](evidence/serve-chat-receipt-client-20261217/README.md)时，首次发送调用 `create_stored_completion` 或 `createStoredCompletion`。未收到完成 ID 时，使用 `recover_stored_completion` 或 `recoverStoredCompletion`，传入同一租户的能力声明、原键和原请求。遇到 409 时保留未知，禁止自动创建。依赖支持创建回执的服务。旧版 rev792 尚无此能力。

在 `GET /v1/capabilities` 中查看 `application_state.stored_chat_creation_retry`。对 `store=true` 且未带键的 Chat 创建请求，正数 `X-Stainless-Retry-Count` 触发[生成前拒绝](evidence/serve-chat-creation-replay-20261217/README.md)。客户端收到 `409 stored_chat_outcome_unknown` 时仅凭原已知 ID 查询。404 或缺少 ID 时保留未知，不自动再次生成。标记仅用于保守拒绝，不能佐证首发已经执行。

Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。调用 `stored_completion` 或 `storedCompletion`，提供原完成 ID 和请求约束。结果未知时不要再次创建。

初次创建时遇到[Chat 存储错误](evidence/serve-chat-save-retry-20261216/README.md)，新版引擎对 408、409、429 和 5xx 发送 `X-Should-Retry: false`。已开始的流只能读取流内错误。504 默认业务码为 `gateway_timeout`，已有业务错误码优先。响应头前断线仍要关闭创建的自动重试，并按原 ID 查询。404 保留结果未知。Thor 主机验证通过，该项核验时设备登记为 rev792。

源码候选在[初次保存 Chat](evidence/serve-chat-save-memory-20261216/README.md)时可能返回 `503 chat_save_memory_exhausted`。可在生成前拒绝，也可能在生成后核对答案和快照时失败。客户端要保留完成 ID 并先核对历史，避免自动重发。

需要在客户端重启后[只查询已提交结果](evidence/serve-stored-receipt-recovery-20261216/README.md)时，先核对 `GET /v1/capabilities` 的 `application_state.stored_write_receipts`。原请求须带持久化的 `Idempotency-Key`。在原请求中仅增加 `"q4t_replay_only":true`。回执有 24 小时有效期，按租户计入对象配额，不延长资源有效期。缺失或过期返回 `409 stored_write_outcome_unknown`，不得去掉标志重新写入。只读查询不触发新压缩任务。旧版设备继续按下文关闭重试并核实实际状态。

新版引擎写入[会话条目或压缩历史](evidence/serve-conversation-write-memory-20261216/README.md)时，`503 conversation_write_memory_exhausted` 表示本次尚未发布会话变更。短追加和移除成员也可能重写整段历史。余量恢复后先核对并发改动，再以原键和相同请求重试。压缩可能已执行过模型计算。提交状态未知时仍须单独核实。

新版源码支持[已存写入回执](evidence/serve-stored-write-keys-20261216/README.md)。创建会话、追加条目、更新会话或已存 Chat 元数据时，可在首次发送前持久保存一个操作键。重试用同一租户、同一键、同一路径和查询串以及相同 JSON 值。24 小时内且原对象仍可见时可取回首次结果。元数据回包代表当时的值，后续状态另用 GET 读取。同键不同请求返回 `409 idempotency_key_conflict`。原创建结果或追加条目已删除时可能返回 `409 stored_result_unavailable`。外部代理须保留 `Idempotency-Key`。普通 Chat 生成不在范围内。rev792 尚无此能力。

更新已存 Chat 或会话元数据、创建会话、追加条目时，[带正重试计数的请求](evidence/serve-stored-write-replay-20261216/README.md)可能收到 `409 stored_write_outcome_unknown` 和 `X-Should-Retry: false`。不能据此断定首次操作是否提交。先按原租户和已知 ID 核对内容及并发改动。若创建 ID 也丢失，不能只凭计数找回它。此保护依赖新版入口和引擎。外部代理需转发 `X-Stainless-Retry-Count`、保留下行重试指示并关闭写入重发。使用可选 nginx 时重新生成配置，Agent 事件和环境创建还需保留 `Idempotency-Key`。

对[已存 Chat 或会话更新元数据](evidence/serve-stored-metadata-memory-20261216/README.md)时，收到 `503 stored_metadata_memory_exhausted` 表示本次更新在提交前被拒。余量恢复后按原租户和原 ID 读取状态，确认并发改动后再更新。写入结果未知或连接中断时须先核对现状，避免自动重发 POST。此保护已在源码通过短验。

[会话单项和分页查询](evidence/serve-conversation-read-memory-20261216/README.md)的公开内容在内存紧张时可单独返回 503。恢复后按原 ID 或查询条件读取，避免重发写入、工具回填或生成。该保护已在源码通过短验。

| 入口 | 可用合同 | 不能外推的部分 |
|---|---|---|
| 标准库`ChatClient`与项目示例 | JSON/SSE完整终态、工具整批验证、显式取消、Key/CA/IP配置、全程网络截止与截断拒绝 | [08b短验](SERVE_CLIENT_TRANSPORT_RESULT_2026-11-05.md)；用户回调/CPU工作不可抢占，不声称硬实时 |
| 项目JS SDK适配器 | 固定Node24.18.0/openai7.47.0、总截止、原wire/SDK交叉核对、独立Key/CA/IP、零重试 | [08b真实TLS/工具短验](SERVE_CLIENT_TRANSPORT_RESULT_2026-11-05.md)；内部消费流后返回完整事务，无UI delta回调；不外推其他SDK版本 |
| 持久任务客户端 | [11j全程TCP/TLS/写/读截止](SERVE_TASK_DEADLINE_RESULT_2026-11-04.md)、client绑定、预算/预检、显式恢复与迁移 | [rev788 与 rev790 的六个方向](evidence/serve-responses-task-continuity-20261216/README.md)已验证只读任务的中断续答。按已登记方向显式迁移，核对模型、协议与任务记录 |
| 官方OpenAI SDK或其他应用 | 走已支持的Chat/API子集及扩展参数；调用方管理连接、重试和工具 | [SDK 矩阵](SDK_METHOD_COMPATIBILITY.md)列出受测的四版 Python 和两版 Node。其他版本和框架需分别验证 |

持久任务的幂等键、事件日志、工具结果和永久保键属于应用层；
`request_id`只去重活跃请求，`session_id`选择同进程会话状态，均不能替代
任务库。备份目前为源可核对的同机单活交接，不支持源盘丢失后强制
启用旧副本，也不宣称通用exactly-once。

## 当前剩余项与顺序

仍需交付的工作包括 Responses 内置工具与媒体历史的其余组合、客户端错误和流式语义、真实资源压力下的恢复，以及依赖额外资源的 12 个方法。整机 NVML 不可用冷启动等待设备维护窗口。24 小时长稳由使用者执行。各项的实现、实机证据和设备发行状态分别记录在总计划中。 [总计划](SERVE_MASTER_PLAN_2026-11-08.md) · [逐项状态](serve-master-goals-v2.json)

以下为 2026 年 11 月 8 日制定的实施顺序。N01 至 N07 的原生接入与可选外部集成均已有交付记录。

1. R01/R02先完成日志观察阻塞隔离、grammar有界回收。
2. N01—N03与A01/A02补原生TLS/LAN/证书/CORS及标准输入/模板合同。
3. A03—A07补真实采样/多choice/logprobs、工具增量流、官方schema
   支持范围、Completions与Responses；声明拒绝只是当前状态。
4. A08/A09及N04—N07补标准持久对象/Files/Batch、客户端治理、
   HTTP与原生运维；R03/R04补真实进度与观察留存。
5. R05—R10补自动profile/版本回退、冷启动和资源保护/视觉恢复；
   A10—A12补模型能力接入、工具适配及标准SDK，解除旧包固定限制。
6. Q01—Q03完成真实资料查询、可回退发行和全部任务核对；长期
   稳定性驱动交用户实跑。没有现场域名不妨碍原生能力的开发/本机验证。

上表继续只反映实际已支持能力，不提前改为“已实现”。既有SDK、
配额、工具和恢复证据按身份复用；新组合需对应证据。不能以功能表
覆盖率给出工业化成熟度百分比，也不能仅列限制就认定解决了缺口。

## 冻结阶段

旧P0至P3计划与预算见[历史快照](APPLICATION_SERVICE_HISTORY_2026-11-04.md#冻结阶段)。
后续每批重新冻结受影响合同、有限预算和退出条件；已通过且身份未变
的证据直接复用，不以整理文档为由再跑模型。

## 本轮验证与交付合同

2026-11-04静态复核见[原记录](SERVE_CONTRACT_REAUDIT_2026-11-04.md)。
2026-11-05客户端、托管与任务交接分别完成有限CPU/HTTP/模型验收，
完整边界和剩余事项见[最新交接](SERVE_CLOSEOUT_HANDOFF_2026-11-05.md)。
本页更新不追加推理，仍未开展当前发布长稳或正式LAN验收。

## 官方协议依据

最初官方协议核对日期为2026-11-02，来源与当时结论保留在
[历史依据](APPLICATION_SERVICE_HISTORY_2026-11-04.md#官方协议依据)。2026-11-08已重新
核对官方Chat、Responses迁移、工具/结构化/Batch与vLLM接入文档，
来源和获取局限见[重审证据](evidence/serve-goal-reaudit-20261108/README.md)。
重新审计不表示新兼容能力已经验收。

## 首批交付历史

[原始逐阶段快照](APPLICATION_SERVICE_HISTORY_2026-11-04.md)保留曾经的待办、
默认身份、预算及失败。当前能力以本页和源码为准，各阶段实际接受
范围仍以对应结果文档及原件为准；历史中的“未验”不自动表示当前缺失。
