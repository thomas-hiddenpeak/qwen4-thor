# 普通请求的工具选择与恢复

[使用说明](../../SDK_METHOD_COMPATIBILITY.md#核对原请求的工具选择) · [#1444](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1444) · [续答包](../serve-tool-choice-recovery-package-20261223/README.md) · [项目标题包](../serve-tool-choice-recovery-title-20261223/README.md)

[场景](cases.py)沿用[项目资料记录](../serve-verified-project-title-20261223/README.md)，父轮直接提交已渲染的用户消息，续答直接提交工具结果和审批。两轮均不使用注册模板。
[Python](client.py) 和 [Node](client.mjs) 驱动核对原件、声明、选择和输入页，按 ID 查回、按原键只读重放及续读。
续读的冲突样本使用原本合法的父轮签发断点，再传入更改过选择的父轮和对应回显。不能从回显或新版本获取调用资格。
每个场景跑四版 Python SDK 的同步和异步入口、两版 Node SDK，每个入口覆盖普通、beta、命名多代理选择及二者同时启用。

[修复前](before.json.gz) 和 [修复后](after.json.gz) 各 6,120 项。
旧版交付了 3,760 项错误选择，另有 240 项父轮已拒绝。新版 4,000 项全部在访问前拒绝。
合法 2,120 项的交付结果、原键和传输路径不变，逐项核对 9,760 次 GET、840 次 POST。
覆盖同名歧义、别名重复、程序专用声明、延迟加载、MCP 服务器与具体名称重合、参数越界和服务内搜索等。
对照依据为 `responses_input.cpp`、`responses_mcp_binding.cpp`、`responses_program_plan.cpp`、`responses_web_search.cpp` 和 `output_constraints.cpp`。私有 MCP 目录的实际可用性仍由服务判断。

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1447#pullrequestreview-6474972713)后两端另查 MCP 整组选择、空公开名单、256 与 257 字节的名称和标签。没有继承目录时，成功完成仍须满足本轮明确的必选要求。
两端单元另查取消、续读、已有进度、缺少前文与补齐历史、无调用的终态、拒答及合法托管回执。
旧程序测试把含 `allowed_callers` 的完整声明作为选择项，保留该输入作反例并用合法选择继续验证应用调用。
首次回归发现 Python 未声明程序时对空值做整数转换，已改为按是否启用判断。

```sh
python3 -IB docs/evidence/serve-tool-choice-recovery-20261223/verify.py
```

复跑传输时在项目独占租约内为上面命令追加 SDK 路径表。
使用内存模拟传输，没有访问私有服务器、执行应用工具或更改模型和设备。旧断点保留签发包和完整原件。
