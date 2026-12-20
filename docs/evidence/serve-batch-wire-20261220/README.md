# Batch 查回与状态查询核对原始响应

[#967](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/967) · L1 · [Batch 调用](../../SERVE_ACCESS.md#batch-提交查询与丢失响应恢复) · [写后状态](../../SDK_METHOD_COMPATIBILITY.md#单次发送后如何核实结果)

使用同一提交的 [Python](../../../tools/serve_responses/write_client.py) 或
[Node](../../../tools/serve_responses/write_client.mjs) 与 [TypeScript 声明](../../../tools/serve_responses/write_client.d.mts)。
[三个文件的摘要](helpers.json)分别记录变更前后身份，声明未变，Node 使用支持 JSON reviver 原文的 22 或更新版本。
独立 Chat 和 Responses 包不含这些文件，设备保持 rev794。可退回 `0877e501d`，退回后须自行核对原始回包。
保留原请求和操作键，不能把缺失或冲突的查回结果当成再次创建的依据。

## 回放与结果

[原始 Batch](../serve-batch-write-recovery-20261217/README.md) 的创建回执在初态和终态均被正常接受。
旧助手也会接受 HTTP 202、206 或合法字段前的冲突 id、status、request_counts。
四版 Python 同步与异步、两版 Node 共十个入口的这 100 组误收均已修复，计入下表。
[样本](cases.py)使用已记录的任务与向量库，合成异常状态、响应头、UTF-8 和数字原文等对照。
[逐条观测](observed.json.gz)由 [Python](probe.py) 与 [Node](probe.mjs) 在内存中采集。

| 查回内容 | 旧误收现拒绝 | 旧误拒现接受 |
|---|---|---|
| Batch 初态 | 156 | 17 |
| Batch 终态 | 160 | 17 |
| 取消后查询 Batch 状态 | 60 | 0 |
| 搜索后查询向量库活动 | 60 | 0 |

1,030 组对照中，730 组异常回包被拒绝，180 组有效，120 组保留原 401、409 或 503。
合法媒体类型及数学值为整数的十进制表示恢复正常，极小非零分数和接近整数的计数不能靠舍入通过。
8 组截断的 JSON 在 Node 由 SyntaxError 统一为 TypeError。核对每次调用只发一个带原键与查回标志的
POST 或一次无正文 GET，保留原客户端配置及 Node 回执的请求 ID。

18 项 Python 和 18 项 Node 单元通过。另按旧入口重放 [1,150 组 Batch](../serve-sdk-batch-receipts-20261218/README.md)、
[860 组取消状态](../serve-cancellation-readback-20261220/README.md)、
[560 组搜索与删除](../serve-read-after-loss-20261220/README.md)，逐项一致。
没有发送真实 HTTP、操作 GPU 或验证设备持久化。解压前长度和分块完整性由传输层核对。

## 复核

`python3 -IB docs/evidence/serve-batch-wire-20261220/verify.py` 对账归档。
重放时加 `--sdk 六版配置.json --old 旧助手目录`，按[版本配置说明](../serve-discovery-interruptions-20261220/README.md#对照和复核)
提供环境。旧目录内放 `0877e501d` 的三个写入助手文件。使用此提交源码或加 `--source 仓库根目录`。
[分级回执](change-validation.json)记录源码、样本和核验程序。
