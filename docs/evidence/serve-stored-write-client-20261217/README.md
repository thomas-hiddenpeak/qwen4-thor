# 按原操作键查回会话写入和 Chat 元数据

2026-12-17，独立客户端 `343a729e6835`。L1 通过。使用有[写回执能力](../serve-stored-receipt-recovery-20261216/README.md)的原生服务，设备 rev792 和随包客户端保持原样。之前的[函数参数核对版](../serve-reader-implicit-arguments-20261217/README.md)可独立回退。

## 使用方法

提交前保存租户、独立的操作键、完整目标（含原始查询串）和 JSON 正文。初次提交需带 `Idempotency-Key`，关闭 SDK 写入自动重试。此处只处理确认丢失后的查询。使用同一身份和指向原服务 `/v1` 的 OpenAI SDK 客户端，传入该服务 `GET /v1/capabilities` 的 JSON。前置代理应完整保留路径、键和正文。不要为恢复客户端配置附加的默认查询参数。

| 原 POST 目标 | 查到的原结果 |
|---|---|
| `/v1/conversations` | 已创建会话及当时的元数据 |
| `/v1/conversations/{conversation_id}` | 当次更新确认的会话元数据 |
| `/v1/conversations/{conversation_id}/items` | 当时追加的这组条目，按原顺序返回 |
| `/v1/chat/completions/{completion_id}` | 已存回答及当次更新确认的元数据 |

解包后从根目录导入。示例中的 `record` 来自写入前保存的记录。返回值为 JSON 对象。

```python
from tools.serve_responses.stream_client import (
    recover_stored_write, recover_stored_write_async,
)

receipt = recover_stored_write(
    client, record["target"], record["body"],
    key=record["key"], capabilities=capabilities,
)
# 异步应用改用 await recover_stored_write_async(async_client, ...)
```

```js
import { recoverStoredWrite } from './tools/serve_responses/stream_client.mjs';

const receipt = await recoverStoredWrite(client, record.target, record.body, {
  key: record.key, capabilities, signal,
});
```

原键、租户、目标或正文改变会导致查不到回执或键冲突。调用只发送一次带 `q4t_replay_only=true` 的 POST。客户端按服务端声明限制路径，校验资源类型、已知 ID 和原元数据。追加还校验列表边界、条目数量、顺序、引用和可比的正文及工具字段。完整写入身份由服务端持久回执确认。客户端没有根据回包自行执行工具。需要查看最新状态时另行 GET。

- 回执保留 24 小时。409、503、网络中断和提交结果未知均保留原错误，不自动轮询或改为无标志写入。若最初未带键，请用已有资源身份核对。
- 两版 Node SDK 均会合并路径中重复的 `include[]`。查询时在独立 SDK 副本上先构建基础 URL，再拼回已检查的原始选择参数，不修改调用方实例。提供不兼容的客户端或额外查询串时拒绝发送。
- 普通 Chat 和 Responses 的生成回执各有独立的客户端入口。这个方法不会发起生成。

## 验证

[案例](cases.py)复用 12 份原生成功回包和 6 份 409，另有三种查询串、三种 503、一次断线以及 15 个错配回包。503 中读取余量错误复用[真实故障回包](../serve-dense-object-reply-20261217/README.md)，另两种替换错误码。四版 [Python SDK](sdk.py) 的同步与异步、两版 [Node SDK](sdk.mjs) 共 400 次模拟 POST。逐次比对目标、键、请求体、零重试计数及结果。两版 Node 的初次查询串失败保留在[测试记录](results.json.gz)。

独立包的八个文件中，只有两份读取器及一份类型声明变更。[文件摘要](readback.json)可与原提交核对。206 项 Python、198 项 Node 测试通过，TypeScript 5.9.3 对两版 Node SDK 核对[调用类型](types.mts)。运行 `python3 -IB docs/evidence/serve-stored-write-client-20261217/verify.py` 可离线复核该提交。无新模型启动、真实网络写入或设备发行。主备包内联验证并入后续综合发行。
