# Responses 失败终态与断流查询

2026-12-16，A07、A12、Q01 的 L1 验收。用[实机私有存储故障及恢复](../serve-response-reconcile-memory-20261216/README.md)的两份原始回包制作对照。仅通过 SDK 的内存传输读取，没有启动模型、执行工具或操作服务。

## 使用

按[客户端选择和核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)从已审主线提交生成八文件独立包。该次交付的 SHA-256 为 `e8095a6e6a1a85b88a180c210bcfb92330a1af4aef3658fb5bd9def4b91a3b20`。相对[前版](../serve-client-citation-history-20261216/README.md)只改了 Python 和 Node 的 Responses 读取器。[主备两包读回](readback.json)确认 rev790 均未内置本修复。

- 对失败资源检查公开错误码和消息，保留原生原因 `error.type`。错误码集合与[原生输出](../../../src/server/responses_output.cpp)的 21 个取值逐项核对。不会把内部原因当作公开码，也不根据未知原因猜测重试策略。
- 失败、取消和未完成状态不得混入彼此的诊断或成功时间。未完成原因可为 `max_output_tokens` 或 `content_filter`。保留助手提示额度用尽时的空详情，以及未提供诊断字段的精简通知。只有 ID 和状态的投影无法证明缺失字段的内容。
- 收到矛盾终态时抛出 `ResponseStreamProtocolError`，保留响应 ID 和上一个已核验位置。独立的 `error` 事件原样进入 `ResponseStreamError`。遇到 `object_commit_unknown`，应用应核对同一响应及工具账本，避免重新执行。通过回调进行的断流查询只在迭代自然结束且缺少终态时发生一次。

## 证据

[场景生成](responses_cases.py)从已保存的业务资源派生异常样本和对照。SSE 为构造的事件序列。Python 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步，Node 6.34.0、7.47.0 异步，共十个入口。原始失败和新客户的正常答案都保留。[各版调用与游标](sdk.json.gz)按下面三组核对。旧包放行了表中全部异常。

| 路径 | 有效读取 | 拒绝异常 | 调用与游标 |
|---|---:|---:|---|
| 直接查询 | 70 | 110 | 一次 GET |
| SSE | 50 | 100 | 一次 POST，异常停在 0，正确终态推进到 1 |
| 缺少终态后查询 | 70 | 110 | 一次 POST 和一次同 ID 的 GET，游标保持 0 |

首次 SDK 验证加入同时删除三项诊断的反例后，有 18 次 Python 读取仍放行。实测 `store` 会出现在 `model_extra`，却缺席于 `model_fields_set`。修复仅影响缺少全部诊断字段时的 Python 分支，复核该用例 24 次全部符合预期。其余 486 次沿用已核对的结果。保留首轮测试脚本的异常、修正后旧版失败、首次 SDK 结果和[本地合同日志](tests.json.gz)。读取器模块首轮 138 项 Python 和 131 项 Node 通过，最后的 Python 分支单独通过 4 项。原始失败和重复验证不叠加计数。

离线执行 `python3 -IB docs/evidence/serve-response-terminal-diagnostics-20261216/verify.py` 可核对取值、原始记录、失败与补验。独立包的生成及查验另用交接命令。两角色随包版本仍待综合发行。
