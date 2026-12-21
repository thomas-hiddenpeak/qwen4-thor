# 用含流内服务错误的 Chat 原文核对答复

2026-12-21 · [#1187](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1187) · A01、A07、A12、Q01 · L1 · 完整源码

## 调用方要保留什么

首发或实际查回遇到服务错误仍会抛出异常。不要再发创建。已保存连续原始字节且有完整选择事件时，使用同一提交的 [Python](../../../tools/examples/chat_client.py) 或 [Node](../../../tools/examples/js/chat_client.mjs) 助手显式核对。已知 ID 用 `stored_completion` 或 `storedCompletion` 查询。凭原键查回时，使用 `recover_stored_completion` 或 `recoverStoredCompletion`，传原键与未修改的首发参数。两条路径都接受从开头起的原文，参数分别为 `received_sse` 和 `receivedSse`。

只在读取已收原文时，识别[原生错误信封](../../../src/server/http_response.cpp)和它后面可选的单个 `[DONE]`。单独的 `error` 对象包含字符串 `message`、非空字符串 `type` 和 `code`、可空字符串 `param`。这条诊断不产生新选择，也不能补足未结束的选择。已收生成片段、结束原因和用量仍参与核对。混合事件、重复错误、结束后新数据、诊断后残缺尾部和无法核验的空前缀均在发送前停止。只有服务错误且没有完整选择事件时，保存原文，按[原约定](../serve-chat-stream-prefixes-20261220/README.md)省略前缀参数。此时无法核对首发片段。

使用同一提交的完整源码。独立客户端、设备及主备包未切换。退回 `82925fff9` 时保留原文、原键和 ID，必要时人工对账。切勿为绕过旧错误而丢弃已有选择或重新执行工具。两轮项目示例的私有目录接手见[另项实机记录](../serve-chat-lookup-errors-20261221/README.md)。

## 对照结果

沿用 [#947 的六组原始流和原生重建流](../serve-chat-stream-prefixes-20261220/README.md)。两组有实际的原键查询，另四组复用重建结果。按 ID 查询采用已存结果或从记录生成的 JSON 对照。覆盖文本、工具、多个选择、并行工具、拒答和语音。内存传输模拟尾部错误，核对查询次数、方法、地址、原键与只查请求体。未执行工具、连接服务、启动模型或改动状态目录。

[来源复核](native-scope.json)记录原始和本轮的八份原生输入。五份文件一致，含 `SendChatReplay` 的实现。其余三份在 [原记录之后的改动](https://github.com/thomas-hiddenpeak/qwen4-thor/compare/f83187e7b91dd717d68aaa50f4cb88bd916bfea5...82925fff98ec6c1b2426604f25ebf26984ab827d)涉及 ChatKit 的缓存响应头。对照确认原键查询到回放的代码段、错误 JSON 和流错误构造段逐字节相同。这里只复用正文和重建流，没有核验当前二进制的响应头或部署行为。

下表是 Python 标准库、Node 6.34.0 和 7.47.0 **每个入口**的结果。完整回放在 [matrix.py](matrix.py) 和 [node.mjs](node.mjs)。

| 情形 | 例数 | [基线](before.json.gz) | [当前源码](after.json.gz) |
|---|---:|---|---|
| 正常前缀对照 | 12 | 查回一致 | 查回一致 |
| 已收部分或已收用量后报错，含多行和有无结束标记 | 84 | 本地重复报错 | 各查一次，结果一致 |
| 工具、拒答、语音、用量等前缀被改写 | 62 | 旧错误挡住查询 | 各查一次，均拒绝交付 |
| 无有效选择、畸形或多余事件 | 132 | 本地停止，分类有差异 | 均为协议错误，无请求 |
| 正在查回的新回复报错 | 6 | 抛出异常 | 仍抛出异常，Python 为 `RemoteError`，Node 为 SDK 的 `APIError` |

初次采集时 Node SDK 先报告真实读取路径的错误，驱动未区分 SDK 和客户端异常。调整驱动，仅在当次回放故障中识别预设 SDK 错误。基线和修复版本使用同一驱动。

离线核对运行 `python3 -IB docs/evidence/serve-chat-diagnostic-prefix-20261221/verify.py`，重放当前 Python 入口并验证两版全部结果。重采时向 `matrix.py` 传入包含两版 Node SDK 目录的 JSON 表，将标准输出另存到工作目录。
