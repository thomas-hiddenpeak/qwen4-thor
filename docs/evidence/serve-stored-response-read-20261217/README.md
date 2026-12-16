# 按回答 ID 单次读取已保存的 Responses

2026-12-17，L1。独立包 SHA-256 为
`3d81d9677fa5bc4be3c743d0085dec176c02210455f2f2d87f019b19076b2bc1`。
可按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对[八份文件](readback.json)。
仅变更 Python 和 Node 的 Responses 读取器及类型。未改动设备、Chat 客户端或持久任务格式。

## 应用怎样继续

| 业务现场 | 读取方式 |
|---|---|
| 首发时已拿到回答 ID，或查回结果为 `ResponsePending` | 保存 ID，后续从同一服务、同一租户按 ID 单次 GET。客户端使用原始 JSON 正文核对身份和工具约束。 |
| 尚无 ID，但保留了创建键，服务声明支持创建回执 | 先[按原键只查回执](../serve-responses-receipt-client-20261217/README.md)。如果返回 ID 和排队或运行状态，转用上面的 GET。 |
| 尚无 ID 且未保存键，或回执缺失、状态不确定 | 保留业务记录核查。禁止自动换键新建或重做工具。 |
| 已收到 404、身份或设置错配、工具参数不符 | 停止此次接续。404 也可能表示租户无权读取。 |
| 已收到 429、503 或传输中断 | SDK 不会自动重试。应用可以在自己设定的期限和次数内退避后继续 GET。 |

每次只发一条请求。GET 不发送原始正文、创建键或工具定义。即使创建时使用 SSE，本次也返回 JSON 资源。
若需按事件序号继续接收增量，使用原有续流接口。默认返回 GET 的常规字段。
读取额外字段时通过 `retrieval_include` 或 `retrievalInclude` 明确选择，读取器按 GET 的实际选择核对结果。
多代理请求分别保留 `multi_agent=True` 或 `multiAgent: true`。已有的本地工具历史与 MCP 审批仍须由应用传入。

以下片段假设 `client` 是已配置的 SDK，`body` 是原始 JSON 正文。`response_id` 或 `responseId` 来自同一业务的可信服务回包。
仅已完成且核验通过的资源可进入工具选择，再由业务账本判断是否实际派发。

~~~python
from tools.serve_responses.stream_client import ResponsePending, retrieve_stored_response

try:
    result = retrieve_stored_response(client, body, response_id=response_id)
except ResponsePending as pending:
    result = None
    response_id = pending.response_id
~~~

Python 异步用 `await retrieve_stored_response_async(client, body, response_id=response_id)`。

~~~js
import { ResponsePending, retrieveStoredResponse } from './tools/serve_responses/stream_client.mjs'

let result
try {
  result = await retrieveStoredResponse(client, body, { responseId })
} catch (error) {
  if (!(error instanceof ResponsePending)) throw error
  responseId = error.response_id
}
~~~

## 验收与复核

- [SDK 回放结果](results.json.gz)来自 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口及 Node 6.34.0、7.47.0。210 次 GET 中，50 次取得完成结果、30 次返回未完成状态、100 次拒绝错配、30 次保留 404、429、503。客户端配置允许 SDK 重试两次，单次读取均禁用重试。350 次按键查询的判定与请求记录均与[前版](../serve-recovery-request-binding-20261217/README.md)一致。
- [回放夹具](cases.py)复用[排队、执行与完成](../serve-responses-creation-receipt-20261217/observation.json.gz)和[项目工具及回填](../serve-project-receipt-recovery-20261217/observation.json.gz)。排队样本来自首发正文。另有 2 个选择器变体、10 个受控错配、跨租户的原始 404 及模拟的 429 和 503。SDK 传输在内存中完成，本次没有启动服务。保留上一版实机记录及其客户端身份，复核原始实机证据时使用其合并提交 `e02b196ff6b60147a477e6122fde13dc17058e52`。
- Python 193 项、Node 185 项读取器检查通过。两个 Node SDK 均通过 TypeScript 5.9.3 严格调用检查，跳过第三方库内部声明检查。运行 `python3 -IB docs/evidence/serve-stored-response-read-20261217/verify.py` 可离线复核记录及五个篡改反例。
- 已登记 rev792 没有按键查回创建回执的服务端能力。按 ID 读取只依赖已存回答和公开查询入口。新包与已登记版本的实际组合留给计划内的综合发行核对。
