# 上传会话首次提交与两次断线后的文件核对

[使用方法](../../SERVE_ACCESS.md#文件和分片丢失响应后的查回) · [SDK 索引](sdk.csv) · [写入恢复](matrix.csv) · [单次发送](guide.csv) · [校验范围](change-validation.json)

## 适用条件

#1121，A08、A12、Q01。L1，交付同一提交的 [Python](../../../tools/serve_responses/write_client.py)、[Node](../../../tools/serve_responses/write_client.mjs) 和[声明](../../../tools/serve_responses/write_client.d.mts)。
复用[服务端创建及查回](../serve-file-recovery-20261217/README.md)、[创建数字合同](../serve-upload-integers-20261220/README.md)与[分片助手](../serve-multipart-receipt-helpers-20261221/README.md)。
未改引擎、入口、存储、发行包和独立客户端包。rev794 主备包仍缺 Upload 创建回执。

首次提交使用新键。相同键返回的 pending 状态无法证明是新会话。首发助手只接受匹配的 pending。
旧键遇到终态时停止。显式查回则允许返回对应终态。完成或取消没有单独的操作回执。
[服务端更新](../../../src/server/uploads.cpp)为上传设定变更截止时间，[持久化](../../../src/server/object_worker.cpp)在到期时拒绝变更。
完成文件的创建时间必须从会话开始算起且严格早于截止时间。文件留存期另从文件创建时起算。
回退到 `4dcdc63f0` 后手动检查首次回包和完成文件的时间，保留键、原始正文、已确认 ID、分片顺序与未决状态。

## 六版 SDK

Python 2.8.1、2.33.0、3.42.1、3.55.1 各有同步和异步调用，Node 6.34.0、7.47.0 各一组。
[原版](before.json.gz)首次创建使用 SDK 命名方法及单次副本，查回使用原助手。[新版](after.json.gz)首次与查回分别使用两种入口。
同一内存传输合同共 320 对，核对请求方法、路径、操作键、重试次数和 JSON 正文。8 GiB 限值例只发送描述长度的字段。

| 观察 | 原版 | 新版 |
|---|---|---|
| 正常创建和合法查询结果 | 70 次返回 | 70 次返回 |
| 首发收到异常字段、终态或无效 HTTP 表示 | 150 次返回给调用方 | 150 次拒绝 |
| 查回文件时间恰好到期或晚一秒 | 20 次误收 | 20 次拒绝 |
| 回执能力缺失或超过声明上限 | 20 次发出 | 20 次发送前停止 |
| 已有全局操作键 | 10 次停止 | 10 次停止 |
| 失联、307、401、409、504 | 每种 10 次 | 每种 10 次，只发一次 |

合成反例用于检验客户端判断。原始客户端会返回结果给调用方，不代表真实服务曾发送这些异常。
Python 助手 69 项、Node 64 项、恢复矩阵和单次发送指南 69 项通过。[类型检查](types.mts)包括 pending 返回值与四个反例。

## 原生 TLS 和真实文件存储

[驱动](tls.py)在[同一租约](lease.json)内使用独立临时存储、已核过摘要的原生 TLS 入口和文件处理进程。
模拟准入，能力文档来自[已记录的候选服务回复](../serve-file-recovery-20261217/observation.json.gz)。
[结果](tls.json)为 10 组，每组 10 次 SDK 调用和 2 次独立 HTTP 核对。

1. 新建并取消一项上传。特意用已确认取消的同一键构造反例，服务返回原 cancelled 会话，首次创建助手拒绝继续。显式查询可取回该状态。
2. 另用一个新键提交，传输层读到成功后故意丢失确认。按原创建键和原请求查回 pending 和同一 ID。两块内容先交后段再交前段，按相反的 ID 顺序完成。
3. 模拟丢失完成确认。按创建键和已知 ID 查询，核对完成状态、文件 ID 和期限。全程没有自动重试。手工构造的已取消键反例不用于恢复未决操作。
4. 夹具以独立的 HTTPS GET 下载，逐字节比对 11 字节原文，并验证区别于提交顺序。另一客户用同一个创建键查回均得 409。该下载未使用 SDK 下载助手。

落盘 20 个会话、10 个文件、40 条回执。已完成会话记录的分片顺序与下载结果一致。
未启动模型，进程和端口已释放，13 项受保护状态未变。未重启设备或对生产存储注入故障。
矩阵保留 4,574 条，增加 100 条 SDK 观察，涉及 4 个方法和 24 个版本组合。
单次指南保留 540 条离线观测并加入 20 次完成或取消。仅 12 行观测相关列变化，原重试决策和 120 行适用范围不变。

## 复核

```sh
python3 -IB docs/evidence/serve-upload-session-client-20261221/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
tsc --strict --module nodenext --target es2022 --noEmit docs/evidence/serve-upload-session-client-20261221/types.mts
```

可给核对脚本添加 `--sdk`，传入按上述版本映射到 Python 解释器或 Node 包目录的 JSON 文件。
`--prior` 指向基线 `tools/serve_responses`，与 `--sdk` 一起重放两边。默认从已存观察重建，无网络访问。
实机重跑要求匹配的程序、SDK 映射和登记目录，整段走继承项目租约的 [TLS 驱动](tls.py)及全新工作目录。
