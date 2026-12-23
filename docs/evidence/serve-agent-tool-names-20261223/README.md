# 代理操作与工具名称

[用法](../../SDK_METHOD_COMPATIBILITY.md#核对代理操作与工具重名) · [#1442](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1442) · [续答包](../serve-agent-tool-names-package-20261223/README.md) · [项目标题包](../serve-agent-tool-names-title-20261223/README.md)

`responses_plan.cpp` 在多代理启用时使用 `ResponsesAgentTree::ActionName` 检查每个归一化的 function。
`responses_input.cpp` 为命名空间重新命名，并移除程序专用函数。
`responses_tool_catalog_history.cpp` 按顺序应用声明替换与已完成的工具搜索。
普通 Responses 保留六个精确名称。服务还会在托管会话和 ChatKit 中检查两个生命周期操作。
读取器只使用本地可见的配置和历史，不从新响应补齐原请求。

[场景](cases.py)沿用[项目标题](../serve-verified-project-title-20261223/README.md)和[六版 SDK 驱动](../serve-prompt-catalog-tools-20261223/README.md)。
[旧版](before.json.gz)与[修复后](after.json.gz)各有 3,120 项，覆盖父轮、续答、直接声明、注册模板、追加与覆盖、搜索完成与未完成、按 ID、原键和合法断点。
保留 1,880 项合法交付的路径、参数、命名选择和结果，逐条比对 12,460 次 GET 和 700 次原键 POST。
旧版误交付的 720 项冲突在修复后均在访问前拒绝，另外 520 项仍因缺少选择而拒绝。
双端单元另查六个操作、会话专有名称、取消、读取前和事件中的工具冲突以及断点不前移。

```sh
python3 -IB docs/evidence/serve-agent-tool-names-20261223/verify.py
```

复跑时在项目独占租约内为最后一条命令追加 SDK 路径表。
这是内存模拟传输。没有执行应用工具、启动代理、修改设备登记或测试新的托管会话。
回退保存原断点签发包，遇到重名时保留新版和原件。
