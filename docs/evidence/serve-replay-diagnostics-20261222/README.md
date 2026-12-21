# 已存 Responses 诊断和工具输出重放

[主单 #1218](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1218) · [使用步骤](../../SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) · [新旧独立包](readback.json)

## 应用场景

应用已从事件尾部或断线回查拿到终态，准备按原 ID 另取完整事件。两次回包的状态同为 `failed`，
若第一次原因为服务错误，重放却报告提示无效，就不能根据后一份记录改写任务。
同理，达到生成上限与内容过滤会引起不同处置。用原请求、原游标和已保存的 `observed` 核对，
发现冲突后保留两份原件和原进度，不创建新响应或调用工具。

[原生服务](../../../src/server/responses_output.cpp)会把内部原因保存在公开错误的 `type`，
也可能在提示耗尽时给出空的截断详情。两端读取器核对 `error` 和 `incomplete_details`。
外层缺省与空值均表示无该项诊断。已提供对象内部的原始成员必须相符，包括明确给出的空值。
Python 在比较工具输出和诊断时合入模型扩展字段，并按 SDK 声明的别名读取字段。
这避免了将同一份结构化输出中的 `schema_` 和 JSON 中的 `schema` 误判为变化。
原回包如果已经丢失，不能用单次重放证明两次内容相同。这个检查也没有覆盖整个响应的所有属性。

## L1 证据

[输入](fixtures.py)取自[注册提示工具调用](../serve-prompts-business-20261110/background-replay.wire)、
[发行号查询](../serve-program-choice-20261216/http.json.gz)和[多代理记录](../serve-agent-probabilities-20261215/http.json.gz)。
失败、截断和冲突是从原文派生的对照。发行号 `792` 是原查询的结果。未重新运行模型或执行工具。
四版 Python 同步、异步和两版 Node 共十种入口，使用内存传输。每个入口有 20 个场景，
各自比较普通和 beta 请求、直接续流取得的终态和断线后 GET 查回的终态。
[Python](read.py) 和 [Node](read.mjs) 要求完整重放只发一次 GET，保留原选择器，不带起始序号，不覆盖原游标。

| 每个渠道共 800 组 | 合法结果保留 | 异常结果拒绝 | 误收 | 误拒 |
|---|---:|---:|---:|---:|
| [上一版](old.json.gz) | 340 | 32 | 368 | 60 |
| [首轮修正，尚未还原字段别名](alias.json.gz) | 368 | 400 | 0 | 32 |
| [当前版本](new.json.gz) | 400 | 400 | 0 | 0 |

[旧源码](old-source.json.gz)和[新源码](new-source.json.gz)与各自独立包的结果逐条一致。
中间失败记录来自开发源码。另用新包复跑[160 条已登记记录](indexed.json.gz)，
与[工具顺序原记录](../serve-stored-tool-order-20261221/indexed.json.gz)一致，未重复增加恢复矩阵计数。
[407 项 Python 和 396 项 Node 测试](tests.json.gz)覆盖原进度、重复读取及协议拒绝。
没有更换 rev794 客户端或改变检查点格式。

## 复核和回退

在本提交运行 `python3 -IB docs/evidence/serve-replay-diagnostics-20261222/verify.py`。
重新采集时，给 [package.py](package.py) 依次传入源提交、新目录、旧包路径和六版 SDK 路径表。
[run.py](run.py) 依次接收源目录、同一张 SDK 路径表和输出文件。按[独立包手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)验包。
新包 `04dee83f3d19`。退回 [`ebe6f191b535`](../serve-agent-output-owners-20261222/README.md) 时，
保留原签发包和客户执行记录，逐项比对错误对象、截断原因、工具参数原文及调用 ID，再决定能否采用结果。
