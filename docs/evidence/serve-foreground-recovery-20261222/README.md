# 前台断流回调和原请求的操作设置

[#1276](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1276) · A01、A07、A08、A12、Q01 · L1。
基线 `b0dc9ff944374d9d865fd4ec8d69cdc223101877`。此次仅更新 Python 和 Node 的 Responses 客户端，未修改设备、服务端或持久格式。

## 适用入口

从[独立包](readback.json) `a777b8900ab1` 起，给 `read_response_terminal`、异步版本或 `readResponseTerminal`
传原始流式创建体和同 ID 查回回调。原请求有 `stream: true` 和 `input`、非空 `prompt` 或显式后台标志 `background: true` 时，
读取器在迭代前记录原操作和适用的默认值。前台请求不能收到排队中的响应。
工具选择和并行约束允许来自注册提示，回显不能自行授权调用。精简通知可省略字段，已出现的字段仍须一致。
仅传部分选项无法确认省略字段。回调只在无终态且流正常结束、有响应 ID 时调用一次。
冲突后保留最后确认的游标，核对原请求、历史和响应，避免重发业务。

按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)取得并核验。退回
[`a62a40f406e2`](../serve-raw-probabilities-20261222/README.md) 时，同 ID 查回或续流使用专用助手，
继续原任务请保留签发包。Python 回调返回已解析对象时无法证明原始数字，原始包装的直接接入由
[#1278](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1278) 跟进。

## 验证

以已存回答 `42` 的[十帧 SSE](../serve-responses-business-20261109/business-01/probabilities-replay.wire)
和[上一轮的当前格式对照](../serve-raw-probabilities-20261222/cases.py)为来源。保留其补入的 `tool_choice` 回显。
[派生请求和响应](cases.py)涵盖前台省略存储、显式存储、后台存储，以及九种单字段冲突。
进程内使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步，Node 6.34.0、7.47.0，
各走普通和 beta。没有真实网络请求、模型启动或工具派发。

| 路径 | 修正误交付 | 冲突后请求和确认位置 |
|---|---:|---|
| 专用 JSON 查回 | 0 | 一次 GET，无 SSE 游标 |
| 第四帧后回调查回 | 300 | 一次流式请求加一次同 ID GET，保留位置 1 |
| 正常收到终态 | 320 | 一次流式请求，未核准的输出不推进，保留位置 1 |
| 第二帧快照冲突 | 320 | 一次流式请求，保留位置 0，禁止再查回 |
| 专用末帧续读 | 0 | 一次流式请求，保留位置 8 |

[旧包](old.json.gz)有 940 组误交付，前台省略和显式存储各 480、420 组，后台 40 组。
[新包](new.json.gz)交付 300 组一致记录，拒绝其余 2,700 组。只有完整有效的流终态确认位置 9。
103 项 Python 和 88 项 Node 定向检查另含显式空值、调用方修改、注册提示继承和检查点恢复。
首次临时目录缺少历史样本和 Chat 模块，补齐原路径后继续。旧提示用例用省略后台标志的请求读取后台排队记录，
新检查先于提示版本拒绝该记录。保留前台冲突反例，原版本核对改用对应的后台请求。
新增纯文本样本首次误设强制工具调用，按合同被拒，改用禁用工具的模板验证继承。真实强制调用仍由原后台记录核对。

## 复核

在本提交执行 `python3 -IB docs/evidence/serve-foreground-recovery-20261222/verify.py`。
[重新采集](collect.py)沿用[目录约定](../serve-history-declarations-20261222/README.md#复核入口)，
在根目录设置 `d=docs/evidence/serve-foreground-recovery-20261222`。分别执行
`python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`，`mode` 取 `old` 和 `new`，输出使用不同临时路径。
