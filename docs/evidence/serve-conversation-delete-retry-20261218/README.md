# 删除确认丢失后保护会话与工具结果

2026-12-18 在 Thor 上完成服务源码 L2 和索引 L1。对照源码来自 [#824 对应的基线](base.txt)。设备仍登记 rev794，服务保持停止。此次没有构建发行双包，未切换默认程序。

## 应用如何处理

两类请求分别为 `DELETE /v1/conversations/{conversation_id}` 和 `DELETE /v1/conversations/{conversation_id}/items/{item_id}`。可从 `GET /v1/capabilities` 的 `conversations.delete_retry` 检查服务能力。

* 已登记 rev794 仍需禁用这两类请求的自动重试。Python 可用 `client.with_options(max_retries=0)`，Node 可用 `client.withOptions({maxRetries: 0})`，同时关闭代理的自动重放。
* 新源码对合法请求中大于零的 `X-Stainless-Retry-Count` 返回 `409 stored_write_outcome_unknown` 和 `X-Should-Retry: false`。不读取或改写对象。代理必须保留这两个头。该响应无法判断首次删除有没有提交。
* 中断或收到此错误后，用同一租户 GET 当前资源，核对业务归属并与并发写入方协调。当前仍希望删除时才独立发起新请求。缺失计数或计数为零会执行新删除。GET 只描述读取时的状态，不能保证随后提交前没有其他写入。

## 证据与边界

[原生探针](probe.cpp)经 socket、HTTP 解析、路由和独立持久存储重现故障。使用相同驱动对照两版服务库。旧版丢弃计数，两次迟到删除都返回 200，随后读取均为 404。新源码两次均为 409，随后读取均为 200。25 项原生测试、138 项协议测试、41 项来源变异检查和生成文件核对通过。保留[原始记录](unit.json.gz)中的测试变量命名冲突、非私有目录拒绝和 schema 断言失败。测试目录改为 0700，按公共生成器的单值枚举核对 `false`。并行构建外层曾返回非零，两个子任务均已写出最终摘要。启动前逐一复核 1,157 份源码、11 个引擎相关对象、22 个入口对象及最终可执行文件。

[真实 TLS 记录](observation.json.gz)来自 [Python 2.8.1 客户端](loss.py)。在正常 NVML 下持有[严格租约](lease.json)约 46.4 秒，启动 1 次，19 条业务请求，生成 2 次。两次传输中断均由测试驱动注入，重试由 SDK 发起。

| 场景 | 中断与并发操作 | 可核对结果 |
|---|---|---|
| 会话条目 | 删除成功后丢弃 200，另一连接先确认 404，再按原 ID 重新加入工具结果 | SDK 重试返回 409，原租户读到相同内容，另一租户 404 |
| 整个会话 | 首次删除在发到服务前丢失，另一连接将元数据改为 later | SDK 重试返回 409，修改保留，两种场景均无第三次尝试 |
| 继续回答 | 首次生成调用只读工具，工具读取一次[真实登记](../serve-combined-delivery-20261217/issued.json)。随后只按会话 ID 继续回答 | 第二次提问没有提供答案，模型从历史读出 794。新发起的两种删除成功，GET 均为 404 |

[请求](requests.json.gz)与[响应](wire.json.gz)不含凭据。[退出核对](thor.json)确认临时进程、端口、密钥和租约均已清理，13 份受保护状态保持原样。NVML 的 45 次采样均成功。采样不能排除短于轮询间隔的干扰。未执行 R07 的 NVML 不可用冷启动。

## 查询与复核

[恢复矩阵](matrix.csv)保留[原 938 行](../serve-stored-write-matrix-20261218/matrix.csv)，增加 60 行删除记录。20 行来自[已存 Chat](../serve-chat-delete-retry-20261217/sdk.json)，40 行来自[会话和条目](sdk.json)。六版 SDK 共十个入口。每个入口覆盖丢失确认后发送计数 0、1 和首次直接收到禁止重试的 409 后只发送计数 0。新增行均为内存传输，共 90 次尝试，实机结果单列。第三条命令可查询 Node 的两条会话条目删除记录。

```bash
python3 -IB docs/evidence/serve-conversation-delete-retry-20261218/verify.py
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --sdk node-7.47.0 \
  --path '/v1/conversations/{conversation_id}/items/{item_id}' \
  --operation delete_async --error-code stored_write_outcome_unknown
```

[10 项索引测试](index.log)同时检查版本、路径、同步与异步入口和异常重试。下次有部署需求时在同一 L3 存储窗口核对主备包、可选代理及回退。R07 继续按[原交接](../../SERVE_COLD_START_2026-11-12.md)暂缓。
