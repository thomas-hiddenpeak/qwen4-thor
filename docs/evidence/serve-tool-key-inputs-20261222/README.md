# 未收到工具续答 ID 时按原键核对

[A07、A08、A12、Q01 · #1337](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1337)。
操作见[Python 和 Node 示例](../../SDK_METHOD_COMPATIBILITY.md#从原操作键核对续答输入)。

## 两种交付渠道

同一提交中的 [Python](../../../tools/serve_responses/tool_input_recovery.py) 和
[Node](../../../tools/serve_responses/tool_input_recovery.mjs) 助手使用同版 `stream_client` 与
`write_client`。应用独立保存父轮和回填记录，助手只按原键查回一次，再逐页验证实际输入。
队列 ID 供轮询。冲突、断线或输入矛盾时不交付。回退时用原操作查回和已知 ID 读取两步核实。
缺少原件或旧版无法核实时保留现场。

[八文件独立包](readback.json)提供底层读取器。新包为
`4397d63ba34b2920f822791f9f5859ed1407e89ddd9dd349ae5086bff4bc439c`，
回退包为 `2bba9d471dc3a439ebebe11f4c995174b87a7a5fb10df865dfc4152c926e6e6a`。
[生成与复核](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)后，按键重放新提交的函数结果时，
原文可省略调用 ID 或传 null。仅在对应未结束程序中按当时未回复的子调用、名称与命名空间确认唯一目标。
请求原文保持不变。回退包遇到这种程序结果要保留新版读取器，不能补写 ID 重发。
[Python](probe.py) 和 [Node](probe.mjs) 用解包后的文件核对，两端旧包均报
`Invalid program child ID`，新包均读出响应，未补写字段。

## L1 验收

[样本](cases.py)从[原生回放](../serve-tool-followup-recovery-20261221/README.md)、
[固定父响应](../serve-fixed-parent-inputs-20261222/README.md)和
[分批结果](../serve-partial-sync-inputs-20261222/README.md)派生。
测试首轮和续答的选择器、审批与函数结果、首帧前后断线、冲突、排队、换绑、分页错误与原件变动。
快照场景在首次请求时改变外部客户端和本地参数，后续读取必须保持原身份和原记录。

会话续答的请求里没有固定父响应 ID。修复前，Python 2.8.1 和 Node 6.34.0 都会在
`receipt/queued-parent` 中暴露重复使用父 ID 的排队通知。修复后拒绝，合法后台排队仍可轮询，
前台返回排队同样拒绝。固定父分支另有父 ID 复用反例。

[初审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1339#pullrequestreview-6460578554)后另复现两项差异。
只有第一帧时，若该帧复用会话父 ID，两端曾在异常中给出旧 ID。现在仅保留合法诊断 ID。
程序隐式回填前若直接函数或自定义调用已用过同一 ID，按[原生约束](../../../src/server/tool_result_contracts.cpp)拒绝推断。不同 ID 仍可并存。

[逐项记录](observed.json.gz)含六版 SDK 的十种调用方式及普通和 beta 两条路径。
1,140 项中，420 个有效回答、580 个拒绝、80 个断线、40 个排队、20 个冲突。
[校验器](verify.py)核实 920 次查回 POST 的原键和除查回标志外不变的 JSON 正文，
另有 1,580 次输入页 GET。先前 5,180 项已知 ID 用例的结果及读取路径一致。
使用内存传输，未启动模型或执行实际业务写入。设备登记不变。

[变更回执](change-validation.json)记录文件身份。在仓库根目录运行
`python3 -IB docs/evidence/serve-tool-key-inputs-20261222/verify.py` 离线核对。
重新采集时在项目独占租约内追加工作目录和[SDK 路径表](../serve-confirmed-tool-inputs-20261222/README.md#复核)。
工作目录包含已核验的 `old.tar.gz`、`new.tar.gz` 及对应的 `old/`、`new/` 解包目录。
