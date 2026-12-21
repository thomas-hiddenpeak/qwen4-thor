# 查回可见词元概率和字节

[#1274](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1274) · A01、A07、A08、A12、Q01 · L1。
基线 `b2a0e85c9042464beab7bd3089cc368b078b9499`。只修改独立客户端中的 Python 和 Node Responses 读取器。
本项不涉及推理计分、模型质量、存储格式或设备包。

## 使用与回退

按[交接说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)取得并核验[独立包](readback.json) `f4b13a44bfe7`。
用原请求及相同查询选项读取，详见[调用示例](../../../tools/serve_responses/README.md#token-probabilities)。
专用 JSON 和 SSE 读取器在 SDK 转换前核对可见数值。对数概率允许正常的浮点舍入，
正数、非有限值和下溢成零的非零值不能用于交付。字节可以按小数或指数表示，数值必须是 0 至 255 的整数。
原始字节可跨词元组成字符。已经转换的对象和迭代器不能证明转换前的数字。读取器不会由显示文本推算字节。

旧版 [`28d395280d1a`](../serve-raw-positions-20261222/README.md) 按签发版本恢复在途任务。
对照原响应核对分数、候选及字节，保留确认位置。原件缺失或冲突时暂停工具移交。
前台中断优先用专用助手读取原 ID。通用回调对原操作默认值的检查由 [#1276](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1276) 接续。

## 对照结果

从已保存的回答 `42` 的[原始 JSON](../serve-responses-business-20261109/business-01/probabilities-get.wire)
和[十帧 SSE](../serve-responses-business-20261109/business-01/probabilities-replay.wire)取样。
原始生产端当时没有回显 `tool_choice`。[首轮旧格式对照](legacy.json.gz)中，
2,660 组在核对工具选择时就被拒绝。Node 通用前台回调中还有 84 组交付和 56 组其他拒绝。
这批观察没有用作概率合同通过的证据。

[第二轮](cases.py)在同一派生输入中补上当前存储合同默认的 `tool_choice: "auto"`。
原始文件保持不动。按字段替换相同词元在可见事件和存储结果中的数值，输出文字、调用 ID 和请求选择器保持。
普通和 beta 各 1,400 组，覆盖 JSON、完整 SSE、只续末帧、先读四帧再同 ID 查回。
Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，Node 6.34.0、7.47.0。
均为进程内传输。查回回调的前四帧通过 SDK 读取，未用这段已解码流证明原始分数。

| 同一组请求 | [前版](old.json.gz) | [修订后](new.json.gz) |
|---|---:|---:|
| 合法交付 | 1,040 | 1,040 |
| 异常仍交付 | 1,152 | 0 |
| 异常拒绝 | 608 | 1,760 |

Python 纠正 1,024 次，其中包含 SDK 转换字符串或布尔值的情形，Node 纠正 128 次。
完整流在失败时保留位置 1，续读失败保留 8，查回保留 1。合法流确认到 9。
单次 JSON 无额外请求。50 项定向单测另含拆分 UTF-8、投影和工具可见性。
从含工具的回答取出调用前先核对原始数据。没有派发真实工具或启动模型。

## 复核

在本提交根目录执行 `python3 -IB docs/evidence/serve-raw-probabilities-20261222/verify.py`。
重新采集时按[目录约定](../serve-history-declarations-20261222/README.md#复核入口)准备两个独立包。
设 `d` 为本目录，用 `legacy`、`old` 和 `new` 分别执行
`python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`，每次使用单独的输出。
