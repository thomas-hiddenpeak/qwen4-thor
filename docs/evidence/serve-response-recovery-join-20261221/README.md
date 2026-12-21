# Responses 流错误、工具回答重开与 SDK 恢复记录

[#1145](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1145) · A07、A12、Q01 · 2026-12-21 · L1

## 按操作查看

从[错误表](errors.csv)查看 HTTP 错误、HTTP 200 后的流结果和项目查询重开原因。
用 `method`、`target` 和 `sdk` 对照 [SDK 表](sdk.csv)与[恢复明细](matrix.csv)的 `method`、`path` 和 `sdk`。
普通路径和 `?beta=true` 分开。输入参数 `stream` 与 `starting_after` 在明细中由读取操作区分。
查询示例见[手册](../../SDK_METHOD_COMPATIBILITY.md#按-responses-操作查-sdk-错误)。

| 恢复操作前缀 | 操作 | 最终版观测 |
|---|---|---:|
| `stream_read` | 用原 ID 读取完整流 | 840 |
| `stream_suffix` | 从已确认位置续读 | 120 |
| `stream_lookup` | 按原键只查流 | 940 |
| `project_get` | 项目回答中断后按已确认 ID 读 JSON | 300 |
| `project_lookup` | 项目回答中断后按原键只查流 | 180 |

`_sync` 和 `_async` 标出调用方式，Node 只有异步。旧 SDK 借助普通方法传查询参数，记为 `resource_query`。
表中一次恢复只对应一条实际内存传输，SDK 重试计数为 0。调用方式、目标、重试和原键条件见
[流读取采集](../serve-response-stream-errors-20261221/read.py)、[Node 读取](../serve-response-stream-errors-20261221/read.mjs)、
[项目查询采集](../serve-project-stream-lookup-20261221/probe.py)和[Node 查询](../serve-project-stream-lookup-20261221/probe.mjs)。
调用入口由六版 SDK 方法表和已核对的读取器分支确定。原始回执省略请求头，重试计数由采集断言核实。

## 计数与限制

保留[原明细](../serve-stored-tool-order-20261221/matrix.csv)的 4,884 行，追加 2,380 行 `offline_variant`。
[流内错误](../serve-response-stream-errors-20261221/README.md)取最终的三组 880、900、120 条观测。
HTTP 200 后有 1,220 条协议拒绝、480 条流内服务错误、60 条断线、60 条失败终态、20 条未完成终态、60 条完成。
这 1,900 条记入 `stream_results`。失败和未完成不交付工具。
[项目业务](../serve-project-stream-lookup-20261221/README.md)只取 480 条重开，保留原失败分类于
`verified_reopen_after`。排除首轮及回答创建、20 组没有网络重开的对照和取得回执后的本地复查。
对照版、修复过程版和历史回归均不重复计入。

现有 7,264 行，beta 占 1,882 行。1,434 行 SDK 表只有 24 行改变，覆盖普通及 beta 的两个目标和六个版本。
84 行错误表关联 3,708 条 Responses 恢复明细，[旧表](../serve-response-sdk-error-index-20261221/errors.csv)
原有的 4xx、5xx、设备来源和本地拒绝统计都保留。120 行仍只覆盖单次发送，12 个媒体和来源方法仍待真实资源。

[重建检查](verify.py)可用 `python3 -IB docs/evidence/serve-response-recovery-join-20261221/verify.py` 运行。
[回执](change-validation.json)核对采集脚本与来源。这里只索引已有证据，未调用模型、发起在线业务或更换设备包。
从主线取源码和表。回退到 `3caad80b9` 时使用[旧版 SDK 表](../serve-stored-tool-order-20261221/sdk.csv)及原错误表，
按上面的两组来源另行查故障和重开结果。

## 复核两版索引

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1146#pullrequestreview-6434792031)
发现 `986b6ee57` 的旧版复核脚本会拿新表与 4,884 行的存档比较，在第 100 行失败。
旧脚本和原表保留。旧调用 `sdk_recovery_matrix.build()` 继续生成当时的工具回放表。
新调用按 `table` 明确指定快照。命令行及单次发送指南使用当前表。两套复核均已通过，
另核对 42 项索引、旧表和单次发送指南合同。

```sh
python3 -IB docs/evidence/serve-stored-tool-order-20261221/verify.py
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/response_error_index.py
```
