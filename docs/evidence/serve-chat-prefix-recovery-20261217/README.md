# Chat 断流后核对已收事件

独立包 `4acbcb41f513` 支持 Python 标准库客户端及 Node SDK 6.34.0、7.47.0。完整 SHA-256 为 `4acbcb41f51373363c5526f787f4ecb60a5d541dbaadcf3fee7a59f15d1d6bdd`，可按[核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)检查[八个文件](readback.json)。未替换设备上的 rev792。已知完成 ID 时可用原有 GET。按键恢复需要支持[创建回执](../serve-chat-creation-receipt-20261217/README.md)的入口与引擎。

## 客户端用法

首发前持久保存租户、原请求和唯一操作键。原请求应有 `store=true`、`stream=true`。保存同一回答从第一字节开始的 SSE 正文。Python 可以用 `sink=capture.extend` 写入私有的 `bytearray`。Node 可以从单次请求的 `error.capture[0].raw` 取得已捕获的响应体。先检查响应状态为 200、媒体类型为 SSE。不要把凭据、原始请求和流内容写入普通日志。

下例用已知 ID 读取最终 JSON。传入原请求及断流前的原始字节，应用只在校验成功后使用返回值。

```python
answer = api.stored_completion(completion_id, body, received_sse=capture)
```

```js
const answer = await api.storedCompletion(completionId, body, { receivedSse: capture })
```

也可在原始创建时使用独立键，丢失响应后仅按原键找回。以下调用要求[前版的创建流程](../serve-chat-receipt-client-20261217/README.md#首次发送)和同一租户。如果已经知道完成 ID，还可以附加 `completion_id` 或 `completionId`。

```python
answer = api.recover_stored_completion(
    body, key=key, capabilities=caps, received_sse=capture)
```

```js
const answer = await api.recoverStoredCompletion(body, {
  key, capabilities: caps, receivedSse: capture
})
```

- 核对范围从第一个完整事件开始，结尾尚未遇到空行的半个事件不参与核对。只有心跳或半个事件的捕获无法绑定身份，显式传入会被拒绝。完全没有已收事件时可以省略该参数，按原有回执流程查询，此时没有前缀一致性保证。
- 首次和重建的分片边界可能不同。例如首发分两次收到 `4` 和 `2`，重建流可能一次给出 `42`。按选项索引核对文本、推理、拒答、语音、引用、概率和工具参数。工具类型及 ID 需相同，已开始接收参数后名称也须完全相同。收到结束原因的选项要求完整匹配。被过滤且无内容增量时允许 JSON 的 `null` 表示空内容。审核报告和用量按已收到的值核对。
- 结果仍是完整回答，不要拼接旧片段。原始捕获回调只用于记录。校验失败时不返回可以分派的工具，不自动重试。409 仍保留未知。工具执行方仍需核对本地认领和执行记录。独立客户端不会持久保存捕获或执行工具。

## 证据与复核

L1 针对客户端和桥接的 295 项测试通过。Python 与两版 Node 使用解包客户端和内存传输，共 576 组。使用[已验实机回包](../serve-chat-creation-receipt-20261217/observation.json.gz)及其反例验证 252 组，81 组恢复成功、168 组拒绝、3 组保留未知。另复用同一原生编码器的 13 种已验格式与 79 个原始事件，每个事件和结束标记后断开，276 组验证通过，48 个冲突全部被拒绝。合计 114 次只查询 POST、378 次 GET、84 组本地拒绝。没有新增实机请求、模型启动或外部工具执行。

L2 在 Thor 的隔离 SQLite 目录验证 #761 至 #763 共用的 18 个任务运行文件。4 种状态均保持，拒绝篡改过的来源，未重复读取项目资料。44 项任务与迁移回归通过。需要迁移时先备份并按[任务管理说明](../../../tools/project_tasks/README.md)显式规划，安装独立包不会迁移用户账本。

[首次过滤样本](filtered-before.json)有 12 次误拒绝，保留首版包身份。早期回放遗漏已存多选项样本的 `top_logprobs=2`，三端共 30 次拒绝。使用[原始请求](../serve-chat-storage-prefix-20261109/business-01/stream.request.json)复核这 30 组后全部通过，保留[两轮结果](results.json.gz)。首次合同检查报告客户端摘要过期，仅更新两项哈希。一次并行命令汇总退出为 1，未定位到具体来源。客户端日志记录了每项退出状态，另对三个未单列状态的进程重新取证，退出均为 0。升级报告逐字节一致。[原始测试日志](tests.json.gz)和[最终迁移](thor.json)均保留。

在本提交根目录执行 `python3 -IB docs/evidence/serve-chat-prefix-recovery-20261217/verify.py` 可复核[验证清单](change-validation.json)所引用的样本、结果、迁移和反例。完整设备发行留至综合窗口。
