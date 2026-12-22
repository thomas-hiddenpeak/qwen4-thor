# 从可变会话的实际输入页核对审批和结果

[A07、A08、A12、Q01 · #1329](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1329)。
交付同版源码 [Python](../../../tools/serve_responses/tool_input_recovery.py) 和
[Node](../../../tools/serve_responses/tool_input_recovery.mjs)，用法见[操作手册](../../SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)。
原独立包和 rev794 均未更换。退回上一版时需独立核对整批原件、实际页、回执和服务目标。

## 业务与证据边界

[实机项目查询](../serve-mcp-mixed-resume-20261221/README.md)使用固定父响应。
两次真实提交分别先批准再回填发行号、先回填再拒绝。
[样本](cases.py)保留[原始记录](../serve-mcp-mixed-resume-20261221/thor.json.gz)
的升序条目、参数、决定与业务结果，核对原父 ID 后把选择器投影到可变会话。
仅审批和混合自定义结果复用[同批客户端样本](../serve-mcp-mixed-resume-20261221/cases.py)。
这些变体为内存传输对照。未实际发起新的审批、查询、模型启动或服务部署。

[会话历史](../../../src/server/responses_state.cpp)将先前条目与本轮输入合成固定历史。
[审批准备](../../../src/server/responses_mcp_preparation.cpp)按本轮输入选择审批工作，
[原始提案](../../../src/server/responses_mcp_state.cpp)由服务核对。
[输入列表](../../../src/server/conversation_state.cpp)沿用实际顺序，决定包含两个目标字段。
同一份决定只使用对应的审阅记录，审批不消耗函数的调用 ID。
查回客户端不授予执行权限。混合回填仍依赖具备原生修复的服务版本。

## L1 检查

[Python 同步和异步](client.py)各四版，[Node](client.mjs)两版。
普通与 beta 各 64 个场景，共 1,280 项、1,960 次 GET，零写入。
[逐项记录](observed.json.gz)包含读取路径、顺序和终态。每个成功项核对审批目标、执行结果状态、正文类型和实际内容。

| 结果 | 次数 | 涵盖场景 |
|---|---:|---|
| 审批与结果一致 | 320 | 批准和拒绝各 160，含仅审批、交错顺序、理由为空和缺省、读取中改动原件、已有引用与隐式调用 |
| 拒绝交付 | 920 | 变更提案、布尔决定、理由、目标别名、服务地址、函数结果、页内顺序，缺项或缺执行回执 |
| 断线 | 40 | 最后一页丢失，不续写、不自动重试，不返回已取得的部分内容 |

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1332#pullrequestreview-6459592970)
发现[缓存预热](../../../src/server/chat_generation.cpp)可以在没有执行审批的情况下完成。
首次按 40 个批准或拒绝的预热场景复现，均交出了无回执的空结果。
修订后逐个核实审批 ID 所属的终态 `mcp_call`。40 例均在响应 GET 后停止，不再查页。
普通预热读取保持原合同。

首次增加服务地址反例时，夹具预计查询两次。实际仅改原提交就会在回执核对处拒绝，少一次读取。
分别检查只改原提交及请求和回执同步改动两种反例，后者在读完输入页后仍须核对父轮目标。

共用读取逻辑另按原版六个 SDK 重放[既有 900 项](../serve-confirmed-tool-inputs-20261222/README.md)，
响应与路径的规范化 JSON 和原归档逐字节相同。[结果摘要](previous.json)用于核对重放范围。

仓库根目录运行 `python3 -IB docs/evidence/serve-confirmed-mcp-inputs-20261222/verify.py`
可[离线复核](verify.py)。重采时在同一项目租约内追加六版 SDK 路径表，格式见[上一批说明](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
[检查记录](change-validation.json)绑定所用的源码和产物。
