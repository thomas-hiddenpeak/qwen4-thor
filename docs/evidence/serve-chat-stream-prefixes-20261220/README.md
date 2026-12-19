# 已存 Chat 断流后的原键查回

2026-12-20 · [#947](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/947) · A01、A08、A12、Q01 · L1

## 客户端如何使用

首发已开启 `store=true` 且保存了请求和幂等键时，先核对服务的
`application_state.stored_chat_creation_receipt`。
把从流开头起保存的原始字节传给 Python 的 `recover_stored_completion(..., received_sse=...)`
或 Node 的 `recoverStoredCompletion(..., { receivedSse })`。调用助手时传入原键和**未修改的首发参数**。
助手自动添加 `q4t_replay_only=true`，手工预加会被助手拒绝。直接用 SDK 或 HTTP 只查询时自行添加该标记。
若尚无完整的选择事件，保留已收字节，省略片段参数。此时助手无法比对首发片段。
重建流从头读取，切勿续拼旧片段。
校验完整答案后再按原业务操作和工具调用 ID 核对本地执行记录，避免重复执行。
查询结果未知时保留原请求、键和已收字节，见[实际创建及查回](../serve-chat-creation-receipt-20261217/README.md)。

## 哪些场景有原始查回回包

| 样本 | 首发帧 | 重建帧 | 对照来源 |
|---|---:|---:|---|
| 数字 42 | 6 | 5 | [真实原键查询](../serve-chat-creation-receipt-20261217/observation.json.gz) |
| 读取发行记录的严格工具调用 | 6 | 5 | 同一实机记录中的 `tool-first` 和 `tool-lookup` |
| 两个带概率的候选 | 10 | 10 | [原始流](../serve-chat-storage-prefix-20261109/business-01/stream.wire)与[同一次存储结果](../serve-chat-storage-prefix-20261109/business-01/stream-stored.wire) |
| 两个并行调用 | 37 | 7 | [项目查询](../serve-tool-stream-20261108/business-01/parallel.wire) |
| 拒答 | 18 | 5 | [受管服务](../serve-refusal-managed-business-20261112/version-business-01/execution/native-refusal.wire) |
| 中文文本与 PCM16 语音 | 29 | 14 | [既有音频记录](../serve-chat-audio-output-http-20261118/records.tar.gz)内的 `chat-http-06/python.wire` |

帧数包含 `[DONE]`。复用[原生探针](../serve-chat-creation-receipt-20261217/replay.cpp)及
[#942 的库](../serve-audio-refusal-citations-20261220/units-link.json)，通过本地 socketpair 调用
`SendChatReplay`。前两份重建正文与原查回正文逐字节相同。后三份从首发流组装公开结果。
后四组使用本地测试键、固定流选项和存储开关，拒答采用夹具请求。它们只核对重建与读取，
没有对应的原键查询实机结论。没有发出网络请求、执行工具、写入服务状态或合成语音。

## 验收与复核

Python 标准库助手及 Node 6.34.0、7.47.0 各通过 106 个完整帧边界和 1 个中文字符中间断点，
各拒绝 31 个已收字段冲突及 24 个终态反例。涵盖两次调用的 ID、名称、参数，第二候选的概率，
拒答、语音标识、转写、音频数据、过期时间、结束原因和用量。每例只发一次只查询请求到内存传输，
逐项检查原键、请求体和目标路由。Python SDK 2.8.1、2.33.0、3.42.1、3.55.1 各自解码六对流，
共 48 次，逐帧与报文比对。冲突拒绝由项目助手保证。

在本提交根目录运行 `python3 -IB docs/evidence/serve-chat-stream-prefixes-20261220/verify.py`，
重跑 Python 助手并比对[结果摘要](results.json.gz)，其中包含 Python SDK 的帧数和 Node 的逐项判定。
加 `--environments FILE` 可本地重跑六版 SDK 及逐帧比对。显式配置不全时命令失败。
JSON 文件按 `python-版本号` 指向解释器，按 `node-版本号` 指向 SDK 安装目录，只使用受信任的本机配置。
[链接清单](replay-link.json)记录原生库、探针和版本。回退这组复核资料不会影响现有客户端或设备。
未新增 GPU、故障恢复实机、长稳或听感验收。
