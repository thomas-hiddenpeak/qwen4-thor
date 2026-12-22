# 项目资料查询按本机实际生成设置交付

[#1283](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1283) · A01、A07、A08、A12、Q01 · L1。
基线 `a61eba917f09e8efe22218f4139e0f6a04c9aaaf`。适用于 Python 和 Node 八文件独立包。

## 使用与回退

核验[新包](readback.json) `eff6b356b6c1`，保留完整原始创建体、历史和签发检查点。
[使用步骤](../../SDK_METHOD_COMPATIBILITY.md#核对生成设置)适用于直接读取、交付结构化回答或工具、按 ID 查回、带键恢复和断点续读。
冲突时保留最后确认位置、原始回包与原请求，停止移交。读取器不会重发新建请求或替应用执行工具。

退回[旧包](../serve-instructions-tools-20261222/README.md) `9603a2217f10` 时，应用还需核对下面的默认值。
同一数字、同一调用 ID 和同一响应 ID 不能证明使用了相同的设置。
不改签发格式、历史目录、设备程序或已有客户凭据。

## 可确定的字段

- [创建计划](../../../src/server/responses_plan.cpp)与[初值](../../../include/q4t/server/responses_plan.h)定义采样、截断、推理和文本默认值。
  未指定的输出预算取决于客户上限、设备参数和语音模式，保留原有显式上限核对。
- [执行器](../../../src/server/responses_execution.cpp)在初始化公开回包前把实际档位置为 `default`。
  例如请求偏好 `priority` 也可收到 `default`。若本机调度支持发生变化，需同步更新该合同。
- [注册提示](../../../src/server/prompt_registry.cpp)先展开模板，再对调用方提交的每个顶层字段整体覆盖。
  未提交的模板值不自行推断。显式空值按该字段的创建规则处理。代理或会话可提供设置时，仅补查本机实际档位。
- 完整新请求和携带模型及来源的原请求按上述规则检查。专用查回以原始创建体为准。
  原生设置检查要求回包有创建时间及模型或输出预算字段。只有时间戳的局部条目、仅给部分读取选项及 SDK 已丢弃的信息各有覆盖边界。
  旧版 Python SDK 可能将字段保存在扩展字段中。普通字典的 `model_extra` 不能充当回显。

## 样本与结果

[采集方案](cases.py)先取两份本机业务原件。第一份为[程序查询后的发行号](../serve-program-choice-20261216/http.json.gz)，
核对全部 18 帧及同 ID 的已存 `{"revision": 792}`。第二份为[真实项目工具的 30 帧](../serve-responses-business-20261109/business-01/tool.wire)，
旧生产端未回显工具选择，沿用[对应原请求](../serve-responses-business-20261109/business-01/tool.request.json)中的值。
偏好、显式空值、覆盖、缺失和冲突均为构造对照，未重新运行模型或实际执行工具。

Python 2.8.1、2.33.0、3.42.1、3.55.1 各跑同步及异步，Node 6.34.0、7.47.0 各一组。
每组 700 例，含本地 JSON、直接交付、直接读流和普通及 beta 的查回、截流回调、完整重放、断点续读、两种同键恢复。
每包统计 3,680 次模拟 GET 和 1,840 次带 `q4t_replay_only` 的模拟 POST。其余为本地处理。
全部使用进程内适配器。以下是复用相同业务记录的对照次数。

| 结果 | [旧包](old.json.gz) | [新包](new.json.gz) |
|---|---:|---:|
| 合规的结构化回答交付 | 1,200 | 1,200 |
| 合规的工具调用交付 | 1,200 | 1,200 |
| 回答设置冲突被拒绝 | 0 / 2,140 | 2,140 / 2,140 |
| 工具设置冲突被拒绝 | 0 / 2,460 | 2,460 / 2,460 |

其中 920 次从位置 1 重新打开检查点，只取第 2 号事件起的后缀。
原样本分别在位置 17 和 29 确认 80 次，520 次冲突保留位置 1。
旧队列对照额外有一条排队事件，分别在位置 18 和 30 确认 80 次，80 次冲突只确认到位置 2 的进行中事件。

[旧队列的服务端合同](../../../tests/server_responses_execution_test.cpp)和[输入归因](../../SERVE_INPUT_ATTRIBUTION_2026-11-16.md)
说明升级前的任务可冻结为 `xhigh`。新增 1,500 组对照在原业务数据上构造排队事件，未重启历史服务。
新包单独收到留存的首份排队快照。旧包无此参数。两包收到相同的请求、响应及事件。
三种省略或空值写法保留 900 组结果，另 600 组在最后变更强度或输出上限时被新包拒绝。
快照由应用独立保管，每次恢复均需重传给读取器。它不会进入创建体或签发检查点。
复审后另加 400 组。回答引用前序响应，工具使用[注册提示的 31 帧排队记录](../serve-prompts-business-20261110/background-replay.wire)。
两种请求都省略模型、存储和元数据，显式给空推理选项。300 组保留交付，直接交付时的 100 组版本、存储或元数据冲突被拒。
两包与首轮复审的 6,600 组逐项对照，原有每一项判断、请求和位置均保持一致。

初次 Python 实现把所有时间戳都当作完整设置，误拒 7 个局部投影用例。
区分投影后项目回执测试另有 3 处仍期待较晚的终态错误，调整为逐项断言更早出现的 `service_tier`、`top_p`、`truncation` 冲突。
首帧终态的冲突在写入游标身份前拒绝，流结束仍复查。修订后 Python 456 项、Node 437 项及 TypeScript 严格声明检查通过。
注册提示继承概率的独立问题由 [#1285](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1285) 跟踪。

## 复核

在对应提交的根目录运行以下命令。复采时参照[前次独立包采集说明](../serve-instructions-tools-20261222/README.md#复核方法)，
使用本目录的 [collect.py](collect.py) 与本次两包。

```bash
python3 -IB docs/evidence/serve-effective-settings-20261222/verify.py
python3 -B -m unittest tools.serve_responses.test_stream_client
node --test tools/serve_responses/test_stream_client.mjs
```
