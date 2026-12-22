# 工具续答查回后核对项目标题

[A07、A08、A12、Q01 · #1344](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1344)
· [调用与回退](../../SDK_METHOD_COMPATIBILITY.md#核对工具续答里的项目标题)
· [Python](../../../tools/examples/response_project_title.py)
· [Node](../../../tools/examples/js/response_project_title.mjs)

## 需要核对原件的原因

项目工具在两个版本中都读到相同的文档标题和前三行。两个版本的全文摘要不同。
使用 [ProjectRecords](../../../tools/examples/project_records.py) 在临时目录按原提交重建，
[两份快照](records.json)均与当时的工具回执一致。
[318 行版本](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/b3c0b0eda81c49704f926405e20a4bb313d99bff/docs/MODEL.md)
与[311 行版本](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/3be22b04af74db412d49fc6c3770bbe8c33b3199/docs/MODEL.md)
互换时，合法 JSON 仍可通过原 schema。将标题改成另一篇文档的标题时也会通过。

同版源码示例要求已核实的续答、提交时的审批记录和应用独立留存的可信文档快照。
示例检查批准及理由、工具和范围、文本和结构化两份结果、资源链接与最终标题和引用。
快照可信度由应用负责。该方法没有通用事实判定能力。新函数未加入独立包，原包和登记不变。
回退时保留已核实的原件和当前示例，或由应用逐项核对后再交付。

## 定向 L1 验证

[样本](cases.py)复用[工具续答与输入分页记录](../serve-tool-key-inputs-20261222/README.md)。
普通和 beta 分别覆盖按键查回与已知 ID 读取。视频按键路径使用原始事件流，GET 对照从流的完整终态派生。
项目资料路径使用真实 MCP 审批和函数结果，派生历史、内容错配与断线对照。
[单元样本](unit.json)在复核时与保留的项目原件逐字段比较。
[Python](client.py) 两种模式与 [Node](client.mjs) 合计十种客户端组合，每种各跑 75 个样本的普通与 beta 两种选择。

| 交付状态 | 组数 | 检查 |
|---|---:|---|
| 业务回答 | 360 | 项目标题、原文引用或视频审计的预期字段一致 |
| 业务不符 | 360 | 结构化提取成功，但标题、版本、嵌套副本、精确数值、资源链接或工具成功标记不符，拒绝交付 |
| 无答案 | 80 | 终态拒答或主助手过程拒答，不交付后续 JSON |
| 拒绝 | 580 | 包括原审批冲突、响应失败、未完成、截断、格式不符、缺回执及实际输入损坏 |
| 断线 | 80 | 最后一页丢失时不交付，未自动重读 |
| 排队 | 40 | 只保留轮询 ID |

[采集原件](observed.json.gz)共 740 次带键只查 POST、3,800 次 GET。逐次检查原正文、路由、键、beta 与分页游标。
均为内存传输，未联网、执行工具、启动模型或写入实际服务。读取文档快照仅用于本次证据比对。
最初的排队样本错误地假设首次通知已有工具输出，已在构造夹具时排除这一假设。首次全量采集前缺少一份已跟踪清单，补齐后才开始采集。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1346#pullrequestreview-6461550672)后用
四版 Python 的 `McpApprovalRequest` 和 `UserDict` 决定复核。
[原示例](before-sdk.json)的 64 组有效回答在输入核对后被误拒。修复后按显式字段读取，
这 64 组恢复，另 32 组审批冲突仍在发送前拒绝。上述 96 组已计入 1,500 组。
两端新增提案字段检查，5 项 Python 和 4 项 Node 单元均通过。

## 复核

在原提交的仓库根目录执行 `python3 -IB docs/evidence/serve-followup-structured-20261222/verify.py`
复查[变更回执](change-validation.json)对应的结果。额外传入 `--collect` 和
[六版 SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)可在项目独占租约内重新采集。
需要复核文档快照时，使用含两个历史提交的检出，运行 [records.py](records.py) 与保留文件比较。
离线检查已有记录无需访问远端。

```sh
mkdir -p .q4t-work
proof=docs/evidence/serve-followup-structured-20261222
python3 -IB "$proof/records.py" | cmp - "$proof/records.json"
```
