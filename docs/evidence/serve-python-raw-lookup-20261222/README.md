# Python 断流查回直接读取 SDK 原始回包

[#1278](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1278) · A01、A07、A08、A12、Q01 · L1。
基线 `c38b0fe4be1183f10e2c7eec912fd7ec7aa0ea09`，只修改独立客户端的 Python Responses 读取器。

## 使用与回退

核验[独立包](readback.json) `7f52e9106229`，按[回调示例](../../../tools/serve_responses/README.md#buffered-python-lookup)保留原始 GET。
同步和异步使用 `client.responses.with_raw_response.retrieve` 的缓冲结果，交给读取器检查后解析一次。
回调只在已有响应 ID、流正常结束且缺终态时使用。继续传入完整流式创建体，查询使用同一投影和 beta 选择。
应用负责回调中的认证、超时、重试和重定向。已解析对象、SSE 前缀、第三方解析器及真实工具执行各有自己的验收边界。

退回[上一版](../serve-foreground-recovery-20261222/README.md) `3132ed5e1a18` 时，用专用
`retrieve_stored_response` 或 `retrieve_stored_response_async` 读回，不直接交出原始包装。
保持原签发包、原请求、确认位置及业务回执。Node 的代码未改，仍应直接返回 SDK 请求。

## 使用原件的结果

使用四版官方 Python SDK 2.8.1、2.33.0、3.42.1 和 3.55.1，各跑同步和异步、普通和 beta。
[样本](cases.py)使用[回答 42](../serve-raw-probabilities-20261222/README.md)和
[项目资料调用](../serve-responses-business-20261109/business-01/tool.wire)的前四帧及同 ID 终态。
旧生产端未回显 `tool_choice`，沿用已记录的回答对照并给工具样本补入原请求的 `required`。
重复字段、响应身份、工具选择、元数据、数值精度及传输冲突均为进程内对照。
没有发送真实网络请求、启动模型、执行工具或变更设备。

[上一版](old.json.gz)的原始回包除 64 组 SDK HTTP 异常外，688 组在身份核对处停止，合法结果也无法交付。
[修订版](new.json.gz)原始回包共 752 组。

| 结果 | 组数 | 核对点 |
|---|---:|---|
| 回答 | 208 | 文本为 42，保留合法分数和原字节 |
| 工具 | 16 | `read_project_record` 及原调用 ID，未派发 |
| 拒绝 | 464 | 概率、字节、重复字段、部分 HTTP 响应、媒体类型、身份和操作冲突 |
| HTTP 异常 | 64 | 401、404、429、503 的原状态和查回请求 ID |

每组都是一次流式 GET 和一次同 ID JSON GET。查回保留序号 1 和原响应 ID，不合成流式终态。
成功资源的 `_request_id` 对应第二次 GET。73 项定向检查另含原解析异常、重复字段先拒绝、类型兼容及未缓冲接口误用。

另有 752 组已解析对象对照，两包结果相同。其中 304 组冲突没有被旧入口识别，包括 256 组数字或类型转换及 48 组重复字段、HTTP 状态或媒体类型。
这些是保留的限制。已解析对象不能证明源报文。业务依赖原始校验时，使用原始回包或专用查回助手。
纯指令请求的目录与工具移交另由 [#1280](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1280) 处理。

## 复核

在本提交执行 `python3 -IB docs/evidence/serve-python-raw-lookup-20261222/verify.py`。
重采按[独立包目录约定](../serve-history-declarations-20261222/README.md#复核入口)准备前后两版客户端，
令 `d=docs/evidence/serve-python-raw-lookup-20261222`，分别以 `old` 和 `new` 作为 `mode`，
执行 `python3 -IB "$d/collect.py" "$sdk" "$root" "$mode" "$out"`。两轮各用单独的临时文件。
