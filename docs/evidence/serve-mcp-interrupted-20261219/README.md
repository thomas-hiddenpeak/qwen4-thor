# 整轮中断后核对 MCP 审批与工具结果

[#884](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/884) · Thor L1 · 2026-12-19 ·
[读取与处置](../../SDK_METHOD_COMPATIBILITY.md#整轮中断后的-mcp-对账)

在基线 `2f1e763bc01f11f385fe4473cbc6f243d08a8d05` 收到执行结果后，改写工具输出、审批 ID 或参数，或直接
删除该调用。成功终态拒绝这些变更，失败和截断终态仍接受。取消查回能识别丢失和身份错配，
仍会接受改写的输出。新增单元用例在旧读取器两端均复现了丢失回执和参数片段被改写。

## 为什么允许未完成的记录

[原生输出](../../../src/server/responses_mcp_output.cpp)允许参数尚未结束时直接关闭条目。
[生成失败](../../../src/server/responses_output.cpp)可能只发出错误终态。按 ID 查回时，
[存储层](../../../src/server/responses_state.cpp)可从[调用台账](../../../src/server/responses_mcp_state.cpp)
核对未决执行，保留既有事件前缀。因而只约束已经看到的区间和实际可见的决定。未看到工具时，
失败记录可只含诊断。已看到部分参数时，查回结果可以更完整。已看到结束条目时，结果与错误须匹配。

## 六版 SDK 对照

[核验程序](verify.py)复用[脱敏构造器](../serve-mcp-approval-correlation-20261216/scenarios.py)
和[项目查询业务记录](../serve-mcp-business-20261116/business.tar.gz)里的真实提案、审批、拒绝和结果。
原始请求中的授权、请求头、目标及隧道由构造器移除。事件边界、响应失败、取消、截断、直接调用、
结果未知和篡改均为离线构造。未联系原服务或 MCP 服务器。

每个包各读 132 例。Python 2.8.1、2.33.0、3.42.1、3.55.1 分同步和异步，Node 6.34.0、7.47.0
各一组。复用[Python](../serve-interrupted-call-20261219/read.py)与[Node](../serve-interrupted-call-20261219/read.mjs)
内存传输，逐项核对 URL、游标、读取顺序和可交给客户端执行的工具列表。
[逐项结果](observation.json.gz)中每包各 1,320 次流读取及 700 次按同一 ID 补查，无执行请求。

| 对照 | 组数 | 结论 |
|---|---:|---|
| 同意、拒批、尚未执行、目录中断、合法片段和后续查回等 | 280 | 保留原状态，未交出工具 |
| 换结果、改写错误或参数、重复审批回执、篡改目录和提案等 | 880 | 由旧包误收改为拒绝 |
| 取消查回时丢失条目、改写 ID、审批归属或参数 | 160 | 保持拒绝 |

[首轮只读评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/885#pullrequestreview-6423591839)
发现中断时未声明的程序也会影响审批核对，提案与消息还可使用同一 ID。另核对了原生拒批必须带审批 ID。
新增程序样本起初没有同步工具选择的回显，触发了已有工具选择检查。对齐请求和回显后，
[首轮候选](first-candidate.json.gz) `cc3ba295828e` 在扩充范围内误收 190 组。
修复后拒绝未声明、无效或重新开启的程序，限制子调用的调用方和必需审批，统一检查重复 ID 与无来源的拒批。
保留可见程序提出更严格的审批、正常程序调用和只见审批 ID 的查回。其他 1,130 组判断不变。
本轮验证可见声明，隐藏的程序状态和历史授权仍由服务端核实。

## 复核和回退

[八文件独立包](readback.json) `cff82ac361cb` 只更新两份 Responses 读取器。
如需重新采集，先把[前一包](../serve-failed-messages-20261219/readback.json)和当前包按原结构解到
`$WORK/old` 和 `$WORK/new`。按[六版 SDK 键名](../serve-responses-progress-20261219/verify.py)
配置本机解释器及 Node 包目录的 JSON 文件，由 `SDK_PATHS` 指向。只核对已有记录用第一条 Python 命令。

```sh
d=docs/evidence/serve-mcp-interrupted-20261219
python3 -IB "$d/verify.py"
python3 -IB "$d/verify.py" --sdk "$SDK_PATHS" --directory "$WORK" --output "$WORK/replay.json"
```

回退时按[取包说明](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)指定
`--source-commit 2f1e763bc01f11f385fe4473cbc6f243d08a8d05`，核对旧包 `b0ac63a4f440`。
人工核对原提案、事件和执行台账，结果未知时不要重发。未改变服务存储、执行和设备登记。
