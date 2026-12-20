# Responses 工具回填与重复调用键

2026-12-20 · [#989](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/989) · A07、A08、A12、Q01 · L1 · [用法](../../SDK_METHOD_COMPATIBILITY.md#跨轮核对工具调用) · [回执](change-validation.json)

## 获取与回退

[独立客户端](readback.json) `cc4162a9b158e496eef48002598e59c78a92d4b86b3ea212e1ad8e95d07a1289` 只改 Python 和 Node 的 Responses 读取器。
按[生成步骤](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)取同版文件。
[上一包](../serve-structured-dispatch-20261220/README.md) `0665e2462fe05e64a3a4dd3a44c50e50fd47d425a0f28e67feefde74ebe6d4e3` 仍可回退。
它会检查同批待办和结果，跨轮须由应用自行核对。设备 rev794 未更新。

[原生输入](../../../src/server/responses_input.cpp)要求历史中的工具调用 ID 唯一。
[解析器](../../../src/server/chat_response_parser.cpp)用请求 ID 和次序生成新键。
在本轮新动作中重用已给过结果的调用 ID，仅替换条目 ID，旧读取器会再次交出该动作。
这是合成反例。此次没有发现设备实际重复派发的记录。

[两个读取器](../../../tools/serve_responses/)在消费首个事件前记录可见的调用、结果、程序调用方、
MCP 审批及已结束的 MCP 调用身份。提交成功终态前，检查所有需客户端处理的动作。
已执行的托管结果与正常结束的父程序可以回填。只有被再次派发的历史调用键触发这里的新检查。
使用不同 ID 的相同操作仍可交出。变更了身份的续读需保留原游标和原业务记录。
只提供 `previous_response_id`、未解析的条目引用或不透明窗口时，仍可能看不到先前动作。
本检查不会替代应用的执行记录，也不保证业务副作用只发生一次。

## 对照结果

[输入与预期](cases.py)结合上次的[终态用例](../serve-structured-dispatch-20261220/cases.py)
和[留存的程序化项目查询](../serve-program-choice-20261216/http.json.gz)。
后者核对已回填子调用和父程序，保留原始 SSE 与存储 GET 的结果。
流的后缀和中断片段、beta 路径及原键查询均为离线构造。
历史响应为版本 792，不能用于识别当前设备版本。

| 每包的读取结果 | 旧包 | 新包 |
|---|---:|---:|
| 仅交出工具 | 3,280 | 960 |
| 异步工具及独立答复 | 480 | 240 |
| 读出项目查询的结构化答复 | 100 | 100 |
| 仅交出本地命令 | 480 | 240 |
| 历史调用键或别名冲突 | 0 | 2,800 |

[Python](read.py) 2.8.1、2.33.0、3.42.1、3.55.1 各分同步及异步，[Node](read.mjs) 6.34.0、7.47.0 各一个入口。
每个入口 434 组，每包共 4,340 组，标准和 beta 各 2,170 组。
按 ID 读取、完整流、数字后缀各 740 组，EOF 后补查 660 组。另有 1,460 组按原键只查，
请求保留原始输入，附加 `q4t_replay_only=true`，本地历史不会发给服务。
[逐组记录](observations.json.gz)含请求顺序、交付状态、游标终态与位置。旧包误收的 2,800 组均被拦截，
其中 240 组还同时阻止交出结构化答案。其余 1,540 组结果完全一致，含 100 组取自同一笔业务的对照。
未解析引用的通过只表示可见部分未冲突。另重放[既有终态回归](../serve-structured-dispatch-20261220/README.md) 6,400 组，观测逐项相同。

## 首审修复

[独立评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/990#pullrequestreview-6428481634)
提出两项反例。[首审包](review-package.json) 来自提交 `43e0f76605849845cf340704e084aa0c97cd5994`，
在新增的 880 组中另行回放。下列 880 组已计入两端的 4,340 组。

- 480 组本地命令。按[原生别名规则](../../../include/q4t/server/local_shell_history.h)，
  同时核对本地命令的条目 ID 与调用 ID。首审包放行全部，修正后拦截两个方向的 240 组冲突。
  新键及单个动作的两种标识相同仍合法。旧结果未给调用 ID 时，保留它给出的条目 ID。
- 400 组在 SDK 传输回调中改写引用或封存前缀的历史副本。首审包误交原键查回的 160 组，
  按 ID 的 240 组已能拒绝。修正后全部拒绝。应用自行发起 GET 后才传给读取器的历史，须由应用在发请求前保存。

[针对性测试](unit.json)包括两端 564 项用例。首次在临时目录试跑时未带入 `receipt_shapes`，
改用完整工作区后通过。首次准备首审包时漏解 LICENSE，完整解包并校验 8 个文件后重跑通过。全程 SDK 内存传输，未启用真实 HTTP、模型或设备发行。

在对应提交的根目录运行 `python3 -IB docs/evidence/serve-call-history-20261220/verify.py` 复核。
重新采集使用 [run.py](run.py)，参数为包含按原路径解包的 `old/`、`review/`、`new/` 的工作目录和 SDK 映射 JSON。
每个 `python-版本` 指向解释器，每个 `node-版本` 指向 openai 模块目录。
