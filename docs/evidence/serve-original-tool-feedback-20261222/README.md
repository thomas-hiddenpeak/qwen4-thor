# Responses 原始工具反馈与丢回执恢复

[#1321](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1321) · L1 客户端 · [操作与回退](../../SDK_METHOD_COMPATIBILITY.md#工具回填丢失回执)

[独立包清单](readback.json) `f399a79c3017b42d41814d7f89694da6423ca6359461beeb28cb9de2ff23b3a1`。
仅修改 Python 和 Node 的 Responses 读取器。先前的 [`b4f04eb5d4a2`](../serve-chat-tool-controls-20261222/README.md)
能组装最简结果，但会拒绝带合法可选字段的提交。回退时为这些写入保留新助手、原件和原游标。
单次写入助手仍取同版源码。设备 rev794 和已签发任务不变。

## 核对范围

按原始调用核对明确的 `call_id`、类型、函数名、命名空间、程序归属和完整结果。
直接调用允许显式 `caller`。函数的生命周期状态和空选择项按[输入合同](../../../src/server/contracts/openai_item_types_v1.json)检查。
[存储](../../../src/server/responses_state.cpp)会给一些字段补默认值或移除空值。
提交副本保留输入时的写法和顺序。只有上游可信记录能确认原提交时选择的状态、身份和授权。
状态不证明业务执行成功。没有明确调用 ID 或已有条目时，保留现场按 [#1322](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1322)核对。

[派生样本](feedback.py)复用[原始回放](../serve-tool-followup-recovery-20261221/README.md)的调用、录制数据、写入和查询驱动。
在版本查询里单独改变 5 个字段。拒绝读取的样本同时构造了允许错误的工具输出合同、反馈和类型化回答，未把历史版本号当作拒绝后的结果。
视频回填沿用实际反序提交和断流位置。文档追加按原命名空间核对，另有程序、异步、并行和冲突反例。
首次尝试在旧文档投影样本的 `reasoning.context` 处停止。原投影仅复制请求的 `effort`，
派生样本补入同一档位的已录制完整回复设置，保留原样本与读取器的默认值检查。

## 结果

[记录](observed.json.gz)含 41 份派生样本。旧包两端在查回前均拒绝所有原始样本，含复用同一有效正文的故障变体。
新包用 Python 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，以及 Node 6.34.0、7.47.0 各跑 70 例。
Responses 分普通与 beta，会话追加走原路径。

| 判定 | 数量 |
|---|---:|
| 结构化回答，含 40 个类型化的拒绝反馈回答 | 180 |
| 已确认追加 | 40 |
| 本地改动，查回前停止 | 400 |
| 拒绝错误回答类型或回执目标 | 80 |

每例只有一次模拟首发。另有 240 次使用相同操作键和 `q4t_replay_only` 的 POST 查询、60 次 GET。
核对原路径、选择器、完整正文、顺序和游标。没有实际网络、工具、模型或生产写入。
在提交根目录执行 `python3 -IB docs/evidence/serve-original-tool-feedback-20261222/verify.py` 可离线复核。
需要重建时，向该脚本另传 SDK 环境清单和私有工作目录，工作目录内 `old` 与 `new` 为经核验的两个解包目录。
脚本用内存传输，输出到工作目录下的 `observed.json.gz`，选择空的输出位置。
