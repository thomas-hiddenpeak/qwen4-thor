# 创建请求失联后的六版 SDK 行为

2026-12-17，L1。基线见[主线提交](base.txt)。[按 SDK、格式和场景筛选](matrix.csv)。
在[方法索引](../serve-eval-client-contract-20261207/matrix.csv)的两项 POST 上补充恢复场景，
方法总数、实机声明数、设备默认 rev792 和回退包均未变化。

| 场景 | 既有 Thor TLS | 离线 SDK 回放 | 变体与反例 | 如何处理 |
|---|---:|---:|---:|---|
| 已存 Chat，JSON 或 SSE | 2 | 10 | 0 | 409，原请求结果未知，按已知 ID 查存储 |
| 无键 Responses，后台 JSON 或前台 SSE | 2 | 10 | 0 | 409，结果未知，不补发创建 |
| 有键 Responses，后台 JSON 或前台 SSE | 2 | 10 | 0 | 本组恢复同一 ID，最终回答 42 |
| 有键 Responses，显式只查询 | 0 | 50 | 90 | 单次发送，校验完成、未决、错误和异常回包 |

## 如何使用与复核

1. 在表中选择 SDK 版本、接口路径和 `operation`。`automatic_retry` 是一次 SDK 创建调用，
   `http_attempts` 为两次发送，`retry_counts` 为 `0 1`。`lookup_sync` 和 `lookup_async`
   各只发送一次。Python 四版有同步和异步，Node 两版仅异步。`invalid` 表示客户端拒收。
2. 默认关闭创建自动重试。需要回执时，首次请求前保存唯一键、原正文和所选租户。
   断线后按[独立客户端说明](../serve-responses-receipt-client-20261217/README.md)查询。
   新版原生入口与引擎需配套部署，代理需保留重试标记和键。rev792 不具备该保护。
3. 从仓库根目录执行以下命令。核对只读已归档输入，无须安装 SDK 或运行服务。

~~~sh
python3 -IB tools/serve_audit/creation_recovery_matrix.py --check
python3 -IB tools/ci/selected_unit.py tools/serve_audit/test_creation_recovery_matrix.py
~~~

省略 `--check` 则输出 CSV。失败时核对[原始输入摘要](change-validation.json)、[回放记录](replays.json)
和[检查结果](tests.txt)。不要重写旧设备记录。移除本次补充表不影响已交付服务与客户端。

## 证据边界

- `thor_tls` 来自[已存 Chat](../serve-chat-creation-replay-20261217/README.md)、
  [无键 Responses](../serve-response-creation-replay-20261217/README.md)、
  [有键 Responses](../serve-responses-creation-receipt-20261217/README.md)的 3 组独立实机记录。
  每组 Python 3.55.1 走 JSON，Node 7.47.0 走 SSE。测试传输在服务已处理后向 SDK 隐去首次回包，
  无真实断网。对照同一租户、原文、键、重试序号和前后 token 计数。每次重试均未增加生成量。
  有键流关闭混淆，10 帧逐字节相同。未覆盖键过期后的再次创建。
- `offline_sdk` 的 30 组自动重试补足其余版本和格式。离线驱动为本目录的 `chat`、`response`、
  `keyed` 三对 Python 与 Node 文件。SDK 的模拟传输先报读取失败，再接收对应实机响应。
  保存各次请求的路径、序号、规范化 JSON 正文及测试键摘要，另存回包字节摘要与 SDK 结果。
  Chat 驱动在发送处断言固定路径。这里统计 SDK 行为，未产生额外实机请求。
- 显式查询复用[14 项用例](../serve-responses-receipt-client-20261217/cases.py)
  与[逐次结果](../serve-responses-receipt-client-20261217/results.json)。
  `completed`、`sse`、`removed`、`queued` 和 `working` 使用实机原回包。
  后两种取自创建和轮询，验证读取器识别未决状态，不代表实机查询刚好遇到这些状态。
  `offline_variant` 还包括改换状态码、标识、选择或请求条件的对照，即便沿用原响应字节也单列。
  没有把显式查询的实机协议检查重复计为独立客户端实测。
