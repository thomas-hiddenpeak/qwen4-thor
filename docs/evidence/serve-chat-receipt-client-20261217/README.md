# 使用独立客户端找回未收到 ID 的 Chat

2026-12-17。独立包 `q4t-chat-responses-handoff.tar.gz` 的 SHA-256 为 `785384c9bdce03efc49102436debc9319a2383fc4fe0496a997f465ec772fa60`。按[客户端核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从可信提交构建或检查。[八个文件](readback.json)中只有两个 Chat 客户端变化，保留[前版 Responses 处理](../serve-cancelled-stream-binding-20261217/README.md)。

需要带[Chat 创建回执](../serve-chat-creation-receipt-20261217/README.md)的服务和透传请求头的入口。已登记的 rev792 缺少此功能。在旧设备上继续通过已知完成 ID 单独读取。以下示例使用已配置的项目 `ChatClient`。在首次调用前，应用须安全持久化操作键、原始请求和目标租户。每轮创建使用独立的新键，不要把键、凭据或原始消息写进普通日志。

## 首次发送

`body` 是含 `model`、`messages` 和 `store=true` 的原请求。可包含流设置、工具和成对的请求 ID 与取消令牌。

```python
caps = api.capabilities(model=body["model"])
answer = api.create_stored_completion(body, key=key, capabilities=caps)
```

```js
const caps = await api.capabilities()
const answer = await api.createStoredCompletion(body, {key, capabilities: caps})
```

## 只有首发结果未知时才查询

进程重启后从可信记录恢复原键和原请求，在同一租户、同一入口重新获取能力声明。不要把查询标记写进保存的原请求。每次调用只发一次查询，键缺失或服务不支持时在本地拒绝。若已有完成 ID，可直接 GET，或在下面的调用中另传 `completion_id` 或 `completionId` 核对。

```python
recovered = api.recover_stored_completion(body, key=key, capabilities=caps)
```

```js
const recovered = await api.recoverStoredCompletion(body, {key, capabilities: caps})
```

- 收到 409 表示之前的操作仍需核对。不要改键重建。回执最长保存 24 小时，过期后仅查询不会新建回答。
- JSON 和 SSE 均在完整读取后核对模型、回答 ID、选项、工具和用量等约束。没有可信原 ID 时仅能核对自动生成的 ID 格式，内容与操作的绑定依赖同一可信服务的回执。不要直接把返回的 SSE 拼到旧片段上。接口不自动核对调用方保存的流片段。
- 客户端不调用工具。应用在执行前仍需核对本地的工具调用记录。恢复已保存的终态不会撤销外部副作用。

## 验证与升级

L1 使用实际独立包和[已验的 TLS 请求与响应](../serve-chat-creation-receipt-20261217/observation.json.gz)。Python 标准库客户端、Node SDK 6.34.0 和 7.47.0 各 34 组。总计 24 组正确创建或查回，9 组 409 保留未知，69 个无效输入或响应被拒绝。共模拟 90 次 POST，含 78 次只查询。每组最多一次，无额外模型启动、外部工具或真实网络调用。289 项客户端与桥接合同通过。[样本](cases.py)和[回放结果](results.json.gz)可用 `python3 -IB docs/evidence/serve-chat-receipt-client-20261217/verify.py` 离线复核。

持久项目任务校验 Python 客户端的源码身份。另在 Thor 上进行 L2 隔离验证，#740 至 #760 的 21 个主线提交共用同一套 18 文件运行代码。保存了[升级前源码](pr760-source.tar.gz)。[四组隔离 SQLite 任务](thor.json)升级后保留已完成、待处理工具、请求未知和工具结果未知状态。没有重复读取工具，修改过的来源被拒绝。另有 44 项任务与迁移回归通过。现有任务可保持原版本，升级前按[持久任务说明](../../../tools/project_tasks/README.md)备份并显式规划升级。未迁移用户账本。
