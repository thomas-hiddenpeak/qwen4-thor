# 已存 Chat 列表和消息页的游标

读取已保存的完成列表或消息时，[q4t 校验器](../../../tools/serve_protocol/check_contract.py)按[原生分页实现](../../../src/server/chat_storage.cpp)检查当前页。非空页的 `first_id` 和 `last_id` 必须等于本页第一个和最后一个 ID，页内 ID 必须唯一。空页的两个游标必须为 null，`has_more` 必须为 false。正序、倒序和单条页均可用。

使用同一提交的应用 schema、OpenAPI 和校验器。通用 JSON Schema 库会忽略 `x-q4t-stored-page`。需要核对消息对应的完成 ID、排序方向、实际位置和总数时，用 [Python 分页助手](../../../tools/serve_chat_storage/python_client.py)并传入已知的 `expected_count`。跨页的工具调用和结果关联由 `restore_stored_history` 检查。

## 2026-12-17 定向验证

[回放](pages.py)复用[原生记录](../serve-chat-mixed-history-20261212/http.json.gz)中的 6 条输入，构造 5 组合法页及 10 组反例。每轮采用 Python SDK 2.8.1、2.33.0、3.42.1 和 3.55.1，各用本地模拟传输读取 15 次。每页分别调用共享校验器和分页助手。

| 检查 | 修改前 | 修改后 |
|---|---|---|
| 共享校验器 | 20 次合法和 40 次异常均通过 | 20 次合法通过，28 次游标或空页错误、12 次重复 ID 均定位到错误字段 |
| 分页助手 | 20 次通过，40 次 ValueError | 每次判定及错误文本均相同 |

7 组共 117 项合同和生成文件同步核对通过。完成列表由单测覆盖，SDK 对照只覆盖消息页。直接校验仍抛出 `ValidationError`。仓库内 L1 更新，不涉及模型或设备发行。可在仓库根执行 `python3 -IB docs/evidence/serve-stored-page-cursors-20261217/verify.py` 复核[两轮记录](observations.json.gz)。
