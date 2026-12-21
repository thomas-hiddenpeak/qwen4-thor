# HTTP 200 后的 Responses 流内错误

[#1141](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1141) · 2026-12-21 · A07、A12、Q01 · L1

[按异常处理](../../SDK_METHOD_COMPATIBILITY.md#responses-流内错误与失败终态) · [528 行结果表](matrix.csv) · [交接包](readback.json) · [变更回执](change-validation.json)

## 业务边界

已知 ID 时用原请求与游标进行一次 GET。只知道操作键时，先核实服务声明支持创建回执，
用原键和原请求发送一次 `q4t_replay_only` 查询。两者只读取已有操作。缺少可信 ID 或原始操作记录时保留未决状态。

读取器在 SDK 解析恢复流之前核对 `error`。消息必须是字符串，代码和参数可以省略、为空值或为字符串。
错误不能同时另附相冲突的嵌套诊断。保留没有类型字段的旧式嵌套 SDK 错误。
[订阅者故障](../../../src/server/responses_api.cpp)可沿用已发出的最后序号，
[生成时的错误](../../../src/server/responses_output.cpp)可以使用下一个序号。二者都不推进可恢复位置。
只传入已解析事件的调用无法复查字节或还原 SDK 此前的转型。

[已归档的写入未确认事件](../serve-reconciliation-business-20261109/reconciliation-business-01/fault.wire)为第 16 号。
旧式无请求读取停在 15。传入原请求后，未核实的文本前缀仍待终态比对，已确认的游标停在 1。
用实际游标续读。不要从错误序号推算起点。协议异常只可沿用已核实的响应 ID，不从损坏的首帧或消息文本获取操作权限。

## 观察结果

[前版](before.json.gz)和[本版](after.json.gz)分别读取同一套输入。
四版 Python 各有同步、异步入口，另有两版 Node。每个入口在普通和 beta 下各核对 44 项。
[结果表](matrix.csv)合并相同版号的同步与异步行，逐项确认两者一致。
每版 660 次 GET、220 次带原键和只查标记的查询，均为内存传输，一次调用只发送一次并释放传输。
表中游标留空表示没有已确认位置，按键查询没有外部游标。工具列仅统计可交给业务的候选，未执行真实工具。

| 本版判定 | 组数 | 对照 |
|---|---:|---|
| 畸形诊断 | 340 | 原来 234 组按流错误、70 组按 SDK 错误处理，另 36 组已报协议异常，现统一在转换前拒绝 |
| 有效流内和旧式 SDK 错误 | 260 | 异常类别及诊断保持，含真实未确认消息、首帧错误、相同序号、下一序号和迟到错误 |
| 缺帧或结束异常等原有拒绝 | 80 | 空终态、断帧、结束标记后数据与旧投影分别保留 |
| 底层中断 | 60 | 原异常或 SDK 包装后的原始原因保持，终态后连接中断也不交付 |
| 失败终态、长度截断 | 60、20 | 保留失败原因和不完整参数，可派工具为零 |
| 完成终态 | 60 | 仅此组返回一个已核对的项目查询调用 |

按键查询的畸形诊断中，80 组保留此前核实的 ID，20 组在首帧失败且无可信 ID。
另用[既有事件集](../serve-sse-wire-20261220/README.md)核对[1,160 组](repeat.json.gz)。前后两包结果完全相同。
首次与历史记录直接比较出现 28 处结束差异，按[既有检查](../serve-response-stream-end-20261221/verify.py)核对为以前已交付的 EOF 检查，保留该要求。

## 来源与回退

[输入程序](cases.py)按归档摘要读取原生的工具、输出截断和写入未确认流及其请求。
原录制的错误来自普通请求。两种选择器的 GET、只查、断点、错误注入、缺帧和断线均为离线对照，不能登记为新的实机行为。
旧 CPU 失败原文的 `store` 为假，将其单改为真仍缺少存储型工具预算字段，保留该拒绝。
首个原生探针只做请求信封解析，[输出](missing-tools.wire.gz)缺少工具目录，被拒绝。
[修正的探针](probe.cpp)按 [输入](failure.request.json) 进行请求解析与生成准备，传入实际初始声明及默认选择。
用当前原生输出器在参数仅有左花括号时触发取消，生成[五帧失败流](failure.wire.gz)。
在 Thor 主机复用 `q4t_contract_probe` 编译和链接选项、已核对的 [14 个库](host-link.json)，开启警告即错误。
未启动监听、模型或实际写入，未重新评估设备和服务端故障能力。

独立包 `2b6fccb77ff96e9f2d725be60fd3911cd6f598cc0c2bda157f54daa9fcef6272` 仅改变 Python 和 Node 两个读取器。
回退到 `3c96a0e1853d0dd6ac989d67a879c7137085bb299001d1cd55c5b8399e19fa56` 后，应用先比对原始事件和原 ID，再按错误码决定处理。
两包检查点格式相同。保留原任务的签发包、原键和执行台账，不清空游标重发。

## 首轮评审与补验

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1142#pullrequestreview-6434592714)在
`e293a7840` 发现无事件名和 `message` 帧内的嵌套错误仍会被 SDK 接管，损坏的首帧也可能给协议异常附上错误 ID。
保留[首轮包记录](first-readback.json)和[原判定](review-first.json.gz)。该包未交付。
修正后，嵌套错误须独立且字段有效。按键查回只沿用调用方给定的 ID 或已提交进度验证的 ID。

[补验](review-after.json.gz)覆盖 15 种输入、三种入口、两个选择器及十种 SDK 执行方式，共 900 对。
300 组冲突或损坏的嵌套错误改为协议拒绝。100 组移除坏首帧中的未验证 ID，80 组已知 ID 的拒绝提前至身份检查。
120 组合法嵌套错误和 300 组其他对照保持一致。原 880 组和 1,160 组回归结果与首轮一致。
运行 [run.py](run.py) 时输出文件名以 `review-` 开头即可选择补验。使用首轮与本次解包目录分别对照。

## 迟到的流内错误

[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1142#pullrequestreview-6434629596)发现
首个事件直接给出终态，随后收到有效的流内错误时，[第二版](second-readback.json)仍会在
`ResponseStreamError` 上带出终态里的未确认 ID。此版也未交付。
[修正前](late-first.json.gz)和[修正后](late-after.json.gz)各 120 组。36 组去掉该 ID，
其余 84 组保持不变。原异常类型、诊断、事件与调用方已知的 ID 均保留。
Node 7.47.0 的原生 `APIError` 未增加字段。用 `42fd75dda` 和本版解包目录分别运行
[run.py](run.py)，输出文件名以 `late-` 开头即可选择此组。

## 从仓库根复核

```sh
d=docs/evidence/serve-response-stream-errors-20261221
python3 -IB "$d/verify.py"
```

重放时 `$old`、`$new` 为按[客户端手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对后的两包解压目录。
`$sdk` 为六版 SDK 的 JSON 映射，键见 [SDK 来源](../serve-responses-event-coverage-20261209/sources.json)，值为对应 Python 解释器或 Node 的 openai 包目录。

```sh
out=.q4t-work/stream-diagnostics
mkdir -p "$out"
python3 -IB "$d/run.py" "$old" "$sdk" "$out/before.json"
python3 -IB "$d/run.py" "$new" "$sdk" "$out/after.json"
python3 -IB "$d/repeat.py" "$old" "$sdk" "$out/control.json"
python3 -IB "$d/repeat.py" "$new" "$sdk" "$out/repeat.json"
cmp "$out/control.json" "$out/repeat.json"
for name in before after repeat
do
  gzip -dc "$d/$name.json.gz" | cmp - "$out/$name.json"
done
```
