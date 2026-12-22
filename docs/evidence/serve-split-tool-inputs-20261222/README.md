# 先确认同轮写入，再读取异步补交

[A07、A08、A12、Q01 · #1333](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1333)。
见[客户端步骤](../../SDK_METHOD_COMPATIBILITY.md#核对同一轮早先追加的工具结果)。
使用完整同版源码的 [Python](../../../tools/serve_responses/tool_input_recovery.py)
或 [Node](../../../tools/serve_responses/tool_input_recovery.mjs)，以及两个基础读取器。

## 为什么需要三份记录

1. 业务账目保存工具结果、调用 ID 顺序和实际提交。只有 ID 不能证明服务收到的内容。
2. [会话追加](../../../src/server/conversation_state.cpp)按原顺序返回本批条目，
   [绑定函数](../../../src/server/tool_result_contracts.cpp)在原位置匹配调用。
   需要独立核实的整页回执，含首末 ID 和已确认的会话来源。只读助手不能鉴定回执来源。
3. [存储的续答输入](../../../src/server/responses_state.cpp)须与原父响应、早先各批和本次提交一致。
   会话回执隐藏自定义结果的状态。核对它之后，再检查输入列表中的完整状态。
   不使用读取时的最新会话尾部推断写入边界。

## L1 证据与限制

[样本](cases.py)来自先前[视频与版本查询](../serve-confirmed-tool-inputs-20261222/README.md)
及[批准和拒绝](../serve-confirmed-mcp-inputs-20261222/README.md)。
保留实际文件标识、版本值及回答，按会话接口派生较早的写入和回执。
视频例将一个调用及其声明改为异步，变体含两次追加、同批逆序、自定义工具、隐式绑定与页边界。
审批例把函数结果移到早先一批，最后只提交独立审阅的批准或拒绝，仍要求匹配的执行回执。
这些分批是合同对照，没有新的实机写入。原生[异步与同步约束](../../../tests/server_responses_async_test.cpp)
仍要求续答时提供同步结果。

每种 [Python](client.py) 同步、异步与 [Node](client.mjs) 组合均跑普通与 beta，
核对实际路径、游标、停读位置、结构化 794 和视频首红末蓝，或审批目标、状态与原回答。
六版 SDK 十种方式共 1,060 项，含 280 个有效回答、680 个拒绝和 100 个断线，合计 1,880 次内存 GET。
[逐项记录](observed.json.gz)覆盖回执缺失、异主、重复、改值、隐式歧义、夹入消息、跨分支和掉页等情况。
[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1336#pullrequestreview-6460057480)后收紧两端的拒绝判定。
仅缺失自定义结果状态的反例允许历史读取器明确的 `Unexpected history item`。变更条目 ID 时同时保持游标有效。
另重采[固定父](../serve-fixed-parent-inputs-20261222/README.md)及两批会话共 3,500 项，结果和读取路径与原档一致。

仓库根目录运行 `python3 -IB docs/evidence/serve-split-tool-inputs-20261222/verify.py` 复核。
[采集程序](verify.py)在项目独占租约内另接收[六版 SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
[变更回执](change-validation.json)列出文件身份。服务、登记和独立包均未变。

本次沿用首批包含同轮全部同步结果的组装约束。保留两个同步调用并只先写入视频结果时，
组装器会在第一批报 `Missing synchronous tool result`。
[同步分批](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1335)单列核对。
退回原助手时保留独立回执、原请求和完整输入页，逐批人工核实，不能重发。
