# 结构化回答、客户端工具与终态输出

2026-12-20 · [#986](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/986) · [#987](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/987) · L1 · [用法](../../SDK_METHOD_COMPATIBILITY.md#结构化回答与过程消息) · [回执](change-validation.json)

## 选择客户端

[独立包](readback.json) `0665e2462fe05e64a3a4dd3a44c50e50fd47d425a0f28e67feefde74ebe6d4e3` 同时更新 Python 和 Node 的 Responses 读取器。
从[先前版本](../serve-compact-replay-20261220/README.md) `7de5ebd670d98335ad3ba98b3098c313b476e6b8e64272565d025d5fc5c42eb8` 回退或继续使用旧版时，
应用自行核对整批输出和原操作。若不能排除已有结果、同步待答与最终消息冲突，保留原操作和最后确认的游标，不执行工具。
rev794 设备包保持原状。客户端不运行工具，也不替代业务侧的执行记录。

## 判定依据

[原生调度](../../../src/server/responses_file_search_execution.cpp)与[输出顺序](../../../src/server/responses_output.cpp)
允许本轮只有异步派发时继续回答独立部分。原请求指定结构化格式，且仍有同步调用、审批或客户端动作待处理时，
读取器拒绝同一主助手的最终答复和拒答。异步派发须在独立答复之前。过程更新、子助手消息及已完成的托管结果各自保留。
响应回显的格式可以揭示冲突，提取答案仍须原请求。未提供原请求及格式的普通文本不能据此验证结构化语义。

公开输出与会话条目分别有 28 和 29 类，[生成器](../../../tools/serve_responses/receipt_shapes.py)共用 480 个节点。
原生多代理扩展及受管调用对仍用专门的检查。新增检查核对公开类型和其他工具结果的字段、调用归属冲突。
[原生事件合同](../../../src/server/responses_api.cpp)中，进度事件先于任何输出，独立查询可遇到挂起资源。
工具结果和审批首次发布即确定。读取器将其位置、类型、ID 和内容摘要与完成事件、终态及同 ID 补查比对。
压缩开场的密文为空，随后同一位置和 ID 进入 compacting，完成时必须有密文。
完整流核对全过程。数字续读只能核对可见后缀，独立 GET 无法发现此前流中曾出现的矛盾。
进度事件夹带工具结果的反例停在序号 0。已有结果被替换、压缩阶段缺失或错位时保留此前的安全位置。
[复审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/988#pullrequestreview-6428409341)新增空键对照。
[客户端动作](../../../src/server/responses_item_shape.cpp)中的计算机调用沿用[原生标识规则](../../../include/q4t/server/application_routes.h)。
旧函数结果可以不带调用 ID，单独作历史查看。显式空键和空审批归属不得交付。
同批待办不可共用调用键，精简推理项保留仅类型投影，显式损坏的推理字段会被拒绝。
仅包含无类型诊断片段的精简通知仍可读取，不据此分派。此轮未证明所有声明的后端都能实际执行。

## 新旧对照

[样本](cases.py)复用[异步业务](../serve-async-business-20261113/README.md)中的函数和自定义工具流、
[真实项目查询](../serve-program-choice-20261216/http.json.gz)的消息事件及[隔离工具序列](../serve-responses-progress-20261219/verify.py)。
损坏条目、冲突、强制拒答和修正后的续流均为合成对照。原始异步记录是普通文本。

[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 分同步异步，[Node](read.mjs) 6.34.0、7.47.0 各一个入口。
每包 640 组乘 10 个入口，共 6,400 组，其中 3,200 组带 beta。全部使用 SDK 内存传输。
[原始观测](observations.json.gz)记录读取顺序、交付结果、最后序号和终态标志。发送时另断言方法、路径、参数、原键与只查标志。

| 每个包的结果 | 旧包 | 新包 |
|---|---:|---:|
| 工具和结构化回答均交出 | 1,440 | 240 |
| 交出工具，无结构化答案 | 4,350 | 1,800 |
| 仅交出结构化答案 | 120 | 0 |
| 原异步普通文本工具回合 | 160 | 160 |
| 协议拒绝 | 320 | 4,200 |
| SDK 提前抛 TypeError | 10 | 0 |

新包停止原先 3,870 组误交付，并将 10 组 SDK 异常转成协议错误。仅代表此组构造数据。
按 ID 路径含普通读取、完整流、数字断点和 EOF 后补查。2,080 组按原键查回均只发送一次带
`q4t_replay_only=true` 的原请求。80 次在序号 1 停止后重用同一游标，从原 ID 正确续读到序号 6。
[既有阶段与归属用例](../serve-structured-phase-20261219/README.md)在新包重放 1,270 组，结果逐项相同。

[单测与初次失败](unit.json)保留精简通知被误拒及 SDK 提前读取空条目的异常。
修正后两个读取器的 282 项 Python、276 项 Node 用例通过。首次准备损坏样本时驱动本身误读空元素，
修正采集调用 ID 的逻辑后才取得上述记录。
[首审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/988#pullrequestreview-6428383776)的五类反例及正常对照已加入。
第一次修复直接读取 SDK 计算属性，导致仅 ID 通知失败，改为检查原始字段。按键组数现由验证脚本逐条核对。
首版 4,840 组中的按键查询实际为 1,560 组，首版说明少计 120 组。未运行真实 HTTP、模型或设备发行。

在对应提交的仓库根目录运行 `python3 -IB docs/evidence/serve-structured-dispatch-20261220/verify.py` 可复核。
重新采集用 `run.py`，依次传入包含按原目录解包的 `old/`、`new/` 的工作目录和 SDK 路径映射 JSON。
映射中的 `python-版本` 指向解释器，`node-版本` 指向 openai 模块目录。

### 网页观察的两种来源

[第一次选择器检查](first-shapes.log)发现旧包和候选包都接受省略动作的网页观察，旧测试只采用 SDK 的否定预期。
[原始向量](../../../tests/fixtures/responses_items/sdk_vectors.json)同时记录 HTTP 结果。
[读取器测试](../../../tools/serve_responses/test_receipt_shapes.py)与[原生判断](../../../tests/server_responses_item_shape_test.cpp)
分别核对 SDK 拒绝、HTTP 结果及缺省动作，每个集合只有一项由 HTTP 单独允许。
新增复核 219 个输出向量，保留 225 个会话向量。四项生成器检查通过，未改写原始向量。
