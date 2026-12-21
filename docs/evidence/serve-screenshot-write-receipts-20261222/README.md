# 会话追加查回计算机动作和截图

[主单 #1235](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1235) · A01、A07、A08、A12、Q01 · L1 · [SDK 手册](../../SDK_METHOD_COMPATIBILITY.md#会话追加查回与原结果)

使用同提交的完整源码或[八文件独立包](readback.json) `7e8b183700cb`。
[取包与复核](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)后，可通过 `stored_tool_items` 或 `storedToolItems` 传入同一租户留存的计算机动作及截图。
保留原完整路径、正文和键。查回只增加 `q4t_replay_only`，原件不加进请求。原请求本来包含的字段仍按原样发送。

## 查回能确认什么

- 显式截图要先有一个合法来源，再按追加时的选择检查回执。原件带地址、回执默认隐藏时，先按原文核对显式请求，再隐藏原件地址核对回执。显式请求和原件地址冲突在发送前拒绝。
- ID 引用按本次公开视图比较。原件已隐藏地址却要求显示时，不能补造原值。未选地址时允许只剩截图类型，实际隐藏的值无法从这份回执证明。文件 ID 在两种视图都要核对。
- 计算机动作可能是归档片段。查回保留原状态、调用标识、动作顺序、待确认与已确认项。只有条目 ID 时无法验证未提供的原文。查回不执行工具、获取媒体或授予动作权限。冲突时保留未决记录，勿重发追加。

## 原生与 SDK 验收

[本机驱动](native.py)使用[原生处理器](../serve-conversation-tool-receipts-20261218/probe.cpp)，新建私有对象目录。
[链接记录](native-link.json)的源码清单、静态库及引擎与[历史读取](../serve-history-screenshots-20261222/native-link.json)一致。
[原始记录](native.json.gz)含 16 组真实追加和按键原样查回。每组改变正文返回 409，换租户返回 404。
初始混合示例中的 `failed` 和 `created_by` 在显式提交时均被拒绝。保留两个单独的 400 反例，另覆盖动作缺 ID 和截图双来源。公开回包可表示的旧字段在回放里构造。

新单测在基线 `9bf8c85b7` 的两端均复现合法原件在发送前被拒。首次 Node 替身未实现带查询的私有 SDK 副本，第二次缺原始路径方法。补齐后 Python 38 项与 Node 16 项通过。[TypeScript 正反例](types.mts)使用 5.9.3 严格模式通过。

[用例](cases.py)和[验证程序](verify.py)直接加载两个经逐件核对的独立包。
沿用 [Python](../serve-reference-message-lookup-20261220/targets.py) 和 [Node](../serve-reference-message-lookup-20261220/targets.mjs) 内存传输。
Python 2.8.1、2.33.0、3.42.1、3.55.1 各走同步和异步，Node 6.34.0、7.47.0 各走一次。
[两版观察](observed.json.gz)均为 274 个场景、2,740 次操作，含发送前停止。每次发送核对路径、原键、正文、零重试计数和一次 POST。重定向策略沿用同一读取器的单测。

| 新增 87 个场景 | 回退包 `a63a965ba27d` | 本次 |
|---|---:|---:|
| 无须原件的合法结果 | 170 次接受 | 170 次接受 |
| 合法的留存原件 | 170 次拒绝 | 170 次接受 |
| 来源或字段错误 | 270 次误收 | 270 次拒绝 |
| 其他应拒绝情况 | 260 次拒绝 | 260 次拒绝 |

此前 1,870 次消息与工具组合结果和发送次数与[原始记录](../serve-reference-message-lookup-20261220/observed.json.gz)一致。

## 首审修正

[首审版](first.json) `1635dc1e5` 的共享检查函数新增了必填选择器，原有函数工具预检仍用单个参数调用，3 个测试方法共 7 个错误。恢复空选择器默认值后，三个方法和上表对照通过。

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1236#pullrequestreview-6446353114)另指出动作数值差异。
[原始 JSON 回放](coordinates.py)对直接追加和留存原件、单动作和批量拖动分别核对。包含两版 Node 的常规解析和不提供原始数字串时的回退解析。
[首版](first-coordinates.json.gz)和[修订版](final-coordinates.json.gz)各 336 次，单列于上表之外。修正 64 次小数或大整数被舍入后的误收、16 次 Node 对负零的误拒。
修订版放行 144 次数值等价结果，拒绝 192 次差异和类型错误。自定义传输若只返回已解析对象，无法检查解析时丢失的精度。

运行 `python3 -IB docs/evidence/serve-screenshot-write-receipts-20261222/verify.py` 离线复核。
回退至[上个独立包](../serve-replay-operation-20261222/README.md)后，需由应用自行比对动作、确认项与投影前后截图来源，原任务保留签发版本。未替换设备 rev794 或启动模型。
