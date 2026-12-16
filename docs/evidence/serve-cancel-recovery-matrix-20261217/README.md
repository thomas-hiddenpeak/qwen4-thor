# 取消一次后台任务并核对真实状态

2026-12-17，A08、A12、Q02 的客户端 L1。独立包 SHA-256 为 `c918831957b5bce9b45d5d9ccfc0d2df851c4a74b3d5afa73b7f70ae8c2c3f3d`。按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对[文件清单](readback.json)。上版 `3d81d9677fa5` 继续支持[按 ID 查询](../serve-stored-response-read-20261217/README.md)。

## 应用用法

调用方须先从可信任务记录取得正确的租户和 `response_id`，原请求正文中须有 `background=true`。该 ID 直接指定要取消的任务。原始请求用于本地检查与核对回包，无法在发送前证明此 ID 属于该请求。不要从未经验证的回包选择取消目标。下例假定已有官方 SDK 客户端 `client`、原始请求 `body` 和目标 ID `rid`。

```python
from tools.serve_responses.stream_client import cancel_background_response

reply = cancel_background_response(client, body, response_id=rid)
print(reply.id, reply.status)
```

异步客户端调用 `await cancel_background_response_async(client, body, response_id=rid)`。Node 可传入 `AbortSignal`，中断网络等待后仍要核对服务端状态。

```js
import { cancelBackgroundResponse } from './tools/serve_responses/stream_client.mjs';
const reply = await cancelBackgroundResponse(client, body, {responseId: rid});
console.log(reply.id, reply.status);
```

客户端关闭本次 SDK 自动重试，只发送一次空正文 POST，不转发原输入、工具或创建键。多代理任务应沿用原选择。服务端返回终态时，保留 `completed`、`cancelled`、`incomplete` 或 `failed`。错误原样交给调用方，排队或运行中的有效快照产生 `ResponsePending`。发生 503、断线或仍在运行时，稍后由应用按同一 ID 显式 GET。404 不证明任务已取消。身份或业务字段不符时停止自动操作，核对可信记录。此入口不自动轮询、重建回答或执行工具。

## 验证范围

复用[原生取消的实机记录](../serve-response-cancel-memory-20261217/README.md)。本轮使用四版 Python 同步与异步客户端、两版 Node 客户端和内存传输，未另行启动模型或连接生产服务。移除响应头、连接中断、多代理选择及错配均为离线构造。多代理选择只检查请求头传递。设备仍登记 rev792，尚无新的服务端回包内存保护。

| [SDK 调用记录](results.json.gz) | 实际结果 |
|---|---|
| [直接调用 SDK](sdk.py)及 [Node 对照](sdk.mjs) | 20 组保留原生响应头时只发一次 POST。移除头并允许一次重试时，20 组都发送两次 POST。显式关闭重试后另 20 组都只发一次。随后应用显式 GET，30 组完成、30 组已取消。 |
| [Python](checked.py) 和 [Node](checked.mjs) 单次取消 | 260 组均只发一次 POST。20 个完成、20 个取消、20 个排队，保留 40 个 503、20 个 404、20 次断线，拒绝 120 个身份或配置错配。 |
| 相关回归 | 210 组已知 ID 查询逐项等同上一版。195 项 Python 和 187 项 Node 测试通过。两个 SDK 版本均通过 [TypeScript 调用检查](types.mts)。 |

[离线核对](verify.py)对比[场景](cases.py)和同提交源码，拒绝 7 个篡改反例。此前服务端压力验证中的取消发生在语法编译阶段。本轮没有将其扩展为生成中途的实机结论。
