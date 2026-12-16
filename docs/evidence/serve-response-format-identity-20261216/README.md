# Responses 回显格式与断点续读

2026-12-16，A01、A07、A12、Q01、Q02 的 L1 交付。仅变更 Python 和 Node 两个 Responses 读取文件。[八文件包](readback.json)摘要为
`7e5c4190703e1c2724bb9c5ec6bb04d400bed4d99561b5a4372fbf8452013521`。
按[独立包说明](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核验。可回到
[上一版](../serve-reader-history-20261216/README.md)，会失去本次检查。未改设备 rev792、Chat、类型声明或持久任务程序。

[请求解析](../../../src/server/responses_plan.cpp)保留提交的格式对象，
[输出构造](../../../src/server/responses_output.cpp)在资源上回显。旧版只在有结构化答案时比较格式类型。
现由读取器核对应用显式提供的 `text.format` 与 `text.verbosity`，在交出结果、放行工具或提交对应游标前拒绝不一致。
格式对象比较不依赖键顺序。数组有序，缺失、显式空值、布尔与数字分开处理。
Python 按 SDK 的实际字段集合将 `schema_` 映射回 `schema`，忽略模型补出的默认字段。
检查基于 SDK 暴露的值，无法恢复 SDK 已舍弃的原始 JSON 数值精度或键。
只含标识的投影可省略整个封套。原请求未声明的选项不作猜测。

同一游标对象保留格式摘要和显式详细程度。重新构造数字游标时，应用仍须按租户和响应 ID 取回原请求。
[接入步骤](../../../tools/serve_responses/README.md)与[客户端测试](../../../tools/serve_responses/test_stream_client.py)覆盖仅返回工具、拒答、失败、未完成、取消、断线后改写请求及恢复。

## 对照与复核

复用 [H.264 直返及 VP9 流和存储原始记录](../serve-matroska-selection-20261215/README.md)，不重跑视觉推理。
[变体](matrix.py)保留回答和 ID。对直返、完整流、从位置 18 续读、缺少终态后同 ID 查回，
各保留原件和对象换序两项有效样本，分别更改名称、严格模式、描述、嵌套枚举、布尔类型、字段存在性或详细程度。
另两项只替换创建或执行中快照。存储查询先读两帧进度，游标停在 1。
完整流终态被拒时停在 1，续读停在 18。错误首帧不提交位置，错误第二帧停在 0。

| 离线结果 | 合法结果放行 | 异常结果放行 | 异常结果拒绝 |
|---|---:|---:|---:|
| 上一版 | 48 | 252 | 0 |
| 当前独立包 | 48 | 0 | 252 |

六版 SDK 各 50 项，Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0。
每包 72 次模拟 POST、300 次模拟 GET。无网络请求、模型启动或工具执行。
另有 Python 156 项、Node 147 项定向测试通过。保留[观测及单测日志](observations.json.gz)和[来源绑定](change-validation.json)。
在本次提交执行 `python3 -IB docs/evidence/serve-response-format-identity-20261216/verify.py` 可只读复核。
[离线回放](replay.py)接收本地 SDK 配置、解包后的 `tools/serve_responses` 和新输出文件。
配置的 `node` 指向 Node 可执行文件，`sdks` 以 `python-版本` 或 `node-版本` 为键，值为对应解释器或 SDK 包目录。
