# 按同一 Responses ID 复核用量和执行设置

[主单 #1222](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1222) · [SDK 操作步骤](../../SDK_METHOD_COMPATIBILITY.md#按原-id-复核工具事件顺序) · [两版独立包](readback.json)

## 对账场景

应用首次已收到终态，随后按原 ID 读取完整事件。即使两次用量都能加总到 429，
若第二次把输入 379、输出 50 换为输入 380、输出 49，应用也不能用后一份覆盖原账。
同理，指令、生成预算及采样设置会影响复现。原请求未指定这些值时，仍应比较服务返回的实际设置。

[Python](../../../tools/serve_responses/stream_client.py) 和 [Node](../../../tools/serve_responses/stream_client.mjs)在调用者提供 `observed` 时比较完成时间、完整用量及缓存与推理明细，
将审核结果和审核用量同业务用量分开核对。另查指令、推理配置、生成限制、采样、缓存策略、
访问计划、语音回执等已返回字段。已有的响应归属、原操作的存储标志与元数据、输出及工具顺序检查继续生效。
按原身份、原请求、同一读取范围和同一 SDK 取回结果。不能从未见到的终态推断之前的用量。

兼容整数与等值浮点表示、对象键序及[服务协商](../../../src/server/responses_output.cpp)的
`in-memory` 与 `in_memory`。读取器不把缺失的缓存写入统计当成 0。
两个回包均未提供此项时保留旧版结果。SDK 补出的默认属性不参与比较。
没有改动工具参数字符串、游标格式或任何写请求。

## L1 验证

[场景](fixtures.py)复用[注册提示工具查询](../serve-prompts-business-20261110/background-replay.wire)
和[上一轮诊断及代理样本](../serve-replay-diagnostics-20261222/README.md)。
账目、审核及执行设置的变化来自本地构造。沿用[Python](../serve-replay-diagnostics-20261222/read.py)
和 [Node](../serve-replay-diagnostics-20261222/read.mjs) 的内存传输。四版 Python 同步及异步、两版 Node，
共 10 个调用入口。52 个场景分别使用普通和 beta，先从流尾或断线后的单次查询获得原终态，
随后只发一个不带游标的完整 GET。原请求和原进度保持不变。

| 每个渠道 2,080 组 | 保留正常结果 | 拒绝冲突 | 误收 | 误拒 |
|---|---:|---:|---:|---:|
| [原独立包](old.json.gz) | 720 | 440 | 920 | 0 |
| [新独立包](new.json.gz) | 720 | 1,360 | 0 | 0 |

[原源码](old-source.json.gz)和[新源码](new-source.json.gz)与对应的包逐条一致。
原版能拒绝的 440 组包含 400 组既有冲突和 40 组 `top_logprobs` 变体。
新版与[原诊断结果](../serve-replay-diagnostics-20261222/new.json.gz)全部 800 组一致，
其中包括 400 组正常结果。独立复查[已登记的工具顺序记录](indexed.json.gz) 160 条，
不重复累计到恢复矩阵。新增最小单测首次缺少原生默认工具目录而提前失败，补齐默认值后
[Python 408 项和 Node 397 项](tests.json.gz)通过。本轮未启动模型、执行工具或更换设备包。

## 复核与回退

在本提交运行 `python3 -IB docs/evidence/serve-replay-accounting-20261222/verify.py`。
[run.py](run.py) 依次接收源目录、六版 SDK 路径表及输出文件。
[package.py](package.py) 接收源提交、新目录、旧包路径及同一张 SDK 路径表。
按[独立包手册](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)核对 `cd229240b215`。
若退回 [`04dee83f3d19`](../serve-replay-diagnostics-20261222/README.md)，
在途任务保留原签发包，应用另核对时间、用量明细和执行设置后再入账。rev794 随包客户端保持原样。
