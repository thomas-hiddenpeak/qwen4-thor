# 条件元数据回执与默认 Chat 读取

使用 `recover_stored_write`、`recover_stored_write_async` 或 `recoverStoredWrite` 时，传入**原始 POST 的完整目标**。如果原目标包括 `?q4t_history_id=...`，原样保留参数名、值及百分号编码。服务器将完整目标与原始正文、键和租户一起匹配。请使用没有额外默认查询参数的客户端。

```python
receipt = recover_stored_write(
    client, saved_target, {"metadata": saved_metadata},
    key=saved_key, capabilities=caps)
```

```js
const receipt = await recoverStoredWrite(
  client, savedTarget, { metadata: savedMetadata },
  { key: savedKey, capabilities: caps },
);
```

- 原写入没有历史条件时，查回也不要补加。先检查 `stored_chat.history` 支持 `metadata_update` 和原条件，缺少能力时停止。rev794 不提供条件写入，继续使用唯一完成 ID。
- 409 表示原历史已更换或回执不可用，按实际错误码处理。断线后不能凭空判断写入状态。两个入口都不得去掉条件、改成新写入或用新键重试。
- 即使没有要求历史标识，Chat 的 JSON、SSE 与详情读取也会检查可见的响应长度。自定义传输若已解压正文，编码前的字节数仍需由传输层验证。

## 证据和适用版本

[八文件独立包](readback.json)的摘要为 `bbd385eaf801f969d2f16e5e53f7cf3a44b1f55ef12aeca20de7f54b49e09982`，使用 `python3 -IB tools/ci/client_handoff.py --build` 从对应提交生成。包含[创建时取得历史标识](../serve-chat-creation-history-20261217/README.md)的能力。

本组是 L1 客户端变更。[离线复核](verify.py)使用[旧版与新版对照](results.json.gz)，复用[实际元数据查回](../serve-chat-history-guard-20261217/README.md)的成功和 409 正文，以及[实际创建](../serve-chat-creation-history-20261217/README.md)的 JSON、SSE 和详情。未启动模型或改动主备包。

| 检查 | 结论 |
|---|---|
| 802 项定向回归 | 通过。语义文件中两项客户端摘要更新后重验来源一致性。 |
| 70 组元数据对照 | Python SDK 四版的同步、异步入口与 Node SDK 两版，每个入口七组。旧包在发送前拒绝全部带条件目标。新版逐字保留查询，正确处理 409、断线、错误 ID、错误元数据和合法转义。原无条件查回不变。 |
| 27 组正文长度对照 | 独立 Python 与 Node 两版各核对三份实机正文，分别给出正确长度及增减一字节。新旧版本均保留 9 份合法结果。旧版在模拟传输下误收的 18 份异常结果全部被拒绝。未据此推断默认 HTTP 解析器也会误收。 |
