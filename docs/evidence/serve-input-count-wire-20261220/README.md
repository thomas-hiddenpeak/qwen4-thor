# 核对 Responses 输入计数与压缩的原始回包

[#1065](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1065) · A07、A12 · L1。2026-12-20 在 Thor 上做内存回放，21 日接续核对。
基线 `0d7fff592`。按[手册](../../SERVE_ACCESS.md#核对-responses-初始输入计数)使用[同版源码助手](helpers.json)。
服务、独立客户端和 rev794 双包未变。回退到基线时，调用方须自行核对计数原文，在 Node 压缩与续答前分别使用一次性副本。

## 数据和结果

* [真实 CSV 表头](../serve-file-integration-business-20261110/new-sheet-count.http.json)与
  [计数正文](../serve-file-integration-business-20261110/new-sheet-count.wire)按正文 SHA-256 对齐。
  初始计数 477。另有 1 步准备，输入 379、输出 169，按该请求结算。这条历史证据只核对手册用量语义。
* [输入](cases.py)复用[空请求](../serve-input-tokens-business-20261110/business-02/default-empty.wire)的 47、
  [文本请求](../serve-input-tokens-business-20261110/business-02/default-task.wire)的 68，
  以及[普通与 beta 原始压缩窗口](../serve-compact-retained-20261220/https.json.gz)。
  两份计数来自普通路由，同时用于验证 beta 客户端解码。零、精确指数、坏回包和故障均为构造样本。
* [Python](probe.py) 2.8.1、2.33.0、3.42.1、3.55.1 同步和异步，[Node](probe.mjs) 6.34.0、7.47.0。
  各用静态密钥夹具，除 Python 2.8.1 外另用工作负载身份夹具。令牌交换在进程内模拟。
  [观察](observed.json.gz)共 18 种调用方式。每种计数 46 例、压缩 24 例，共 828、432 例。
  每例严格一次 POST，核对原请求 JSON、选择器、前缀、身份和客户端配置。分别验证完整与部分回包、
  重复字段、长度、媒体类型、307、401、429、503 和断线。压缩成功时逐项比对整个窗口。
* 另有 116 个对照。直接取 SDK 已解码计数的 108 例中，重复字段、略大于 68 的小数和 206 都读到 68。
  SDK 的解码结果不足以证明满足 q4t 的原文要求。Node 旧示例的 8 例 401 中，静态密钥 4 例各发一次，
  扩展到工作负载身份的 4 例各发两次。两次的 SDK 重试计数均为零。
* Python 34 项和 Node 30 项单元通过。Node 24.18.0 下两版 SDK 的[手册示例](types.mts)通过严格类型检查。
  [示例回放](example.mjs)每版 24 例，沿用实机的输入与返回窗口，省去原请求的 instructions，续答为模拟。
  首跳失败不续答，第二跳失败不重发。两跳都使用新副本，下一跳只发原窗口的 output。
* [离线复核](verify.py)把路径、方法和版本对齐[恢复索引](../serve-conversation-pages-20261220/sdk.csv)的 24 个组合。
  计数和压缩均无原结果回执。未验证新服务、真实身份账号、外部代理或新的模型输出。没有增加恢复覆盖或重跑 GPU。

## 复核

从仓库根目录运行 `python3 -IB docs/evidence/serve-input-count-wire-20261220/verify.py`。
可选 `--sdk` 传入六个版本到 Python 解释器或 Node 的 openai 包目录的 JSON 映射。
用上述源码目录的两组 write_client 和 stream_client 模块与声明、types.mts、example.mjs
放到可解析对应 SDK 的独立目录。以 `tsc --strict --noEmit --skipLibCheck --target es2022 --module nodenext --moduleResolution nodenext types.mts`
核对类型，再用 `node example.mjs <压缩窗口的原始文件路径>` 复核续答。
