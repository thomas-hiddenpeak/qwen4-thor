# Responses 工具与结构化回答的任务核对

2026-12-20 · [#1017](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1017) · A01、A07、A12、Q01 · L1

旧版通用读取器收到相同响应 ID 和工具声明时，可能把带其他任务标签的调用交给应用。
在[已录制的项目查询](../serve-project-receipt-recovery-20261217/README.md)中，分别改动 `metadata`、`store` 和 `background`，原 Python 读取器三次都交出调用。
项目示例的手工认领和按键查回已有独立核对，继续保留。

## 怎么使用

将原始请求交给 Python 或 Node 的通用读取器。明示的任务标签、保存选项与后台模式从读取开始固定。
对象成员顺序不影响标签。按[原生计划](../../../src/server/responses_plan.cpp)，显式 `null` 分别取 `{}`、`true`、`false`。
带 `created_at` 的[原生快照](../../../src/server/responses_output.cpp)须返回对应字段。精简通知可以省略字段，给了值就要相符。
通用读取器无法证明调用方未提供的原选项。按键查回仍用完整原请求核对所有三项，包含省略时的默认值。

发现冲突就停止使用输出，保留原操作与已确认的游标，不派发工具、不重发写请求。按键查回尚未建立可信 ID 时，不能采用冲突回包的 ID。
[生成独立包](../../SDK_METHOD_COMPATIBILITY.md#生成与复核独立包)并比对[八文件摘要](readback.json)。
版本 `6fc2bc7726b8` 只替换两种语言的 Responses 读取器。回退到 [`8758cc57df03`](../serve-response-tools-echo-20261220/README.md) 时由应用另查三项。
在途任务保留签发版本。rev794 和主备包内置客户端未变。

## 核对范围

[对照程序](verify.py)复用原生函数、自定义工具和 [JSON 发行号回答](../serve-program-choice-20261216/README.md)。
用两版独立包、四版 Python 的同步及异步客户端、两版 Node 客户端配合内存传输，分别检查标准与 beta 查询。
保留原始回包对照，另构造显式缺省、键顺序、字段变化和字段缺失，覆盖开场、进度、终态、流结束后同 ID 读取、直接读取和按键查回。
首版驱动预期所有错误都带响应 ID。按键查回尚未建立 ID 就遇到冲突时，现核对 Python 的 `None` 和 Node 的 `undefined`。已知 ID 的检查保持原样。

[#1018 首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1018#pullrequestreview-6429402610)指出两处遗漏。
Python 3.55.1 的精简投影只在 `model_extra` 保留 `store` 时，首版仍交出工具。现在同时核对 SDK 附加字段，
原始字典仍只用顶层值。另在首帧即终态时，冲突曾使空游标先绑定错误 ID。两端均在绑定前核对选项。
保留初版 3,420 组对照和 240 项既有工具结果，新增 320 组精简投影，覆盖开场、进度、终态和同 ID 取回，
逐项检查 `store` 为 true、false、显式空值或未提供的情形。

| 两版配对结果 | 数量 |
|---|---:|
| 旧版交出调用或回答，新版阻止 | 1,240 |
| 两版均拒绝错误的查回 | 1,440 |
| 两版均保留合法回包 | 1,060 |

另核对 240 项原有工具结果。CI 可用 `python3 -IB docs/evidence/serve-response-operation-20261220/verify.py` 核对[离线观测](observations.json.gz)和源文件。
重采时提供私有工作目录及 SDK 路径清单两个位置参数。工作目录放置 `old.tar.gz`、`new.tar.gz` 和对应解包目录 `old`、`new`。
清单以 `python-版本号`、`node-版本号` 分别映射到 Python 解释器和 Node 的 OpenAI 包目录。
本次无模型启动、网络传输、真实工具执行或设备发行。
