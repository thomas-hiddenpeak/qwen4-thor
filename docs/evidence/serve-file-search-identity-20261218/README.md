# Responses 文件检索的身份一致性

2026-12-18，L1。只更新独立包的 Python 和 Node Responses 读取器。其余六个文件与[前版](../serve-chat-citation-history-20261218/README.md)逐字节相同。独立包可以搭配 rev794，未替换设备主备包。

## 使用

同一响应内，一个原生文件 ID 对应一个文件名。可以命中同一文件的多个片段，各片段的正文、属性和分数可以不同。隐藏命中内容时，仍核对原生 ID、标记、Unicode 结束位置和名称一致性。需要证明引用属于前面的命中时，请在 GET 选择 `file_search_call.results`，并将同一选择传给读取器和断流补查。详见[读取示例](../serve-file-search-receipts-20261216/README.md)。

在已核验提交根目录执行 `python3 -IB tools/ci/client_handoff.py --build`。使用 `--check` 加包路径核验。[八文件清单](readback.json)对应的 SHA-256 为 `d2d0161eb736205b19dd269e74d40adc29a846f9a0d13643acae04fa0d41587d`。

## 对照

[样本生成器](identity_cases.py)使用[既有原生记录](../serve-file-search-receipts-20261216/cases.py)，在独立包的读取端对照。沿用官方 SDK 的[Python 本机传输](../serve-file-search-receipts-20261216/worker.py)和[Node 本机传输](../serve-file-search-receipts-20261216/worker.mjs)。本次没有发送真实业务请求或启动模型。

| 六个 SDK 版本各回放 26 组 | 前版 | 本版 |
|---|---|---|
| 原始 JSON、SSE、已存读取和合法多片段等 11 组 | 接受 | 接受 |
| 隐藏结果后伪造文件 ID，或同一文件在不同片段、调用或引用中改名，共 12 组 | 误收 | 拒绝 |
| ID 超长及两组工具次数超限 | 拒绝 | 拒绝 |

双调用样本起初沿用了原请求的单次限制。保留两组超额反例，另在请求和响应都允许两次调用的条件下核对相同名称与冲突名称。完整 SSE、位置 1 续读及丢失终态后的补查中，伪造内容也会同步改写正文和引用偏移，排除只靠字段不一致被拦截的情况。读取器拒绝时游标仍在 1，未提交终态。

[156 组新旧对照](observations.json.gz)使用 Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0。共修复 72 次误收。[480 项回归](reports.json.gz)包括 Python 227 项、Node 215 项及生成合同 38 项。在本提交执行 `python3 -IB docs/evidence/serve-file-search-identity-20261218/verify.py` 复核。其他工具、私有供应商和故障组合仍见[交付队列](../../DELIVERY_QUEUE_2026-12-12.md)。
