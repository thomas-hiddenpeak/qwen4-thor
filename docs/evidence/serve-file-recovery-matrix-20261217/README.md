# 断线后创建结果的恢复矩阵

2026-12-17，基于 [PR #801](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/801) 的合入版本。此项为 L1 客户端合同检查。没有启动模型、安装新包或修改已登记的 rev794。使用 File、Upload 或 Part 创建回执必须先升级原生入口与引擎，具体条件见[接入说明](../../SERVE_ACCESS.md#文件和分片丢失响应后的查回)。

[完整 CSV](matrix.csv) 保留[上一版](../serve-chat-recovery-matrix-20261217/matrix.csv)全部 258 行。筛选 `source=native_tls_fixture` 查看文件相关的 100 行。`format` 指创建请求的编码，回复为 JSON。按 `path`、`sdk` 和 `operation` 找对应场景。`sync` 代表 Python 同步调用，`async` 代表 Python 异步或 Node 调用。

| 场景 | 组合数 | SDK 请求数 | 验证结果 |
|---|---:|---:|---|
| `automatic_retry_*`，客户端收到 200 后模拟丢失 | 30 | 60 | 重试计数 0、1，第二次只返回原资源。文件和分片的 multipart 边界发生变化 |
| `lookup_*`，显式查回 | 30 | 30 | 原键与原内容，只发送一次，返回原 ID |
| `submit_*`，同键更改内容或跨路由 | 30 | 30 | `409 idempotency_key_conflict` |
| `lookup_*`，文件缺少回执 | 10 | 10 | `409 stored_write_outcome_unknown` |

所有 40 次拒绝都带 `X-Should-Retry: false`。SDK 的重试上限设置为 2，实际均只尝试一次。`http_attempts` 只统计 SDK 请求。列表检查和准备夹具时的控制请求另计。

## 证据选择

- 复用[四版 Python 同步和两版 Node 的原始记录](../serve-file-recovery-20261217/clients.json.gz)，共 78 次 SDK 请求。首次成功路径和补齐拒绝头后的失败路径使用不同引擎构建，身份见[首轮说明](../serve-file-recovery-20261217/README.md)。拒绝用的键已属于一个 Upload，File 和 Part 调用构成跨路由冲突。
- 用[最终版原生入口和无模型 HTTP 夹具](driver.py)补验 [AsyncOpenAI](async_client.py) 2.8.1、2.33.0、3.42.1 和 3.55.1。每版 13 次，共 52 次。各自创建 File、Upload 和 Part。在同一路径变更内容，检查错误和重试头。[实际记录](observations.json.gz)包含四个文件、四个待完成会话、四个分片、十二条回执。每个会话只接收一个 9 字节分片。
- 以上请求都经过带路径前缀的本机 TLS 入口。模型生成与计量另见[一次实机验证](../serve-file-recovery-20261217/thor.json)，不由这份矩阵推断。前版中的 8 条实机记录、160 条离线 SDK 回放和 90 条变体保留原来源。
- [六项离线合同](tests.log)检查错误 ID、额外尝试、缺少查回参数、请求类型、错误分片归属、遗漏的拒绝头以及新增资源。[验证程序](verify.py)不访问网络。运行 `python3 -IB tools/serve_audit/file_receipt_matrix.py --check` 可核对 CSV。
