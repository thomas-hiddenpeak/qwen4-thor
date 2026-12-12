# Assistants 客户端的部分消息与空运行

同一份 Thor 取消回包在消息查询中保留了部分内容和 `incomplete / run_cancelled`。原项目 Python 读取器只收正常完成的消息，遇到这份回包返回空列表。生成消息前取消时，旧读取器还会抛出 `No run steps found`。Node SDK 6.34.0 的 `finalMessages()` 在这些有消息的场景中仍给出 `in_progress`，包括普通完成。 [修复前实测](before.json)

Python 同步、异步和 Node 入口现在直接读取 Run 流中的 `thread.message.completed` 与 `thread.message.incomplete`。返回值保留 SDK 消息对象，包括部分内容、引用、时间与中断原因。只请求工具或生成前取消时返回空列表。消息已开始但结束事件缺失、父 Run 或线程对不上、传输失败时向调用方报告错误。 [Python 实现](../../../tools/serve_responses/stream_client.py) · [Node 实现](../../../tools/serve_responses/stream_client.mjs)

| 输入 | 覆盖 |
|---|---|
| 14 份已有原生合同及实机业务回包 | 正常结束、取消、内容过滤、预算用尽、七种失败及别名。消息与原始公开查询逐字段相符 |
| 每个 SDK 自己的 3 份真实工具回包 | 创建 Run 后等待工具、提交工具结果和继续运行。读取器保留该条流已有的步骤和消息 |
| 旧服务的 2 份失败原件 | 已发送消息增量，随后取消或执行失败，但流中缺少消息结束事件。三个客户端入口均明确报告消息缺失 |

四版 Python 同步、异步和两版 Node 共执行 190 次本地 SDK 回放，每次一次 POST。两版 Node 均经 TypeScript 5.9.3 严格编译。Python 18 项与 Node 16 项定向单测还涵盖交错消息、重复终态、迟到的传输错误和已有 Responses 行为。本轮模型启动 0 次。 [按版本结果](matrix.json) · [原始终态与查询](../serve-assistant-message-terminals-20261213/README.md) · [工具业务原件](../serve-assistant-streams-20261205/wire.json.gz)

本轮也从 rev772 两个已登记的程序包核对了客户端文件及原生源码清单。下一次综合发行随包替换三个读取器文件；两个角色各自 1,148 项原生输入仍只有先前冻结的七项服务改动，回退包另有三份既有评分实现。此次客户端修复已可配合已验服务源码使用。依赖部分消息终态的预构建部署仍需携带相应服务修复的阶段包。 [分角色文件摘要](package-inputs.json)

在仓库根运行 `python3 -IB docs/evidence/serve-assistant-client-readers-20261213/verify.py` 可复核已保存的回执。提供 `--sdk-plan PATH --tsc PATH` 可用已安装的六版 SDK 重放。 [回放入口](verify.py)
