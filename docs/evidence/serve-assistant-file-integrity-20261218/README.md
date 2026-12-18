# Assistants 流中的文件引用和导出路径

2026-12-18，L1，A08、A11、A12、Q01、Q02。独立包 `c27d2eaf93ed` 可配合 rev794。交接方式见[客户端核验](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)，[八个文件的摘要](readback.json)中只有两个读取器与前包不同。

## 问题和处理

在[项目资料检索原始流](../serve-assistant-search-citations-20261213/README.md)中，引用原先落在第 183 到 227 个 Unicode 码点之间，左闭右开。若同时改写增量和终态，旧读取器能把答案开头三个普通字符也认作文件引用。现在两个入口均核对以下规则。

- 按原生 `file_` 对象 ID 规则检查 `file_citation` 和 `file_path`。导出路径要有可见正文。
- 引用的文字必须是对应的 `[file:文件ID]`。旧消息的空标注只能紧接该文件标记。保留原始 SDK 消息。
- 每段内，同一引用末端或同一导出起点只能标注一次。同一文件可出现在不同位置，允许倒序标注。字符位置按 Unicode 码点计算。

## 离线对照

[21 个输入](citation_cases.py)使用同一条 Thor 原生流及其变体。复用已有 [Python](../serve-assistant-stream-binding-20261214/replay.py) 和 [Node](../serve-assistant-stream-binding-20261214/replay.mjs) 隔离传输，逐次核对请求和返回。Python 2.8.1、2.33.0、3.42.1、3.55.1 的同步和异步入口加上 Node 6.34.0、7.47.0，共十个入口。

| 每入口 | 旧包 d2d0161eb736 | 新包 c27d2eaf93ed |
|---|---|---|
| 6 项有效输入，含原始流、旧定位、重复文件不同位置、逆序、最大 ID 和导出路径 | 全部接受 | 全部接受 |
| 13 项错误，含普通文字、偏移、重复标注、ID 和空路径 | 全部误收 | 全部拒绝 |
| 2 项原有错误，含仅增量修改和标记与 ID 不符 | 全部拒绝 | 全部拒绝 |

[210 组对照](observations.json.gz)中修正 130 次误收。另有 [590 次历史 SDK 回放](../serve-assistant-content-20261215/README.md)的结果保持一致，[484 项测试](reports.json.gz)通过。首次并行外层退出码为 1，三套测试各自记录为 0，历史输出完整。独立采集两项退出码均为 0，历史输出与首次相同。外层非零原因未确定。运行 `python3 -IB docs/evidence/serve-assistant-file-integrity-20261218/verify.py` 可核对输入、结果和文件摘要。

本次没有访问真实网络服务、加载模型或更换设备包。上述检查针对 q4t 原生 Run 流，不能证明文件存在、访问已授权或答案属实。下次综合发行再核对随包版本。
