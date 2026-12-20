# 按原回包核对 Responses 用量与生成设置

[#1083](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1083) · A01、A07、A12 · L1 · [使用与回退](../../SDK_METHOD_COMPATIBILITY.md#恢复时核对用量和设置)

[当前独立包](readback.json) `fe9e334dc03122d6c946013a5aaf26773cc1a2c91d6ebe634cec067d895bf22a`
与[回退包](../serve-tool-followup-recovery-20261221/README.md) `a2a20fc08f50e839c411ba9e78be6e0bcbcd3eaa6b333a451d1d10faa16682f1` 各八文件。
只改 Python 与 Node 的 Responses 读取器。退回前一版或 rev794 随包版时，先按原文核对设置、标志、时间戳和计数。
保留操作键、原请求、响应 ID 和确认位置，避免误确认后继续派发或覆盖游标。

## 现象与合同

把同一份已存回答的 `background` 换成数字 1，或将输入计数改成字符串，部分 Python SDK 解码后仍能通过检查。
把上限 32 换成 `32.00000000000000001`，Python 和 Node 都可能在检查前舍入。
现在按[请求选项](../../../src/server/responses_plan.cpp)、[响应生成](../../../src/server/responses_output.cpp)
和[浮点输出](../../../src/server/output_schema.cpp)检查实际数字。令牌用量采用非负安全整数，仍须核对总量和明细上限。
温度、`top_p` 及时间戳保留普通十进制和服务双精度的 17 位有效数字表示。
例如 `0.69999999999999996` 可表示 0.7。另查舍入中点 2 的负 25 次方，原生取偶与 JavaScript 默认取向不同。
字段检查限定在 Responses 资源与流中的快照，不解释工具结果的文本。

## 六版对照

[样本](cases.py)从[普通 JSON](../serve-response-wire-20261220/README.md)和[流事件](../serve-sse-wire-20261220/README.md)取得成功回包。
每个 SDK 入口有 486 例，保留原件，分别变更终态字段、早期快照或同一采样设置的所有快照。
通过[Python 驱动](../serve-tool-wire-decimal-20261221/read.py)运行 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，
[Node 驱动](../serve-tool-wire-decimal-20261221/read.mjs)运行 6.34.0 和 7.47.0。
内存传输涵盖普通和 beta 的按键查回、按 ID 读取、单次取消、按键恢复流和按游标续流。
每次只发出一项操作，核对路径、原键、正文和游标。取消使用已完成回答，验证竞态中的结果读取。

| [新旧包 4,860 组](observed.json.gz) | 结果 |
|---|---|
| 合法 1,200 组 | 接受全部，最终文本为 42。旧包误拒 40 组 |
| 非法 3,660 组 | 全在读取时拒绝。旧包误接受 2,894 组，其中 586 组错误确认流式终态 |
| 模拟 Node 没有数值原文回调 | 另 972 组与正常分支逐项相同 |
| 续流确认 | 成功到 9。损坏的首个进度事件保留 0，终态损坏只到 1，不确认完成 |

[首轮包](first.json)仍有 [40 组误拒](first.json.gz)。Python 2.8.1 与 2.33.0 把 `cache_write_tokens: 0.0`
保留在 SDK 模型的扩展字段中。只在检查该扩展字段时按等值整数计算，保留响应本身，原始计数仍按十进制核对。
首次准备时工作区未展开前一版的摘要目录，补齐路径后重新取包并核对。

## 独立评审补验

[#1084 首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1084#pullrequestreview-6431906409)
发现精简进度快照省略 `object`、`created_at` 和 `output` 后绕过检查，另有原生审核用量的独立四个字段需要核对。
现在由读取入口区分 Responses 和其他写入回执。按实际出现的字段核对，保留审核与业务用量的独立合计及最多两次审核的上限。
[新增对照](review.py)采用[首审版](pre.json)与最终版，各 1,650 次，另查 330 次没有原文回调的 Node 读取。
[结果](review.json.gz)中 530 次正确接受、1,120 次正确拒绝，修正 188 次误接受（含 52 次错误确认终态）与 320 次误拒。
两条审核报告用构造的忙碌错误及零用量模拟，覆盖四个计数的等值、下溢和类型替换。

在仓库根目录运行 `python3 -IB docs/evidence/serve-response-envelope-values-20261221/verify.py`
[离线复核](verify.py)。[变更回执](change-validation.json)绑定来源、读取器、测试及采集记录。
重新采集要将回退包、首审包、最终包解开到独立工作目录下的 `old`、`pre` 和 `new`，依次传入 SDK 路径表和该工作目录。
路径表按脚本的版本名指向 Python 解释器或 Node 包。检查仅适用于恢复入口可读取原文的场景。
没有实网、模型、设备切换或性能测量。反例数量不代表线上发生率。
