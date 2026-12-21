# 查回同一 MCP 审批时核对已见的执行回执

2026-12-22 · [#1261](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1261) · A07、A11、A12、Q01 · L1 · [查回步骤](../../SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)

## 合同与交付

[原生审批处理](../../../src/server/responses_mcp_execution.cpp)在决定相同且已经结案时取出持久化结果。
[事件写端](../../../src/server/responses_mcp_output.cpp)要求调用 ID、服务标签、工具、参数原文和审批 ID 与原调用相同。
每次提交的决定条目可以使用各自的 ID 和理由。已有成功输出或错误不能随提交改变。

[独立包](readback.json)与同版主线源码的 Python 和 Node 读取器根据原输入、已解析的引用或继承历史核对。
只有已完成和已失败的执行记录能够约束原结果。对同一审批核对原调用 ID、目标、参数、执行状态和可见回执。
已有审批的调用 ID 也不能改绑到另一审批。未显示的结果不能补证。已知冲突时不交出终态，
不触发重新审批或执行。恢复要保留原始历史，按同一身份读取原响应。

回退到 `c1bc5a646b7c` 时，请应用自行比对上述记录。为在途任务保留签发游标的客户端。
没有改变服务端、存储、账户权限或 rev794。设备上仍按原限制将同步函数和需审批的 MCP 分轮使用。

## 局部复核

[用例](cases.py)取自[项目审批记录](../serve-mcp-approval-correlation-20261216/scenarios.py)中的实际批准与拒绝。
使用相同的公开结果构造先前已见记录、后续决定、流事件和受控冲突。没有执行外部审批或新推理。
[Python](client.py)和 [Node](client.mjs) 传输只接收一次 GET，核对原 ID、路径、查询、结果及最终游标。
每个入口 132 次读取。四版 Python 各同步和异步，两版 Node，普通和 beta 各占一半。

| 读取同一审批记录 | 次数 | [上版](old.json.gz) | [本版](new.json.gz) |
|---|---:|---|---|
| 同一结果、投影、未结案的旧片段、无关记录或旧式拒绝错误 | 540 | 成功读取 | 成功读取 |
| 已结案的调用 ID、目标、参数、状态、输出或错误冲突 | 540 | 误收 | 拒绝 |
| 整轮失败或中断，已返回的执行结果冲突 | 240 | 只报整轮状态 | 拒绝 |

冲突中 260 次 JSON 查回不写流式完成标记，260 次完整流保留创建位置 0，260 次续流保留原位置 5。
正常读取含拒绝执行的回执，读取成功不授予执行权限。
首次单元反例重复了历史条目 ID，先触发原有的本地历史校验。改用两个 ID 指向同一审批后，
Python 30 项和 Node 46 项定向用例通过，覆盖流中途修改输入、部分参数及不触发额外查回。

## 复核方式

在对应提交的仓库根执行 `python3 -IB docs/evidence/serve-mcp-prior-20261222/verify.py`。
[输入与产物摘要](change-validation.json)绑定两端读取器、用例、原生参照与[旧包清单](../serve-sdk-query-20261222/readback.json)。
重新采集时使用独立目录，把两份核验后的包放为 `old-q4t-chat-responses-handoff.tar.gz` 和
`new-q4t-chat-responses-handoff.tar.gz`，在其下分别解包至 `old/` 和 `new/`。
[采集器](collect.py)依次传入 SDK 路径表、独立目录、`old` 或 `new`、新结果文件。
SDK 表按 `python-版本` 和 `node-版本` 保存本机解释器或模块目录。
