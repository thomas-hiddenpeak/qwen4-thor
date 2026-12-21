# 文件与分片首次写入及按键查回

[使用示例](../../SERVE_ACCESS.md#文件和分片丢失响应后的查回) · [SDK 索引](sdk.csv) · [恢复记录](matrix.csv) · [范围与摘要](change-validation.json)

## 适用范围

#1119，A08、A12、Q01，L1。交付同一提交的 [Python](../../../tools/serve_responses/write_client.py)、[Node](../../../tools/serve_responses/write_client.mjs) 和[类型声明](../../../tools/serve_responses/write_client.d.mts)。
要求实际入口与引擎均支持对应创建回执，保留查询串、操作头和原始内容。rev794 主备包缺少此能力。
本次沿用[服务端 L2](../serve-file-recovery-20261217/README.md)和[整数合同](../serve-upload-integers-20261220/README.md)，未替换设备、独立客户端包或服务。
可回到 `c27b0b340`，手工核实服务能力、最终 URL、原键、字节和响应。不要重发未决写入。

## 客户端对照

[基线](before.json.gz)用上版单次发送副本直接调用 SDK，手工给出键和查回参数。未声明能力的反例模拟调用方遗漏预检。
[新助手](after.json.gz)使用同一组构造的响应。两边通过 SDK 的实际 multipart 组装，在内存传输层解出字段和文件摘要。
对照覆盖 Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步与异步客户端和 Node 6.34.0、7.47.0。每种方式 96 对。

| 观察 | 直接调用 | 新助手 |
|---|---|---|
| 正常文件、分片、空内容与可选 ID | 140 次返回 | 140 次返回 |
| 错 ID、错误所属会话、期限偏移、非整数或重复字段等 | 540 次返回 | 收到后拒绝 540 次 |
| 回执缺失或查回参数声明错误 | 80 次发出 | 发送前停止 80 次 |
| 已有冲突操作头 | 停止 40 次 | 停止 40 次 |
| 失联、307、409、504 | 各 40 次 | 各 40 次，只发一次 |

基线返回指 SDK 将结果交给调用方。反例不表示真实服务曾经返回这些错误数据。
Node 首次预检只允许大写方法，SDK 生成小写 `post` 时拒绝了正常请求。已修正大小写判断并复核两版 Node。
[声明示例](types.mts)含四个正例及四个反例。助手单元测试 Python 66 项、Node 61 项。矩阵与单次发送指南 67 项通过。

首轮独立评审发现 Node 会剥掉文件名中的目录。对受审提交 `617e92f82`，
[12 对反例](names.json)复现了首次提交及查回都发出改名请求，响应才被拒绝。
现在这 12 次均在调用 SDK 之前停止，保留原失败。两版 Node 既有的 192 个内存对照逐项一致。
下方 TLS 使用不含目录的 `answer.txt`，复用该项证据。跨语言操作请从首次提交起保存同一个基本文件名。

## 原生 TLS

[十组调用](tls.json)经[独占租约](lease.json)在本机原生 TLS 入口和文件处理夹具执行，使用独立临时存储。入口前缀为 `/receipt`。
沿用已核验的[文件程序](../serve-upload-integers-20261220/host-link.json)与[入口](../serve-upload-integers-20261220/tls.json)。
夹具模拟准入，没有能力路由，能力文档取自[已有服务回包](../serve-file-recovery-20261217/observation.json.gz)。
模型启动 0 次。预先为每组建立一个上传会话，未将这 10 次准备计入 SDK 结果。

文件、分片各 10 次。每次先用未使用的键查回，确认 409 和禁止重试。再用正式键提交，传输层看到成功后对调用方模拟丢失确认。
最后用原键和内容查回同一 ID。60 次调用均只有一次发送。独立存储只有 30 个资源、30 条回执，每个会话仅有一个 11 字节的分片。
测试进程和端口已释放，13 份保护记录一致。没有模拟整机重启或对 rev794 运行这些请求。

## 复核

从仓库根执行。前 4,514 条恢复记录保持逐字节一致。SDK 索引只更新 2 个方法和 6 个版本的组合。
[生成器](../../../tools/serve_audit/stored_write_matrix.py)复核方法、路径、键、所属会话、ID、回执数量和清理状态。

```sh
python3 -IB docs/evidence/serve-multipart-receipt-helpers-20261221/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
tsc --noEmit --strict --module nodenext --target es2022 docs/evidence/serve-multipart-receipt-helpers-20261221/types.mts
```

可为核对脚本指定 `--sdk`（按上述版本映射到 Python 解释器或 Node 包目录的 JSON），加 `--prior` 指向基线的 `tools/serve_responses` 重放两边。
[实机驱动](tls.py)需要同摘要程序、SDK 映射、登记目录、全程继承的项目租约和全新工作目录。离线核对不启动服务。
