# Assistants 消息的失败、取消与内容过滤

旧主线在 Thor 的公开 Run 入口复现了四项失败。执行器出错时，已发布的部分回答被标为 `max_tokens`；用户取消时，它一直是 `in_progress`。这两种情况下，流都能结束，但客户端收不到消息结束事件。内容过滤还会同时被误报为消息耗尽 token 和 Run 耗尽输出预算。第四项发生在对象库重开后，旧版已保存的失败原因继续出现在消息接口。 [修复前的回包](before.jsonl.gz) · [原始失败](before.txt)

| 实际结果 | 消息终态及原因 | Run 终态 |
|---|---|---|
| 已输出部分内容，客户端取消 | `incomplete / run_cancelled` | `cancelled` |
| 执行器失败 | `incomplete / run_failed` | `failed` |
| 内容过滤 | `incomplete / content_filter` | `incomplete`，详情对象省略可选的预算原因 |
| 输出预算用尽 | `incomplete / max_tokens` | `incomplete / max_completion_tokens` |
| 正常完成 | `completed` | `completed` |
| 生成消息前取消 | 无消息、无消息结束事件 | `cancelled` |

公开流先发齐消息增量，再发送一次消息终态，随后结束步骤和 Run。前一次工具请求已完成的消息保留原时间与状态。旧版已保存的消息按租户、线程、Run 及消息 ID 对照其最后一轮 Responses 记录，只修正状态字段。普通消息读取直接使用已有记录；列表只查本页内需要恢复的旧消息。若旧原始记录已不存在，只能读出保留的快照。11 项定向合同覆盖两轮工具调用、无输出取消、真实预算、内容过滤、持久记录重开、元数据与删除。 [定向结果](after.txt) · [原生回包](after.jsonl.gz)

## 失败步骤的错误字段

原记录显示 Run 已报告执行失败，失败步骤的 `last_error` 却为空。修复复用了 Responses 对历史错误码的映射：Run 可以表达服务错误、限流和无效输入；步骤支持服务错误及限流，保留原来的可读说明。只给本轮执行中断的步骤附加这份错误。首次创建与进行中事件的该字段均为 null。实际执行器产生的 7 种错误及别名已通过公开 GET 与 SSE 对照，最终共 12 项 Assistants 合同，另有 2 项直接覆盖 Responses 原有错误行为。GPU 回执来自消息终态修复提交 `e37a3227e`；其后的失败字段变更在 Thor 原生合同及六版 SDK 上验证。 [原失败](step-before.json) · [错误回包](step-errors.jsonl.gz) · [Assistants 定向结果](qualified.txt) · [Responses 回归](responses.txt)

## Thor 业务

隔离实例使用 rev772 的配置、独立对象库和源码候选。首轮实际返回拒答，观察脚本只监听普通文本，因而没有发送取消。模型正常完成，保留该次失败。补验在首个可见增量发送真实取消。客户端收到 15 个具名事件及 `[DONE]`，部分拒答、消息详情、消息列表、步骤及 Run 逐项相符。另一租户收到 404，同一模型随后答出 `42`。两轮共启动 2 次，分别占用严格租约约 36 秒和 35 秒；成功轮使用 9 个公开 HTTPS 请求。登记的六份文件摘要前后一致，设备仍为 rev772、STOPPED。普通文本的取消由原生合同验证，两个实机提示的拒答另留模型质量观察。 [首轮原始流](first-live.sse.gz) · [首轮租约](first-lease.json) · [成功轮 HTTP](http.json.gz) · [执行与清理](execution.json) · [成功轮租约](lease.json)

## 客户端

四版 Python 和两版 Node 对 14 份原始 SSE 及对应的公开消息读取进行了回放。有消息时，六版的消息结束回调均恰好触发一次。Python 对无消息的 Run 调用 `get_final_messages()` 会抛出 `No messages found`。Node 6.34.0 的 `finalMessages()` 保留最初的 `in_progress`，该版应从 `messageDone` 或消息查询读取终态。Node 7.47.0 的 `finalMessages()` 返回终态。 [六版结果](clients.json) · [回放输入](sdk-inputs.json.gz)

可运行 `python3 -IB docs/evidence/serve-assistant-message-terminals-20261213/verify.py` 复核。可用 `--schema /path/to/openapi.json` 对照项目固定的 OpenAPI 快照。下一次综合发行已冻结两项输入修复和本次终态修复，两份候选各核对 1,148 项程序源码，合计涉及同一组 7 个改动文件。独立回退版的三份评分源文件保留。 [两个发行角色的差异](release-inputs.json)
