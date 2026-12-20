# 核对四类任务的首次取消

[使用方法](../../SDK_METHOD_COMPATIBILITY.md#首次取消后台任务) · [逐版本指引](guide.csv) · [输入与结果](change-validation.json)

## 交付

#1107，A08、A09、A12，L1。使用完整源码中同一版的 [write_client](helpers.json)。
这三个文件不进 Chat 和 Responses 八文件包或设备 rev794。本次没有联网请求、启动模型或改变任务状态。
返回值只回答原任务当时处于什么状态。即使收到 `cancelled`，也不能证明由哪一次请求触发。

| 任务 | 200 时接受的原生状态 | 其他情况 |
|---|---|---|
| Batch | `cancelled`、`cancelling`、`finalizing` | 最后一种可能已有持久化失败决定。其他终态冲突返回 409 |
| Evals 运行 | `canceled` | 保留路径中的评测 ID 和末尾的 `/cancel`，已完成或失败返回 409 |
| Threads 运行 | `cancelled`、`completed`、`failed`、`expired`、`incomplete` | 执行器等待当前响应排空。尚未完成时可以在 GET 观察到活动状态 |
| 向量库文件批次 | `cancelled`、`in_progress`、`completed`、`failed` | 取消请求可先登记，已有终态按原值保留 |

路径及状态依据为本次回执绑定的原生源码。Threads 与向量库使用 `OpenAI-Beta: assistants=v2`。
重试、认证重发、跳转及查询选项由一次性客户端约束。错误保留原始请求和未决状态。
只有应用显式调用[事后查询](../serve-cancellation-readback-20261220/README.md)时才会发 GET。

## 有界检查

从[历史资源](../serve-cancellation-readback-20261220/cases.py)派生受控输入。完整历史对象、
裁剪的身份与状态、人工损坏的回包和示例路径均保留在 [cases.py](cases.py) 的构造逻辑中。
Python 四版各跑同步和异步，Node 两版各跑一个入口。均使用固定测试密钥，
支持工作负载身份的版本另用内存令牌交换。共 18 种入口与身份组合，各 171 例。

| 观察 | 数量 |
|---|---:|
| 已取消、仍在处理、其他终态 | 180、90、126 |
| 拒绝错误回执，包括错误父对象、重复字段、拼写、状态冲突、部分响应 | 1,656 |
| 307、308、401、404、409、429、503，每类 72 | 504 |
| 丢失回包后停止 | 144 |
| 丢失回包后应用另发一次 GET，已取消、处理中、其他终态 | 108、72、126 |
| 多余查询参数，发出前拒绝 | 72 |

[实际回放](observed.json.gz)共 3,078 次，逐次核对方法、目标、参数、尝试序号和 Beta 头。
[原指引](../serve-single-result-guide-20261221/guide.csv)的 120 行事后策略保持不变。
新增 24 个首次发送组合，合计 90 个。每个发送入口与身份抽核正常、错误和断线各一条，
指引选中记录共 810 条，含新加入的 216 条。没有增加丢失写入的成功凭据。

以下命令在仓库根目录复核。配置 `SDK_MAP` 后可用六版已安装的 SDK 重采并逐条比对，
映射以版本标签为键，值为 Python 解释器或 Node 包目录。使用 `httpx` 或 `httpx2` 模拟传输与内存 fetch。

```bash
d=docs/evidence/serve-cancel-direct-20261221
python3 -IB "$d/verify.py"
python3 -B -m unittest tools.serve_responses.test_write_client tools.serve_audit.test_single_attempt_guide
node --test tools/serve_responses/test_write_client.mjs
python3 -IB "$d/verify.py" --sdk "$SDK_MAP"
```

Python 63 项及 Node 45 项通过。将 [类型用例](types.mts) 与 `write_client.d.mts` 放在同一工作目录，
用 TypeScript 的 `--strict --module nodenext --target es2022 --noEmit` 检查通过。
回退到 `d074177e5` 时，首发使用原单次写入副本、带完整路径的空体 POST 和手工回执检查，
丢失响应后保留原有显式 GET。实机状态与恢复行为沿用各自的业务证据。
