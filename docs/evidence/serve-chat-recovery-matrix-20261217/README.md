# Chat 和 Responses 创建后的重试与显式查询

[合并矩阵](matrix.csv)保留[前版](../serve-creation-recovery-matrix-20261217/matrix.csv)的全部 176 行，补入 12 条 Chat 带键自动重试与 70 条显式查询。日期为 2026-12-17。L1 只核对 SDK 行为和证据，不变更服务或独立客户端。

## 操作选择

- 应用需要断线后找回 Chat 时，在首次创建前保存独立操作键、目标租户和原始请求。使用 `store=true`。显式找回时用同一租户、原键和原始正文，附加 `q4t_replay_only=true`，关闭 SDK 重试。参见 [Python 和 Node 接入示例](../serve-chat-creation-receipt-20261217/README.md)和[已登记的主备版本](../serve-combined-delivery-20261217/registration/README.md)。
- 查询得到 `409 stored_write_outcome_unknown` 时保留未知状态。不要重建或换键。跨租户、找不到键及已删除的原回答均返回此结果。
- 已存 Chat 的 SSE 按最终消息重建。首次流和重试流分别有 5 和 4 个数据块，均有结束标记。请按同一 ID 检查完整文本、工具调用与用量，不要拼接新旧流。取回调用后仍须核对应用自己的执行记录。

## 证据与边界

| 矩阵选择 | 数量 | 本次依据 |
|---|---|---|
| Chat · `automatic_retry` · `stored_key` | 12 | 复用[实机记录](../serve-chat-creation-receipt-20261217/observation.json.gz)的 Python 3.55.1 JSON、Node 7.47.0 SSE 两条，以及[其他版本与格式的 10 条回放](../serve-chat-creation-receipt-20261217/unit.json.gz)。首次回包被测试传输隐藏。两次发送的重试序号为 0 和 1。已有实机记录中重试未增加生成计数。 |
| Chat · `lookup_sync` | 28 | Python 2.8.1、2.33.0、3.42.1、3.55.1 各 7 条。 |
| Chat · `lookup_async` | 42 | 同四版 Python 及 Node 6.34.0、7.47.0 各 7 条。 |

每个显式查询只发送一次，记录请求体、键及返回字节的摘要。每组核对普通 JSON、完整 SSE、项目工具调用、工具回填后的回答和三种 409。共 30 条普通完成、10 条工具调用、30 条 409。保留验收时实际返回的登记号 792。查询使用 [Python](read.py) 和 [Node](read.mjs) 官方 SDK 及[模拟传输](replay.py)，仅读取已有的本机 TLS 回包，没有执行工具、重启模型或触发真实跨租户访问。故障由测试传输重放，不能推断真实网络中断的概率或键过期后的业务行为。

合并后 `thor_tls` 为 8 行，`offline_sdk` 为 160 行，`offline_variant` 为 90 行。只有 `thor_tls` 用于核对实机生成计数。合并表保留原有两类接口、自动重试和显式查询的区分。原[逐方法索引](../serve-eval-client-contract-20261207/matrix.csv)的覆盖统计保持原样。

[查询结果](lookups.json)和[六项反例与覆盖测试](tests.log)可在仓库根目录离线复核。

~~~sh
python3 -IB tools/serve_audit/chat_receipt_matrix.py --check
python3 -IB tools/ci/selected_unit.py tools/serve_audit/test_chat_receipt_matrix.py
~~~
