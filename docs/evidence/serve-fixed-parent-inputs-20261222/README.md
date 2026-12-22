# 按固定父响应核对工具续答

[A07、A08、A12、Q01 · #1331](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1331)。
使用同一提交的 [Python](../../../tools/serve_responses/tool_input_recovery.py)
或 [Node](../../../tools/serve_responses/tool_input_recovery.mjs) 与两个读取器。
[操作手册](../../SDK_METHOD_COMPATIBILITY.md#从续答输入页确认实际回填)说明固定父和可变会话两种选择。

## 哪些记录决定本轮范围

[存储](../../../src/server/responses_state.cpp)对普通已完成的固定父响应先读其保留历史，再附加父输出和本轮输入。
[列表](../../../src/server/responses_api.cpp)按该响应的完整历史分页。
用续答 ID 读取时，固定父 ID 必须同时匹配提交前记录、原提交和实际回执。
不能混入另一会话，也不能另取同一父响应下其他分支已送达的结果。
父请求自身曾引用其他响应或会话时，核对它自己的继承来源。普通首轮没有继承历史。

## 原件和派生对照

[项目查询实机记录](../serve-mcp-mixed-resume-20261221/README.md)中批准和拒绝两组都有父请求及回应、
提交原文、按 ID 的回执与全部升序输入条目。
[采样代码](cases.py)从此前的[可变会话对照](../serve-confirmed-mcp-inputs-20261222/README.md)
还原固定父选择器，逐个对象与[原记录](../serve-mcp-mixed-resume-20261221/thor.json.gz)核对，
既用完整原页，也重分页。提交前快照是从已记录输入前缀派生的对照。应用仍须独立保存可信快照。
[媒体工具](../serve-confirmed-tool-inputs-20261222/README.md)来自不同业务，原选择器是可变会话，
这里是固定父响应的派生合同。没有实际重发审批或启动模型。

## L1 回放

沿用前两批 Python 同步、异步和 Node 的 SDK 驱动，两种选择器均覆盖普通和 beta。
[逐项记录](observed.json.gz)保留返回结果、实际查询路径与游标。错误时不交出回答，不发送补写或额外重试。

| 固定父场景 | 核对成功 | 拒绝交付 | 中断 | GET |
|---|---:|---:|---:|---:|
| 项目资料、审批和工具回填 | 200 | 560 | 40 | 1,240 |
| 视频、类型化版本号和调用归属 | 260 | 240 | 20 | 1,040 |

确认目标提案、执行状态和回答原文，视频结果须为版本 794、起始红色、结束蓝色。
错误父 ID、同父不同响应、错序、漏结果、无继承凭据、过期游标与错误分支结果都不能交付。
[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1334#pullrequestreview-6459845397)后对照连续三轮。
旧版在六版 SDK 中均误拒缺省、显式 null、按顺序排除与按名称筛选，还会误收两处同时漏 ID 的结果。
新增 200 项为派生对照。父轮的输入按该位置之前的挂起集合绑定，保留原请求。
唯一目标和显式对照可交付，歧义、先隐式后排除、错目标、无目标及调用方错配均在首次读取前拒绝。

另重采可变会话 1,280 项与 900 项，规范化记录与各自原归档逐字节相同。
本次使用内存传输，不验证新服务部署、实际权限或模型推理。

仓库根目录执行 `python3 -IB docs/evidence/serve-fixed-parent-inputs-20261222/verify.py`
可[复核记录](verify.py)。重新采集时在项目独占租约内追加[六版 SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
[检查回执](change-validation.json)绑定实际使用的文件。独立包和 rev794 未变。
回退时保留已保存的父子原件和最后确认位置，由应用逐项对账。
