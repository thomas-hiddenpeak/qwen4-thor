# MCP 审批与调用结果

Responses 读取器把 MCP 审批决定与回执一一核对。输入含原提案时自动检查服务器、工具和参数原文。通过 `previous_response_id` 续接时，应用可把已核实的原提案单独传给读取器。缺少提案时只能核对可见决定与结果。拒绝执行、工具失败和结果未知分开处理。

## 使用方式

本机 [Python 和 Node 读取器](../../../tools/serve_responses/README.md#checking-an-mcp-approval-result)的独立包在
`build/serve-mcp-approval-correlation-20261216/q4t-chat-responses-handoff.tar.gz`，SHA-256 为 `87461997d35db85bba68c350c78e1f9e4d15fcbf3e65b13d1e67dd3d0508d631`。
这次保留了[上次回填校验](../serve-tool-item-metadata-20261216/README.md)，更新两个读取器和 Node 类型声明。可在本次合入的源码树上使用[同一打包命令](../serve-tool-history-handoff-20261216/README.md#如何接入)重建。
[文件核对](readback.json)覆盖当前独立包以及 rev790 已签封的两个角色。服务包和在机登记保持原样。

审批续接仍按原请求发送 `mcp_approval_response`。用 `mcp_approval_requests` 或 `mcpApprovalRequests` 在本地传入同一租户已核实的原提案列表，与本轮明确提交的决定一一对应。只在客户端使用，不能放进请求体。上一轮仅用 ID 引用且本地没有原提案时，客户端无法确认原工具和参数。

## 验收范围

本次只改客户端，采用 L1。按[原生准备逻辑](../../../src/server/responses_mcp_preparation.cpp)区分压缩历史与新审批。按[原生回执](../../../src/server/responses_mcp_state.cpp)比较服务器、工具、参数字符串和审批结果。允许同意后执行失败，拒绝后需要拒绝回执。保留原生 `mcp_approval_denied` 和既有客户端测试中的 `denied`。网络失败和结果未知都不能证明工具没有执行。

[项目查询存档](../serve-mcp-business-20261116/business.tar.gz)中的两份提案、同意和拒绝来自设备真实回包。读取旧提案后分别走 JSON、完整流、后缀、同 ID 补查或带调用开头的截断流。完整流和截断流由原始 JSON 构造，反例修改了请求或响应。传输使用 SDK 内存模拟，未新启模型、未联系外部服务。结果不能推断服务端曾越权执行。

| 检查 | 结果 |
|---|---|
| Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，Node 6.34.0、7.47.0 | 每个入口 79 例，共 790 次 |
| 240 次正常结果 | 前后均保留，含明确拒绝、合法执行失败、可见历史及上一轮提案 |
| 550 次异常副本 | 旧版拒绝 10 次，新版拒绝全部 550 次。80 次坏前缀没有查询结果，其他接续均检查方法顺序及游标 |
| 读取器合同 | Python 133 项和 Node 126 项通过。TypeScript 5.9.3 在两版 Node SDK 上均通过[正反用例](options.mts) |

初次测试保留原读取器对异常的漏检和缺少 Python 参数的错误。首版又误拦了[中断事件](../../../src/server/responses_mcp_output.cpp)。
两种语言的 edge 日志记录该失败。最终允许 `response.incomplete` 保存诊断信息，完成响应仍要求有效回执。
审批末尾参数事件与提案冲突时，在补查前拒绝。仅在接收者拥有相应提案时比对原文。

执行 `python3 -IB docs/evidence/serve-mcp-approval-correlation-20261216/verify.py` 复核[场景](scenarios.py)、原始结果及新旧判断。
[SDK 回放程序](replay.py)依次接收本机 SDK 路径清单、读取器目录、`before` 或 `after`、新的结果路径。
清单的 `node` 指向解释器，`sdks` 将 `python-版本号` 映射到 Python 解释器，将 `node-版本号` 映射到 openai 包目录。
`before` 使用上次独立包和原有选项，`after` 在隐藏历史场景传入原提案。完整业务回执与各类模拟结果分开保留。
