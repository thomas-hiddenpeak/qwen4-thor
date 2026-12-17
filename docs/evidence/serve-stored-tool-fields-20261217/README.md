# 已存 Chat 单条消息的工具字段

使用仓库内的 [q4t 校验器](../../../tools/serve_protocol/check_contract.py)读取应用 schema、OpenAPI 或 [Python 分页助手](../../../tools/serve_chat_storage/python_client.py)时，单条消息的判定现已统一。请使用同一提交的助手和校验器。标准 JSON Schema 实现不会自动执行 `x-q4t-stored-projection`。

| 规则 | 允许 | 拒绝 |
|---|---|---|
| 调用与结果 | 助手可以有 `tool_calls` 或 `function_call`，工具消息可以有 `tool_call_id` | 调用字段出现在其他角色上，包括显式 null。结果 ID 出现在工具消息以外 |
| 同批调用 | 无 ID 的原生调用保留。带 ID 的函数和自定义工具共用同一批 ID | 同一批中重复的 ID |
| 工具结果 | 空字符串或有效的分段正文 | 正文和分段均为空值 |
| 旧式函数结果 | 原始字段为角色、函数名、文本或 null。函数名为 1 到 64 个 ASCII 字母、数字、连字符或下划线 | 缺名、名称格式错误、分段正文或额外字段，包括空的音频和注释字段 |

[原生入口](../../../src/server/chat_contract.cpp)、[工具历史](../../../src/server/chat_tool_history.cpp)、[旧式函数](../../../src/server/legacy_tools.cpp)和[公开投影](../../../src/server/chat_storage.cpp)是判定依据。页面边缘允许只有调用或只有结果。单行无法证明响应属于哪次请求，也不能证明前后页完整。继续使用分页助手检查可见顺序和游标，使用 `restore_stored_history` 复核跨页配对，不据此重执行工具。

## 2026-12-17 对照

[回放脚本](pages.py)从[原生记录](../serve-chat-mixed-history-20261212/http.json.gz)取回消息 ID，在固定的第二个位置构造 21 个变体。每版 Python SDK 各使用本地模拟传输读取 21 次。每次先对同一页直接运行扩展校验，再通过分页助手读取。未访问线上存储。

| 每轮合计 | 修改前 | 修改后 |
|---|---|---|
| Python 2.8.1、2.33.0、3.42.1、3.55.1 | 84 次模拟 GET | 84 次模拟 GET |
| 单页扩展校验 | 32 次合法和 52 次异常均被接受 | 32 次合法通过，52 次异常定位到具体字段 |
| 分页助手 | 32 次通过，52 次 ValueError | 结果及错误文本逐一相同 |

7 组共 114 项定向合同通过，包含应用 schema、OpenAPI、两类 Python 校验器、跨页关联及旧式函数空结果。校验器直接调用的异常仍属于 `ValidationError`。本次仅改仓库内的 Python 合同和助手，独立客户端及设备 rev794 未变。可在仓库根执行 `python3 -IB docs/evidence/serve-stored-tool-fields-20261217/verify.py` 复核[记录](observations.json.gz)。
