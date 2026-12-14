# Node 客户端如何识别工具调用的后续分片

使用 Node 接收流式工具调用并据此执行工具时，请使用[源码客户端](../../../tools/examples/js/chat_client.mjs)。rev782 两份包内的 Node 读取器都把后续分片中显式为 `null` 的调用 ID、类型或载荷当作省略。Python 会拒绝这类分片。如果部署只允许使用随包客户端，修复随下一次综合发行提供。设备服务程序、Python 任务与迁移许可均保持原状。

## L1 验证

使用[单工具](../serve-tool-stream-20261108/business-01/tool.wire)和[并行工具](../serve-tool-stream-20261108/business-01/parallel.wire)的原生报文。共 54 个 JSON 事件，含 3 次项目资料读取。两份原件均正常。只在副本中给指定调用插入一个后续分片，保留全部原参数、用量与终态。检查整个批次的计划和调用顺序，不执行工具。这里的异常均为构造的反例。

| 情况 | 组合数 | rev782 与 #548 的 Node 读取器 | 修复后 Node 与现有 Python |
|---|---:|---|---|
| 原件或重复相同身份 | 5 | 返回原计划 | 返回原计划 |
| ID、类型或载荷显式为空 | 9 | 误返回计划 | `ProtocolError` |
| 工具数组中的元素为空 | 3 | `TypeError` | `ProtocolError` |
| 改写 ID 或类型 | 6 | `ProtocolError` | `ProtocolError` |

两版官方 SDK 分别经项目客户端与内存 Fetch 回放全部 23 例。每个反例只发起一次模拟请求，保留原始错误报文且不自动重试。独立单测覆盖函数、自定义工具、参数原文保留模式与无效选择项。项目未发起真实 HTTP、模型启动或发包。

[逐项观测与来源摘要](observations.json) · [请求回放](replay.mjs) · [固定输入与验收记录](change-validation.json)

在仓库根目录执行 `python3 -IB docs/evidence/serve-chat-stream-identity-20261214/verify.py` 可复核 Python 与 Node 原始报文解析、两份历史读取器的结果和 SDK 记录。在命令后加本地 SDK 安装目录和版本号 `6.34.0` 或 `7.47.0` 可重放对应 SDK。历史审核和 Evals 的原始证据绑定 [#548 的合并提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/25595bf27c1d32a6c493934abd9dcb0105fea738)，请在该版本运行其校验脚本。
