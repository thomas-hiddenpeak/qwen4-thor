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
- [本版](final.json.gz)的 148 组共 5,920 次。480 次交付原文档标题及引文，960 次在被改动的目录或审批页拒绝，4,480 次在发送前拒绝。
  反例包括目标改变或缺失、允许列表和调用者不符、混入凭据字段、覆盖损坏的原件、错用旧目录、未完成的搜索和决定不符。
  共 7,200 次 GET、480 次仅查回 POST。每次核对请求路径、查询参数和选择头。
- 本机定向回归 Python 226 项、Node 237 项。另复核[分段搜索](../serve-split-search-20261223/README.md)3,960 次。
  首次夹具误把 SSE 字符串当成 JSON 对象，改从提交原件提取公开字段。前一组回归所需的稀疏检出文件已从原提交补全。
- 运行 `python3 -IB docs/evidence/serve-prompt-mcp-tools-20261223/verify.py` 核对用例摘要和结果。
  在项目独占租约内追加 [SDK 路径表](../serve-prompt-references-20261223/README.md)可重新回放。

[单轮包](../serve-prompt-mcp-tools-reader-20261223/README.md) · [续答包](../serve-prompt-mcp-tools-package-20261223/README.md) · [含项目查询的独立包](../serve-prompt-mcp-tools-title-20261223/README.md)
