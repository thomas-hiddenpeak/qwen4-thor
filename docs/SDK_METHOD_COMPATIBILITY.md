# 官方 Python 与 Node SDK 的方法兼容性

> 本页研发与验收脚本从[配套工作区](DEVELOPMENT_WORKSPACE.md)按原路径运行。
> 独立客户端使用所注明的工具仓版本，设备操作沿用原登记目录。

## 从后台轮询恢复同一条响应

[六版 SDK 对照](evidence/serve-poll-recovery-20261228/README.md)覆盖普通和 beta Responses 的查询、取消回包和流式接续。
如果先查到 `queued` 或 `in_progress`，之后准备交付工具或取消任务，请保存本次 SDK 助手抛出的 `ResponsePending`。
Python 同步、异步和 Node 入口都可把它作为 `pending` 交给下一次操作。请求体、客户、原始创建键、
响应 ID、普通或 beta 选择器、具名多智能体选择器、工具历史和审批记录仍由调用方保留。
只有 ID 时可沿用原调用方式，无法由此还原先前看到的模型、创建时间和实际输出上限。

下面的每次调用只读一次。`body`、`rid`、`options` 取自原任务。`options` 包含原选择器和本地历史。
`scope` 唯一标识客户、服务实例和操作，`key` 是独立的本地断点密钥，至少 32 字节。密钥不写入断点。
`save_pending` 和 `savePending` 由应用实现，连同原任务和工具执行记录一起在私有存储中原子更新。

```python
from tools.serve_responses.stream_client import ResponsePending, retrieve_stored_response

def poll_once(client, body, rid, options, token, key, scope, save_pending):
    prior = None if token is None else ResponsePending.from_checkpoint(
        token, response_id=rid, key=key, scope=scope)
    try:
        return retrieve_stored_response(
            client, body, response_id=rid, pending=prior, **options)
    except ResponsePending as notice:
        save_pending(rid, notice.checkpoint(key=key, scope=scope))
        return None
```

```js
import { ResponsePending, retrieveStoredResponse } from './tools/serve_responses/stream_client.mjs';

async function pollOnce(client, body, responseId, options, token, key, scope, savePending) {
  const pending = token == null ? undefined :
    ResponsePending.fromCheckpoint(token, {responseId, key, scope});
  try {
    return await retrieveStoredResponse(client, body, {...options, responseId, pending});
  } catch (notice) {
    if (!(notice instanceof ResponsePending)) throw notice;
    await savePending(responseId, notice.checkpoint({key, scope}));
    return null;
  }
}
```

* 按创建键首次查回 JSON 时也可得到同样的记录。后续按键查回、按 ID 读取或显式取消时，
  同时传 `pending` 和 `response_id` 或 `responseId`。本地记录与原请求、ID 或选择器冲突时在发送前停止。
  若是收到取消回包后才发现身份冲突，取消可能已经发生。保留操作记录并按 ID 核实，不再发送取消或创建。
* 查询返回的模型、创建时间、先前响应、会话、图像策略、跨轮回执和输出上限应与已观察的值相符。
  稀疏进度可省略字段，完整终态不能丢失已确认的上限。执行中回到排队会被拒绝。冲突时保留最近可信记录，不执行工具。
* `q4t_rp1` 记录 JSON 观察结果，最长 512 字符。保存时使用应用自己的递增版本防止旧记录覆盖新记录。
  Python 与 Node 使用相同的对象键序和数字表示。跨语言传递时保留原始 JSON，避免自行取整或改写字段。
  它不证明发送次数，也不包含 SSE 位置。只有允许流式查回的任务才使用续流或完整重放，传入原 `cursor` 和 `pending`。
  二者有冲突时不会发出 GET。回放从最早事件开始，允许看到早期的排队帧。
* 只有通过助手校验的 JSON 挂起回包才提供可保存的记录。手工构造的异常和只传递 ID 的上层通知无法生成此断点。
  旧客户端不认识 `q4t_rp1`。在途操作使用签发版本，保留旧版包和 SSE 断点。恢复失败时不要丢掉断点退回只查 ID。

## 恢复时核对实际输出上限

普通和 beta Responses 都适用。创建时省略 `max_output_tokens` 或传入 `null`，
服务按部署配置和客户端配额确定有效上限。保留原始请求。不要把服务选定的数字回填到用来按键查回的请求。
例如进度中已确认 48，续答却返回 1024，即使二者都在允许范围内，读取器也会停止交付。
显式指定的值还须与原件一致。用量另行核算，预处理可能产生额外开销。

* 同一次读取、断点续读、断流后的同 ID 回查和完整重放都检查已经观察到的上限。
  部分进度通知可以省略它。上限必须为 1 到 2147483647 的整数。完整终态不能丢掉已经确认的值。
  针对原流同一 ID 的补查首次报告上限时，只有结果通过校验才在原断点上记录该值。补查不提供流序号，断点保持原位置和阶段。
  完整终态也不能丢掉原请求明确指定的上限。Python 留存终态中的 `Decimal('48.0')` 与 48 等值，非整数不能取整。
* 读取器观察到上限后写出 `q4t_rc6`。它在原有 512 字符内保留工具次数、提示、图像、身份和跨轮省略约束。
  按原请求、客户、操作范围和密钥存取断点。若校验失败，保留最后可信断点及已执行工具的记录，暂停交付。
* 旧格式仍可读取。只有数字位置或旧断点时，无法还原历史上限。新读取器从首次有效观察开始核对。
  只有新的独立 GET 且无先前记录时，也无法单靠 GET 判断预算是否变化。必要时用原日志或从首帧完整重放核对。
  [六版 SDK 和旧包回退](evidence/serve-output-limit-20261228/README.md)列出签发版本和验证范围。

## 核对跨轮省略的推理条目

普通及 beta Responses 使用 `reasoning.context="current_turn"` 时，服务会省略
模型输入中最后一个用户轮次之前的推理内容。支持此回执的版本按输入顺序列出实际省略的可见推理 ID。

```json
{
  "input_transformations": [
    {"id": "rs_old", "type": "reasoning", "action": "removed", "reason": "turn_boundary"}
  ]
}
```

该字段只出现在输出中，不能随原请求重发。它不含正文，不表示历史已删除。
有权限的客户仍可从 `input_items` 读取原输入。全轮保留、空条目和当前轮不会产生省略记录。
已签发的旧队列和 rev798 都可能没有该字段，不能据此推断模型已看过全部历史。rev800 尚未完成两包续流与恢复组合验收。

Python 3.55.1 可用 `getattr(response, "input_transformations", None)` 读取类型化条目。
本次核对的较早 Python 版本以字典读取，Node 可用 `response.input_transformations?.map(item => item.id)`。
普通和多代理响应均核对了 JSON、SSE 和原键恢复，具体组合见[四条实测](evidence/serve-input-transformations-20261228/README.md)。
使用回执前请确认服务已升级。旧版处理中的请求保留签发版本、原键、参数和游标。

[本版读取器](evidence/serve-poll-recovery-20261228/README.md)在交付工具或推进游标前核对条目、顺序和前后快照。
MCP 审批决定会开启用户轮次，审批提案和活跃 `wait_agent` 接收的子回复都不会。
排队和执行中的 JSON 查回会在交出轮询 ID 之前核对原历史。保留完整模板、已知历史和引用原件，以核对本地可见的来源。
历史快照明确为空时不会接受凭空出现的历史 ID。只有前序 ID 时，应用无法独立还原未知前缀。
收到回执或完整的 `current_turn` 快照后，`q4t_rc5` 和 `q4t_rc6` 断点保留有序摘要，能区分已观察到的字段缺失。
恢复沿用原始请求、键、签发环境和最后可信游标。新读取器可读旧断点，但旧断点没有此摘要。
旧读取器无法打开 `q4t_rc5`。回退时保留原签发包，不把断点降为单一序号。

## Responses 后台窗口与原键查回

**仅已通过源码短验。旧 rev798 不接受 `background_options`。rev800 尚未完成两包的队列恢复和回退组合验收。**
在支持这一字段的候选服务上，普通和 `?beta=true` 的 `POST /v1/responses` 都可以提交以下请求。

```json
{
  "model": "qwen3.8-flash-next",
  "input": "Compute 17 + 25. Reply only with the decimal number.",
  "background": true,
  "store": true,
  "background_options": {
    "completion_window": "2h",
    "continuation_id": "one-related-project"
  }
}
```

* Python 3.55.1 用 `client.responses.create(background_options=options, **other_fields)`。
  2.8.1、2.33.0、3.42.1 用 `extra_body={"background_options": options}`。
  Node 6.34.0、7.47.0 已验证 JavaScript 直接传请求体，未验证 TypeScript 具名参数。
* 窗口默认 `soonest`。`2h` 和 `8h` 要求 `background=true`、非流式和标准处理。
  服务层级省略、`null`、`auto`、`default` 都解析为标准处理。`stream` 省略或 `null` 按默认关闭处理。
  `background_options` 必须是对象，两个成员都可省略，显式 `null` 均非法。WebSocket、计数和压缩不接收该字段。
* `continuation_id` 为不透明字符串，只有队列偏好作用。需要对话历史时另传 `previous_response_id` 或 `conversation`。
  保存完整原始请求。响应不会回显选项。关联值会随私有任务存储，请勿放入凭据。
* 需要失联查回时，首次创建启用存储并指定唯一 `Idempotency-Key`。保留原键、原请求、调用客户、查询参数与多代理请求头，
  仅增加 `q4t_replay_only=true` 再 POST。查不到时保留未决状态。改动窗口或关联标识会与原键冲突。
  [原生调度和回退边界](APPLICATION_SERVICE.md#responses-后台窗口的执行边界) · [六版发包与实机记录](evidence/serve-background-options-20261228/README.md)

[这批独立读取器](evidence/serve-background-client-20261228/README.md)在交付工具、查回和更新游标前检查原请求。
窗口和关联标识按实际提交的 JSON 填写，不能只保留 SDK 的 `extra_body` 包装。
长窗口隐含后台作业。只知道部分选项时，若响应明确为前台或带有非 `default` 处理层级，仍会拒绝。
读取器无法从响应还原未保存的关联值，也无法仅靠响应判断原窗口是 `2h` 还是 `8h`。

## 核对 Responses 语音请求与中断

启用[回复朗读](../tools/serve_responses/README.md#spoken-responses)时，将完整原请求和断点交给同一版本的读取器。
Python 在 `extra_body` 内传 `q4t_audio`，Node 直接放入请求体。只需要文本时省略该字段。
显式 `null` 会被拒绝。选项仅含 `format: "pcm16"` 和 `voice`。声音为名称或仅含 `id` 的对象，
字符串限 1 到 256 个 Unicode 标量，不得含空字符。声音是否可用、调用者有无授权由服务判定。

* 恢复前核对原始 JSON。完整请求未选择朗读时，收到音频即停止。仅传部分选项时无法确定是否选过朗读，
  仍会核对已收到的音频与最终回执。
* 语音属于最终助手回答。音频事件不能另指消息、输出序号、内容或代理。结束标记不得带增量。
  PCM 数据结束后，服务用一个转录增量给出完整朗读内容。发现冲突时保留最后可信位置，不补发创建。
* 进度快照和待完成的 GET 必须省略音频回执。朗读开始后，不能再追加当前回答的正文。
  语音中断后查回同一响应时，Base64 片段须在四字符边界匹配。取消或失败时也核对已收到的转录和保留的回答。
* 取消或预算中止允许保留片段。等待 `completed` 并核对终态回执后再把录音视为完整。
  续读只能核验本次可见的片段。要复核全部内容，保留断点并另行从头读取原事件。

[六版 SDK 语音对照及前版恢复](evidence/serve-speech-contract-20261228/README.md#恢复前检查)

## 核对 Responses 原请求和续流参数

使用普通或 beta 的读取助手时，保留创建时的 JSON、签发包、键和最近可信断点。
例如，原请求为 `{"input":"Q","stream":true,"stream_options":{"include_obfuscation":false}}`，
已读到事件 1。续流时应看到 `stream=true`、`starting_after=1` 和 `include_obfuscation=false`。
完整重放保留开关，从事件 0 开始，不修改原游标。`include` 是本次读取单独选择的投影。

| 原始条件 | 客户端行为 |
|---|---|
| `stream_options` 省略或为 `null` | 不增加填充参数，服务默认给流式增量加填充 |
| `stream_options` 为对象 | 完整请求必须有 `stream: true`。空对象沿用默认值。唯一可选成员 `include_obfuscation` 必须是布尔值。不能混用 Chat 的 `include_usage` |
| 明确打开或关闭填充 | 从 ID 开始的流式 GET、带位置续流与完整重放都传递该值。JSON GET 不带这个选项。原键查回仍使用原始请求体和查回标记 |
| `seed`、`request_timeout_ms` | 可以省略或为 `null`。种子须为有符号 64 位整数，超时为 1 到 10,800,000 的整数毫秒。Node 的 Number 可能丢失大整数精度，请在安全整数范围内选择可跨语言复用的种子 |
| `request_id`、`cancel_token` | 同时省略或一起提供。ID 限 1 到 128 个 ASCII 字母、数字、连字符或下划线，不能使用 `chatcmpl-auto-`、`cmpl-auto-` 前缀。取消值为 64 位小写十六进制字符串，须妥善保管 |

这些控制字段未由响应完整回显。读端只能核对保留的原件。发现非法设置时，不发送查回请求、不推进断点、不交付工具。
直接传入已经打开的流时，HTTP 请求此前已由调用方发出。仅持有部分选项时不能推断所有省略值。
[六版 SDK 记录与回退](evidence/serve-stream-options-20261228/README.md)

## 核对 Responses 图像上下文

在普通或 beta 请求中，`image.context_compression` 控制本轮图像压缩。
恢复时保留原请求，校验的是服务实际生效的策略。可省略整个选项，不能提交 `null`。
只统计展开提示后、本轮用户消息直接携带的 `input_image`。随后按引用、前序响应或会话
加载的历史及工具结果不计入。已登记提示不能在定义里设置 `image`。

| 请求中的 `image` | 零或一张 | 至少两张 |
|---|---|---|
| 省略 | 回包省略该字段 | `enabled` |
| `{}` 或 `{"context_compression":"auto"}` | `disabled` | `enabled` |
| 显式 `enabled` 或 `disabled` | 保持指定值 | 保持指定值 |

例如，显式提交 `"image": {"context_compression": "disabled"}` 后，即便输入两张图片，
回包也应保留相同对象。返回 `auto`、空对象、空值或额外成员都会触发协议错误。
未取得完整请求、模板内容或代理与会话的展开结果时，读取器只能核对可确定的限制。
即使只保留了部分选项，只要已知本轮有两张直接图片，完成回包就必须包含具体开关。
缺少完整设置时，无法排除原请求曾明确关闭。精简进度可暂时缺字段。发现冲突时停止读取，不能以补查替换已经看到的错误。

一旦进度中确认了具体策略，签发的 `q4t_rc4`、`q4t_rc5` 或 `q4t_rc6` 断点保留该值，恢复时继续核对。
旧任务保留签发包和首个可信快照。[六版 SDK 对照与跨语言恢复](evidence/serve-image-policy-20261228/README.md#验证范围)

## 核对 Responses 工具结果中的媒体

使用[支持结果媒体检查的读取器](evidence/serve-history-contract-20261228/README.md)时，保留提交的完整请求。
`function_call_output` 与 `custom_tool_call_output` 的 `output` 可为原始字符串或部件列表。
工具文本即使恰好是 JSON 也不会被当作媒体指令。普通与 beta 请求遵守相同的原件核对。

| 输入部件 | 原件要求 |
|---|---|
| `input_image` | `image_url` 与 `file_id` 恰有一个有效值。函数结果允许省略 `detail`。显式 `detail: null` 无效。自定义工具结果须给出有效 `detail` |
| `input_file` | `file_id`、`file_url`、`file_data` 恰有一项有效。函数结果允许未选的来源和 `filename` 为 `null`，自定义工具结果按较严格的输入联合检查 |
| `input_text` | 保留原文。函数结果可显式给出 `prompt_cache_breakpoint: null`，自定义工具结果需省略或提供有效标记 |

在 `referenced_items`、`inherited.items` 及 `sealed_prefix.items` 中也要保留符合上述规则的结果。
前序响应和会话必须使用本次提交之前的快照。工具文本和原始记录留在客户端，不把本地历史附加到请求。
历史消息的公共视图可能隐藏图片 URL。函数和自定义工具的结果保留来源。
显式回填的计算机截图必须有单一来源。已经隐藏地址的历史截图可以只保留类型。
读取截图回包时按[实际选择](#客户端动作的结果)核对，文件 ID 始终保留。

返回的函数与自定义工具结果按公开输出格式取值。即使没有原调用可供比对，
结果事件和终态也会独立检查图片与文件。函数、自定义工具和计算机截图的结果事件
在 `response.output_item.done` 或标记为 `completed` 时必须带有 `output`。
已完成的结果缺少该字段或流中已出现冲突时，不再发 GET。标记为 `in_progress` 的 `added` 通知仍允许补查。
查回时仍要对照已见事件核实结果。若结果内容发生变化，客户端会拒绝交付。
只遇到断流且未发现冲突时，仍可用原 ID 查回。[新旧 SDK 观察](evidence/serve-history-contract-20261228/README.md#验证范围)
发现冲突时停止交付和派发，不用新键重试。保留原 ID、已读位置、原键和调用方，找回匹配原件再处理。
此规则不改变直接向会话追加条目的格式。来源校验不证明文件可访问或远程内容正确。

## 核对 Responses 用户标识与风格

将当时提交的完整创建体交给 Python 和 Node 读取器。对已保存的操作，同时保留原项目、选择器、
操作键和已确认的游标。仅传部分请求选项时，读取器无法核实未提供的其他选项。
带 `created_at` 的原生快照、有非空输出的资源以及按键、按 ID 恢复的资源须符合下表。精简通知可以缺字段，
出现的值必须和已知请求一致。Python SDK 自动补出的空属性不代表传输中含有该字段。

| 创建请求 | 原生资源 |
|---|---|
| 省略 `user`、`safety_identifier`，或相应值为 `null` | 省略对应字段 |
| 明示用户或安全标识 | 原文逐字一致，含空字符串。用户标识最多 4,096 个 Unicode 码点。新请求的安全标识最多 128 个码点 |
| 省略 `personality` | 不含此字段 |
| 指定 `personality` | 与请求的 `friendly` 或 `pragmatic` 相同。请求不接受 `null` |

已受理的旧任务可能保留最长 4,096 个码点的安全标识。读取原结果时使用原文，不能截短后重新创建。
遇到冲突时停止交付回答和工具，保留原请求、已确认的断点和原始记录。不要采用冲突回包提供的新 ID，
不要重新提交写入。直接读取 JSON 或事件流时，异常中的 `response_id` 可能来自尚未核实的回包，
仅供诊断。只用原键查回或从已核实的 ID 恢复。标识回显不能替代鉴权。

## 核对 Responses 缓存字段

使用完整创建体查回结果。只持有部分选项时，只能确认这些选项。引用注册提示时，
同时保留[原版本定义](#核对注册提示的缓存压缩与访问设置)，显式给出的同名选项整体替换继承值。
只有提示 ID 时，不推断模板中的省略值。

| 原请求 | 读取器核对的公开字段 |
|---|---|
| `prompt_cache_key` | 最多 512 个 Unicode 码点，逐字核对。空字符串必须保留，`null` 表示未设置键 |
| `prompt_cache_retention` | `in-memory` 与 `in_memory` 等价。省略或 `null` 使用后者。`24h` 单独核对 |
| `prompt_cache_options` | `mode` 默认 `implicit`，`ttl` 默认 `30m`，可分别指定 `explicit` 和 `12h`。非空 `comparison_response_id` 必须一致。`prewarm` 控制执行，不出现在公开选项中 |

原生资源同时提供保留策略和公开选项。两者都未显式请求时，兼容未提供这两项的早期快照。
仅含 ID 与状态的通知可省略缓存字段。若已有工具或回答，即使省略时间和用量，也要核对显式设置。
任何已知字段冲突均停止交付，保留原请求、操作键和
最后确认的断点。工具事件尚未提交时，从确认位置重放，勿重新创建任务。
这些核对不能证明缓存实际命中或保留时长。

## 选择和核验客户端

[独立工具仓 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#chat-和-responses-客户端)使用
`python3 -IB tools/client_handoff.py`。其中[两轮发行记录查询包](#两轮发行记录查询包)仅在工具仓提供，
用于新建 Chat 和普通或 beta Responses 查询。在工具仓使用 `--build`、`--check` 和 `--check-files` 核对四种包。
配套工作区 `tools/ci/client_handoff.py` 读取旧引擎登记。单轮包相同，工具续答和项目标题包为[更新前版本](evidence/serve-projection-20261228/clients-before.json)。
[完整摘要](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/clients.json)按包区分。工具续答包不含 Chat 辅助模块。
变更版本先核对原操作的完整归档摘要，不能拼装或用较旧的包恢复另一版任务。
需要 Batch 结果、Evals、缓存分组、视觉查询、通用项目查询、工具日志、Files 或旧函数转换时取[工具仓源码客户端](#工具仓源码客户端)。

[单轮包](evidence/serve-poll-recovery-20261228/README.md)、[续答包和项目标题包](evidence/serve-projection-20261228/README.md)
都包含[轮询断点](#从后台轮询恢复同一条响应)、[实际输出上限](#恢复时核对实际输出上限)、[托管工具用量](#恢复时核对工具用量)、跨轮省略回执、后台窗口和关联标识检查、语音选项和事件核对、续流参数、图像策略、工具结果媒体、缓存字段、用户标识与风格核对。请从同一交付中取得完整文件。这三套包的 Python 读取器也已包含
[国际化域名和邮箱修正](evidence/native-idna-20261224/README.md)。含 Unicode 15.1 扩展 I 汉字的合法标签，
旧 Python 读取器可能误拒。

[**本机 rev800**](evidence/nvfp4-device-20261229/README.md) 的两套原生服务包均不含 Python 或 Node 客户端。
新应用按[用途选择独立包](#核对应用目录)，先复核包和解压后的实际文件。
本次分别用 OpenAI Python 2.8.1 和 2.33.0 从服务外核对主备工具业务，
并用 Node 7.47.0 核对两包实时会话。其余历史 SDK 组合仍以各自的验收记录为准。

**保留的 rev796** 主备包各提供 18 个客户端文件，位于对应旧包的 `engine/clients` 下。应用复制时保留相对目录。
[逐文件对照](evidence/serve-tool-registration-20261224/registration/client-channels.json)确认八文件独立包 `0d81da1c825a` 的 7 份代码与类型文件全部一致。
工具续答包另需 3 个文件，项目标题包另需 5 个文件。使用这两种应用时仍应分别领取完整独立包。
[签封服务验收](evidence/serve-signed-service-20261224/README.md)包括两包的 beta 断线查回、断点续流和显式取消。
遇到写入结果未知时先核对，勿重发原操作。下文按版本保留旧约束。

[核对工具仓四包](#核对应用目录) · [复核历史引擎登记](#生成与复核独立包) · [按故障位置恢复 Responses](#responses-的-beta-恢复与断点续读)

新应用在工具仓根目录用 `tools/client_handoff.py` 核对归档和应用目录。
仅需复核旧引擎登记时，在[配套工作区](DEVELOPMENT_WORKSPACE.md)根目录运行
`python3 -IB tools/ci/serve_handoff.py --check --json`。
其中 `standalone_client.current`、`tool_followup_client` 和 `project_title_client`
记录历史三包的摘要。交接命令不读取收到的归档。新版续答和项目标题包以工具仓清单为准。

| 场景 | 操作 |
|---|---|
| 新建任务 | 从选定提交取得 Chat 和 Responses 八文件独立包。核实工具续答可单独取[工具续答包](#工具续答独立包)。核对项目标题和引用可取[十六文件包](#核对工具续答里的项目标题)。 |
| 继续原任务 | 保留签发检查点的读取器、原请求、任务目录和已确认游标。按[旧版摘要](HISTORY_CLIENT_HANDOFF_2026-12-20.md)查历史限制。 |
| 回退 | 用所选提交验包，按下表逐项补做检查。在途任务保留原签发包。 |

| 退回的独立包 | 应用需补做的检查（累加） |
|---|---|
| [续答 `7ace54658a93`、项目标题 `7c57a618775e`](evidence/serve-projection-20261228/clients-before.json) | 普通和 beta Responses 输入页需人工核对可见的调用 ID、搜索执行方和截图引用。异常时保留原游标，不交付部分页。 |
| [单轮 `4464ece8de69`](evidence/serve-output-limit-20261228/README.md)、[续答 `e012aa29bad7`](evidence/serve-output-limit-followup-20261228/README.md)、[项目标题 `8f9a97660fc9`](evidence/serve-output-limit-title-20261228/README.md) | 此版核对输出上限，可读取 `q4t_rc6`。无法读取 `q4t_rp1`，须自行保留和核对 JSON 轮询历史。 |
| [单轮 `f696a63de05b`](evidence/serve-tool-usage-20261228/README.md)、[续答 `7a3b25b91f23`](evidence/serve-tool-usage-followup-20261228/README.md)、[项目标题 `5902bd3415fe`](evidence/serve-tool-usage-title-20261228/README.md) | 此版核对工具用量，可读取 `q4t_rc5`。不能读取 `q4t_rc6`，需自行核对[服务选定的上限](#恢复时核对实际输出上限)。 |
| [单轮 `7a7a97dce2d4`](evidence/serve-turn-client-20261228/README.md)、[续答 `a70f85c7ff8a`](evidence/serve-turn-client-followup-20261228/README.md)、[项目标题 `0fe12979c29b`](evidence/serve-turn-client-title-20261228/README.md) | 此版能读取 `q4t_rc5`。自行核对[工具用量](#恢复时核对工具用量)与轮询状态中的模型用量。 |
| [单轮 `21b2f0e1a886`](evidence/serve-background-client-20261228/README.md)、[续答 `43c2b04aea1c`](evidence/serve-background-client-followup-20261228/README.md)、[项目标题 `d981b5277705`](evidence/serve-background-client-title-20261228/README.md) | 旧包不校验[跨轮省略](#核对跨轮省略的推理条目)，无法打开 `q4t_rc5`。前台 JSON 创建用原包按 JSON 查回。 |
| [单轮 `3acdd12a04b0`](evidence/serve-client-dependencies-20261228/README.md)、[续答 `fa7e6c2630bc`](evidence/serve-client-dependencies-followup-20261228/README.md)、[项目标题 `481516f75ee2`](evidence/serve-client-dependencies-title-20261228/README.md) | 交付工具或查回之前，自行核对[原始后台选项](#responses-后台窗口与原键查回)。不明时保留断点。 |
| [单轮 `daf194530895`](evidence/serve-speech-contract-20261228/README.md)、[续答 `f13ed60bc591`](evidence/serve-speech-contract-followup-20261228/README.md)、[项目标题 `b69f6356d762`](evidence/serve-speech-contract-title-20261228/README.md) | SDK 包装器若只在请求副本暴露默认头，请保持共享请求头、项目和传输不变。[恢复前检查](evidence/serve-client-dependencies-20261228/README.md#恢复前检查) |
| [单轮 `bad72e2916b2`](evidence/serve-stream-options-20261228/README.md)、[续答 `894b30676add`](evidence/serve-stream-options-followup-20261228/README.md)、[项目标题 `fbbdcba54bae`](evidence/serve-stream-options-title-20261228/README.md) | 应用另查语音选项、事件归属、音频和转录边界。详见[恢复前检查](evidence/serve-speech-contract-20261228/README.md#恢复前检查)。 |
| [单轮 `8dcad6892616`](evidence/serve-image-policy-20261228/README.md)、[续答 `4be715a0007c`](evidence/serve-image-policy-followup-20261228/README.md)、[项目标题 `50e798963b5c`](evidence/serve-image-policy-title-20261228/README.md) | 应用核对原创建参数。旧包续流 GET 未带显式填充开关，沿用服务默认。详见[恢复前检查](evidence/serve-stream-options-20261228/README.md#恢复前检查)。 |
| [单轮 `6cf2ee93ce32`](evidence/serve-history-contract-20261228/README.md)、[续答 `d03d28a299b7`](evidence/serve-history-contract-followup-20261228/README.md)、[项目标题 `df148b1f3414`](evidence/serve-history-contract-title-20261228/README.md) | 自行核对图像策略及最后可信快照。旧版无法读取 `q4t_rc4`，保留原签发包。[恢复前检查](evidence/serve-image-policy-20261228/README.md#恢复前检查) |
| [单轮 `cb9503a5be9b`](evidence/serve-result-media-20261228/README.md)、[续答 `692b47c0f65d`](evidence/serve-result-media-followup-20261228/README.md)、[项目标题 `945d76b27e14`](evidence/serve-result-media-title-20261228/README.md) | 自行核对继承、引用、封存前文和返回的工具结果。遇到流中已见的冲突停止补查。详见[恢复前检查](evidence/serve-history-contract-20261228/README.md#恢复前检查)。 |
| [单轮 `6577bd903d69`](evidence/serve-response-cache-20261228/README.md)、[续答 `a3163eb3eec0`](evidence/serve-response-cache-followup-20261228/README.md)、[项目标题 `9cda3453edf6`](evidence/serve-response-cache-title-20261228/README.md) | 交付答案、派发工具和查回前，自行[检查提交的工具结果](#核对-responses-工具结果中的媒体)，尤其是来源被置空的图片。 |
| [单轮 `cdaab999ef03`](evidence/serve-response-echo-20261228/README.md)、[续答 `f09aa99d7a18`](evidence/serve-response-echo-followup-20261228/README.md)、[项目标题 `16040a13be30`](evidence/serve-response-echo-title-20261228/README.md) | 逐项比对[缓存字段](#核对-responses-缓存字段)。有输出的精简终态也要另核对原始标识和风格，再确认 ID、游标、工具或回答。 |
| [单轮 `55214cec603d`](evidence/native-idna-20261224/README.md)、[续答 `d5beaabde59a`](evidence/serve-response-local-target-package-20261223/README.md)、[项目标题 `276e1c1e3023`](evidence/serve-response-local-target-title-20261223/README.md) | 交付结果、记下 ID、推进游标或调用工具前自行[核实原请求标识和风格](#核对-responses-用户标识与风格)。 |
| [`767cdb69646c`](evidence/serve-followup-program-reader-20261223/README.md) | [查回前核对本地原件](#查回前核对本地原件)，旧版可能在发送后才发现已有的 ID 或派发冲突。 |
| [`abdf52c7f792`](evidence/serve-registered-target-reader-20261223/README.md) | [继承注册版输出约束](#核对继承的输出格式)时保留新版和当时的版本原件。 |
| [`0c51d2889ef9`](evidence/serve-registered-reference-reader-20261223/README.md) | [已有结果带 ID 但未给调用号](#按条目-id-核对已有的函数结果)时保留新版及独立原件。 |
| [`2db4170d4e49`](evidence/serve-registered-result-reader-20261223/README.md) | [模板含条目引用](#核对注册提示中的条目引用)时保留新版，旧包可能漏查目录。 |
| [`6fb2259dab75`](evidence/serve-registered-search-reader-20261223/README.md) | [注册版含已结算调用](#核对注册提示中已完成的调用)时保留新版，分别核对条目 ID 和调用 ID。 |
| [`a18ea7c067f1`](evidence/serve-registered-call-reader-20261223/README.md) | [注册版含搜索历史](#核对注册提示中的搜索历史)时保留新版，原始搜索和工具声明须独立核对。 |
| [`b4399e9c1b11`](evidence/serve-chat-page-snapshot-20261223/README.md) | [核对注册提示](#核实两轮注册提示)时，新调用仍须由应用逐项对照原声明、参数及实际类型。不要跨版本续读已签发的检查点。 |
| [`3f1b92ffda03`](evidence/serve-chat-audio-transcript-20261223/README.md) | [离线还原 Chat 页](#离线还原已保存的-chat-消息页)前先把每页转成普通、稳定的 JSON 数据，避免动态列表或属性刷新。 |
| [`31189308e7bf`](evidence/serve-sdk-project-defaults-20261222/README.md) | 从[语音回答续聊](#使用已有语音回答续聊)或准备工具前检查完整转写，须为 1 至 1,048,576 字节的有效 UTF-8 且不含 NUL。 |
| [`c772d3528d2d`](evidence/serve-chat-history-project-20261222/README.md) | Python 使用 [Responses 查回、取消、续读](#为一次写入或恢复保留原项目)时隔离项目、SDK 和 HTTP 客户端，不能在复制期间更改环境。完整源码也要保留匹配的读取器。 |
| [`02a4152a79d1`](evidence/serve-chat-result-parts-20261222/README.md) | [查回 Chat](#从同一项目读取-chat-历史)时隔离各项目配置，整轮期间保持环境变量、地址、凭据和 HTTP 默认头不变。 |
| [`4397d63ba34b`](evidence/serve-tool-key-inputs-20261222/README.md) | 新组装的 Chat 工具文本段须带 `type`，去掉[简写选项](#chat-工具结果的原生文本简写)。保留已发原件和对应读取器。 |
| [`2bba9d471dc3`](evidence/serve-partial-sync-inputs-20261222/README.md) | 按原键读取省略调用 ID 的程序子结果时保留[新版读取器](#从原操作键核对续答输入)。不要改写原请求。 |
| [`0d3163fc5e17`](evidence/serve-implicit-tool-targets-20261222/README.md) | [分批追加同步结果](#逐批保存同步工具结果)须保留新版助手，或按每笔原件人工核实。 |
| [`af225d09d68e`](evidence/serve-original-tool-feedback-20261222/README.md) | 核对[隐式函数目标与已有条目](#省略调用-id-时如何查回)时保留新版读取器和原件。不能根据结果内容猜测目标。 |
| [`b4f04eb5d4a2`](evidence/serve-chat-tool-controls-20261222/README.md) | 核对带可选字段的[工具回填原件](#工具回填丢失回执)时沿用新版读取器。旧版可能拒绝有效字段，不要删掉字段重发。 |
| [`b64ef9ff578e`](evidence/serve-chat-token-probabilities-20261222/README.md) | 提交、查回和执行前由应用[核对本轮工具声明与选择](#核对-chat-工具选择)。不要靠旧读取器接受回包来判断请求合法。 |
| [`bd5e79c644ed`](evidence/serve-chat-generation-fields-20261222/README.md) | 应用须核对[对数概率](#核对-chat-对数概率)原始数字。Python 和 Node 部分入口把极小值读成零，Node 直接读取可能拒绝舍入为整数的正常负数。 |
| [`ffd026653b63`](evidence/serve-chat-citation-offsets-20261222/README.md) | 应用自行核对 [Chat 生成字段](#核对-chat-生成字段)。Python 可能误拒以小数或指数书写的整数，Node 查回元数据时可能误收被舍入的数值。 |
| [`a7579b919d5d`](evidence/serve-stream-origin-20261222/README.md) | 应用自行核对 [Chat 引用位置](#核对-chat-引用位置)原始数字。Python 对小数和指数形式的整数可能误拒，Node 查回元数据时可能误收已舍入的位置。 |
| [`1d2d281427a3`](evidence/serve-pending-ledger-20261222/README.md) | 使用[流式断点](#流式断点的任务归属)前，应用须从可信账本排除上一响应和原派发的 ID，尤其是按创建键首次查回后立即断流的情况。 |
| [`cd718d21ebdf`](evidence/serve-cancel-preflight-20261222/README.md) | 在应用侧确认[轮询 ID](#按创建键或-id-查回)与本地工具记录，排除错误终态中的陌生 ID 和前序响应。 |
| [`e19ce06aa2af`](evidence/serve-program-dispatch-20261222/README.md) | 可能先发出取消再报告本地历史、审批或格式冲突。发送前由应用[核实原记录](#发送取消前核对本地记录)。 |
| [`589d1cbf91a5`](evidence/serve-parent-history-20261222/README.md) | 能列出续接的子调用，无法按首次派发组装再次调用的结果。另验[原始声明及 HTTP 回填目标](#原程序的第二次工具调用)。保留原业务账本。 |
| [`d9892c68e1e0`](evidence/serve-cancel-tools-20261222/README.md) | 可能放过陌生或已结束的程序、错序调用和错误回填。按[前序快照](#续答时核对程序归属)另行核对，失败和截断也要检查。 |
| [`6ff85750d140`](evidence/serve-prompt-scores-20261222/README.md) | 取消可能误判文件结果、解释器日志和网页来源。保留原件，按原 ID 显式 GET 并选择[需复核的字段](#核对取消返回的工具结果)。旧包没有取消回包专用的本地常量，GET 后仍需人工核对中断授权、容器、终态和整轮调用上限。 |
| [`eff6b356b6c1`](evidence/serve-effective-settings-20261222/README.md) | 另查[提示版本和概率设置](#查回生成结果的概率)。回退包不接受本地版本参数，可能拒绝合法继承或漏报概率缺失。 |
| [`9603a2217f10`](evidence/serve-instructions-tools-20261222/README.md) | 交付工具及结构化结果前，按[原生生成设置](#核对生成设置)复核省略字段、显式空值与本机实际服务档位。 |
| [`7f52e9106229`](evidence/serve-python-raw-lookup-20261222/README.md) | 仅以指令创建且无历史时，按原工具目录逐个核对调用。直接读回前复核上下文、后台、存储、元数据和工具限制。不得依据返回的目录新增权限。 |
| [`3132ed5e1a18`](evidence/serve-foreground-recovery-20261222/README.md) | Python 原始查回对象不能直接进入回调。用专用查回助手核对原始 GET。 |
| [`a62a40f406e2`](evidence/serve-raw-probabilities-20261222/README.md) | 通用前台流回调可能漏查原操作和工具默认值。用原请求及同一投影调用专用查回或续读助手。 |
| [`28d395280d1a`](evidence/serve-raw-positions-20261222/README.md) | 按原始 JSON 或 SSE 核对可见词元和候选的分数、字节。数值发生下溢或 SDK 已经转换类型时保留原件，暂停交付。此版误拒带旧引用位置的追加记录，按键核账用本次修订包或下行旧包。 |
| [`b6a50ff6daa2`](evidence/serve-search-raw-answer-20261222/README.md) | 逐条对照原始引用与事件位置，避免将 SDK 已舍入的索引当成有效位置。旧版 Python 遇到整数值小数的引用事件时保留原页与游标。 |
| [`0cdbc97ad24b`](evidence/serve-search-history-exact-20261222/README.md) | Node 在 SDK 解析前保留原响应。对照同一 GET 的 `output_text`、可见消息正文和原始分数，缺原文时暂停交付。 |
| [`54b768514769`](evidence/serve-search-history-decimals-20261222/README.md) | 旧版无法接收 Node 精确数字对象。按原始页复核高精度筛选与分数阈值，保留精确模式的原签发包。 |
| [`e4a1adb3accc`](evidence/serve-history-declarations-20261222/README.md) | 按原始历史检查文件检索筛选条件、上限和分数阈值。对照转换前的 JSON 或 SSE 核对命中分数。 |
| [`3f03cabcbb46`](evidence/serve-sdk-history-numbers-20261222/README.md) | 取回原始动态声明。调用前复核隐式必填项及参数精度，回填前核对结果约束。 |
| [`404867838b40`](evidence/serve-mcp-prior-20261222/README.md) | 带小数的历史保留原签发包。按原始报文比对 MCP 错误，无法证明数值一致时暂停移交。 |
| [`c1bc5a646b7c`](evidence/serve-sdk-query-20261222/README.md) | 对照同一 MCP 审批已确认的调用 ID、服务和工具、参数原文、执行状态及结果或错误，冲突时停下对账。 |
| [`c05b89daa358`](evidence/serve-managed-interruptions-20261222/README.md) | 每次操作用独立 SDK 和底层传输，确保默认查询在请求结束前始终为空。
| [`09f0272acc19`](evidence/serve-interrupted-receipts-20261222/README.md) | 中断后手动核对[托管函数配对](#托管函数的查回)、调用标识和流式记录。 |
| [`4410430f2f9e`](evidence/serve-terminal-screenshots-20261222/README.md) | 失败、未完成或取消时，自行核对[客户端结果和审批](evidence/serve-interrupted-receipts-20261222/README.md)与原调用、原件及执行回执。 |
| [`7e8b183700cb`](evidence/serve-screenshot-write-receipts-20261222/README.md) | 自行检查 [Responses 的截图结果](#客户端动作的结果)，含地址选择、原件、已知调用和非成功终态。 |
| [`a63a965ba27d`](evidence/serve-replay-operation-20261222/README.md) | [会话追加查回](#会话追加查回与原结果)时，由应用核对计算机动作、确认项、投影前后的截图来源和原件。旧包不能用 `stored_tool_items` 核对这两类条目。 |
| [`cd229240b215`](evidence/serve-replay-accounting-20261222/README.md) | [重放前](#按原-id-复核工具事件顺序)核对本地保存终态的任务标签、后台与存储标志。 |
| [`04dee83f3d19`](evidence/serve-replay-diagnostics-20261222/README.md) | [重放](#按原-id-复核工具事件顺序)时另核原件的完成时间、业务和审核用量、缓存及推理明细、执行设置。 |
| [`ebe6f191b535`](evidence/serve-agent-output-owners-20261222/README.md) | [重放完整事件](#按原-id-复核工具事件顺序)后手动比对错误、截断详情及 SDK 扩展字段中的调用 ID 和原始参数。 |
| [`4f2bba3fb4e6`](evidence/serve-compact-agent-readers-20261221/README.md) | 对照原件核对[代理调用和子代理回答](#代理调用和子代理回答)。旧版可能接受署名或调用的附加字段，也可能在中断后交付错配结果。 |
| [`78007155ae59`](evidence/serve-history-structured-20261221/README.md) | 旧 Node 读取器拒绝保留代理回合的压缩窗口。保留原历史及回包，使用[新读取器](#代理历史压缩)检查在途任务。 |
| [`97ffd04adf30`](evidence/serve-batch-generation-20261221/README.md) | 回退后按[新版](evidence/serve-history-structured-20261221/README.md)另查搜索位置末尾的换行及域名字符、长度和标签。历史分页另取完整源码。 |
| [`49b10851fe16`](evidence/serve-chat-diagnostic-prefix-20261221/README.md) | Node 没有单独导出 `validateOutputReceipts`。独立客户端发送和查回时仍执行原检查。使用 Batch 助手请整套取[同版源码](evidence/serve-batch-generation-20261221/README.md)。 |
| [`914885299e1b`](evidence/serve-computer-actions-20261221/README.md) | [含服务错误的 Chat 原文](#chat-断流后的原键查询)可能在本地重复报错，请按原键或 ID 对账，保留已收选择和工具片段。 |
| [`65c3a4d0e121`](evidence/serve-client-action-receipts-20261221/README.md) | [核对计算机动作](#核对计算机动作)的声明、顺序和待确认项。对包含这些动作的流保留原始记录，旧包可能无法完整读取。 |
| [`aa9cc9240fbd`](evidence/serve-mcp-decision-echo-20261221/README.md) | 自行对照[客户端动作的结果](#客户端动作的结果)、原调用、截图选择和执行记录。 |
| [`ec14a54ee34e`](evidence/serve-response-result-owners-20261221/README.md) | [核对附加的审批决定](#核对附加的审批决定)，逐项与原件及实际执行回执比对。 |
| [`2a390cd367f5`](evidence/serve-function-media-continuation-20261221/README.md) | 认领和回填前，按原输入逐条核对[工具结果的历史归属](#工具结果的历史归属)、正文与状态。 |
| [`2b6fccb77ff9`](evidence/serve-response-stream-errors-20261221/README.md) | [函数回填](#组装-responses-工具结果)中的缺省图片细节或显式空值会被旧助手拒绝。另按原请求和目标接口核对，避免改写已提交的内容。 |
| [`3c96a0e1853d`](evidence/serve-response-checkpoint-identity-20261221/README.md) | 按[流内错误](#responses-流内错误与失败终态)核对原始诊断、序号和可信 ID。 |
| [`f1ea1a6752fd`](evidence/serve-prompt-checkpoint-20261221/README.md) | 自行核对创建时间、模型、父响应和会话。已有 `q4t_rc3` 的任务保留签发包。 |
| [`c1900b55043a`](evidence/serve-stored-tool-order-20261221/README.md) | 核对注册提示的工具与格式设置。已有 `q4t_rc2` 的任务保留签发包。 |
| [`278304ac7d74`](evidence/serve-inherited-tool-projection-20261221/README.md) | 已错过工具完成事件时，另按原 ID 取完整流，比对原终态与调用顺序。 |
| [`d9fef1cfb244`](evidence/serve-constrained-function-arguments-20261221/README.md) | 派发前手动核对隐式严格标记与延迟发现声明。 |
| [`f954a6e6cc64`](evidence/serve-sdk-operation-headers-20261221/README.md) | 派发前自行按本轮实际生效的声明核对非严格函数参数。 |
| [`61c6c2c05cb5`](evidence/serve-response-selector-headers-20261221/README.md) | 手工排除环境、SDK 和 HTTP 客户端的默认操作键与重试计数。 |
| [`8f95429f921c`](evidence/serve-vector-search-direct-20261221/README.md) | 先检查 SDK 和 HTTP 客户端没有预设 `OpenAI-Beta`。 |
| [`af617a8eec20`](evidence/serve-prompt-tool-dispatch-20261221/README.md) | 核对向量搜索原件和筛选条件。 |
| [`204d0e1eac77`](evidence/serve-response-tool-defaults-20261221/README.md) | 核对初始工具列表和实际调用是否遵守模板限制。 |
| [`7c60c6bdb3f8`](evidence/serve-structured-refusal-20261221/README.md) | 核对已存 Responses 的工具选择、并行和次数上限，再接受轮询 ID、工具或答案。 |
| [`cda5b83c0f4d`](evidence/serve-chat-raw-output-20261221/README.md) | 检查主助手所有阶段的拒答，再提取结构化答案。 |
| [`73d5328861a9`](evidence/serve-chat-stored-turn-wire-20261221/README.md) | 仅用已解析的消息请求新建 Chat。原样文本任务保留原记录和新版读取器。 |
| [`dd86db4fe974`](evidence/serve-mcp-mixed-resume-20261221/README.md) | 自行核对 Chat 原始工具列表、推理字段、音频 ID 和历史归属。 |
| [`8798a42fa951`](evidence/serve-mcp-review-submission-20261221/README.md) | 逐项比对带审批的续答原文、执行结果和目标服务。 |
| [`fe9e334dc031`](evidence/serve-response-envelope-values-20261221/README.md) | 手工核对并组装 MCP 审批决定，排除已出现执行回执的提案。 |
| [`a2a20fc08f50`](evidence/serve-tool-followup-recovery-20261221/README.md) | 按原始 JSON 和 SSE 核对生成设置、时间戳、操作标志与用量。 |
| [`cb5610aa5553`](evidence/serve-tool-wire-decimal-20261221/README.md) | 查回前核对原回填路径、父对象、调用与每项结果，保留实际写入顺序。 |
| [`1dde966fa986`](evidence/serve-tool-result-builder-20261221/README.md) | 核对原始 JSON 和 SSE 中声明及发现参数的精确数值。 |
| [`be5caf651fba`](evidence/serve-response-stream-end-20261221/README.md) | 按原调用 ID、调用方和声明手工核对结果并组装。 |
| [`19e0e43e0e41`](evidence/serve-chat-media-fields-20261220/README.md) | 检查 Responses 结束标记后的原始字节及传输结果。 |
| [`26bc9b6d47e6`](evidence/serve-reference-message-lookup-20261220/README.md) | 核对[视频帧与原始秒数](#恢复-chat-视频消息)。 |
| [`4215bc84acac`](evidence/serve-message-append-history-20261220/README.md) | 核对按 ID 追加的消息原件。 |
| [`703b81f96ad5`](evidence/serve-explicit-media-receipts-20261220/README.md) | 核对原消息形态和阶段。 |
| [`9dde3349d3d3`](evidence/serve-tool-lifecycle-20261220/README.md) | 核对会话追加的媒体来源。 |
| [`fe4816b8915f`](evidence/serve-tool-event-name-20261220/README.md) | 核对调用起始条件和结束状态。 |
| [`3ed47875dcc3`](evidence/serve-search-declarations-20261220/README.md) | 核对参数事件中的显式工具名称。 |
| [`180773aa8869`](evidence/serve-deferred-mcp-20261220/README.md) | 另查检索声明和历史更新。 |
| [`11c16590b875`](evidence/serve-mcp-declaration-20261220/README.md) | 核对 MCP 目录生效顺序、发现目标和同名策略。 |

**移交调用或回答前**　保留每轮提交的工具与审批提案。当前读取器按原请求、可见历史和发现顺序核对延迟加载的 MCP 服务。
发现冲突时按[中断对账步骤](#整轮中断后的-mcp-对账)处理。Responses 会核对显式提交的函数、自定义工具、MCP 声明、`metadata`、`store` 和 `background`。
最后三项显式为 `null` 时分别按空对象、开启和关闭核对。普通读取只检查提供的选项，按键查回仍需完整原请求，省略的选项按缺省值检查。
首个回包有冲突时，不要使用未经确认的 ID。恢复已存 Chat 时也要核对原请求是否允许省略正文。

**继续读取工具参数**　提供原请求和最后已确认的游标。
[工具流读取器](evidence/serve-tool-lifecycle-20261220/README.md)区分两种开始条件。直接调用以空参数开始，程序子调用一次给出完整参数。
若开始项提供状态，分别应为 `in_progress` 和 `completed`。自定义工具可以省略状态。未完成的调用不能交给工具执行。
已看到工具项而流内直接收到 `response.incomplete` 时，仍须先收到该项的 `response.output_item.done`。
若缺帧，保留最近确认位置。通过同 ID 查询可另取未完成的参数供诊断。

[参数事件检查](evidence/serve-tool-event-name-20261220/README.md)
对函数参数和自定义工具输入逐项核对。事件可以省略 `name`，一旦给出，就必须与同一工具项和最终回答一致，显式 `null` 也会报错。
断线时若已看到冲突，应保留未决操作。只有续读或回查验证通过且业务记录允许执行时，才可分派工具。单独查终态无法补查此前没收到的事件。

**交接检索结果**　提供实际提交的 `tools` 和原输入。[文件和网页检索](evidence/serve-search-declarations-20261220/README.md)
会核对原生回包中的初始声明，包括向量库、过滤条件、排序、域名、联网、位置和图片选项。
`additional_tools` 按出现顺序替换第一个类型完全相同的定义。核对结果时保留其他仍生效的同类限制。
需要核对命中属性时请选 `file_search_call.results`。整页结果必须同时满足一个生效声明的条数、分数和过滤条件。
属性缺失时，连 `ne`、`nin` 都不匹配。官方 SDK 恢复入口还会核对可能发生精度损失的检索数字。
已解码对象无法还原 SDK 改写前的字段。不同资料库的命中可能相同，仍需服务端确认实际来源。

**历史与原始响应**　支持 [Node 读取压缩窗口](SERVE_ACCESS.md#node-读取压缩窗口)，包括用户 ID 和工具历史。
两种语言均按[原生网页合同](evidence/serve-node-compact-history-20261220/README.md)核对会话追加查回的图片类型、来源与尺寸。
Node 查回带数字尺寸的网页历史时需支持 JSON 解析器的 `context.source`（Node 22 及以上）。
解码会改变整数值时停止，保留最后一次已确认的记录。Python 的整数字面量按原值判断。
Node 续接前拒绝带 `status` 的自定义调用与结果。旧 HTTP 存档可以交给 `inspectCompactArchive` 核对。
遇到只有 `id` 的旧式命令结果，保留原上下文。

独立包的 Responses 恢复入口先[检查原始 HTTP 响应](evidence/serve-response-wire-20261220/README.md)。
普通和 beta 读取、按键查回及后台取消都要求 200 和正确的媒体类型，拒绝分段标记。JSON 需为
UTF-8 且字段名唯一，涵盖会话与已存 Chat 的写入查回。Node 额外暂存一份 JSON。
按键恢复和断点续读时，官方 SDK 的[事件流逐条核对原文](evidence/serve-sse-wire-20261220/README.md)，
包括 UTF-8、重复成员、事件名与类型、序号和完整分隔符。单条事件规范化后上限为 96 MiB。
只在流开头接受一个 BOM。完整的尾部心跳和重试控制行可以直接结束。[流式读取器](evidence/serve-response-stream-end-20261221/README.md)
在正常读完 HTTP 正文后才确认终态。原生 Responses 只需终态事件，兼容最后附带一次 `data: [DONE]`。
此后可以有心跳和控制行。若又出现数据、结束标记、残缺帧或断线，不能按成功处理。Node 还会检查底层取消，SDK 正常结束迭代也可能是取消导致的。接入层需及时结束响应正文。
若前置持续发送心跳，应用还应设置整个操作的时限。仅靠单次读取超时可能持续等待。
失败时保留原操作、ID 和最后确认的游标，不要重发写入或执行未经核验的工具。
已读输出片段要等最终快照核验后才能推进公开游标。只提供解码后对象的适配器无法检查原文。
两轮项目资料查询使用同一提交的示例和读取器。首轮 HTTP 响应不合规时不执行工具。
Chat 的[首轮流错误接手](evidence/serve-chat-lookup-errors-20261221/README.md)适用于同步 ChatClient、异步 Python 和 Node 项目示例。
首次报错后显式恢复只查原键，回放须符合已收到的工具片段。v2、v3、v4 目录均保留原有校验。
回答流异常时保留操作目录，示例会按已确认的 ID 或原键恢复，避免重复查询项目记录。
[终态后断流的跨客户端接手](evidence/serve-project-terminal-loss-20261221/README.md)覆盖普通与 beta 的文本和结构化回答。
校验通过的终态会约束查回结果。只有正文结束并通过业务检查才产生成功凭据。失败投影缺失输出、诊断或含损坏条目时，接手程序返回 `lookup_invalid`，核实后只查原操作。

[发行记录查询的错误处理](APPLICATION_SERVICE.md#发行记录查询的错误处理)适用于[查询包](#两轮发行记录查询包)和匹配的完整源码。
Python 同步和异步入口通过 `release_lookup_error_code(error)` 取分类。
Node 先核对异常属于示例导出的 `ReleaseLookupError`。即使 HTTP 409 的服务端错误码
恰好为 `lookup_refused`，也要按原来的冲突处理。HTTP 200 内的错误事件另归为 `lookup_remote`。
[首轮查询的输出归属](evidence/serve-project-first-turn-results-20261221/README.md)覆盖同一提交的 Python 同步、异步和 Node 示例。
带有其他调用结果或代理消息时，在资料读取前返回 `lookup_invalid`。保留原操作和最后确认的响应 ID，核对后只查原键或原 ID。
[两轮查询的流错误](evidence/serve-project-stream-lookup-20261221/README.md)覆盖带类型和旧式嵌套两种诊断。
Python 用示例的分类函数区分合法服务错误与损坏的协议。Node 的本地进程只回传固定分类与提示。
重开时以操作目录为准，保留同一租户、普通或 beta 选择与回答格式。使用配套的查询示例和读取器。
普通与 beta Responses 的[六版 SDK 对照](evidence/serve-project-error-codes-20261220/README.md)
还覆盖了进行中响应、首帧中断后按 ID 取回、拒答与错误发行号。
确认 [Responses 首轮终态](evidence/serve-project-call-decision-20261220/README.md)后，
同步和异步 Python、Node 在原目录保留拒答 `lookup_refused` 或无调用 `lookup_no_call`。
此时不再读取资料或发起查回。排队与进行中仍返回 `ResponsePending`。
[Chat 首轮决定](evidence/serve-chat-first-decision-20261222/README.md)由同步 ChatClient、异步 Python 和 Node 示例共享。
显式拒答且正常结束时返回 `lookup_refused`。长度截止和内容过滤返回 `lookup_no_call`。
持久化后可跨入口离线接手。服务报错、缺失结束帧和损坏的流均不会写成这一决定。
[Chat 工具流与认领](evidence/serve-chat-claim-20261222/README.md)在三种入口间接手时也会核对。
Python 2.8.1、2.33.0、3.42.1、3.55.1 的异步入口及原生同步入口与 Node 6.34.0、7.47.0 分组双向验证。
回退到 `90218a563` 时，先人工核对原始工具流、认领和回填。旧版独立包未包含项目查询示例。

独立包的恢复入口沿用[六版 SDK 已验证的行为](evidence/serve-recovery-identity-20261220/README.md)，
交还首次 401，涵盖按键查回、读取、续流、后台取消和存储写入查回。遇到 401 先核对身份和
原操作的状态，不要直接重发。调用方原客户端的认证刷新策略不变。SDK 内部接口变化后需复验。

rev794 主、回退服务包内的七份 Chat 和 Responses 读取器、传输文件和类型声明均来自
`9d895dd79`。使用本页新版能力时，应用应[单独取包](#生成与复核独立包)并保留相对目录，
无需覆盖已登记服务包。[通用工具中断对账](#项目工具中断后逐项对账)使用原任务对应的客户端源码。
八文件包不含发行记录查询示例、对账助手或本地资料。

同步和异步 Python、Node 的项目查询沿用[事件末尾校验](evidence/serve-project-event-tail-20261220/README.md)。
Chat 新建 [v5 目录](evidence/serve-chat-answer-ledger-20261222/README.md)，可继续读取 v4 的两种历史。
在回答历史已落盘、最终凭据缺失时，用原查询客户端、原身份和原键查回。v5 还核对用量、服务档位和审核。
冲突时同步入口抛出 `UnresolvedRead`，跨进程交接报告 `lookup_unresolved`。保留原件核对，勿重新执行工具。
只改 `metadata` 可以接续。已有最终凭据时只做本地复核。

Responses 自动查询新建 [v6 目录](evidence/serve-project-structured-20261222/README.md)。
普通与 beta 在终态后断线时，按原 ID 查回还要核对首份终态的用户标识、服务档位、采样、缓存、工具和格式。
冲突返回 `lookup_invalid`，保留目录，核实后再恢复。旧记录仍按原版本核对，[v5](evidence/serve-project-restore-ledger-20261222/README.md)
已检查账目和诊断。回退时保留能处理 Responses v6、Chat v5 和早期 Chat 历史的原查询客户端。
普通与 beta 的[首轮轮询记录](evidence/serve-project-call-pin-20261222/README.md)在认领后仍约束恢复和离线答案。
退到 `b017878c4` 时由应用核对已有轮询记录与认领的响应 ID、原操作摘要。当时的独立客户端包不含这项示例。
[回答查回](evidence/serve-project-answer-pin-20261222/README.md)也区分未写入的 ID 文件和文件内的显式 `null`。
后者在同步、异步 Python 与 Node 中均按 `lookup_invalid` 停止。请用原任务对账。
普通和 beta 的离线发行号凭据保留整数类型。Python 手动入口与自动接手共享[第二轮请求核对](evidence/serve-project-followup-20261222/README.md)。
手动入口新写的 `result-proof` 须随目录保留。退回 `ed748199b` 时须自行核对工具回填、来源及原键。
Chat 工具流、普通和 beta Responses 回答流缺少完整末帧时，恢复和离线核对均会停止。
保留目录，按[操作说明](APPLICATION_SERVICE.md#客户端与恢复边界)核对。旧目录仍按原格式读取。
下方 rev794 的跨客户端业务记录来自当时的源码。新目录另在 Thor 上用六版 SDK 和本地录制验证。

同步 Python 的 [Chat 发行记录查询](evidence/serve-chat-release-schema-20261220/README.md)
使用 `ChatClient` 和同版 `ChatReleaseLookup`。可选 `structured=True` 只约束回答轮。
已存普通任务保留默认值。丢失回答后按原键和原格式查回，见[使用说明](APPLICATION_SERVICE.md#客户端与恢复边界)。

同一目录支持 [Chat 跨客户端交接](evidence/serve-chat-project-async-20261220/README.md)。
使用同一套查询客户端、固定密钥和直接连接的 `/v1` 入口，SDK 组织与项目留空。
异步 Python 和 Node 都需要本地 Python 进程。下表为 rev794 私有主包更换 TLS 入口前后的实际交接。

| Chat 回答 | 工具流首帧后中断 | 查回工具、读原件，提交回答后丢失正文 | 换入口后按原键查回答 | 在原目录离线复核 |
|---|---|---|---|---|
| 普通数字 | 异步 Python 2.8.1 | Node 6.34.0 | 异步 Python 3.42.1 | Node 7.47.0、同步 ChatClient |
| 严格 JSON | Node 7.47.0 | 异步 Python 2.33.0 | Node 6.34.0 | 异步 Python 3.55.1、同步 ChatClient |

六版 SDK 另用内存传输检查冲突、中断、身份和离线复核。服务端先完成工具流，客户端只收到首帧。
未确认远端已保存时，仍按原键查回，无法查回需对账。Chat 和 Responses 各用独立任务目录。

Chat 也可以[只核对本地凭据](APPLICATION_SERVICE.md#只核对项目查询凭据)，不补写旧任务历史。
已核对同步 ChatClient、四版异步 Python 和两版 Node 的[210 组对照](evidence/serve-chat-offline-20261223/README.md)。
旧任务按原版本核实能力。回退旧版时，空值调用可能改写历史，保留原目录和配套读取器。

同步 Python 的[两轮项目查询](evidence/serve-project-lookup-client-20261219/README.md)用同版源码中的
`ResponsesReleaseLookup` 和读取器。四版 SDK 已核对 307、308、默认查询参数与中断后的原 ID 查询。
[查询包](#两轮发行记录查询包)已配套提供两者。
交接已有任务时保留原版本。旧凭据需按原始回包另查工具身份、输入和输出约束。
历史搭配 `259d2e7fea06` 仅用于当时的示例。混用 rev794 内置或缺少拒答、工具声明检查的读取器会在创建任务前停止。

普通和 beta 的[项目查询身份核对](evidence/serve-project-scope-20261222/README.md)覆盖 Python 同步、异步和 Node。
使用同版查询客户端，创建或继续业务时传 `capabilities`。检测到密钥、项目或组织变化时停止交付。
用原身份重开，已确认的事件与工具结果保留。只更新八文件包无法更新查询示例。

[只查本地成功凭据](evidence/serve-project-offline-20261222/README.md)时，Python 使用 `resume()` 或
`resume_async()`，Node 使用 `resume({})`。新版显式传空值也只读。若应用原先靠空值恢复已知 ID，
应改为传入原服务的能力信息。旧版缺少这一离线保证。详见[操作与异常](APPLICATION_SERVICE.md#客户端与恢复边界)。

[beta 两轮工具恢复](evidence/serve-project-beta-20261220/README.md)在同一私有实例上切换四版同步 Python SDK，
覆盖首发回复丢失、原键查到在途任务、按 ID 查询、单次资料读取和流式回答中断。
2.8.1、2.33.0 由读取器补入查询参数，3.42.1、3.55.1 使用具名入口。
在[项目查询示例](APPLICATION_SERVICE.md#客户端与恢复边界)构造时传 `beta=True`，跨进程保持一致。
另传 `structured=True` 可让[工具输出与最终回答](evidence/serve-project-typed-20261220/README.md)共用同一发行号字段。
四版同步 Python 在普通和 beta 入口通过本地传输核验。实机组合覆盖 beta，在私有 TLS 入口更换后按 ID 取回严格 JSON。

[跨客户端接手查询](evidence/serve-project-async-20261220/README.md)沿用同一私有目录与两轮原键。
异步 Python 用 `start_async` 和 `resume_async`。Node 用 `start` 和 `resume`，通过本地 Python 3
子进程执行核验、目录写入和资料访问。详见[用法和依赖](APPLICATION_SERVICE.md#客户端与恢复边界)。

| rev794 实测 | 创建后丢失回执 | 按键取回、读资料、回答流中断 | 更换 TLS 入口后 GET | 本地重开 |
|---|---|---|---|---|
| 普通 | AsyncOpenAI 2.8.1 | Node 6.34.0 | AsyncOpenAI 3.42.1 | Node 6.34.0 |
| beta | Node 7.47.0 | AsyncOpenAI 2.33.0 | Node 7.47.0 | AsyncOpenAI 3.55.1 |

两条查询均开启结构化回答。表格表示实际交接顺序，每列仅覆盖所列版本。
另用六版 SDK 核对静态身份。若在默认请求头中覆盖项目等身份字段，或使用轮换凭据回调，
示例会在发送或读取已有凭据前停止。该预检在上表实机验收后补入，采用本地合同复验。

[Responses 断线恢复](evidence/serve-sdk-beta-recovery-20261219/README.md)支持 beta 创建查回、按 ID 查询、单次取消和按游标续流。还可以[复核完整事件](#按原-id-复核工具事件顺序)。[SDK 兼容索引](evidence/serve-loss-read-index-20261222/sdk.csv)按方法、完整路径和版本关联[9,150 条恢复记录](evidence/serve-loss-read-index-20261222/matrix.csv)。
保留含 [beta 删除](evidence/serve-beta-delete-retry-20261221/README.md)的 7,600 条，[另核 130 次读取](evidence/serve-beta-recorded-terminals-20261222/README.md)。普通与 beta 均有失败和截断的历史原件，两者的读取都保留终态和原因。
按读取目标另列[1,420 次写入确认丢失后的 GET](evidence/serve-loss-read-index-20261222/README.md)，可核对现状。
19 个方法只有单次发送证据。另一个方法为 beta 删除，服务能拒绝标记重试。以上 20 个方法都按[丢失响应后的选择](#单次发送后如何核实结果)处理。参见[恢复调用示例](#responses-的-beta-恢复与断点续读)。

索引和单次发送指南中的 `publication_revision=794` 指[当时核对的方法声明](evidence/serve-combined-delivery-20261217/issued.json)。
各次观测的来源和适用条件见 `sources` 与 `evidence`。用[当前登记](STATUS.md#当前实际默认)确认在机版本，
再从实际入口核实[上传创建回执](#按创建键核对上传)与 [ChatKit 状态查询](#核对-chatkit-会话状态)等能力。
换包不会重跑这些历史观测。若旧检出的查询命令报 `KeyError: 'keyed_receipts'`，可直接按方法、完整路径和
SDK 版本对照上面的索引、[写入明细](evidence/serve-loss-read-index-20261222/matrix.csv)、
[错误表](evidence/serve-loss-read-index-20261222/errors.csv)和[单次指南](evidence/serve-compute-selectors-20261221/guide.csv)。
保留 `?beta=true`。查不到原回执时保持未决，不自动重发。

[Evals 独立读取器](evidence/serve-sdk-query-20261222/README.md) `c4fb4dadf32d` 按原键查回时拒绝预设操作头，只发一次，保留首次 401。
Python 用 [checked_eval_reads](SERVE_ACCESS.md#evals-读取与分页) 读取详情和各页，Node 用现有读取器。
[前版](evidence/serve-eval-wire-20261220/README.md)六版 SDK 的 1,170 组查回、350 组读取和 72 组身份对照通过。保留[用量和评分校验](evidence/serve-eval-model-usage-20261218/README.md)的 2,310 组判定。
可配合 rev794 使用。退到 `98b73b2c1d2d` 时手工排除默认操作头。退到 `20f793f7d67a` 时还需改用静态密钥，并另行核验原文。

会话追加查回核对[公开条目](evidence/serve-conversation-public-shapes-20261218/README.md)、调用与结果绑定。Chat 音频需要核对标签后的格式，实际解码依赖服务端。
文件检索中，核查引用是否来自先前命中需要选择 `file_search_call.results`。Chat 生成结果每条消息最多 4,096 条引用，整个请求最多 65,536 个 JSON 键和值。
查回成功不授予工具执行权限。协议错误时写入可能已生效，先核对原操作。各项证据见[历史版本和回退记录](HISTORY_CLIENT_HANDOFF_2026-12-20.md)。

### 工具结果的历史归属

[独立包 `ec14a54ee34e`](evidence/serve-response-result-owners-20261221/README.md)在交出工具、结构化回答或组装回填前，检查成功终态的函数和自定义工具结果。
传入完整请求及可信历史。带 `call_id` 的结果须能在完整输入中唯一找到原调用，类型一致，明示的名称、命名空间和调用方也须一致。
例如首轮只有用户问题，即使旁边有一个合法待办，也不能认领夹带其他客户端结果的这一批。保留最后确认位置，核对原响应，避免重发。

已知历史里也有结果时，按可见的条目 ID 或调用 ID 对照原文。分段顺序、图片和文件来源均须一致，对象字段顺序不影响比较。
未提供状态的函数结果按 `completed` 比对。自定义结果在会话投影中可能没有状态，无法推断已完成。
缺少调用 ID 时，已知条目 ID 仍能用来核对正文和原调用。恢复的关联只用于校验，不能据此认领另一个待办。
即使有未解析引用，补丁等其他动作占用的 ID 也不能用作函数结果的来源。

只提供部分请求或有未解析引用时，读取器可保留来源未知的结果，仍拒绝与已知调用冲突的结果。
先补齐可信历史。原声明不明时组装仍会失败。托管工具按原有配对规则检查。
应用按本地账本验证实际执行、权限和未提供的结果，防止重复执行。

### 核对计算机动作

[独立包 `914885299e1b`](evidence/serve-computer-actions-20261221/README.md)读取已存资源或流式事件时，先传入原请求及可信历史。
在成功终态检查 `computer_call`，再交出同批的函数或结构化结果。完整目录须有对应声明，并符合 `tool_choice` 与并行设置。
回包中有初始工具列表时，声明位置、类型和参数须和提交时一致。`additional_tools` 可更新执行时的尺寸，不改写最初的声明。
动作条目 ID 和调用 ID 只能含 1 到 128 个英文字母、数字、下划线或短横线。条目 ID 不能复用输入的 ID。
按原键查询时，Python 可在确认响应 ID 前拒绝有冲突的原始声明。保留原键，不根据错误回包认领新 ID。

| 声明 | 动作 |
|---|---|
| `computer` | 按顺序保留非空 `actions`。不要只取首条或调整顺序。 |
| `computer_use_preview` | 只能用单个 `action`。保留环境和正整数显示尺寸，坐标从零起且小于对应尺寸。 |

保留原始 `pending_safety_checks`，先核实再决定是否继续。开始事件可以先不带动作或待确认项，已给出的内容不能在完成或查回时改变。
仅有数字断点时，无法复核错过的前缀。遇到矛盾保留最后确认位置，按原 ID 查账。
`response_client_calls` 和 `responseClientCalls` 只返回可分派的函数和自定义工具。计算机动作在已核对的响应上读取，不自动执行。

#### 用截图续答

使用[实机验证过的服务源码](evidence/serve-native-computer-20261221/README.md)和上述客户端。旧版 rev794 未含此项。服务以 `--allow-media --max-seq 1` 启用截图识别。每次生成与续答仍受请求、媒体及上下文预算限制。

1. 在 `tools` 声明一种计算机工具。强制选择时让 `tool_choice.type` 与声明一致。预览版还要传 `display_width`、`display_height` 和 `environment`。保留返回的响应 ID、动作、调用 ID 和待确认项。
2. 只在授权的受控环境审阅并处理动作。除 `wait`、`screenshot` 外，服务为交互操作生成待确认项。先检查目标、影响和画面隐私，取得必要授权并在应用中留存决定。无法确认时停止。不要自动代用户同意。回填的 `acknowledged_safety_checks` 必须逐一对应原检查 ID，不可缺失、重复或新增。若提供 `code`、`message`，须与原件一致。
3. 将 `previous_response_id` 设为父响应的 `id`，用动作的 `call_id` 接续，切勿填动作条目 `id`。截图在 `output` 中只提供同租户的 `file_id` 或内联 `image_url` 数据地址之一。下面只演示无待确认项的截图请求，替换示例 ID，并沿用请求的模型。

```json
{
  "previous_response_id": "resp_example",
  "input": [{
    "type": "computer_call_output",
    "call_id": "call_example",
    "output": {"type": "computer_screenshot", "file_id": "file_example"}
  }]
}
```

查历史时默认隐藏截图地址，确需查看才加 `include[]=computer_call_output.output.image_url`。保留原件以核对[结果归属](#客户端动作的结果)。
工具选择须用原声明的公开名称与类型。误用内部映射名时按 400 的字段修正。重用已存动作条目 ID 时保留原动作和检查，冲突返回 `409 item_identity_conflict`，即使 `store=false` 也要先查原件。压缩后从保留的动作及检查继续，不从摘要推断授权。
专用续读助手只接收原流式请求。原请求为已存 JSON 时，用同一响应 ID 取终态，或通过 SDK 的 `responses.retrieve` 流式读取并按已确认的 `starting_after` 续读。
续答提交后连接中断时只按原键和原请求做 `q4t_replay_only` 查询。确认状态前不要重发或重复执行动作。

### 托管函数的查回

用[独立包 `c05b89daa358`](evidence/serve-managed-interruptions-20261222/README.md)或同版源码时，传入原请求，保留会话和可见历史。
Responses 普通和 beta 的技能读取、自动化及子代理开关操作由服务执行。
即使整轮失败、未完成或取消，已保存的 `function_call` 与 `function_call_output` 也必须相邻且属于同一次操作。
流可从中间开始，断开后只按原 ID 或原键查回。客户端会用保存的终态核对已收到的部分。

遇到配对或事件冲突时保留最后确认的游标和原件，核对服务端业务记录。不要代执行托管动作。
合法中断仍可读诊断，未发布操作时可以没有这对记录。

### 客户端动作的结果

[独立包 `09f0272acc19`](evidence/serve-interrupted-receipts-20261222/README.md)和同版源码在整轮失败、未完成或取消时也检查已经返回的函数、自定义工具、补丁和本地命令结果。
即使原请求含未解析引用，旧结果也不能占用本轮新调用的 ID。参数尚未写完时已经出现的调用 ID 同样有效。本地命令结果还要避开本轮本地命令的条目 ID，成功终态也适用。原请求和历史一致时保留远端状态，不派发动作或交付结构化回答。没有返回结果的中断标记可用于诊断。返回的结果发生冲突时会报协议错误。保留执行记录，勿重复执行。

[独立包 `65c3a4d0e121`](evidence/serve-client-action-receipts-20261221/README.md)在交付工具、结构化回答或组装回填前，核对成功终态中附带的三种结果。
保留原请求，传入可信的已解析引用和父轮记录。与[函数结果](#工具结果的历史归属)一样，完整历史须能找到唯一、类型相符的调用。历史不全时仍拒绝已知冲突。

| 结果 | 查回时要保留的内容 |
|---|---|
| `apply_patch_call_output` | 核对原调用方、状态和输出。程序子调用必须保留父程序。补丁可以失败。省略输出、显式传 `null` 和空字符串要分别保存。 |
| `local_shell_call_output` | 明示的目标须指向原调用 ID。旧式结果省略目标时，才按已知的原调用条目或调用 ID 核对别名。不要改写查回结果。 |
| `computer_call_output` | 保存文件 ID、安全确认列表及已知的截图地址。按 GET 实际选择传 `retrieval_include` 或 `retrievalInclude`。未选地址时传空数组。 |

[独立包 `4410430f2f9e`](evidence/serve-terminal-screenshots-20261222/README.md) 和同版源码也核对失败、未完成和取消终态附带的截图，保留没有实际结果的中断诊断。
按键查回沿用原请求的选择。按 ID 读取以这次 GET 的选择为准，后续提取工具或答案时传同一组选择。
未选择 `computer_call_output.output.image_url` 时只隐藏地址。文件 ID 仍可见。选中后须有一个合法来源，原件中已知的地址须一致。
原先隐藏的地址可按需重新读取。仅凭隐藏视图无法证明原地址内容。直接提交只含文件 ID 的截图，查回时不能多出地址。未提供原请求时，通用读取器只能核对可见来源。
原调用列明待确认项时，截图须逐项确认一次，次序不限。若附带 `code` 或 `message`，除 `null` 外须与原值相同，空字符串也要核对。历史没提供待确认列表时无法证明列表完整。
从引用或父轮读到的历史可能已隐藏地址。结果不能冒用原消息、提案或调用的条目 ID，旧式本地命令只按已确认的别名配对。读取器只对照数据，不操作计算机、执行命令或应用补丁。
出现矛盾时保留最后确认位置，核实原响应和执行账本，避免重复执行。

### 组装 Responses 工具结果

从[独立包 `2a390cd367f5`](evidence/serve-function-media-continuation-20261221/README.md)或包含此修正的版本导入助手。保存原请求、已确认的响应 ID、调用和业务执行记录。
假设应用已核准并执行了一个版本查询，`call_id` 来自该次调用，`result_text` 是工具返回的 JSON 字符串原文。

```python
from tools.serve_responses.stream_client import response_tool_outputs

items = response_tool_outputs(
    reply, {call_id: result_text}, request=original_request, response_id=saved_id
)
```

```js
import {responseToolOutputs} from './tools/serve_responses/stream_client.mjs';

const items = responseToolOutputs(reply, new Map([[callId, resultText]]), {
  request: originalRequest, responseId: savedId,
});
```

上例假设首次调用没有继承历史。若原请求带 `conversation`，请从同一租户的可信账本取得调用前完整有序的历史。
例如 `history = {"inherited": {"conversation": saved_conversation_id, "items": prior_items}}`。
沿用上一响应时将内层的 `conversation` 换成 `previous_response_id` 及其原 ID。仅在确认原历史为空时使用空数组。
读取、续读和组装均传同一份本地 `tool_history` 或 `toolHistory`，不发给服务。合计最多 4,096 项。
已用 `instructions` 并省略 `input` 时，核对历史仍保留原请求。不要补写 `input: null`。
缺少前缀时不能仅按本轮初始声明推断原结果类型。并行搜索可能在程序启动前回显下一轮声明，
有歧义的程序结果需核实实际执行合同后另行处理。

两端只返回条目，按原调用顺序排列。普通和 beta 查询取回的完整响应都能使用。按实际发送目标选择一种方式。

| 目标 | 组装和核对原提交时的选项 | 请求正文 |
|---|---|---|
| Responses 续答 | 沿用上例。绑定会话也省略追加选项 | `input` 配合 `previous_response_id` 或原 `conversation`，二选一 |
| 直接追加到原会话 | Python 另传 `conversation_id=saved_conversation_id`，Node 另传 `conversationId: savedConversationId`。核对原请求和响应的会话 | `items`，每次最多 20 项 |

仅 Responses 续答的函数结果允许省略图片 `detail`，也允许显式保留空的 `prompt_cache_breakpoint`、
`filename` 及未选的 `file_url` 或 `file_data`。自定义工具和直接追加沿用较严的字段要求。
图片的 `detail: null` 仍会失败。每项媒体都要有且只有一个来源。查回时保留缺省与空值的区别，不要重复提交。

以原请求中本地可核实的声明为准。函数字符串按原 `output_schema` 检查，保留原始精度和空白。
通用正则、文件权限和服务端封存的历史仍须服务核对。图文和文件数组见[多媒体回填](APPLICATION_SERVICE.md#responses-并行工具的图像与视频结果)。

[独立包的恢复入口](evidence/serve-tool-wire-decimal-20261221/README.md)会在官方 SDK 解码前核对
函数参数、结果和结构化回答的数值约束，也检查工具发现参数、MCP 清单和新增声明。
工具搜索的执行方式及参数要与原声明一致。请使用真正的布尔值传递严格、并行和异步等选项。
普通与 beta 的按键查回、
按 ID 读取、取消回包和续读均适用。会话追加按键查回时请保留原始工具项。
`794` 和 `794.0` 表达相同的值。若原文是 `794.00000000000000001` 而 SDK 只能保留 `794`，
读取器会报协议错误。保留原请求、操作键和已确认位置，不重发写入或再次派发。
Python 可保留纯整数 `9007199254740993`，Node 无法无损读回该值。
调用方已解码的对象、原请求构造时已丢失的精度和自定义传输未提供的原文仍须由应用核实。

准备完整续答时，所有同步调用要有结果。补交其他结果时，仅将**同一响应中已核实写入**的调用 ID 列入
`confirmed_call_ids` 或 `confirmedCallIds`。回执丢失时先[查回原操作](#单次发送后如何核实结果)。
无法确认原声明、程序归属或终态时停止组装，保留原记录。托管工具不应再执行。细节见[交接说明](../tools/serve_responses/README.md#build-tool-outputs)。

### 逐批保存同步工具结果

同一轮并行查询视频和版本，视频结果先到时，可用[独立包 `2bba9d471dc3`](evidence/serve-partial-sync-inputs-20261222/README.md)
先准备一笔直接会话追加。下例只组装首笔条目，不发起写入。

```python
from tools.serve_responses.stream_client import response_tool_outputs

items = response_tool_outputs(
    parent, {video_call_id: video_result}, request=original_request,
    response_id=parent_id, tool_history=history,
    conversation_id=conversation_id, partial_append=True,
)
```

```js
import {responseToolOutputs} from './tools/serve_responses/stream_client.mjs';

const items = responseToolOutputs(parent, new Map([[videoCallId, videoResult]]), {
  request: originalRequest, responseId: parentId, toolHistory: history,
  conversationId, partialAppend: true,
});
```

核实该笔原提交时，`verified_response_tool_submission` 或 `verifiedResponseToolSubmission` 用同样的追加选项。
每笔 1 至 20 条，保存实际顺序、结果和已核实回执。未提交的调用仍可能是隐式目标。
同名调用尚有多个候选时，首笔须明确指定目标，不能提前把后续结果列入已确认清单。

这些选项只适用于直接写入会话条目，不要放进请求体。默认模式仍要求同步结果齐全。
最终 Responses 续答省略追加选项，将各批已核实调用 ID 传入 `confirmed_call_ids` 或 `confirmedCallIds`，
补上所有剩余同步结果。收到续答 ID 后可用工具续答包或同版源码[逐批核对实际输入](#核对同一轮早先追加的工具结果)。

### 恢复时核对用量和设置

用[当前独立包](evidence/serve-poll-recovery-20261228/README.md)按键查回、按 ID 读取、
接收取消结果或断点续读时，普通和 beta 的恢复入口都在官方 SDK 转换前检查原始回包。
`background`、`store` 须用布尔值。用量明细、生成上限和返回概率数要符合各自整数范围。
`32.0` 与 `32` 等值，字符串 `"32"` 或 `32.00000000000000001` 不能充当 32。
Python 2.x 可能保留 `cache_write_tokens: 0.0`，应用可按零理解。助手不修改响应。
省略 `object`、`output` 的进度帧也核对实际出现的字段。审核的 `q4t_moderation_usage` 另行计算，
最多两步，不把审核用量加到回答的 `usage` 中。

温度、`top_p` 和时间戳可使用最短十进制或服务原生双精度表示。错误时不要据此确认用量、执行业务或覆盖游标。
保留原请求和最近已确认的位置。自定义传输、预先解码对象和首次发送时没有原文的路径需另查原始数据。

### 恢复时核对工具用量

普通及 beta Responses 的 [Python 和 Node 读取器](evidence/serve-tool-usage-20261228/README.md)
分别检查模型 `usage`、托管工具 `tool_usage` 和审核用量。创建请求中不要发送 `tool_usage`。
rev798 的项目网页搜索没有此报告。rev800 也未验收供应商计费结果。缺少报告时保留未知状态，不能用可见的搜索动作数推算计费次数。

若收到报告，`web_search.num_requests` 和 `image_gen` 的各项计数均应为 0 至 2⁵³−1 的整数。
图像总量等于输入与输出之和。输入的文本、图像分项应相加为输入总量。若有输出明细，也须与输出总量相符。
缓存总量和分项可以各自缺省。可见分项不得超过对应输入，两者都给出时还须加总一致。
这些检查只证明报告内部一致，不能证明供应商实际收费或图像生成可用。

原键查回和已知 ID 的 JSON 轮询在交出排队或执行中状态前核对用量。SSE 先核对用量再记录 ID 或推进游标，首帧即终态时也适用。
完整回放与原终态比较时，也会拒绝报告新增、消失或变更。遇到协议错误，保留原件、可信 ID 和最后核准位置，
暂停工具派发。不要重发创建请求。保留[前版包](evidence/serve-turn-client-20261228/README.md)
处理已签发操作，注意该版没有上述工具用量检查。

### 工具回填丢失回执

先冻结本地执行结果。不要重跑工具或重新组装已发出的写入。并行结果的实际提交顺序可能与调用顺序相反，
调换数组元素会改变原操作的身份。请在首次发送前，保存原客户端身份、普通或 beta 选择、路径、操作键、
完整 JSON 请求体和已确认位置。保留第一轮调用及对应的本地执行记录，另行核对原文和授权。

从[独立包 `af225d09d68e`](evidence/serve-original-tool-feedback-20261222/README.md)起，
核对助手接受带明确 `call_id` 的新结果及以下可选字段。按当时的原件提交和查回，不要补写服务端默认值。

| 原始结果 | 如何核对 |
|---|---|
| 函数、自定义工具 | 直接调用允许省略 `caller`、写 `null` 或只写 `{"type":"direct"}`。程序调用保留准确的程序 ID 和调用方。 |
| 仅函数 | `name`、`namespace` 若非空值须与原调用一致。允许 `id: null`。保留省略、`null` 或合法的 `status`，包括 `completed`、`in_progress` 和 `incomplete`。 |

全局函数可显式写 `namespace: ""`。程序子函数的 Responses 续答只允许省略状态、写 `null` 或 `completed`。
直接调用和单独追加会话可以保存其他合法状态。不能用未完成的条目恢复程序执行。

回填应用拒绝或工具错误时，结果仍须符合原声明。示例中的 `{"error":"denied"}` 需要能表达此对象的
`output_schema`。保留结果字符串的原始空白。助手核对结果及调用归属，状态字段须另与可信原件比对，
不能据此推断执行或业务成功。没有明确调用 ID 或引用已有条目时，
按[隐式目标与原件](#省略调用-id-时如何查回)核对。

下例适用于只有工具结果的续答，首次请求无继承历史，第二次写入带 `previous_response_id`，
尚未收到第二个响应 ID。传入第二次实际发送的正文 `submitted`，使用第二次的键与原选择器。
`capabilities` 来自同一入口的 `GET /v1/capabilities`。

```python
from tools.serve_responses.stream_client import (
    verified_response_tool_submission, recover_stored_response,
)

checked = verified_response_tool_submission(
    reply, {call_id: result_text}, submitted,
    request=original_request, response_id=saved_id,
)
answer = recover_stored_response(
    client, checked, key=key, capabilities=capabilities, beta=was_beta,
)
```

```js
import {verifiedResponseToolSubmission, recoverStoredResponse}
  from './tools/serve_responses/stream_client.mjs';

const checked = verifiedResponseToolSubmission(
  reply, new Map([[callId, resultText]]), submitted,
  {request: originalRequest, responseId: savedId},
);
const answer = await recoverStoredResponse(client, checked, {
  key, capabilities, beta: wasBeta,
});
```

核对函数只在本地检查结果集合、内容、程序归属与父对象，返回保留提交顺序的副本。
其余生成参数、路径、身份、已确认的调用 ID 和执行结果需有可信记录。已获得第二个响应 ID 时，
直接用副本按[原 ID 读取或续读](#responses-的-beta-恢复与断点续读)。查回结果未知、键冲突、
调用不符或业务答案错误时保留现场，不重新写入。收到排队状态时保留 ID 等待后续读取。

原写为会话追加时，传入仅含 `items` 的实际正文和原路径中的 `conversation_id` 或 `conversationId`。
第一轮请求和响应须属于该会话。请求中的 `conversation` 只能是字符串或只含 `id` 的对象。
沿用上节的可信历史、异步确认集合和读取选项。
将副本交给原路径的 `recover_stored_write` 或 `recoverStoredWrite`。确认追加只说明这些条目已收录。
混合消息、表外字段或不属于组装助手的其他工具结果须另行对账。见[六版 SDK 对照](evidence/serve-tool-followup-recovery-20261221/README.md)。

### 省略调用 ID 时如何查回

新请求建议明确写出 `call_id`。追回已发送的原件时，若函数结果省略它或写了 `null`，
用[独立包 `0d3163fc5e17`](evidence/serve-implicit-tool-targets-20261222/README.md)和应用独立保存的记录。
为上面的核对助手传入 Python 的 `submission_targets` 或 Node 的 `submissionTargets`。
下列字段两端同名，仅供本地核对，不能放进请求体。

| 字段 | 来源和顺序 |
|---|---|
| `call_ids` | 必填。按实际提交顺序列出全部函数和自定义工具结果的调用 ID。取自首次发送前的执行记录，跳过 MCP 审批。 |
| `stored_items` | 引用已有条目或带非空条目 ID 时，另交同一所有者先前保留的完整原件。按条目 ID 对应，使用与目标一致的公开视图。 |
| `resolved_items` | 可变会话有隐式目标或引用时必填。按提交顺序提供此操作实际收录的全部函数和自定义结果。不得用本地结果、旧页或新构造的条目替代。 |

* **指定父响应**。对 `previous_response_id` 先核对再按 ID 或原键读取。其他分支写入的结果不改变这个父响应。
* **追加到会话**。先核对原身份、键、路径和完整正文，原样执行仅查询。引用已有条目时查回助手也要传
  `stored_tool_items` 或 `storedToolItems`。用回执中经核对的 `data` 比对实际目标，成功后才确认写入。
* **以会话续答**。先查回续答，核实响应 ID 和会话。按原选择器读取该响应[完整的输入页](#提交历史游标前的检查)，
  独立核对本轮范围后再比对结果。自定义结果在输入页有状态，在追加回执无状态。无法确认来源时保留未决状态。

例如，原写是一次只含新工具结果的会话追加，`receipt` 为上述仅查询返回的回执，
`ordered_ids` 是发送前保存的调用 ID 列表，`history` 是第一轮调用前的完整历史。

```python
checked = verified_response_tool_submission(
    reply, results, submitted, request=original_request, response_id=saved_id,
    conversation_id=conversation_id, tool_history=history,
    submission_targets={"call_ids": ordered_ids, "resolved_items": receipt["data"]},
)
```

```js
const checked = verifiedResponseToolSubmission(reply, results, submitted, {
  request: originalRequest, responseId: savedId, conversationId, toolHistory: history,
  submissionTargets: {call_ids: orderedIds, resolved_items: receipt.data},
});
```

挂起集合包含尚未回填的异步调用。逐条按直接调用或所属程序、可选名称与命名空间筛选。
只有当时恰好剩一个候选且与原记录一致才接受。多个同名候选不能靠结果值、后续条目或返回顺序消歧。
第一轮有父对象时须提供对应的完整 `inherited`，即使该轮只写了指令。
单独的 `instructions: null` 无法证明该轮没有上文。
结果条目 ID 不能与前序或父输出重复。调用 ID 与条目 ID 分开核对。遇到未解析的历史、密封内容或缺少可核对的目标时保留原件。
助手不验证历史来源、执行权限或业务成功，不重写正文或重新派发。

### 从续答输入页确认实际回填

适用于已知续答 ID、已完成父响应后的函数、自定义结果或 MCP 审批。
从[工具续答独立包](#工具续答独立包)或[同版源码](evidence/serve-fixed-parent-inputs-20261222/README.md)取得
`tools/serve_responses` 下的 `tool_input_recovery`、`stream_client` 和 `write_client`。
使用固定账号、原地址和可信传输。若还没有续答 ID，改用[从原操作键核对续答输入](#从原操作键核对续答输入)。

普通与 beta 入口、已知 ID 与原键查回都使用[同一份项目配置](evidence/serve-followup-project-20261222/README.md)。
实际发出操作前就要用原服务地址、原静态密钥、项目、组织及默认头构造客户端。
操作中更改应用默认头或环境变量不能切换查回的项目。保留专用传输，不要更改代理、钩子或底层凭据。
Python 检出共享 HTTP 默认头变化后停止，任何未收齐输入的回答都不要交付。
恢复原身份和传输设置后，从已知 ID 或原键重新核对，不重发工具结果。
回退旧客户端时，应让客户端及其运行环境在整个核对期间保持不变。

* `before` 为第二次写入前独立保存的完整快照。可变会话用 `{"conversation": conversation_id, "items": rows}`。
  以固定父响应续答时改用 `{"previous_response_id": parent_id, "items": rows}`。
  两种选择器只能使用一个。固定父响应必须已存储，禁止用同父其他分支的结果补足缺项。
  条目按从旧到新的顺序，含父轮全部输入与父输出，采用 Responses 输入列表默认公开视图。
  会话页可能少了自定义结果的状态。不得补猜，缺少原件时暂停。
* `tool_history` 或 `toolHistory` 属于父轮调用前的历史。父轮本身若从会话或其他响应接续，
  `inherited` 仍按父轮的原选择器核对。普通首轮没有继承或引用时，可省略此参数。
  继承条目也用已确认的输入列表默认视图，保留其 ID、可见消息、工具声明、参数与结果原文。
  父轮自己的函数结果若省略 `call_id` 或传 null，仍保留其原请求。助手按该位置之前的调用、
  已回填结果、程序归属和可选名称与命名空间核对唯一目标。后来的结果不能用于消除早先的歧义。
  按实际提交顺序保存 `call_ids`。程序子调用省略调用 ID 时，查回校验副本按这份记录对照，
  交付前仍用原提交核对唯一候选和实际回填。
  已存 ID 的完整结果与纯引用都要另传 `stored_items`。助手只用本次纯引用对应的原件解析引用。
  不要传 `resolved_items`，助手会从该响应的实际输入中读取。
* Python 的 `results` 是字典，Node 用 `Map`。传入第二次已提交的完整正文、原 beta 选择与原响应 ID。
* 同轮含审批时，另传 Python 的 `mcp_decisions=reviewed` 或 Node 的 `mcpDecisions: reviewed`。
  `reviewed` 来自[独立审阅记录](#审批与函数结果同轮回填)。保留批准或拒绝、提案原文和实际理由。
  只把函数及自定义结果的调用 ID 按提交先后写入 `call_ids`，跳过决定。
  缓存预热可以正常完成而不执行审批。每个本轮决定都必须有对应的终态回执才能交付。
  只有审批时用空结果字典或空 Map，`call_ids` 为空数组，不提供 `stored_items`。

```python
from tools.serve_responses.tool_input_recovery import read_tool_followup

answer = read_tool_followup(
    client, parent, results, submitted, request=original_request,
    response_id=parent_id, followup_id=followup_id, before=before,
    tool_history=history, submission_targets={"call_ids": ordered_ids},
    beta=was_beta,
)
```

```js
import {readToolFollowup} from './tools/serve_responses/tool_input_recovery.mjs';

const answer = await readToolFollowup(client, parent, results, submitted, {
  request: originalRequest, responseId: parentId, followupId, before,
  toolHistory: history, submissionTargets: {call_ids: orderedIds}, beta: wasBeta,
});
```

Python 异步入口是 `read_tool_followup_async`。先发一次响应 GET，完成后按升序读输入页。
默认 `limit=100`，`max_pages` 或 `maxPages` 默认 41，总计最多 4,096 条。
页数预算不足时不会发送。遗漏、重复、换绑、并发写入改变快照或第二页断线时均不交出回答。
保留原始操作和上次确认的位置。显式重读会重新核对响应和全部输入页，不会续写或重新派发。
应用确认业务值后再提交进度。[混合结果与审批](evidence/serve-confirmed-mcp-inputs-20261222/README.md)
依赖包含原生混合输入修复的服务。客户端可用工具续答包或同版源码。

### 核实两轮注册提示

使用[工具续答包](#工具续答独立包)从 `a2940138d61d` 起，父轮和续答用到注册提示时，
分别保留当时选中的 `prompt.version` 资源（含 `id`、`version`、`definition.variables` 和 `definition.request`）。
只给使用注册提示的轮次传对应原件。即使两轮使用相同提示 ID，也可能选中了不同版本。
不要用当前默认版本替代，也不要把版本记录加进发往服务的请求体。

沿用[实际回填核对](#从续答输入页确认实际回填)的证明参数，在首读、按 ID、原键只查与续读时传入同一组记录。
两轮都使用注册提示时，可按下面的方式扩充已有的 `proof`。

```python
proof = dict(proof, parent_prompt_version=parent_version,
             followup_prompt_version=followup_version)
answer = read_tool_followup(client, parent, results, submitted, **proof,
                            followup_id=followup_id)
```

```js
const saved = {...proof, parentPromptVersion: parentVersion, followupPromptVersion: followupVersion};
const answer = await readToolFollowup(client, parent, results, submitted, {...saved, followupId});
```

应用的 `before.items` 需包含父轮已展开的模板消息。续答模板消息由助手放在原前序和本次回填之间核对，
也占分页预算。不能自行往 `submitted.input` 再加一份。模板变量只展开一次。
助手核对[概率设置和版本](#查回生成结果的概率)及原输入页，不能据此授权执行工具。

从十文件包 `602b8c89c7de` 起，还可[核对模板内的客户端工具声明](evidence/serve-prompt-declarations-20261223/README.md)。
父轮省略 `tools` 时保留注册版的默认列表。请求显式给出的列表会整个替换默认值，`[]` 会清空默认列表。
输入里的 `additional_tools` 按原位置追加或覆盖同名工具，角色须为 `developer`。父轮的追加声明也要保留在
`before.items` 原位。续答模板里的声明由助手核对，不能事后换掉原调用的参数类型和结果格式。
保留应用独立核实的版本、执行记录和批准决定。回包中的工具列表不能替代它们。
续答如果再次调用工具，按更新后的声明核对新类型与参数。回包不能改写初始工具列表、
工具选择、并行开关或次数上限。请求中显式给出的值仍优先。只读单轮时，
[八文件包 `a18ea7c067f1`](evidence/serve-registered-call-reader-20261223/README.md)也支持传入
`prompt_version` 或 `promptVersion`。请保留完整定义，包括空的变量类型表。旧的概率记录无法证明工具目录为空。
断点同时绑定原版工具设置和追加声明。已有任务保留签发包。冲突时，在新版按已知 ID 与原件从头核实，勿重发工具。
回退 `a2940138d61d` 时仅使用[旧版已核对的模板消息和设置](evidence/serve-followup-prompt-20261223/README.md)。

### 核对注册提示中的搜索历史

[十文件包 `59d54384b840`](evidence/serve-prompt-search-package-20261223/README.md)核实两轮工具回填。
单轮可用[八文件包 `6fb2259dab75`](evidence/serve-registered-search-reader-20261223/README.md)。
沿用[两轮的版本原件](#核实两轮注册提示)，保留搜索参数、声明及父轮输入页中的条目顺序。
模板顶层的 `tools` 可含一项 `tool_search`，注册版的 `input` 可含已配对的
`tool_search_call` 和 `tool_search_output`。无需重新搜索。

* 历史条目省略 `execution` 时按 `client`，显式 `null` 无效。客户端的结果须有原调用 ID。
  服务端用 `server`，调用 ID 省略或为空，结果按发起顺序配对。顶层搜索配置省略执行方式时为 `server`。
* 历史状态省略或为 `null` 时按 `completed`。`in_progress` 不结算，`incomplete` 结算但不启用工具。
  完成结果里的客户端工具只影响后续调用。旧结果仍按原调用的参数与结果格式核实。
* 断点绑定查询和结果。变更、缺失或错页时用原件核对已知响应 ID，保留签发包，不重做工具。
  回退 `602b8c89c7de` 或 `a18ea7c067f1` 时，含模板搜索的任务保留新版。
  遇到 MCP 时还需[保管公开声明和审批](#核对注册提示中的-mcp-目录)。
  [回放和范围](evidence/serve-prompt-search-20261223/README.md)

[当前三包](#核对程序和多代理历史)还可核对[分段搜索](evidence/serve-split-search-20261223/README.md)。
模板内直接写入的搜索仍须在登记时配完。单轮请求和工具续答的父请求还可在模板中引用已保存的搜索调用，
在本次输入交回结果或引用结果原件。也可在模板中引用结果，结清已经核实的继承调用。

* 例如模板以 `{"type":"item_reference","id":"find"}` 结尾。调用时在
  `tool_history.referenced_items` 或 `toolHistory.referenced_items` 中提供原调用，保留 ID、参数、状态、执行方式和调用 ID。
  若其 `call_id` 为 `query`，本次 `input` 可包含 `{"type":"tool_search_output","call_id":"query","tools":[]}`。
  空目录只结清搜索。使用结果引用时也要独立保存该原件。
* 继承记录须绑定原会话或上轮 ID。有调用 ID 的旧继承记录可省略客户端执行方式。
  每份目录最多包含一个搜索配置。函数和自定义工具在同一命名空间内不能重名，进度结果也适用。
  不同目录中已完成的结果依次生效，可替换先前的声明。追加目录 `additional_tools` 只接受开发者角色。
  同批结果按调用 ID 和类型结算一次，给出名称或命名空间时须与原调用一致。
* 等待搜索期间可以追加普通用户消息。开发者消息会要求结清批次。同批同步调用也要有结果，异步调用可稍后结算。
  工具专用续答的正文仍只回填已核实的工具结果。
* 继续用原版模板、原始输入、历史快照和签发包恢复。退回上一组三包时，跨段搜索的任务保留新版。

### 核对注册提示中已完成的调用

两轮分别保留[注册版原件](#核实两轮注册提示)和提交前的完整历史。
用[十文件包 `17d67b7f78f9`](evidence/serve-prompt-results-package-20261223/README.md)核对续答，
单轮用[八文件包 `2db4170d4e49`](evidence/serve-registered-result-reader-20261223/README.md)。
保留模板中的 `function_call`、`custom_tool_call` 与对应的 `*_output`，
其中已结算的直接调用不再交给业务执行。

* 参数和自定义输入按原文保留，包括当时被拒绝的文本。字符串结果按调用发生时已知的输出合同核实。
  后续同名声明不改变旧合同。同步调用先收齐结果，再追加开发者消息或新声明。
  需要跨过这些条目时，核对原声明、响应、前序和存储页均已标明异步。不要事后改写标记。
  已完成的客户端搜索与普通调用不得复用调用号，服务端搜索仍按顺序配对。
* 显式目标逐个配对。函数结果省略或传空 `call_id` 时，按原位置、名称、命名空间和调用方核对，
  包括继承的未决函数。无法唯一确定或需要靠另一份模板补齐的任务先暂停。
  不把补出的 ID 写回请求。检查点区分省略、空值与显式目标。
* 自定义调用及结果的原输入不带 `status`，已完成的输入页有 `status: "completed"`。
  恢复时逐页核实，拒绝新调用复用原调用号或条目 ID。分页正文解码或条目格式错误在续答入口报告
  `ResponseStreamProtocolError`，断网保留原传输错误。保留原检查点，禁止自动重做调用。
* 回退 `59d54384b840` 或 `6fb2259dab75` 时，依赖已结算调用的任务保留新版。
  条目引用见下节。未完成历史、跨来源或程序调用需要额外核实。[证据与范围](evidence/serve-prompt-results-20261223/README.md)

### 核对注册提示中的条目引用

使用[十文件包 `4d54cf9f3d9f`](evidence/serve-prompt-references-package-20261223/README.md)核对两轮，
单轮可用[八文件包 `0c51d2889ef9`](evidence/serve-registered-reference-reader-20261223/README.md)。
保留[两轮版本](#核实两轮注册提示)和**提交前在同一租户核实的原件**。只提供本轮实际引用的条目，
使用原输入列表中的完整 JSON 投影，每个 ID 一次。引用可以显式写 `type: "item_reference"`，也可以省略类型或传空类型。

| 原件来源 | Python | Node |
|---|---|---|
| 单轮或父轮，含注册版和请求输入两处引用 | `tool_history["referenced_items"]` | `toolHistory.referenced_items` |
| 仅续答注册版中的引用 | `followup_prompt_items` | `followupPromptItems` |
| 本次回填中对已有结果的引用 | `submission_targets["stored_items"]` | `submissionTargets.stored_items` |

沿用[工具续答的证明参数](#从续答输入页确认实际回填)。例如父轮沿用会话前序并引用工具声明，续答模板引用一条旧消息时，
可这样给读取器增加参数。下例中 `parent_items`、`template_items` 是各自已保存的原件列表。

```python
proof = {
    **proof,
    "tool_history": {**proof["tool_history"], "referenced_items": parent_items},
    "followup_prompt_items": template_items,
}
```

* 只给本地读取器传这些参数。不要把原件补进创建或原键查回的请求体。第一次读取和[续读](#从检查点续读工具续答)用同一份证明。
  校验期间内存中会保留模板有序条目和原件，妥善保护它们。检查点绑定原件，不能从检查点还原原文。
* 按模板位置核对消息、开发者声明、配对搜索、已结算直接调用和结果。已存消息中的 `{{}}` 保持原文。
  Python 直接保留输入页的精确小数。不要转为浮点数再核对或签发游标。
  追加声明和已完成的搜索结果还可包含[公开 MCP 目录](#核对注册提示中的-mcp-目录)、[文件检索](#核对注册提示中的文件检索)、[网页搜索](#核对注册提示中的网页搜索)、[代码解释器](#核对注册提示中的代码解释器)、[操作声明](#核对注册提示中的操作声明和程序入口)和[函数与自定义工具](#核对注册提示中的工具名称和选择)。保留原有顺序。
  引用自定义调用及结果需保留输入页中的 `status: "completed"`，与直接提交的原输入分开。
* 引用调用时须保留当时已经核实的调用和结果原件。读取器不靠新目录还原旧的私有合同。
  模板直接写出调用、仅引用结果时，仍按调用位置的可见合同检查结果。未完成、程序或跨来源调用另行核实。
* 缺少原件、页内容不符或授权未核实时，先停止自动交付。回退 `17d67b7f78f9`、`2db4170d4e49` 时，
  含模板引用的任务保留新版。旧版单轮可能漏查工具目录。已有检查点冲突时用新版按已知 ID 从头核对。
  [回放与验收边界](evidence/serve-prompt-references-20261223/README.md)

### 按条目 ID 核对已有的函数结果

已存的 `function_call_output` 含 `id`，但原请求省略了 `call_id` 或传了 `null` 时，
用[十文件包 `8fea4b740a84`](evidence/serve-result-originals-package-20261223/README.md)核对两轮。
只核对注册模板时可用[八文件包 `abdf52c7f792`](evidence/serve-registered-target-reader-20261223/README.md)。

1. 提交前按同一租户保存已核实的完整原件。例如，原提交为
   `{"type":"function_call_output","id":"res1","output":"794"}`，原件还应包含真实的
   `call_id` 和 `status`。不要把调用号写回原提交。按[上表](#核对注册提示中的条目引用)分别传入，
   本次回填的原件仍放在 `stored_items` 并与按位置保留的 `call_ids` 对照。
2. 本地先检查条目 ID、目标、原输出、状态、调用方、名称和命名空间，再核对实际输入页。
   已经绑定的结果先消耗相应调用，其他无 ID 结果仍按当时的待回答集合匹配。
   只信任独立原件。后续页、模型回显和同名候选均不能补证。客户端也无法证明自选 ID 从未使用。
   Responses 的函数结果可省略图片的 `detail`。向会话直接追加条目仍按该入口的媒体要求核对。
   已有程序子结果还需保留原调用方。签发断点和续读都使用助手返回的完整证明。
3. 原件缺失或发生冲突时保留原请求、版本及断点，停止自动交付。退回 `4d54cf9f3d9f` 和 `0c51d2889ef9`
   时，此类任务保留新版。旧断点不兼容时按已知响应 ID 在新版重新核对。[验证记录](evidence/serve-result-originals-20261223/README.md)

### 核对注册提示中的 MCP 目录

当项目查询同时需要调用客户端函数和审核 MCP 提案时，[当前续答包与项目标题包](#核对程序和多代理历史)
可以从两轮[独立保管的版本](#核实两轮注册提示)读取公开声明。[单轮读取器](evidence/serve-response-local-target-reader-20261223/README.md)也会核对声明。

* 在模板的 `tools`、开发者 `additional_tools` 或已完成的 `tool_search_output` 中保留 `server_label`、
  一个服务目标和原始策略。目标在 `server_url`、`connector_id`、`tunnel_id` 中三选一。
  例如 `{"type":"mcp","server_label":"project","server_url":"https://project.invalid/mcp","allowed_tools":["read_project_record"]}`。
  示例域名仅用于说明字段。
* 不在注册版本保存 `headers` 或 `authorization`。实时请求需要凭据时由应用在该请求中提供完整 `tools`。
  显式数组包括空数组会替换模板顶层声明。仍须保留当时的完整公开版本。原件中的空串 `authorization`、
  空对象或 `null` 的 `headers` 可原样保留。公开响应和已存输入页不应出现这些字段。
  登记时先核对原选择器与当时已生效的声明，引用和实时覆盖不能补足缺失项。
  不同目录中的同名声明按生效顺序核对，已被替换的模板默认名单不再参与审批。
  登记原件和展开引用后的历史都须满足上限。启用目录最多 128 次，生效工具最多 128 个。
  顶层搜索配置计入生效工具，展开命名空间检查声明总数时单独处理。
  初始搜索省略 `execution` 时按 `server` 计入生效目录。未完成搜索只检查本组声明，不启用工具。
  规划前先分离实时凭据，原始模板大小仍按独立保存的版本核对。
  每组工具和生效目录各不得超过 2 MiB。追加目录和已完成搜索结果累计最多 8 MiB。
  同标签替换占一次启用，累计字节仍包括旧值。顶层延迟声明须先启用，已有会话不能替代这一步。
  沿用旧目录时仍须遵守本次明确要求的审批，旧目录可能有更严格的要求。
* [提案、明确的决定和执行记录](#区分注册提示中的历史与本轮审批)各自保管。恢复时对照原目标、允许列表、调用者和输入页，
  不从回显取得权限。首次批准若须凭据，应用要随该次实时请求重新提供。查回时不推断凭据是否可用。
  按键查回仍用原提交，不展开模板，不重新发起外部调用。
* [验证范围与反例](evidence/serve-prompt-mcp-tools-20261223/README.md)采用模拟传输。
  退回上一组三包时，含注册目录的在途任务保留新版、断点签发包与原件。
  旧版 rev794 上的审批与同步函数回填仍按[原有版本边界](DELIVERY_QUEUE_2026-12-12.md#已登记版本与使用限制)分轮安排。

### 核对注册提示中的文件检索

查询项目资料时，可把文件检索、客户端函数和需审批的工具放在同一轮。
在[两轮注册版本](#核实两轮注册提示)中保存原始声明、调用顺序和各轮的 `include`。
例如，下面的声明只选已审核资料。实际请求要使用有权访问的资料库 ID。

```json
{"type":"file_search","vector_store_ids":["vs_docs"],"max_num_results":1,"filters":{"type":"eq","key":"approved","value":true},"ranking_options":{"score_threshold":0.75}}
```

* 顶层工具可以由实时 `tools` 整组替换。原件本身仍须合法。顶层比较省略 `type` 时默认为 `eq`。
  追加或发现的声明保留输入项的完整形状。开发者追加或已完成的搜索结果遇到同类声明时替换首个位置。
  引用要保留独立原件，不能补足登记时缺失的选择目标。
  直接提交的工具发现结果省略 `status` 或填 `null` 都按已完成处理，未完成结果不会激活新声明。
* 实时覆盖后再次核对选择范围。若已有完整历史，空目录不能解释检索调用。
  恢复时保留输入页小数原值。Python 读取器保留 `Decimal`，Node 续答器自动启用
  `exactFileSearch: true`。自行读取 Node 输入页时也要开启该选项，保留 `JSON.rawJSON`，
  避免用普通数字转存后把两个不同的阈值看成同一个值。
* 每项声明最多 16 个不同的资料库 ID。空数组不能产生命中。结果数上限取 1 到 50。
  `tool_choice` 直接指定文件检索或放入允许列表时，只写 `{"type":"file_search"}`，会展开到全部生效的检索声明。
* 需要查看父轮命中时在原请求指定 `file_search_call.results`。默认隐藏结果的后续输入页仍只保留查询及调用记录。
  不要把父轮可见内容复制到隐藏结果的页上。有多组声明时，整组命中须满足同一项声明的数量、分数和过滤条件。
  回显中的资料库必须与原声明一致。单条结果不带来源资料库 ID，不能单独证明来源或访问权限。
* [验证记录](evidence/serve-prompt-file-tools-20261223/README.md)覆盖标准、beta、多代理选择头、按键查回和断点续读。
  继续使用签发断点的包。恢复时不重新检索或替用户批准工具。

### 核对注册提示中的网页搜索

查询项目资料时，父轮可以同时使用网页搜索、客户端函数和需审批的工具。保留原始声明和每轮的 `include`。
下例只展示正式版工具，实际查询需换成已获准使用的域名。

```json
{"type":"web_search","external_web_access":false,"filters":{"allowed_domains":["docs.project.invalid"]},"search_context_size":"low"}
```

* 分别保留 `web_search`、`web_search_2025_08_26`、`web_search_preview` 和 `web_search_preview_2025_03_11`。
  追加声明和已完成的发现结果按具体类型替换。选择器按正式版、预览版各自展开，混合文件检索合计最多 128 项。
  实时覆盖不能修复无效登记。仅包含消息的模板也会在发起查回之前核对实时声明。
* **需要关闭外网时使用正式版并显式关闭外部访问**。预览版执行时始终采用实时访问，
  顶层 REST 声明即使传 `external_web_access: false` 也不能关闭。预览版输入项不带此字段。
* 要求来源时选 `web_search_call.action.sources`，要求图像结果时另选 `web_search_call.results`。
  保留原始查询、打开的地址和页内查找内容。来源与结果独立核对，父轮可见字段不能补进隐藏这些字段的输入页。
  来源页与图片地址必须同时符合一份有效声明。纯图片搜索的每个可见来源都应有图片。
  若只请求结果，仍会按图片来源核对页数。打开或查找只允许一页，重定向后的地址可以不同。
  [恢复和反例](evidence/serve-prompt-web-tools-20261223/README.md)覆盖按键查回、断点续读和审批。
  读取历史不会访问网页或替用户作决定。回退时保留签发断点的客户端包。

### 核对注册提示中的代码解释器

恢复项目资料查询时，按原始位置保留每轮工具清单、调用权限和容器设置。
例如，下面的声明允许直接调用，容器采用默认内存设置并关闭网络。

```json
{"type":"code_interpreter","container":{"type":"auto","memory_limit":null,"network_policy":{"type":"disabled"}},"allowed_callers":["direct"]}
```

* 使用固定容器时保留原 `cntr_` 标识符，回显和调用都要与当时生效的声明一致。
  自动配置中的 `memory_limit: null` 原样保留。只有执行端在绑定容器时应用默认值。
  登记自动容器时，同一轮的直接调用须复用同一有效 `cntr_` 标识符。下一轮可以重新分配。
  程序的解释器子调用可使用独立的自动容器，不会覆盖本轮直接调用的绑定。
  公开登记、历史及回显中不要保存执行凭据。
* 省略或显式留空 `allowed_callers` 时默认允许直接调用。仅允许 `programmatic` 的解释器不能接受直接选择。
  同时核对登记和实时选择。实时覆盖不会使错误的登记变为有效。
* 父轮若要保留日志，在原请求的 `include` 中选择 `code_interpreter_call.outputs`。
  后续输入页按该页投影核对。保留代码、容器、执行状态和审批原件，不要把可见日志填入隐藏日志的历史页。
  [读取与恢复](evidence/serve-prompt-code-tools-20261223/README.md)不启动容器，不重跑解释器。

### 核对注册提示中的操作声明和程序入口

恢复工具续答时，保留父轮和续答各自的原始工具顺序、调用权限和公开设置。
先核对登记时的声明和选择，再核对实时请求、开发者追加及已完成的工具搜索结果。
若历史中用条目 ID 引用声明，需保留对应原件。不要用回显补足缺失的权限。

| 声明 | 核对要求 |
|---|---|
| `shell` | 区分省略环境、显式 `null`、本地、自动容器和固定容器。本地技能最多 200 个，每个保留名称、描述和路径。公开登记与回显不得带执行凭据 |
| `apply_patch`、`shell` | 保留 `allowed_callers`。只允许程序调用的工具不能被直接选择。省略或显式留空时允许直接调用 |
| `local_shell`、`programmatic_tool_calling` | 只保留 `type`。程序入口与每个工具是否允许程序调用分别核对 |
| `computer`、`computer_use_preview` | 同一目录只能选择一种声明。前者只需 `type`，预览版还须保留正整数显示尺寸和环境 |

例如，允许程序调用补丁工具，需要同时保留程序入口和工具的调用权限。

```json
[{"type":"programmatic_tool_calling"},{"type":"apply_patch","allowed_callers":["programmatic"]}]
```

同一轮直接调用自动分配的 shell 容器时，后续调用必须复用同一 `cntr_` 标识符。
新程序的自动工作区按程序条目标识符核对。固定容器沿用声明中的标识符，不从本轮自动设置推断旧程序的配置。
本地环境的直接 shell 调用须遵守 `parallel_tool_calls` 与 `tool_choice`。禁止并行时最多一次，
指定本地 shell 时须有对应的直接调用。程序子调用与托管步骤不占用这一次直接调用。
[项目资料查询的查回示例](evidence/serve-prompt-action-tools-20261223/README.md)只读历史，
不执行历史命令、补丁、程序或设备动作。回退时用签发该断点的包恢复。

### 核对注册提示中的工具名称和选择

保留父轮与续答各自的提示版本、工具列表和 `tool_choice`。实时提供新工具或改成 `auto` 时，
仍要核对原登记。省略选择可用默认值，显式 `null` 会被拒绝。

例如，要从两个同名函数中指定项目资料查询，使用限定名。

```json
{
  "tools": [
    {"type":"namespace","name":"docs","description":"项目资料","tools":[{"type":"function","name":"title"}]},
    {"type":"namespace","name":"news","description":"公告","tools":[{"type":"function","name":"title"}]}
  ],
  "tool_choice":{"type":"function","name":"docs.title"}
}
```

* 同一工具类型先找全局同名声明，再找限定名，最后才用唯一的短名。这里单写 `title` 有歧义。
  在 `allowed_tools` 中用同样的写法，实际选择时避免用两个别名指向同一工具。
* 仅限程序调用的工具不能直接指定。普通未解析名称可在登记之后由请求补齐。
  在已知完整目录时，实际选择必须有唯一且允许直接调用的目标。
* 延迟声明在激活前不参加选择。开发者追加或已完成的搜索结果只替换同一命名空间内的同名工具，
  函数和自定义工具可相互替换。查回时，如果缺少实时条目引用的原件、首项压缩记录或加密推理的前缀，
  工具目录仍可能包含未显示的声明。补齐原件后按实际内容核对，不用回显推断权限。
  这不改变实际分派时对工具声明和调用权限的要求。
* 实时选择也须提供已知类型。允许列表不能为空，不能混入空项。

[恢复与反例](evidence/serve-prompt-catalog-tools-20261223/README.md)涵盖标准与 beta 查回。

### 核对原请求的工具选择

Python 与 Node 的 Responses 读取器会在查回、取消、原键重放或断点续读前检查普通请求的 `tool_choice`。调用方应保留提交时的工具目录、输入、工具结果、独立历史和原选择。父轮和续答分开核对。同一操作不要修改原件后重试。

- 可省略选择，或使用 `auto`、`none`、`required`。显式 `null` 和未知模式会被拒绝。
- 选择具体函数或自定义工具时只传 `type` 和 `name`。例如 `{"type":"function","name":"docs.read"}`。按全局名、限定名、唯一裸名依次解析，不能把 `allowed_callers`、参数 schema 等声明字段复制到选择项中。
- `allowed_tools` 的 `mode` 为 `auto` 或 `required`，`tools` 需要 1 至 128 项。重复的别名、同一服务器的整组 MCP 与具体工具重合、仅限程序调用的工具和未激活的延迟函数都不能用于直接选择。
- 已知的直接调用资格以应用保留的目录为准。缺少前文时读取器只核对能判断的条件，不用响应中的回显补授权。MCP 标签和名称各限 256 个 UTF-8 字节。显式空名单不提供候选。远端名称是否存在、注解和展开后的限制仍由服务核实。
- 整体 `required` 可以由合法的托管代理操作满足。明确的工具列表约束可调用的工具。缺少继承目录也不能免除本轮的必选要求。成功完成却没有必需调用时停止交付，明确拒答、预热与中断按各自合同处理。

[六版 SDK 对照](evidence/serve-tool-choice-recovery-20261223/README.md) · [托管操作名与容量](#核对代理操作与工具重名)

### 核对工具调用归属

普通 `function_call` 和 `custom_tool_call` 交给应用或由已有程序发起。代理操作和代理发言使用各自的条目。
这些普通调用及对应的输出项、参数事件若混入 `agent`、`role` 或 `action`，读取器停止交付。
调用名称、`call_id`、`item_id`、命名空间、`async` 和调用方在事件中可以省略。已出现的值必须与同一输出位置的调用一致。
线上 `async` 只接受布尔值。Python SDK 投影中的属性名 `async_` 不能作为另一个线上字段。
从参数中间开始续读时，后续事件省略这些字段不会清除已经观察到的值。
只查到取消结果或只收到失败、截断终态时，也核对普通调用的归属。保留未写完的参数供诊断，不能用它执行工具。

* 用读取器返回的安全游标重新查原响应。工具参数还在传输时，最后收到的事件号可能大于安全位置。
* 核对终态后再按业务记录决定是否执行。单独查回的结果没有早先的调用 ID 对照时，保留独立操作记录，不要据此重复执行。
* 回退到上一版包时，应用需自行比对归属字段及调用 ID。保留断点签发包、原件和历史记录。

[六版 SDK 对照](evidence/serve-agent-tool-replay-20261223/README.md) · [应用目录核对](#核对应用目录)

### 核对代理操作与工具重名

开启 `multi_agent.enabled` 时，先核对最终生效的工具目录。以下六个名字用于托管代理操作。

| 操作 | 保留的函数名 |
|---|---|
| 创建、查询、等待 | `multi_agent_spawn_agent`、`multi_agent_list_agents`、`multi_agent_wait_agent` |
| 发送消息、追加任务、中断 | `multi_agent_send_message`、`multi_agent_followup_task`、`multi_agent_interrupt_agent` |

保留名约束可直接调用、没有命名空间的函数。即使 `tool_choice` 为 `none` 或并发上限为零，也要避开重名。
命名空间中的同名函数、仅供程序调用的函数和未激活的延迟声明可保留。
默认选择、`auto` 和 `required` 会追加托管工具。此时全局可直接调用的自定义工具也不能重名。
模型最多接收 128 个工具，普通模式追加六个后最多再容纳 122 个，托管模式追加八个后最多再容纳 120 个。
读取器在历史足够时核对已知下限，私有 MCP 目录展开后的总数由服务核对。
服务端搜索用完本轮工具调用预算后，同一轮的后续生成不再追加托管工具。同批搜索一起结算。已有结果后再次发起搜索时，前一批结束时的目录也须合法。全局直接函数仍须避开保留名。新请求按自己的预算核对已发现的声明。
`none` 和对象选择不会追加托管工具。在[已验候选服务](evidence/serve-agent-custom-route-20261223/README.md)上，
明确选择同名的全局自定义工具或用允许列表选中它时，应用接收 `custom_tool_call`。使用原 `call_id` 回填 `custom_tool_call_output`。
收到参数增量时调用还未核验完毕。断线后用读取器给出的游标恢复，按业务记录去重，核对终态后再执行。
rev794 上新建工具请避开这些名字。
提交前请按实际调用方式选择名称。已经提交的操作应保留原件，不能改名后重放。

服务为托管代理会话与 ChatKit 另保留 `multi_agent_close_subagent` 和 `multi_agent_resume_subagent`。
普通 Responses 可使用这两个名字。读取器在本地上下文明确含有 `agent` 或 `session` 时检查附加名称。
请勿为通过检查在原请求中增删字段。应用仍要保存原配置、注册版本和工具搜索结果。

两端按历史顺序应用声明，完成的工具搜索可以改变生效目录。发现冲突时停止查回、取消或工具交付，保留已确认的断点。
[六版 SDK 对照](evidence/serve-agent-tool-names-20261223/README.md) · [原选择](#核对多代理配置和原查回选择)

### 区分封存前文和公开输入页

父轮用压缩条目或加密推理恢复了缺失前文时，应用应分别保留两份记录。

| 保存位置 | 保存内容 |
|---|---|
| `before.items` | 写入前的完整公开窗口，含父轮输出和已确认追加。保持原来顺序、ID 和隐藏字段，不插入解封后的条目 |
| `tool_history.sealed_prefix` 或 `toolHistory.sealed_prefix` | 绑定同一封装的 `encrypted_content` 与独立保留的 `items`，只含缺失前文。前文里的工具声明仍约束后续调用 |

已继承的每个压缩条目须保留与封装一致的 ID，加密推理项也要保留 ID。新提交的压缩条目没写 ID 时，按公开封装核对。
原请求中的推理密文只用于私有绑定，公开页默认仍为 `null`。服务负责认证密文。后续推理可有自己的密文，无需等于首次封装。
工具结果省略 `call_id` 时，按写入位置此前可见的待答调用核对。私有前文里的调用不参与推断。
用 `tool_followup_bindings` 或 `toolFollowupBindings` 取得续答本地绑定，随断点保留，不写入请求。
材料缺失、页面变更或归属有冲突时，保留原件暂停交付，不重做应用工具。

[六版 SDK 对照](evidence/serve-sealed-followup-20261223/README.md) · [核对应用目录](#核对应用目录)

### 核对多代理配置和原查回选择

按 ID 查回、原键只读查回、取消或续读时，请保留原请求和当时的命名选择。
Python 使用 `multi_agent=True`，Node 使用 `multiAgent: true` 发送 `OpenAI-Beta: responses_multi_agent=v1`。
另一个选项 `beta=true` 控制查询参数，两种选择可以同时使用。

| 提交时的请求体 | 查回时的处理 |
|---|---|
| 省略 `multi_agent` | 保留提交时使用的选择。有多代理历史时仍需命名选择。仅凭省略无法判断原请求头 |
| `multi_agent: null` 或 `{"enabled":false}` | 仍需命名选择。保留原值，不能删除字段 |
| `{"enabled":true}` | 需要命名选择。可指定非负整数 `max_concurrent_subagents`，包括零。禁用时指定也须合法 |

工具续答的父轮由应用在本地提供。父轮与续答的配置均会检查，查回使用续答自己的选择。
缺失命名选择或配置无效时，请核实本地记录后再查回。不要切换选择试发、重做工具或重提原请求。
原生响应可省略此项。若返回了配置，按原请求核对，不能从回包取得新权限。
Python 会读取 SDK 对象保留的额外字段。原始 JSON 中同名的 `model_extra` 键不代表 SDK 附加数据。

[六版 SDK 对照](evidence/serve-agent-configuration-20261223/README.md) · [核对应用目录](#核对应用目录)

### 核对独立保留的历史消息

使用 `tool_history`（Node 用 `toolHistory`）时，保存消息的类型、ID、角色、状态、原部件和阶段。不要自行补字段。
Python 和 Node 在交付工具结果、查回、取消和续读前检查这些材料，历史消息不进入本次 SDK 请求体。

| 资料 | 应保留的内容 |
|---|---|
| `referenced_items`、续答模板的 `followup_prompt_items` 或 `followupPromptItems` | 按 ID 取独立原件。图片保留真实来源，只有空 `image_url` 时不能作为引用原件。已核实的 `file_id` 仍可使用 |
| `inherited.items` | 同一会话或前序响应在提交之前的可信快照。输入页已隐藏图片地址时保留空值和原字段，不推断原 URL |
| `sealed_prefix.items` | 同一封存窗口的已核实前文和原封装。保留页面原有的隐藏状态，内容认证由服务完成 |

历史容器必须是原数组。原请求中的引用须有一一对应的原件，历史和压缩条目不能重号。
无模板时也要按原顺序保留等待操作及其返回，每个等待最多接收一条匹配目标的子消息。
主项和候选概率须为有限值，非零值转为双精度时不能变成零。
历史助手的标注按各自的文本核对字符位置。旧版可省略输出概率，保留的精确数值及子消息归属必须与签发断点相符。
旧会话写入按原键核实时仍按[原合同](evidence/serve-message-append-history-20261220/README.md)读取。
如旧记录含非助手阶段、越界引用或缺少来源，保留原件和未决状态，暂停用于本次推理或工具交付。

[历史消息回放](evidence/serve-retained-messages-20261223/README.md) · [核对应用目录](#核对应用目录)

### 核对实际提交的消息

从本次提交保留原始 `input`，不要从 Responses 输入页反推消息。页面可能已经补入 ID 和状态，或隐藏了图片 URL。
查回、取消、续读及交付工具调用前，两个读取器都会核对实际提交的消息。
即使父轮使用了注册提示，本次追加的消息里写的 `{{name}}` 仍然是普通文本。

* 普通请求省略 `input`、传字符串或条目数组。显式 `null` 会被拒绝。使用注册提示时，追加输入为 `null` 表示没有追加条目。
  注册提示的 MCP 审批也允许空的追加输入。正文必须是字符串或相应的部件数组。只有助手可以有非空的 `phase`。
  消息 ID 不能与其他条目重号，包括模板和追加输入之间的冲突。
  压缩条目省略 ID 时也核对封装中的公开 ID，仍由服务验证内容。含 `agent` 的助手历史需要保留 `multi_agent=True` 或 `multiAgent: true` 选择，单用 `beta` 不够。
  消息 ID、状态和类型不能用 `null` 代替省略。保留带 ID 的完整消息时也保留角色、类型、状态和原部件。
* 图片明确提供 `detail`，从 `image_url`、`file_id` 选一个真实来源。文件从 `file_data`、`file_url`、`file_id` 选一个。
  仅核对原文与来源字段，实际下载和解码由服务处理。历史助手的输出文本、拒答与输入部件不能在同一消息内混用。
* 断点续读先核对已绑定的原请求。冲突时保留原件与签发包，切勿为重试改写历史或重复执行工具。
  单独提供的引用、继承和封存材料见[独立历史消息](#核对独立保留的历史消息)。

[真实请求及 SDK 回放](evidence/serve-submitted-messages-20261223/README.md) · [核对应用目录](#核对应用目录)

### 核对模板绑定和消息原件

客户端查回前先核对每轮原有的 `prompt.version.definition`，随后才应用本次请求的覆盖值。
保存登记原件的 `api`（省略时为 Responses）、`request` 和 `variables`。
`store`、`stream`、`previous_response_id` 等本次提交选项只能留在原请求中。
即使本次覆盖了 `include`、`top_logprobs`、`parallel_tool_calls` 或 `max_tool_calls`，登记值也要合法。

* 完整登记的变量表与请求中的变量一一对应。变量只在指令、消息字符串和 `input_text.text` 中按 `{{ name }}` 展开一次。
  历史引用按原文字符位置核对，接受 `1.0` 这样的整值，拒绝分数、布尔和越界。
  字符串和文本可用于指令。图片、文件和缓存分界只用于消息。替换进来的花括号、助手输出、工具参数、历史结果和解析出的引用保留原文。
* 登记输入最多 512 条，单条展开后最多 1,024 个部件。变量的紧凑 JSON 最多 96 MiB。
  登记模板的展开部件和展开后的配置各有 192 MiB 上限。实际请求与模板合并后还须通过服务端的总量核对。
  不会下载媒体、读取文件内容或执行历史调用。缓存分界落在最后一个替换部件上，同位置的声明必须一致。
* 字符串形式的模板输入也绑定到新断点，包括空串。旧断点保留签发包与独立原件。遇到冲突时，按已知响应 ID 用原始材料从头核对，勿重做工具。
  早期只记录评分等选项的材料只能核实已保留的字段，不能证明省略的工具或变量声明。两轮续答仍需完整登记。

[模板、查回与恢复对照](evidence/serve-prompt-bindings-20261223/README.md) · [核对客户端实物](#核对应用目录)

### 核对注册提示的大小

保留每一轮独立的 `prompt.version`。注册时只计量它的 `definition`，每份最多 262,144 字节。
即使原件没有工具、工具列表为空，或稍后会用新指令覆盖原值，仍按原件核对。
父轮和续答分别计量。实时变量和展开后的指令有各自的约束，不要把两轮材料或版本外壳拼进去。
查回、取消和续读保留登记时的字段。不要在原件上补写默认值，以免把恰好达到上限的定义变成超限输入。

按紧凑 JSON 编码后的 UTF-8 字节数计算，计入引号和转义。已经转换为数字的值可能失去原来的写法，
例如 `1.0` 与 `1`。临界值请保留登记原件与原始回包。核对失败时先找回正确版本，不要删减字段或重复派发。

[单轮、取消与两轮恢复对照](evidence/serve-prompt-size-20261223/README.md) · [选择和核对三种包](#核对应用目录)

### 核对注册函数的结果与严格参数

资料查询可能在请求中更换工具列表。恢复时保留父轮与续答两个提示版本中未经修改的函数声明，
包括未被调用的工具、后续被替换的声明和本地引用。读取器先核对原件，再接收已有回填。

| 场景 | 应保留的原件与核对方式 |
|---|---|
| 函数结果 `output_schema` | 保留完整定义。允许开放对象、带类型的附加属性和布尔子规则。引用只能指向同一份定义里的有效规则。核对结果值时使用原始规则，原 JSON 字符串保持不变 |
| 显式 `strict: true` | 参数根须为对象，声明的属性都列入 `required`，对象以 `additionalProperties: false` 闭合。指向对象的本地引用也可使用 |
| 省略 `strict` 或设为 `null` | 由服务尝试推断严格参数。推断失败可继续采用非严格参数。不要自行补写 `required`，也不要用响应覆盖原定义 |
| 搜索、延迟声明或追加工具 | 发现流程在激活之前也核对非严格参数定义。后续同名覆盖不能纠正无效的原始声明 |

省略或留空严格模式时，推断中的容量错误会阻止登记。例如，字符串与数组的长度计数器上限是 2,147,483,647。
显式非严格或开放对象会跳过这次推断，进入工具发现流程仍须检查参数。
同一份定义有多个问题时，先递归收集整张图，依次处理 `properties`、`$defs`、`anyOf` 和 `items`。
收集通过后按声明顺序核对约束。重放时请保留原有字段顺序。
只有 `tool_search.parameters` 可在根位置使用布尔规则。`true` 允许任意符合请求格式的搜索参数，`false` 拒绝所有参数。
普通函数的参数和结果定义在非空时都是对象。

例如，工具返回的对象允许 `name`，禁止 `id`，其余字段须为整数。

```json
{"type":"function","name":"title","output_schema":{"type":"object","properties":{"name":true,"id":false},"additionalProperties":{"type":"integer"}}}
```

`{"name":"docs","revision":42}` 可交付，`{"id":1}` 和 `{"revision":"bad"}` 会被拒绝。
见[回填和恢复对照](evidence/serve-prompt-function-schema-20261223/README.md)。

### 核对程序和多代理历史

[单轮包 `0d81da1c825a`](evidence/serve-response-local-target-reader-20261223/README.md)、[续答包 `d5beaabde59a`](evidence/serve-response-local-target-package-20261223/README.md)和[项目标题包 `276e1c1e3023`](evidence/serve-response-local-target-title-20261223/README.md)都可核对程序、分段的多代理历史、工具搜索、[MCP 目录](#核对注册提示中的-mcp-目录)、[文件检索](#核对注册提示中的文件检索)、[网页搜索](#核对注册提示中的网页搜索)、[代码解释器](#核对注册提示中的代码解释器)、[操作声明和程序入口](#核对注册提示中的操作声明和程序入口)、[工具名称和选择](#核对注册提示中的工具名称和选择)、[函数约束](#核对注册函数的结果与严格参数)和原件引用。
例如，资料查询由程序调用函数读取文档时，续读要保留原程序、当时的函数调用、返回结果和程序输出。
读取器只交付这一轮的结果。核对过程不会执行模板中的程序。

| 材料 | 核对方法 |
|---|---|
| `program` 与 `program_output` | 保留程序 ID、调用 ID、代码、指纹和实际结果及状态。指纹由服务认证。断点续读需要原版本，不能改写代码或指纹 |
| 程序的函数、自定义工具、Shell 与补丁 | 用 `caller.caller_id` 指向父程序的 `call_id`，每个子调用的结果与其自身的 `call_id` 配对。省略函数结果目标时，必须能按原调用方、名称和命名空间唯一确定。同一程序有多个候选时保留原始材料并暂停 |
| 多代理专有历史 | rev796 可直接登记完整的调用与结果。rev794 仍用 `item_reference`。保留调用和结果各自的原件，用调用 ID 和动作配对，参与者按各自的记录核对，结果可以不带参与者。`wait_agent` 等待期间，最多保留一条来自对应下属的已结束或未完整消息，仍需对应调用结果。 |
| SDK 请求 | 多代理条目和引用设 Python `multi_agent=True` 或 Node `multiAgent: true`，保留 `OpenAI-Beta: responses_multi_agent=v1`。仅设置 `beta` 不会选中这个视图。按键查回、续读和取消沿用同一选择 |

在候选服务登记专有项时，创建模板、追加版本和调用 Responses 各自发送 `OpenAI-Beta: responses_multi_agent=v1`。
同一租户可直接读取已登记版本。模板不能保存 `multi_agent` 执行开关，Realtime 仍用原消息类型。
[已修复的原生入口与可选 nginx 配置](evidence/serve-prompt-selector-20261223/README.md)对
`POST /v1/prompts`、`POST /v1/prompts/{id}` 和 `POST /v1/prompts/{id}/versions`
保留上述选择。使用可选 nginx 时需按新版本重新生成并加载配置。
旧入口可能在创建时返回 `400 invalid_prompt`，字段为 `input[1].type`。
在 rev794 上继续使用原始输入和引用，等主备包均验收后再依赖这类模板。
仅计数时按原版本展开 `input`，保留推理设置和选择头。`/v1/responses/input_tokens` 不接收 `prompt`。
[实机记录](evidence/serve-prompt-agent-20261223/README.md)包括删除模板后的原响应和输入页。
单轮和工具续答的父请求支持[跨段配对](evidence/serve-split-agent-20261223/README.md)。
例如模板末尾调用 `wait_agent` 等待 `root/reader`，本次输入可依次提交该子代理的消息和同一 `call_id` 的结果。
给定等待最多接收一条匹配的子消息。调用、消息和结果保留各自原先的位置。即使展开顺序相同，移动条目后也不能沿用旧断点。
显式 `input: null` 和省略输入都不追加条目，恢复时保留原来的写法。空参与者名不能代替根代理。
仅回填工具结果的续答仍需在模板内结清代理调用。
混合批次中，终态 MCP 的条目 ID 与代理调用 ID 不能重名。省略函数结果的目标时须能在该位置唯一确定调用，并与父轮留存的原页相符。
已提交的请求保留原文、版本和响应 ID，避免重复创建。退回上版客户端时将这些任务留在新包上。

单轮和父轮的原件放在 `tool_history.referenced_items` / `toolHistory.referenced_items`，续答模板的原件单独给
`followup_prompt_items` / `followupPromptItems`。已保存的程序身份不能授权新调用，继续回填仍需保留原始派发材料。
[原生路径和回放](evidence/serve-registered-program-20261223/README.md)列出实际使用的项目记录和模拟范围。

### 区分注册提示中的历史与本轮审批

以下约束从[单轮包 `fb3cb6b9601a`](evidence/serve-registered-mcp-reader-20261223/README.md)、[续答包 `43cede30edf2`](evidence/serve-registered-mcp-package-20261223/README.md)与[项目标题包 `0e4bbe289af5`](evidence/serve-mcp-project-title-20261223/README.md)起支持。当前版本见[程序和多代理历史](#核对程序和多代理历史)。
例如，昨天批准的文档查询出现在模板历史中，今天要查另一份文档时，应用仍需核对今天的提案并单独决定。
保留每轮实际选中的模板版本，按原顺序核对工具目录、提案、决定、调用及失败信息。
对条目引用，另存原件到 `tool_history.referenced_items` 或 `toolHistory.referenced_items`。不可用待核对的输入页补写原件。

| 操作 | Python / Node 应用提供的材料 |
|---|---|
| 单轮读取、续读或取消 | 对模板中本轮生效的审批决定，用 `mcp_approval_requests` / `mcpApprovalRequests` 提供独立留存的提案。最后一次有效压缩之前的决定只作历史核对 |
| 工具续答中核实父轮 | 用 `parent_mcp_approval_requests` / `parentMcpApprovalRequests` 单独核对父轮生效的决定。这份材料留在本地 |
| 工具续答中核实当前提交 | 按待审批提案和 `mcp_decisions` / `mcpDecisions` 核对实际提交。模板额外引入的生效决定不在原提交中，读取器会拒绝 |

字符串、空数组和省略输入的完整模板也要隔离旧决定。保留压缩前的提案以及未结束调用可见的名称、目标和参数片段。
失败历史可省略输出或错误。显式 `null` 会参与核对。登记时使用错误对象，读取旧 SDK 页面时可核对序列化错误字符串。
即使传过 `previous_response_id`，旧决定也不能证明本轮获批。调用标识冲突、提案被改写或断点不匹配时停止交付，
保留原件再核实。历史核对不会重做调用或发送审批。[原生边界与回放](evidence/serve-registered-mcp-20261223/README.md)列出了覆盖的路径。

### 读取注册提示中已结算的客户端动作

以下历史从[单轮包 `502f743160ef`](evidence/serve-registered-action-reader-20261223/README.md)、[续答包 `7d7fa2a30598`](evidence/serve-registered-action-package-20261223/README.md)与[项目标题包 `19ec7f7f64ee`](evidence/serve-action-project-title-20261223/README.md)起支持。当前版本见[程序和多代理历史](#核对程序和多代理历史)。
保留每一轮注册版本中原有的调用、结果、条目引用和顺序。在同一段模板历史内配对调用和结果，
避免把过去的结果交给本轮正等待的工具。核对历史时无需启动命令、应用补丁或操作桌面。

| 已结算历史 | 应用需要保留的原件 |
|---|---|
| `shell_call` 和 `shell_call_output` | 按 `call_id` 配对，保留命令、本地环境的 `skills`、执行限制与输出。不要在直接提交的输出成员上添加 `created_by`。`incomplete` 仍按原状态核对 |
| `local_shell_call` 和 `local_shell_call_output` | 调用与结果各有独立条目 ID。旧式结果省略 `call_id` 时，可用调用的 `call_id` 作结果 ID。已有结果使用其他 ID 时，另提供含目标的原件 |
| `apply_patch_call` 和 `apply_patch_call_output` | 保留原操作和结果。`failed` 表示补丁操作失败，已有结果，不能自动重试 |
| `computer_call` 和 `computer_call_output` | 保留原动作、截图来源和逐项确认。公开页可能隐藏部分内容，不能据此补写确认 |

本地 Shell 原件在单轮或父轮放入 `tool_history.referenced_items` 或 `toolHistory.referenced_items`，续答模板用 `followup_prompt_items` 或 `followupPromptItems`。
除已省略的目标外，结果 ID、输出及其他字段必须与独立原件一致。不可从当前核对的页面补原件。

出现错配、重复、缺项或页面冲突时，保留断点并暂停交付。旧版无法读取这类历史，回退时保留可用的新包。
[核对依据与模拟回放](evidence/serve-registered-actions-20261223/README.md)涵盖 SDK 客户端。文件有效性与执行权限仍由服务核实。

### 保留注册提示中的推理与压缩历史

以下行为从[八文件包 `220fb8f1688c`](evidence/serve-history-reader-20261223/README.md)和[十文件包 `0fa4d56f1792`](evidence/serve-history-package-20261223/README.md)起支持。当前版本见[程序和多代理历史](#核对程序和多代理历史)。
当注册版本的 `definition.request.input` 同时有消息、推理记录、压缩条目或已结算的工具时，按提交顺序保留全部原件。
[两轮提示](#核实两轮注册提示)分别保存。拿到响应后再从公开字段拼装历史会丢掉原件和投影之间的区别。

| 情况 | 应用应保留什么 |
|---|---|
| `reasoning` | 保留 ID、摘要数组及原有字段。摘要和推理文本里的花括号保持字面值。输入页可能隐藏 `encrypted_content` |
| `compaction` | 原封保留压缩条目。未提供 ID 时，按公开封装中的标识核对。内容认证由服务端执行 |
| 第一项就是压缩条目 | 按原会话或上一响应合并公开历史。若合并后仍以压缩条目开头，单轮和续答都要另存[封存前文](#区分封存前文和公开输入页)。不要重复拼接公开条目 |
| 文件搜索、网页搜索、代码解释器 | 保留原 ID、状态、查询或代码及原有字段。只核对历史，避免重新执行。输入页会隐藏部分结果 |
| 并行工具调用 | 同步工具尚未全部返回时，收到首个结果或用户插话后，不要再插入推理条目。未知类型会在查询和取消前报错，保留原版本供核查 |
| `item_reference` | 按 ID 保留对应的原始条目。续答模板与请求正文引用分开保存。不能从待验证的页面反推原件 |

出现目标、声明、条目次序、引用或分页内容冲突时，保留原请求和断点，暂停工具执行和结果交付。
[组合验证](evidence/serve-registered-history-20261223/README.md)覆盖按原键只查、按 ID 查询、续流和取消前核对。
回退到 `17aa71981337` 和 `0e3ad72b8f81` 时，混合历史任务保留新版。旧断点保留签发包，若不能接续，凭已知 ID 和原件重新核对。

### 核对注册提示的缓存、压缩与访问设置

从单轮[八文件包 `0e3ad72b8f81`](evidence/serve-selection-reader-20261223/README.md)和工具续答[十文件包 `17aa71981337`](evidence/serve-selection-package-20261223/README.md)起支持此项。当前包见[推理与压缩历史](#保留注册提示中的推理与压缩历史)。
按每一轮当时选中的注册版本[保留原件](#核实两轮注册提示)，连同原始请求交给读取器。
请求中显式给出的字段会整体替换同名模板字段。保留省略、空值和空对象的区别。

| 字段 | 读取和恢复时如何处理 |
|---|---|
| `prompt_cache_key` | 最多 512 个字符，空字符串和未提供键有区别。请求给 `null` 可清除继承的键 |
| `prompt_cache_retention` | `in-memory` 和 `in_memory` 等价，`24h` 单独核对。不要把它和 `prompt_cache_options.ttl` 混用 |
| `context_management` | 至多一条 `compaction` 规则。阈值可省略、为 `null` 或 1 至 2147483647 的整数。读取器核对原件和断点，服务不回显阈值。是否发生压缩要查实际输出 |
| `access_programs` | 空对象使用服务的默认选择，显式选择需要与回包一致。普通默认值可回显为 `null`。本地读取器核对实际选择与适用的策略记录，不授予权限 |

仅含 ID 和状态的进度通知仍可续读。进度已给出访问选择时，还须保留同一快照的 `tool_choice`，以便将两者一起绑定到断点。
缺少创建时间的回包只要仍含存储或计量字段，也要核对上述设置。
断点恢复遇到设置变化，保留现场并用原始请求、所选版本和原响应 ID 核对。旧断点保留签发包。
若已发出取消，先查终态，不重复提交。回退到 `533495eee7e9` 和 `89a99d0368cd` 时，这些任务保留新版。
[21 个可注册字段的核对入口及验证结果](evidence/serve-registered-selection-20261223/README.md)同时列出混合输入历史的待核实范围。

### 核对注册提示的审核与预热

从单轮[八文件包 `89a99d0368cd`](evidence/serve-policy-reader-20261223/README.md)和工具续答[十文件包 `533495eee7e9`](evidence/serve-policy-package-20261223/README.md)起支持此项。当前包见[推理与压缩历史](#保留注册提示中的推理与压缩历史)。
保留每一轮的请求和当时选中的完整注册版本。首读、按 ID 或原键查回、续读和取消时沿用
[原件](#核实两轮注册提示)。只提供模板 ID 无法核实具体的审核策略。

| 原任务 | 交付前的判断 |
|---|---|
| 继承 `moderation` | 正常完成或因额度中断时，核对 `moderation` 和 `q4t_moderation_usage`。报告与计量缺一不可。取消或失败可能早于审核 |
| 只评分或拦截 | `score` 允许在报告中记录命中或评分失败，应用仍能读取原回答。`block` 触发拦截时不能交付普通回答 |
| 请求另给审核配置 | 整体替换该字段，省略的方向按评分处理。`moderation: null` 关闭审核，此时若出现审核回执则停止交付 |
| 缓存预热 | `prewarm` 从原件核实，服务仅公开模式、保留时间和可选的比较响应 ID。预热不能交付普通回答，产生输出 token 也会拒绝。显式提供空的 `prompt_cache_options` 可覆盖模板预热 |

模板和请求都省略缓存设置时，完整版本按默认的 `implicit` 和 `30m` 核对，不应出现比较 ID。
早期快照可能同时省略缓存设置与保留期，此时只能依据保留的原件判断预热。

遇到回执冲突时保留原记录，不重复执行工具。若已发出取消，凭原 ID 核对最终状态。旧断点保留签发包，
不兼容时用原 ID 和原件重查。回退到 `8c17cba27ca9` 与 `7f980d9102b4` 时，涉及审核与预热的任务保留新版。
[六份原机回包与六版 SDK 对照](evidence/serve-registered-moderation-20261223/README.md)分别覆盖真实记录及组合反例。

### 核对注册提示的生成设置

从单轮[八文件包 `7f980d9102b4`](evidence/serve-generation-reader-20261223/README.md)和工具续答[十文件包 `8c17cba27ca9`](evidence/serve-generation-package-20261223/README.md)起支持此项。当前包见[推理与压缩历史](#保留注册提示中的推理与压缩历史)。
保留原始请求和当时实际选中的 `prompt.version`，包括 `definition.variables` 与 `definition.request`。
按 ID、原键、流式续读及取消时用同一份 `prompt_version` 或 `promptVersion`。续答[逐轮保留原件](#核实两轮注册提示)。
不要把展开值写回原请求。模板选择的模型和部署别名是否可用仍由服务端决定。

| 情况 | 读取器如何核对 |
|---|---|
| 请求没有指定该字段 | 按所选版本核对模型、温度、top_p、输出上限、截断、推理设置和指令。只有完整定义能证明模板也省略了某项 |
| 请求提供了字段 | 整体替换。例如只给推理强度时，其他推理选项按原生默认值核对 |
| 显式空值 | 模型不能为 `null`。温度与 top_p 的 `null` 取 1，指令为 `null` 与空串不同。未指定有效上限时，额度由部署和客户端配额决定 |
| 模板指令有变量 | 按原绑定的字符串或 `input_text` 只展开一次。替换值中的花括号保持原文，显式请求里的指令也按原文核对 |
| 推理设置 | 上下文 `auto` 按 `all_turns` 核对。旧 `generate_summary` 对应 `summary`，两者冲突时拒绝 |

发现不符时不交付工具结果，也不推进已有断点。若取消请求已发出，先按原 ID 核实最终状态，避免重复操作。
回退到 `45ceaf76d80a` 和 `552b9b9ff606` 时，这些任务保留新版。旧断点仍需签发包，遇到不兼容时凭原 ID 与原件重新核对。
[六版 SDK 对照](evidence/serve-registered-generation-20261223/README.md)使用进程内模拟传输，设备登记未变。

### 核对继承的输出格式

从[八文件读取器 `552b9b9ff606`](evidence/serve-registered-text-reader-20261223/README.md)，
及[十文件续答包 `45ceaf76d80a`](evidence/serve-registered-text-package-20261223/README.md)起支持此项。当前包见[推理与压缩历史](#保留注册提示中的推理与压缩历史)。
保留本次实际选中的 `prompt.version` 原件。单轮用 `prompt_version` 或 `promptVersion`，
续答随[两轮证明](#核实两轮注册提示)提供。没有完整版本时不能从回显推断输出约束。

| 请求里的 `text` | 核对依据 |
|---|---|
| 省略 | 继承注册版的格式与详细程度。完整定义也未设置时，原生默认为普通文本、`medium` |
| 提供对象 | 整体覆盖。例如只写 `verbosity` 时，模板的 JSON Schema 不再生效 |
| 非对象（含 `null`）或 `format` 为 `null` | 请求无效，不启动查回或取消 |

客户端始终核对注册版的字段结构。请求整体覆盖后，只解析生效格式里的引用。

生成、按原键查回、GET 和续读使用同一份原提交。不要把模板值补写进请求。
核实声明、返回格式和最终答案，拒答不得转成空对象。断点只保留约束摘要。
回退到 `abdf52c7f792` 与 `8fea4b740a84` 时，依赖模板格式的任务保留新版。
已有检查点保留签发包，升级后发生冲突时用原响应 ID 和当时的输入重新核对，避免重复调用工具。
[实测范围](evidence/serve-verified-project-title-20261223/README.md)

### 从检查点续读工具续答

适用于已存储的流式续答。用[十文件包](#工具续答独立包)或同版源码。
保留[父轮和原提交证明](#从续答输入页确认实际回填)。下文的 `proof` 包含父轮的
`request`、`response_id`、`before`、`submission_targets` 和适用的历史、审批、追加回执。
Node 使用对应的驼峰名称。另存原选择器。普通和 beta、是否带多代理头分别通过
`beta` 和 `multi_agent`（Node 用 `multiAgent`）传入，默认均关闭。按 ID、按原键、续读和各页均沿用这些选择。

首读前用 `tool_input_recovery` 的 `tool_followup_bindings(parent, results, submitted, **proof)`
或 `await toolFollowupBindings(parent, results, submitted, proof)` 取得 `bindings`。
这里不传续答 ID 和写入键。使用注册提示时将[两轮记录](#核实两轮注册提示)放在 `proof` 里。
把原提交、空的 `ResponseStreamCursor` 和这份本地记录交给 `stream_client`。
Python 使用 `read_response_terminal(events, request=submitted, cursor=cursor, **bindings)`，
Node 使用 `await readResponseTerminal(events, {request: submitted, cursor, ...bindings})`。
即使首读正常完成，仍需按 ID 核对实际输入才能确认回填。

断线后只保存已核实响应 ID 和连续事件的未完成游标。Python 调用
`cursor.checkpoint(key=checkpoint_key, scope=checkpoint_scope)`，Node 调用
`cursor.checkpoint({key: checkpointKey, scope: checkpointScope})`。使用应用独立保管的至少 32 字节随机密钥，
将作用域绑定到原租户、工作流与选择器。密钥留在本地。保存返回的 `checkpoint`、原件和原配置。

```python
from tools.serve_responses.tool_input_recovery import resume_tool_followup

reply = resume_tool_followup(
    client, parent, results, submitted, **proof, followup_id=followup_id,
    checkpoint=checkpoint, checkpoint_key=checkpoint_key, checkpoint_scope=checkpoint_scope,
)
```

```js
import {resumeToolFollowup} from './tools/serve_responses/tool_input_recovery.mjs';

const reply = await resumeToolFollowup(client, parent, results, submitted, {
  ...proof, followupId, checkpoint, checkpointKey, checkpointScope,
});
```

Python 异步使用 `read_response_terminal_async` 和 `resume_tool_followup_async`。
[恢复助手](evidence/serve-followup-resume-20261223/README.md)只读一次剩余事件，等流正常结束后核实全部输入页。
断线或冲突时不提交应用进度。排除原因后可用原检查点显式重读。缺少匹配的检查点时，
用原 ID 从头核对。不要改造旧检查点、重新创建或重复执行工具。
结构化文字用 `response_structured_text(reply, request=submitted, response_id=followup_id, retrieval_include=[])`
或 `responseStructuredText(reply, {request: submitted, responseId: followupId, retrievalInclude: []})` 提取。
续答使用注册提示或包含引用时，提取文字还需传原 `**bindings` 或 `...bindings`，保留版本、审批和历史。
核对拒答、预期类型和[业务原件](#核对工具续答里的项目标题)后再交付。

### 核对工具续答里的项目标题

当项目 MCP 的唯一审批允许 `project` 上的 `read_project_record` 读取 `docs/MODEL.md` 前三行，
且回答约定为 `title` 与 `citation` 时，可用[十六文件包](#核对应用目录)。
它在同一个目录中提供两种语言的续答读取器和标题核对示例。切回完整源码时，取[十六文件包](#核对应用目录)签发时的工具仓检出。
普通八文件包、十文件续答包和 rev794 随包客户端未附带标题示例。

在[固定工具仓](#选择和核验客户端)中构建或校验，第二条命令使用收到的实际路径。

```sh
python3 -IB tools/client_handoff.py --project-title --build
python3 -IB tools/client_handoff.py --project-title --check /path/to/q4t-responses-project-title.tar.gz
```

校验后解压到新的应用目录，保留 `tools` 下的相对路径。用 `--project-title --check-files` 指定该目录，核对通过后从解压目录运行以下示例。
在线恢复时由应用提供 OpenAI SDK。单独核对已保存的 JSON 无需模型、源码仓库或 SDK。包内不含业务记录或凭据。

1. 应用在原任务中独立保存审批原件 `review` 和可信的 `ProjectRecords.read` 结果 `record`，包括全文摘要。
   Python 接受映射形式的决定和 SDK 提案对象，按显式提供的字段核实。
   勿从本次回答提取预期值，勿拿更新后的工作树代替当时的版本。
2. 先由上面的输入页助手或下方的按键助手核实整笔续答，传入同一份审批和全部函数结果。只有成功返回的资源才能作为 `reply`。
3. 使用续答的原提交 `submitted`。有注册提示时，传入[首读前取得的证明](#从检查点续读工具续答) `bindings`，包含当时的版本、工具历史与同一项审批。没有注册提示的原有用法仍可省略。
   以下按键查回示例也适用于异步读取后的同步核对。
   若按已知 ID 读取，Python 再传 `retrieval_include=[]`，Node 再传 `retrievalInclude: []`。

```python
from tools.examples.response_project_title import verified_project_title

answer = verified_project_title(reply, submitted=submitted, review=review, record=record, bindings=bindings)
```

```js
import {verifiedProjectTitle} from './tools/examples/js/response_project_title.mjs';

const answer = verifiedProjectTitle(reply, {submitted, review, record, bindings});
```

核对成功时得到标题与引用。主助手拒答时结果为空，保留拒答。遇到 `ProjectTitleMismatch`、
输入冲突、网络中断或协议异常时保留原件，勿提交进度、重发请求或重新执行工具。
回退到不含此示例的版本时，须由应用检查批准、工具实际返回的两份记录和资源链接、原文标题及行号引用。
其他文档、工具和视频任务需按各自的业务原件核实。

### 从原操作键核对续答输入

已发起可存储的工具续答，但完整响应或流的首帧丢失时，使用[工具续答独立包](#工具续答独立包)，或从[同一提交](evidence/serve-tool-key-inputs-20261222/README.md)
取完整的 `tools/serve_responses` 源码。按[已知 ID 示例](#从续答输入页确认实际回填)保存相同的独立记录。
传入该次续答的原键和同一入口 `GET /v1/capabilities` 的结果，省略续答 ID。
保持原账号、原入口和原 beta 选择。本例为普通函数结果。

```python
from tools.serve_responses.tool_input_recovery import recover_tool_followup

answer = recover_tool_followup(
    client, parent, results, submitted, key=key, capabilities=capabilities,
    request=original_request, response_id=parent_id, before=before,
    tool_history=history, submission_targets={"call_ids": ordered_ids},
    beta=was_beta,
)
```

```js
import {recoverToolFollowup} from './tools/serve_responses/tool_input_recovery.mjs';

const answer = await recoverToolFollowup(client, parent, results, submitted, {
  key, capabilities, request: originalRequest, responseId: parentId, before,
  toolHistory: history, submissionTargets: {call_ids: orderedIds}, beta: wasBeta,
});
```

Python 异步入口为 `recover_tool_followup_async`。同轮有审批或[早先追加的结果](#核对同一轮早先追加的工具结果)
时照常提供独立记录。查回 POST 带 `Idempotency-Key` 和 `q4t_replay_only=true`，保留原字段与数组顺序。
程序子调用仅在当时有唯一匹配且记录相符时接受省略或为 null 的调用 ID。不要自行补写。

收到 `ResponsePending` 后可保存其轮询 ID，待完成后再按已知 ID 核实。收到 409、
连接中断、身份或输入不符时保留原件和上次进度。不要重新创建响应或再次执行工具。
只有助手成功读完实际输入并且应用确认业务结果后才提交进度。

八文件独立包只含底层读取器。退回早先完整源码时，先按[原操作查回](#工具回填丢失回执)，
再用已知 ID 核对所有输入。旧包无法核对的程序结果须保留新版助手。

### 核对同一轮早先追加的工具结果

同一会话中，若先通过 `/v1/conversations/{id}/items` 提交一批或多批结果，
再把剩余同步结果、迟到的异步结果或审批决定放在续答中，用工具续答包或[同版源码](evidence/serve-partial-sync-inputs-20261222/README.md)
为上例传入 Python 的 `confirmed_appends=[batch]` 或 Node 的 `confirmedAppends: [batch]`。
多笔按实际写入顺序排列。没有早先追加时省略。固定父分支不能使用此选项。

| 每笔 batch 的字段 | 由应用保留的原件 |
|---|---|
| `conversation` | 本次写入路径中的原会话 ID，须与父轮和最后提交一致 |
| `results` | 该笔工具结果，Python 字典或 Node Map，按调用 ID 索引 |
| `submitted` | 该笔实际提交的完整 `{"items": [...]}`，保持顺序与省略字段 |
| `targets` | 该笔的 `call_ids`，按提交顺序从独立记录获取。已有条目另提供会话视图的 `stored_items` |
| `receipt` | 同一账号和操作的原始成功回执对象。包含 `object`、`data`、首末 ID 和 `has_more: false`，每笔 1 至 20 条 |

`before.items` 包含这些已确认结果，按续答写入前的输入列表默认视图保存。
会话回执会隐藏自定义结果的状态，不能直接作为完整前序。
续答的 `results`、提交正文和目标只记录这一次的结果，勿重复提交早先的调用。
先[查回遗失的写入回执](#单次发送后如何核实结果)。助手不能凭调用 ID 或最新会话页推断已经送达。
身份、原文或任何一页不一致时保留原件，按原入口逐项核对。
旧版[异步补交助手](evidence/serve-split-tool-inputs-20261222/README.md)要求首笔已含同轮所有同步结果。

### 核对附加的审批决定

[独立包 `09f0272acc19`](evidence/serve-interrupted-receipts-20261222/README.md)和同版源码在失败、未完成和取消时也核对附加决定。
拒绝同样是已作出的决定。若原件与查回的决定冲突，即使只提取结构化回答也会收到协议错误。原件一致且仅整轮失败时，提取结果为空。

[独立包 `aa9cc9240fbd`](evidence/serve-mcp-decision-echo-20261221/README.md)检查成功终态里另附的 `mcp_approval_response`。
保留原始审批和 `mcp_approval_requests`。读取、流式查回和断点续读时，核对条目 ID、提案、决定和理由。
不写理由、传 `null`、传空字符串含义分开。理由上限为 65,536 字节。
即使实际 MCP 调用和回答看起来正确，附带相反决定也会阻止交付工具和回答。
历史和本轮可以记录同一提案的相同决定。确认执行结果时，按批准或拒绝核对。
回包另附决定条目时，按该条目的原件核对理由。条目 ID 不得占用本提案或其他已知提案的 ID。

附加决定不能代替 `mcp_call` 执行回执。只看到部分历史时，可读到来源未知的条目。
可信的父响应、会话快照和已解析引用能帮助核对提案及决定，不能签发新审批。
需要批准或拒绝时，在本轮明确提交决定。遇到矛盾时保留原件和最后确认位置，按原操作核实，避免重复执行。

### 审批与函数结果同轮回填

在存储型 Responses 续答中，`input` 可以只含审批决定，也可以混合普通函数和自定义工具结果。
用[两端示例](../tools/serve_responses/README.md#check-a-follow-up-containing-mcp-decisions)
在首次写入前核对完整的回填数组。恢复时用同一方法核对原件。不要按原调用顺序重建已经送达的数组。

1. 带上父响应 ID 和原请求。父轮本身若有审批或既有历史，仍传该轮的本地读取选项。
2. 通过 `mcp_decisions` 或 `mcpDecisions` 提供应用实际审阅的决定。结果按各自的调用 ID 提供。
   只有审批时传空字典或空 Map。用 `previous_response_id` 续答时，带齐父响应上直接同步调用的已存结果。
   其他分支的写入不会更新父响应。不要重做工具。结果确认集合可用于已核实写入目标会话的结果或异步调用。
3. 指向原父响应或原会话。直接调用须保留原服务目标和已生效的声明。只有延迟加载声明时，须能核对已完成的搜索或历史追加。
   只有确定属于封存程序的提案才可沿用其封存定义。直接调用与程序调用都有可能时，续答须同时允许两者。
   如果先前的工具目录不可见，保留原只读要求或提供可核验的目录。审批理由缺省、空串与 null 要分开。
   使用无已分配条目 ID 的新决定。原件带 `request_id` 时须等于 `approval_request_id`。
   应用另核对客户身份、实际路由、权限和其他请求设置。单独追加会话条目不能代替执行审批。
4. 只写入一次。把本次审阅的提案列表留给后续读取、查回与续读。流断开时保留最后确认的游标。
   即使已看见工具结束事件，也可能需要从更早位置续读。遇到矛盾保留原件，先核对原操作。

混合提交需要包含[原生输入修复](evidence/serve-mcp-mixed-resume-20261221/README.md)的服务源码。存储和查回保持原顺序，
只有送入模型的消息把工具结果放在调用旁，保留提案的助手角色、决定的用户角色以及各自原文。
旧版 rev794 和旧服务请将同步客户端工具与需审批的 MCP 分轮请求。
若已提交，保留原件按键或按 ID 核实，不要拆开重发。六版 SDK 的普通和 beta 回放另覆盖改写决定、跨任务游标和流中缺帧。

### 为一次写入或恢复保留原项目

Python 先用原客户端配置好入口、组织、项目、默认请求头和凭据，再调用助手。
[同版助手](evidence/serve-sdk-project-defaults-20261222/README.md)保留未设置的组织或项目，
不会把随后修改的进程默认值当作原配置。复制时新增的幂等键、重试计数、`OpenAI-Beta`
会在发送前触发错误。SDK 支持的动态密钥仍在每次需要时解析，须属于原租户。
底层 HTTP 默认头在构造请求前后发生变化时停止。自定义传输和钩子须自行保持原路由和身份。

* 按 ID 或原键读 Responses、恢复流、取消后台请求和核实已存写入，取八文件包 `31189308e7bf` 或同版源码。
* 单次写入和按原目标删除 Responses 需要 `write_client`，可取[十文件工具续答包](#工具续答独立包)。Evals、Chat 历史、Files 等源码助手请取配套版本。
* 断线后按原项目和原键[核实操作](#单次写入)。未确认的恢复不能推进游标、改用另一套默认值或补发创建。
  旧版 rev794 的写入回执和条件读取限制保持不变。

### 单次写入

从服务包使用时，先[核对随包清单](SERVE_ACCESS.md#核对随包的-responses-客户端)。
未开启压缩的流式服务可由新打包器交付六件终态与写入文件。rev794 及八文件独立包仍须另取同源写入助手。

用源码助手取消或删除 Responses 时，传入原始 ID。普通和 beta 路径均要求 `resp_` 后接 1 至 123 个英文字母、数字、下划线或短横线。不要对 ID 转义或附加查询。新版 Python 助手在普通方法拼接路径前校验 ID。旧助手配合 Python 2.8.1 会把 ID 尾部的 `?beta=true` 解释成另一个删除目标，必须由应用先检查。助手拒绝时会消耗副本。SDK 自身可能在进入助手前报错，遇到任何错误都应丢弃该副本。见[按操作查错](#按-responses-操作查-sdk-错误)。

**查询条件逐次传入。** 保持 SDK 与 HTTP 客户端的默认查询为空。沿用原租户、普通或 beta 入口和多代理选择，显式传入投影、游标与过滤条件。
[新版读取器和同版源码](evidence/serve-sdk-query-20261222/README.md)在构造请求时发现默认查询发生变化，会在发送前停止或按原条件发送。
Node 私有副本保留当前静态密钥或动态提供器。取值失败时停止发送。回退旧版时使用新建的固定身份客户端，避免复用轮换前的值。
Python 拒绝组装后偏离原条件的查询。若第二页未能发送，保留第一页最后一个已核实的游标，修正配置后再显式读取。
写入失联后，即使查询收到 404，仍要按原操作核实结果。不要切换到另一入口重发写入。

**操作键逐次传入。** 清除 SDK、底层 HTTP 客户端和 `OPENAI_CUSTOM_HEADERS` 中的默认
`Idempotency-Key` 与 `X-Stainless-Retry-Count`。需要回执时只对本次请求设置一个键，
查回沿用原键。重试计数交由 SDK 生成，不能手动改为首次请求。保留原请求和已发送的键，
已有请求丢失确认时先核实结果，不能清理默认值后直接补发。

使用[当前客户端和同版写入助手](#选择和核验客户端)。[操作头检查](evidence/serve-sdk-operation-headers-20261221/README.md)自 `f954a6e6cc64` 起可用。
Node Chat 会检查 SDK 从环境读到的默认值。两轮项目查询另取同提交示例，预检失败时不写入新意图。
自定义传输和代理须正确透传这两个头。

已配置的服务基址应直接指向最终入口，可含网关路径前缀。不要在基址或客户端默认选项附加查询。需要超时、TLS 或连接池配置时先配置原 SDK 客户端。创建、更新、上传、工具回填和删除等可能留下持久副作用的操作，每次取一个新副本，只调用一个直接写方法。使用 rev794 也能生效。

```python
from tools.serve_responses.write_client import single_write_client

box = single_write_client(client).containers.create(name="records")
# AsyncOpenAI 示例，另一个独立的操作
# box = await single_write_client(async_client).containers.create(name="records")
```

```js
import { singleWriteClient } from './tools/serve_responses/write_client.mjs';

const box = await singleWriteClient(client).containers.create({name: 'records'});
```

只需[Python 文件](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.py)或 [Node 文件](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.mjs)。可按实际目录调整导入路径，TypeScript 同目录放置[声明](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.d.mts)。[六版 SDK 实测](evidence/serve-sdk-single-write-20261218/README.md)包含同步、异步、JSON、multipart 和无正文删除。SDK 重试次数为零时，HTTP 仍可能跟随重定向，且转发的计数仍为零。助手同时禁用两者。即使收到允许重试的 429 或 503，也交由应用判断。

用原客户端执行读取和关闭连接。副本与原客户端共用传输，不要单独关闭副本。副本拒绝再次复制、再次写入或读取，不能用于自动轮询、多步工作流或需要另发请求的组合方法。Node 的 fetchOptions 不能覆盖 method、headers、body 或 signal。代理和自定义传输须禁用自行重发。响应丢失时保留原操作键、资源 ID 及请求内容，先查询业务状态。助手无法判定服务端是否已执行，也不会给旧包增加回执。

使用同一提交的 [Python 助手](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.py)、[Node 助手](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.mjs)
和 [TypeScript 声明](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.d.mts)。各专题的 `helpers.json` 固定当时验收的版本，
升级时从同一份源码取文件。不要混用历史清单和当前声明。
[Batch 查回、取消后读状态和搜索后读活动](evidence/serve-batch-wire-20261220/README.md)要求完整的 HTTP 200 JSON，
核对传输编码、长度、UTF-8 及重复字段。Node 的语音、Completions、Decisions、向量、审核、输入计数、Batch、Upload、容器和向量库整数校验需要支持
`context.source` 的运行时，项目使用 Node 22 或更新版本。回退到 `0877e501d` 后须额外核对原始回包。

### 单次发送后如何核实结果

**先停自动重试和跳转。** 保留原客户端身份、父对象、目标、选择器、请求和已知 ID。用原客户端读取，同一资源的当前状态不能证明哪次写入生效。看不到结果时保留未决操作，避免自动补写。

应用方可直接使用[工具仓 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#写入失联后先核对)。
从工具仓根目录运行以下示例，仅需 Python 3.11 或更高版本。SDK 版本从 `--summary` 选择。

```bash
python3 -ISB tools/recovery.py --summary
python3 -ISB tools/recovery.py --method DELETE --path '/responses/{response_id}?beta=true' --sdk node-6.34.0
python3 -ISB tools/recovery.py --method GET --path '/v1/responses/{response_id}?beta=true' --sdk node-6.34.0
```

第二条命令给出 `read_after_loss`。本例的 110 条 GET 观测中有 15 条配对核对删除后的可见性，
即使 404 也无法确认删除成功。第三条命令查询本地 GET 索引。`sdk_access` 表示 SDK 的业务入口，
实际访问方式见 `contract.observed_access`。如需核对当前状态，使用原客户端显式读取一次。
`first_send` 为空时本指南未给出首发建议，`read_after_loss` 为空时不要自行补出读取路径。
[核对依据与回退](evidence/serve-client-guide-20261228/README.md)保留 rev794 声明、之后的证据与设备登记各自的适用范围。

以下命令从配套工作区根目录运行。

从完整源码运行[离线查询](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_audit/single_attempt_guide.py)，无需服务、凭据或模型。使用路径模板，勿传真实 ID。
省略筛选会列出 120 个组合。找不到精确匹配时命令报错。

```bash
python3 -IB tools/serve_audit/single_attempt_guide.py --sdk python-3.55.1
python3 -IB tools/serve_audit/single_attempt_guide.py --path '/responses/compact?beta=true' --sdk node-7.47.0
python3 -IB tools/serve_audit/single_attempt_guide.py --method DELETE --path '/responses/{response_id}?beta=true' --sdk node-6.34.0
python3 -IB tools/serve_audit/single_attempt_guide.py --method POST --path '/uploads/{upload_id}/complete'
```

**已发出写操作时**，用上面的指南确定能核对什么。再按 GET 模板查[事后读取记录](evidence/serve-loss-read-index-20261222/README.md)。
例如下列命令列出 Python 异步核对 Evals 运行状态的 22 次离线观测。其他取消用同名操作，
删除后查可见性用 `delete_visibility_async`，搜索后查活动时间用 `search_activity_async`。
Python 同步用 `_sync` 后缀。Node 用 `_async` 后缀。此命令只读本地证据，不调用服务。

```bash
python3 -IB tools/serve_audit/stored_write_matrix.py --method GET --path '/v1/evals/{eval_id}/runs/{run_id}' --sdk python-2.8.1 --operation cancel_status_async
```

**首次发送前**，按[查询结果](evidence/serve-compute-selectors-20261221/guide.csv)中的 `direct_first_send` 和
`direct_phase` 选择同版完整源码的入口。保留普通或 beta 选择。已经发送的操作不能再用这些入口做事后核对。

当前表中的 `send_and_check_once` 按 `method` 发起一次 POST 或 DELETE 并检查结果。只用于首次调用。Python 同步和异步二选一。
Node 新请求可用 [`compactWindow`](SERVE_ACCESS.md#按原选择器计数和压缩) 完成发送与检查。
如果已发起压缩请求，将尚未等待的请求交给 [`readCompactWindow`](SERVE_ACCESS.md#node-读取压缩窗口)，不要再次发送。

表中 20 个方法均有首次发送时的校验，覆盖六版 SDK。`direct_delivery=source_checkout` 表示从完整工具仓或配套工作区取同版入口。
`direct_source` 指向 `docs/evidence/` 下的依据，`direct_checks` 是抽核正常、异常和断线的历史记录数。
全部 120 个组合的事后处理仍按原限制执行。

**没有收到结果时**，只按 `next_step` 和 `get_target` 核对。直接校验无法还原丢失的回包。
Responses 的[普通删除](evidence/serve-session-write-retry-20261218/README.md)和[beta 删除](evidence/serve-beta-delete-retry-20261221/README.md)分别验证了拒绝标记重试。
首次请求未送达、删除已成功但确认丢失，均可收到 409。它只表示本次重试被拒。旧版 rev794 仍须关闭写重试。[计算类操作](evidence/serve-single-result-guide-20261221/README.md)和[取消操作](evidence/serve-cancel-direct-20261221/README.md)分开记录。

| 丢失响应的操作 | rev794 可做的核对 | 重发风险 |
|---|---|---|
| Batch、Evals 运行、Threads 运行、向量库文件批次取消 | 对 `get_target` 发 GET，保留所有上级 ID 和适用的 Beta 头。Evals 取消终态为 `canceled`，其余为 `cancelled`。正在取消或运行仍需等终态，任务也可能已完成 | 又一次取消可能中断仍在运行的任务。三个旧版 SDK 的 Evals 专用方法省略末尾的 `/cancel`，本表测的是带该后缀的通用 POST |
| Responses beta 删除 | 同一租户查询 `GET /v1/responses/{response_id}?beta=true`。保留原多代理设置。200 表示仍可见，404 也可能源于权限或原资源不存在 | 新 DELETE 可能删掉可见对象。不要把 404 记作删除成功 |
| 上传完成或取消 | 无按 Upload ID 的 GET。支持创建回执时可[核对当前上传](#按创建键核对上传)。已知 File ID 时可另行核对文件内容。未确认结果时保留原 ID、有序 `part_ids` 及 MD5 的值或省略状态 | 完成可能发布文件，取消可能丢弃分片。已完成后同参数完成返回原文件，不同参数冲突。重复完成仍是写操作 |
| ChatKit 会话取消 | 保留未决状态，避免记录会话密钥。升级后可[只读核对状态](#核对-chatkit-会话状态) | 重新取消会使仍有效的会话失效 |
| 向量搜索 | 同租户 GET `/v1/vector_stores/{vector_store_id}` 查看 `last_active_at`、`expires_at`。无法证明原搜索成功或查回命中内容 | 重搜会重新执行。即使没有命中也会[更新活动时间](../src/server/vector_search_corpus.cpp)，配置 `expires_after` 时可能[延长保留期](../src/server/vector_stores_internal.cpp) |
| 语音合成、转录、翻译、Completions、Decisions、Embeddings、Moderations，以及普通和 beta 的压缩、输入计数 | 这 11 个直接调用没有可查原结果的回执。按入口核对[音频与转录](SERVE_ACCESS.md#核对合成音频与转录结果)、[多提示补全结果](SERVE_ACCESS.md#核对多条提示的补全结果)、[登记记录的答案](SERVE_ACCESS.md#用-decisions-复核项目登记记录)、[批量向量与审核](SERVE_ACCESS.md#批量向量和审核结果)、[输入计数原文](SERVE_ACCESS.md#核对-responses-初始输入计数)或[完整压缩窗口](SERVE_ACCESS.md#压缩后继续工具回合) | 再次提交会重新计算，可能消耗配额或得到变化的内容。仅在业务接受新执行后重新发起 |

`sdk_access` 是业务入口，`observed_access` 是本次写入实际使用的入口。`get_history` 只列同版 GET 的历史状态码。
[540 次离线发送观测](evidence/serve-sdk-beta-recovery-20261219/README.md)未模拟每个写入和后续读取的完整组合。
另有 36 个方法和版本组合验证了单次写入后显式读取。`offline_read_pairs` 和 `read_pair_evidence`
给出配对数量及来源，包含错误对照。`prior_dispatch_caveat` 提醒旧版 Node 向量搜索只计了 fetch，
可能漏计底层转发。取[修复后助手](evidence/serve-read-after-loss-20261220/helpers.json)。
rev588 六版客户端的[上传与文件接管记录](evidence/serve-upload-sdk-recovery-20261128/requests.json)另列每次调用。

### 首次完成或取消上传

从同一版源码的 `tools/serve_responses/write_client` 取助手。传入原创建正文 `original` 与实际 Upload ID。
完成和取消只能按业务选择其一。以下示例完成上传，使用保存的有序分片 ID。若使用 MD5，
在 `completion` 中另加 `md5` 字段，值为原始 32 位十六进制字符串。不要去重、排序或把省略改成 null。

```python
from tools.serve_responses.write_client import complete_upload_once

completion = {"part_ids": ordered_ids}
result = complete_upload_once(client, original, upload_id=upload_id, completion=completion)
print(result["file"]["id"])
```

```js
import { completeUploadOnce } from './tools/serve_responses/write_client.mjs'

const completion = {part_ids: orderedIds}
const result = await completeUploadOnce(client, original, {uploadId, completion})
console.log(result.file.id)
```

若要取消，改用 `cancel_upload_once(client, original, upload_id=upload_id)` 或
`await cancelUploadOnce(client, original, {uploadId})`。异步 Python 入口为 `complete_upload_once_async`
和 `cancel_upload_once_async`。完成时校验上传及文件元数据，取消时区分 `cancelled` 和 `expired`。
助手无法从文件元数据证明分片内容、顺序或 MIME。应用仍须保留原始操作。

**失联后不要重发。** rev794 无按 Upload ID 查询的入口。具备相应能力且原创建留键时，
才可[查当前状态](#按创建键核对上传)。[首发回执和回退](evidence/serve-unconfirmed-direct-20261221/README.md)适用于六版 SDK。

### 首次取消 ChatKit 会话

从同一份写入助手源码选择一个入口，用原始会话 ID 和创建时的到期秒数发送一次。

* Python 用 `cancel_chatkit_session_once(client, session_id, expires_at=expires_at)`，异步版函数名追加 `_async`。
* Node 用 `await cancelChatKitSessionOnce(client, sessionId, {expiresAt})`。

助手保留 `OpenAI-Beta: chatkit_beta=v1`，只交付 `object`、`id`、`expires_at` 和
`status`。会话状态为 `expired` 时保留自然过期。原生回包包含凭据，不要记录原文或交给浏览器。
断线后不自动查询或再次取消。rev794 仍需保留未决状态。

### 核对 ChatKit 会话状态

仅限声明 `chatkit.session_status` 的新版入口和引擎。[rev794 主备包](evidence/serve-chatkit-session-status-20261220/installed.json)
只提供会话创建和取消。离线指南的 `newer_chatkit_status_evidence` 指向新版观测。
此 GET 属于 q4t 扩展，单独记在 [L2 记录](evidence/serve-chatkit-session-status-20261220/README.md)中。
原有 231 个方法和单次写入记录保持不变。

会话创建、取消和查询都应绕过应用缓存。新版[直连与原生 TLS](evidence/serve-chatkit-session-cache-20261220/README.md)
已核对 `Cache-Control: no-store`。从较早的入口升级时，仍需清理已缓存的回包。

从同一提交取[三个源码文件](evidence/serve-decision-results-20261221/helpers.json)。
只保存原项目标识、会话 ID 和到期秒数用于核对。不要将会话密钥写入恢复日志。
使用原项目管理客户端，从当前入口的 `GET /v1/capabilities` 取得 `capabilities`。
取消只发一次。若回包丢失，用原始 `id` 和 `expires_at` 执行下列查询。

```python
from tools.serve_responses.write_client import read_chatkit_session_status

state = read_chatkit_session_status(
    client, session_id, expires_at=expires_at, capabilities=capabilities)
```

异步调用使用 `await read_chatkit_session_status_async(...)`，参数相同。

```js
import {readChatKitSessionStatus} from './tools/serve_responses/write_client.mjs';

const state = await readChatKitSessionStatus(client, sessionId, {expiresAt, capabilities});
```

* `active` 表示该时点尚未记录取消且未到期。原操作仍可能在途，不能自动再取消。
* `cancelled` 表示会话已取消，`expired` 表示会话已到期。两者都不能用于确定是谁执行了取消。
* 入口缺少声明、404、断线、状态异常或原始到期时间不符时，保留未决操作，不用其他身份重试。

### 按创建键核对上传

**仅限已升级的入口和引擎。** [主备包核对](evidence/serve-file-recovery-20261217/readback.json)显示 rev794 均缺少上传创建回执。
确认新服务[支持创建回执](SERVE_ACCESS.md#文件和分片丢失响应后的查回)，且首次创建已留键后，
在有效期内以原键、原创建 JSON 和 `q4t_replay_only=true` 查询 `POST /v1/uploads`。
核对原 Upload ID、当前状态和已完成文件。离线表的 `newer_completed_upload_evidence` 仅指这项新版观测。该状态不能证明调用者提交的分片顺序。
[实机观测](evidence/serve-file-recovery-20261217/README.md)覆盖完成后的查询。[六版 SDK 取消后查回](evidence/serve-upload-cancel-lookup-20261219/README.md)对应
`newer_cancelled_upload_evidence`。限定于验证过的新版原生存储和入口，Python 为同步调用。

首次创建可用[同版写入助手](evidence/serve-upload-session-client-20261221/README.md)的 `create_upload_once`、`create_upload_once_async` 或 `createUploadOnce`。
按[首次提交示例](SERVE_ACCESS.md#文件和分片丢失响应后的查回)给出新的操作键、创建字段及能力声明。只返回与原始请求相符的 `pending` 会话。
相同键可能查到旧会话，不能据 `pending` 判断是否全新。已有终态时首发助手停止，保留原键改用显式查回。
六版 SDK 经原生 TLS 夹具覆盖 10 组创建和完成确认同时丢失的业务，全部按指定次序组装并核实下载内容。
这组记录单列在 [SDK 明细](evidence/serve-loss-read-index-20261222/matrix.csv)，不改变 rev794 的恢复步骤。

查阅[上传回执验证](evidence/serve-upload-receipt-client-20261220/README.md)。使用原客户端、创建键和当时发出的 JSON。
`capabilities` 来自当前入口的 `GET /v1/capabilities`。完成或取消的响应丢失时必须提供原 Upload ID。
仅在创建响应丢失且未获 ID 时，显式传入 Python 的 `None` 或 Node 的 `null`。
以下示例核实取消状态。传入原客户端，助手内部创建一次性副本。

```python
from tools.serve_responses.write_client import recover_upload_write

current = recover_upload_write(
    client, original_create_body, key=create_key,
    upload_id=upload_id, capabilities=capabilities)
if current["status"] != "cancelled":
    raise ValueError("Upload cancellation unconfirmed")
```

```js
import {recoverUploadWrite} from './tools/serve_responses/write_client.mjs';

const current = await recoverUploadWrite(client, originalCreateBody, {
  key: createKey, uploadId, capabilities
});
if (current.status !== "cancelled") throw new Error("Upload cancellation unconfirmed");
```

异步 Python 用 `await recover_upload_write_async(...)`，参数相同。助手用 JSON 内的只查标志，核对原生 v1 的 ID、字节数、用途、文件名和上传期限。
原创建参数的 `bytes` 和 `expires_after.seconds` 可为整值小数，如 `3.0` 和 `3600.0`。仍须传入原件，勿先取整。
若旧服务曾将分数舍入后写入，普通 JSON 解码可能丢失原值。保留原始请求字节。
仅在支持回执的入口，用原键和原文加查询串 `?q4t_replay_only=true` 查回。改成整数后查同一个键可能返回 409。
新建时的[精确整数校验](SERVE_ACCESS.md#文件和分片丢失响应后的查回)仍待随包交付。
仅 `completed` 允许返回 `file`。文件创建时间不得早于上传创建时间，且必须早于上传截止时间。核对文件状态、属性和从文件创建起算的有效期后才返回。
已知原 File ID 时另行比较。按需[下载并复核原始长度与摘要](SERVE_ACCESS.md#按原始长度与摘要核对文件)。查询只反映当前状态，不能归因到某次完成或取消。
遇到 `pending`、`expired`、错误或与预期不符的终态，保留原记录，避免重发。没有为 `complete` 或 `cancel` 增加回执。
源码助手和离线查询均不在独立 Chat 与 Responses 包内。可查阅[原始索引](evidence/serve-sdk-beta-recovery-20261219/sdk.csv)。回退至 `e7c30c481` 后手工核对原始状态和文件。

### 多步核对文件时固定客户端配置

用同版源码的上传核验或 [Batch 结果读取](SERVE_ACCESS.md#一次取回-batch-文件和行索引)。
一次调用沿用开始时的服务地址与前缀、项目、组织、静态密钥和 SDK 默认请求头。
复制客户端时保留原先未设置的项目、组织和请求头，防止环境变化影响下载。
操作期间更换应用客户端的这些配置只影响新调用。使用动态凭据时仍逐请求调用原提供方，
调用方须保证身份属于同一租户。请使用专用连接，保持底层传输、代理、凭据来源和事件钩子稳定。
Python 检出共享 HTTP 客户端的默认头发生变化时会中止。不要将已收到的前半段交付给业务。

恢复时先核对原入口、原租户和原件，从头执行同一只读核对。
回退到旧客户端时，在核对结束之前隔离客户端及其默认配置，不要与轮换配置的任务共用。

### 核验丢失完成响应的上传文件

要交给后续业务的是已确认的文件身份时，使用[完整源码助手](evidence/serve-upload-completion-20261221/README.md)。
入口必须支持[按创建键核对上传](#按创建键核对上传)。**rev794 不具备创建回执**。
保存原创建 JSON、创建键、租户、Upload ID、分片顺序以及组装前按预期顺序计算的原件 SHA-256。
已拿到 File ID 时传原值。仅在从未收到时，显式传入 Python 的 `None` 或 Node 的 `null`。

```python
from tools.serve_responses.write_client import verify_completed_upload

checked = verify_completed_upload(
    client, original, key=create_key, upload_id=upload_id,
    file_id=known_file_id, sha256=original_sha256, capabilities=capabilities)
file_id = checked["content"]["file_id"]
```

异步调用用 `await verify_completed_upload_async(...)`，参数相同。

```js
import {verifyCompletedUpload} from './tools/serve_responses/write_client.mjs'

const checked = await verifyCompletedUpload(client, original, {
  key: createKey, uploadId, fileId: knownFileId, sha256: originalSha256, capabilities
})
const fileId = checked.content.file_id
```

一次只查原创建键。确认原会话已完成，且已知文件身份一致后，按返回的 File ID 发一次 GET。
助手按块读至正常结束，核对长度和摘要，只返回上传回包 `upload` 和含文件 ID、字节数、摘要的 `content`。
这能核对当前文件的内容，无法判断是哪个完成请求生效或证明使用了哪些分片 ID。
需实际下载正文时，可改用[分步核对](SERVE_ACCESS.md#按原始长度与摘要核对文件)，下载前同样比较已知 File ID。
未完成、身份变化、创建键冲突、过期、内容不符或中断时保留未决记录，勿自动重发完成或取消。

### 首次删除已存的 Response

先核对租户、目标和业务授权。需要删除时，从同一版完整源码选择以下一种写法。
普通路径为 `/v1/responses/{response_id}`，beta 路径保留末尾的 `?beta=true`。
多代理开关独立于路径，沿用原请求的选择。不要在客户端预设额外的查询参数或 Beta 头。
助手检测到客户端已配置 `OpenAI-Beta` 时会在发送前停止。Node 请使用可重复读取的常规请求头集合。

```python
from tools.serve_responses.write_client import delete_response_once

receipt = delete_response_once(client, target, multi_agent=multi)
```

异步 Python 改用 `await delete_response_once_async(client, target, multi_agent=multi)`。

```js
import { deleteResponseOnce } from './tools/serve_responses/write_client.mjs'

const receipt = await deleteResponseOnce(client, target, {multiAgent: multi})
```

传入已保存的完整路径。助手只发送一次无正文 DELETE，核对 200 JSON 中的原 ID、
`object=response.deleted` 和布尔值 `deleted=true`。直接使用 SDK 专用方法时可能拿不到原始回包。
若已发过删除请求，不要再调用助手。失联、409 或回包冲突时保留未决状态。
[两种路径的离线记录](evidence/serve-delete-direct-20261221/README.md)单独核对。

### 首次搜索向量库

在完整源码中用以下入口之一。传入原库 ID 和原始 JSON 对象。助手只向该库发一次 POST，检查完整的终页后才返回结果。

```python
from tools.serve_responses.vector_search import search_vector_store_once

query = {"query": "项目发布记录", "max_num_results": 3}
page = search_vector_store_once(client, store_id, query)
for hit in page["data"]:
    print(hit["file_id"], hit["score"])
```

异步 Python 使用 `await search_vector_store_once_async(client, store_id, query)`。
Node 从 `tools/serve_responses/vector_search.mjs` 导入 `searchVectorStoreOnce`，
使用 `await searchVectorStoreOnce(client, storeId, query, {signal})`。取消信号可省略。
允许空结果和同一文件的多个片段。助手核对筛选条件、阈值、排序和条数。
默认逐条核对查询。启用 `rewrite_query` 后只核对改写条数和文本约束。回包不含库 ID，
不能独立证明库归属、改写语义或片段与问题的相关性。

Python 保留整数属性。Node 对超出安全整数范围的筛选值和文件属性报错。需要大整数时应在发送前选用 Python。
已收到含大整数的回复时，用 Python 读取器核对原始文本，不能用舍入后的对象或重新发送请求。

[独立包 `8f95429f921c`](evidence/serve-vector-search-direct-20261221/README.md)只含这组功能的读取器。
自行发送时先用 `prepare_vector_search(query)` 或 `prepareVectorSearch(query)` 取得函数，
确认单次响应为 200 JSON 后传入原始正文字符串。保留原文才能发现重复字段。
退回 `af617a8eec20` 时须手工核对原始结果。已发出后如无可信回包，只[查活动时间](#删除后查可见性与搜索后查活动)，不要补搜或翻页。

### 删除后查可见性与搜索后查活动

删除确认丢失时，保留原租户、响应 ID、创建正文及多代理选择。用普通客户端读取一次。
普通路径将 `beta` 设为假，beta 路径设为真。
Python 使用 `retrieve_stored_response(client, original, response_id=rid, beta=beta, multi_agent=multi)`，
异步入口为 `retrieve_stored_response_async`。Node 使用
`await retrieveStoredResponse(client, original, {responseId: rid, beta, multiAgent: multi})`。
保留多代理头 `OpenAI-Beta: responses_multi_agent=v1` 的原有选择。

正常读取表示仍可见。`ResponsePending` 表示仍在排队或运行。404、断线或回包冲突时保留未知，
不要补发 DELETE。用[已核对原始响应的独立包](evidence/serve-response-wire-20261220/README.md)。
回退到 `c0d51522cae4` 时须另查 200 JSON，避免误收 202、206 和重复字段。

向量搜索确认丢失时，把原搜索路径交给[单独分发的写入助手](evidence/serve-read-after-loss-20261220/helpers.json)。

```python
from tools.serve_responses.write_client import read_vector_activity

target = f"/v1/vector_stores/{store_id}/search"
activity = read_vector_activity(client, target)
print(activity["last_active_at"], activity["expires_at"])
```

异步 Python 用 `await read_vector_activity_async(client, target)`。Node 从 `write_client.mjs` 导入
`readVectorActivity`，调用 `await readVectorActivity(client, target)`。助手只 GET 原库一次，
返回 `id`、`status`、`last_active_at` 和 `expires_at`，时间为 Unix 秒。未启用到期策略时
`expires_at` 为 null。按数字原文核对整数关系，Node 入口需要支持 JSON 解析回调的 `context.source`（项目 CI 使用 Node 22 及以上）。
活动时间无法指出上次查询来自谁，也不能查回命中内容。
旧 Node 助手的分页入口可能重复发送，回退时不要用它发送向量搜索。
[六版 SDK 对照](evidence/serve-read-after-loss-20261220/README.md)区分实际发送次数与 SDK 调用次数。

### 首次取消后台任务

Batch、Evals 运行、Threads 运行和向量库文件批次共用这个入口。先在本地保存租户、实际父对象 ID、
任务 ID 和完整路径。只在尚未发送取消请求时调用一次。使用原始 SDK 客户端，助手会创建单次发送副本。

```python
from tools.serve_responses.write_client import cancel_job_once

target = f"/v1/evals/{eval_id}/runs/{run_id}/cancel"
report = cancel_job_once(client, target)
print(report["status"], report["state"])
```

异步 Python 改用 `await cancel_job_once_async(client, target)`。Node 用以下写法。

```js
import { cancelJobOnce } from './tools/serve_responses/write_client.mjs'

const target = `/v1/vector_stores/${storeId}/file_batches/${batchId}/cancel`
const report = await cancelJobOnce(client, target)
console.log(report.status, report.state)
```

助手向原路径发一次空体 POST。旧版 Evals 专用方法可能漏掉 `/cancel`，这里保留该后缀。
Threads 和向量库使用 `OpenAI-Beta: assistants=v2`。只接受完整的 200 JSON，
核对任务及父对象后按下表返回当前状态。Batch 的 `finalizing` 可能已有持久的失败决定，
向量库可能仍在处理。两者都不能据此宣告已取消。Threads 可能已按其他结果结束。
Evals 和 Batch 遇到冲突终态会返回 409。

连接中断、SDK 异常或回包不符时保留未决状态。不要再次发送 POST。
在相同租户下按原路径[显式查询一次](#取消后读取一次当前状态)。两种入口都没有自动查询或轮询。

### 取消后读取一次当前状态

仅适用于 Batch、Evals 运行、Threads 运行和向量库文件批次。取消确认丢失后，用原租户的
普通 SDK 客户端和应用事先保存的完整取消路径，显式读取一次。不要从未核验的错误回包构造路径。
使用同一版[写入助手源码](evidence/serve-cancel-direct-20261221/helpers.json)，
无需更换服务。八文件客户端包不包含这三个文件。

```python
from tools.serve_responses.write_client import read_cancellation_status

target = f"/v1/batches/{batch_id}/cancel"
current = read_cancellation_status(client, target)
print(current["status"], current["state"])
```

异步 Python 使用 `await read_cancellation_status_async(client, target)`。

```js
import { readCancellationStatus } from './tools/serve_responses/write_client.mjs'

const target = `/v1/threads/${threadId}/runs/${runId}/cancel`
const current = await readCancellationStatus(client, target)
console.log(current.status, current.state)
```

另两种路径为 `/v1/evals/{eval_id}/runs/{run_id}/cancel` 和
`/v1/vector_stores/{vector_store_id}/file_batches/{batch_id}/cancel`。传入实际 ID。助手只向去掉
`/cancel` 的目标发 GET，禁用本次重试和跳转。Threads 和向量库文件批次使用 `assistants=v2`。
核对 `object`、ID、适用的父 ID 与状态后，返回 `id`、`object`、`status` 和 `state`。

| state | 应用处理 |
|---|---|
| `cancelled` | 当前已取消。原生 `status` 在 Evals 为 `canceled`，其余为 `cancelled` |
| `pending` | 还没有终态。保留当前任务和原始状态，包含等待工具回填或正在取消 |
| `other_terminal` | 已以其他结果结束。按原 ID 读取并处理结果，保留可能存在的部分产物 |

查询要求 HTTP 200、JSON 类型、无分段标记和重复字段。使用本版单次写入助手和状态查询时，
六版 SDK 中支持工作负载身份的版本也会交还首次 401，不在认证刷新后重发业务请求。
此约束使用 SDK 内部接口，升级 SDK 后需复核。原 SDK 客户端的重试配置保持不变。
抛出错误时仍无法确认，含 404。不要据此重发取消。当前状态不能证明哪一次操作生效，
也不校验输出文件或费用。回退时按[原指南](#单次发送后如何核实结果)手动核对。
[六版 SDK 回放](evidence/serve-cancellation-readback-20261220/README.md)按[24 个方法和版本组合](evidence/serve-cancellation-readback-20261220/checks.csv)
补充已有发送观测。Responses 后台任务和 Upload 分别使用各自的恢复流程。

### Responses 输入项分页与重取

按页核对已保存响应的历史输入时，用[同版源码助手](#查回动作工具声明和代理身份)一次取一页。
先保存租户、响应 ID、顺序、页长、字段和两项独立开关。普通请求省略 `beta`，多代理请求单独传
`multi_agent=True` 或 `multiAgent: true`。下面从最早输入开始，`committed` 是本次读取已经处理完的 ID，首次传空列表。

```python
from tools.serve_responses.write_client import read_response_input_page

options = dict(order="asc", limit=20, beta=True, include=["file_search_call.results"])
page = read_response_input_page(client, response_id, processed_ids=committed, **options)
```

```js
import {readResponseInputPage} from './tools/serve_responses/write_client.mjs';

const options = {order: 'asc', limit: 20, beta: true, include: ['file_search_call.results']};
const page = await readResponseInputPage(client, responseId, {...options, processedIds: committed});
```

Python 异步用 `await read_response_input_page_async(...)`。默认降序，每页 20 项，可选 1 到 100。
每次只请求一次。先核对 `data` 中的 ID 和业务内容，整页处理成功后才保存进度。
按返回顺序把本页所有 ID 追加到应用保存的进度，最多 4,096 个。下一次助手仅发送最后一个 ID 作为 `after`。
列表内不得重复。提供非空游标时必须等于末项。空列表不带游标。助手不会替应用修改或持久化列表。
`has_more` 为假时记录完成，空页的空字符串不能用作下次游标。
中断或报错时保持原进度。确认身份、服务与参数后，用相同条件和最后确认的游标显式重取。
不要在错误时清空游标或改用另一条路径。

助手检查页长、首尾 ID 和页内重复。传入完整列表时，只要较早的 ID 再现，就拒绝整页，内容变化时也一样。
旧调用可只传 `after`，此时助手只能拦截该游标自身重现。调用方仍需检查更早的 ID。
多次读取不保证同一快照。相同内容换用新 ID 仍需应用判断。[跨页断线和显式重取](evidence/serve-response-input-progress-20261221/README.md)
工具历史只供核对，不能触发执行或代替写入回执。Python 中小数可为 `Decimal`，Node 的普通数值受
`Number` 精度限制。需要逐字节核对参数时保留原始报文。参见[六版 SDK 离线验证](evidence/serve-input-item-recovery-20261220/README.md)。

### 从带小数的历史续读

按原租户核实请求发出前完整、有序的条目。最新一页、前序响应的输入页或几条回执本身都不能证明历史完整。
把原值连同归属交给[读取器](evidence/serve-history-declarations-20261222/README.md)。分页助手需同版完整源码。

```python
history = {"inherited": {"conversation": conversation_id, "items": verified_items}}
reply = resume_stored_response(client, original_request, cursor=restored_cursor,
                               tool_history=history, beta=original_beta)
```

沿用前序响应时改用 `previous_response_id` 和对应 ID。Node 对应的选项为 `toolHistory`。
Python 保留分页助手读出的 `Decimal`。跨进程交接保留原始记录，避免转成浮点数或字符串。
当 `additional_tools` 或 `tool_search_output` 重新声明函数时，省略 `strict` 或传 `null` 仍可能使全部参数必填。
Python 按原声明推断。Node 分页时若参数或结果约束会被舍入，保留原始记录并用能保留精度的读取器复核。
例如下限为 `0.25000000000000001` 时不能按 `0.25` 放行。核实后仍按原 ID 续读。
Node 遇到无法准确读出的 MCP 目录或结构化错误会拒绝该页。旧式字符串错误在审批比对时解析。
旧错误中的整数超出解释器或协议限额时，只有相关审批失去该份核对依据。
已由外部代码转换过的数值无法还原，其余 Node 数值仍受 `Number` 限制。

成功时取得原响应终态。若历史、数值或归属不一致，保留上一次确认的检查点、原页和审批回执，按原始报文核实。
工具完成事件的序号可能领先于已确认位置，不要手动推进游标或重新提交。

### 核对取消返回的工具结果

普通和 beta 的取消请求按原 ID 只发一次。取消助手会自行核对[保存的资源](evidence/serve-cancel-tools-20261222/README.md)。
请求发出前，任务可能已完成。以返回状态为准。`cancelled` 可以保留已经完成的工具结果，仅供核账。
已取消、失败和截断时仍检查检索和解释器授权，已执行的工作仍计入整轮调用预算。执行失败的搜索占一次，超额跳过的搜索不占用。
程序调用解释器时，即使解释器中断，已发布的子项也需要程序和子调用两个名额。续接时仍须遵守当前可见的调用权限和固定容器限制。
收到错误或丢失回包时保留原请求和已确认的位置，按同一租户、同一响应 ID 显式 GET。

| 需要核对的内容 | 取消回包 | 显式 GET 时要选择的字段 |
|---|---|---|
| 已完成的文件搜索 | 包含结果列表，可能为空 | `file_search_call.results` |
| 运行完毕的解释器 | 成功或失败时有日志 | `code_interpreter_call.outputs` |
| 网页搜索 | `search` 动作保留来源。打开页面和页内查找用动作本身的 URL | `web_search_call.action.sources` |
| 网页图片 | 另行查回。需要核对图片来源时同时选择来源列表 | `web_search_call.results` |
| 概率和加密推理 | 按生成时的有效选项核对 | `message.output_text.logprobs`、`reasoning.encrypted_content` |

把同一份取消回包再次交给通用读取器时，保留原创建体和本地证据。把 Python 的 `CANCELLATION_INCLUDE` 传给 `retrieval_include`，
或把 Node 的 `cancellationInclude` 传给 `retrievalInclude`。两项均从独立包的 `stream_client` 模块导入，只用于本地复核。
取消请求不带 `include`。后续 GET 或续读按各自的选择项检查，不能照搬这组常量。工具调用仍需独立授权和业务去重。

### 查回生成结果的概率

创建请求引用注册提示且需要核对继承的概率时，请保留当时选中的 `prompt.version` 原件。
[独立读取器](evidence/serve-prompt-scores-20261222/README.md)在 Python 用 `prompt_version`，Node 用 `promptVersion`。
将版本对象与原创建体分别传给读取、结果交付、查回和续读助手。即使请求未指定版本，原件也必须有具体版本号。
例如普通或 beta 的 JSON 查回可用以下写法。示例假定应用已保管 `version`、`body` 和响应 ID。

```python
reply = retrieve_stored_response(
    client, body, response_id=rid, beta=True, prompt_version=version,
    retrieval_include=["message.output_text.logprobs"])
```

```js
const reply = await retrieveStoredResponse(client, body, {
  responseId: rid, beta: true, promptVersion: version,
  retrievalInclude: ["message.output_text.logprobs"],
});
```

调用方省略 `top_logprobs` 或 `include` 时分别继承，显式空值清除相应模板值。正的候选数也启用生成概率。
生成概率和展示概率分别判断。请按实际来源设置读取选项。

| 本次结果从哪里取得 | 可见概率行的条件 |
|---|---|
| 前台直接生成、取消返回的完整资源 | 当时已生成概率。取消助手会检查完整资源 |
| 后台首次订阅 | 展开提示和覆盖选项后的 `include` 选中概率 |
| 按原键恢复，JSON 或 SSE | 原创建体自身的 `include` 选中概率。仅由模板选择时，查回投影仍为空 |
| 显式 GET 或后缀续读 | 当时生成过概率，且 GET 的 `include` 选中概率 |

专用助手自动选择上述投影。再次把结果交给通用助手时，按 GET 或原键恢复实际使用的选择项传
`retrieval_include` 或 `retrievalInclude`，未选时传空列表。再读取消回包时用[本地选择项](#核对取消返回的工具结果)。
排队或进行中也先核对提示版本和候选数。冲突时，不使用未确认的轮询 ID。

本地版本参数不会写入请求或授予工具权限。没有版本原件时沿用原有的显式选项检查，不能据此确认模板的实际要求。
签发检查点时绑定所选版本和有效概率设置。已有任务沿用原签发包和参数，不能从本次查回值重建版本证据。

带 `message.output_text.logprobs` 查回已存回答时，使用专用 JSON 或 SSE 助手核对
[原始分数与字节](evidence/serve-raw-probabilities-20261222/README.md)。
词元和候选的对数概率必须是有限非正数，转换后不能从非零变成零。每个字节为 0 至 255 的整数。
流中增量只含分数，完整内容中的字节可跨词元组成字符。已解码的 SDK 对象只可核对可见字段。
前台流中断后请用专用助手查回原 ID，并按原请求核实元数据、后台标志与工具设置。

### 续答前核对历史分段

用同一版本的 [Python 或 Node 源码助手](evidence/serve-history-content-parts-20261221/helpers.json)读取会话单项、会话列表或 Responses 输入页。检查失败时保留原始回执、工具执行记录和上次确认的游标。整页都通过且业务处理成功后再推进进度。

* 已提交的助手输入可以含文本和媒体。不要在同一条消息里混入生成的文本或拒答。工具结果是分段数组时按工具类型核对，字符串原样返回。函数历史中的文本可保留显式空缓存标记，不能把这一规则推广到自定义工具。
* 输出文本要带引用数组。每个位置从本段开头按 Unicode 码点计数。`中🌱` 的长度是 2。带区间的引用必须覆盖至少一个码点。要核对原始概率，请在读取时选择 `message.output_text.logprobs`。未选时，空数组无法证明原概率有效，已选时也可能没有记录。
* 使用 Node 22 或更高版本，并确认 `JSON.parse` 支持回调的 `context.source`。缺少数字原文时，读取助手会拒绝需要验证精度的数字。两端均拒绝分段内孤立的 Unicode 代理项和超出原生双精度范围的概率。
* 有些旧版回执按原键仍能查回，里面留下的异常引用或概率会导致当前助手拒绝读取。保留原件用于审计。核对来源、原始请求和工具结果后再决定能否续答。不要自行改写回执或重新执行工具。

[旧版原件与异常对照](evidence/serve-history-content-parts-20261221/README.md)区分业务读取和按键恢复。两端只检查收到的内容，无法恢复被隐藏的字段。工具参数的业务含义、授权和原件比对仍由应用负责。

### 提交历史游标前的检查

用同一提交的 [write_client 源码](evidence/serve-history-content-parts-20261221/helpers.json)、应用 Schema 和单文件 OpenAPI。读取助手会先核对整页外层、游标、每条记录的 ID、顶层必填字段、类型及枚举。任意一条失败就拒绝整页。处理成功后再保存进度。

| 原始入口 | 查回时注意 |
|---|---|
| 会话列表 | 自定义工具调用和结果不带 `status`，普通函数结果要求有状态。旧非助手消息可能保留历史阶段 |
| Responses 输入项 | 自定义工具调用与结果保留状态。输入消息可保留 `phase: null`，助手提交的输入分段也能读回。不能把生成文本和输入分段混作一条助手消息 |
| 多代理输入项 | 沿用原多代理选项。单独使用 `beta` 不会在助手中打开多代理字段。具名代理的消息、调用和结果按多代理合同核对 |

MCP 审批回执的 `request_id` 和 `approval_request_id` 必须相同。标准 JSON Schema 只检查这两个字段的形态。项目校验器通过 `x-q4t-approval-alias` 比较其值，源码助手也执行此检查。
[实录与反例](evidence/serve-history-page-fields-20261221/README.md)覆盖六版 SDK。嵌套消息按[历史分段](#续答前核对历史分段)核验。读页失败时保留前一页进度及已有回执，不要重放工具。

### 历史分页的字段选择

普通和 beta 输入项、会话列表均按每次发出请求时的 `include` 校验。字段之间不能互相授权。
例如 `include=["web_search_call.action.sources"]` 只选择网页来源，网页图片结果还要另选 `web_search_call.results`。

| 字段 | 未选择时的历史页 | 已选择时可读取的内容 |
|---|---|---|
| `file_search_call.results`、`web_search_call.results` | 缺省或 `null` | 已有的文件命中或网页图片结果数组 |
| `web_search_call.action.sources` | 移除 | 搜索动作已有的来源数组 |
| `code_interpreter_call.outputs` | `null` | 输出数组或 `null` |
| `computer_call_output.output.image_url` | 删除地址字段，保留已有的文件 ID | `image_url` 与 `file_id` 恰有一项 |
| `reasoning.encrypted_content` | 缺省或 `null` | 已有的密文字符串。该选择不改变压缩条目的同名字段 |
| `message.output_text.logprobs` | 空数组，旧记录可能省略 | 文本概率数组 |
| `message.input_image.image_url` | 原地址隐藏 | 详见[媒体规则](#历史分页中的媒体) |

选择字段不会补造未存的值。例如失败搜索可省略 `action`，显式 `null` 或未知动作会被拒绝。
只有 `search` 动作能返回选中的来源，`open_page` 和 `find_in_page` 不带来源列表。
同版完整源码还核对[文件检索、网页和解释器结果的成员](evidence/serve-history-tool-members-20261221/README.md)。
普通和 beta 输入页、会话列表及会话单项都使用公开的历史合同。
文件检索的查询为字符串数组，命中项可省略字段，属性可为 `null` 或值为字符串、数值、布尔量的映射。
即使属性名叫 `type` 或 `image_width`，也按属性值核对。
网页的来源项须有 `type: url` 和 `url`，图片结果须有 `image_url` 与 `source_website_url`。
尺寸可省略或为 `null`，有值时两端要求可精确表达的安全整数。解释器的日志或图片分别须带 `logs` 或 `url`。
通过这些检查仅说明可见数据符合字段约定。读取不会访问网址、取回文件内容或执行工具。
字段不合约时沿用最后提交的游标和回执，不自动请求下一页或重放工具。[原生投影和 SDK 回归](evidence/serve-history-selectors-20261221/README.md)

#### 查回动作、工具声明和代理身份

取同一提交的 [Python](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.py) 或 [Node](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/tools/serve_responses/write_client.mjs) 助手，检查动作、截图、待确认及已确认项、调用方、命令结果、推理摘要、工具和配置声明。
复现本次截图验收时，按[助手摘要](evidence/serve-history-screenshots-20261222/helpers.json)的 `after` 核对文件。
普通及 beta 输入页允许 MCP 错误为字符串。会话列表和单项中该字段可省略、为 `null` 或为合同中的错误对象。
多代理输入页的消息、调用及返回条目中，若 `agent` 为对象，必须有字符串 `agent_name`。
用[新版分页助手](evidence/serve-agent-page-arguments-20261222/README.md)读取时，
`multi_agent_call` 的 `arguments` 须为无重复字段的 JSON 对象文本。
调用与结果的 `call_id` 分别为 1 到 256 个 UTF-8 字节。两者可分在不同页。
一页检查失败时保留上一次确认的位置，核对原件后按同一路径、选择器和游标重读。
普通函数历史保留原始参数文本，读取成功不能据此执行工具。

[本版输入页](evidence/serve-projection-20261228/README.md)同时检查普通、beta 和多代理模式下各工具的可见调用 ID。
一般调用和程序父 ID 限 1 至 256 个 UTF-8 字节。计算机调用与截图的 ID 限 1 至 128 个英文字母、
数字、短横线或下划线。服务端工具搜索必须带 `call_id: null`，客户端搜索必须给出非空 ID。
函数结果允许省略目标，不能填空字符串或用条目 ID 猜测。会话归档仍可保留超过 256 字节的历史 ID。
单页不能证明跨页配对。按原调用与回填核对后再交付。
[截图来源](evidence/serve-history-screenshots-20261222/README.md)按每次读取的 `include` 检查，单项与分页相同。
未选地址时允许仅有 `type: computer_screenshot`，不能将它直接作为新截图提交。选中时必须有一个来源，未用的字段应省略，显式 `null` 会被拒绝。
文件 ID 限 1 至 128 个英文字母、数字、短横线或下划线。地址可为不带凭据的 HTTP(S)、非空 Base64 或带受支持图片类型的数据 URI。
检查只读取可见字段，不取图。旧服务曾允许双来源。默认视图可能只剩文件 ID，无法证明原件只有一个来源。
遇到冲突时保留游标并核对原始提交和授权，勿通过取消选择字段绕过检查或重新执行动作。

助手按公开字段核对搜索工具的图片选项、位置与域名。位置文本最多 256 个 UTF-8 字节，国家代码须为两位大写字母。
允许和排除的域名只用 ASCII 字母、数字、短横线和分隔点。每段 1 至 63 个字符，不能以短横线开头或结尾。总长最多 253 个字符，包含可选的最后一个点。
仅使用通用 JSON Schema 校验器时，应用还要检查 `x-q4t-max-utf8-bytes`。
用户提供的参数及模式内容按各自声明保留，不执行其中的规则。遇到坏页保留原件和已确认位置，不重做工具。
[核对记录与回退](evidence/serve-history-structured-20261221/README.md)

### 历史分页中的媒体

普通和 beta 输入项、会话列表均以发出这次请求时的 `include` 为准。图片、文件只在对应的消息或工具结果分段里校验。

| 分段 | 返回条件 |
|---|---|
| 消息中的 `input_image` | 默认隐藏原地址，已有的 `image_url` 显式为 `null`，文件 ID 保留。请求 `message.input_image.image_url` 后必须有一个可用格式的地址或文件 ID |
| `function_call_output` 和 `custom_tool_call_output` 数组中的图片 | 即使没有请求消息图片也要保留一个来源。字符串结果按原文处理 |
| 消息或上述工具结果的 `input_file` | `file_id`、`file_url`、`file_data` 三者只有一个非空值。允许零字节文件，`file_id: null` 不计入来源 |

Responses 的 `function_call_output` 也可能随回答进入绑定会话。它的图片可省略 `detail`，显式写成 `null` 则失败。
其中图片、文件的 `prompt_cache_breakpoint` 和文件的 `filename`、未选中的 `file_url` 或 `file_data` 可为 `null`。
消息或自定义工具结果不接受这些空值。空图片、错误的 Base64、来源冲突或不符合所选投影的地址会使本页失败。
Python 抛出 `ValueError`，Node 抛出 `TypeError`。
保留最后已提交的进度和已有回执。若要继续处理被隐藏的图片，使用受信的原文或所属条目引用。
助手不请求媒体，不判断文件访问权限和内容是否可解码，也不保证跨页一致。[六版 SDK 对照](evidence/serve-history-media-pages-20261221/README.md)

[应用 Schema](serve-application-v1.schema.json)和[单文件 OpenAPI](serve-openapi-bundle-v1.json)请取同一提交。
会话 GET 的单项和列表分别用 `conversation_item` 和 `conversation_items`。Responses 输入项用
`input_items_list`，多代理模式用 `agent_history_input_items_list`。单文件接口描述包含多代理的扩展类型。
直接追加返回 `conversation_append`。历史中可读的内容未必能直接追加，即使只传原 ID 也会按目标规则复核。
保留原有空值和缺省字段。标准 JSON Schema 不校验 Base64 末尾未使用的位，请配合项目校验器或相应客户端。
[原生写入与公开读取对照](evidence/serve-history-function-contract-20261221/README.md)

### 按 ID 查回会话单项

已有会话和条目 ID 时，用[同版源码助手](evidence/serve-history-content-parts-20261221/helpers.json)只取该条原件。
使用原租户的客户端和原 ID。按需要传 `include`，默认不选择附加字段。
下面三个例子各发送一次请求，按所用客户端选一个。

```python
from tools.serve_responses.write_client import read_conversation_item

row = read_conversation_item(client, conversation_id, item_id,
                             include=["message.input_image.image_url"])
```

```python
from tools.serve_responses.write_client import read_conversation_item_async

row = await read_conversation_item_async(async_client, conversation_id, item_id)
```

```js
import {readConversationItem} from './tools/serve_responses/write_client.mjs';

const row = await readConversationItem(client, conversationId, itemId, {
  include: ['message.input_image.image_url'],
});
```

助手要求 200、唯一 JSON 键、目标 ID 一致，核对 29 类条目的顶层字段、[选择投影](#历史分页的字段选择)和媒体来源。
本地 Shell 结果的 `call_id` 不能为空，MCP 审批的两个请求 ID 须一致。非助手消息可能保留[旧版阶段](evidence/serve-message-append-history-20261220/README.md)，不能照此新写。
调用方仍须核对原调用、嵌套内容和业务参数。只读查回不能确认此前丢失回包的写入，也不会执行工具。
[六版 SDK 首次结果](evidence/serve-conversation-item-read-20261221/README.md)覆盖断线、权限错误、找不到目标和损坏回包。
出错时保留原工具回执及已处理游标，按原目标决定是否再次读取。不要重做写入。
此入口随 write_client 源码交付，独立八文件包保持原样。

### 会话历史分页与重取

会话可以在翻页之间追加或移除条目。使用[同版源码助手](evidence/serve-history-content-parts-20261221/helpers.json)，
为一次读取保存身份、会话 ID、排序、页长、字段和按处理顺序排列的所有条目 ID。
首次读取传空列表。示例使用升序，`processed_ids` 和 `processedIds` 是上次处理成功后保存的列表。

```python
from tools.serve_responses.write_client import read_conversation_item_page

page = read_conversation_item_page(
    client, conversation_id, processed_ids=processed_ids, order="asc", limit=20)
```

```js
import {readConversationItemPage} from './tools/serve_responses/write_client.mjs';

const page = await readConversationItemPage(client, conversationId, {
  processedIds, order: 'asc', limit: 20,
});
```

Python 异步入口为 `read_conversation_item_page_async`。指定字段用 [`include`](#历史分页的字段选择)。
每次调用只取一页，用列表最后一个 ID 作 `after`。默认降序、每页 20 项，页长可为 1 到 100。
先核对内容，完成整页处理后再按原顺序追加所有 ID，并保存 `has_more`。工具历史不得触发执行。

| 读到的结果 | 建议操作 |
|---|---|
| 成功且 `has_more` 为假 | 保存进度，本次读完。空页也可以是合法结果，勿用空 ID 覆盖原进度 |
| 400 且 `param` 为 `after` | 保留进度，检查原会话和游标是否仍有效。不要自动从首页开始 |
| 返回已处理过的 ID，或一轮累计超过 4,096 项 | 助手拒绝本页。先核对会话变更与处理记录，保留未决状态 |
| [媒体来源或屏蔽不符](#历史分页中的媒体) | 保留原进度，核对请求的字段、原文或工具回执，不自动重读或执行工具 |
| 丢失响应、身份或资源错误 | 确认原身份和可见性，按原进度与选项显式重取，勿将 404 当成空页 |

每页只检查公开结构与进度，不保证多页快照。旧项若在读取前被删除、改序或重新挂接，客户端可能看不到变化。
需要确认写入归属时查原回执。参见[工具发现历史与变化回放](evidence/serve-conversation-pages-20261220/README.md)。

### 核对生成设置

从[独立包 `eff6b356b6c1`](evidence/serve-effective-settings-20261222/README.md)起，传完整原始创建体读取原生回包。保留模型、来源、工具记录和所有显式空值。
若设置冲突，保留原响应和已确认位置，暂停执行工具、回填或写入查询凭据。

| 未指定选项 | 无注册提示或代理设置时，本机回显 |
|---|---|
| `temperature`、`top_p` | 均为 1 |
| `instructions`、`truncation` | 分别为 `null` 和 `disabled` |
| `text.format`、`text.verbosity` | 普通文本格式，详略程度为 `medium` |
| `reasoning` | 强度 `medium`、历史 `all_turns`、模式 `standard`、摘要 `null` |
| `service_tier` | 当前本机实际使用 `default`。请求偏好可以不同 |

升级前已按 `xhigh` 排队的后台任务可能没有显式指定强度。仅当本地已独立保留当时的完整排队 JSON 时，
传入原响应 ID 和 Python 的 `legacy_queue` 或 Node 的 `legacyQueue`。使用原始创建体，保持原先省略、空 `reasoning` 或空 `effort` 的写法。
仅适用于未引用代理或会话的已存后台请求。引用注册提示时，按快照当时选定的版本核对，保留原请求中的版本写法和变量。
即使省略模型名，也按完整请求检查存储标志和元数据。每次读取、恢复、取消和交付都传同一份证据。
快照保存在应用本地，不放入 POST 或检查点。程序会核对上下文、元数据、模型、创建时间和当时的输出上限。
缺少可信快照时按当前默认值核对，若冲突则暂停交付。不要用刚查回的结果补造旧快照。

注册提示可提供省略的选项。显式传入 `text` 或 `reasoning` 时，整个同名对象替换模板中的值。
例如 `text` 只写格式时，详略程度仍取 `medium`。创建时不要给 `text`、`text.format` 或 `reasoning.mode` 传空值。
代理、会话与部署决定的未指定值须依据实际配置。只有时间戳的局部条目不能证明完整生成设置。

### Responses 的 beta 恢复与断点续读

对照[原请求和续流参数](#核对-responses-原请求和续流参数)核实流式 GET 与原键查回的区别。
先[固定原项目配置](#为一次写入或恢复保留原项目)，保留原操作的普通或 beta 入口。

**先检查客户端默认头。** 为 Responses 使用未预设 `OpenAI-Beta` 的客户端。
Python 同时检查 SDK 和底层 HTTP 客户端，Node 也请避免使用一次性迭代器配置默认头。
多代理头会改变按键查回的目标。即使原操作启用了多代理，也应逐次在调用时明确选择。
普通和 `?beta=true` 路径都适用。不要为绕过错误改动原始请求或在共享客户端上临时删除默认头。

[独立包 `61c6c2c05cb5`](evidence/serve-response-selector-headers-20261221/README.md)在查回、读取、续流和后台取消前拒绝默认选择。
使用[配套的写入助手](evidence/serve-response-selector-headers-20261221/helpers.json)保护创建、输入分页、删除、压缩和输入计数。
代理和自定义传输也须原样保留选择。已经发出的写入若选择不明，先查本地记录，不要直接重发。

从[独立包 `9603a2217f10`](evidence/serve-instructions-tools-20261222/README.md)起，JSON、SSE 和工具移交共用原请求中的调用范围。
只有 `instructions` 且无历史来源时，保留省略的 `input`。没有声明的调用不能交付。
普通新输入也会核对前台、存储、元数据和工具默认值。引用已存上下文时传入完整请求和相应的工具历史。
局部投影不能证明整份请求相符。若回包有冲突，保留原请求、签发包及最后确认的位置，暂停调用和回填。

从[独立包 `3132ed5e1a18`](evidence/serve-foreground-recovery-20261222/README.md)起，向 Python、Node 通用流读取器传入查回回调及完整的流式创建体。
有 `stream: true`，且 `input`、`instructions`、`previous_response_id`、`conversation`、`prompt` 任一非 null，或指定 `background: true` 时，首帧前绑定操作和工具约束。
前台默认 `background: false`、`store: true`、`metadata: {}`，只有 ID 的排队事件和冲突快照在推进游标前拒绝。已知排队的前台游标不能用于查回。
只给零散选项无法证明完整请求一致。Python 已解析回调无法核对转换前的数字，需使用专用助手或下文的原始查回对象。

用[独立包 `204d0e1eac77`](evidence/serve-response-tool-defaults-20261221/README.md)恢复已存请求时，传入完整创建体，原来省略的字段继续省略。
未指定注册提示时，省略 `tool_choice` 代表 `auto`，不能传 `null`。
`parallel_tool_calls` 和 `max_tool_calls` 省略或传 `null` 时分别回显 `true` 和 `null`。
若使用注册提示，省略的设置可能由模板提供。应用显式传入的空值仍按上述规则处理。
复用同一个游标对象可检查模板设置在断流前后是否一致。[检查点更新](evidence/serve-prompt-checkpoint-20261221/README.md)也会跨进程保留已观察的工具选择摘要、并行开关、次数上限及继承的格式类型。
已核对[实际输出上限](#恢复时核对实际输出上限)时使用 `q4t_rc6`，包含此前确认的约束。未见上限时，已核对[跨轮省略](#核对跨轮省略的推理条目)时使用 `q4t_rc5`，仍保留图像、归属和提示约束。其余情况下，已确认[图像策略](#核对-responses-图像上下文)时写入 `q4t_rc4`，继续保留归属和提示约束。以下为未见策略时的行为。未见归属字段时，有上述回显写入 `q4t_rc2`，无回显则写入 `q4t_rc1`。见到[响应归属](#恢复前核对响应归属)后写入 `q4t_rc3`，一并保留工具约束。次数上限省略时可稍后补充，已见 `null` 后不能变成数字。原生快照须保留已确认的格式类型。显式空格式和未知类型会中止读取。
数字位置和 `q4t_rc1` 不含这些回显，须自行比较。保留可信首个快照，另核对响应归属和实际权限。
[独立包 `af617a8eec20`](evidence/serve-prompt-tool-dispatch-20261221/README.md)还会按模板回显的选择、并行和次数限制核对实际输出。
模板禁用工具时不交付新的直接调用，已有程序的子调用按历史核对。普通新请求没有声明工具时，完整存储快照的 `tools` 应是空数组。不要提交 `tools: null`。
同名选择按全局、限定名、唯一短名的顺序匹配。模板要求调用工具时，普通文本不能代替工具动作。模板可能启用预热，只有目录或无输出且生成用量为零时，不应凭空生成调用或把空结果当作答案。
执行前核对本地声明、已批准的提示版本及执行记录。不要从回包导入工具权限。
遇到 `ResponseStreamProtocolError` 时，保留已确认的 ID、游标与原键。核对原始记录后从该游标续读，勿重新创建或执行工具。

[实机短验](evidence/serve-beta-live-20261219/README.md)覆盖 OpenAI Python SDK 3.55.1 同步客户端、
核验过的独立包和 rev794 主服务的私有实例。拿到 HTTP 头后未读到创建正文时，使用原键查回。
已收到首事件时保存序号 0，入口更换后用同一响应的游标继续。取消后按 ID 复核真实终态，
若原任务已完成，保留 completed 结果。

[异步实机对照](evidence/serve-beta-async-20261220/README.md)覆盖 OpenAI Python SDK 3.55.1
异步客户端和 Node SDK 7.47.0，使用独立包 `259d2e7fea06` 与 rev794 私有实例。
两端均核对了未读正文的按键查回、序号 0 续读、运行中取消、事后取消和跨客户拒绝。
写入使用同一源码中的单次助手。模型重启、其他版本及设备内置旧客户端需另查对应证据。

[新主备候选的随包检查](evidence/serve-paired-readers-20261223/README.md)使用两包各自的读写助手，覆盖 Python 3.55.1 同步、异步和 Node 7.47.0。三种入口都在入口进程更换后从序号 0 接续。取消时已生成的长度可能不同，按同一 ID 的最终读数核对正文和用量。两包分别验证，不能据此推断一次请求能跨模型重启。设备登记以[当前状态](STATUS.md)为准。

普通调用仍用默认参数。使用 beta 的应用要在首次提交前记下原客户端身份、幂等键、完整请求体、查询选择器和多代理设置。查询参数 `beta=true` 与请求头 `OpenAI-Beta: responses_multi_agent=v1` 各自生效。后者由 `multi_agent=True` 或 `multiAgent: true` 指定。两项都放在调用选项里。切换 beta 不会分配新的创建回执。

| 现有信息 | Python 同步入口 | Node 入口 |
|---|---|---|
| 已存请求的首次回复丢失，有原键及声明回执能力的服务 | `recover_stored_response` | `recoverStoredResponse` |
| 已知 ID，需要一次 JSON 读取 | `retrieve_stored_response` | `retrieveStoredResponse` |
| 已知 ID，原请求为流式，需要一次 SSE 续读 | `resume_stored_response` | `resumeStoredResponse` |
| 断点前的工具先后不明，需要独立复核 | `replay_stored_response` | `replayStoredResponse` |
| 已确认后台 ID，需要尝试一次取消 | `cancel_background_response` | `cancelBackgroundResponse` |

#### 查回前核对本地原件

按 ID 读取或用原创建键查回时，请带上原请求、已确认的响应 ID（如有）和独立保留的工具历史、审批提案及模板版本。用创建时的普通或 beta 入口。不要把本地原件写入请求体。

* 已知 ID 须为 `resp_` 后跟 1 至 123 个英文字母、数字、下划线或连字符。空串和其他错误格式在调用 SDK 前拒绝，异常不携带错误 ID。首次按键查询可省略 ID。
* 已知 ID 不能等于 `previous_response_id` 或任一已提供的程序派发 ID。即使没有指定工具选择，读取器也会在发送前核对原始程序、登记版本与回填结果。当前工具声明不能替代原始声明。
* 尚不知道 ID 时也先核对本地材料。只有收到回复才能发现的 ID 冲突只查询一次。协议异常不提供新的可用 ID，不能据此取消任务或回填工具。
* 若本地材料有误，从可信账本找回原件。不要换键重建、覆盖旧断点或删去证据重试。回退到上一版时，由应用在发送前完成这些核对。

[六版 SDK 的请求次数和断点对照](evidence/serve-response-local-target-20261223/README.md)涵盖普通 JSON 读取、原键查回、流式续读和取消。

#### 流式断点的任务归属

使用[独立包 `a7579b919d5d`](evidence/serve-stream-origin-20261222/README.md)恢复 Responses 流时，请保留原请求、已核实的响应 ID、原始工具派发和最后的可信游标。普通和 beta 入口相同。

1. 已知 ID 不能等于原请求的 `previous_response_id` 或已提供的原程序派发 ID。断点和已观察的终态也须对应请求指定的前序响应或会话。已有本地证据能判定冲突时，按键查回、续读和重放助手会在发送前报错。不要改用错误 ID 取消或提交结果。
2. 首次按键查回时若首帧与历史冲突，协议异常不提供新 ID。直接读取流时，显式 ID 可用于核对与回调查询，空游标在核实事件来源前不保存 ID。仅有 ID 的进度通知可省略上下文，终态须与请求一致。
3. 后续冲突保留已验证的位置。请核实租户和业务账本，用同一签发版本继续原任务。已经保存的旧断点若把上一条响应当作当前任务，先隔离该记录，再核实原始创建回执。请勿仅改写序号或重发创建。

#### 发送取消前核对本地记录

使用[独立包 `cd718d21ebdf`](evidence/serve-cancel-preflight-20261222/README.md)时，先从本租户账本确认后台任务 ID、取消意图和原始请求。
向上表的取消助手传入当时留存的 `tool_history` 和 `mcp_approval_requests`，Node 对应 `toolHistory` 和 `mcpApprovalRequests`。
若原始派发、已知历史、输入项引用、MCP 审批或原请求的格式根引用和审核模式冲突，助手会在发送前报错。
取消目标不能是原请求的 `previous_response_id`。有本轮审批决定时，按同一审批 ID 核实已知的目标、参数、历史决定和既有执行回执。工具返回结果后才发生的错误说明已经执行。中断项只比对已知目标和参数前缀，不能把中断或未说明原因的失败当作拒绝。
未提供历史时仍可取消。助手无法替应用证明隐藏记录或实际任务归属。

调用期间不修改业务账本。取消可能赶不上正常完成，按回执的实际状态处理。
若可能已经发送且没有可信回执，用同租户、原选择器和原响应 ID 显式查询一次，避免重发。

#### 按创建键或 ID 查回

五个 Python 入口均提供同名加 `_async` 的异步函数。以下示例分别演示不同中断点，假定已有客户端及原始请求 `body`。从实际服务读取 `capabilities`，使用原来的 `key`。查回失败或 409 结果未知时不重建任务。已知 ID 时请直接读取。

从[独立包 `1d2d281427a3`](evidence/serve-pending-ledger-20261222/README.md)起，查回 JSON 时请传入创建时的工具历史、原始派发与 MCP 审批记录。
助手先核对已有记录、格式引用、审核模式和任务 ID，再交出挂起结果。生成中已经发布的 MCP 调用、程序子调用与工具结果也要符合已有记录。参数只生成一部分时检查可见前缀，准备执行时检查完整参数。调用 ID 一经出现就不能和已知历史重复。工具搜索初始状态可以只有空参数对象，仍要符合原执行方式。取消终态即使输出为空，仍会核对本地审批。
应用仍需确认租户和历史中未提供的记录。
按创建键查回的 JSON 若未通过协议检查，错误中不会带上首次读到的响应 ID。已知 ID 的查询出错时仍保留原 ID。
当前 ID 不能等于上一条响应或已记录的原始派发。流式请求见[断点检查](#流式断点的任务归属)。

后台任务仍处于 queued 或 in_progress 时，Python 和 Node 查回助手会抛出
`ResponsePending`。保存异常的 `response_id` 和[轮询断点](#从后台轮询恢复同一条响应)，按应用的时间预算用同一租户和选择器查询该 ID。
不要重新提交创建。本次实机查回发生在后台完成后。

```python
from tools.serve_responses.stream_client import recover_stored_response

reply = recover_stored_response(
    client, body, key=key, capabilities=capabilities, beta=True)
```

```javascript
import { recoverStoredResponse } from './tools/serve_responses/stream_client.mjs';
const reply = await recoverStoredResponse(client, body, { key, capabilities, beta: true });
```

查回已存事件时，前台请求即使以 JSON 创建也能从头读取 SSE。后台任务须在创建时指定 `stream=true` 才可按 SSE 查回，否则使用 JSON。
保持原创建体不变，GET 的流式选择由读取器独立发送。前台 JSON 创建后续读只能用已核验的游标或其签发断点。
优先沿用已核验的 `cursor`。只有可信 ID 时，用 `ResponseStreamCursor(rid)` 或 `new ResponseStreamCursor(rid)` 从首事件开始。仅有序号不能重建此前的工具执行历史。保留已核验的原请求、工具历史与执行台账，按需传入原投影。已有终态时不再续读。

用本版从头读取后，普通和 beta 续读助手会在 GET 前核对原游标或签名检查点。
保留原始 `input`、本地引用资料和工具结果原文，包括字符串内部的空格。
传入原始创建 JSON，包括随机种子、上下文压缩、图片策略、访问方案和风格。保留省略和显式空值的区别。
即便同为 `q4t_rc1`，历史读端的校验内容也可能有差异。升级和回退均按任务固定签发版本。签发版需支持任务使用的检查点格式。
旧版未核对新增内容。遇到不一致保留原位置，勿自动降为数字游标或重复执行工具。
[版本对照和读端示例](evidence/serve-response-resume-input-20261220/README.md)列出了实际检查范围。

[续流事件检查](evidence/serve-responses-progress-20261219/README.md)适用于原游标及其签名检查点。
若断点只确认到创建、排队或运行进度，收到终态时仍须有对应的输出事件。
即使序号连续，缺少工具、消息或启用的音频事件也可能导致协议错误。此时保留原检查点，
不要执行终态中的调用，也不要重复创建。可从该位置重取完整事件，或按 ID 独立核对已存资源。
仅凭旧数字位置恢复时，只能检查可见区间。自动执行前仍须根据业务台账排除重复。

```python
from tools.serve_responses.stream_client import resume_stored_response

reply = resume_stored_response(client, body, cursor=cursor, beta=True)
```

```javascript
import { resumeStoredResponse } from './tools/serve_responses/stream_client.mjs';
const reply = await resumeStoredResponse(client, body, { cursor, beta: true });
```

恢复助手会关闭本次 SDK 自动重试和 HTTP 跳转。旧版缺少命名资源时，用普通资源方法显式传入同一选择器。取消失败后只读确认状态。Python beta 结果可能没有 `output_text` 便捷属性，请按 `output` 中的条目类型读取消息。

[类型化结果与视频回填](evidence/serve-tool-video-20261220/README.md)已在原生服务从事件 0 后续读到事件 28。
六版 SDK 用真实响应离线复核普通及 beta 的四种读法。连接中断后用原 ID 读取，避免再次提交工具结果。
若接口已明确拒绝缺项，按[并行回填说明](APPLICATION_SERVICE.md#responses-并行工具的图像与视频结果)核对错误位置和原调用。

首次写入可用[单次写入](#单次写入)副本调用 `beta.responses` 的对应方法。通用方法使用固定的相对路径，如 `/responses?beta=true`。助手仅接受创建、取消、删除、独立压缩和计数对应的固定方法与查询组合，不再叠加查询。旧版通用 GET 分页时，Python 用 `options={"params": {"beta": "true", "order": "asc", "limit": 1}}`，Node 用 `{query:{beta:"true",order:"asc",limit:1}}`，翻页时把 `after` 放入同一个对象。路径写作 `/responses/{response_id}/input_items`，替换实际 ID。Python 2.8.1 会在追加分页参数时覆盖路径中自带的查询。

[检查 7 个 beta 方法的覆盖范围](evidence/serve-sdk-beta-recovery-20261219/README.md)。查看具体 SDK 时先选完整查询，再查发送次数与结果。

### 恢复前核对响应归属

[独立包 `3c96a0e1853d`](evidence/serve-response-checkpoint-identity-20261221/README.md)会对照原流的创建时间、模型、父响应和会话。
未传游标时也核对同一次读取中的进度与终态，冲突不会触发额外查回。保存已核验的游标时，观察到任一归属字段就把已确认值的摘要写入 `q4t_rc3`，已确认图像策略时一并写入 `q4t_rc4`。已确认跨轮省略状态时，`q4t_rc5` 同时保留这些约束。收到实际输出上限时 `q4t_rc6` 还会记录该值。进度快照未给出某项时可以稍后补充，已明确为空的父响应或会话不能换为其他 ID。
Python 和 Node 用原请求及相同的签发环境恢复。若续读、查回或完整回放与已知身份冲突，停止派发，保留最后确认位置和执行记录，核对业务来源。

保留各任务的原签发包。回退至 `f1ea1a6752fd` 后仍用新端处理已签发的 `q4t_rc3`。用数字位置、`q4t_rc1` 或 `q4t_rc2` 恢复时，应用自行比对可信快照的归属。
读端无法确认从未见过的字段，不能从响应内容推断用户权限。

### 按原 ID 复核工具事件顺序

当函数与文件搜索或 MCP 的先后顺序会影响参数要求，而断点已经跳过相关事件时，
请在认领前[重放完整事件](evidence/serve-stored-tool-order-20261221/README.md)。
提供 `observed` 时，[独立包 `a63a965ba27d`](evidence/serve-replay-operation-20261222/README.md) 和同版源码先把本地终态与原请求核对。
原请求省略或传 `null` 的 `metadata`、`background` 和 `store` 分别按 `{}`、`false` 和 `true` 处理。
本地完整终态必须保留这三个实际返回值。标签顺序不影响核对。缺失、类型错误或内容不同会在 GET 前报错。
暂停工具派发，保留原件和检查点核对任务，勿自行补造标签或标志。

通过本地检查后，重放另发一次 GET，从 0 号 `response.created` 起核对同一响应，保留传入的游标。
原有续读仍只看可见事件，不会自动增加请求。

继续核对原终态的[完成时间、业务与审核用量、缓存和推理明细、实际指令与采样等设置](evidence/serve-replay-accounting-20261222/README.md)。
即使总量不变，输入与输出各自的用量也要相符。`in-memory` 与 `in_memory` 表示同一缓存策略。
出现冲突时请暂停入账并保留原始结果。重放只复核同一操作，不能再记一次用量。

继续核对[错误、截断详情及工具扩展字段](evidence/serve-replay-diagnostics-20261222/README.md)。
例如，同一响应先后给出 `max_output_tokens` 和 `content_filter` 时，重放会报冲突。
外层诊断字段省略或为 `null` 都表示没有该项诊断。诊断对象内部的字段和值须一致。
冲突时保留原响应、事件及检查点，核对来源。不能用第二次的错误更新业务状态，也不要自动重发请求或工具。

下例中的 `reply` 是已经收到的终态。终态游标必须同时提供这份原结果。
若通过 JSON 查到终态，也请传入。尚未收到终态且游标未结束时可省略 `observed`。
沿用原客户端身份、原始流式正文、普通或 beta 选择、同一返回字段及本地历史。
下例为 beta 请求，不含继承历史。

```python
from tools.serve_responses.stream_client import replay_stored_response

checked = replay_stored_response(client, body, cursor=cursor, observed=reply, beta=True)
```

```javascript
import { replayStoredResponse } from './tools/serve_responses/stream_client.mjs';
const checked = await replayStoredResponse(client, body, { cursor, observed: reply, beta: true });
```

只对复核通过的 `checked` 继续做[本地工具认领](#responses-向业务交付工具参数)。
回放会对照父响应、会话、模型、创建时间，以及已有的调用 ID、顺序和参数原文。
即使工具来自注册提示，已完成的函数调用也须有相应的流事件。应用仍须核实身份、权限和原执行台账。
不要重复执行或回填已完成的调用。记录过期、事件缺失、响应不符或传输失败时暂停派发，保留原操作。
仅有数字位置的游标不含请求绑定。恢复旧检查点时仍需保留模板首个快照。
旧独立包 `278304ac7d74` 和 rev794 随包版本需要应用自行核对完整事件。

### 代理调用和子代理回答

用[独立包 `ebe6f191b535`](evidence/serve-agent-output-owners-20261222/README.md)或同版源码，传原请求、响应 ID 和实际读取选项。
调用、结果及其事件的署名只含 `agent_name`。主消息可以没有署名。调用和结果的条目 ID、调用 ID 各为 1 至 256 个 UTF-8 字节。
调用与结果不能带 `status`，显式传空也会被拒绝。原文中有额外字段时，保留未经 SDK 转换的回包以便对账。

子代理可以有多层路径。等待期间已看到目标回答时，等待结果须带一致的完成状态和单项正文或拒答。
多段或空的子消息不能证明结果正确。主消息可以分段。若出现中断，可能只留下调用。保留该调用的参数和未决状态，
核对执行记录后再决定如何处理。若身份冲突，停止交付，保留原检查点和事件，不重发工具或创建请求。
已确认过的前缀缺失时，按[完整重放步骤](#按原-id-复核工具事件顺序)另查。取消只查已存结果。

### 失败或截断时核对已见调用

在同一次 `read_response_terminal` 或 `readResponseTerminal` 读取中，失败、截断和取消查回
都要核对已见普通函数及自定义工具的调用身份、位置、输入片段和已结束状态。
参数尚未写完也可以保留诊断。`response_client_calls` 和 `responseClientCalls` 对非成功响应返回空列表。
请另查执行台账，不能据此认定外部动作未发生。

若读到冲突，保留原检查点和原始事件，先对账。只拿到独立的最小失败记录时，仍可查看错误，
但没有足够的证据证明之前看见的调用与结果一致。详见[两版对照与回退](evidence/serve-interrupted-call-20261219/README.md)。

### 托管检索或执行已返回后发生中断

按响应 ID 及原游标接续读取。文件或网页检索、程序、命令、解释器和会话内置工具等已收到的
结束条目须在同一位置保留身份和结果。查回发生冲突时保留原记录，不把该终态写入业务历史。
工具发现结果中的 MCP 审批规则和允许工具列表也须保持一致。
对 `defer_loading` 的 MCP，保留可见的搜索调用、结果和追加声明。只有已生效的服务可以列出目录并申请审批。
本轮重新发现同名服务时，按本轮原声明核对目标及策略。只有旧目录不能证明已启用。仅有上一轮 ID 或封存程序仍在执行时，
先核实不可见历史。切换同名服务的目标或策略后，先核对新目录。并行时同批待审批提案可能在搜索结果后才到，
这类提案按旧目录和原策略核对。带上一轮 ID 时，保留本轮显式追加的声明和目录，才能核实这批旧提案。
普通直接调用不能借此使用过期目录。详见[延迟加载与回退](evidence/serve-deferred-mcp-20261220/README.md)。
未收到的条目不能仅凭失败推断是否执行。见[原生查询与断点对照](evidence/serve-mcp-interrupted-20261219/README.md)。

保留原请求和已见的工具声明，供[工具发现中断核对](evidence/serve-discovery-interruptions-20261220/README.md)使用。
已完成的服务器搜索必须按顺序有对应结果。未执行的搜索或等待客户端回填的调用可以没有服务器结果。
失败或取消后，空参数可能只代表搜索刚开始。读取器会比较可见的命名空间、函数参数、严格性及自定义格式。
只有上一轮 ID 时无法据此恢复隐藏声明。回退到 `abf5ea204622` 时需自行做这组核对。
客户端搜索省略参数声明时使用对象。显式声明可用数组、标量或空值。按原始 JSON 留存参数，
执行前按完整声明核验，尤其是超出 SDK 精确表示范围的数字。服务器搜索最多 16 个路径，
每个路径最多 256 个字符，实际执行时每个路径还受 256 字节限制。

在 `response.output_item.done` 之前断线时，保留原始流和最后的安全游标，按原 ID 查回。
新版会核对已见命令、代码解释器输入和输出通道。收到 `response.shell_call_output_content.done`
才表明这一行已写入结果。若末行只有增量，中断条目可能没有这行，不能据此重发命令。
已写入的行如被删除或内容冲突，读取器拒绝该记录，不提交异常终态。
从解释器的 `in_progress` 事件续读时，代码必须从首字符开始。若在代码增量中途接入，
只能核对可见片段。非成功记录中的命令或解释器条目也必须已停止。
直接托管和程序托管的历史结果省略上限时仍受原调用约束，同一派发不能重复核销。
回退到 `3d1bd144a411` 需另行检查这些片段和历史记录。[六版 SDK 对照](evidence/serve-shell-fragments-20261220/README.md)

### 跨轮核对工具调用

[独立包 `cc4162a9b158`](evidence/serve-call-history-20261220/README.md) 对成功终态中的新动作核对本轮输入已有的调用 ID。
例如，已回填 `call_1` 后，再收到条目 ID 不同、调用 ID 仍为 `call_1` 的函数或自定义工具时，
两端都会报协议错误，保留最后安全游标。即使这次动作是异步的，也不会同时交出独立答复。
新 ID 可以再次请求相同参数，执行前仍应与业务记录核对。

将同一份原始创建请求传入读取器和提取助手。使用条目引用或封存窗口时，把已确认的原件作为
`tool_history`（Node 用 `toolHistory`）传给每次读取与恢复，勿并入请求体。
只传上一轮 ID 或未解析的引用，无法检查被隐藏的调用。客户端不会找回应用在其他地方执行的记录。
已有回填可结束原程序，不能据此再次派发同一个子调用。

本地命令有两种标识。后续的 `local_shell_call` 不能将先前命令的条目 ID 用作新调用 ID，
也不能反向复用。旧式结果只有条目 ID 时，保留该 ID 作为可见别名。普通函数的条目 ID 不适用这条规则。
按键或按 ID 查回助手在发请求前复制本地历史及 MCP 审批原件。自行获取 SDK 流时，
调用方应在发送前保存独立副本，并向读取和提取助手传递同一份可信内容。

游标摘要还会绑定历史中的 MCP 调用、程序调用方和旧式本地命令结果的条目 ID。旧游标无法继续时，保留原始请求和执行记录，
用生成它的包续读并手动核实跨轮身份，或按同一响应 ID 在新版中查询完整资源。
不要通过清空摘要或只传数字位置来跳过核对。回退到 `0665e2462fe0` 时由应用自行核查跨轮调用键。

### 托管命令结果的归属

直接运行的命令和本轮新程序的子调用都应先有 `shell_call`，再有对应的 `shell_call_output`。
读取器会在返回结构化答案前核对，整轮失败或中断时也会检查已经完成的结果。
只有先前程序的挂起调用可以单独补发结果。传入原始请求，引用过往条目时可一并传入本地保存的
`tool_history`（Node 为 `toolHistory`）。可见历史会核对父程序、调用 ID、命令条数、输出上限和超时条件。
只给 `previous_response_id` 时，客户端无法证明隐藏的命令及其约束。

新建程序与直接调用要符合本轮声明的执行环境。省略环境时使用托管工作区。
每个程序在多次派发和补发时都沿用自己的封存工作区。恢复时若重声明 shell，环境和使用权限应保持一致。
保存程序子调用时保留 `environment` 的 `local` 或 `container_reference` 对象和对应容器 ID。
缺失或 `null` 会使程序历史无法核对。直接归档没有该要求。
已知仍有未结命令时，父程序不能先报告成功。历史结果的调用方和状态也要匹配。
游标摘要现包含可见调用 ID、命令约束及已消费记录。旧任务的摘要若不匹配，
用生成游标的版本和原始请求续读，或在新版按同一 ID 查询完整资源并核对原记录。
不要删除摘要或只保留数字位置来绕过冲突。

若抛出 `ResponseStreamProtocolError`，保留原记录和最后的安全游标，按同一响应 ID 查回核对。
不要重发命令。旧包 `259d2e7fea06` 不具备此检查，回退时需由应用单独对账。
[六版 SDK 对照](evidence/serve-shell-receipt-ownership-20261220/README.md)

### 提交 MCP 审批决定

按客户、原服务配置和响应 ID 取出用户实际审阅的提案快照。应用先核实授权和未决记录。
Python 的 `response_mcp_decisions` 和 Node 的 `responseMcpDecisions`
按[示例](../tools/serve_responses/README.md#preparing-mcp-decisions)检查原请求、已完成响应和每条决定。
只传明确选择的 1 至 64 项，逐条给布尔值。工具同名也要分别按提案 ID、服务标签、名称和参数原文核对。
一份回包中同一审批 ID 同时出现提案和调用回执时，停止提交并核对执行记录。仅有上一轮 ID 时也适用。
原生 Responses 请求允许只用 `instructions` 提供指令，此时保留 `input` 缺省。同一批声明的服务标签必须唯一。
响应 ID 和提案 ID 只使用 1 至 128 个 ASCII 字母、数字、下划线或连字符。已在输入中引用的条目 ID 不能再用于新提案。
原生压缩条目的 ID 缺省时也核对封装中的可见 ID。只有服务端能确认封装内容。

助手在本地按提案顺序生成 `input`。未选择的提案不产生决定。另存 `mcp_approval_requests`
或 `mcpApprovalRequests` 供下一轮读取和查回。不要将本地选项发给服务端。
在首次写入前另核对续接目标、声明、权限、调用预算和其他待回填项。按[单次写入](#单次写入)发送，
保留原始正文和键。丢失确认后按[恢复步骤](#responses-的-beta-恢复与断点续读)只查回，
不再次审批。[六版 SDK 记录](evidence/serve-mcp-review-submission-20261221/README.md)

### 整轮中断后的 MCP 对账

保留原始执行回执，按原会话或前序响应传入 `tool_history`（Node 为 `toolHistory`）。
[新版读取器](evidence/serve-mcp-prior-20261222/README.md)核对相同审批 ID 已有的调用 ID、服务、名称、参数原文、
状态和可见的结果或错误。审批决定条目的 ID 和理由可以随提交变化。单次执行的结果不能因此被替换。
冲突时报协议错误。保留原回执和最后确认的位置，向工具执行方对账。只有部分历史时无法核对未显示的结果。

把本轮原始请求交给 Python 或 Node 的 Responses 读取器。若通过上一轮 ID 续接审批，
在客户端传入[原始提案](../tools/serve_responses/README.md#checking-an-mcp-approval-result)。
缺少原提案时，仅能按可见字段核对，无法确认原参数全文。

显式提交 `tools` 时，按原顺序核对函数、自定义工具和 MCP。MCP 比对服务标签、说明、工具过滤条件、
审批规则、允许调用方和延迟加载。明确提供的 URL、连接器或隧道也须匹配。凭据和请求头不得回显。
精简通知可省略声明。请求里已删除的目标不能据此核实。发现冲突时停止移交，保留最后确认的游标。
该核对不代表授权执行。

整轮失败、截断或取消后，远端工具可能已经执行。核对事件和同一响应 ID 的记录。
读取器会比较已见目录、提案、调用归属、参数及工具结果，拒绝把拒批改成执行成功。
程序子调用也须遵守本轮可见的调用方限制和强制审批。拒批回执须带相应审批 ID。
启用并行时，等待客户端回填的程序和独立的直接审批提案可以同时出现。
中断时允许只有部分参数或尚无执行记录。发生冲突时保留游标和原始事件，向执行方核实。
结果未知时不要再次提交审批或调用工具。详见[六版 SDK 对照](evidence/serve-mcp-interrupted-20261219/README.md)。

### 已收到文字后响应失败

用原始请求并传入 `stream=true`，让 Python 的 `read_response_terminal`、异步版本或
Node 的 `readResponseTerminal` 核对已经收到的正文、拒答、推理与摘要、引用及归属。
失败可能发生在任意片段，不要求补齐结束事件。读到一致的 `failed` 仍表示业务失败，
不要把部分输出当成完整回答。若记录冲突，保留原流和检查点，不把冲突内容写入历史。

裁剪后的引用若附有发言者，终态须与其一致。旧事件没提供姓名时，只核对可见字段。单独读取最小失败记录不能还原历史。
对已见的引用和请求返回的词元概率，取消查回也会核对。见[错误对照与回退](evidence/serve-failed-messages-20261219/README.md)。

```bash
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --summary
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --method GET --path '/responses/{response_id}?beta=true'
python3 -IB tools/serve_audit/stored_write_matrix.py --method GET \
  --path '/v1/responses/{response_id}?beta=true' --operation resume_async
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --single-attempt-only --sdk node-7.47.0
```

### 结构化回答与过程消息

原请求指定 `json_object` 或 `json_schema` 时，Python 用
`response_structured_text(resource, request=body)`，Node 用
`responseStructuredText(resource, { request: body })` 取主助手的最终 JSON。
例如先收到 `commentary` 的版本 791，再收到 `final_answer` 的版本 792，只提取后者。
无阶段或阶段为 `null` 的单一回答仍可用。SDK 的 `output_text` 可能合并过程消息和子代理文字。
若仅有待处理工具、预热、最终拒答或非成功状态，没有回答时返回空值。

[独立包 `7c60c6bdb3f8`](evidence/serve-structured-refusal-20261221/README.md) 还会检查主助手的过程消息。
其中只要有 `refusal` 片段，即便后续 JSON 通过 schema 检查，提取结果也是 Python 的 `None` 或 Node 的 `null`。
子助手单独拒答不会抹去主助手的有效答案。检查原始资源的 `output` 和 `status` 区分拒答、工具待办和未完成。
服务端 `completed` 仅说明处理结束。保留已核实的拒答和游标，不用聚合文本补答案。

[终态检查](evidence/serve-structured-dispatch-20261220/README.md)在交出任何动作前核对同一响应的其他条目。完整回包中有未知类型、
已经带结果的同一客户端调用，或主助手最终答复、拒答与同步待办同时出现时，停止并保留原操作。
对[普通文本](evidence/serve-response-action-refusal-20261220/README.md)，无阶段或阶段为 `null` 的说明文字可以与工具同轮出现。
主助手明确给出的 `final_answer` 或任意阶段的拒答均须核对。过程更新不能用来包装拒答。
工具调用有冲突时，不执行、不确认终态，按上次确认位置和原始记录核实。子代理的拒答单独处理。
进度快照不能夹带拒答。交给流读取器时传入含 `stream: true` 的原请求。旧式通知只能核对已见拒答的位置、
消息和归属，无法核对完整正文或证明未收到的片段。不要只凭旧式通知执行工具。
待办之间不能共用调用 ID。结果和审批的归属字段不能显式传入空串。工具结果和审批从首次出现起不得更换归属或内容。
进度事件不能夹带工具。完整压缩流依次检查空开场、同一条目的压缩进度和非空结果。
只查最终资源或从数字位置续读时，仍需保留本地已见记录，单靠后缀无法核对之前的事件。
所有待办都是明确的异步函数或自定义工具时，后续可有独立答复。答复不能证明工具已执行。
保留原始创建请求，核对调用 ID 和本地执行记录后再操作。缺少原请求时不能恢复声明约束。
回退到 `7de5ebd670d9` 时由调用方另行检查上述冲突。
只有过程更新、多个主回答或主回答后再跟过程更新，均不能作为成功的结构化回答。
每轮最多 512 个输出条目，已给出的 ID 不得重复。精简消息可以省略 ID，显式无效 ID 会被拒绝。

读取器对照已见的明确阶段、条目 ID、位置和消息归属。断线后按同 ID 查回发生冲突时会抛协议错误，
保留上次安全断点并核对原记录，不重发创建请求。只给数字断点时只能核对本次收到的部分。
详见[六版 SDK 对照和源码示例](evidence/serve-structured-phase-20261219/README.md)。

### 会话追加查回与原结果

**计算机动作和截图**　[独立包 `7e8b183700cb`](evidence/serve-screenshot-write-receipts-20261222/README.md) 和同版源码可用下方的工具原件选项查回两类记录。
使用同一租户已独立确认的会话条目。动作与截图各有自己的条目 ID，可以只传一项。要同时核对两项时都应保留。

- 显式追加截图时，原请求必须有一个合法文件 ID 或图片来源。默认隐藏地址时，仍会先检查原请求。
- 按 ID 引用时，调用方留存的完整地址可以用于原本隐藏地址的查回。比对时按原目标的 `include` 隐藏，不把原件加到请求里。原目标选中了地址、留存的截图却只剩类型时，查回前即停止，先找回当时的原件。
- 只有条目 ID 时，只能检查可见内容。即使有完整原件，默认回包也无法证明隐藏的网址与原文相同。查回旧记录不授予工具执行权限。保留原键和回执，勿为补看地址改写查回路径。
- 使用官方 SDK 保留的原始响应进行数值检查。只返回已解析对象的自定义传输无法发现被舍入的动作坐标。

**按 ID 追加并保留了原件**　[消息引用检查](evidence/serve-reference-message-lookup-20261220/README.md)支持 Python 的
`stored_message_items` 和 Node 的 `storedMessageItems`。向下方的查回函数传入同一租户此前可信读取的完整公开消息列表。
每条消息必须唯一对应原请求中的一条 ID 引用。原件只在本地核对，不放进请求正文，不用待查回包充当原件。

- 同时核对工具和消息时，分开传两份列表。每份可选，用到的列表不能空，合计最多 20 条，ID 不重复。
- 保留原来的分段、角色、阶段与状态，输出文本也保留 `annotations` 与 `logprobs`。更早版本的错误元数据只能用于原操作核对。
- 原件中有公开地址或 token 概率时，读取器按原追加地址上的 `include` 选择字段。已隐藏的内容无法由本地恢复。
  未提供原件的引用仍只能检查条目 ID 与公开结构。同 ID 替换内容可能无法发现，早期元数据也可能被拒绝。
- 旧 Node 可能忽略未知选项。需要此保证时先验包。查询发生冲突或失败时保留原操作，不自动补写。

**查回以前版本写入的消息**　[历史消息核对](evidence/serve-message-append-history-20261220/README.md)按只查合同判断原消息。
保留角色、类型、分段与阶段原值，包括省略和显式 `null` 的区别。旧版用户、开发者或系统消息带
`commentary` 或 `final_answer` 时，仍可按原键核对已有回执。当前写入禁止这些组合。
旧版助手输出中已保存的引用位置和 token 概率也须原样保留。查回成功后仍须单独判断能否续聊。
仅按条目 ID 引用时，不要添加角色或正文等字段。`type` 可以省略、为 `null` 或为 `item_reference`。
收到协议错误时保留原键和未决状态，不要删除阶段或改写内容后重发。

**追加的消息包含图片或文件**　[媒体核对](evidence/serve-explicit-media-receipts-20261220/README.md)核对显式消息的媒体来源。
保留提交前的原始图片和文件字段，尤其是未选择 `message.input_image.image_url` 时。
回包中的空地址可能表示隐藏。只提供条目 ID 时，读取器只能核对公开字段。
原始消息须提供一个有效来源。空文件可用，图片的内联数据不能为空。
函数与自定义工具数组结果使用其实际来源。字符串结果按原文比较。
遇到 `ResponseStreamProtocolError` 时保留原键和未决状态，先核对会话与原始请求，禁止自动补写。


向 `/v1/conversations/{conversation_id}/items` 追加已存工具条目后断线，
先核对服务已声明支持该路径的 `stored_write_receipts`。沿用原客户端身份、完整目标
（含查询串）、正文和操作键。若只提交了条目 ID 或省略了 `call_id`，可额外核对同一所有者
此前已确认的公开记录。用[独立包](#生成与复核独立包)中的读取器执行一次查回。
按运行环境选择下面一个入口。

```python
from tools.serve_responses.stream_client import recover_stored_write

page = recover_stored_write(
    client, target, body, key=original_key, capabilities=capabilities,
    stored_tool_items=original_items,
)
```

Python 异步调用改为导入并 `await recover_stored_write_async(...)`，参数相同。

```js
import { recoverStoredWrite } from './tools/serve_responses/stream_client.mjs'

const page = await recoverStoredWrite(client, target, body, {
  key: originalKey, capabilities, storedToolItems: originalItems
})
```

新增的函数结果若没有条目 ID，而且 `call_id` 缺省或为 null，[两端读取器](evidence/serve-implicit-targets-20261220/README.md)会检查同页此前的调用。
若函数或自定义工具重复使用调用键，或已知函数由不同父程序回填，后续自动匹配会被拒绝，即使结果指定了另一个函数名。
如果推断出同页以外的直接调用，同一键不能在本页另有直接调用或结果。
同一页有多项自动匹配时，后面的结果可能证明先前已有两个符合条件的待答调用，此时整页查回失败。
同名的并行调用宜在首次提交时给出明确的 `call_id`。
已明确给出目标的结果仍可先于调用。页外的原调用须由应用核对。查回失败时保留未决记录，勿改键重试或重做工具。
回退至 `cc4162a9b158` 时应用还须自行核对这些歧义。

工具原记录只在本地比对，不能从待核对的回执反推。使用工具选项时提供 1 至 20 条会话公开记录，
每个 ID 只出现一次且在本次请求中可找到。可混合以下 17 类。

| 原记录 | 核对内容 |
|---|---|
| `computer_call` 和 `computer_call_output` | 动作及顺序、待确认与已确认项、状态、调用标识、可见截图来源。会话可以保存无法直接执行的历史片段。仅公开历史允许截图结果带 `created_by` 或 `failed` 状态。 |
| `function_call` 和 `function_call_output` | 原 ID、`call_id`、状态、参数或结果、其他原字段。保留已存的调用方与异步标记 |
| `custom_tool_call` 和 `custom_tool_call_output` | 调用、输入和结果。使用会话页，勿添加该视图没有的 `status` 和 `created_by` |
| `mcp_approval_request` 和 `mcp_approval_response` | 服务器、工具与参数、同意或拒绝及原因。保留决定中的 `request_id` 和 `approval_request_id`，二者必须相同 |
| `shell_call` 和 `shell_call_output` | 执行环境、命令、超时、输出上限和每行结果。原件包含会话页补齐的可空字段，如 `action.timeout_ms` |
| `apply_patch_call` 和 `apply_patch_call_output` | 操作类型、路径、补丁内容、状态和结果。结果文本省略、空值、空字符串按原样区分 |
| `local_shell_call` 和 `local_shell_call_output` | 参数列表、环境变量、用户、工作目录及结果。用公开记录中的 `call_id`，不要从条目 ID 猜测 |
| `tool_search_call` 和 `tool_search_output` | 执行方、状态、原始 JSON 参数和结果中的嵌套声明。保留 `call_id` 键，值可为空 |
| `additional_tools` | 角色和完整公开工具列表。顶层函数保留会话页补齐的 `parameters` 和 `strict`，命名空间内按原样保留 |

函数、自定义工具、命令和补丁需要非空的 `call_id`。查回按原值核对，勿截断或改写。
只留存会话公开视图，勿附带 MCP 私有请求头或授权值。保留工具自定义参数中碰巧同名的属性。
会话存储可保留超过 256 字节的调用 ID，继续生成时仍受 256 字节限制。
仅提供的条目会按原记录核对。若要同时确认审批请求和决定，请两条都提供。
省略此选项或传空值时仍只核对可见字段，无法从 ID 推知原目标。记录冲突会抛出
`ResponseStreamProtocolError`。查回只附加 `q4t_replay_only: true`，结果未知时保留原记录，
不要再次追加或执行工具。局部归档允许只保存结果，查回不能证明对应操作可以执行。
[搜索和补充声明对照](evidence/serve-appended-discovery-20261220/README.md)使用 `c4c7f2924e38`。
回退到 `ce0b23fbcf3a` 时须自行核对这三类，仅向助手传入其余 12 类。
[命令和补丁对照](evidence/serve-appended-actions-20261220/README.md)使用 `abf5ea204622`。
旧包 `8b83d095098b` 只接受[原六类](evidence/serve-original-result-recovery-20261219/README.md)，
需由应用另行核对命令和补丁。更早的 `9e8691156593` 在 Node 忽略这个选项，Python 不接受该参数。

### 按操作选择恢复方式

使用 rev796 查回文件、上传会话及分片创建结果时，保存首次提交的客户、键、原始内容和操作路径。
继续使用[单次写入](#单次写入)，保留未知结果并查明原因。创建回执不等于删除、完成或取消回执。
下方独立包验证记录按当时的服务版本解读。rev794 的限制适用于仍固定旧版的用户。

Batch 的 [metadata 约束](SERVE_ACCESS.md#batch-提交查询与丢失响应恢复)已与原生解析对齐。
使用引用版 OpenAPI 时同时更新应用 Schema。内嵌版直接使用同版完整文件。
旧合同可能在创建或读回时误拒空键，重放时保留原始字段。

[已知 Batch ID](SERVE_ACCESS.md#已知-batch-id-时读取任务和文件信息)时使用同版源码按 ID 读取。任务未完成时保留 ID，失败时查诊断。有结果的终态再核对文件元数据。Python 同步、异步和 Node 共 [790 组离线 SDK 对照](evidence/serve-batch-snapshot-20261221/README.md)，其中 90 组继续核对到结果行。只需元数据时用该入口。

要[一次取回所有文件和索引](SERVE_ACCESS.md#一次取回-batch-文件和行索引)，用 Python 的 `read_batch_results`、`read_batch_results_async` 或 Node 的 `readBatchResults`。显式选择可信来源首次接收或完整摘要复核，并指定总下载上限。见[六版 SDK 的 140 组回放](evidence/serve-batch-download-20261221/README.md)。

[Batch 文件核对](SERVE_ACCESS.md#按原输入核对-batch-结果文件)只需同版源码。Python 与 Node 都在完整核对后返回逐行位置、摘要、HTTP 和 Responses 状态，支持分块读取。独立 Chat 和 Responses 包不含此功能。[业务样本与反例](evidence/serve-batch-result-index-20261221/README.md)包括取消、失败和回退。

对 Chat 和 Responses 另可[绑定输入与结果行](SERVE_ACCESS.md#核对-batch-的-chat-和-responses-生成行)。Python 使用 `bind_inputs=True` 和 `read_batch_generation`，Node 使用 `bindInputs: true` 和 `readBatchGeneration`。先按状态和拒答处理，再核对执行台账。旧索引仍可按原用途使用。

[Batch 单次查回](evidence/serve-sdk-batch-receipts-20261218/README.md)可配合 rev794 使用。Python 同步、异步及 Node 客户端用原键和原请求核对当前任务。六版 SDK 的 1,150 组新旧对照中，390 次异常回执误收已修正。[调用示例](SERVE_ACCESS.md#batch-提交查询与丢失响应恢复)会核对服务能力、任务、计数、文件和用量。返回原始 Batch 对象，调用者仍须按任务状态处理失败和部分文件。

[SDK 专用方法](evidence/serve-sdk-session-resources-20261218/README.md)在 660 个写操作与版本组合中覆盖索引声明的全部 479 个专用入口。另 133 个仅有通用方法，48 个属于索引外扩展。本次 L1 复用实机回包，新增断线重试 197 组、带键查回 250 组，另有 32 次本机入口转发。127 组回放与原探针的正文或 Beta 不同，单独标记。查回请求保留原始目标、键和字段，并设置布尔值为真的 q4t_replay_only。两个旧版 Realtime 签发方法带有 assistants=v2，原生和可选入口都会移除该无关请求头。保留不同来源的验证边界。rev794 继续关闭自动写重试和跳转。后续核对流式和故障组合，本次无需发行。

[ChatKit 浏览器](evidence/serve-chatkit-browser-retry-20261218/README.md)对 12 类写操作和直接上传拦截带计数的重试，三类读取和转写保持原行为。六版 SDK 的 20 次真实丢包未重复写入。旧请求没有覆盖新标题。流式回答与分页读回均为 794。rev794 使用方须关闭写重试与自动跳转。首次请求丢失确认时先核对线程和附件状态。已预约文件的 PUT 仍由一次性上传凭据控制。

[会话与资源的 28 个写操作](evidence/serve-session-write-retry-20261218/README.md)已补上 SDK 重试保护。一次模型启动、41 次 TLS 请求中，ChatKit 会话与 Realtime 凭据首次签发后模拟断线，两次重试均以 409 停止。取消、读取和另一租户的 Chat 正常。rev794 尚未包含这组保护，仍需关闭写重试与自动跳转。收到 `stored_write_outcome_unknown` 后先查原资源或对端状态。首次签发的密钥不会随 409 返回。

[已存 Chat 图片与视频帧](evidence/serve-stored-visual-sources-20261218/README.md)在分页读取和整轮恢复时使用相同的来源规则。四版 Python SDK 的 232 次读取中，48 次合法内容保持不变，184 次原先误收的异常被拒绝。单图允许无凭据的 HTTP(S) 地址。视频帧只接受内联来源。使用 `stored_messages_validator()` 核对原始分段及公开分段，收到错误应保留原页并停止拼接。使用同版仓库的分页助手、schema 和扩展校验器即可，无需设备发行。

[技能、容器写入及文件删除](evidence/serve-file-resource-retry-20261218/README.md)在暂存数据或改变状态前拦截带正数计数的重试。首次写入成功后模拟断线，六版 SDK 的 100 组重试均在 409 后停止，迟到的更新和删除保留了默认版本 2。其中 90 组为专用方法，Python 2.8.1 的 10 组技能调用为通用方法。Python 2.33.0 上传技能 ZIP 时用单元素列表传 files，单个元组会丢失文件。rev794 对这 10 个操作须关闭 SDK 和代理自动重试。

[写入恢复矩阵](evidence/serve-sdk-batch-receipts-20261218/matrix.csv)当时有 2,774 行，覆盖两套 OpenAPI 声明保护头的 110 个写操作和六版 SDK。原 2,744 行完整保留，包含[专用方法回放](evidence/serve-sdk-session-resources-20261218/README.md)的 447 组。另列 30 条 Batch 离线查回，计数均为 0。[其他 40 项应用写入](evidence/serve-sdk-registry-resources-20261218/README.md)中，13 项六版都有专用方法，23 项仅较新三版有，4 项提示词操作只保留通用调用证据。用 `--access resource`、`--access sdk_post` 或 `--access sdk_delete` 区分调用入口。

上述 40 项的专用方法中，185 组 POST 使用与原生探针不同的正文，标为 `offline_variant`。另有 30 组零字节 POST 经原生和可选 nginx 入口转发至 CPU 后端，收到 409 后均停止重试。

在这 110 个操作中，15 个同时声明键与计数，95 个只声明计数。Batch 和 Evals 的早期 TLS 观察没有记录计数，后续 SDK 回放另列。旧版 rev794 对这些操作须关闭 SDK 和代理自动重试。只有同版入口与引擎一起更新后才有新保护。删除 Agent 会话或工件、预热环境和写入工作区时的[原生 TLS 观测](evidence/serve-agent-workspace-retry-20261218/README.md)另列。

[可选网关](evidence/serve-gateway-write-headers-20261218/README.md)可独立配置。无状态 Chat 或 Responses 仍可能再次执行。使用项目生成的独立或受管理 nginx 配置时，需要用同版模板重新生成。自有网关保留请求的 `Idempotency-Key` 和 `X-Stainless-Retry-Count`、原始查询串及响应的 `X-Should-Retry`。

rev794 主备包尚无此保护。Agent 会话写入须关闭 SDK 和代理自动重试，断线后先查会话、轮次和条目。可用[单次写入助手](#单次写入)。正数计数缺少匹配回执时返回 `409 stored_write_outcome_unknown`，响应头 `X-Should-Retry: false`。未标记的请求仍按新提交处理。[工具回填与中断恢复](evidence/serve-agent-session-retry-20261218/README.md)。

[文件与已存 Chat 分页](evidence/serve-sdk-page-targets-20261218/README.md)在收到跳转后停止，并在发出请求前拒绝会改变目标的默认配置。普通 Chat 读取保留原重试设置。直接配置最终地址，省略 SDK 和传输层默认查询参数。文件用途和游标显式传给分页助手。Python 助手需要同版 `tools/serve_responses/stream_client.py`。用同版仓库助手即可，独立包 `5cd82af47d1f` 和旧版 rev794 保持原状。

独立包 `5cd82af47d1f` 的 [Responses 查询、后台取消、会话和 Chat 元数据查回](evidence/serve-sdk-replay-redirects-20261218/README.md)遇到 HTTP 重定向时在首次响应后停止。同版仓库的 Evals 写入查回也有这项保护。直接配置最终服务地址。不要在 Node 的 `fetchOptions` 中覆盖请求方法、正文、请求头和取消信号。取消中断后先按原 ID 读取状态。以下限制适用于 rev794。删除会话及条目仍须禁用自动重试。

独立包 `b428eaac668c` 对 [Responses 查回、读取和后台取消](evidence/serve-response-control-targets-20261218/README.md)检查 SDK 的隐式查询参数。Python 还会核对 HTTP 客户端给会话和 Chat 写入查回附加的参数。服务地址可含网关路径前缀。省略基础地址中的查询串和片段、SDK 默认查询和 Python HTTP 客户端的默认 `params`。读取需要的额外字段时用 `retrieval_include` 或 `retrievalInclude`。以下限制适用于 rev794。删除会话及条目仍须禁用自动重试。

rev794 主备包无法识别会话删除的重试。删除会话或会话条目时须禁用 SDK 和代理的自动重试。可用[单次写入助手](#单次写入)。任何版本遇到中断或 `409 stored_write_outcome_unknown` 都要先按原租户读取当前状态，协调并发写入后再决定是否发起新删除。[删除回放](evidence/serve-conversation-delete-retry-20261218/README.md)核对了六版 SDK 的 60 条删除记录。

独立包 `8965e0303fce` 在[查回会话和 Chat 写入](evidence/serve-client-control-receipts-20261218/README.md)前拦截 SDK 附加的查询参数。Python 客户端还会校验能力、配置、预检和取消确认的正文长度。可使用带前缀的服务地址。基础地址不要带查询串或片段，也不要给 SDK 设置默认查询参数。传入原写入的完整目标、键和正文。使用 rev794 时，主备包尚无 Chat 历史条件和文件创建回执。

此前的[创建、读取与写入验证](evidence/serve-stored-write-matrix-20261218/README.md)覆盖前 938 条恢复记录。原有 358 行逐字节保留，复用 530 条既有 SDK 结果，新增 50 次内存回放。十个入口首次读取旧历史时均只发一次 GET，收到 409 后停止。使用 `python3 -IB tools/serve_audit/stored_write_matrix.py --error-code stored_chat_history_changed` 可同时查到元数据 POST 和首次 GET 的 20 条冲突记录。

独立包 `bbd385eaf801` 可[按原条件查回 Chat 元数据写入](evidence/serve-chat-metadata-readback-20261217/README.md)。Python 和 Node 保留完整查询串，默认 Chat 读取也核对可见的响应长度。查回时使用原始 POST 目标、原键和原始元数据。查询串的百分号编码也要保留。409 或断线时禁止去掉条件重试。使用 rev794 时，主备包不支持历史条件，仍须使用唯一完成 ID。

独立包 `0e46c62c7934` 提供 Python `with_history_id=True` 和 Node `withHistoryId: true`，按需返回回答和历史标识。[已存 Chat 的创建标识](evidence/serve-chat-creation-history-20261217/README.md)通过源码 L2。即使两次创建的请求体逐字节相同，首次 GET 也能凭旧标识识别同名重建并返回 409。JSON 与 SSE 的带键查回保留原标识。4 版 Python SDK 使用 `with_raw_response.create` 取响应头，2 版 Node SDK 使用独立客户端。七个读取端合计 70 次离线 HTTP 回放。使用 rev794 的主备包时，仍须为每轮生成使用唯一完成 ID。

[Python SDK 同步和异步助手](evidence/serve-sdk-stored-turn-20261217/README.md)支持 `restore_stored_turn` 和 `restore_stored_turn_async`。详情、消息页和缩页重试共用时间预算，核对原始输入后才返回回答。61 项 L1 回归及四版 SDK 共 272 组模拟传输通过，含取消、超时和旧标识。这两个入口随仓库源码交付，依赖服务端历史标识。独立包 `467bd399f2b6` 保持不变。使用 rev794 时，仍须使用唯一完成 ID。

[原样返回文本](AGENT_TOOL_CLIENT_2026-11-02.md#让-chat-原样返回文本)是 q4t 的 Chat 扩展。独立包 [`cda5b83c0f4d`](evidence/serve-chat-raw-output-20261221/README.md) 支持 `prompt` 或 `messages` 配 `parse_response=false` 的 JSON、SSE、带键创建和查回。Python SDK 同步及异步整轮读取请配同版仓库源码。不要给官方 SDK 添加未声明的顶层关键字。

[已存 Chat 整轮恢复](evidence/serve-chat-stored-turn-wire-20261221/README.md)在返回续答消息前核对原件。
请用[原请求及历史标识](AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)。没有 `messages` 和 `prompt` 时，须在首次 GET 前提供可信的历史标识。
Python SDK 同步与异步入口取同版仓库，独立包包含标准库 Python 与 Node 入口。单独查详情和列表仍可用。

[原始正文检查](evidence/serve-chat-stored-presence-20261220/README.md)保留助手带调用、拒答字符串或音频引用时合法省略正文的行为。仅有推理或空工具列表时需保留 `content` 字段，可以显式传 null。旧式函数结果同样需要这一字段。回退到 `2f7e96524458` 时应用需先核实原请求的字段是否齐全。

独立包 `467bd399f2b6` 在恢复整轮 Chat 时[核对调用方保存的原始输入](evidence/serve-stored-turn-inputs-20261217/README.md)。首次读取前发生同名重建时，能识别不同的提问、工具调用及结果。当原请求带 `messages` 或 `prompt` 时，客户端自动校验条数和逐条内容。输入相同的两次生成仍需用已保存的历史标识区分。组合读取依赖新版服务。使用 rev794 时，继续使用唯一完成 ID。

独立包 `a83d51109b99` 的 Python `stored_turn` 和 Node `storedTurn` 可一次读取匹配的回答与输入。[已存 Chat 条件读写](evidence/serve-chat-history-guard-20261217/README.md)通过源码 L2。详情、输入分页、元数据写入、回执查回和删除可绑定同一条历史。复用完成 ID 后，5 种过期操作均返回 409。仓库内 Python SDK 的同步、异步历史读取器接受 `expected_history_id`。SDK 单页可使用 `extra_query={"q4t_history_id": tag}`。只要求每页有标识时无法核实此前读到的详情。使用 rev794 的主备包时，继续使用唯一完成 ID。

[已存 Chat 删除重试](evidence/serve-chat-delete-retry-20261217/README.md)通过源码 L2。官方 SDK 在删除确认丢失后自动重试，服务返回 409，保留使用原 ID 重建的记录。外部代理须保留请求头 `X-Stainless-Retry-Count` 和响应头 `X-Should-Retry`。收到 `409 stored_write_outcome_unknown` 后请重新读取并核实业务归属。计数缺失或为零时按新请求处理，不要自动重发 DELETE。使用 rev794 的主备包时，仍需使用唯一 ID。

独立包 `782f5967924e` 和仓库内的 Chat、Files 分页助手在交付页面或缩页重试前[检查响应长度](evidence/serve-page-framing-20261217/README.md)。636 组模拟传输对照中，保留 212 组合法读取，拒绝 256 组长度不符的成功页，168 组异常拒绝均未续读。同名重建的严格模式仍要求新版引擎和网关。透明解压时由传输核对压缩字节数。

[同名重建保护](evidence/serve-chat-incarnation-20261217/README.md)已通过源码 L2。删除后用原 ID 再次生成，旧回执查回和过期写入均返回 409，元数据更新仍可正常续读。独立包 `5197bf4287eb` 和 Python SDK 助手按页核对历史标识。11 个入口全部拒绝旧版误收的拼接历史。只要允许删除后复用完成 ID，请使用 `require_history_id=True` 或 `requireHistoryId: true`。严格模式要求每一页都有 `X-Q4T-Chat-History`，缺少标识的旧记录也会被拒绝。默认允许全程无标识的旧服务，发现标识变化、出现、丢失或重复都会中止。

[Files 分页的身份和创建时间](evidence/serve-files-page-identity-20261220/README.md)已核对六版 SDK。
两版 Node 的工作负载身份在 401 后不再重复读取，Python 同步、异步与 Node 按精确整秒比较排序键。
原始数字无法确认时，保留上一页已处理的游标。见[获取与续读](APPLICATION_SERVICE.md#文件列表自动缩页)。

仓库内的 [Files 分页助手](evidence/serve-files-retry-directives-20261217/README.md)缩页前检查等待指示和完整错误正文。服务要求等待 1 秒以内时按要求等待，指示冲突或等待更长则直接报告原错误。六版 SDK 的 306 项 L1 回放通过，原有 496 项结果一致。旧版 rev794 和独立 Chat、Responses 包保持不变。

独立包 `88881f8f77fe` 和仓库内的 Python SDK 助手可按需启用[已存 Chat 缩页续读](evidence/serve-chat-page-recovery-20261217/README.md)。只有明确的分页内存拒绝才会缩小页长，最多五次，沿用上次成功的游标。361 项定向测试和 347 项回放通过，工具调用与结果跨页时仍可核对完整历史。默认行为不变。旧版 rev794 保留原主备包。独立包使用 `shrink_on_pressure=True` 或 `shrinkOnPressure: true`，仓库内 OpenAI 与 AsyncOpenAI 助手使用同名 Python 参数。

仓库内的 [Files 助手](evidence/serve-files-complete-pages-20261217/README.md)在交出一页前核对完整响应、字节上限、UTF‑8 和重复字段。十个 Python 和 Node 入口通过 160 项传输检查，10,000 条长文件名大页均完整读取。原 336 项续读回归结果未变。L1 离线回放通过。此项测试未更换当时的服务包和独立客户端。

仓库内的[已存 Chat 同步读取](evidence/serve-sync-stored-budget-20261217/README.md)现在先验响应头，再按块累计正文。补齐空白字节绕过预算的问题。第二页超额时停止，恰好达到上限的完整历史仍可恢复。四版 Python SDK 共 40 组同步对照、48 个异步场景和 49 项合同通过。本次为 L1 离线验证。旧版 rev794 和独立客户端包均保持原样。

[Files 内容读取](evidence/serve-file-content-20261221/README.md)将 `GET /v1/files/{file_id}/content` 的六个 SDK 组合接入恢复表。Python 同步和异步、Node 的 10 种调用方式已在原生 TLS 夹具核对真实发行记录、空文件及分块二进制。校验失败或取消时不交付部分字节。按[读回示例](SERVE_ACCESS.md#按原始长度与摘要核对文件)选择纯核验或带返回预算的读取。需要已知的文件 ID 和可信原始摘要，独立于创建查回能力。

仓库内 [Files 续读助手](evidence/serve-file-page-recovery-20261217/README.md)可在明确的列表内存拒绝后缩小页长，保留原游标、排序和用途筛选。四版 Python 和两版 Node 共十个入口通过 336 项离线场景。六个异步入口在第二页请求中取消，均未发出第三次请求。默认 SDK 在对照中连续三次请求同一页长。选用[仓库内助手](APPLICATION_SERVICE.md#文件列表自动缩页)时，只对同一只读请求缩页。本次为 L1 回放。按页缩小依赖 #807 的引擎错误码。旧版 rev794 与独立客户端包未变。

仓库内 Python 助手支持[异步读取已存 Chat 输入](evidence/serve-async-stored-history-20261217/README.md)。四版 AsyncOpenAI 离线回放 48 个场景、72 次 GET，所有响应流均关闭一次。第二页取消后停止读取，同一客户端可重新恢复六条输入。跨页工具 ID 错配和累计超额均被拒绝。单页用 `list_stored_messages_async`，恢复全部输入用 `restore_stored_history_async`。需要仓库内配套模块。

已存 Chat 完成列表与消息页的[共享校验器](evidence/serve-stored-page-cursors-20261217/README.md)核对首尾游标、空页和重复 ID。四版 Python SDK 的消息页对照保留 20 次合法读取，拒绝此前直接校验误收的 40 次异常读取。分页助手的判定及错误文本保持一致。请使用同一提交的应用 schema、助手和扩展校验器。

[文件和分片助手](evidence/serve-multipart-receipt-helpers-20261221/README.md)覆盖 Python 同步、异步和 Node。首次用 `create_file_once` 或 `add_upload_part_once`，断线后分别用 `recover_file_write` 或 `recover_upload_part`。Python 异步加 `_async`，Node 用对应小驼峰名称。两种操作都要求服务声明创建回执。20 次丢失确认均在原生 TLS 夹具查回原 ID，查无回执的 20 次均保留 409。按同一提交取源码，不随独立读取器发布。见[操作示例](SERVE_ACCESS.md#文件和分片丢失响应后的查回)。

文件、上传会话和分片支持[按原键查回](evidence/serve-file-recovery-20261217/README.md)。六版 SDK 在丢失成功回包后重试和显式查询共 54 次，保留 18 个原资源。另外 24 个冲突或缺回执调用均只发出一次请求。Thor 一次启动、41 条 TLS 请求，完成分片校验、Batch 和另一客户的在线 Chat，各只结算一次。源码 L2 已通过。rev794 不提供这三项回执。使用 rev796 时应成对更新入口和引擎。见[查回示例与错误处理](SERVE_ACCESS.md#文件和分片丢失响应后的查回)。

已存 Chat 的[共享校验器](evidence/serve-stored-tool-fields-20261217/README.md)现按角色检查调用字段、工具结果和旧式函数返回值，并拒绝同批重复 ID。四版 Python SDK 的单页对照保留 32 次合法读取，拒绝此前直接校验误收的 52 次异常读取。分页助手原有判定和错误文本保持一致。涉及原始工具记录时，请从同一提交使用助手和扩展校验器。

仓库内 [Chat 分页校验器](evidence/serve-stored-message-roles-20261217/README.md)拒绝角色不符的拒答或音频引用、缺少正文的普通消息、空分段及超长名称。四版 Python SDK 保留 44 次有效读取，拒绝此前误收的 80 次异常读取。112 项定向合同通过。请从同一提交使用 `stored_messages_validator` 和 `list_stored_messages`。此助手独立于下方的八文件包。

独立客户端 `e553aeb73ebf` 在交出工具或推进游标前[核对推理、截断、采样、输出上限及指令](evidence/serve-reasoning-receipt-20261217/README.md)。423 项定向测试通过。六版 SDK 离线回放保留 120 次有效读取，拒绝旧版误收的 408 次异常读取。旧版 rev794 仍随包提供 `4a8a30dfd0f3`。恢复和只读查回时请传入可信的原始请求，沿用数字游标或已有检查点时同样需要。

此前的 [rev794 登记包](evidence/serve-combined-delivery-20261217/registration/README.md)已包含下列截至 `4a8a30dfd0f3` 的客户端改动。各分项保留当时的设备号。两项 Evals 创建的正常结果为 201，按原键查回时为 200。启用前确认服务声明和租户范围。已有 v2 程序状态时使用同批回退包。

### 读取已存 Chat 的单页消息

用同版仓库的 [Python 助手](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/serve_chat_storage/python_client.py)和校验器。
从原始创建、原键查回或此前已核实的详情中保存 `X-Q4T-Chat-History`。下面的 `client`、`completion_id` 和 `tag` 分别为原项目的 SDK 客户端、完成 ID 和该标识。

~~~python
from tools.serve_chat_storage.python_client import list_stored_messages, stored_messages_validator

page = list_stored_messages(
    client, completion_id, validator=stored_messages_validator(),
    limit=1, order="asc", extra_query={"q4t_history_id": tag},
)
~~~

异步入口是 `await list_stored_messages_async(...)`。在调用开始执行时固定查询，包括 `extra_query` 覆盖的标识、页长、方向及游标。
异步调用应在开始执行前保持参数原样。显式标识须为 32 位小写十六进制。收到 409、响应标识不符或页位置错误时，停止拼接并核对原记录。
未带标识的单页读取无法区分同名重建。需要整轮输入时用 [整轮助手](evidence/serve-sdk-stored-turn-20261217/README.md)。
[四版 SDK 对照](evidence/serve-chat-page-history-20261223/README.md)仅随完整源码交付。回退到 `6b5664037` 时每次读取单独保留查询副本，直到消费结束。rev794 仍须使用唯一完成 ID。

### 核对 Chat 对数概率

从[独立包 `b64ef9ff578e`](evidence/serve-chat-token-probabilities-20261222/README.md)起，Python 和 Node 在正文、拒答及 `top_logprobs` 的每个 token 上检查 `logprob`。它必须是有限且不大于零的数字。允许正常双精度舍入，如 `-0.99999999999999999` 可读成 `-1`。保留可表示的极小负数。非零值下溢为零时拒绝，正负零本身均可接受。

请保存原始 JSON、SSE 字节和原请求。已接收的完整事件无效时，先核对事件原件。按 ID 查询或按原键重放都无法修复已损坏的本地前缀。查回 Chat 元数据写入结果时保留 SDK 的原始响应入口。只有已舍入的对象无法区分零与下溢。字节、计数、工具参数和元数据仍按原有规则核对。

### 核对 Chat 生成字段

从[独立包 `bd5e79c644ed`](evidence/serve-chat-generation-fields-20261222/README.md)起，Python 和 Node 在 JSON、分段 SSE 和按键查回 Chat 元数据写入回执时，按字段检查原始数字。覆盖选择和流式工具序号、创建时间、音频到期时间、用量明细、审核计数及正文和拒答的 token 字节。

* 对非负整数字段，`1.0`、`10e-1` 和 `1` 等值，正负零等值。`1e-400` 和 `1.00000000000000001` 不得舍入为整数。数字最多 16,384 字节，显式指数须在有符号 32 位范围内。仍须满足字节范围、序号顺序及用量关系。
* 保留原始字节、调用 ID 和工具参数字符串。断流恢复应按同一请求核对已收片段。续聊时先检查音频到期字段，再按音频 ID 引用。仅有普通浮点对象时无法补回丢失的数字。
* [对数概率](#核对-chat-对数概率)按浮点规则读取。

### 核对 Chat 引用位置

从[独立包 `ffd026653b63`](evidence/serve-chat-citation-offsets-20261222/README.md)起，Python 和 Node 的 Chat 历史、已存消息页、JSON、SSE 和元数据写入回执统一按原始整数值核对 `url_citation`。

* 以 Unicode 码点计数。按原顺序拼接正文与拒答片段，允许 `0 ≤ start_index ≤ end_index ≤ 原文长度`。例如 `A北🌱` 中的“北”占区间 `[1, 2)`。
* `1`、`1.0` 和 `10e-1` 均为整数。断流记录中的 `-0` 和查回的 `0` 是同一位置。Node 手工历史还可保留 `BigInt` 和 `ExactJsonNumber` 整数。手工保留的零值若以指数形式发送，指数须在有符号 32 位范围内。历史字节请用 Python `load_json(raw, exact_numbers=True)` 或 Node `parseJson(raw, { exactNumbers: true })` 读取。仅有经普通浮点解析的对象时无法判断 `1.00000000000000001` 是否曾被舍入。
* 保留 SDK 的原始回执入口。自定义适配器若只交付解码对象，调用方须先核对原始数字。查回错误时保留原页和创建记录，避免重复写入。序号、时间和用量见[生成字段](#核对-chat-生成字段)。

### 恢复 Chat 视频消息

[视频帧检查](evidence/serve-chat-media-fields-20261220/README.md)从原始消息页恢复分组、时间戳和缓存标记。保留原始 JSON，
Python 读取时使用 `load_json(raw, exact_numbers=True)`，Node 使用 `parseJson(raw, { exactNumbers: true })`。
先用普通浮点数解析可能抹掉越界的小数或把很小的时间读成零。恢复前检查以下条件。

* 省略 `video_timestamps` 时按 24 帧每秒从零计时。显式 `null` 无效。提供时每帧一个秒数，原值介于 0 和 86400 之间，含两端。转成双精度后必须严格递增，非零值不能变成零。
* 视频分段的 `detail` 可以省略或写 `auto`、`low`、`high`。单帧对象的 `detail` 只可省略或写 `auto`。帧用内联 PNG、JPEG 或静态 GIF。WebP 可作独立图片。
* rev794 或回退到 `ecbbdb311` 的服务仍需在发送前由应用核对原值。退回独立包 `26bc9b6d47e6` 时，恢复前也要检查原值与帧类型。旧记录可以按原 ID 读取。若旧记录超限，保留原页并停止自动回填，勿覆盖原件或重复创建。

### 各次独立客户端验证

[公开条目与输入分页](evidence/serve-response-media-views-20261218/README.md)允许消息图片地址明确隐藏，拒绝缺失或冲突来源。游标须对应首尾项，页内 ID 唯一。查询最多 100 条，追加回执最多 20 条且没有下一页。空页的两个游标为空串。已存 Chat 空页保留 null。配套使用本版 schema 与项目 Validator。

[Responses 与会话输入](evidence/serve-response-media-sources-20261218/README.md)已修复 8 种图片或文件来源误收。五个请求入口的预检与原生会话写入一致。实机确认错误批次没有写入首项，图片地址默认隐藏，按引用读取的发行号与另一租户的 Chat 均为 794。rev794 仍需客户端在写入前核对来源。图片选 file_id 或 image_url，文件选 file_id、file_url 或 file_data 之一。重新使用已隐藏地址的记录时优先传所属 item_reference。

[Chat 视觉输入与预检](evidence/serve-chat-visual-inputs-20261218/README.md)已在请求前核对图片和帧来源。图片与视频带缓存断点时须显式写出分段类型，文本仍可省略。已存消息的原始分段遵守同一约束。视频帧不能使用远程地址或 WebP。配套使用同版 schema 和扩展校验器即可。实际解码、像素及网络策略仍由服务端检查。旧版 rev794 不变。

独立包 `4a8a30dfd0f3` 加强[会话追加回执核对](evidence/serve-recovered-item-identity-20261217/README.md)。Python 同步、异步和 Node 检查调用归属、隐式配对、附件、审批决定、工具结果及按查询公开的字段。46 组原生写入和查回一致，106 组变造全部拒绝，修复旧版 103 组误收。六版 SDK 最终包 1,920 次模拟查询通过。L1 通过。服务端需声明写入回执能力。旧版 rev792 和回退包未变。

独立包 `c34a4616bf54` 更新 Python 共享数值比较。配套发送前校验器需从同版仓库使用。[Responses 函数回填值](evidence/serve-inline-output-values-20261217/README.md)按调用时的 `output_schema` 检查。工具更名或替换不改变旧调用的约束。四版 Python SDK 进行了 96 次模拟读取。SDK 请求仍需使用可序列化的 JSON 选项。L1 通过。旧版 rev792 未变。

独立包 `343a729e6835` 支持[按原操作键查回四种写入](evidence/serve-stored-write-client-20261217/README.md)。Python 同步、异步和 Node 可以找回会话创建、元数据更新、追加条目及已存 Chat 元数据更新的结果。六版 SDK 共 400 次模拟查询，每次仅发送一个带查询标记的 POST。L1 通过。依赖服务端声明写回执，旧版 rev792 保持原状。

独立包 `99f39a44f7f3` 在[分派函数前检查默认参数](evidence/serve-reader-implicit-arguments-20261217/README.md)，包括命名空间、动态替换和搜索结果。六版 SDK 对照 177 个原生案例，3,540 次普通与流式读取均一致，修复旧版 1,280 次误收。L1 通过。旧版 rev792 未变。

独立包 `0319006aa9c5` 在[恢复 Chat 文件历史](evidence/serve-chat-file-sources-20261217/README.md)时跨页核对文件与图片来源上限，并识别改名为 PDF 的压缩包和视频。配套合同修复 39 种误接收，781 次判定均与原生来源检查一致。服务端仍需核对权限和实际渲染。四种旧任务状态显式升级后保持不变，未重复读取工具。旧版 rev792 未变。

独立包 `c1db15fbd996` 在[恢复已存 Chat 历史](evidence/serve-stored-audio-headers-20261217/README.md)前检查 WAV 和 MP3 容器头。旧版误放行的 21 种错误来源均已拦截。Python 和两版 Node SDK 共 348 组本地与 GET 配对结果和原生一致。旧版 rev792 保持原状。旧任务显式升级时保留四种状态，无重复工具读取。

独立包 `4acbcb41f513` 支持[核对 Chat 断流前已收片段](evidence/serve-chat-prefix-recovery-20261217/README.md)。Python 和 Node 客户端按选项比较内容和工具调用，已结束的选项要求完整匹配。576 组离线回放中 357 组恢复成功，216 组拒绝，3 组保留未知。已知 ID 可用原有 GET，按键查询需创建回执，旧版 rev792 尚无此服务端能力。从 #761 至 #763 共用的任务版本升级后，四种状态保持，无重复工具读取。

独立包 `785384c9bdce` 提供 [Chat 按键创建和只查询](evidence/serve-chat-receipt-client-20261217/README.md)。Python 标准库客户端和两版 Node SDK 共回放 102 组，24 组成功，9 组保留未知，69 组拒绝，无自动重发。依赖支持创建回执的服务。旧版 rev792 尚无此能力。持久任务从 #740 至 #760 的共同运行版本升级后，四种状态保持原状，无重复工具读取。

复用 [Responses 助理历史](evidence/serve-history-text-metadata-20261217/README.md)时，数字字段还受整数、字节或文本范围约束。
从完整源码使用[发送前校验器](APPLICATION_SERVICE.md#responses-的历史消息与引用)可检查单个片段的引用范围。
[六版 SDK 读回再提交](evidence/serve-history-citations-20261219/README.md)均保留原消息。
SDK 和通用 JSON Schema 工具不会自动执行此扩展。服务端仍在写入和复用时独立核对。

同一批中所有引用和工具条目的 `id` 不能重复，调用和结果的 `call_id` 保持配对。
携带[多代理请求头](#responses-的-beta-恢复与断点续读)创建、计数或压缩 Responses 时，
多代理助理历史可省略文本的 `logprobs`。公开消息返回数组，[压缩窗口](#代理历史压缩)原样保留省略。两种会话写入不接受带 `agent` 的消息。
[六版 SDK 单条读写对照](evidence/serve-history-item-ids-20261219/README.md)中，Python 会把正分数 `1` 写成 `1.0`。
两者都不合法。发送前请对组装好的整批正文使用同版校验器，单条读写不能发现批内冲突。

重交[带文件的助手历史](APPLICATION_SERVICE.md#删除上传源后继续使用文件)时，Python 可使用
`item.model_dump(mode="json", by_alias=True, exclude_unset=True)`，Node 可保留原对象。
四版 Python 和两版 Node 已离线回放 TXT、PNG、PDF 与内嵌文本的完整页及引用。
[视频文件](APPLICATION_SERVICE.md#使用视频历史)也已在这六版中验证。按原 `input_file` 条目回传即可。
已上传文件的 ID 和历史条目的 ID 用途不同。续用快照时传原条目 ID，切勿仅提取文件 ID 后新建消息。
服务端需使用修复后的源码，旧版 rev794 无此修复。

读取已存的并行函数结果时，建议使用 `order="asc"`，保留原条目和调用 ID。
[六版 SDK 的 12 次读取和 48 份新请求](evidence/serve-projected-results-20261219/README.md)
覆盖 Responses 输入页和会话页。应用省略 `call_id` 时，可用主线源码的
[`validate_stored_request`](APPLICATION_SERVICE.md#已存函数结果的续聊)与原始结果对照。
此检查在 Python 配套校验器执行。Node 应用可提供保留的 JSON，SDK 自身不调用校验器。

独立包 `c8692a12ecbe` 在后台流结束后[核对已收片段与查询结果](evidence/serve-cancelled-stream-binding-20261217/README.md)。取消时可保留部分文本和工具参数，调用选择器不分派工具。六版 SDK 各端共 210 组对照，旧包误收的 130 组冲突均被拒绝，另 470 组取消和查询与先前一致。L1 通过。当时使用 rev792。

独立包 `c918831957b5` 支持[单次取消后台回答](evidence/serve-cancel-recovery-matrix-20261217/README.md)，保留真实终态，出错后应用可按原 ID 查询进度。六版 SDK 离线回放 260 组，每组只发一次取消，另 210 组 GET 与上一版一致。L1 通过，可独立使用。当时使用 rev792。

独立包 `3d81d9677fa5` 支持[按回答 ID 查询一次](evidence/serve-stored-response-read-20261217/README.md)。后台任务还在运行时，应用可使用已保存的 ID 继续 GET。六版 SDK 离线回放 210 次 GET，返回 50 个完成结果和 30 个未完成状态，拒绝 100 个错配，30 个错误均未重发。L1 通过。按键找回未知 ID 另需创建回执，旧版 rev792 暂无此服务端能力。

[项目工具断线恢复](evidence/serve-project-receipt-recovery-20261217/README.md)通过 Thor L2。六版 SDK 直连原生 TLS，两次首发均在应用读取正文前关闭。20 次查询找回两轮原回答，模型生成两次、工具只读一次，最终返回实际发行号 `792`。完整源码提供应用示例，独立包 `dfef7aca686c` 保持不变。查回依赖配套入口和引擎，旧版 rev792 尚无该能力。

独立包 `dfef7aca686c` 的 Python 和 Node 客户端在[只查询原回答](evidence/serve-recovery-request-binding-20261217/README.md)时核对后台模式、业务元数据和显式设置。六版 SDK 离线拒绝旧版误收的 170 次错配，40 次合法对照通过，140 次原有判定保持一致。L1 已通过。需配套原生入口和引擎，已登记的 rev792 暂无创建回执。

Python 同步、异步和 Node 可以按原键[只查询已存回答](evidence/serve-responses-receipt-client-20261217/README.md)。公开声明覆盖普通与多代理请求。六版 SDK 离线回放 140 次，各发送一次。上一版独立包 `3c069d23f96c` 已通过 L1。需要创建回执的配套入口和引擎。旧版 rev792 暂无此能力。

[Responses 创建回执](evidence/serve-responses-creation-receipt-20261217/README.md)已验证 Python 3.55.1 后台和 Node 7.47.0 SSE。使用 `Idempotency-Key` 和 `store=true`，重连优先显式仅查询。回执缺失时保留未知。两个 SDK 均通过测试传输连接本机 TLS。此项已随 rev794 交付。

[Responses 自动重试](evidence/serve-response-creation-replay-20261217/README.md)覆盖 Python 3.55.1 后台与 Node 7.47.0 SSE。创建与取消分别关闭本次自动重试。无标记重发可能造成第二次生成。未收到原资源 ID 时，不能凭请求 ID 读取结果。

[Chat 创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)已通过 Thor L2。首发开启 `store=true` 并携带独立键，未收到 ID 也可用原键和原请求找回已保存的完整回答。只查询时加 `q4t_replay_only=true`。JSON 和重建的 SSE 都未重复生成，项目工具只读一次，找回的回答为 792。旧版 rev792 尚无此能力。Python 3.55.1 的 JSON 和 Node 7.47.0 的 SSE 使用测试传输连接本机 TLS。六版 SDK 和两种响应格式的其余 10 个组合复用实机回包离线验证。

[实机丢失响应测试](evidence/serve-chat-creation-replay-20261217/README.md)覆盖 Python 3.55.1 和 Node 7.47.0。SDK 标记的存储型 Chat 重试可被新版原生入口与引擎联合拦截。无键且未标记的重发不受此保护。创建请求请同时禁用 SDK 重试和 HTTP 跳转，见[单次写入](#单次写入)。

Python 和 Node 可[读取已存的 Chat 回答](evidence/serve-chat-answer-lookup-20261216/README.md)，按原请求校验，断线后只发一次 GET。归档离线读取 84 次，6 次正常，12 次 404 保留未知，拒绝 66 个反例。此前独立包 `17d570fc8f1a`。当时设备保持 rev792，旧包和旧账本保留。

参见[Python 与 Node 单次创建示例](evidence/serve-chat-save-retry-20261216/README.md)。发送前保存全新 ID，并按[单次写入](#单次写入)限制发送。断线后单独读取已存结果。ID 冲突或 404 时不要自动再创建。

使用 `store=true` 时先保留请求 ID，关闭生成的自动重试。[内存不足](evidence/serve-chat-save-memory-20261216/README.md)时，早期拒绝会直接返回 JSON，生成后失败可能已经发出部分增量。优先用原租户和 ID 查询。

仓库内 Python SDK [已存工具历史](evidence/serve-stored-page-turns-20261216/README.md)支持单页正反序展示和完整升序续聊。用 `restore_stored_history` 核对分在不同页上的调用与结果。已知原输入条数时传 `expected_count`。

[委派回答和签名检查点](evidence/serve-agent-result-readers-20261216/README.md)已在 Python 和 Node 间双向验证。显式设置 `multi_agent` 的流须用原版本续读，或单独查询同 ID 的已存结果。不要重新发起生成。

[网页、解释器和 Shell 结果](evidence/serve-hosted-output-readers-20261216/README.md)可随独立包更新。用本次 GET 的实际选择核对网页来源、图片和日志。工具结果一致后仍需检查退出状态。

[文件检索核验](evidence/serve-file-search-receipts-20261216/README.md)使用原请求和本次查询选择。GET 未选命中时明确传空列表。结果可见时还检查引用文件和命中的对应关系。

### 文件检索的历史条件和原始分数

会话或前序响应重新声明检索工具时，保留同一租户、完整历史及检索前的原请求。
重放 SSE 和按原 ID 查回都须选择 `file_search_call.results`，才能核对可见命中。
每页的条数、分数和属性须满足同一条生效声明。分数可以等于阈值。

Python 保留分页助手提供的 `Decimal` 参与属性比较。断流后通过 `retrieve_stored_response`
或异步对应方法查回。Node 回调直接返回未解析的 SDK 请求对象，避免先调用 `.json()`。
使用 [Node 查回助手](evidence/serve-search-raw-answer-20261222/README.md)时，即使调用端使用异步代码，也要让续读回调直接返回 SDK 请求。
使用静态密钥时，按[示例](../tools/serve_responses/README.md)保留原路由及选择器，并在 SDK 的第三个参数里关闭重试和重定向。
要核对流中位置，请用 `resumeStoredResponse` 或 Python 的 `resume_stored_response` 及异步方法读取原报文。
[引用与事件位置](evidence/serve-raw-positions-20261222/README.md)只接受精确整数。已经解码的事件不能证明原值。
回调加上 `async` 会提前解析 SDK 请求。原始 `output_text` 可省略或为空值，有值时须与各消息中可见文本按序拼接的结果相同。
若 Node 在读取历史时报告 `Inexact file search history constraint`，保留原页与游标。
当筛选条件为 `rank < 0.70000000000000001` 时，`rank = 0.7` 实际符合条件。
同版 Node 源码分页助手可通过 `exactFileSearch: true` 保留原始数值。需要运行时支持
`JSON.rawJSON` 和解析时的数字原文。只向同版读取器传递结果，勿先深拷贝、转成字符串或重新解析。
Python 直接用原有分页助手。详见[精确筛选与回退](evidence/serve-search-history-exact-20261222/README.md)。

Python 标准库客户端遇到重复长度、长度和分块冲突或无效分块边界时会报告 `http.client.HTTPException`。业务应停止派发并按原操作核对结果。[读取边界和旧任务升级](evidence/serve-http-framing-20261216/README.md)

[当前独立客户端](evidence/serve-sdk-beta-recovery-20261219/README.md)先检查范围标记与媒体类型。代理需返回完整响应，Content-Type 只保留一个值。工具调用与取消失败时请核对真实状态。仓库内 Python SDK 的分页及续聊助手通过源码使用。

使用仓库内 [Python 已存消息助手](evidence/serve-stored-page-http-20261216/README.md)时，需保留完整的 HTTP 200、单一 application/json 类型与 UTF-8 正文。404 继续由 SDK 返回原生异常。重复 JSON 字段报错文字已更新，调用方应按异常类型处理。

客户端退出后找回原结果时，先核对 `GET /v1/capabilities` 的 `application_state.stored_write_receipts`。仅在目标路径已声明，且首次写入带有已保存的 `operation_key` 时使用[只查询模式](evidence/serve-stored-receipt-recovery-20261216/README.md)。以下示例沿用下方创建会话的键和原始内容。服务端找不到回执时，请核对实际记录，禁止移除标志后自动重发。该字段是 q4t 扩展，代理需完整透传请求体和键。

```python
original = client.conversations.create(
    metadata={"project": "q4t"},
    extra_headers={"Idempotency-Key": operation_key},
    extra_body={"q4t_replay_only": True},
)
```

```javascript
const original = await client.conversations.create(
  {metadata: {project: "q4t"}, q4t_replay_only: true},
  {headers: {"Idempotency-Key": operation_key}},
)
```

新版入口和引擎配套启用后，四种已存写入可使用 [q4t 幂等回执](evidence/serve-stored-write-keys-20261216/README.md)。首次请求前为每个业务操作生成并保存独立的 `operation_key`。重发保持键和请求一致，勿在 24 小时后盲目重发。以下示例分别展示 Python 和 Node 创建会话时的写法。

```python
conversation = client.conversations.create(
    metadata={"project": "q4t"},
    extra_headers={"Idempotency-Key": operation_key},
)
```

```javascript
const conversation = await client.conversations.create(
  {metadata: {project: "q4t"}},
  {headers: {"Idempotency-Key": operation_key}},
)
```

仓库内的 [Python SDK 单页辅助函数](evidence/serve-stored-page-identity-20261216/README.md)会按 q4t 消息 ID 检查分页。已知原始输入消息数时，每页都传同一 `expected_count`。该参数在本地使用。独立八文件客户端和随包版本不受本次修改影响。

在 rev792 上调用 [Chat 元数据更新、会话创建、会话元数据更新和条目追加](evidence/serve-stored-write-replay-20261216/README.md)时，对这四项同时关闭重试和跳转。rev794 配套入口和引擎能拦截带自动重试标记的再次写入，但手动重发或丢失标记仍有风险。收到 `stored_write_outcome_unknown` 时须先核对实际状态。GET 无需关闭重试。

[工具发现核对](evidence/serve-discovery-bindings-20261216/README.md)需要把原请求传入读取器。即使最终参数有效，发现结果与原声明冲突时也会拒绝。需要这项检查时可单独更新客户端。

Conversations 读取遇到 `503 conversation_read_memory_exhausted` 时保留原会话、项目或游标，等余量恢复后只重试 GET。见[客户端及原生回执](evidence/serve-conversation-read-memory-20261216/README.md)。

收到[大回答或列表读取拒绝](evidence/serve-stored-completion-memory-20261216/README.md)时，保留原 ID 或查询参数及游标，等余量恢复后仅重试 GET。`503 chat_page_memory_exhausted` 不代表原生成失败。rev794 已覆盖消息页、回答和列表。

使用[跨进程检查点](evidence/serve-response-checkpoint-20261216/README.md)时，应用提供独立密钥、租户任务范围和已知响应 ID。恢复后仍传可信原请求与同租户审批。rev794 随包客户端和对应独立包都支持这项能力。rev792 随包客户端仍用原有位置接口。

[工具调用断线恢复](evidence/serve-tool-policy-resume-20261216/README.md)要求同一游标沿用原声明、选择、并行和次数限制以及审批记录。重建数字游标时从本地可信存储取回原始资料。核对前请勿执行新调用。

[程序调用选择](evidence/serve-program-choice-20261216/README.md)需要在读取时传入完整原请求。独立包可拒绝范围外的调用，已执行的托管操作无法通过读取器撤销。[rev794 主备包](evidence/serve-combined-delivery-20261217/registration/README.md)均已验证双调用方的服务端选择限制。

[程序媒体结果检查](evidence/serve-program-media-reader-20261216/README.md)在不改变结果字符串的前提下核对已准备的图片与视频帧。下载授权、真实文件解码和来源仍由服务端与应用检查。

[程序化工具内联文件](evidence/serve-program-inline-files-20261216/README.md)需要支持 `file(dataURL)` 的服务端和两版程序状态接续。独立客户端不能单独开启该能力。

[格式回显与续读](evidence/serve-response-format-identity-20261216/README.md)要求应用向读取器传入原请求的 `text` 选项。读取器在完整快照、工具回合和最终资源上核对。

保留窗口的工具声明可直接核对。引用项及省略的密封前缀可使用[本地历史参数](../tools/serve_responses/README.md#local-tool-history)。传给读取器的副本由应用按租户保存。服务端检查密文和来源。

使用 [Chat 和 Responses 独立包](evidence/serve-sdk-beta-recovery-20261219/README.md)时，请给读取器传入完整的原请求。本轮显式工具与模板同时存在时，读取器仍检查参数和调用方。工具声明来自不可见历史时，请先核对实际生效的版本。

使用提示模板的 Responses 应用应向读取器传入原请求。将 `cursor.prompt_version` 与响应 ID、已核验的序号、`saw_output` 和原请求引用一起保存。跨进程续读时把该版本填入传给读取器的 `request.prompt.version`，只查询原响应。单次 GET 无法还原此前选择的默认版本。详见[续读示例与工具回包反例](evidence/serve-prompt-receipt-20261216/README.md)。

原生 `/v1/prompts` 可保存 Responses 和 Realtime 版本。旧版声明可能拒绝服务已保存的有效版本。按[模板校验示例](evidence/serve-realtime-prompt-contract-20261216/README.md)使用同一提交的声明和配套校验器。省略 `api` 时使用 Responses。追加与切换前读取最新修订号，遇到 409 后先重读。

| 使用场景 | 适用版本 |
|---|---|
| 从应用调用 Chat 和 Responses 工具 | 建议使用[已核验的独立客户端](DELIVERY_QUEUE_2026-12-12.md#已核验的源码与独立客户端)。它在工具派发前检查调用标识、参数类型、调用方、MCP 审批和引用。还会核对[失败回执与续读位置](evidence/serve-response-terminal-diagnostics-20261216/README.md)。隐藏历史中的审批还需调用方保留原提案。 |
| 接续旧版随包客户端 | [rev796 两包的文件清单](evidence/serve-tool-registration-20261224/registration/packages.json)均覆盖 `0d81da1c825a` 的七个代码及类型文件。工具续答和项目标题另取完整独立包。旧版 rev794 对应 `4a8a30dfd0f3`。 |
| 接手续答任务 | 旧账本继续使用与创建时匹配的工具源码及已审版本组合。先按[持久任务迁移说明](../tools/project_tasks/README.md#双包切换前检查)核对。独立包不会改写旧任务。 |

### 工具仓源码客户端

[Batch 结果与 Evals](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#batch-结果与-evals)需检出工具仓源码。
从可信版本的根目录运行 `sha256sum -c batch-evals.sha256`，核对许可和 17 份文件。
引擎仓提供[相同清单](evidence/serve-projection-20261228/batch-evals.sha256)和[此前同一套 Batch 与 Evals 逻辑的 SDK 检查](evidence/serve-client-dependencies-20261228/clients.json)。
Batch 只交付通过输入、结果行与下载核对的完整索引。Evals 写入失联后按原目标、请求和键查回，
遇到结果未知则保留现场。应用不能用一次创建探测上次写入结果。
使用 Python 包装器时，读取器会固定首次可见的默认头。仍须保持客户端、项目和传输不变。

新建缓存分组或视觉查询请取[工具仓 `bb755f7b5`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/bb755f7b58b92277df1440cf44b8e7088de54957/README.zh-CN.md#缓存分组与视觉查询)完整源码。
这两个入口均在应用端运行。旧任务保留原检出与私有数据，不能跨版本重发。
[主线核对](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/15#issuecomment-8133773197)覆盖真实分词器、模拟请求和 CPU 媒体读取。

| 应用需要 | 入口及限制 |
|---|---|
| [主会话和三个子会话](AGENT_CACHE_INTEGRATION.md#可直接执行的完整python示例) | `agent_cache_demo.py prepare` 只读本地分词器。显式指定服务的 `run` 实发五条请求。保留一次性标记，终态后有额外数据时不能认领结果 |
| [视觉查询](VISION_SERVICE_V1.md) | `vision_query.py` 直接检查私有密钥文件。图像只需标准库，视频另需带 FFmpeg 的 OpenCV，默认在 CPU 子进程中采样。Jetson 硬解码仍为单独实验入口 |

下列项目操作使用[固定工具仓提交 `b62cc3141`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#项目查询日志对账与文件分页)的完整源码。下表中的工具独立于四个归档。
在 Linux 上使用 Python 3.11 或更新版本。Node 的时间戳和精确数字核对需要 Node.js 22 或更新版本。

| 应用需要 | 入口及限制 |
|---|---|
| 查询核准资料 | `tools/examples/project_query.py` 读取检出根目录的 `docs/` 下 Markdown 与 JSON，或 `build/q4t.release.json`。请用专用私有检出，资料可能进入模型上下文。只放可交给该服务的内容，排除在 Git 之外 |
| 对账或固定样例 | [核对原日志](#项目工具中断后逐项对账)用 `tool_recovery.py`。只看命令退出码不足以确定业务成功。固定样例见[工具往返](AGENT_TOOL_CLIENT_2026-11-02.md#只读工具往返示例) |
| 读取文件列表 | [Files 分页](APPLICATION_SERVICE.md#文件列表自动缩页)使用应用自己的 SDK 和匹配的 `tools/serve_responses/files_client.py` 或 `.mjs`。保持项目、用途、排序和最后确认的游标 |
| 转换旧式函数声明 | Python 使用 `tools/examples/legacy_tools.py`，Node 使用 `tools/examples/js/legacy_tools.mjs`。转换不发请求。Node 的 `project_profile.mjs` 只检查参数，实际读取前须另行授权 |

在工具仓根目录可用 `python3 -IB tools/examples/project_query.py --help` 离线检查。
命令行在线示例只用于获准的本机免密入口。需要鉴权时，给
`tools.examples.project_query.run` 的 `client=` 传入已配置的 `ChatClient`，
`base_url` 与其入口保持一致。已有任务保留原私有日志目录和原版本，不迁移到新检出。
开发实测仍须全程遵守[独占要求](../AGENTS.md#硬性约定)。

### 用 Node SDK 查询项目资料

新建多轮 Chat 查询请用[工具仓 `06b20eca9` 的源码和命令](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/06b20eca9ed826381940ba6a60586ec62da07a20/README.zh-CN.md#用-node-sdk-查询项目资料)。
在该仓根目录用 `python3 -IB tools/serve_protocol/query_project.py --help` 核对参数。
Linux 应用端需 Python 3.11+、Node.js 22+ 及明确选定的 OpenAI 包目录。
默认 SDK 为 7.47.0，也可选 `--sdk-version 6.34.0`。默认使用 SSE，`--no-stream` 选择 JSON。
服务端无需这些工具。四个既有归档的内容均保持原样。

只把获准交给目标服务的项目资料放在客户端私有检出的 `docs/` 或 `build/q4t.release.json`。
客户端读取能力原文并检查两端解释。需要固定协议时提供 `--protocol-sha256`。
Node 负责一次请求，Python 核对整批参数和工具顺序后才读资料，保留每次尝试及结果。
收到 `REQUEST_OUTCOME_UNKNOWN` 时，即使续答没有终态，也可能已完成本地读取。
等写入方退出后，用原版本的 `tools/examples/tool_recovery.py` [检查原日志](#项目工具中断后逐项对账)。
按工具标识、引用行号和摘要核对证据。检查过程不会重发或重做。
见[两版 SDK 和真实登记记录回放](evidence/serve-project-node-20261228/README.md)。

### 两轮发行记录查询包

从[工具仓的固定版本](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b62cc314117eea355708b3d7081ea4029766c48e/README.zh-CN.md#恢复两轮发行记录查询)为新任务取包。
在该仓根目录设置 `archive` 为待验文件，`app` 为新建的空私有目录。若自行构建，使用第一条命令输出的 `archive` 路径。

```sh
python3 -IB tools/client_handoff.py --release-lookup --build
python3 -IB tools/client_handoff.py --release-lookup --check "$archive" &&
  tar -xzf "$archive" -C "$app" &&
  python3 -IB tools/client_handoff.py --release-lookup --check-files "$app"
```

两次检查应给出 `files=14`，归档 SHA-256 为
`2f47a14b398c4dc2b7d99d71ee581af9f164947cc5834c8243a99ed20bb047a5`。

新建的 [`responses-release-v7` 自动查询](APPLICATION_SERVICE.md#responses-任务记录与手动接续)在交付轮询状态前，
分别保存两轮已核实的观察结果。保留最新私有目录及其中的 `poll-key`。首轮冲突时不读取资料，
第二轮与流历史冲突时不交付答案。仅核对本地凭据不会改写目录。
[Thor 中断复核](evidence/serve-lookup-pending-20261228/README.md)覆盖普通和 beta 路径。
手动入口和旧目录维持原有能力。

[前版查询包 `02043c7f8fad`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/184709354d0907396f05fb2d217c57cc14a2f9b0/clients.json)的通用读端可保存 `q4t_rp1`，
自动任务的首轮只保存 ID。无法打开 v7，在途操作继续使用原版并自行核对未记录的历史。

[旧查询包 `850cd95c7187`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/8d90387fc1006d354a50c254b2e0269594d120de/clients.json)可读取 `q4t_rc6`，无法恢复 `q4t_rp1`，原任务继续使用签发版本。
[旧查询包 `c98d9ea2a8ec`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6dcc3c09d0a2298c9730008049db7a0b1cf50a1d/clients.json)保留给原任务。此版核对工具用量，可读取 `q4t_rc5`，无法打开 `q4t_rc6`。

[旧查询包 `1d2f14555c4f`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/2bab9c374916bc2f52f37aeb447ee749ebebd7c2/clients.json)支持 `q4t_rc5`，保留给原操作。需另查托管工具用量和轮询时的模型用量。

[旧查询包 `66bd3e7060a5`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/4d9eabf22ce7c6a3a3cc7acc1ec5cc61a8b55551/clients.json)沿用原任务和断点，不能打开 `q4t_rc5`。先核对[跨轮省略](#核对跨轮省略的推理条目)。

[旧查询包 `194f4c82c8b8`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/b37c6143d770b8d35dcbf13a80922596dcfb15c2/clients.json)保留给原任务。另查[原请求窗口](#responses-后台窗口与原键查回)。

[旧查询包 `053b68f09fa4`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/a3deb78f2f8267d0f9c20cf7c2f3610ecd827062/clients.json)用于原操作。
若通过 Python 包装器提供默认请求头，恢复前请按[本版规则](evidence/serve-client-dependencies-20261228/README.md#恢复前检查)核对。

[旧查询包 `8d147749ecdd`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/6a73593abeea3ca2616de82ff7e024fa52c90b4d/clients.json)用于原操作。
请另查[原语音选项与音频事件](evidence/serve-speech-contract-20261228/README.md#恢复前检查)。

[旧查询包 `ee8b8b98964a`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/58e36e351e9b0d493b3c5d821fa0094d6fa04821/clients.json)用于原操作。
旧版的续流 GET 采用默认填充。派发前请另查[原请求控制字段](evidence/serve-stream-options-20261228/README.md#恢复前检查)。

[旧查询包 `272d12ff69a3`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/797eeb0f0d08376b63e5e6328a61c7e17ded2a3a/clients.json)继续用于原操作。
恢复前由应用自行核实[策略和断点](evidence/serve-image-policy-20261228/README.md#恢复前检查)。

[旧查询包 `8767323cd7a5`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/7b1ddedee2992af6b7d4cc32b6d9808d4c1cc2cb/clients.json)保留给原操作。
恢复前请按[本版规则](evidence/serve-history-contract-20261228/README.md#恢复前检查)核实历史和返回的工具结果，流中出现冲突时停止补查。
[原查询包 `e1407c7955b2`](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/d80bb6ffda73ddfd45906fdeb95eb425a16e02c1/clients.json)继续用于对应的既有操作，
派发或恢复前由应用核对原请求的工具结果媒体来源。
`--check-files` 只核对列出的客户端文件。客户机使用 Linux 和 Python 3.11 或更新版本。
Node 入口也通过本机 Python 子进程核对收据。应用按需提供 SDK，服务端无需安装此包。

* 在解包根目录另备核准的公开文件 `docs/evidence/<name>/issued.json`。
  `<name>` 须匹配 `[A-Za-z0-9_-]+`。使用可信交接中 64 位小写十六进制的文件摘要。
  例如[本次回执](evidence/nvfp4-device-20261229/issued.json)的文件摘要为
  `8082fc74ca958096909c16d4c059dffbeb26cb8879261b20a9801c5305b37ca9`。
  按原路径保留字节与换行，预期引用第 4 至 6 行，版本为 800。登记文件与当前运行状态须分别核对。
* 参照[示例与恢复边界](APPLICATION_SERVICE.md#客户端与恢复边界)选择 Chat 或 Responses。
  在解包目录的私有 `.q4t-work/` 或 `build/` 下为新任务指定尚未创建的目录。
  已有任务保留原客户端、原绝对路径、原用户、原记录与完整操作目录。禁止换包搬迁或重发不确定的写入。
  结果不明时按[查询错误](APPLICATION_SERVICE.md#发行记录查询的错误处理)对账。
* 这个包不含通用任务管理、项目标题、单独的写入助手或 `tool_recovery.py`。
  原引擎检出与查询包各自保留配套实现。工具仓从所选检出的 HEAD 核验，
  还原时取回原工具仓提交和完整归档。下文 `--source-commit` 仅用于配套工作区的三套旧有入口。

### 核对应用目录

新应用从[指定的工具仓](#选择和核验客户端)构建并核对四种包。
[交接回执](evidence/serve-projection-20261228/README.md)和
[完整清单](evidence/serve-projection-20261228/clients-after.json)给出该版来源和摘要。
旧任务应查签发时的记录，保留原件和原目录。文件名相同也要核对完整摘要。

| 新任务用途 | 工具仓选项 | 归档文件 | 文件数 | SHA-256 前缀 |
|---|---|---|---:|---|
| Chat 和 Responses 单轮读取 | 默认 | `q4t-chat-responses-handoff.tar.gz` | 8 | `1840fc20adff` |
| 工具续答 | `--tool-followup` | `q4t-responses-tool-followup.tar.gz` | 10 | `b739ae8e07c1` |
| 项目资料、标题和引用 | `--project-title` | `q4t-responses-project-title.tar.gz` | 16 | `f951bce1f65f` |
| [两轮发行记录查询](#两轮发行记录查询包) | `--release-lookup` | `q4t-release-lookup.tar.gz` | 14 | `2f47a14b398c` |

收到归档时先用对应的 `--check` 验包。解压到新目录或改用完整源码后，在执行示例或续读前再核对实际文件。
从工具仓根目录运行下列命令之一，路径换成包含 `LICENSE` 和 `tools/` 的应用根目录。核对当前工作区时填 `.`。

```sh
python3 -IB tools/client_handoff.py --check-files /path/to/reader
python3 -IB tools/client_handoff.py --tool-followup --check-files /path/to/followup
python3 -IB tools/client_handoff.py --project-title --check-files /path/to/project
python3 -IB tools/client_handoff.py --release-lookup --check-files /path/to/lookup
```

* `commit` 是当前可信工具仓的提交。`engine_source` 记录最初的引擎来源。
  恢复旧操作时使用签发时的工具仓提交。[前版四包](evidence/serve-projection-20261228/clients-before.json)的续答和项目标题包需要另行核对调用 ID。
  `--source-commit` 仅供[历史引擎入口](#生成与复核独立包)使用。
* `--check-files` 只读所选清单，逐件核对普通文件、执行位和 SHA-256。目录在核对期间应保持稳定，根目录本身、内部路径和清单文件都不能用符号链接。
  允许目录含其他文件。八文件检查通过仅说明这八项相符。需要标题示例时须用 `--project-title`。
* 输出的 `expected_archive_sha256` 来自登记，`archives_checked` 为 `false`。目录检查不读取归档，不导入代码，也不判断运行中进程实际加载的模块。
  应用仍需固定导入路径。核对失败时保留原目录，取匹配版本到新目录，重新核对后再切换。不要跨版本覆盖或继续签发检查点。

### 生成与复核独立包

新应用优先使用[独立工具仓](../README.zh-CN.md#离线核对客户端)。
下表只用于复核**历史引擎登记**。工具续答和项目标题包仍为上次由引擎登记的版本，
缺少[新版输入页校验](#查回动作工具声明和代理身份)。需要新包时按[工具仓清单](#核对应用目录)操作。

| 归档文件 | 用途和选项 | 交付说明 | 文件登记 |
|---|---|---|---|
| `q4t-chat-responses-handoff.tar.gz` | Chat 和 Responses 单轮读取，默认 | [八文件包](evidence/serve-poll-recovery-20261228/README.md) | [八文件摘要](evidence/serve-poll-recovery-20261228/readback.json) |
| `q4t-responses-tool-followup.tar.gz` | 工具续答，`--tool-followup` | [十文件包](evidence/serve-poll-recovery-followup-20261228/README.md) | [十文件摘要和源码](evidence/serve-poll-recovery-followup-20261228/readback.json) |
| `q4t-responses-project-title.tar.gz` | 项目资料、标题和引用，`--project-title` | [十六文件包](evidence/serve-poll-recovery-title-20261228/README.md) | [十六文件摘要和源码](evidence/serve-poll-recovery-title-20261228/readback.json) |

下列旧版复核命令在可信的配套工作区或签发时的引擎检出中执行。第一条从提交中的八个文件生成包并打印路径和摘要。第二条用于核对收到的包，替换成实际路径即可。两条命令可以独立使用。

```sh
python3 -IB tools/ci/client_handoff.py --build
python3 -IB tools/ci/client_handoff.py --check /path/to/q4t-chat-responses-handoff.tar.gz
```

[核验工具](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/ci/client_handoff.py)的 `--build` 和 `--check` 默认按 HEAD 提交核对来源，忽略工作区未提交的修改。`--check-files` 会读取指定目录中的实际文件，包括未提交的变化。若需复核早期包，给命令追加 `--source-commit` 和相应的完整 40 位提交 ID。使用当时将该包登记为当前包的提交，不能把归档摘要当成提交号。该提交须保留独立包交付记录和八文件清单。核对来源时可查看[交付记录](serve-master-goals-v2.json)中的 `execution_queue.chat_responses_client_handoff`。提交、证据或包内容不匹配时停止使用，先确认本次交接的提交和用途。

生成沿用 Git 归档和 gzip，写入 `build/clients/<sha256>/`，不会覆盖冲突文件。只读校验不解包到磁盘。验证通过后，将包解压到新的应用目录并保留相对路径。Python 和 Node 的 Chat 入口在 `tools/examples/chat_client.py` 和 `tools/examples/js/chat_client.mjs`。Responses 入口在 `tools/serve_responses/stream_client.py` 和 `stream_client.mjs`，附 TypeScript 声明。包中还包括许可证和两个传输模块。官方 SDK 由应用提供，Python 的 `tool_recovery.py` 随项目源码维护。核验无需模型、设备登记或网络服务。

复核历史十文件、十六文件包时，给上述 `tools/ci/client_handoff.py` 命令分别加
`--tool-followup` 或 `--project-title`。`commit` 标识交付记录所在提交，
`source_commit` 标识打包源码。配套工作区的默认 `commit` 仅在本地有效。
复核原登记时用 `--source-commit` 选择签发时含登记的真实引擎提交。
若交接 JSON 的 `tool_followup_client.matches_tree` 或 `project_title_client.matches_tree` 为
`false`，复建相应旧包还需取得登记的源码提交。浅克隆仅在所选文件的内容和执行位都吻合时可直接复建。
只读验包只需交付记录所在的提交和待验归档。摘要不匹配时暂停使用。

### 工具续答独立包

需要[核实已知 ID 的实际输入](#从续答输入页确认实际回填)、[续读断流](#从检查点续读工具续答)或[按原键恢复](#从原操作键核对续答输入)时，
从[固定工具仓](#选择和核验客户端)单独生成工具续答包。下列两条命令也可以分开执行。

```sh
python3 -IB tools/client_handoff.py --tool-followup --build
python3 -IB tools/client_handoff.py --tool-followup --check /path/to/q4t-responses-tool-followup.tar.gz
```

[当前清单与回退](#核对应用目录)共 10 个文件。需要一并核对[项目标题与引用](#核对工具续答里的项目标题)时选择十六文件包。
退回 `9591ab110a2c` 时可继续无模板任务，核对[两轮注册提示](#核实两轮注册提示)请保留新版。
退回 `6577fea7b4db` 时按已知 ID 重新核对输入，不支持组合续读或显式多代理选择。相关在途任务保留新版读取器。
Python 的 `stream_client` 与 `write_client` 都会[保留原项目](#为一次写入或恢复保留原项目)。
退回 `0fc211b6dd52` 时仍须按项目隔离客户端与环境。
其中 `write_client` 支持[固定配置核对上传](#多步核对文件时固定客户端配置)。
容器列表也可从本包读取。合并 Batch 结果可用工具仓源码。遍历 Files 可另取[工具仓源码](#工具仓源码客户端)。
用 `--check` 核实收到的归档后，解压到新目录，保留相对路径。应用机器只需这套文件和已适配的 SDK。
Python 在解包根目录导入 `tools.serve_responses.tool_input_recovery`，
Node 从 `./tools/serve_responses/tool_input_recovery.mjs` 导入。TypeScript 入口包含同名声明。
该目录内的 `write_client`、`stream_client` 和 `tool_input_recovery` 必须配套。不要覆盖已有八文件包的目录，
也不要让两套同名模块同时出现在导入路径中。工具续答包不含 Chat 示例或推理服务。

复建时检出签发记录的工具仓 `commit`，再按上面的命令核对完整归档和
`expected_archive_sha256`。`engine_source` 仅标识历史引擎来源，不能用于选择工具仓版本。
核对失败时暂停使用，保留原件、调用键和已确认的位置。历史引擎签发的任务仍按
[原登记](#生成与复核独立包)恢复。

## rev788 的随包基线

随包 Python、Node 读取器新增 Responses 推理与引用、MCP 目录、调用回执及审批条件核对，并检查 Assistants 消息正文、拒答和引用。调用方应传入原请求和实际选择的返回字段，保留同一 Run 的完整事件。若部分流后的查询返回 404，保留原响应 ID 和最后已核验的位置，核对租户与权限。不要自动重提可能包含工具的请求。 [两包六版 SDK](evidence/serve-guardian-readers-20261215/registration/readers.json) · [中断和跨租户错误](evidence/serve-response-lookup-errors-20261215/lookup.csv)

Chat 的文件部件只接受 PDF。使用同一租户的 file_id，或在 file_data 中传入 PDF，文件名不能单独作为来源。普通文本可以直接用 text 部件，文本文件可走 Responses 的 input_file。参见 [OpenAI 文件输入指南](https://developers.openai.com/api/docs/guides/file-inputs)和[原生规划对照](evidence/serve-chat-media-planning-20261215/README.md)。[原有 112 份结构合规请求](evidence/serve-chat-media-presence-20261215/README.md)中包含 28 个非 PDF 文件，规划时均按预期拒绝。新增两种 PDF 来源的 56 个请求全部通过。Python 2.8.1、2.33.0 用 extra_body 传入 moderation。

独立归档仍可单独更新。下文提到 rev786 仅表示当时的验证版本。

## Responses 中断后查询失败

[Responses 条目错误定位](evidence/serve-item-projection-20261218/README.md)通过 Thor 主机核对。非法工具调用 ID 和四种消息角色的空类型、空状态均指向出错字段。处理 `400 invalid_request` 时先看 `param`，再核对原始消息与调用 ID。使用 rev794 时，主备包仍返回旧错误路径。

主线源码新增 [Responses 读取余量错误](evidence/serve-responses-read-memory-20261216/README.md)。收到 `503 response_read_memory_exhausted` 后，保留响应 ID、原请求和最后核验的事件序号。已开流时先处理 `error`，不能据此判断生成失败。余量恢复后用同一租户重新 GET，流式请求带 `starting_after`。请勿重发创建请求或重新执行工具。本次六版 SDK 回放关闭自动重试，使用本机真实错误体。这项保护已进入 rev794，旧版 rev792 缺少此项保护。

[六版 SDK 的查询失败矩阵](evidence/serve-response-lookup-errors-20261215/lookup.csv)覆盖主备两份项目资料业务回包。两次原始跨租户查询均返回 404，主包使用 Python 2.8.1，回退包使用 Python 2.33.0。其余版本的实机错误栏留空。

离线回放保留未完整结束的 SSE，去掉最后一帧后按相同 ID 查询一次。四版 Python 均覆盖同步和异步，两版 Node 覆盖异步。20 次查询均收到官方 NotFoundError，保留 object_not_found 和原始错误体。40 次反例分别把错误伪装为成功、或用另一 ID 的合法结果替换，均由协议校验拒绝。未核验的正文不会推进游标，断点保持在序号 1。客户端未重新发起 POST。

调用方应保留响应 ID 和最后核验的位置，检查当前租户及访问权限。404 本身无法判断对象是否属于其他租户。请勿自动重提可能执行工具的请求。[回放脚本](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-response-lookup-errors-20261215/replay.py) · [验证记录](evidence/serve-response-lookup-errors-20261215/change-validation.json)

## rev786 的 Responses 和 Assistants 独立客户端

主线 `f0bdfb599` 提供[独立客户端的生成、核验和导入方式](evidence/serve-readers-standalone-20261215/README.md)。可直接配合 rev786 使用。包内含 Python 和 Node 读取器、类型声明及许可证。六版官方 SDK 的 120 次隔离回放结果与源码相同。本文下方的旧版独立归档保留作历史对照。

## MCP 工具目录与审批

[创建与计数的本地预检](evidence/serve-mcp-choice-20261221/README.md)先核对 `server_label` 及直接调用权限。要选择一台服务器的全部可用工具，省略 `name` 或传 `null`。指定单个工具时传非空名称。不要在允许列表中同时选择整台服务器和其中一个名字。不同服务器可以有同名工具。

声明上的 `allowed_tools` 可以限制名称或只读属性。给出多条同标签 `mcp_list_tools` 时按最后一条核对。缺少目录、上次发现失败、更新了同标签服务器的目标或选择策略时，由服务确认可用名称和数量。历史 `mcpl_` 目录的原声明保存在服务端，当前请求的顶层声明可能已变化。显式名称限制和调用方要求仍适用。只有父响应或会话标识时，仍需由服务解析历史。预检通过不表示已经取得调用授权或审批。

[服务地址与参数预检](evidence/serve-mcp-targets-20261221/README.md)接受 HTTP(S) 地址，IPv6 地址要加方括号。只在本地检查语法，部署端决定能否访问。隧道标识最多 256 字节，服务器说明最多 65536 字节。审批条件里的工具名单最多 256 项，每项非空且不超过 256 字节。对来源和策略已确定的内联目录，先按声明过滤，再检查保留工具的 `input_schema`。仅指定一个工具或关闭调用仍要检查其余保留项。

对于能从请求和目录判断的新直接调用，源码读取器还核对指定服务、可选工具名、允许的调用方和审批条件。审批续接与程序内部调用保留原有语义。[六版 SDK 的选择与审批对照](evidence/serve-response-mcp-policy-20261215/README.md)

调用回执还会核对完成帧与终态的返回值和错误。旧版字符串错误、新版对象错误和已知的工具失败结果均可保留。结果未知时按原 ID 查询，避免再次执行工具。六版 SDK 均已验证，rev786 主备仍使用旧读取器。[回执、错误类型与断点](evidence/serve-response-mcp-result-20261215/README.md)

使用源码版 Responses 读取器时，在创建、恢复和查询中传入原请求。两份读取器核对目录事件与终态、服务标签、工具过滤和可见审批决定。断流时从公开游标继续。只读提示不能代替执行授权。rev786 主备包未包含这项校验，依赖此保证的调用方应单独使用源码读取器。[六版 SDK 结果](evidence/serve-response-mcp-directory-20261215/README.md)

## rev786 随包能力

两包都更新了 Chat 和 Responses 读取器、Google、Dropbox 和 Graph 翻页以及宿主入口撤权。工具参数、结构化值和用量校验要传入原请求。已安装在包外的受保护宿主入口需按新包重新准备和核验，登记不会改写该副本。

四版 Python 和两版 Node SDK 回放两包的真实项目查询。20 次工具调用、20 次完整流与 20 次断流读回符合预期，100 个参数或计数错误、断流缺终态及无效结构化读回均被拒绝。 [SDK 对照](evidence/serve-reader-provider-release-20261215/registration/project-stream-sdks.json) · [随包读取器](evidence/serve-reader-provider-release-20261215/registration/packaged-readers.json)

同能力新主备之间允许服务接管。只读项目任务按主模型名和登记协议显式迁移。rev784 两个角色均可迁往 rev786 任一角色，新主备之间可以双向迁移。服务接管不会改写外部 SQLite。不能假定任务可原路写回 rev784。 [迁移矩阵](evidence/serve-reader-task-continuity-20261215/README.md)

## rev784 随包能力

旧式函数继续默认串行。显式并行沿用 tool_calls 和 tool 回填。两包都验证了 MKV 上传、红蓝画面顺序、输入用量、流式结果和持久读回。外来 EBML 和仅音频文件返回 400，跨租户读回返回 404。Python 随包读取器通过 149 项，Node 6.34.0 与 7.47.0 各通过 177 项。四版 Python 的同步和异步入口及两版 Node 完成 80 次错误或读回回放。另用两包原始报文验证 100 组流式读取，其中完整流和缺失终态后按同 ID 取回各 20 组，另 60 组无恢复的截断、改写和事件缺失均拒绝。这些 SDK 回放未再次请求模型。 [流式回放](evidence/serve-runtime-safety-release-20261215/registration/mkv-stream-sdks.json) · [客户端合同](evidence/serve-runtime-safety-release-20261215/registration/packaged-readers.json) · [错误回放](evidence/serve-runtime-safety-release-20261215/registration/mkv-error-sdks.json)

Chat、Responses 和 Assistants 的动作、工具上限、概率及结构化终态校验需传入原请求。此前针对 rev782 建议使用源码版的读取器现已进入主包和回退包。独立的项目任务命令仍从源码运行。 [发行](evidence/serve-runtime-safety-release-20261215/issued.json) · [12 组证据](evidence/serve-runtime-safety-release-20261215/registration/conditions.json) · [交接](evidence/serve-runtime-safety-release-20261215/registration/operator-readback.json)

## Responses 托管工具读取

调用创建、续接和查询方法时保留原请求，传给源码读取器。六版 SDK 已复核检索、MCP、解释器及容器命令共用额度，程序本身与其执行的托管工具分别计数。rev782 两包需配合新版读取器。[额度和参数复核](evidence/serve-hosted-call-budget-20261214/README.md)

## Assistants 流的动作与回填

Python 同步、异步和 Node 读取器会比对函数分片与最终动作。创建时传已知助手 ID，续问传线程与助手 ID，回填传线程、Run、助手 ID 和原始工具输出。省略原请求信息时只能检查流内一致性。rev782 主备包均需使用源码客户端才能得到这些保护。[Assistants 工具流对照](evidence/serve-assistant-stream-binding-20261214/README.md)

## Responses 的原请求与续读

向两端读取器传入未经修改的原请求。模型名或别名按原值核对。请求带 `input` 时省略上一响应和会话，表示新上下文。使用已有历史时须保留原始 `previous_response_id` 或 `conversation`。已知响应 ID 应一起传入。错配的终帧不会提交到游标。rev782 可直接配合源码读取器。[模型与历史身份](evidence/serve-response-context-20261214/README.md)

## Chat 的流式选择

直接调用 Python `complete` 或 Node `chat` 时，省略 `stream`、显式 `null` 或 `false` 都读 JSON。只有 `true` 允许非空 `stream_options`，其中提供的开关必须是布尔值。普通 JSON 回包仍须提供用量。桥接端按发送时的选项验收多候选流。工具日志仍须显式保存布尔模式。rev782 主备包使用明确布尔值，普通请求省略流选项。[请求与回包对照](evidence/serve-chat-stream-projection-20261214/README.md)

## Chat 显式取消

创建与取消共用[请求凭据检查](evidence/serve-wire-string-boundaries-20261216/README.md)。如传入 `request_id`，使用 1 至 128 个 ASCII 字母、数字、下划线或连字符，避开 `chatcmpl-auto-`、`cmpl-auto-` 前缀。`cancel_token` 须为 64 个小写十六进制字符。两者均不允许尾随换行。不要修剪后重试，取消时应原样使用创建请求的凭据。

Q4T 扩展 `POST /v1/requests/cancel` 在项目 Python 和 Node 客户端分别使用 `client.cancel(request)` 与 `await client.cancel(request)`。使用原请求的客户端身份、请求 ID 及取消令牌。两端均只转发两项凭据，要求 HTTP 202、JSON 和仅含 `cancel_requested: true` 的对象。不得据此断定槽位已释放。Node 的本地网络中止是独立操作。当前源码可配合 rev782，两份旧包中 Node 缺此入口，Python 对受理回执校验不足。[三种组合与旧包对照](evidence/serve-client-cancel-20261214/README.md)

[Thor 实机复核](evidence/serve-mps-client-lifetime-20261214/README.md)使用 rev782 主程序与源码客户端。Python 与 Node 各自对已出字的原流发出控制，错误令牌返回 404，原令牌返回 202。原流各收到一次 `explicit_cancel` 与一个末尾 `[DONE]`，后续请求正常完成。

## Chat 提交前的工具参数检查

调用 `tools.serve_protocol.check_contract.load_validators()["chat"].validate(body)` 时请使用同一提交的源码和合同。
切换调用方式后要重新核对整个请求。即使没有开启严格模式，失效的局部引用也会使需要编译的参数声明被拒绝。

| 本轮调用方式 | 参数检查 |
|---|---|
| 现代 `tools` 默认并行，自动选择且无其他约束 | 非严格声明可仅用于提示，仍检查参数和属性表的外层类型 |
| 旧式 `functions` 省略并行开关 | 按单工具检查。显式开启并行并自动选择、没有其他约束时恢复提示用法 |
| 要求单工具、指定工具、强制调用、JSON 回答，或含严格函数、自定义工具、非空允许列表 | 先核对全部定义再筛选。严格函数适用生成规则，非严格函数允许开放对象，但引用须在本函数内解析 |
| 禁用工具或自动选择的允许列表为空 | 不编译参数。其余字段和回答格式仍须合法 |

上述选择仅影响本轮声明。按键查回时仍用原始请求。普通 JSON Schema 工具无法核实所有跨节点引用，
需要配套校验器或原生预检。[原生与公开合同对照](evidence/serve-chat-parameter-selection-20261221/README.md)

## Chat 预检的请求复用

项目的 Python 源码客户端会在网络调用前记录模型名、模型字段是否存在及用户录音段数。将同一字典用于下一轮请求时，已发送请求的校验仍依据原值。rev782 的随包 Python 客户端需要保持原字典及其嵌套消息不变，直至收到回包。该检查不会给服务端未提供身份的历史计划补造模型或协议摘要。请勿在组装或序列化请求过程中并发改写输入。[单段、双段和文件预检](evidence/serve-preflight-binding-20261214/README.md)

## Responses 提交前的工具参数检查

创建用 `load_validators()["responses"]`，计算输入长度用 `load_validators()["input_tokens"]`。
两者都从 `tools.serve_protocol.check_contract` 导入。用原始请求校验，保留字段的省略与空值。
两种模式都检查内联声明和已知历史。多代理请求另外选择 `responses_multi_agent=v1`。

[程序工具与混合列表](evidence/serve-program-tool-choice-20261221/README.md)中的 `programmatic_tool_calling` 和 `code_interpreter` 必须先声明。按类型选择时只传 `type`。解释器的 `container` 放在声明上，可以引用 `cntr_` 开头的有效容器 ID 或指定自动创建。只允许 `programmatic` 调用的工具不能直接选，也不能列入直接调用的允许列表。

`function` 和 `custom` 的选择只传 `type` 和 `name`，说明、参数等放在声明上。避免重复选择。同名函数与程序工具按类型分别选择。MCP 目录中的名称要按 MCP 工具选择，不能当作已声明的函数。预检会应用已提供的 `additional_tools` 更新。只给父响应 ID 时仍需服务核对继承的工具。

[原生来源检查](evidence/serve-public-search-callers-20261221/README.md)会核对解释器的 `allowed_callers`，即使选择 `auto` 或 `none`。省略或传 `null` 时默认允许直接调用。显式列表可含 `direct` 和 `programmatic`，不能为空或重复。解释器自动容器的 `memory_limit: null` 与省略内存配置效果相同，响应仍保留传入的空值。直接创建独立容器时使用默认内存请省略该字段。

[选择搜索工具](evidence/serve-search-tool-choice-20261221/README.md)时，创建与计数可使用同样的 `tools` 和 `tool_choice`。选择 `web_search` 匹配普通版及 `web_search_2025_08_26`。选择 `web_search_preview` 匹配预览版及 `web_search_preview_2025_03_11`。普通和预览不能互代。`file_search` 只匹配文件搜索。声明多个来源时，每类只选一次，选择会展开到这一类的所有声明。不要把内部生成的名字当作公开函数。

下面的片段可把搜索限制在普通网页工具。用固定 SDK 时可用这一列表形式。显式按类型选择也适用于 q4t 原始请求。

```json
{
  "tools": [{"type": "web_search_2025_08_26"}],
  "tool_choice": {
    "type": "allowed_tools",
    "mode": "required",
    "tools": [{"type": "web_search"}]
  }
}
```

允许列表中的每一项都要写成单个工具选择，不能嵌套列表或附带声明字段。每个 `file_search` 声明可引用 0 到 16 个不同的 `vs_` ID，每个 ID 最多 128 个字符，只含英文字母、数字、下划线和短横线。可选的 `max_num_results` 为 1 到 50 的整数，`ranking_options.score_threshold` 范围为 0 到 1，包含两端。

只有已完成的工具发现结果能补入目录。预检不确认实际可访问的搜索源和向量库。

[直接选择 Shell 或补丁](evidence/serve-public-tool-choice-20261221/README.md)时，`tool_choice` 的类型要与可直接调用的声明一致。同名函数不能代替内置工具。`shell` 选本地环境时填 `environment.type="local"`，与独立的 `local_shell` 类型分开。仅允许 `programmatic` 的 `shell` 或 `apply_patch` 不能直接选择，也不能放入直接选择的允许列表。

固定 SDK 使用下面的请求片段强制选择 `local_shell`。q4t 也接受仅含 `type` 的直接选择，回包统一表示为下方的单项允许列表。

```json
{
  "tools": [{"type": "local_shell"}],
  "tool_choice": {
    "type": "allowed_tools",
    "mode": "required",
    "tools": [{"type": "local_shell"}]
  }
}
```

选择按本轮可见的工具更新检查。创建时显式启用或关闭 `multi_agent` 都会检查指定工具。启用后，字符串 `required` 还可由托管代理动作满足。计数选择 beta 历史时不要附带该配置。仅传父响应或会话 ID 时，服务还要读历史。预检不授权执行命令或应用补丁，应用仍须审阅实际动作。

[计算机工具的本地预检](evidence/serve-computer-preflight-20261221/README.md)覆盖公开选择和允许列表。显式提交历史时，核对已完成动作和原待确认项。旧动作不套用新声明的显示尺寸。同一调用只回填一份截图。检查 ID 须全部对应，附送的非空值 `code` 和 `message` 必须与原件一致。只传父 ID 时，服务负责读取所需检查。若应用还保存完整、按先后顺序排列的可信历史，可在通常的请求校验后额外核对。

```python
from tools.serve_protocol.check_contract import load_validators
from tools.serve_protocol.response_tools import validate_stored_results

def check_screenshot(request, history):
    load_validators()["responses"].validate(request)
    return validate_stored_results(request, history=history)
```

`history=None` 表示缺少前缀，`[]` 表示确认前缀为空。发现冲突会抛出 `ValidationError`，返回 `False` 表示仍需服务解析。即使返回 `True` 也只表示所给记录一致。先前的截图地址可因读取投影而隐藏，已记录的确认、类型和调用 ID 仍须匹配。提交新截图时省略未使用的来源字段，显式 `null` 也会被拒绝。文件 ID 只允许 1 至 128 个英文字母、数字、短横线或下划线。检查不访问文件、查验租户原件或替代[操作授权](#用截图续答)。

* 省略函数的 `strict` 或填 `null` 时，服务会尝试补齐对象的必填字段并关闭额外属性。
  能通过生成规则的函数会启用严格模式，其他参与编译的函数也要有合法的参数声明。
  指定 `false` 时保留原声明。指定 `true` 时声明本身就要满足严格规则。
  推断过程中若长度或数组数量上限超过 2,147,483,647，或引用遍历耗尽容量，
  即使暂时禁用工具或仅供程序调用也可能失败。修正声明后再提交，原样重试不能解除固定上限。
* 同时使用 `apply_patch` 或 `local_shell` 时，设置单次调用、要求调用或指定 JSON 输出，
  仍须检查普通函数的参数引用。内建工具的最终选择由服务决定。
  启用程序调用、文件搜索或网页搜索时，其严格声明也会触发同轮直接函数的参数检查。
  通过 `additional_tools` 追加或随已完成的搜索结果加载时同样生效。未完成的搜索不能提前启用这些工具。
* 一个需编译的普通全局函数名应由 1 至 64 个英文字母、数字、下划线或连字符组成。
  中文名可放在命名空间中。核对参数引用时每个函数独立解析，不能引用另一函数的定义。
* 使用工具搜索、延迟加载或同轮追加声明时，先核对所有初始和追加的参数声明。
  用 `tool_choice="none"` 暂停工具执行，也要通过这一检查。
* 计数允许 `tools`、`text`、`tool_choice` 显式为 `null`，创建时请省略。
  注册提示、旧会话和被引用的条目仍由服务端解析。公开校验不能确认权限或实际执行结果。

详见[普通与 beta 的原生准备对照](evidence/serve-response-parameter-selection-20261221/README.md)。

## Responses 向业务交付工具参数

使用 [独立包 `278304ac7d74`](evidence/serve-inherited-tool-projection-20261221/README.md) 或同版源码。
Python 的 `response_client_calls` 和 Node 的 `responseClientCalls` 都要传入原始请求。
先用读取器验证完整响应，核对业务执行记录后再派发。

* 顶层 `tools` 应回显本轮初始声明。省略 `strict` 时，客户端按提交的参数推断服务会采用的标记。显式必填列表仍核对顺序。
* 同名工具被已核验的历史替换后，参数和回填使用生效的声明。例如从按路径查文档切换为按行号查记录后，初始目录仍保留路径声明，调用却应提供行号。
  服务器发现结果要与提交的延迟声明相符。不要从响应导入执行权限。
  有同一父响应或会话的完整可信前缀且没有其他隐藏来源时，未声明的工具或尚未启用的延迟工具会在读取时被拒绝。
  提交完整历史的方法见[工具回填](#组装-responses-工具结果)。
* [受约束的参数](evidence/serve-constrained-function-arguments-20261221/README.md)还受工具选择和同批调用影响。

* 显式 `strict: false` 时，普通提示允许声明以外的参数形态。要求单次调用、指定或限制工具、要求 JSON 回答，或已启用严格函数、自定义工具及严格内建工具时，仍要匹配原声明。
  例如要求 `path` 的开放对象允许附加 `section`，缺少 `path` 会失败。
* 省略严格标记且无法推断时，保留原声明的要求。工具搜索及历史替换只在生效后影响判断。
  原生工具已满足必选条件或耗尽预算时，后续步骤可能恢复提示模式。
  等待客户端、程序尚未结束或服务端工具搜索尚未发布结果时，同批调用仍受原约束。
  流中先看到函数再看到文件搜索或 MCP 完成时，即使断流查回也按同批判断。若连续余流含函数结束、缺少对应开始事件，则函数在断点前已经开始。
  已错过托管完成事件时可能无法分辨步骤。需要确认分批的业务应先[复核同一 ID 的完整事件记录](#按原-id-复核工具事件顺序)，无法核实时由应用暂缓执行。
  注册提示继承的并行、工具选择和 JSON 格式可以收紧当前已知函数的约束。不能从回包新增调用权限。
  请保存实际发送的 JSON。Node 会省略值为 `undefined` 的对象属性，Python 的元组会成为数组。
* 按 ID 查询、原键查回和流式终态失败后不要执行工具。保留最后核验的游标和原操作记录。
  有旧会话或隐藏声明时，用可信的 `tool_history` 或 `toolHistory` 补足上下文。
  未解析的声明、一般正则和业务权限仍需单独确认。rev794 随包版本需应用自行核对。

## Responses 工具数量与终态

Python 同步、异步和 Node 在读取时传入原始创建请求，保留 `parallel_tool_calls`、`tools` 和 `tool_choice`。禁用并行限制整份结果中的直接函数和自定义工具合计最多一次。点名工具时只能调用一次。仅含直接工具的必选子集可以允许并行。拒答、预热和未成功结束的情况单独处理。JSON、流末、断点续读和查询都会拒绝含错误或未完成详情的成功回包。rev782 随包客户端未包含这些检查，当前可使用源码版。[六版 SDK 回放及动态目录边界](evidence/serve-responses-call-limits-20261214/README.md)。

## 旧式严格声明和并行回填

q4t 源码中，非空旧式控制配合显式 `parallel_tool_calls=true` 时，工具回复统一使用 `tool_calls`，同名工具按各自的 `tool_call_id` 回填 `role=tool`。命名选择即使只返回一个调用也有 ID。省略或关闭并行继续使用单个 `function_call`。这是 q4t 的组合约定。[并行函数与真实回填](evidence/serve-legacy-parallel-20261214/README.md)

历史中已含一个 `function_call` 时，新版原生入口接受同条消息的空 `tool_calls` 数组。Python 和 Node 源码客户端在构造消息副本时省略该数组，可与 rev782 配合。非空混用、错误类型和回填错名仍会被拒绝。[助手历史输入对照](evidence/serve-chat-nested-history-20261214/README.md)

需要改用现代回包时，用[配套源码](#工具仓源码客户端)。Python 使用 `migrate_legacy_functions`，Node 使用 `migrateLegacyFunctions`。缺省保持串行。两者均保留旧消息与精确数字，新的工具结果按 ID 回填。rev782 仍拒绝旧式声明直接开启并行。[旧函数迁移和任务恢复](evidence/serve-legacy-migration-20261214/README.md)

源码可在 `functions[i]` 传入 `strict`。默认返回单个 `function_call`，按原名称传回 `role=function`。rev782 使用 `tools[].function.strict`。使用 rev782 需要并行时保留已有历史，下一轮显式改用 `tools` 和 `tool_choice`，按调用 ID 分别回填。Python 和两版 Node SDK 已复核 Thor 的五份成功回包。[严格旧函数与实机回填](evidence/serve-legacy-strict-20261214/README.md)

## Chat 工具计划的响应核对

Python 的 `n` 省略或为空时按 1 处理。零、布尔值和不匹配的候选数均导致协议错误。多候选先核对全部结果，再用 `select(index)` 选择。已保存的多候选回包若缺少持久化选择，恢复器报告 `CHOICE_REQUIRED`，不产生待调用工具。[多候选恢复记录](evidence/serve-chat-choice-recovery-20261214/README.md)

项目的源码客户端在 JSON 和 SSE 解析后核对新旧回包形式、工具类型与名称、指定工具、允许列表、并行开关和必选调用。每个候选都要满足发送当时的限制。业务调用方继续校验参数与执行权限。[工具选择与历史记录复核](evidence/serve-chat-selection-20261214/README.md)

Node 源码客户端在返回工具计划前核对 HTTP 200、媒体类型和错误字段，Python 源码客户端按发送时的模型名、请求 ID 和候选数核对回包。两份 rev782 随包客户端仍有旧行为。 Python 的响应捕获回调可在提交后重用字典。Node 发现模型与预检同样核对状态和媒体类型。[回放与任务升级](evidence/serve-chat-http-contract-20261214/README.md)

## Node 流式工具分片

Node 源码客户端已修复工具调用后续分片的校验。省略调用 ID 或类型会沿用首次值，改写身份，或把 ID、类型或载荷设为 `null`，会使整个批次被拒绝。使用 Node 流式回包执行工具时，请使用源码客户端。rev782 两份包内的读取器仍有此问题。 客户端接收空工具项或无效选择项时返回 `ProtocolError`，不重试，不交付部分工具计划。[单工具与并行工具回放](evidence/serve-chat-stream-identity-20261214/README.md)

## 项目工具中断后逐项对账

对 [project_query.py](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/examples/project_query.py) 等使用同一格式的本地工具日志，
从原引擎检出或[工具仓源码](#工具仓源码客户端)执行[只读检查](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/tools/examples/tool_recovery.py)。
使用创建该任务时的检出，将 `RUN` 指向已停止的任务目录。工具仓也支持以 `-IB` 运行。
私有报告放在原目录以外，选择尚不存在的输出文件。

```sh
python3 -B tools/examples/tool_recovery.py --directory "$RUN" --output .q4t-work/recovery-private.json
```

先看顶层状态和预算。Python 应用若在[执行前明确拒绝整批](AGENT_TOOL_CLIENT_2026-11-02.md#python-在派发前拒绝整批工具)，
报告用 `rejected_tool_calls` 单列累计拒绝数，保留原始参数和全部反馈。该轮占一次请求，
不占工具执行次数。只缺历史时可直接从拒绝记录恢复历史，不会自动请求下一轮。
缺少拒绝记录时不得据此推断工具未启动。遗留临时文件、混入执行记录或摘要不符时保留现场。
旧版读取器会拒绝新格式，回退仍用同版源码检查原日志。[进程中断回放](evidence/serve-tool-rejected-batch-20261222/README.md)

仅当原请求、回复和已有执行记录核对无误且当前批次还有缺项时，
私有报告才有 `incomplete_tool_batch`。其中 `round_index`、`choice_index` 和每个调用的
`index` 均从 0 开始。凭这三个位置和 `call_id` 对账，后续轮次可能重用相同的 ID。

| `calls[].state` | 依据和操作 |
|---|---|
| `RESULT_RECORDED` | 已有匹配结果，按 ID 查 `known_results`。工具返回的错误也属于结果，不能据此判定业务成功。 |
| `OUTCOME_UNKNOWN` | 有开始记录但无结果。先与实际执行方对账，禁止自动重放。 |
| `NOT_STARTED` | 未见开始记录。仍须确认日志完整、核实其他未知结果、当前授权和预算。预算耗尽时不要执行。 |

`pending_tool_calls` 保留全部缺结果的调用，不能当成可执行列表。旧版清单缺少上述明细时，
用新版源码复核原始记录。终端只给状态、预算和操作提示，具体错误与工具明细留在私有报告。
源路径解析失败、输出位置不允许或无法确认写入时，命令以非零状态退出，不回显路径。
先检查目标是否已有完整文件，保留已有文件，必要时选新路径再试。
即使退出码为 0 也要检查 `state`。例如，将普通文件传给 `--directory` 会得到
`RECORDS_INVALID`，请保留现场并核对日志目录。此工具不改日志、不发请求、不执行工具，未包含在八文件独立包中。

## Chat 断流后的原键查询

已存的流式 Chat 拿不到完整回答时，先确认入口支持[创建回执](evidence/serve-chat-creation-receipt-20261217/README.md)。
用原键和未修改的首发参数调用恢复助手，助手会自动添加 `q4t_replay_only=true`。直接用 SDK 或 HTTP 只查询时才手动加标记。
把已收的连续原始字节从头传给 Python 的 `received_sse` 或 Node 的 `receivedSse`。缺少完整选择事件时省略此参数，此时无法核对首发片段。
[完整源码与独立包 `49b10851fe16` 支持含服务错误的前缀](evidence/serve-chat-diagnostic-prefix-20261221/README.md)。原键查询或已知 ID 的 GET 都会核对错误之前的选择、工具、用量和结束状态。
错误后的单个可选 `[DONE]` 不能补齐缺失的选择。查回时再次遇到服务错误仍抛出异常。退回 `914885299e1b` 或使用设备包时保留原始字节并人工核对这类诊断。
查询返回的流从头重建，分片可以不同。确认已收字段和终态一致后，再以工具调用 ID 核对实际执行记录。
使用[独立客户端](DELIVERY_QUEUE_2026-12-12.md#已核验的源码与独立客户端)可复核
[六组原始流](evidence/serve-chat-stream-prefixes-20261220/README.md)，包括并行工具、拒答和语音。
未得到确定结果时保留原记录，避免再次创建或重复执行工具。

## Chat 流式工具的名称绑定

建议使用新版 Python 或 Node 的 `ChatClient`，随后对完整结果调用 `prepare_tool_calls` 或 `prepareToolCalls`。
例如同时声明 `read` 与 `read_more` 时，`read` 已收到非空参数后不能再追加 `_more`。
遇到冲突，停止整批工具分发并保留原始事件。先核对执行记录，不能把断流当作未执行的证明。

离线处理原始 SSE 时，先将原请求与解析结果交给 `validate_tool_selection` 或 `validateToolSelection`。
在原解析结果上检查并制订计划。只保存拼接后的消息或复制为普通 JSON 会丢失分片边界。
断线查回可提供原始 SSE 前缀。开始收到参数后，查回结果的名称须与已见名称一致。
rev794 随包客户端和 `18cf19d97828` 缺少这项完整流保护。依赖它时使用[新独立包及回退说明](evidence/serve-chat-tool-name-20261219/README.md)。

## 核对 Chat 工具选择

从[独立包 `b4f04eb5d4a2`](evidence/serve-chat-tool-controls-20261222/README.md)起，Python 和 Node 的 Chat 客户端在创建、按键查回和按 ID 读取前检查本轮声明与选择。离线用 `validate_tool_selection` 或 `validateToolSelection` 核对原请求和完整回复。工具是否允许执行、参数能否用于本次业务仍由应用判断。

* 现代工具默认自动选择。没有指定选择时省略 `tool_choice`。仅在本轮使用非空的 `functions` 或 `function_call` 时，`tool_choice` 才能为 `null`。历史中已完成的函数调用不改变此规则。
* 将说明、参数和格式放进声明。具名选择及允许列表中的引用只放类型与名称。例如 `{"type":"function","function":{"name":"read_release"}}`。不要把完整声明当作引用传入。
* `parse_response=false` 的消息可保留普通非严格函数供模板使用，省略选择与并行开关。离线复核和 Batch 成功行也按此检查。即使正文是普通文本，原请求含不适用的控制时也会失败。
* 现代工具最多 128 项，旧式函数声明为 1 至 128 项。需要编译工具约束时，全部声明的名称都须由 1 至 64 个英文字母、数字、下划线或短横线组成，包含未被选中的工具。无约束的自动选择、禁用调用或空的自动允许列表仍可使用普通函数名称。

新建前遇到本地错误先修正请求。恢复已有任务时保留原始请求和回包，核对客户端版本与原有选择，不得为通过检查改写原请求或重发创建。参数模式、语法可编译性和服务配置仍需由服务端检查。

## 离线还原已保存的 Chat 消息页

Python 调用 `restore_stored_messages`，Node 调用 `restoreStoredMessages`。提供原完成 ID、按升序排列的完整消息页，已知总数时传入 `expected_count` 或 `expectedCount`。
[八文件包 `b4399e9c1b11`](evidence/serve-chat-page-snapshot-20261223/README.md)和同版源码每页只取一次数据，用同一份内容计量、校验与还原。调用方仍应保证同一来源且整轮稳定。助手返回输入历史，生成的回答单独保留。校验失败时保留原页，勿按部分记录执行工具。

所有页重新编码后合计最多 32 MiB，包括原始分段、投影和 Base64。录音按原始分段跨页计数，最多 8 段。25 MiB 是原生输入的音频源文件上限。Base64 膨胀后，离线页可承载的录音总量还会受整轮上限影响。需要在线查回时另按下节固定项目。

## 从同一项目读取 Chat 历史

[八文件包 `c772d3528d2d`](evidence/serve-chat-history-project-20261222/README.md)的 Python 标准库与 Node 助手在一次
`stored_turn`、`storedTurn`、`stored_messages` 或 `storedMessages` 内读取原入口和凭据。
应用随后替换客户端配置只影响下一次调用。标准库 opener 默认头改变，或 Node SDK 组装的请求头改变，
都会在发送下一页或缩页请求前报错。Node 的逐请求自定义头也须保持稳定。

完整源码里的 Python SDK 助手 `restore_stored_turn`、`restore_stored_history`、`list_stored_messages`
及对应的 `_async` 入口保留原项目、组织和默认头，包括未设置的情况。共享 HTTP 客户端默认头改变时停止。
普通消息 GET 沿用调用方重试配置，整轮与压力缩页由助手控制。动态密钥提供方须持续返回同一租户的凭据。

不同项目请分开客户端和传输。自定义传输、代理和钩子须保持原路由和身份。独立调用之间由应用核对配置，
并保留原请求和历史标识。错误后丢弃未核验的页，确认原入口再查回，不能重发创建。
整轮依赖服务端历史标识，rev794 仍须使用唯一完成 ID。

## Chat 工具结果的原生文本简写

一般用字符串或显式的 `{"type":"text","text":"794"}`。如果应用要保留 q4t 原生请求里省略
`type` 的文本段，可使用[独立包 `02a4152a79d1`](evidence/serve-chat-result-parts-20261222/README.md)
或同版源码。假设这一轮只有一个调用，`turn` 已通过校验，`history` 尚未追加这轮回答。

```python
messages = append_tool_results(
    history, turn, {call_id: [{"text": "版本 "}, {"type": "text", "text": "794"}]},
    native_text_parts=True,
)
```

```js
const messages = appendToolResults(
  history, turn, {[callId]: [{text: '版本 '}, {type: 'text', text: '794'}]},
  {nativeTextParts: true},
);
```

`append_tool_errors` 和 `appendToolErrors` 接受同一选项，反馈由应用提供。
只允许现代工具和自定义工具省略文本类型。至少一个分段，每段的 `text` 必须是字符串。
可保留合法的 `prompt_cache_breakpoint`。显式 `type: null`、图片、未知字段和旧式函数数组仍会失败。
通用 SDK 类型声明、默认模式及 Python 持久执行记录仍用显式类型。
回退后按完整格式新建结果，已提交的请求按原件查回，勿改写后重发。

## Chat 多轮历史的空值与工具结果

前一轮的助手消息与本轮的工具选择分开处理。以下规则适用于 q4t 的 Chat 与预检入口。

| 需要发送的内容 | 处理方式 |
|---|---|
| 助手没有正文 | 可以显式传 `"content": null`。省略 `content` 时须有非空调用列表、旧式调用对象、拒答字符串或有效的[音频引用](#使用已有语音回答续聊)。空数组或一组空字段不能替代这些内容。 |
| 现代工具与自定义工具 | 以 `tool_call_id` 对应同批唯一的 `id`，每次调用各回填一次，结果可以换序。不要把空结果写成 `null`。已拒绝的参数原文可以保留在历史中，工具执行前仍要校验。 |
| 旧式函数 | 紧随一个同名 `role=function` 的结果，允许 `content=null`。过去调用过旧式函数不改变本轮输出格式。 |
| 本轮工具选择 | 使用非空值的 `functions` 或 `function_call` 时，`parallel_tool_calls` 默认关闭，显式开启后改收带 ID 的 `tool_calls`。现代工具默认开启并行，显式关闭仍须按 ID 回填。两种模式都不能把并行开关写成 `null`。一般应省略未设置的 `tool_choice`，仅启用旧式控制时可传 `null`。 |

[六版 SDK 的请求与回填核对](evidence/serve-chat-conditional-history-20261219/README.md)使用离线传输。
历史接受规则不能替代对新回复的终态检查。收到拒答或截断时不要执行工具。

## 助手历史中的空推理字段

助手历史的两个推理字段中仅一个有文本时，源码版 Chat、审核和 Evals 现能读到相同内容。Python 与 Node 源码客户端会在下一轮的请求副本里去掉与字符串配对的空字段。原始历史、已存回包和调用 ID 保持不变。原生服务仍拒绝内容不同的两个字符串。如果助手历史同时含有 `reasoning` 和 `reasoning_content`，且其中一个为 `null`，rev782 两份包的审核或 Evals 可能漏掉另一个字段的文本。使用新版源码客户端，或只发送有值的字段。允许不受控调用方直接提交这类历史且依赖审核的部署，需要先升级服务端或在入口验证字段。 [验证记录](evidence/serve-history-alias-projection-20261214/README.md)

## rev782 的随包读取器

原生预检可核对媒体输入、协议与模型名称。Chat 和 Batch 可在已转写的录音上设置缓存断点。Chat 支持历史语音引用、空工具字段与可空响应格式。Python 和 Node 客户端可以核对审核、语音、工具与流式文字。使用 Responses 时，只有在同一授权历史中能唯一匹配待回填函数，才可省略调用 ID 或传空值。未提供封装总时长的 WebM 需要可靠的末帧时间区间。

实际分发的 13 份客户端文件在两包间一致。逐包核对 SHA-256 后使用隔离副本，通过 86 项 Python 合同，Node 6.34.0 和 7.47.0 各通过 114 项。四版 Python 的同步和异步入口及两版 Node 用签封服务的原件回放 60 次 HTTP 请求，校验截断 WebM 的错误字段、同租户读回和跨租户拒绝。 [两包身份与用例](evidence/serve-inference-contract-release-20261214/registration/packaged-readers.json) · [错误原件与 SDK](evidence/serve-inference-contract-release-20261214/registration/webm-error-sdks.json)

原始流式请求及相关工具和审核选项应传给读取器。默认部署的别名列表为空，按需配置。下文标有 rev780 的限制适用于该旧版本。

## Responses 的审核回执

从 rev782 随包客户端或源码加载 `tools/serve_responses/stream_client` 中的读取器。传入原请求，只有成功读回并完成审核后才能分发工具调用。示例中的 `body` 是已经提交的非流式请求。后台任务须等到终态后再校验，查询时也传原创建请求。

```python
from tools.serve_responses.stream_client import read_response_resource

response = read_response_resource(client.responses.create(**body), request=body)
stored = read_response_resource(client.responses.retrieve(response.id),
                                response_id=response.id, request=body)
```

```js
import { readResponseResource } from './tools/serve_responses/stream_client.mjs';

const response = readResponseResource(await client.responses.create(body), { request: body });
const stored = readResponseResource(await client.responses.retrieve(response.id),
  { responseId: response.id, request: body });
```

历史查询需要已保存的响应和原客户身份。只需传入 `moderation` 和 `prompt_cache_options` 两项原始选项即可校验，Python 也读取 `extra_body`。省略请求时仍校验现有回执，但无法发现整份缺失。分类用量见 `q4t_moderation_usage`。打分可能返回明确的分类错误。拦截模式缺少判定时读取器报错。早期失败、取消或已拦截的终态都不能触发工具。[六版 SDK 实测及随包版本](evidence/serve-response-review-20261214/README.md)

## 使用已有语音回答续聊

从成功结束的回答中选择一个候选。Python 可以把 `choice.message.model_dump()` 放进消息列表交给项目的 `make_request`，Node 可传 `choice.message` 给 `makeRequest`。使用 SSE 时先收齐增量和终态。两种构造器均保留助手文本、已有工具调用及对应结果，音频只发送 ID。用户的 `input_audio` 仍携带录音。

[八文件包 `3f1b92ffda03`](evidence/serve-chat-audio-transcript-20261223/README.md)和同版源码会先检查完整的 `audio.transcript`。它须是有效 UTF-8，长度为 1 至 1,048,576 字节，且不含 NUL。流中单个空片段允许保留。遇到转写错误时保存原回包，停止工具分派或回填，勿将损坏记录简化为 ID。已有纯 ID 引用可照常发送。通用 JSON Schema 的 `maxLength` 按字符计算，使用外部校验器时还要按 `x-q4t-max-utf8-bytes` 核对字节数。

直接使用官方 SDK 或 rev780 随包客户端时，引用以前的语音可写成 `{"role":"assistant","audio":{"id":"audio_example"}}`，将示例 ID 替换为同一客户实际取得且未过期的 ID。引用失效或无权访问会得到 404 `audio_not_found`。应用应保留本地原件，不能自动重放先前执行的工具。[JSON、SSE、工具、双候选和历史回包](evidence/serve-audio-history-client-20261214/README.md)

同一助手消息有 `audio.id` 和带引用的单段拒答时，引用的起止位置按原片段的 Unicode 字符计算。
例如“只读😀”的最后两个字符对应区间 `[1, 3)`。新版服务把不同的转写附在原文之后。
rev794 在这个组合下可能把位置套用到转写，或拒绝合法的引用。尚未换包时，先保留原文与引用，
将不同的转写作为单独一条助手消息发送。不要通过修改偏移来适配旧程序。

恢复历史时，使用 `original_content_parts` 还原原文。原请求中 `refusal: null` 会在公开页上显示为合并后的拒答文字。
Python 与 Node 读取器恢复片段后省略重复字段，保留不同的独立说明和原音频 ID。
[两种长度的原生验收与六版 SDK 对照](evidence/serve-audio-refusal-citations-20261220/README.md)

## Chat 名称与能力发现

使用主名时，源码版 Python 和 Node 都能读取 rev780 的能力文档。rev780 两份包内的 Node 读取器只接受旧模板。rev782 随包及源码读取器还识别 `qwen3.8-openai-v4`，同时核对其 JSON 和流式拒答声明。

在声明别名的服务上，Python 调用 `client.capabilities(model="项目/voice", protocol_sha256=pin, template_sha256=reference)`。Node 可用 `new ChatClient(OpenAI, {baseURL, model: '项目/voice', protocolSha256: pin, templateSha256: reference})`，再调用 `await client.capabilities()`。两个摘要分别对应受信发行记录的协议和模板参考文件。

能力文档的 `model` 是主名，`model_aliases` 是当前 Chat 可选别名。只有主名的旧能力文档只确认该主名。别名预检在 `requested_model` 返回请求名；实际 Chat 的 JSON 和 SSE 在 `model` 返回请求名。独立 ASR 条目可出现在模型目录。六个 SDK 版本已完成两代发现、项目查询与流式工具回填的回放。[实机与读取记录](evidence/serve-model-discovery-20261214/README.md)

## 续答时核对程序归属

使用[八文件独立包 `e19ce06aa2af`](evidence/serve-program-dispatch-20261222/README.md)。发出续答请求前，按原租户留存完整、有序、已解析的输入和输出。
传入本轮请求时，把本轮输入之前的记录作为本地证据。不要重复放入本轮回填。

| 已核对的前序 | Python 的 `tool_history` 或 Node 的 `toolHistory` 中的 `inherited` |
|---|---|
| 前一次响应 | 提供 `previous_response_id` 和 `items`，其中包括之前的用户输入、程序、子调用和已回填结果 |
| 会话 | 提供 `conversation` 的 ID 和创建前的完整 `items`。已核验为空时才传空数组 |
| 仅有部分页面，或另有尚未解析的历史 | 不把片段当成完整证据。取齐记录并核对原始授权后再处理工具 |

本地证据不随 SDK 发给服务。JSON、SSE、续读和同 ID 查回都要用相同的请求与历史。
已确认的程序可以继续，即使它未在本轮重新声明。新程序必须获准。子调用按原程序和调用 ID 逐项回填，
未收齐结果时不得把程序标为完成。`program_output` 的 `incomplete` 同样结束该程序，不能再派发。
即使响应整体完成，待执行函数列表也会过滤已结束程序的子调用。原始记录仍可用来查账。
已终止的程序不会代替结构化终答。失败、取消和截断记录的程序调用 ID 同样不能复用。
客户端执行的 Shell 也需回填，本地结果允许空数组。Python 的[历史分页值](#从带小数的历史续读)可原样交给读取器。对外展示的结果只有条目 ID 时，必须能从历史中找回对应的程序调用。
冲突时保留原游标，不执行工具。隐含提示、托管会话或未解析的加密前缀仍可能隐藏状态。

[项目登记示例](#读取结构化项目查询)由主助手给出最终答案和拒答，子助手消息单独处理。
程序 ID 匹配不授予执行权。服务端负责验证指纹和权限。

### 在续答中保留程序派发原件

程序第一次调用工具时，保存原始请求、独立记录的响应 ID 和完整的已完成响应，含当时的工具列表。
若由注册提示提供工具声明，另存入口实际选择的版本。模板的引用和当前同名函数无法单独证明原声明。

* 使用[工具续答助手](#从续答输入页确认实际回填)时，父轮若启动程序，传入原始父请求和响应。
  父轮使用模板时传 `parent_prompt_version` 或 `parentPromptVersion`。本次续答自己的模板仍单独传入。
* 已经是后续轮次时，按[原程序的第二次工具调用](#原程序的第二次工具调用)提供 `program_dispatches`。
  其中每条记录的 `prompt_version` 保存该次派发实际使用的注册版本。若该轮审批了 MCP 请求，
  在同一条记录的 `mcp_approval_requests` 中保留独立提案。Python 与 Node 内层字段同名。
  这些提案只用于核对原派发。续答轮的审批仍按[当前的实际决定](#区分注册提示中的历史与本轮审批)单独处理。
  仅用八文件包时，必须自行向读取器传递这些原件。
* 同批启动的多个程序共用一份完整原件。仍有程序在等待时保留全部兄弟程序及其发布顺序。
  最后一个程序完成或以 `incomplete` 结束后，助手不再将这份原件带到下一轮。历史账本继续保留。
* 原始记录仅供本地比对，可能含私有请求信息。不要发送、打印或混入应用请求。
  原键查回保留当时省略的调用 ID。按 ID 查回时只能在核对副本内补全目标。
  冲突时不派发，不重写结果，保留已确认位置。

旧包可能在首次回填后丢失原件。回退时用原签发包读取旧断点，另外用含此修复的完整文件集和原件核对后续子调用。
[普通及 beta 查回记录](evidence/serve-followup-program-20261223/README.md)

### 原程序的第二次工具调用

首次派发时从同一租户的可信账本留存实际发送的 JSON 请求、原始完成响应和单独记录的响应 ID。
后续同一程序再次发出函数或自定义调用时，把这些原件放在本地历史的 `program_dispatches`。
原件要有初始工具列表、程序和已发布的子调用。初始列表可来自原始请求或经核实的原注册版本。仅有工具回显、脱敏指纹或本轮同名工具时，不能据此回填。

```python
from tools.serve_responses.stream_client import response_client_calls, response_tool_outputs

origin = {"request": first_request, "response_id": first_id, "response": first_reply}
history = {"inherited": {"previous_response_id": previous_id, "items": verified_items},
           "program_dispatches": [origin]}
options = dict(request=second_request, response_id=second_id, tool_history=history)
calls = response_client_calls(second_reply, **options)
# 先核实授权和实际执行账本。results 只包含此次核实的新结果。
items = response_tool_outputs(second_reply, results, **options)
```

Node 使用 `responseClientCalls`、`responseToolOutputs`，选项为 `request`、`responseId`、`toolHistory`。
内层字段和上例相同，结果用按调用 ID 索引的 `Map`。读取、断点续读和核对[原始提交](#单次发送后如何核实结果)须用相同原件。

- 一次可提供 1 至 64 个不同的原始派发。原请求也有继承或引用时，在该原件的 `tool_history` 内提供它当时的记录，禁止递归放入派发列表。
- 原派发的本地历史保留分页助手读到的精确数字。收发正文仍须为原始 JSON。
- 同一回复并行启动多个程序时保留完整原件和各自的发布顺序，包括当场结束的程序与终态。只给仍开放的程序续答，全部结束后不再附该原件。
- 初始工具列表的同一命名空间中，函数与自定义工具不能重名，包括延迟加载的工具。
- 使用会话时把 `inherited` 内的 `previous_response_id` 换成 `conversation` 和实际会话 ID。有服务端前序时，不得拿本轮新增输入冒充已派发历史。
- 完整重交且没有服务端前序时，全部历史已经在请求的 `input` 中，省略 `inherited`。已知未存储的父响应不能通过 HTTP 的 `previous_response_id` 查回。同一 WebSocket 连接的缓存另按连接规则处理。
- 原始工具声明不明确、程序已结束或结果已确认时，保留原件核账。不要把本地历史放进请求正文，不要重发工具。文件和媒体的实际内容、封存权限及执行副作用仍由应用与服务核实。

[六版 SDK 的两次调用和真实 CSV 查询回放](evidence/serve-program-dispatch-20261222/README.md)

## 程序化工具的命名空间与调用方

Python 2.8.1、2.33.0 使用源码 `tools/serve_responses/program_client.py` 的 `ProgramResponse` 和 `ProgramStreamEvent`。在 `responses.with_raw_response` 的结果上调用 `parse(to=ProgramResponse)`，同步流传 `Stream[ProgramStreamEvent]`，异步流传 `AsyncStream[ProgramStreamEvent]`。同时读取压缩或 shell 进度事件的应用把 `compact_client.py` 放在同一目录。3.42.1 和 3.55.1 直接使用 SDK 自带的程序类型。Node 6.34.0、7.47.0 的 TypeScript 客户端可用配套的 `ProgramResponse<Response>` 和 `ProgramStreamEvent<ResponseStreamEvent>`。 [六版合同](evidence/serve-program-tool-contract-20261213/README.md)

读到 `namespace` 后，从子工具的 `allowed_callers` 读允许的调用方，从函数的 `output_schema` 读结果约束。工具调用的 `caller.type` 为 `program` 时，`caller.caller_id` 对应父程序的 `call_id`。两种资料查询的结果都附有原文行号。只使用 rev776 随包文件的旧 SDK 应用仍受原声明限制，可先使用这三份主线客户端源码。 [真实回包与修复前后对照](evidence/serve-program-tool-contract-20261213/matrix.json)

工具发现可能返回 `tool_search_call` 和 `tool_search_output`。客户端执行的搜索会给出供回填的 `call_id`，服务端执行时可为空。展开 `tool_search_output.tools` 后，子工具与顶层声明使用相同的字段合同。Python 用 `async_`、Node 用 `async` 读取函数／自定义工具的异步标志，延迟加载字段均为 `defer_loading`。rev780 已随包提供补全后的两份声明。仍使用 rev778 配旧 SDK 时需使用主线的 `program_client.py` 或 `stream_client.d.mts` 取得此次补全的类型。 [逐版读回与样本](evidence/serve-async-tool-flags-20261213/README.md)

查询以往工具调用时，Python 可直接沿用官方分页器。需要控制每次请求与断点时改用[按页重取](#responses-输入项分页与重取)。下例使用已开启 `_strict_response_validation=True` 的 `client` 和有权访问的响应 ID，读到后续页时仍校验发现项与嵌套工具。

```python
from openai.pagination import SyncCursorPage
from tools.serve_responses.program_client import ProgramResponseItem

raw = client.responses.input_items.with_raw_response.list(response_id, order="asc")
page = raw.parse(to=SyncCursorPage[ProgramResponseItem])
for item in page:
    if item.type == "custom_tool_call" and item.async_:
        print(item.call_id)
```

按进度恢复请看[会话历史分页与重取](#会话历史分页与重取)。查询 `client.conversations.items` 时使用 `SyncConversationCursorPage[ProgramConversationItem]`。异步分别使用 `AsyncCursorPage` 和 `AsyncConversationCursorPage`，通过 `async for` 读取。Node 使用官方列表方法及 `ProgramHistoryItem<ResponseItem>` 或 `ProgramHistoryItem<ConversationItem>`。 [原始历史页与游标验证](evidence/serve-tool-history-20261213/README.md)

## 自动容器和 Evals 采样凭据

Responses 的 Code Interpreter 自动容器可携带租户授权的域凭据。原生服务保留可见的域名和文件 ID，SDK 的工具声明、流终态、同 ID 读取和 Evals 运行资源均去除私有授权。Thor 真实采样通过了 1 次项目回执评分。Python 3.55.1 的标准客户端读取三个真实正文；严格 Evals 读取沿用项目可空类型。使用设备发行的客户需要取得包含这项修复的双包。 [运行与 SDK 记录](evidence/serve-container-tool-credentials-20261212/README.md)

## 从托管 shell 回答下载文件

[当前源码的实测结果](evidence/serve-shell-file-citations-20261216/README.md)适用于直接和程序内调用。模型回答中的 sandbox 地址匹配同一响应内唯一的已提交助手文件时，读取 output_text.annotations 中的 container_file_citation。实时流会先发 response.output_text.annotation.added。核对终态后使用同一客户的密钥访问 GET /v1/containers/{container_id}/files/{file_id}/content。标识来自引用，不能把回答中的路径当成本机路径。文件随后仍可能被更新或过期。

[独立读取器](evidence/serve-container-citation-checks-20261216/README.md)核对 Unicode 范围、单次解码后的路径、文件名和可见的工具容器。恢复程序时保留原请求的输入前缀，并在读取时传入 request。历史调用与原请求都不可见时，客户端无法核对准确的容器 ID。下载仍需以实际服务端返回的资源和权限为准。

rev792 的直接和程序化 shell 均已提供文件引用。rev790 没有这项能力。旧执行记录缺少文件清单时只回放命令结果，不从当前工作区推断应下载的内容。需要确认历史版本时应保留原下载和摘要。不要为了重建引用重复执行可能产生副作用的命令。

## 程序调用离线 shell

在 Responses 的 `tools` 中同时声明 `programmatic_tool_calling` 与带 `allowed_callers: ["programmatic"]` 的 `shell`，可在程序中 `await tools.shell({commands: ["cat report.txt"]})`，并通过 `r.output[0].stdout` 使用调用结果。支持自动创建与引用已有租户容器。`shell_call` 和 `shell_call_output` 的 `caller.caller_id` 对应父程序的 `call_id`；从中断的子调用续跑时保留原调用 ID。Python 2.8.1、2.33.0 使用项目配套的两个 Python 读取器解码混合流。Python 3.42.1、3.55.1 及 Node 6.34.0、7.47.0 也已实测。rev766 的主服务包与独立回退包均已实测程序调用，并各自通过官方 Node SDK 按原 ID 读回响应。 [真实回包及客户端](evidence/serve-program-shell-runtime-20261212/README.md)

## 分块上传的媒体类型

`uploads.create` 的 `mime_type` 可传 `text/plain; charset=utf-8` 或 `Application/JSON; profile="Q4T;Release"`。文件用途按基础类型校验，参数值、大小写及引号保存在文件元数据中。重复参数、格式错误或用途不允许的基础类型会在创建前返回 400。已登记的 rev762 使用旧实现，在该版上传这两类项目资料时请传 `text/plain` 或 `application/json`。 [HTTP 媒体类型](https://www.rfc-editor.org/rfc/rfc9110.html#section-8.3.1) · [旧版对照](evidence/serve-upload-media-parameters-20261212/baseline.json)

Node 7.47.0 和 Python 2.33.0 已在 Thor 原生 TLS 上交叉创建 Upload、追加分块和完成上传。以关闭后的存储副本启动另一个原生文件进程，按相同分块及 MD5 再次完成会返回原文件 ID。通过 Files 下载的发行记录，字节数和 SHA-256 均与原件相同，跨租户访问返回 404。 [实机请求与文件摘要](evidence/serve-upload-media-parameters-20261212/thor.json)

## Chat 助手历史中的正文与拒答

读取已存历史时，一页可能在工具调用之后结束，下一页才有结果。按升序收齐相关消息后再做跨消息检查。单条助手消息仍须满足批内 ID 和新旧工具格式的约束。[已存消息声明与分页对照](evidence/serve-stored-chat-association-20261216/README.md)

Node 6.34.0 和 7.47.0 的请求类型允许在 `assistant.content` 中交错传入 `text` 和 `refusal`。源码版按输入顺序渲染，保留标注偏移。历史音频的转录与现有整段话、正文或拒答相同时只送入模型一次。已登记的 rev762 仍只接受单独的拒答片段，使用交错历史需要包含此修复的服务。 [构建与官方类型身份](evidence/serve-chat-mixed-history-20261212/build.json) · [原生对照](evidence/serve-chat-mixed-history-20261212/cpu.json)

使用 `store: true` 后，`GET /v1/chat/completions/{id}/messages` 的 `content` 返回按序拼接的正文，`refusal` 返回原显式字段，未传该字段时返回按序拼接的拒答。标准 `content_parts` 提供受支持的正文片段，仅含拒答时为 `null`。需要恢复原始交错次序的客户端可读取扩展字段 `original_content_parts`。Node 7.47.0 在 Thor 原生 TLS 上验证了工具回填、JSON、SSE 和两页历史。 [原始 HTTP 回包](evidence/serve-chat-mixed-history-20261212/http.json.gz) · [逐字段校验](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-chat-mixed-history-20261212/verify.py)

## 其他近期 SDK 验证

**Responses 本地命令与 MCP 失败。** 两版 Node 均能读取原始工具事件。用 6.34.0 编写 TypeScript 应用时，可从源码客户端导入 `ResponseStreamEventWithShellCommands` 取得命令字段及索引。7.47.0 可直接使用官方类型。两版编译后的消费者都通过了相同 HTTP 回包的验证。 [调用示例和原始证据](SDK_STREAM_COMPATIBILITY.md#工具事件与跨版本历史回放)

**Node Chat 原始回包与取消。** 7.47.0 和 6.34.0 均已用真实工具 JSON 和 SSE 做 HTTP 回放。选择保存回包时，应用可持有自己的字节副本。写入等待、取消、迟到的响应和超限在源码客户端中已有定向合同。该读取器随 rev764 交付，rev766 的两包也各自签封了客户端清单。 [使用方法及证据](AGENT_TOOL_CLIENT_2026-11-02.md#node-客户端保存-chat-原始响应)

**Responses 视频输入。** Python 2.8.1、2.33.0、3.42.1、3.55.1 均可用命名接口上传 HEVC 文件、按文件 ID 预计输入 token、创建 JSON 响应，并流式消费内联 AV1 的结果。四版从 36 份 Thor 回包读出的输入计数均为 975，截断文件均得到 `BadRequestError`、`invalid_file_video` 和参数位置 `/content/0`。两版 Node SDK 的原生实机调用覆盖主程序、回退程序及两份受管服务。 [客户端用法与复核命令](evidence/serve-video-software-codecs-20261211/README.md) · [Python 回放结果](evidence/serve-video-software-codecs-20261211/python-sdk.json)

Thor 的 rev754 主包和独立回退包均已登记。两个受管服务各通过真实工具回填从项目录音答出“交易”，第二个客户端均答出 710003。六条 Chat 覆盖 JSON 与 SSE，两种随包读取器均保留了转写计数和思考预算。登记时服务意图为停止，复核了 13 份受保护状态。[登记与回退](evidence/serve-chat-usage-contract-20261211/issued.json) · [双包业务回执](evidence/serve-chat-usage-contract-20261211/managed.json) · [六版 SDK 回放](evidence/serve-chat-usage-contract-20261211/official-usage.json)

rev752 的两份程序都在 MCP 子进程失效时返回 503，主程序也验明远端目录故障 502 和工具不存在 400。两版 Node SDK 在受管服务完成项目录音工具闭环。四版 Python 与两版 Node SDK 均读到原生 SSE 的真实终态。Python 的 Responses 请求用 `extra_body={"seed": 7}` 发送 q4t 种子，Chat 的 `chat_template_kwargs` 也经 `extra_body` 传入。[登记与操作入口](evidence/serve-mcp-audio-results-20261211/issued.json) · [受管业务回包](evidence/serve-mcp-audio-results-20261211/managed.json) · [工具故障回包](evidence/serve-mcp-audio-results-20261211/catalog-worker.json) · [六版 SDK 音频流及失败终态](evidence/serve-mcp-audio-results-20261211/streaming.json) · [逐事件兼容矩阵](evidence/serve-mcp-audio-results-20261211/stream-events.csv)

rev750 的主包和回退包都经过原生 TLS 配额短验。六版 SDK 读取 200、429 响应中的身份隔离余量，托管入口复核了真实流式用量结算。 [发行与操作入口](evidence/serve-client-rate-headers-20261211/issued.json) [实际工具回包](evidence/serve-client-rate-headers-20261211/managed.json)

rev748 主包和回退包已实测 ChatKit 浏览器大页和 Node 6.34、7.47 管理读取。浏览器以原始游标续页。管理接口接收的页长上限为 100。 [发行与操作入口](evidence/serve-chatkit-history-pages-20261211/issued.json) [实际工具回包](evidence/serve-chatkit-history-pages-20261211/managed.json)

启用 RPM 或 TPM 后，候选程序在 HTTP 响应头给出相应的 `x-ratelimit-limit-*`、`x-ratelimit-remaining-*` 和以毫秒表示的 `x-ratelimit-reset-*`。维度为 `requests` 或 `tokens`。token 余量已扣除在途预留。这时恢复完整容量的时刻取决于请求何时结算，因此省略 token reset。Python 可从 `with_raw_response`、Node 可从 `asResponse()` 读头，429 可从 SDK 异常读头。原生网关独立产生的入口限流使用自己的重试提示。 [原生 TLS 的两个客户](evidence/serve-client-rate-headers-20261211/native-tls.json) · [六版 SDK 的 CPU 回包](evidence/serve-client-rate-headers-20261211/sdk-http.json) · [官方字段说明](https://developers.openai.com/api/docs/guides/rate-limits#rate-limits-in-headers)

双包的 ChatKit 真实历史短验已通过。主程序和独立回退程序各通过原生 TLS 建立一个线程，从项目发行记录返回 746，再通过浏览器 101 条大页、最大安全整数页长和管理 SDK 读回原来的消息 ID。两次模型启动共 24 个业务请求、2 次能力查询；76 次 NVML 查询覆盖整个租约。结束时两个测试进程退出，GPU 空闲。 [设备回包](evidence/serve-chatkit-history-pages-20261211/device.json)

Thor 已登记 rev742 的 ChatKit 中断修复及其独立回退程序。两个受管服务各调用一次 read_release，在只规定整数字段的 Agent JSON Schema 下，均答出工具读取的设备发行号 738。四组默认容量的自由文本仅一组符合单整数要求，受管回退程序原自由文本检查也失败，原始结果已保留。两个程序各自通过运行中超时、主动停止与跨客户隔离实测。设备登记期间模型启动数为零。 [设备发行回执](evidence/serve-chatkit-browser-deadline-20261209/issued.json) · [真实请求](evidence/serve-chatkit-browser-deadline-20261209/managed.json)

Thor 已登记 rev740。主程序的两个容量档和独立回退程序的主容量档均通过真实 ChatKit 工具回填。主包和回退包也各从随包服务入口执行一次 read_release，五次回答均为查询时的设备登记号 736。两个随包服务均隔离了其他客户的历史，并在同一代模型内完成回填。登记时设备保持停止意图。 [设备发行回执](evidence/serve-chatkit-content-terminal-20261209/issued.json) · [真实请求](evidence/serve-chatkit-content-terminal-20261209/managed.json)

Thor 已登记 rev738，主包和独立回退包均支持按请求读取网页检索图片。四次实际检索读出的发行号均为当时的 732。随包网关对可选网页来源缺失返回 503，随后两份程序都在同一模型进程回答 42。设备保留停止意图。 [设备发行回执](evidence/serve-web-search-image-results-20261209/issued.json) · [真实请求](evidence/serve-web-search-image-results-20261209/managed.json)

通过实际服务网关，Node 6.34.0 和 7.47.0 分别把真实网页图片搜索项写入会话，随后按 ID 取回图片。默认列表隐藏结果，另一客户凭自己的 Key 读取返回 404。两份客户端记录都保留原始响应。 [默认入口与服务回包](evidence/serve-web-search-image-results-20261209/managed.json) · [两份封包的来源与校验](evidence/serve-web-search-image-results-20261209/packages.json)

四版 Python 和两版 Node SDK 已回放两份原生程序实际返回的图片检索流。24 次本机 HTTP 回放共 384 帧，逐字段比对了包含图片和默认隐藏两种结果。直接业务还覆盖两版 Node SDK 对 Responses 和 Conversations 的读取。 [原始 HTTPS 回包与六版 SDK](evidence/serve-web-search-image-results-20261209/business.json) · [两档容量记录](evidence/serve-web-search-image-results-20261209/additional-capacities.json)

Responses 网页图片检索使用 `include=["web_search_call.results"]`。显式读取可取得 `image_result` 的图片 URL、来源页和已有说明。默认读取隐藏图片，`web_search_call.action.sources` 单独控制源页列表。四版 Python 和两版 Node SDK 均保留了服务发送的字段，原始 JSON 和 SSE 可按 SHA-256 复核。 [旧版复现、原始回包与 SDK 实测](evidence/serve-web-search-image-results-20261209/source.json) · [OpenAI 网页检索说明](https://developers.openai.com/api/docs/guides/tools-web-search?api-mode=responses)

官方浏览器序列化器逐字段核对了两档容量的 220 个对象和托管入口的 110 个对象。六版管理 SDK 分别复读 96 和 48 次。 [容量业务](evidence/serve-chatkit-workflow-browser-20261208/forms-native.json) · [默认服务](evidence/serve-chatkit-workflow-browser-20261208/forms-managed.json) · [主包和回退包](evidence/serve-chatkit-workflow-browser-20261208/forms-packages.json)

ChatKit 的浏览器工作流在两档容量各收到三次实时任务更新，已用固定版官方序列化器逐字段核对。管理 API 的可空标题在四版严格 Python SDK 和两版 Node SDK 读回一致，共 24 次。 [已捕获的响应与 SDK 版本](evidence/serve-chatkit-workflow-browser-20261208/business.json)

ChatKit 的原生 TLS 实测使用 Node 7.47.0 的管理方法和浏览器协议。主、回退程序各用四版 Python SDK 的严格校验及两版 Node SDK读回四份实测管理页面，共 48 次回放。官方 ChatKit 序列化器还对两种程序两档容量的 222 个实际浏览器对象逐字段复核。 [主程序](evidence/serve-chatkit-tool-output-20261208/compatibility.json) · [回退程序](evidence/serve-chatkit-tool-output-20261208/fallback.json) · [附加历史回放与反例](evidence/serve-chatkit-tool-output-20261208/browser-serialization.json)

rev716 的 `POST /v1/realtime/sessions` 可直接使用官方 SDK 的具名方法。两份受管服务的文本会话都返回了旧版与新版的模态和输出预算字段。Python 2.8.1、2.33.0、3.42.1、3.55.1 在默认与严格模式下均能读回原有字段，包括值为空的转写配置。用两份脱敏实机响应做 CPU 回放时，严格模式还拒绝了全部 8 份字段类型损坏的票据。Node 6.34.0 和 7.47.0 已在原生 TLS 入口实测签发。用凭据更新 WebSocket 预算的实测客户端为 Node 7.47.0。[四版 Python 的回放结果](evidence/serve-realtime-credential-response-20261208/strict-sdk-replay.json) · [实机签发](evidence/serve-realtime-credential-response-20261208/candidate.json) · [回放脚本](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-realtime-credential-response-20261208/replay_sdk.py)

六版官方 SDK 从 Thor 按同一 Responses ID 分别读回了 37 个事件、原页引用及相同终态。Python 2.8.1 与 Node 6.34.0 收到 `in-memory`，其他四版收到 `in_memory`。老版 Node 同时收到终态的 `output_text`。四版 Python 均使用严格校验。将新版 Node 的原始回包直接交给旧版 Python 时，旧版拒绝了缓存期限拼写。30 条本地回放复用了各版实际协商的流和原始 Chat、503、404 回包。 [逐客户端记录](evidence/serve-mediawiki-fulltext-20261205/sdk-citations.json) 总表保留 1,386 个方法与版本组合，用 cited_response_stream_read 标明这六次实机读取。 [兼容矩阵](evidence/serve-mediawiki-fulltext-20261205/matrix.csv)

231 个方法与六版 SDK 的总表保留了全部 1,386 行。原历史状态列已有 453 行包含 4xx，包括 ChatKit 线程以往的 404。新增的两列标明观测来源。设备上 Python 2.8.1 遇到六次语音资源 503，Node 7.47.0 在附件回退后遇到一次跨客户 404。另有 18 条六版 SDK 对这些错误回包的本地回放。 `device_error_context` 和 `replayed_sdk_error` 可分别筛选。 [完整矩阵](evidence/serve-sdk-client-errors-20261205/matrix.csv)

ChatKit 管理接口的附件也经六版 SDK 回放验证。主、轻档的原始页面各含已删除文件的元数据及图片预览，监护回退后的页面含同一登记文件。Python 2.8.1、2.33.0、3.42.1、3.55.1 以严格响应校验读取，Node 6.34.0、7.47.0 使用具名方法读取。每版均保留五个附件出现位置，读到相同消息，并从原始跨客户回包得到 404。24 条本机回环请求复用了设备上的响应。 [SDK 与设备发行回执](evidence/serve-chatkit-attachment-projection-20261205/issued.json)

固定版本的官方 OpenAPI 有 15 个提供 SSE 的推理与应用服务方法。六版 SDK 已验证其中 13 个方法的全部 78 个组合，包括 60 个具名事件接口、12 个通用事件流和 6 个具名 Speech 字节流。图像生成与编辑的 12 个流式组合等待真实后端。发行包将两条 Responses Beta 流表示为标准路径上的 beta 查询参数。浏览器 ChatKit 的验收独立记录。另核对 rev594 的 5 条 Responses Beta 完整流，在 rev694 补验 4 次创建与 3 次原 ID 回读，共 77 个事件，另一个客户的 3 次回读均为 404。按行查看 `typed_device_stream`、`generic_device_stream` 或 `device_byte_stream`。`official_sse_status` 标记完整流已验或等待真实后端。需要机器提取发行号时，三版自由文本未精确返回所需值的客户端通过 agent.text.format 指定 JSON Schema，实测均取得正确整数。Python 3.42.1、3.55.1 及 Node 7.47.0 的 Agents 提供具名方法，其他三版通过公开的通用流接口订阅。所有六版的 Speech 具名方法都返回字节，应用须依次读取 `speech.audio.delta` 并处理 `speech.audio.done`。本次重组的 WAV 通过了原始上传字节与实际 ASR 双重核对。 [实机回执](evidence/serve-session-speech-streams-20261205/session-speech.json) · [完整矩阵](evidence/serve-session-speech-streams-20261205/matrix.csv) · [官方 OpenAPI 固定快照](https://github.com/openai/openai-openapi/blob/926a7b8133226630bac025350e84b0ca5c31d45a/openapi.json)

Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 都通过了 Assistants 的三个具名流式入口。创建与回填时可读到相同的工具调用 ID，回填后读到真实发行号 692。六版均收到旧工具步骤的完成事件。若通过最终步骤快照读取，Node 会包含这一步，Python 只含本次订阅中新建的步骤。每条流均核对了 SDK 事件、原始 SSE 和末尾的 `[DONE]`。 [当时的矩阵](evidence/serve-assistant-streams-20261205/matrix.csv) · [六版 SDK 与原始回包](evidence/serve-assistant-streams-20261205/assistant-streams.json)

上一版矩阵收录了六版 SDK 在 rev602 的语音转写流和 rev604 的标准 Responses 代码解释器流。12 个请求都能关联到原发行记录，有 11 个方法与版本组合此前在流式列为空。 [当时的矩阵](evidence/serve-issued-stream-matrix-20261205/matrix.csv) · [来源、版本与请求 ID](evidence/serve-issued-stream-matrix-20261205/issued-streams.json)

2026-12-05 实测 Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 的 `chat.completions.retrieve`。服务切换到已登记的旧版本 rev690 后，六个客户端均能用原 Chat ID 取回 180,524 字节的相同录音，换用另一客户密钥查询同一 ID 均收到 `NotFoundError`（HTTP 404，`object_not_found`）。本次用原生网关的隔离回环入口，四版 Python 均启用了严格响应校验。当前完整矩阵含 231 个方法 × 6 个版本。 [逐请求回执](evidence/serve-stored-audio-sdk-20261205/observations.json) · [兼容矩阵](evidence/serve-stored-audio-sdk-20261205/matrix.csv)

显式配置的上游不可用时，新在线查询返回 web_search_provider_unavailable。已有来源仍在保留期内时，external_web_access=false 的请求可使用它；故障后的 Responses SSE 终态含原页面引用。 [实机记录](evidence/serve-mediawiki-search-20261202/configured-outage.json)

托管故障后可按原 ID 读取带引用的 Responses，并按 sequence_number 续流。Python 2.8.1 与 Node 6.34.0 收到 in-memory，其他四版收到 in_memory。离线把新版原始响应直接交给 Python 2.8.1 严格解析时保留了两条失败记录。 [实机记录](evidence/serve-mediawiki-search-20261202/managed.json)

截至 2026-12-01，231 个范围内方法中有 219 个在六版官方 SDK 上均有已收录的成功回包，共 1,314 个方法与版本组合。逐格复核了 116 组记录的 3,256 次已归属请求，另有 1 次请求因缺少查询参数记录保留为未归属。剩余 12 个方法对应媒体生成或内容来源检测，待真实后端资源。 [逐方法与版本矩阵](evidence/serve-sdk-business-index-20261128/business.csv) · [来源与未归属记录](evidence/serve-sdk-business-index-20261128/sources.json)

提示词音色在六版 SDK 上均完成签发和撤销。三版提供具名 Live 的客户端还返回了完整音频，独立转写与输入一致。流式协议、可选参数和故障后的资源归属分别按对应业务记录验收。 [音色与故障回执](evidence/serve-prompt-voice-20261201/sdk-coverage.json)

六版官方 SDK 分别创建、读取、列出和取消 Batch。两个客户用真实发行资料各跑完一项任务，两个答案均为 642。另四项任务成功取消，六次跨客户读取均返回 404。实测 40 次 SDK 请求、16 次文件操作，独立 Chat 答 42。新增 18 个对应版本组合，当前 219/231 个方法有成功响应，其中 211 个已覆盖全部六版，累计 1280 个成功组合。 [设备回执](evidence/serve-issued-batch-sdks-20261201/issued.json)

六版官方 SDK 交叉写入和读取了六份 rev642 发行记录查询。六次模型回答均为 642，标准与 Beta 入口给出相同的输入 token 数，两条原始消息按提交顺序读回。跨客户删除和删除后读取分别 6 次返回 404，独立 Chat 回答 42。这 42 次原生 HTTPS 请求新增 20 个成功组合。219/231 个方法已有成功响应，其中 207 个覆盖全部六版 SDK，累计成功组合 1262 个。 [原始回执](evidence/serve-issued-response-records-20261201/issued.json)

六版官方 SDK 已补齐分片上传、取消、文件列表和元数据读取的 22 个版本组合。40 次原生 HTTPS 请求传递真实发行记录。3 个两段上传均按指定顺序还原 11758 字节并通过摘要校验，5 个待处理上传成功取消，跨客户访问 4 次均返回 404。独立 Chat 答 42。现在有 219/231 个方法取得真实成功响应，1242 个成功组合，其中 200 个方法覆盖全部六版。 [上传与文件回执](evidence/serve-issued-upload-sdks-20261201/issued.json)

rev640 上，六版 SDK 均从真实录音恢复出独立的加密会话，并完成 Live 和 Realtime 接听及 Realtime 转接。12 通入呼收到 24 份签名通知，六次转接均由对端确认，两个独立 Chat 均答 42。公开矩阵已核对 219/231 个方法、1220 个方法与 SDK 版本组合。余下 12 个方法等待图像、视频生成或内容来源检测资源。 [设备与 SDK 回执](evidence/serve-live-incoming-fork-sdk-20261201/issued.json)

rev640 的六版 SDK 通过原生 HTTPS 各建了一通 WebRTC 并由原客户挂断。三份裸 SDP 和三份 multipart 请求均得到 201，六次跨客户和六次释放后挂断均得到 404。六条加密数据通道都完成会话更新。通话内的模型和另一客户的独立 Chat 均回答 42。累计 215/231 个方法、1196 个方法与 SDK 版本组合有成功响应。 [SDK 请求与释放回执](evidence/serve-realtime-call-controls-sdk-20261201/issued.json)

rev640 的六版官方 SDK 各完成一次本地 TLS 中继外呼、转接和挂断。6 次创建返回 201，所属客户的 12 次控制返回 200，另外 6 次跨客户转接均返回 404。真实中继回送转接通知和挂断应答，独立 Chat 返回 42。累计 213/231 个方法、1184 个方法与 SDK 版本组合取得真实成功响应。 [SDK 请求与中继回执](evidence/serve-live-outbound-sip-20261201/issued-dial-sdk.json)

rev638 上六版 SDK 用 12 通独立 TLS 入呼验证了 Live 与 Realtime 拒接。运营商确认收到 486 并回送 ACK 后，归属客户端成功 12 次，跨客户和释放后查询各返回 12 次 404。随后 Chat 返回 42。累计 210/231 个方法、1166 个方法与 SDK 版本组合有真实成功响应。 [入呼、SDK 与清理回执](evidence/serve-sip-disposition-sdk-20261201/issued.json)

主线合入录音和视频 SDK 证据后，与 rev638 的四项实时凭据记录逐项去重。合计 208/231 个方法、1154 个方法与 SDK 版本组合有真实成功响应。

rev638 的四项实时凭据签发方法均已通过六版 SDK 的真实业务核对。24 份凭据各自兑换了不同的 WebSocket 会话。21 次签发使用 SDK 命名资源方法，3 次翻译凭据签发使用旧版 SDK 的通用请求方法。四条辅助 HTTP 请求单列。累计 205/231 个方法、1136 个方法与版本组合有真实成功记录。 [业务签发与兑换](evidence/serve-realtime-credential-contract-20261130/candidate-wire.json) · [发行](evidence/serve-realtime-credential-contract-20261130/delivery.json)

已核对 rev574 在主、轻两套容量下的 12 次 Live 通话录音下载。六版 SDK 各有两份独立响应，请求 ID、录音 ID 和 2,620,472 字节 WAV 的摘要均可复核。HTTP 方法与路径按原始会话及实际 SDK 调用还原。业务成功矩阵现覆盖 204/231 个方法、1130 个方法与版本组合。 [来源与请求身份](evidence/serve-sdk-method-matrix-20261127/recording-sdk-binding.json)

六版官方 SDK 在已登记的 rev636 上传并读取同一段项目原创机器人视频。六份引用各自保留原始 4468 字节，六次跨客户读取返回 404，四次同客户跨版本读取成功。模型按 ID 调用 get_video_character，工具回填后返回登记名称，另一客户的 Chat 答 42。28 条真实请求将 SDK 成功矩阵扩至 203/231 个方法、1124 个方法与版本组合。 Python 2.8.1 使用 SDK 的通用请求方法，其余五版使用命名资源方法。 [视频验收](evidence/serve-video-character-sdk-20261201/issued.json)

rev636 在向量文件批次的创建、取回和取消接口按客户端返回对象类型。普通 HTTP 返回 `vector_store.file_batch`，声明语言与版本的 Python（截至 3.55.1）和 Node（截至 7.47.0）SDK 收到 `vector_store.files_batch`。响应的 `Vary` 包含 `X-Stainless-Lang` 和 `X-Stainless-Package-Version`。可直接发起空体取消，首次回包可能仍有文件正在处理，按原 ID 取回即可观察终态和文件计数。六版 SDK 均已实测。 [发行回执](evidence/serve-vector-batch-presentation-20261130/delivery.json) · [SDK 请求](evidence/serve-vector-batch-presentation-20261130/sdk-wire.json)

rev632 的 SDK 业务矩阵新增文件挂接、按 ID 读取挂接记录及解除挂接三项。六版 SDK 的 126 条请求在候选引擎上实测，随后按发行引擎、接入程序和两份包的摘要核对归属。另一次原生能力探测单列。范围内 231 个方法已有 162 个观察到真实成功，方法与 SDK 版本组合从 849 增至 892。 [发行回执](evidence/serve-vector-file-filters-20261130/delivery.json)

## 嵌入结果与编码

使用 `client.embeddings.create(...)` 并省略 `encoding_format`，四版 Python 和两版 Node 客户端均在线路上请求 base64，再给应用返回数值向量。需要自行解码时可显式传入 `encoding_format="base64"`，按小端 FP32 读取每行的 `embedding`；直接读取 JSON 数组可显式传入 `"float"`。本次默认模式复核使用已验的原生模型 `qwen3-embedding-0.6b` 实际响应，11 行各 1024 维，六版解码结果逐字节一致。 [默认编码复核](evidence/serve-model-inference-sdk-20261128/embedding-defaults.json) [显式编码用例](evidence/serve-model-inference-sdk-20261128/cpu.json)

[批量结果助手](SERVE_ACCESS.md#批量向量和审核结果)在上述编码处理之前核对完整 HTTP 响应。
[六版 SDK 的 12 个组合](evidence/serve-batch-results-wire-20261221/README.md)另核对向量索引和审核结果项数。
保留原有资源方法和单次发送分类。助手只随源码交付。

直接合成、转录、翻译的[源码助手](SERVE_ACCESS.md#核对合成音频与转录结果)通过官方资源入口发送一次。
[六版 SDK 的 18 个组合](evidence/serve-audio-results-20261221/README.md)核对原始响应与接续条件。
普通转录核对分段正文、字幕时间与概率字节，双人转录保留重叠语音。
这三种操作没有原结果回执。语音助手与独立 Chat 和 Responses 包分开交付。

独立 Completions 通过 `create_completion`、`create_completion_async` 或 `createCompletion`
一次提交多条提示，按原始回包核对 JSON 或合并整段 SSE。原有 SDK 资源方法保留。
[多提示示例](SERVE_ACCESS.md#核对多条提示的补全结果)和[六版记录](evidence/serve-completions-result-20261221/README.md)
说明选择编号、用量与结束条件。合并结果没有断点续读能力。

独立 Decisions 可用 `create_decision`、`create_decision_async` 或 `createDecision` 通过通用 POST
核对每题的结果与用量。原资源方法按 SDK 版本保留。见[项目登记示例](SERVE_ACCESS.md#用-decisions-复核项目登记记录)
和[六版记录](evidence/serve-decision-results-20261221/README.md)。无原结果查回，原矩阵的单次发送分类保持不变。

选择 SDK 版本时，可在[逐方法 CSV](evidence/serve-sdk-method-matrix-20261127/methods.csv)中按 HTTP 方法和路径查找。每行给出两个官方客户端的资源方法名和六个版本各自的调用方式。路径保留 `?beta=true` 等选择器，使用时在服务的 `/v1` 基地址下展开。

| SDK | 使用当前路径的资源方法 | 使用旧取消路径的资源方法 | 通过通用 HTTP 方法调用 |
|---|---:|---:|---:|
| Python 2.8.1 | 123 | 1 | 107 |
| Python 2.33.0 | 139 | 1 | 91 |
| Python 3.42.1 | 231 | 0 | 0 |
| Python 3.55.1 | 231 | 0 | 0 |
| Node 6.34.0 | 138 | 1 | 92 |
| Node 7.47.0 | 231 | 0 | 0 |

CSV 中的 `resource` 可以直接使用对应的资源方法。`generic` 表示该版本没有表中列出的资源方法，可以改用客户端公开的 HTTP 方法。例如查询 Webhook 事件类型时，Python 可先 `from typing import Any`，再调用 `client.get("/webhook_event_types", cast_to=dict[str, Any])`，Node 可调用 `await client.get("/webhook_event_types")`。具体请求体和成功响应见随包 OpenAPI；通用方法的调用方负责按合同读取结果。

`legacy_cancel` 仅涉及 `evals.runs.cancel`。旧客户端将 POST 发往 `/evals/{eval_id}/runs/{run_id}`，新客户端在路径末尾加上 `/cancel`。q4t 已在真实 Eval Run 上验证旧路径、当前路径及另一客户的 404。 [取消业务回执](evidence/serve-sdk-routes-20261126/business.json)

## 按 Responses 事件查客户端行为

逐事件表列出 59 个标准标签在六版 SDK 中的 354 个组合。55 个标签已有 Thor 原始 SSE 回包，4 个图像生成标签留待真实后端。最近补入音频与转录 4 种、托管 shell 输出 2 种。六版客户端都保留了线上字段。Python 2.8.1、2.33.0 的默认读取器会为两种 shell 输出返回回退类型，按类型分派可使用项目的 `CompatibleStreamEvent`。 [当前逐事件 CSV](evidence/serve-audio-shell-event-matrix-20261213/matrix.csv) · [原始流与版本差异](evidence/serve-audio-shell-event-matrix-20261213/README.md) · [工具事件读取示例](SDK_STREAM_COMPATIBILITY.md#工具事件与跨版本历史回放)

## Chat 的缺省与显式空值

[工具选择与候选数](evidence/serve-candidate-inputs-20261217/README.md)会影响错误参数的位置。Python 在 Completions 创建时要求传入 `prompt`，空文档可传 `None`。偏置键 `01` 与 `1` 指向同一词元，原生错误指向实际发送顺序中的第二个键。Node 可能先发 `1`。

[输入音频规则](evidence/serve-chat-audio-contract-20261217/README.md)按原始用户分段计数，每个请求最多 8 段，解码后的源文件合计最多 25 MiB。普通声明可以检查单条消息内的数量。跨消息合计、Base64 和 WAV、MP3 容器头需用对应版本的配套校验器或原生预检。

已存页没有文本分段时正文为 null，空文本分段对应空字符串。原始拒答分段与顶层说明可以不同。见[消息展示合同](evidence/serve-stored-projection-20261216/README.md)。

省略视频时间戳时按 24 帧每秒计时。显式数组与帧数一致，按双精度秒值严格递增。参见[视觉合同及用例](evidence/serve-chat-video-contract-20261216/README.md)。

开发时可使用[配套校验器和同版声明](evidence/serve-assistant-history-relations-20261216/README.md)检查助理历史。`reasoning` 与 `reasoning_content` 同时为字符串时必须一致。引用位置按原始分段的 Unicode 码点计算，已存消息应保留拒答分段。普通客户端只加载 JSON Schema 时仍需调用原生预检。

批内有 ID 时，函数及自定义调用都要带唯一 ID，紧随其后的结果可以乱序。缺少、重复或跨轮的结果都会失败。旧式函数结果必须同名，正文可为 null，不能省略。普通工具结果要求正文为字符串或内容数组。原生无 ID 历史允许多条无 ID 结果，参数文本必须能解析为对象。需要核对跨消息关系时使用配套校验或原生预检。[六版 SDK 与原生对照](evidence/serve-chat-history-presence-20261216/README.md)

新版工具字段表覆盖四种上下文和 26 个顶层可空字段，104 个原生对照均与省略时一致。保留旧函数历史可用现代工具声明发起下一轮。修复前的两项差异和嵌套 strict 字段对模板的影响见[工具字段与迁移矩阵](evidence/serve-chat-tool-presence-20261214/README.md)。

对只有普通用户消息的请求，两份发行声明和原生规划器均接受官方合同允许为空的全部 26 个顶层字段。q4t 另接受 `function_call`、`functions`、`response_format`、`tools`、`top_logprobs`、`web_search_options` 取空值，也能在省略模型名时使用所服务的模型。此输入形状中的 `tool_choice: null` 以及两个嵌套流选项取空值会得到字段错误。应用可查每个字段的省略、空值、错误路径及生效对照。 [37 个字段](evidence/serve-chat-null-contract-20261213/matrix.csv) · [请求与适用条件](evidence/serve-chat-null-contract-20261213/README.md)

## 旧式 MOV 的错误与持久读回

在 rev780 主包和回退包上，截断的旧式 MOV 得到 HTTP 400，字段路径为 `/content/0`，代码为 `invalid_file_video`。另一租户读取已存响应得到 HTTP 404 和 `object_not_found`。所有者读到实际红转蓝的识别结果及 992 个输入 token。四版 Python 同步和异步、两版 Node 用签封设备的原始报文完成 60 次本机 HTTP 读取，默认重试未增加请求。 [逐版错误、字段与读回](evidence/serve-observer-mov-release-20261213/registration/mov-error-sdks.json) · [实机原始 HTTP](evidence/serve-observer-mov-release-20261213/registration/managed.http.tar.gz)

## 按 Responses 操作查 SDK 错误

在[错误索引](evidence/serve-loss-read-index-20261222/errors.csv)按 HTTP 方法、完整目标和 SDK 版本查找。普通和 `?beta=true` 各有 42 行。
直接调用 SDK 时，原生输入校验错误会映射为 `BadRequestError`。使用本项目单次写入助手时，无效的取消或删除 ID 在本地触发 Python `ValueError` 或 Node `TypeError`。
容量不足的 `503` 为模拟对照。普通 GET 的 `recorded_body_404` 保留异租户 `404` 原文。beta GET 使用已解析的异租户 JSON 重建，见 `recovery_errors` 中的 `recorded_thor_json`。拒绝访问时不要根据该结果判断其他租户的对象是否存在。
对已发出但未收到确认的操作，保留原键与 ID，另查恢复明细。离线核对可执行 `python3 -IB tools/serve_audit/response_error_index.py`。见[来源与计数](evidence/serve-response-sdk-error-index-20261221/README.md)。

[留存终态](evidence/serve-beta-recorded-terminals-20261222/README.md)在 `recorded_terminal_reads` 分列 JSON 查询、从尾部续流和完整重放。
beta 删除后的 GET 若收到 `offline_variant/404/unknown`，只能确认本次未读到资源。
在普通和 beta 入口，`200/failed` 仍表示失败，`200/incomplete` 仍须检查截断原因。
`recorded_thor_memory` 仅记录客户端读取历史事件的结果。beta 删除收到 409 时，按[原选择器核对可见性](#单次发送后如何核实结果)。

**查询 HTTP 200 之后的结果**　读取 `stream_results` 时分别核对服务错误 `stream_error`、协议拒绝 `stream_protocol`、断线 `disconnected` 和三种终态。
`verified_reopen_after` 按项目查询首次失败的原因统计已核验的重开。看到 `verified` 不能推断首次请求正常结束。
同一行的 `recovery_errors` 仅统计恢复请求的 HTTP 4xx 和 5xx。详见[计数与原始来源](evidence/serve-response-recovery-join-20261221/README.md)。

```sh
python3 -IB tools/serve_audit/response_error_index.py --method GET --path '/responses/{response_id}?beta=true' --sdk node-7.47.0
python3 -IB tools/serve_audit/stored_write_matrix.py --method POST --path '/v1/responses?beta=true' --sdk python-2.8.1 --operation project_lookup_async
```

第一条返回对应版本的一行。第二条列出九次已核验的原键只查，每次只有一次 POST。旧 SDK 的 `resource_query` 表示用普通资源方法显式传入 beta 选择器。
命令行默认查当前索引。Python 直接调用 `sdk_recovery_matrix.build` 时传入
`table=stored_write_matrix.CURRENT_TABLE` 获取当前表。获取当前错误表用 `response_error_index.current(table=stored_write_matrix.CURRENT_TABLE)`。
无参数调用 `current()` 保留[原错误索引](evidence/serve-response-recovery-join-20261221/errors.csv)，
`sdk_recovery_matrix.build()` 无参数调用保留[前一版复核](evidence/serve-response-recovery-join-20261221/README.md#复核两版索引)的 4,884 条记录。

## 按方法查真实业务回包

新版[创建恢复矩阵](evidence/serve-file-recovery-matrix-20261217/README.md)保留 258 行 Chat 和 Responses 记录，增加 100 行文件、上传会话和分片组合。复用同步 Python 和 Node 的 78 次请求，新验四版异步 Python 的 52 次请求。30 组自动重试、30 组只查均保留原 ID，40 次拒绝均未触发额外重试。L1 无模型 TLS 合同通过。文件写入回执仍需升级入口与引擎，rev794 主备包保持原样。

新版[创建恢复矩阵](evidence/serve-chat-recovery-matrix-20261217/README.md)保留原 176 行，复用 12 组 Chat 带键重试，新增 70 次官方 SDK 显式查询回放。四版 Python 同步、异步和两版 Node 均只发一次请求。30 次正常完成、10 次返回工具、30 次按预期返回 409。Chat 的 SSE 恢复按工具、文本和用量核对，分片可以改变。

构造 Chat 历史时，先区分[省略字段、null 和空字符串](evidence/serve-nested-presence-review-20261217/README.md#客户端需要区分的输入)。工具返回时使用对应调用 ID。旧工具调用中的错误参数可以作为历史保留，请勿把它作为下一次派发的参数。

断线后先查[SDK 与恢复组合](evidence/serve-loss-read-index-20261222/sdk.csv)，按[SDK、接口和恢复操作](evidence/serve-loss-read-index-20261222/matrix.csv)筛选明细。`single_attempt_only=yes` 表示只有单次发送检查，空白也不能推断允许重发。`thor_tls` 标记实机 TLS 记录。beta 删除的 `lost_request` 与 `lost_reply` 均有两次 SDK 尝试，实际送达分别为一次和两次。`native_tls_fixture` 标记原生 TLS 无模型夹具，`offline_sdk` 标记离线回放，`offline_variant` 单列变体和反例。rev794 已有 Chat 和 Responses 创建保护，未含这项删除保护。文件写入请按[启用条件](SERVE_ACCESS.md#文件和分片丢失响应后的查回)选择引擎和入口。

逐方法表包含 231 个方法和 6 个官方 SDK 版本。按 `method`、`path` 和 `sdk` 选行，可看到实机 HTTP 状态、官方异常中的错误字段、流式结果，以及接管后实际读取的对象和消费的流。例如 Chat 的温度错误为 400，参数为 `temperature`。Responses 的未知模型为 404，参数为 `model`。`historical_http_status_counts` 保留此前 116 组业务的状态频次。`post_recovery_http` 和 `post_recovery_stream` 分别记录故障后的请求与流式证据。空白表示尚无该组合的回执。 [下载当前 CSV](evidence/serve-eval-client-contract-20261207/matrix.csv) · [原矩阵与历史计数](evidence/serve-inference-sdk-matrix-20261204/matrix.json)

在仓库根目录运行以下命令可从原始回执重建当前 CSV 和统计，也可指定历史目录，重建对应日期的矩阵与统计。

```bash
python3 -m tools.serve_audit.sdk_business_matrix
python3 -m tools.serve_audit.sdk_business_matrix --summary
python3 -m tools.serve_audit.sdk_business_matrix docs/evidence/serve-assistant-streams-20261205 --summary
python3 -m tools.serve_audit.sdk_business_matrix docs/evidence/serve-issued-stream-matrix-20261205 --summary
python3 -m tools.serve_audit.sdk_business_matrix docs/evidence/serve-stored-audio-sdk-20261205 --summary
python3 -m tools.serve_audit.sdk_business_matrix docs/evidence/serve-inference-sdk-matrix-20261204 --summary
```

六版客户端均已验证 Assistants 工具调用、结果回填、步骤与消息关联及取消。 [实机回执](evidence/serve-assistant-tool-sdk-20261130/issued-six-sdk.json)

六版客户端已通过手动触发、一次性定时和跨回合结果读回的原生 TLS 验证。 [实机回执](evidence/serve-agent-automation-sdk-20261130/issued-six-sdk.json)

保险库、写入式凭据轮换和绑定会话的 15 个方法均已通过表内六版 SDK 的原生 TLS 验证。 [实机回执](evidence/serve-agent-resources-sdk-20261130/issued-six-sdk.json)

Agent 注册五个方法已通过六版 SDK 的真实业务验证。Python 3.42.1、3.55.1 和 Node 7.47.0 调用命名资源，Python 2.8.1、2.33.0 和 Node 6.34.0 用公开通用 HTTP 方法发送 Agents Beta 选择头。 [实机回执](evidence/serve-agents-sdk-20261130/issued-six-sdk.json)

在 q4t 的工作流部署文件中，`allowed_image_domains` 接受字符串数组。部署文件的 ID 填在 Agent 的 `metadata.q4t_chatkit_actions_file`。新线程继承该数组，已注册的动作可通过返回同名字段更新当前线程。空数组会回传为 `[]`，返回 `null` 会清除配置。浏览器可在 `thread.created`、`thread.updated`、线程详情和列表读取配置。项目管理端的线程保持其公开响应格式。Node 7.47.0 配合真实浏览器协议请求已在主程序和独立回退程序的两档容量验证，两份受管包的默认入口也完成了工作流调用。 [浏览器 JSON、SSE 与上游类型复核](evidence/serve-chatkit-image-domains-20261208/compatibility.json)

ChatKit 的六个方法通过六版 SDK 的会话签发、真实浏览器工具回填、项目端翻页、撤销和删除验证。一次性凭据在响应 schema 验证后仅保存摘要。 [实机回执](evidence/serve-chatkit-sdk-20261129/issued-six-sdk.json)

已登记 rev620 的六版 SDK 均通过端点、目录、翻页、轮换和签名回调。在签名测试回包中可读取订阅端的实际 HTTP 状态；创建与轮换返回的一次性密钥仅以摘要进入便携回执。 [实机回执](evidence/serve-webhooks-20261124/issued-six-sdk.json)

Webhook 的八项方法已通过六版 SDK 的原生 TLS 主机测试。使用 Python 通用方法翻页时，传 `options={"params": {"limit": 1, "after": cursor}}`。Python 2.8.1 用裸 `dict` 解析事件目录会在收到 HTTP 200 后抛出 `ValueError`。订阅端返回 429 时，测试响应中的 `success` 仍为真，调用方可从 `status_code` 读回 429。 [主机回执](evidence/serve-webhooks-20261124/six-sdk-cpu.json)

四版 Python 和两版 Node SDK 均在 rev618 完成 Evals 的 12 个方法。每版都通过 SDK 翻到第二条评分记录，读回 1 分和 0 分，并用另一客户验证资源隔离。Python 2.8.1、2.33.0 与 Node 6.34.0 实际 POST 到运行详情地址，业务矩阵用 `evals@legacy-path/200=1` 标记；其余三版访问带 `/cancel` 的地址。Python 的公开默认设置能解析回包，私有严格设置拒绝规范所允许的空字段。 [实机回执](evidence/serve-evals-20261125/issued-six-sdk.json) · [Python 解码复核](evidence/serve-evals-20261125/python-sdk.json)

四版 Python 和两版 Node SDK 已在 rev618 完成 Skills 的 11 项方法。上传单个 ZIP 时，Python 2.33.0 的资源方法使用 `files=[("records.zip", data, "application/zip")]`；直接传裸元组时，该客户端会发出空 JSON。Python 2.8.1 使用通用 HTTP 方法。版本列表可沿 SDK 游标翻页。包下载支持 ZIP 和 JSON 中的 Base64，切换默认版本后下载返回新包。 [六版 SDK 业务回执](evidence/serve-skills-20261124/issued-six-sdk.json)

Python 3.42.1、3.55.1 和 Node 7.47.0 均通过原生 TLS 翻到工作区的第二个文件，读取空目录，更改游标排序返回 400，跨客户读取返回 404。Python 3.55.1 还在模型重建和主网关切换后用原会话和原游标续读、删除会话。矩阵分别计入 18 次 TLS 调用和 14 次托管 SDK 调用，另外四次直接 HTTP 能力查询单独记录。32 份响应都通过冻结版 OpenAPI 对应操作的响应校验。 [合同复核](evidence/serve-environment-file-pages-20261129/sdk-response-audit.json) · [分页回包](evidence/serve-environment-file-pages-20261129/requests.json) · [恢复回包](evidence/serve-environment-file-pages-20261129/sdk-wire)

Python 3.42.1、3.55.1 和 Node 7.47.0 都读到了已有语音授权，并各自成功删除授权与声音。删除声音返回 `audio.voice.deleted`，删除授权返回 `audio.voice_consent`。Python 3.55.1 还在模型重建和主网关切到回退包后读回另一条授权，已撤销对象返回 404。矩阵收录这三版客户端的 19 次 TLS 请求，以及故障前后的 28 次 SDK 请求。四次普通 HTTP 能力查询单独计数。 [实机回包与发行记录](evidence/serve-voice-deletion-contract-20261129/delivery.json)

业务矩阵按 231 个公开方法和六版 SDK 列出实机回包。例如 `stream-gateway-restore/200=1` 表示该版本客户端在网关切换后，用原响应 ID 请求成功一次。空白表示所收录的原始记录未覆盖该组合。各组的发行身份、传输方式、故障阶段和原始凭据可从来源清单核对。[业务矩阵](evidence/serve-sdk-business-index-20261128/business.csv) · [来源清单](evidence/serve-sdk-business-index-20261128/sources.json)

Agents 工作区在三版新版 SDK 使用资源方法，另三版使用官方通用请求。事件提交成功返回空体 202；GET 事件订阅从连接建立时开始接收后续状态，消费者可按回合完成和会话空闲事件结算。六版的实机回执同时核对查询答案、SSE 帧内的事件 ID 和随后读回的会话记录。 [实机回执](evidence/serve-environment-sdk-20261130/issued-six-sdk.json)

会话追踪、父回合与六个子代理读取方法已用同一份历史模型输出逐项对照。四版 Python、两版 Node 均核对父子归属、分页、消息和跨租户拒绝。 [实机回执](evidence/serve-session-history-sdk-20261130/issued-six-sdk.json)

项目告警、复核单、决策和内容分类已取得六版 SDK 的实机回执。两版旧客户端的 Responses 缓存期限拼写按其发行声明校验，所有客户端均读回同一份历史回答。 [实机回执](evidence/serve-project-review-sdk-20261130/issued-six-sdk.json)

Python 3.55.1 在 rev326 对应的引擎和原生 TLS 入口创建、改名并列出授权，随后建声、合成和撤销授权。18 条原始 SDK 请求已核对；两段合成的实际音频经无提示词 ASR 读回，原声听感单列待验。另一次删声曾返回错误的对象类型；rev614 的修复和短验记录见上文。用 `python3 -B -m tools.serve_audit.archived_voice_evidence --openapi <固定版本的OpenAPI文件> --output build/voice-qualification.json` 可重建逐请求复核记录。 [回执](evidence/serve-archived-voice-sdk-20261130/qualification.json)

翻译的 JSON 模式从上传表单读取。对于同时满足官方两个分支的详细回复，在 `python3 -m tools.serve_audit.json_response_contract` 中使用 `--translation-form-key` 指定已采集的表单字段，详细模式会核对语言、时长和文字。 [格式复核](evidence/serve-audio-translation-20261124/response-formats-20261130.json)

rev634 的六版 SDK 已从 multipart 上传同一份中文语音。每版各有一次翻译成功与一次未知模型 404。原始回执包含表单字段、录音摘要、响应正文和服务端请求 ID。五种格式由六版分工覆盖，具体版本与格式见回执。 [实机回执](evidence/serve-audio-translation-20261124/issued-six-sdk-20261130.json)

[压缩后继续工具回合](SERVE_ACCESS.md#压缩后继续工具回合)时，Python 请从同一提交取
`compact_client.py`、`program_client.py`、`write_client.py` 和 `stream_client.py`。标准及 beta 新请求用
`compact_window` 或 `compact_window_async`。两者均在解码前检查 HTTP 状态、响应头、编码及 JSON 原文。
[新入口回放](evidence/serve-python-compact-wire-20261220/README.md)在 Python 2.8.1、2.33.0、3.42.1、3.55.1 上
核对 904 次续接、2,768 次异常停止和另 12 次工作负载身份 401。使用旧存档时仍可用
`CompactWindow.model_validate(data, strict=True)` 检查类型，须另核原文和末尾标记。
[四版同步与异步对照](evidence/serve-compact-tools-20261220/README.md)核对了 1,728 组工具历史及实际发送的续接正文，
覆盖标准和 beta 压缩、带图函数结果、自定义工具文件、程序及搜索。使用 rev794 时需要单独取源码。
自定义工具回合改取 [#976 的服务和配套 Python 模块](evidence/serve-compact-retained-20261220/README.md)。
标准和 beta 均已验证文件保留及真实续答。回填用 `to_dict()` 保留状态字段的缺省。
rev794 仍可能拒绝该历史，请沿用原上下文。
Node 6.34.0 和 7.47.0 的 `CompactedResponse.output` 不能表达保留的用户消息。用
[`readCompactWindow`](SERVE_ACCESS.md#node-读取压缩窗口)接收尚未等待的标准或 beta 请求。
用 [`2529b55afa00`](evidence/serve-node-compact-history-20261220/README.md) 读取旧式本地命令结果。仅当 `call_id` 缺省且 `id` 唯一对应未消费的命令时可续接，不能自行补写调用键。
[两版对照](evidence/serve-node-compact-tools-20261220/README.md)在内存中核对窗口和续接正文。
新示例在压缩和续答前分别使用 `singleWriteClient`，避免工作负载身份收到 401 后自动重发。
读取器没有重发权限，也不会替待定工具作执行决定。

计数和压缩可分别选择 beta 查询和多代理头。Python 使用 `beta`、`multi_agent`，Node 使用 `beta`、`multiAgent`。
两个选项默认均为假。含代理署名的历史按原设置指定，不能用请求体的 `multi_agent` 字段代替。
Node 新请求用同一提交的 `compact_client.mjs`、`write_client.mjs` 和 `stream_client.mjs` 及配套声明。
[随包清单检查](SERVE_ACCESS.md#核对随包的-responses-客户端)可识别是否带齐助手。rev794 主备包均取同版源码。
[调用方式](SERVE_ACCESS.md#按原选择器计数和压缩) · [六版 SDK 传输对照](evidence/serve-compute-selectors-20261221/README.md)

#### 代理历史压缩

[服务端修正](evidence/serve-compaction-agents-20261221/README.md)覆盖独立压缩、自动压缩和原 ID 接续。
已经摘要化的代理回合只需回填原窗口。保留调用和结果时不要给历史补概率数组，不要把结果再次执行。
若用户在调用与结果之间插话，或子代理在等待结果前回复，按原顺序交回整个窗口。
使用同提交的 [Python 和 Node 助手](SERVE_ACCESS.md#按原选择器计数和压缩)，分别传
`multi_agent=True` 或 `multiAgent:true`。只有原请求使用多代理头时才启用。单独的 beta 查询不会选择此格式。
新读取器核对调用 ID、动作和结果，拒绝缺失或重复的结果。检查失败时保留完整历史，勿补发调用。

[独立包 `4f2bba3fb4e6`](evidence/serve-compact-agent-readers-20261221/README.md) 里的 Node 读取器也能直接检查待处理请求及存档。
OpenAPI 的成功响应按 `x-q4t-selector-schemas` 区分普通和多代理。通用工具只能看到兼容两类窗口的声明，
逐项配对和请求头仍由客户端检查。rev794 及退回旧客户端时保留完整历史。

普通和 beta 的输入计数可用 `count_response_input_tokens`、`count_response_input_tokens_async`
或 `countResponseInputTokens` 从原始回包核对。SDK 解码后的值无法区分重复字段和近似整数。
[六版 SDK 对照](evidence/serve-input-count-wire-20261220/README.md)逐条核对这四个入口，
仅说明输入计数与压缩的单次发送和回包检查，未增加服务回执或改变恢复矩阵的分类。

独立 Responses 压缩可以通过标准入口或带 `?beta=true` 的 Beta 入口调用。将返回的 `output` 按原顺序作为同一客户下一次请求的 `input`，六版 SDK 都能读回发行号。较旧 SDK 缺少资源方法时，回执记录实际使用的公开 HTTP 方法。 [六版实机回执](evidence/serve-sdk-routes-20261126/compact-six-sdk-20261130.json)

需要断线续读的后台 Responses 应在创建时同时设置 `background=true` 和 `stream=true`。保存已消费事件的 `sequence_number`，重连时通过 `starting_after` 从下一事件开始。执行取消时发送零字节请求体。重复取消、随后读取同一响应，均可取回已输出文本和实际 token 用量。 六版客户端均验证了标准与 Beta 两种入口。 [实机回执](evidence/serve-sdk-routes-20261126/background-cancel-20261130.json)

Agent 回合发布的产物可按会话列出、读取元数据、下载和删除。下载接口返回 `application/octet-stream`；客户端可对下载字节校验摘要。删除产物后仍可在所属工作区列出源文件。六版 SDK 均已通过这四个方法的实机验证。 [回合产物回执](evidence/serve-session-artifact-sdk-20261130/issued-six-sdk.json)

来源清单的 `methods_with_success` 和 `method_sdk_pairs_with_success` 分别给出有成功回包的方法数、方法与版本组合数。每组请求数记录在 `sources` 下。旧上传记录中缺少查询串的请求保留在 `unassigned`。Responses 流式短验的七次原生 TLS SDK 请求和六次托管恢复 SDK 请求均可追溯到原始请求 ID；两次直接 HTTP 对照单独记录。可以用 `python3 -B -m tools.serve_audit.sdk_business_evidence build/sdk-business` 重建清单。

双人转录的实机记录覆盖原生 TLS、主轻两档容量、模型重启和主网关切换。候选的七次转录和一次 Chat 以及发行后六版官方 SDK 的十二次转录均可追溯至原始请求 ID。发行后每版各读取一次 JSON 与 SSE，核对两位说话人、结束事件和计量。 [转录验收](evidence/serve-transcription-discovery-20261128/delivery.json)

## 验证范围

六版官方 SDK 在 rev604 原生 TLS 上各自创建容器、用解释器计算 603、按原 ID 读回同一组输出，并验证另一个客户端收到 404。矩阵收录了 24 个带请求 ID 和实际查询参数的调用。模型恢复与网关切换的记录另见[托管验收](evidence/serve-interpreter-output-discovery-20261128/managed.json)。

- **已存 Chat。** 四版 Python 和两版 Node 各将一份真实发行记录存为 Chat，由另一版 SDK 读取同一 ID、更新并按元数据筛选、分页读回原始消息和删除。六个方法在六个版本上都有成功回包。六次跨客户读取和六次删除后读取都返回 404。[实机回执](evidence/serve-stored-chat-sdk-20261128/business.json) · [请求与回包](evidence/serve-stored-chat-sdk-20261128/requests.json)
- rev590 的原生 TLS、嵌入模型和文本模型已通过官方 SDK 批量上传与自动轮询验收。Python 2.8.1 和 Node 7.47.0 各上传两份真实发行记录，另一个版本的客户端通过游标逐页读回原文件、核对内容和过滤检索。Responses 的 file_search 命中 rev588 的原 File ID，模型回答中包含该发行号。两次跨客户访问均返回 404。共 50 个真实请求、一次模型启动。 [实机业务回执](evidence/serve-vector-batch-sdk-20261128/business.json)

- **Uploads 和 Files 接管。** 六版客户端共同操作同一批资源，覆盖四种 Uploads 和五种 Files 方法。主包接受乱序传输、按指定顺序完成；回退包沿用原分片和 File ID，核对下载、归属和删除，再由 Responses 读取实际文件。每版具体经手的方法、HTTP 状态及请求 ID 都在[逐次记录](evidence/serve-upload-sdk-recovery-20261128/requests.json)。

- **Conversations 的八个方法。** 表中六个版本都通过原生 TLS 完成了会话和条目的创建、读取、更新或删除，SDK 自行生成第二页游标并读到了另一个条目。每版还检查了其他客户的密钥、已删条目和已删会话的 404。Python 3.55.1 与 Node 7.47.0 另经 Responses 读取自己的两条会话记录，答出设备实际的版本登记号 223。主包 rev588 的引擎和入口使用私有对象目录与本机测试准入控制器。 [74 个请求](evidence/serve-conversation-sdk-business-20261128/requests.json) · [包身份与验收范围](evidence/serve-conversation-sdk-business-20261128/business.json)
- **路由与错误。** 使用候选发行包的原生入口，在隔离的本机环境实际采集了 232 个缺少凭据的 HTTP 响应，覆盖 231 个方法及旧取消路径。随后让六个未修改的 SDK 按各自方式产生请求，逐个匹配已采集的目标，并解析返回的 `401`。1,386 次 SDK 调用均读回了 `AuthenticationError`、错误字段、请求 ID 和 Bearer 认证挑战。采集时后端收到的请求为零。成功业务、鉴权通过以后的路由和请求体验证各有独立验收。 [采集回包](evidence/serve-sdk-method-matrix-20261127/challenges.json) · [版本统计及摘要](evidence/serve-sdk-method-matrix-20261127/matrix.json)
- **Webhook 事件目录。** 候选引擎真实直连返回带 Bearer 认证挑战与请求 ID 的 401；同一实例经原生 TLS 提供事件目录，六个官方 SDK 均读回相同的 23 个事件类型。已对收到的错误与目录分别核对官方和项目 OpenAPI。启动一次，生成请求零条。 [设备回执](evidence/serve-sdk-method-matrix-20261127/foreground.json)
- **工具、流式和恢复。** Responses 的真实工具回填、已存事件续读及故障后接管已有按版本的证明。服务对 SDK 投影的差异、适用接口和限制记录在流式兼容说明中。 [Python 工具恢复](evidence/serve-program-sdk-reader-20261127/delivery.json) · [Node 工具恢复](evidence/serve-node-sdk-presentation-20261127/delivery.json) · [流式兼容说明](SDK_STREAM_COMPATIBILITY.md)
- **重试。** 准入前的配额或恢复错误，以及已经转交写请求后丢失应答的错误，各有原生和可选 nginx 入口的独立 SDK 记录。 [重试证据](evidence/serve-inference-http-errors-20261127/sdk-retries.json)

复核版本时，Python 使用已安装目标 SDK 的解释器运行 `-m tools.serve_audit.sdk_method_matrix <challenges.json>`。Node 使用 `node tools/serve_audit/sdk_method_matrix.mjs <openai 包目录> <challenges.json>`。将每个输出按 `python-版本.json` 或 `node-版本.json` 放入同一目录，再运行 `python3 -m tools.serve_audit.render_sdk_matrix <challenges.json> <客户端输出目录> <矩阵输出目录>`。

## Responses 工具返回音频

MCP 工具可在一次调用中返回带 MIME 类型的音频。启用原生 ASR 的候选程序会把转写提供给模型，并在公开的 `mcp_call.output` 中保留原始音频。实际 WAV 和 MP3 都得到录音原句，使用 `previous_response_id` 续聊复用了转写。损坏音频由该请求返回 502 和 `mcp_audio_invalid`。在项目根目录运行下列命令可复核六份已保存的 JSON 回包和音频摘要。[设备记录](evidence/serve-mcp-audio-results-20261211/acceptance.json)

```sh
python3 -IB docs/evidence/serve-mcp-audio-results-20261211/verify_replies.py
```

Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0 分别通过 SDK 发起六条 HTTP 请求。它们都保留相同的音频字节、调用 ID、模型答案与用量。输入计数为 381，损坏音频的公开错误码为 `mcp_audio_invalid`。在已安装这些 SDK 的环境，可向 `verify_sdk.py --sdk-plan` 提供本机路径清单进行回放。[六版实测](evidence/serve-mcp-audio-results-20261211/sdk-audio.json) · [回放脚本](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-mcp-audio-results-20261211/verify_sdk.py)

当调用方显式选定 MCP 工具时，Python 3.55.1 在工作进程中断后收到 503 和 `mcp_worker_failed`。Node 7.47.0 从嵌套选择读到远端 JSON-RPC 故障的 502 和参数位置 `tool_choice.tools[0]`。Python 2.8.1 从正常列出的目录选择未知工具，收到 400 和 `invalid_mcp_binding`。可给上面的回包校验命令加 `--catalog`，核对这三个错误及故障后的录音与 Chat 回答。[SDK 与服务回包](evidence/serve-mcp-audio-results-20261211/catalog-worker.json)

## Responses 代码解释器运行日志

创建响应时，`code_interpreter_call` 保留调用 ID、代码和状态，默认返回 `outputs: null`。需要读取标准输出或 Python 异常时，在创建请求传入 `"include": ["code_interpreter_call.outputs"]`。JSON 响应、流式输出项和流终态遵循相同选择。

对已存储且有权访问的响应，可用 `GET /v1/responses/{id}?include[]=code_interpreter_call.outputs` 取回完整日志。每次 GET 独立选择，流式重放也适用。 [复现与定向验证](evidence/serve-responses-interpreter-visibility-20261209/source.json)

Thor 上已从两个 SDK 版本验证这个行为。6.34.0 使用主程序，7.47.0 使用独立回退程序。可检查每个响应的调用 ID、实际日志与 HTTP 回包。 [实机回读记录](evidence/serve-responses-interpreter-visibility-20261209/business.json)

## Responses 流式助手聚合正文

直接调用 Node 的 `responses.stream().finalResponse()` 时，原版 6.34 与 6.44 能读到消息及 URL 引用，`output_text` 却为 undefined。6.45 已在 SDK 内完成聚合。候选从请求头识别相应旧版 Node，为终态流事件拼接所有消息的 `output_text` 片段；工具输出和拒答文字不参与拼接。六个登记 SDK 加上 6.44、6.45 的边界验证均通过 Thor 流的本机 TLS 回放。候选的实机请求与可回退发行继续验收。 [流式助手回执](evidence/serve-responses-search-stream-sdk-20261128/cpu.json)

## 读取结构化项目查询

[项目登记查询](evidence/serve-sdk-parsed-20261222/README.md)先收到过程消息里的 700，最终答案是 792。
这是在真实历史查询上添加过程消息的对照。表中数值指助手的 `output_parsed.revision`，流式调用已读到末尾。

| SDK | `responses.parse` | 流式最终对象 | 过程消息改为普通文本 | 失败或截断的 JSON 响应 |
|---|---|---|---|---|
| Python 2.8.1、2.33.0 | 700 | 700 | 两个高层入口均抛出 `ValidationError` | 仍可读到 792 |
| Python 3.42.1、3.55.1 | 792 | 792 | 两个入口均取得最终版本 | 仍可读到 792 |
| Node 6.34.0 | 700 | 无解析值 | JSON 解析抛出 `SyntaxError`，流仍能读出事件 | 仍可读到 792 |
| Node 7.47.0 | 792 | 792 | 两个入口均取得最终版本 | 无解析值 |

使用 [Python 同步和异步](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-sdk-parsed-20261222/read.py) 或 [Node](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/blob/28d4da614860afe7bede705d4f6cb333391649c5/engine/docs/evidence/serve-sdk-parsed-20261222/read.mjs) 示例中的 `json` 和 `events` 路径。
两者均以 `responses.create` 显式传入严格整数格式。按[单次写入](#单次写入)关闭重试和 HTTP 跳转，选择一个入口发起一次请求。
流式请求将事件交给 `read_response_terminal`、`read_response_terminal_async` 或 `readResponseTerminal`，保留完整创建体和游标。

1. 按原响应 ID 和实际请求，用 `response_structured_text` 或 `responseStructuredText` 读取最终原文。拒答、失败、截断或协议冲突均停止交付。
   Python 会把字符串版本号转为整数，浮点解析可能丢失小数尾数，重复键也可能被覆盖。先验原文，再解析业务值。
2. 本例只允许一项已完成的程序结果，后面仅接受助手消息。出现未对账的函数回执就停下。按首次派发的程序 ID、工具调用与回填原文、登记值逐项核对。结果缺失、未完成或值不同均不交付。
   游标可以已经到达终态，应用仍须单独验收。即使前面有拒答，六版 JSON 助手也可能返回后面消息的版本号。
3. 已存流正常结束却缺少终态时，可显式提供同 ID 查回回调。Python 使用原始响应入口，Node 直接返回 SDK 请求。
   查回禁止改写已收正文或工具结果，也不补造终态事件。读取抛错时保留已确认位置，按[已有请求恢复](#responses-的失败与截断终态)，避免重发创建或重复执行工具。

## Responses 的失败与截断终态

应用需要区分成功、失败和输出预算耗尽时，直接读取终态事件的 `response`。六个登记版本均能从这里取得 `status`、`error` 和 `incomplete_details`。在真实历史事件的 TLS 回放中，四个 Python 版本的 `get_final_response()` 对失败和截断都抛出缺少 `response.completed` 的异常。Node 6.34 的 `finalResponse()` 在这两种情况下返回 `in_progress`，Node 7.47 返回正确终态。[六版客户端回放](evidence/serve-responses-search-stream-sdk-20261128/terminal-clients.json)

项目提供 Python 同步、异步和 Node 读取器。从源码根目录或安装包的 `engine/clients` 目录导入。三个终态都会返回 SDK 原生 Response，调用方可据 `status` 检查工具输出、失败原因或截断原因。六版 SDK 在创建流和高层事件迭代器上均已逐字段核对。[80 次 HTTP 回放](evidence/serve-responses-terminal-readers-20261209/receipt.json)

```python
from tools.serve_responses.stream_client import read_response_terminal

with client.responses.stream(model=model, input=prompt) as events:
    response = read_response_terminal(events)
```

```javascript
import { readResponseTerminal } from './tools/serve_responses/stream_client.mjs';

const events = client.responses.stream({ model, input: prompt });
const response = await readResponseTerminal(events);
```

Python 异步入口为 `await read_response_terminal_async(events)`。续读已知响应时可传入 Python 的 `response_id` 或 Node 的 `{ responseId }`。游标之后只有流结束标记或传输提前结束时，读取器会抛出协议异常或原传输异常。调用方可用已保存的 ID 查询资源。

### Responses 流内错误与失败终态

收到 HTTP 200 后仍要读到终态并确认连接正常结束。仅把验证完成的 `completed` 结果交给后续工具检查。
[独立包 `2b6fccb77ff9`](evidence/serve-response-stream-errors-20261221/README.md)在按原键只查和按 ID 续读时先检查错误原文。按[场景与 SDK 对照](evidence/serve-response-stream-errors-20261221/matrix.csv)区分下列情况。

| 观察到的结果 | 应用处理 |
|---|---|
| `response.failed` 或 `response.incomplete` | 保留失败原因或截断信息。不要派发其中的调用，也不要当成断线续写。 |
| `error` | `ResponseStreamError` 保留错误字段、序号和已见 ID。Node 7.47.0 可能先抛出 `APIError`，原异常保留，应用另存 ID。收到 `object_commit_unknown` 时按可信 ID 查询，只有原键时先核实创建回执能力再只查。不要从消息文本提取新的操作目标。 |
| `ResponseStreamProtocolError` | 出现诊断冲突、序号错误、缺帧等情况。只沿用调用方已知的 ID 或通过进度检查的 ID。按键查回时，损坏的首帧不能建立该 ID。未取得可信 ID 时保持未决。 |
| 底层断开 | Python 2.x 可能给出 `ReadError`，3.x 可能用 `APIConnectionError` 包装。保留原因、已确认游标及原键，不自动补发写入。 |

错误序号可沿用已发送位置或使用下一位置，不能作为续读位置。收到已解析的事件迭代器时，读取器无法重新检查原始字节。[实机错误来源](evidence/serve-responses-terminal-readers-20261209/http.json)

### 按原响应 ID 恢复中断的流

要在连接中断后继续消费同一份结果，用 `store=true, background=true, stream=true` 创建响应，并在第一次读取前构造 `ResponseStreamCursor`。将它传给 Python 的 `read_response_terminal(events, cursor=cursor)`、异步同名入口 `read_response_terminal_async` 或 Node 的 `readResponseTerminal(events, { cursor })`。SDK 抛出原始异常时，调用方仍可从游标读取 `response_id` 与最后连续确认的 `sequence_number`。收到终态后，读取器会等连接干净结束才提交它的序号。进程间可用这两个值重新构造游标，每个响应分别保存。

直接用 Python SDK 时先关闭重试和跳转，或用[单次续读助手](#responses-的-beta-恢复与断点续读)。已知响应 ID 时可用以下代码只取剩余事件。只有 ID 时，省略 `starting_after` 即可从头读取。若尚未收到 ID，且服务声明支持创建回执、应用已保存原键和请求，可用 `q4t_replay_only` 只查原操作。缺少这些条件时，不能用游标找回未知 ID 的操作。

[同步 Python 项目查询](evidence/serve-project-answer-prefix-20261217/README.md)另存已核对的回答事件，跨进程恢复时同时检查消息 ID 和文本。仅保存 ID 和序号的游标无法核实已经消费的内容。

```python
params = {} if cursor.sequence_number is None else {"starting_after": cursor.sequence_number}
with client.responses.retrieve(cursor.response_id, stream=True, **params) as events:
    response = read_response_terminal(events, cursor=cursor)
```

直接使用 Node SDK 时请显式关闭重试和跳转。使用[单次续读助手](#responses-的-beta-恢复与断点续读)会自动应用这两项限制。应用可在工具调用取得完整终态后，按原始 `call_id` 核对执行记录并回填。[旧版回环断连记录](evidence/serve-responses-stream-recovery-20261210/http.json)中，20 种入口组合均从第 7 号事件恢复到第 126 号终态。另一个写入状态未知的样本在第 16 号报错。无原请求时游标为 15，带原请求核对未完成输出时游标为 1。续读使用实际确认的游标。

```javascript
const params = { stream: true };
if (cursor.sequence_number !== null) params.starting_after = cursor.sequence_number;
const events = await client.responses.retrieve(cursor.response_id, params);
const response = await readResponseTerminal(events, { cursor });
```

Thor 的主包和独立回退包均接受了上述后台创建。第三个事件传到客户端后，两端的 HTTP 连接均被切断。Node 7.47 和 6.34 各以 `starting_after=2` 续读，再用普通 GET 逐项核对已保存的工具调用与用量。客户端配置了 `maxRetries: 0`，每组共一次 POST 和两次 GET。首次回退启动遇到 NVML 验收监控超时，当时业务请求数为零；复验使用独立租约。 [原始请求与响应](evidence/serve-responses-stream-recovery-20261210/exchanges.json.gz) · [设备与清理回执](evidence/serve-responses-stream-recovery-20261210/native.json)

以上读取器随 rev744 的主包和回退包发行。随包 Node 7.47 和 6.34 均取回了原来的工具调用和用量。 [随包实测](evidence/serve-responses-stream-recovery-20261210/packaged.json) · [发行与长稳交接](evidence/serve-responses-stream-recovery-20261210/issued.json)

后台作业被取消时，SSE 可能在最后一个增量处结束。rev744 随包读取器会留下原 ID 和最后的序号，调用方可用普通 GET 确认 `status=cancelled`。Python 和 Node 均在同一份历史响应中保留了序号 21。 [取消后的 SSE](evidence/serve-responses-background-business-20261109/background-remainder-01/cancelled-replay.sdk.json) · [取消后的资源](evidence/serve-responses-background-business-20261109/background-business-01/running-cancelled.poll.json)

源码读取器支持可选的 `retrieve_stored`（Node 为 `retrieveStored`）。当迭代器正常结束、已知响应 ID 且还缺终态时，读取器调用它一次。若续读游标已指向最后一个事件，同样可以取回已保存的结果。回调返回或经 SDK 解析的资源须为同一 ID 的 `response`，状态须为 `completed`、`incomplete`、`failed` 或 `cancelled`。应用得到原 SDK 资源，包括工具调用 ID、错误详情和用量。游标只记录收到的连续事件。 [六版 SDK 与原生读取接口的 126 次请求](evidence/serve-responses-stored-terminal-20261211/stored-lookup.json)

```python
# client 使用同一租户和最终地址，关闭重试和重定向。
query = {"include": selectors}
if beta:
    query["extra_query"] = {"beta": "true"}

def lookup(response_id):
    return client.responses.with_raw_response.retrieve(response_id, **query)

with client.responses.retrieve(cursor.response_id, stream=True, **query, **params) as events:
    response = read_response_terminal(
        events, request=body, cursor=cursor, retrieval_include=selectors,
        retrieve_stored=lookup,
    )
```

上例从[独立包 `7f52e9106229`](evidence/serve-python-raw-lookup-20261222/README.md)起适用。传完整流式创建体 `body`。将同一投影和 beta 选择放在 `query`，`params` 仅含本次流读的 `starting_after` 等参数。异步入口使用异步客户端的同名方法，读取器等待回调结果再解析。
旧版使用专用查回助手。已解析对象不能证明原始字段是否重复、数值是否舍入。只校验查回的 JSON，需验证完整流时使用重放助手。
Node 示例直接返回 SDK 请求。回调需自行禁止重试和重定向，核对代理与鉴权是否另有重发。

```javascript
const response = await readResponseTerminal(events, {
  request: body, cursor, retrievalInclude: selectors,
  retrieveStored: id => client.responses.retrieve(id, {
    include: selectors, ...(beta ? {beta: true} : {}),
  }, {maxRetries: 0, fetchOptions: {redirect: 'error'}}),
});
```

传输中断、流内错误、游标断档和查询产生的 HTTP 异常会继续交给调用方。查到尚在运行的任务会抛出 `ResponseStreamProtocolError`，调用方可按业务策略继续订阅。rev746 的主包和回退包都带有此回调。rev744 的旧读取器可按上文手动查询。 [原取消日志与版本反例](evidence/serve-responses-stored-terminal-20261211/stored-lookup.json)

两份 rev746 服务包各执行了一次真实取消和一次工具响应空续读。两次读取都沿用原 ID 和事件序号。 [实机请求](evidence/serve-responses-stored-terminal-20261211/packaged-lookup.json) · [发行与长稳入口](evidence/serve-responses-stored-terminal-20261211/issued.json)

可独立安装带终态回调的客户端。下面生成含许可证和三份客户端文件的 4,047 字节归档，SHA-256 为 `e8459299a2499849c61b8eafb8de9f54d4b84bac6b13ad7a1bb425bf7ae0c1e5`。解出的文件在 18 种 SDK 模式下各自得到与源码一致的 HTTP 回执。 [归档及回退版本](evidence/serve-responses-stored-terminal-20261211/standalone.json)

```bash
git archive --format=tar 2c1f0f407bad9119271055a3f774d59cd75e0a5d -- LICENSE \
  tools/serve_responses/stream_client.py tools/serve_responses/stream_client.mjs \
  tools/serve_responses/stream_client.d.mts | gzip -n > build/q4t-responses-stored-client.tar.gz
```

断流恢复客户端可从提交 `f6eefb68edf04dd782dd4be961c91274c0f3b3a8` 独立分发。以下命令在仓库根目录生成实测的 3,672 字节归档，SHA-256 为 `6309c5246c5c7efe2b9ff53fa463954f58c708bc63f5b89eab54aa625157832b`。源码、独立归档、主服务包和回退包各验证了 60 次断流与错误回放及 80 次原终态回放。 [分发与回退摘要](evidence/serve-responses-stream-recovery-20261210/distribution.json)

```bash
git archive --format=tar f6eefb68edf04dd782dd4be961c91274c0f3b3a8 -- LICENSE \
  tools/serve_responses/stream_client.py tools/serve_responses/stream_client.mjs \
  tools/serve_responses/stream_client.d.mts | gzip -n > build/q4t-responses-stream-client.tar.gz
```

在 Thor 上，Python 2.8.1 与 Node 6.34、Python 3.55.1 与 Node 7.47 分别在主包和回退包上完成了一次工具往返。回填复用工具的 `call_id`，并把初始响应的 `id` 传作 `previous_response_id`。随后 `GET /v1/responses/{id}` 返回与 Node 流终态相同的完整输出。 [实机请求与结果](evidence/serve-responses-terminal-readers-20261209/business.json)

可以单独分发这三个客户端文件。下列命令在项目仓库中生成包含 MIT 许可证的独立包。解包并从其根目录使用上面的导入路径即可。此次主包、独立回退包和独立客户端各通过 80 次实际 SDK 回放，压缩包摘要和对应源码见[分发回执](evidence/serve-responses-terminal-readers-20261209/distribution.json)。

```bash
git archive --format=tar 496476d466202d9db780850e71806067a81db1c1 -- LICENSE \
  tools/serve_responses/stream_client.py tools/serve_responses/stream_client.mjs \
  tools/serve_responses/stream_client.d.mts | gzip -n > q4t-responses-terminal-client.tar.gz
sha256sum q4t-responses-terminal-client.tar.gz
```

Thor 已登记 rev734 的 Responses 终态读取器。主包和独立回退包各完成一次项目记录工具调用，Python 取得调用参数，Node 从工具回填读回实测时的发行号 728，随后按响应 ID 读回相同输出。 [原生服务验收](evidence/serve-responses-terminal-readers-20261209/business.json)

Thor 已登记 rev736。主包和独立回退包的随包服务各执行一次 Python，读出实测时的设备发行号 732。20 个客户端请求验证了即时输出、按 ID 查询、SSE 重放和跨客户隔离。两个服务均正常停止。 六版官方 SDK 逐字段复读两条解释器 SSE 的 216 帧。计入可选 MCP 目录故障后，59 种事件中有 44 种保留了直接回包、49 种有实测记录。 [随包客户端](evidence/serve-responses-interpreter-visibility-20261209/managed.json) · [累计事件与原始回包](evidence/serve-responses-interpreter-visibility-20261209/events/combined.json)

## Live 录音下载及标准响应头

临时 503 给出至少一秒的等待时间。Python 3.42.1、3.55.1 和 Node 7.47.0 可通过 Live 资源方法下载；矩阵中的三个较早版本使用公开的通用 GET。六版均通过原生报文回放取得同一 WAV。[客户端记录](evidence/serve-sdk-method-matrix-20261127/recording-download-retries.json)

本次冻结的官方规范明确列出 13 个「方法、状态码、响应头」组合。已声明的方法覆盖其中 10 个。其余三个属于图像变体接口的 429 图片配额响应头，随该后端待交付。语音响应仅在实际分块传输时携带 Transfer-Encoding。向量库的普通冲突可省略 Retry-After。[逐项核对](evidence/serve-sdk-method-matrix-20261127/response-headers.json)

在对应的 Python SDK 环境执行 `python -m tools.serve_audit.recording_download_retry`，或执行 `node tools/serve_audit/recording_download_retry.mjs /path/to/openai`，可离线复核该版本的等待时间、请求次数、请求 ID 和音频摘要。

主、轻配置均已通过六版客户端的真实 TLS 下载。每个客户端取回同一份 2,620,472 字节的录音，两个配置均按客户身份隔离。[设备回执](evidence/serve-sdk-method-matrix-20261127/recording-device.json)


## 容器与文件生命周期

创建时可省略 `expires_after`，默认闲置 20 分钟到期。自定义时使用
`{"anchor":"last_active_at","minutes":20}`。分钟数必须是正整数，默认对象存储最多允许 43200 分钟。
[新建时的精确校验](evidence/serve-container-expiry-20261220/README.md)已验源码。超过存储配置上限或带分数时，
服务在准备文件和技能之前返回 400，参数为 `expires_after.minutes`。若正整数超过上限，消息给出当前可用的最大整分钟数。
rev794 仍需调用方在提交前检查原始数字。

### 跨页读取容器与文件列表

[多页读取](evidence/serve-page-project-20261222/README.md)沿用开始遍历时的项目、组织、地址前缀、静态密钥和 SDK 默认头。
动态凭据仍逐请求解析，调用方须维持同一租户和可信传输。Python 检出共享 HTTP 默认头变化时停止。
如果回退到旧版本，请为整次遍历隔离客户端、环境和连接。
列表在读取期间可能改变。固定入口不能保证列表内容是同一个时间点的快照。

容器扫描未完成时，不可推断资源已删除。恢复原入口后按原 ID 重新读取集合。
[Files 分页](APPLICATION_SERVICE.md#文件列表自动缩页)可使用[工具仓源码](#工具仓源码客户端)或原引擎检出。中断后只从业务最后成功处理的游标续读，
保持原项目、用途和排序。缩页重试仍用原游标和原项目。

**检查容器是否仍在**　用 `containers.list` 分页并核对原 ID，同名容器可以有多个。
对活跃容器调用 `containers.retrieve`、列出容器内文件或读取文件也会刷新活动时间。
为让闲置工作区按时过期，避免用这些接口做周期探测。过期后仍能看到容器元数据，不能据此推断文件可用。

已知原生容器 ID 时，可从[十文件独立包](#工具续答独立包)或完整源码使用[列表查询助手](evidence/serve-container-observation-20261220/README.md)。
传入原租户的 SDK 客户端。每页最多 100 条，默认查 10 页，可选 1 到 1000 页。助手逐页检查原始回包、顺序和游标，单次读取不重发或跳转。

```python
from tools.serve_responses.write_client import read_container_visibility

result = read_container_visibility(client, container_id, max_pages=10)
```

异步 Python 使用同模块的 `await read_container_visibility_async(client, container_id)`。
Node 从 `tools/serve_responses/write_client.mjs` 导入，调用 `await readContainerVisibility(client, containerId, {maxPages: 10})`。
`state` 为 `running` 或 `expired` 时一并返回 `created_at` 和 `last_active_at`。
`not_seen` 只说明此次翻页未找到该 ID，无法确认删除。分页期间容器可能变化。预算耗尽或读取失败会抛错。
创建响应丢失且没有原 ID、文件写入结果未知时，保留未决操作，避免凭名称推断成功或重发。

四版 Python 与两版 Node 的容器及文件资源方法均支持创建、列表、查询、文件下载和删除。对文件分页使用 Python 的 `get_next_page()` 或 Node 的 `getNextPage()`。Thor CPU 验证使用原生 TLS、生产 C++ 处理器和持久对象存储。每版实际下载同一份 5,960 字节的项目发行回执，另一客户端访问容器及其文件内容均得到 404。 [逐请求记录](evidence/serve-container-sdk-lifecycle-20261128/requests.json)

相同流程在 rev604 已发行引擎和网关上完成，66 次成功、24 次预期 404。 [发行包业务回执](evidence/serve-container-sdk-issued-20261128/business.json)

## Responses WebSocket

| 官方客户端 | 已验证的接入方式 |
|---|---|
| Python 2.8.1 | 常规 Responses HTTP。该版本没有 `responses.connect`。 |
| Python 2.33.0 | `client.responses.connect()` 建立连接，用 `connection.send({...})` 提交带 `stream_id` 的创建命令和 `response.steer`。 |
| Python 3.42.1、3.55.1 | `connection.response.steer(previous_response_id=..., input=...)`。等待 `response.steer.pending` 后，按 `required_input` 中的原始调用 ID 回填。 |
| Node 6.34.0、7.47.0 | `ResponsesWS.stream()` 产生 `open` 事件后再调用 `send()`。Node 6.34.0 在连接建立前发送会抛出错误。 |

两包的原始受管服务事件在五个有 WebSocket 入口的版本中均能完成工具回填并读到 756，预热输出均为 0 token。原生 TLS 实机运行使用 Python 3.55.1 和 Node 7.47.0。[版本记录与复核方法](evidence/serve-responses-websocket-20261211/README.md)
