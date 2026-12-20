# 已存 Chat 整轮恢复先核对原始输入

[#1091](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1091) · A01、A08、A12、Q01 · L1 · [使用说明](../../AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)

## 交付和迁移

[本次八文件独立包](readback.json)的 SHA-256 为 `73d5328861a9672b9e8aed7df7bd71cab58f74a1a878efb75083a522700449a5`。
Python SDK 的同步与异步入口另取同版 [python_client.py](../../../tools/serve_chat_storage/python_client.py) 和仓库依赖。
[前版](../serve-mcp-mixed-resume-20261221/README.md)为 `dd86db4fe97460d5e3dbfc1a5356313f083b1c8ee9c87b54def254beb4f6d131`。
回退时由应用核对原件、历史标识和工具账本。缺证据时保留未决，不重发创建或重做工具。

在调用 `stored_turn`、`storedTurn` 或 Python SDK 的整轮助手时，优先同时传入原始请求和创建时保存的历史标识。
原输入完全丢失时须提供事先核实的标识。第一次读取后才得到的标识无法排除同名重建。
单独查看详情和消息页的入口保持原行为，不能单凭查询结果决定恢复工具执行。
已登记 rev794 缺少这项历史标识，仍需使用唯一完成 ID。没有更换设备程序。

[原生存储](../../../src/server/chat_storage.cpp)会给合法省略的名字及正文填入空值，
公开页可从拒答片段合成说明，并保留投影前的媒体分段。客户端按这些规则核对。
工具列表、推理别名和音频引用先按原件比对。交出消息前才转换为适合续答的形式。
使用请求构造器时保存构造后的正文，整段语音回包不能充当已经发送的音频引用。

## 验收结果

[70 组场景](cases.py)通过 Python 独立入口、4 版 Python SDK 的同步与异步入口、
2 版 Node SDK 的异步入口各测新旧客户端。共 770 组配对[记录](observations.json.gz)。
仅用进程内模拟传输，核对每次 GET 的路径、游标、条件和数量，禁止实际执行工具。
所有成功路径还比对返回的完整助手消息和还原历史，原请求保持不变。

| 每个入口的结果 | 场景数 | 行为 |
|---|---:|---|
| 合法恢复 | 27 | 包含真实项目工具、跨页拒答、显式空值、旧式函数、视频、音频 ID 和已知标识 |
| 新拦截 | 25 | 省略、空值或空数组在续答转换后相同，保留的原件不同 |
| 读取前新拦截 | 5 | 完整语音回包两例，原输入和可信标识同时缺失三例 |
| 既有拒绝 | 13 | 标识变更、错误历史、错序、调用参数、工具结果、视频来源与时间不符 |

[同名重建](../serve-chat-history-guard-20261217/README.md)两条实机记录使用相同完成 ID，分别回答 42 和 43。
旧包在调用方丢失输入和标识时会交出当前轮。新包在首个 GET 前停止，旧标识遇到错误详情时也拒绝。
[真实项目查询](../serve-chat-mixed-history-20261212/http.json.gz)采集早于历史标识，回放补入固定标识。
工具调用和最终消息取自原记录。字段变体、跨页标识切换与媒体替换使用构造的输入页，不声称这些请求都实机执行过。

首次整理时发现测试副本共享原件，已分开保存。首轮 SDK 回放沿用录制时的两页，实际请求分别指定 2 和 10 条。
固定请求 4 条时，SDK 正确拒绝了只有 2 条的首个非末页。正式对照固定每页 2 条，
原始首页不动，余下四条按原顺序分两页。另复核[旧有记录](regressions.json.gz)，
独立入口 54 组和 SDK 272 组的请求与结果均未改变，包含短页、取消、超时与内存压力缩页。

[CPU 探针](probe.json)对 Chat 和预检分别核对 63 组，其中 52 组通过，2 组完整音频被拒绝，
4 组合法音频 ID 等待私有解析，4 组视频因探针未开启媒体被拒绝。这些视频只验证客户端对公开页的还原。
还原同名重建的请求时，原记录未保留取消凭据。保留首次 `cancel_token` 拒绝，另用离线测试值核对通过路径。
没有把这些拒绝计入模型执行或媒体验收。

首次变更检查发现[语义清单](../../serve-input-semantics-v1.json)的两份客户端来源过期。
对照主线确认内容审核回执检查未变，生成结果仅更新这两份文件的摘要。

## 离线复核

在对应提交运行 `python3 -IB docs/evidence/serve-chat-stored-turn-wire-20261221/verify.py`，
可复核回放结果、来源与客户端摘要。重新采集时将两个独立包解至同一工作目录的 `old`、`new` 子目录，
把各版源码的 `tools/serve_chat_storage/python_client.py` 按原相对路径分别放入对应目录，
并在工作目录保留 `old.tar.gz`、`new.tar.gz`。SDK 版本与路径键见 [verify.py](verify.py)。
工作目录须在 `.q4t-work/` 下，重采记录只写工作目录。

```bash
python3 -IB tools/serve_protocol/build_probe.py --output "$w/native"
python3 -IB docs/evidence/serve-chat-stored-turn-wire-20261221/verify.py "$w" "$SDK_PATHS" "$SCHEMA_PYTHON"
```
