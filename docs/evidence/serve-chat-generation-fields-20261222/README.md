# Chat 生成字段与按键查回

[#1302](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1302) · A01、A07、A12、Q01 · L1
基线 `8f128504928a8b0d05da71d113465626e18870fa`。[当前独立包](readback.json) `bd5e79c644ed`，回退 [`ffd026653b63`](../serve-chat-citation-offsets-20261222/README.md)。应用请[保留原始回包](../../SDK_METHOD_COMPATIBILITY.md#核对-chat-生成字段)。

## 确认一次工具调用

[输入](cases.py)沿用[项目查询](../serve-tool-stream-20261108/business-01/auto-json.wire)的调用 ID 和参数字符串，核对对话续接时按原 ID 回填固定结果。没有重新执行工具。对照副本另构造正文、拒答、音频、审核和用量明细，每次仅改变一处数字。共 32 个位置、207 组，含 9 组仅在 SSE 出现的工具序号。

| 每个包的检查 | [上包](old.json.gz) | [本包](new.json.gz) |
|---|---|---|
| JSON 1,188 次 | Python 误拒 152 次 | 符合预期 |
| 分段 SSE 1,242 次 | Python 误拒 168 次 | 符合预期 |
| 按键查回 Chat 元数据写入回执 1,980 次 | Python 误拒 560 次，Node 误收 62 次 | 符合预期 |

[Python](read.py) 和 [Node](read.mjs) 在本机直接读取 JSON、SSE。回执经 Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 同步与异步以及 Node SDK 6.34.0、7.47.0 的进程内传输，每次只允许一次带原键、原路径和 `q4t_replay_only` 的 POST。新包接受 2,252 次、拒绝 2,158 次，涵盖等值小数、指数、正负零、极小非零、舍入、非整数和布尔值等情形。未访问在线服务，未启动模型。

首轮 Node 断流夹具漏传请求的 `logprobs` 开关，按协议被拒绝。补齐夹具后核对正负零和真实变更。另有 104 项相邻引用检查的错误文本在初版改变，调整原始数字预检次序后，[本包复验](adjacent.json.gz)与[上包记录](../serve-chat-citation-offsets-20261222/new.json.gz)的 1,000 项逐项一致。音频续聊保留原件。连续的对数概率另由 [#1304](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1304) 处理。

[首轮评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1305#pullrequestreview-6456006796)发现双端对超长数字和越界指数的处理不同。按[原生整数规则](../../../src/server/output_schema.cpp)核对原始指数，避免小数位数改变指数边界。另检查 16,384 与 16,385 字节的数字。旧版 Node 的回退解析保留原字面量，额外工具声明仍按声明范围检查。10 项定向测试通过，复验本包 4,410 项和相邻 1,000 项，沿用上包未变的记录。

## 复核

在本提交根目录运行 `python3 -IB docs/evidence/serve-chat-generation-fields-20261222/verify.py`，复核包内八个文件摘要、逐项十进制判断、两包回执和引用记录。重新采集时用[驱动](collect.py)，参数依次为本地 SDK 路径表、包含 `old` 与 `new` 解包目录及同名前缀归档的工作目录、`old`、`new` 或 `adjacent` 之一和新的输出路径。工作目录与输出均放在 `.q4t-work/`。
