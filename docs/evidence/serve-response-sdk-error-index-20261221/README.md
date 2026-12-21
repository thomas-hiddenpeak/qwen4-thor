# 普通和 beta Responses 的 SDK 错误与单次写入

[#1139](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1139) · A07、A12、Q01 · 2026-12-21 · L1

## 应用如何处理

[单次写入](../../SDK_METHOD_COMPATIBILITY.md#单次写入)的普通取消和删除曾把过长的 ID 发给服务，beta 已在本地拒绝。
现在两者都在传输前拒绝。本地校验失败也消耗本次副本。确认 ID 有误且本次确实没有发出时才可更正。
发送后丢失确认须按原 ID 核对结果，不能据此补发。回退到 `75cf1e4dd` 时，应用自行校验普通路径和 ID。
交付渠道是主线的 [Python](../../../tools/serve_responses/write_client.py) 和 [Node](../../../tools/serve_responses/write_client.mjs)
源码。独立读取器包、设备、存储和服务实现未改。

## 怎么读错误表

[84 行索引](errors.csv)按方法、完整目标和 SDK 版号定位。七个操作各有普通和 `?beta=true` 两种。
`resource` 走版本自带的方法，`generic` 走通用请求。Python 同步和异步逐个比对后共用一行。
计数按行统计，一个组合可以同时有多列记录。

| 字段 | 有记录的行 | 证据能说明什么 |
|---|---:|---|
| historical_errors | 36 | [既有 SDK 表](../serve-stored-tool-order-20261221/sdk.csv)中的 4xx 和 5xx 次数 |
| device_error_context / prior_error_replay | 1 / 6 | 原表带设备上下文或既有 SDK 错误回放的记录 |
| recovery_errors | 66 | [恢复明细](../serve-stored-tool-order-20261221/matrix.csv)的 1,328 项 Responses 观测中，按来源和错误结果分组计数 |
| native_cpu_400 | 84 | 原生 CPU 拒绝输入，SDK 使用内存传输读取错误 |
| offline_503 | 84 | 原生错误渲染器构造容量不足，未施加设备压力 |
| recorded_body_404 | 6 | 仅普通 GET。保留[异租户请求](../serve-structured-timeout-ops-20261216/http.json.gz)的路径、状态、正文，重建响应头 |
| invalid_id_guard | 24 | 取消与删除的本地异常类别和发送次数 |

三种 SDK 错误列依次写 HTTP 状态、错误码、参数（空为 `-`）、异常类、请求头中的重试序号。
[成对记录](after.json.gz)另存错误类型、合成的请求 ID 和每次发出的请求。空白表示没有该类证据。
历史计数不能补作原始正文，也不能把普通 GET 记作 beta 的实机错误。
本次未新增实机请求。HTTP 200 后的流内错误另行核对。

## 前后对照

[原生探针](probe.cpp)用现有 `q4t_contract_probe` 的编译和链接选项在 Thor 上构建，开启警告即错误。
复用[来源清单](../serve-mcp-mixed-resume-20261221/sources.json.gz)的 1,157 项和[链接身份](host-link.json)的 14 个库。
[请求](cases.py)中创建、压缩和计数传入 `unknown_option`，其余四种传入 129 字符的 ID，并以合法 ID 对照路由。
[输出](replies.json)含 14 个 400 和一份模拟 503。未启动监听、模型或写入持久状态。

[原版](before.json.gz)和[修订版](after.json.gz)按[源码摘要](helpers.json)分别载入。
每版使用四版 Python 的同步与异步入口和两版 Node，每种入口执行 33 项，共 330 项。
每次内存响应均附带合成的 `x-should-retry: true`，显式关闭直调与只读重试，容量错误的写入使用单次助手。
两版均得到 140 个 BadRequestError、140 个 InternalServerError、10 个 NotFoundError，每个只发一次。
另外 40 项通过助手传入过长 ID。首轮预期 beta 也会发出，实测 20 项已被本地拒绝。
普通的 20 项原先到达传输并收到 400，修改后两者均零发送。其余 310 项观测保持一致。
[写入单测](units.json)另查合法长度上限、空值、跨资源、路径改写、失败后复用和不相关的取消请求。

## 评审补验

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1140#pullrequestreview-6434454734)发现
Python 2.8.1 会直接拼接 ID。传入 `resp_test?beta=true` 调用普通删除，得到的路径与显式 beta 删除完全相同。
现在普通生成方法在 SDK 拼接前校验参数。通用 beta 继续要求固定的完整相对路径。
SDK 自行抛错时不能推定已消耗副本，应用遇到任何错误均应丢弃本次副本。

[对照程序](generated.py)从四版 Python 各自的解释器启动，参数为首轮 `3f35892aa` 或修订版源码根目录。
[每版 328 组](generated.json.gz)包括同步及异步、普通方法、资源和根客户端的原始及流式响应包装。
首轮 10 组删除错误改写了目标，另有 80 组空 ID 在 SDK 拒绝后还能复用同一副本。修订后 160 组非法输入和
其后复用均零发送。160 组合法输入和 8 组显式通用 beta 各发出一次，重试序号为零。
此处内存传输统一返回模拟 400，仅用于观测请求路径和次数。未实际删除任何对象。

## 复核

在本提交仓库根目录执行以下命令，可离线核对回执、来源及反例。

```sh
python3 -IB docs/evidence/serve-response-sdk-error-index-20261221/verify.py
python3 -IB tools/serve_audit/response_error_index.py
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB -c "import sys,unittest;sys.path.insert(0,'.');unittest.main(module='tools.serve_audit.test_response_error_index')"
```

重建时用 [cases.inputs](cases.py) 传入探针路径，核对结果与 `replies.json`。
向 [run.py](run.py) 依次传入待测源码根目录、SDK 映射 JSON、`replies.json` 及工作目录中的输出文件。
映射的键见 `cases.SDKS`，值分别为 Python 解释器和 Node 的 openai 包目录。
对照两组解压后的记录。审计入口及相关源码身份见[变更回执](change-validation.json)。
