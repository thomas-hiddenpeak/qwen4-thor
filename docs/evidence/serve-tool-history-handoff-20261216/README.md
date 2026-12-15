# 工具调用的历史回填合同

Python 和 Node 现在会在派发前拒绝混用函数参数和自定义工具输入、超过 256 字节的调用 ID、无效名称和冲突的异步标记。六版 SDK 模拟传输中，130 次合法读取全部保留，290 次异常均被拒绝。使用 rev790 的客户端请按需选用新版独立读取器，主备包内仍是原版本。

## 如何接入

可直接使用主线的 [Python](../../../tools/serve_responses/stream_client.py) 或 [Node](../../../tools/serve_responses/stream_client.mjs) 读取器。在执行前，用原请求和未丢弃字段的响应调用 `response_client_calls` 或 `responseClientCalls`。核实调用 ID 和业务账本之后再派发。查询到终态时，请先查该调用是否已经执行。

本机已生成 `build/serve-tool-history-handoff-20261216/q4t-chat-responses-handoff.tar.gz`，含许可证、Chat 读取器及 Responses 读取器和类型声明。SHA-256 为 `298f59aa28a355f3b4a6092c156577978ce00a07ed350e7dfe01bb72b1cdb9bc`。在包含此项变更的仓库版本中可重建。

```bash
mkdir -p build
git archive --format=tar --mtime=2000-01-01T00:00:00Z 'HEAD^{tree}' -- LICENSE \
  tools/examples/{chat_client.py,deadline_http.py,js/chat_client.mjs,js/node_transport.mjs} \
  tools/serve_responses/stream_client.{py,mjs,d.mts} | gzip -n > build/q4t-chat-responses-handoff.tar.gz
sha256sum build/q4t-chat-responses-handoff.tar.gz
```

## 已核验

* 原生 [输入校验](../../../src/server/responses_input.cpp) 要求函数与自定义调用使用各自的载荷。另一字段即使为空也会使历史无效。调用 ID 长度按 UTF-8 字节计算。名称和命名空间沿用 [ValidInputName](../../../src/server/input_contract.cpp) 的边界。
* 解包后以四版 Python 同步和异步、两版 Node 的 SDK 迭代器回放。每个入口 42 个场景，覆盖完整流、同 ID 补查、工具类型、原生 256 字节边界和[已签封服务的资料读取](../serve-structured-timeout-ops-20261216/README.md)。业务返回复用实际记录。传输为进程内模拟，没有新请求到设备。
* rev790 两个角色的相应读取器均与对照源码逐字节相同。原版向应用暴露 290 次异常调用。第一次修改后，3.42.1 和 3.55.1 会将冲突的 `async_` 保存在 `model_extra`，仍漏掉 16 次。保留[原始对照](old.json.gz)、[首版结果](first-archive.json.gz)和[针对 Python 的修复结果](archive-python.json.gz)。Node 文件和测试输入未变，直接复用已验结果。
* 修复后全部 130 次正常读取保留原调用，290 次异常均拒绝。140 次坏前缀没有提交额外的 GET。124 项 Python 和 117 项 Node 测试通过，别名修复后复核了直接受影响的 Python 调用用例。最终主线按变更选择器检查两个测试文件。
* 本次不改引擎、服务状态和已签封包。若客户要求内置的读取器同时具备此项保护，需在下一次阶段发行复验。继续保留原有已存记录，禁止依据冲突内容自动重发。

[两包和独立文件身份](readback.json) · [离线核验器](verify.py)
