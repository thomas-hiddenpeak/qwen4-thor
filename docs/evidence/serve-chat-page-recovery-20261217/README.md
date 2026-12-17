# 已存 Chat 在分页内存紧张时恢复输入历史

[独立包](readback.json) `88881f8f77fe` 支持 Python 标准库与 Node 的显式缩页。
仓库内的 [OpenAI 和 AsyncOpenAI 助手](../../../tools/serve_chat_storage/python_client.py)
共用 Python 判定。两个入口的[使用示例](../../AGENT_TOOL_CLIENT_2026-11-02.md#从已存-chat-恢复输入历史)
及[配置方式](../../APPLICATION_SERVICE.md#分页读取已存-chat-的文件和录音)均保留默认行为。
设备 rev794 的主备包仍随附 `4a8a30dfd0f3`。此前的独立包
[`e553aeb73ebf`](../serve-reasoning-receipt-20261217/README.md)仍可从对应提交重建。

## 行为

只在恢复整段输入时设置 `shrink_on_pressure=True` 或 `shrinkOnPressure: true`。
单页请求的条数由调用者决定。标准库和 Node 保留整段网络时限，官方 Python
SDK 保留调用方的请求超时。启用后，助手只为本次恢复禁用 SDK 的原样自动重试。
原客户端实例未改写。没有写请求，也不会重新派发工具。

遇到 HTTP 503 和 `error.code=chat_page_memory_exhausted` 时，检查错误正文和响应头。
拒绝按部分回包、多种媒体类型、重复字段、截断内容或达到 64 KiB 的诊断正文缩页。
若服务要求等待、禁止重试或返回其他错误，则直接报告原错误。
保留最后核验的游标和字节余额。取当前页长和已知剩余条数的较小值，
减半取整且最多 16 条。一次恢复最多缩小五次，后续页沿用缩小后的页长。
单条仍超额时交还原始错误。应用可待内存恢复后再次读取完整输入。
调用方若知道原始消息数，应一并提供，以检测表面合法的提前结束。

## L1 证据

- 复用[真实内存拒绝、首条和下一条消息](../serve-dense-chat-page-20261217/README.md)
  及[含拒答与工具的六条历史](../serve-chat-mixed-history-20261212/http.json.gz)。
  单条密集消息可能仍需等待余量恢复。此处将设备记录与构造的错误顺序组合回放，
  未在同一压力窗口重新启动模型。
- [原有行为](prior.py)和新包关闭选项时，四版 Python SDK 的同步、异步入口都向
  模拟服务发送了三次相同的 `limit=100`。另外复核原 40 个同步、48 个异步场景
  和三个独立客户端对照，均与既有结果相同。
- [场景](cases.py)经 Python 标准库、Python SDK 2.8.1、2.33.0、3.42.1、
  3.55.1 的两类入口及 Node SDK 6.34.0、7.47.0 回放。共 347 项、920 次模拟 GET，
  77 项读回原始输入，264 项按预期拒绝，6 项在缩页后取消。第 4 条为工具调用，
  第 5 条为其结果。已知总数为 6 时，第 2 页拒绝后的页长从 4 降至 1，游标未变。
  回放同时覆盖关联错误、越权、429、存储拒绝、重复错误码、等待指示和错误正文超限。
- 361 项受影响测试通过，另核对语义来源摘要。测试中的本机回环 HTTP 受租约保护。
  未加载模型、执行真实工具、更新设备登记或追加性能测试。
  [原始结果](checks.json.gz)含用例与逐请求参数、测试日志及租约状态，移除了锁的绝对路径。

在仓库根目录运行 `python3 -IB docs/evidence/serve-chat-page-recovery-20261217/verify.py`
核对来源、查询顺序和计数。按[独立包交接](../../SDK_METHOD_COMPATIBILITY.md#选择和核验客户端)
从同一提交重建后，可向 [matrix.py](matrix.py) 依次传入已固定的 SDK 路径清单、
装有项目 schema 依赖的 Python、独立包解包目录和新的输出目录。
[Python 回放](read.py)和 [Node 回放](read.mjs)均替换了网络传输。
