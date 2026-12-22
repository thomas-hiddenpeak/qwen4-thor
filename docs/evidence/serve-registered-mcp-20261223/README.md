# 项目资料查询中的注册 MCP 历史

[#1399](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1399) · [应用步骤](../../SDK_METHOD_COMPATIBILITY.md#区分注册提示中的历史与本轮审批) · [L1 回执](change-validation.json)

Python 和 Node 过去在调用 SDK 之前就拒绝含 MCP 历史的模板。
两个读取器现在保留目录、提案、决定、终态与失败信息，按条目、调用目标、参数和页序核对。

## 原生边界

* [注册](../../../src/server/prompt_template.cpp)不允许保存请求凭据。模板登记不能证明调用有效。
  [原件核对](../../../src/server/responses_mcp_state.cpp)与[执行](../../../src/server/responses_mcp_execution.cpp)由服务负责。
* [准备](../../../src/server/responses_mcp_preparation.cpp)仅从本轮最后一个有效压缩条目之后收集决定。
  单轮读回在模板中发现会生效的决定时，要核对独立留存的提案。父轮与续答的本地提案分开。
  续答助手按原始工具提交核实本轮决定，模板额外引入的决定不在这份提交中。
* [输入投影](../../../src/server/responses_input.cpp)将已完成和失败的 MCP 调用 ID 与客户端调用 ID 放在同一集合中。
  同步结果仍待回填时，用户决定之后不能再插入新的调用。另核对[压缩前的旧式错误与原件](../../../src/server/responses_state.cpp)。

* 新登记的错误字段在[形状检查](../../../src/server/contracts/openai_item_types_v1.json)时只接受对象或空值。
  [旧 SDK 读回](../../../src/server/responses_output.cpp)可能把对象编码为字符串。读取器只在本地历史原件与读回页中还原，
  核对重复键、数值、输出与错误的可见部分。显式空值仍须匹配。

## 验证

[场景](cases.py)沿用[资料查询](../serve-verified-project-title-20261223/README.md)的原审批、文档与查询结果。
既有目录、调用和压缩条目被重新组合。部分标识、失败和审批是构造的，未向服务提交这些组合。
压缩封装只检查客户端可见的字段，未用原密文证明合成历史的真实性。

* 主线 `43666135368a` 的[原例](before.json.gz)共 30 组、1,200 次，均提前拒绝。
  首次准备旧版回放时相对路径定位不到客户端，改为独立目录的绝对路径后再采集。
* 开发中发现，使用 `previous_response_id` 且没有当轮决定时，早期候选仍接受了之前的审批回执。
  [修正前](before-guard.txt)和[修正后](after-guard.txt)按 Python、Node 顺序记录原条目与引用的对照。
  读取器测试中的 `registered_mcp_requires_current_approval_across_history` 和对应的 Node 测试保留反例。
* [首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1402#pullrequestreview-6469438035)后，
  两种语言都复现了空模板误认旧决定。Python 还复现了压缩前提案冲突漏检，两端均复现了部分失败记录被拒。
  `registered_mcp_checks_fragments_and_partial_errors` 和 Node 对应用例保留了失败条件与对照。
  [原 117 组结果](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/4b832141e0588d3f8b5338a0ff8000df0fc22fa0/docs/evidence/serve-registered-mcp-20261223/final.json.gz)中的字符串新登记用例不符合原生输入。
  现将其作为反例，另以 HTTP 503、改写为 502、重复键和提案不符等覆盖实际读回路径。
* [复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1402#pullrequestreview-6469535858)指出，
  有实际结果却省略状态时，模板与继承记录仍须保留 MCP 调用 ID。
  `registered_mcp_binds_cursor_and_call_ids_before_io` 与对应 Node 测试覆盖正反顺序和继承。
  两端各有六次进入模拟客户端，修复后均在本地拒绝，实际取消请求为零。
* [Python](client.py) 与 [Node](client.mjs) 使用六版 SDK 进程内模拟传输。
  [最终结果](final.json.gz)共 147 组、5,880 次。正确交付标题与引用 2,880 次，发送前拒绝 2,240 次，在冲突页拒绝 760 次。
  覆盖按 ID、原键只查、从断点续读、beta 和多代理标记。另通过 Python 122 项、Node 158 项针对性检查。

```sh
python3 -IB docs/evidence/serve-registered-mcp-20261223/verify.py
```

需要复跑 SDK 时，在项目独占租约内给上述命令追加[路径表](../serve-prompt-references-20261223/README.md)。
分别核验[单轮](../serve-registered-mcp-reader-20261223/README.md)、[续答](../serve-registered-mcp-package-20261223/README.md)和[项目标题](../serve-mcp-project-title-20261223/README.md)。
未启动模型、调用实际 MCP 工具、发送审批或改动设备登记。
