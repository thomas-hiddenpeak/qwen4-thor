# 用 Python SDK 读取已存 Chat 的整轮结果

仓库中的 [Python SDK 助手](../../../tools/serve_chat_storage/python_client.py)
现可用 `restore_stored_turn` 或 `restore_stored_turn_async` 读取回答和对应的输入。
它们沿用[整轮输入核验](../serve-stored-turn-inputs-20261217/README.md)与
[历史标识](../serve-chat-history-guard-20261217/README.md)，通过调用方已有的
OpenAI 客户端发起 GET。请从同一版仓库使用助手、客户端和校验器。
独立包 `467bd399f2b6` 仍包含标准库和 Node 入口。

## 示例

以下示例假设已配置 `client` 和 `async_client`，并保留原始 `request`
及完成 ID。同步或异步选择一个入口。可在应用初始化时创建一次校验器。

```python
from tools.serve_chat_storage.python_client import (
    restore_stored_turn, restore_stored_turn_async, stored_messages_validator,
)

validator = stored_messages_validator()
turn = restore_stored_turn(client, completion_id, request, validator=validator, timeout=30)
answer = turn["completion"]
inputs = turn["messages"]
history = turn["history_id"]


async def load_turn(async_client, completion_id, request, known_history):
    return await restore_stored_turn_async(
        async_client, completion_id, request, validator=validator,
        expected_history_id=known_history, timeout=30,
    )
```

- 使用已启用 `store` 的解析模式。保留原始 `messages` 或 `prompt`，
  只传部分请求时无法比对原输入。相同输入的两次生成需要事先保留的标识区分。
  可选 `received_sse` 用于交叉核对收到的流式前缀。
  发现不一致或取消时，调用方拿不到部分历史或可执行的回答。
- 首先读取详情，在读取正文前核对标识，每页都发送 `q4t_history_id`。
  SDK 自动重试只在本次读取关闭。`shrink_on_pressure=True` 时，
  仅明确的分页内存拒绝允许缩页。详情的 503 和过期标识的 409 直接传回。
- 详情与全部消息页各自有 32 MiB 解码后字节上限。
  一轮共享时间预算以秒为单位，默认 120 秒，保留客户端更短的传输超时。
  异步入口用 Python 3.11 及以上的 `asyncio.timeout` 取消等待。
  同步入口在请求、分块、交付结果时检查时限。若底层阻塞且不遵守传输超时，
  无法强制中断正在执行的同步调用。取消不会触发生成、工具调用或删除。
- 部署前核对 `/v1/capabilities` 的 `stored_chat.history`，确保入口透传条件和标识。
  rev794 仍需使用唯一完成 ID，缺少标识的记录不能通过整轮读取。

## L1 证据

[真实 SDK、模拟 HTTP](read.py)在 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步
接口上各执行 34 例，合计 272 例、728 次 GET。每条路径成功 9 例、拒绝
输入或响应错配 20 例、原样传回两次 409 和一次 503，并保留两次取消。
[逐次查询](results.json.gz)可核对每页的条件、大小、游标和停止位置。

复用[同名重建](../serve-chat-history-guard-20261217/wire.json.gz)、
[分页压力](../serve-dense-chat-page-20261217/wire.json.gz)和
[真实工具对话](../serve-chat-mixed-history-20261212/http.json.gz)。
首次回放中，历史工具对话先取两条、后取四条，固定请求四条时各版均拒绝首个短页。
[原失败及 61 项定向测试](checks.json.gz)保留。
[修订后的回放](cases.py)将原短页作为反例，合法路径固定每页两条。
六条原始消息及顺序保持不变。早期对话的标识为回放添加的固定值。

从本次提交运行 `python3 -IB docs/evidence/serve-sdk-stored-turn-20261217/verify.py`
离线复核，不需要账户或模型。未启动 GPU 服务，未变更主备包或独立包。
