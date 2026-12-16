# 在没有回答 ID 时核对原始 Responses 请求

2026-12-17，L1。独立客户端包 SHA-256 为
`dfef7aca686c129b1f97bb959c218895b594d78c6a6b912dac1a0086ee3f6b6f`。
按[选择和核验客户端](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)核对提交与归档。
[八个文件](readback.json)仅更新 Python 和 Node 的 Responses 读取器，接口和持久任务格式不变。
仍需配套的原生入口、引擎及同租户的创建回执。设备 rev792 缺少该服务端能力。

## 在业务中使用

沿用[创建和只查询示例](../serve-responses-receipt-client-20261217/README.md#使用)。
首次创建前可在 `metadata` 放入不带凭据、每项任务独有的标识，例如 `{"job":"task-041"}`。
应用需保留原键、原始 JSON 和所选租户，重连时不要临时补入标识。已有 ID 时优先用它查询。
独立读取器会核对以下字段。

- `background` 省略或为 null 时按 false。`metadata` 省略或为 null 时按空对象，键值完整匹配，顺序不限。
- 原请求显式指定的输出预算、温度、top_p 和 instructions 必须相符。省略时保留模板和部署的实际选择。
- 检查排队、运行中、SSE 进度快照和最终结果。只有合法未决结果才会抛出带 ID 的 `ResponsePending`。

收到 `ResponseStreamProtocolError` 后停止续读和工具派发，核对原键、业务记录和可信 ID。
不要据此发起第二次创建。同一模型、相同设置且缺少独有业务标识的两条回答仍可能无法从投影区分。
服务端的租户隔离、原键与请求摘要检查仍然必要。客户端无法仅凭回答复原原始输入。

## 回归与边界

从[三组实机记录的恢复矩阵](../serve-creation-recovery-matrix-20261217/README.md)
选取有键 Responses 的后台请求和前台 SSE。两者模型和答案完全相同。
把前台终态资源交给后台查询时，[上一版实测](before.json)接受了不同 ID。
这是离线错配复现，没有观测到服务端实际串单。此前 140 条显式查询是原版矩阵的一部分，
本次回放不增加实机覆盖。

| 六版 SDK，Python 同步及异步、Node 异步 | 上一版 | 本版 |
|---|---:|---:|
| 14 个原有场景 | 140 次保留原记录 | 140 次判定一致 |
| 4 个合法对照 | 40 次接受 | 40 次接受 |
| 17 个错配场景 | 170 次误收 | 170 次拒绝 |

[案例](binding.py)包含完整终态替换、错误模式、元数据错配、显式配置更改和 SSE 快照错配。
[SDK 结果与单测](results.json.gz)记录客户端各发一次仅查询 POST。
Python 191 项、Node 183 项读取器测试通过。未运行新模型、未更改设备包。
从本次提交根目录执行以下命令核对归档证据，无须重放 SDK 或访问网络。

~~~sh
python3 -IB docs/evidence/serve-recovery-request-binding-20261217/verify.py
~~~

[基线](base.txt)与[上一版归档](../serve-responses-receipt-client-20261217/readback.json)
保留用于回退和复核。若回退，停用没有可信 ID 的自动接续，先核对业务记录。
