# Responses 概率读取和流式续读

2026-12-15，A01、A07、A12、Q01、Q02，L1。客户端接收者应传原始创建请求。
查询历史记录时，Python 的 `retrieval_include` 或 Node 的 `retrievalInclude`
应与实际 GET 选择器相同，无选择器时传空数组。恢复与回查使用同一投影。
[调用方法](../../../tools/serve_responses/README.md#token-probabilities)

## 复现

同一真实请求的[创建](../serve-responses-business-20261109/business-01/probabilities.wire)、
[查询](../serve-responses-business-20261109/business-01/probabilities-get.wire)和
[回放](../serve-responses-business-20261109/business-01/probabilities-replay.wire)
答案都是 42，两个词元各有两个候选。删除分数后，旧客户端仍接受完整 JSON。
把第一段的对数概率改成正值后，旧客户端仍把游标从首个消息之前推进到 9。
这里篡改的是测试副本，原始服务没有发送这些错误。

| 每版 SDK 的检查 | rev782 | 修改前主线 | 修改后源码 |
|---|---:|---:|---:|
| 保留创建、查询、回放、续读和合法隐藏等正常情况 | 12/12 | 12/12 | 12/12 |
| 拒绝缺失、越界、候选过量、快照不一致等异常 | 0/23 | 0/23 | 23/23 |

Python 2.8.1、2.33.0、3.42.1、3.55.1 和 Node 6.34.0、7.47.0
通过各自 SDK 的本地传输适配器读入同一组记录。原始创建与 GET 完整响应逐字节相同。
不同选项、隐藏投影、截断、续读与反例由这些记录派生。完整流异常时游标停在
1，已续读的流保留此前的 4 或 7。只在成功读到流式终态时推进到 9。
部分流的同 ID 查询不会提交未收到的终态事件。

[原始记录与派生方法](replay.py) · [登记版](registered.json) · [原主线](before.json) ·
[当前源码](current.json) · [35 项逐版本复核](verify.py)

## 验证范围

77 项 Python 和 73 项 Node 定向测试通过。TypeScript 5.9.3 在严格模式下验证
只读选择器、返回类型和两种错误输入。用
`python3 -IB docs/evidence/serve-responses-probability-reader-20261215/verify.py`
可复核结果和[主备分发清单](plan.json)。

只比较可见输出内的有序分数与候选。完整内容带原始字节，文本增量与文本结束
事件没有这些字节。一个词元可能跨 UTF-8 或解析边界。读取器不从显示文本反推
原始字节，也不重算模型概率。概率比较有 32 MiB 的独立上限。未提供原始请求
时沿用兼容读取。六版 SDK 均为离线回放，零模型启动。两份实包未替换，预构建
客户仍需等待 Responses 客户端综合发行。
