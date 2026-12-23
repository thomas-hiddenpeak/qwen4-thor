# 从注册提示恢复带审批的项目查询

[#1412](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1412) · [操作说明](../../SDK_METHOD_COMPATIBILITY.md#核对注册提示中的-mcp-目录) · [L1 回执](change-validation.json)

[登记](../../../src/server/prompt_template.cpp)核对[公开 MCP 声明](../../../src/server/responses_mcp.cpp)。
[历史目录](../../../src/server/responses_tool_catalog_history.cpp)按声明生效的先后顺序更新同名服务器。
[审批准备](../../../src/server/responses_mcp_preparation.cpp)保留原有权限边界。
原工具续答客户端按函数名检查声明，误拒只含服务器标签的 MCP。
首次修复后，后续模板的工具默认值在末页审批检查时仍丢失。
两端现在在读取前和末页用同一份公开声明与独立审批原件核对，保持重放正文和断点原样。

[用例](cases.py)基于[项目资料原记录](../serve-verified-project-title-20261223/README.md)派生。
分别把 MCP 放在父模板、后续模板、两次同标签的开发者声明和已保存的搜索结果里。
审批提案、明确决定、函数结果、标题及引文仍来自既有记录。搜索调用、结果原件和输入页保持原有位置。
使用六版 SDK 模拟传输，覆盖同步、异步、标准、beta、多代理选择头、按 ID 读取、仅按键查回和从断点续读。
不连接外部服务器，不重放工具，不加载模型，设备仍用 rev794。

- [前版](before.json.gz)取自 `e37a8dfaef17f61c37995ad54710d4ad527a2f7e`。八种有效组合的 320 次调用均在发送前被拒。
- [本版](final.json.gz)的 184 组共 7,360 次。1,360 次交付原文档标题及引文，960 次在被改动的目录或审批页拒绝，5,040 次在发送前拒绝。
  反例包括目标改变或缺失、允许列表和调用者不符、混入凭据字段、覆盖损坏的原件、错用旧目录、未完成的搜索和决定不符。
  共 12,840 次 GET、920 次仅查回 POST。每次核对请求路径、查询参数和选择头。
- 本机定向回归 Python 230 项、Node 241 项。另复核[分段搜索](../serve-split-search-20261223/README.md)3,960 次。
  首次夹具误把 SSE 字符串当成 JSON 对象，改从提交原件提取公开字段。前一组回归所需的稀疏检出文件已从原提交补全。
- 运行 `python3 -IB docs/evidence/serve-prompt-mcp-tools-20261223/verify.py` 核对用例摘要和结果。
  在项目独占租约内追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)可重新回放。

[单轮包](../serve-prompt-mcp-tools-reader-20261223/README.md) · [续答包](../serve-prompt-mcp-tools-package-20261223/README.md) · [含项目查询的独立包](../serve-prompt-mcp-tools-title-20261223/README.md)

## 首轮复查与修正

[首轮提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/ca25c62f02ca2de6f808f56e81bef618346daf78)的后续模板样本曾保留父轮非空凭据，
却模拟了无凭据的首次批准成功。[原生首次批准](../../../src/server/responses_mcp_execution.cpp)会要求重新提交凭据。
那一轮的统计不再作为验收依据。现有公开样本双轮均无需凭据，实时覆盖样本另用脱敏标记核实原始正文。
旧读取器的对照也已用新输入重新采集。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1416#pullrequestreview-6471201767)后用正确场景采集了[修复前对照](first-review.json.gz)。
六版 SDK 的 20 组共 800 次中，有 240 次误拒和 160 次错误交付。覆盖原始选择器冲突、空占位、已替换的默认名单和
有完整空会话快照时的新审批。修复后还检查双端超限定义、无审批的直接调用、只提交审批的后续模板及不可带私有字段的历史原件。
服务端仍负责判定是否需要重新提供真实凭据。客户端不会由历史推导可用的凭据或替代服务端做首次批准。

## 再次复查与修正

[第二轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1416#pullrequestreview-6471302423)发现，有继承记录时客户端仍可能接受未启用的延迟目录。
[第二轮对照](second-review.json.gz)取自 `62a3dbcba09d987b5e4a01cceb10799fef996a8f`。
按 ID 或仅按键查回的 80 次错误交付均改为发送前拒绝，其余 7,280 次的结果和请求序列均未变。
另用两端单测核对无目录直调、沿用历史目录时要求审批及原审批更严格的情况。
登记原件与展开引用的历史均检查累计启用次数和生效工具数，分别覆盖 128、129、同名替换和延迟启用。

## 搜索配置与引用字节复查

[第三轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1416#pullrequestreview-6471381169)的两组差异，Python 和 Node 均已复现。
原来会把独立搜索配置计入展开声明数，误拒 127 个命名空间函数加一个延迟 MCP 的登记。
现按[原生目录](../../../src/server/responses_tool_search.cpp)分别核对顶层、展开声明和生效工具。
引用展开后也核对每组原件和生效目录的 2 MiB 上限，以及所有追加和已完成搜索结果的 8 MiB 累计上限。
同标签替换只在当前目录扣除旧值。两端都用多字节字符检查，2 MiB 生效目录和 8 MiB 累计分别在等于上限时通过，多 1 字节即拒绝。
回放输入与预期沿用第二轮修复结果，独立包重新逐项比对。

## 规划顺序复查

[第四轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1416#pullrequestreview-6471439134)的三项边界已在双端逐次复现。
初始搜索省略 `execution` 时，活动目录按默认 `server` 计算。后续追加的搜索按原定义计算。
不完整搜索先检查本组 128 项展开上限，随后跳过启用和累计。实时 MCP 先分离凭据字段，
按公开组检查 2 MiB。原登记 256 KiB 仍按原件，实时请求和保存的公开回显均不改写。
两端覆盖初始与追加搜索的等值及多 1 字节、未完成结果的 128 与 129 项、空占位和延迟声明。
