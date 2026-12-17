# 保持 Responses 的查询与取消目标

2026-12-18 完成独立客户端 L1 验收。[八文件包](readback.json)摘要为 `b428eaac668cc5549912f7339d26c1bdcc7eed4fc1176ff963fdb76f74d0626d`。从[上版](../serve-client-control-receipts-20261218/README.md)只更新 Python 和 Node 的 Responses 客户端。可按[独立包核验步骤](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)交付或切回。设备 rev794 的服务、主备包和登记均未修改。

## 适用场景

从 SDK 按键查回未收到 ID 的 Responses，按已知 ID 读取，或取消后台回答时，基础地址可以含网关路径前缀。地址不应含查询串或片段。使用专用的 SDK 客户端，省略 Python 的 `default_query`、HTTP 客户端的 `params` 和 Node 的 `defaultQuery`。显式选择 GET 字段时使用 Python 的 `retrieval_include` 或 Node 的 `retrievalInclude`。此检查也适用于 Python 的会话与 Chat 元数据写入查回。

客户端发现额外参数会在发送前抛出 `ResponseStreamProtocolError`。修正配置后按原租户和原键查回，已知 ID 时优先读取该 ID。不要把查回失败当作创建失败。取消请求若已发出但确认丢失，请先读取回答状态，避免盲目重发。代理和自定义传输仍需保留实际目标。此更新不会给 rev794 增加[会话删除重试保护](../serve-conversation-delete-retry-20261218/README.md)。

## 核验结果

六个 SDK 版本覆盖十个入口。对比独立包时使用内存传输记录 SDK 交出的路径、查询串和片段，复用[真实 JSON 和 SSE](../serve-responses-creation-receipt-20261217/README.md)。模拟接收端始终交回约定样本，取消场景使用已完成回答的快照。结果只说明发送行为，不能据此判断真实服务对偏移请求的处理结果。HTTP 片段通常由传输层移除，本记录将其作为不合规配置单列。

| 对照 | 上版 | 本版 |
|---|---|---|
| Responses 正常地址和显式字段选择 | 50 次保留原目标 | 50 次保留原目标，均只发一次 |
| SDK 默认参数、地址自带查询、片段 | 各 50 次进入传输 | 共 150 次在发送前拒绝 |
| Python HTTP 客户端另设默认参数 | 40 次 Responses 和 32 次写入查回均附加额外参数 | 72 次在发送前拒绝 |
| Python 写入查回，HTTP 无附加参数 | 复用[已核实记录](../serve-client-control-receipts-20261218/results.json.gz)中的 32 次 | 32 次目标与上版一致 |

旧包的默认参数可以额外请求 `reasoning.encrypted_content`。Python 2.8.1 在基础地址含查询串且 GET 又带显式选择时，甚至丢失了 `/responses/{response_id}`。核验器最初假设所有这类请求都保留了地址参数，见到该样本后改为逐字节核对这两次路径丢失。[所有原始结果](results.json.gz)均保留。Python 的 220 项、Node 的 210 项读取器回归和 34 项生成约束回归通过。

在完整源码中可离线核验。第二条命令按当前提交生成独立包，使用前核对上述摘要。

```bash
python3 -IB docs/evidence/serve-response-control-targets-20261218/verify.py
python3 -IB tools/ci/client_handoff.py --build
```

[重放脚本](replay.py)和[底层参数对照](transport.py)依次接受 SDK 路径配置、已解包客户端根目录、空结果目录。后者追加 `clean` 可单独复核无默认参数的对照。配置包含 `node` 执行文件和 `sdks` 对象，Python 版本映射到解释器，Node 版本映射到 SDK 包根目录。只需本地依赖，无需加载模型。
