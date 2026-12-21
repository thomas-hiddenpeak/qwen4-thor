# 从 Thor 留存事件核对两种 Responses GET

[#1224](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1224) · [SDK 索引](sdk.csv) · [恢复明细](matrix.csv) · [错误索引](errors.csv) · [查询说明](../../SDK_METHOD_COMPATIBILITY.md#按-responses-操作查-sdk-错误)

## 三种结果

| 请求结果 | 应用能确认什么 | 本次核对 |
|---|---|---|
| 200 和 `response.failed` | 失败。公开错误为 `server_error`，具体原因为 `explicit_cancel`。保留已生成的部分内容 | 60 次，100 个输入和 5 个输出 token |
| 200 和 `response.incomplete` | 达到 `max_output_tokens`。不能当作正常完成 | 60 次，56 个输入和 1 个输出 token |
| beta 404 和 `object_not_found` | SDK 交还 `NotFoundError`。当前租户未能读取，不据此判断另一租户的对象状态 | 10 次，未重试 |

前两行各使用普通或 beta 查询、按 ID 读取 JSON、从最后一个事件之前续流和从序号 0 完整重放。
四版 Python 同步、异步加两版 Node 共十个入口。测试保留使用的资源方法、实际请求路径与查询参数、
返回内容摘要、原响应 ID、终态、诊断、用量和游标位置。完整重放与 JSON 查回的结果核对，原游标不动。
旧版 SDK 的 `resource_query` 表示通过普通资源显式传 beta 查询。此处未启用多代理头。

## 来源及边界

[2026 年 11 月的普通 GET 回执](../serve-responses-search-stream-sdk-20261128/terminal-clients.json)给出两组原件摘要。
[提取脚本](extract.py)在本机核对历史对象和 HTTP 正文，输出[公开事件和必要参数](failed.json)。
[当时的请求](../../../tools/serve_responses/failed_response_sdk.py)中仅用于本机取消的控制信息不进入回放。
失败终态重新编码后与[原始 GET 摘要](../serve-responses-errors-20261126/business.json)相符。
[截断流](../serve-responses-summary-business-20261109/business-02/incomplete.wire)直接核对文件摘要，
其 JSON 查回由原终态投影。按历史事件重建 SSE，沿用[版本协商](../../../src/server/http_request.cpp)
和[缓存拼写、旧版文本聚合](../../../src/server/responses_output.cpp)。

404 来自[另一租户访问同一 beta 对象的实机记录](../serve-beta-delete-retry-20261221/README.md)。
留存的是已解析正文，重编码后标为 `recorded_thor_json`。普通入口的 `recorded_body_404` 保留原字节口径。
两种 200 终态记为 `recorded_thor_memory`。这些请求只到 SDK 内存传输。未重现真实网络、服务处理或模型故障。
本次核对 SDK 异常和项目读端的结果，无法据此判断所有 SDK 自带的聚合助手都能返回失败终态。

[源码](source.json.gz)和[独立包](standalone.json.gz)各 130 次，逐条一致，只计一组。新表保留
[原有 7,600 条](../serve-beta-delete-retry-20261221/matrix.csv)。[前一版错误表](../serve-response-recovery-join-20261221/errors.csv)
使用更早的 7,264 条快照，漏列了 12 次 beta 删除拒绝重试。当前表覆盖 3,850 条 Responses 观测，
分开列出 HTTP 错误、模拟流内结果和本次留存终态。删除重试收到 409 仍然不能证实首次删除成功。
[120 条单次发送建议](../serve-compute-selectors-20261221/guide.csv)保持原样。未修改客户端或服务端代码。

## 重建与回退

从本提交运行 `python3 -IB docs/evidence/serve-beta-recorded-terminals-20261222/verify.py`。
[106 项测试](tests.txt)覆盖选择器、租户错误、重试、读取位置、诊断变更与缺失。
[采集脚本](run.py)接收源码或[独立包](../serve-replay-accounting-20261222/readback.json)的解包目录、
六版 SDK 本机路径表和输出路径。Python 与 Node 仅使用进程内传输。
可回退到 [`4666f96ac`](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/4666f96ac13956f0e4264a1f061550bc4ec28a6b) 的旧索引，
单独核对 beta 终态和删除记录。rev794 随包版本未变。
