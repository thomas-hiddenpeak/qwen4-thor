# Responses beta 删除的两种断线结果

[#1205](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1205) · A08、A12、Q01、Q02 · L2 · [应用处理步骤](../../SDK_METHOD_COMPATIBILITY.md#删除后查可见性与搜索后查活动)

## 结论和使用条件

收到 `409 stored_write_outcome_unknown` 时，客户端应停止写入。两种相反的对象状态都能产生这条错误。

| 首次尝试 | SDK 的第二次尝试 | 同租户按原选择器读取 |
|---|---|---|
| 测试传输在送达入口前中断。10 组 | 原生 TLS 收到重试序号 1，返回 409 和 `X-Should-Retry: false` | 两个对象在各自一组重试前后均为 200，内容一致 |
| 测试传输收到 200 和匹配的删除结果，向调用者报告断线。2 组 | 同样拒绝，SDK 停止重试 | 各自返回 404。首次 200 仅测试传输看得到 |

用同租户、同一 ID、`?beta=true` 和原多代理选项核对当前可见性。不要用 404 或 409 为原操作记成功。
实机只用两个临时对象。多代理头使用 `responses_multi_agent=v1`，普通选择器的[既有验证](../serve-session-write-retry-20261218/README.md)单独保留。
本次测试了单机回环、临时密钥与原生 TLS，未验证其他代理或真实账号。

服务和入口的现有实现通过验证。[引擎](../serve-public-search-callers-20261221/final-native.json.gz)与
[入口](../serve-chatkit-session-cache-20261220/ingress.json.gz)均按已验哈希复用。源码基线 `ac1bf9fe7`。
已登记 rev794 未包含这项保护。下一次综合发行时须用匹配的引擎和入口复核。回退至基线可查原 7,588 行和
[首次发送助手](../serve-delete-direct-20261221/README.md)。继续关闭自动重试与重定向，丢失回包后只做读取。

## 如何复核

[驱动](device.py)在单次独占租约内启动隔离实例，用[两种传输故障](business.py)检查原始 SDK 的自动重试。
[Python](retry.py)运行 2.8.1、2.33.0、3.42.1 和 3.55.1 的同步与异步方法，[Node](retry.mjs)运行 6.34.0 与 7.47.0。
具有 beta 专用方法时调用该方法，否则调用通用 DELETE。10 个入口均验证首次请求未送达。
Python 3.55.1 同步及 Node 7.47.0 另验证实际删除后丢包。重试上限设为 2，每组只观察到序号 0、1。
测试的故障由传输层注入，不包含物理断网或宿主故障。

* [首轮](first/observation.json.gz)中断于 Python 2.33.0 异步入口，1 次启动，1 次生成，47 次正常采样。[原驱动](first/retry.py)误将同步流交给异步 SDK，触发额外尝试，在发送前被次数断言截断。[内存复现](test_transport.py)用减少一次重试的副本暴露原始断言，[结果](transport.txt)保留该失败与改用对应传输后的 9 个通过项。
* [补验记录](observation.json.gz)及[租约](lease.json)覆盖同一进程内的前后对照。63.70 秒，1 次启动，24 次业务 HTTP，62 次 NVML 采样均正常。两条 Responses 及另一租户随后发出的 Chat 都答出登记版本 794。跨租户读取返回 404。两轮均正常退出，端口和租约释放，临时凭据移除，配额归零，13 份登记文件不变。
* [明细](matrix.csv)按 SDK 记录尝试，`lost_request` 的两次尝试仅第二次抵达入口，`lost_reply` 两次均抵达。[索引](sdk.csv)只改动六个 beta 删除组合。[单次发送指南](guide.csv)保留全部 120 个组合，新增证据不会授予重发权限。

以下命令在对应提交离线核对。执行原始实机驱动另需 Thor、严格租约、临时工作目录、经核对的构建和 SDK 映射。证据不含测试私钥和本机环境路径。

```bash
python3 -IB docs/evidence/serve-beta-delete-retry-20261221/verify.py
python3 -IB tools/serve_audit/sdk_recovery_matrix.py --check
python3 -IB tools/serve_audit/stored_write_matrix.py --check
python3 -IB tools/serve_audit/single_attempt_guide.py --method DELETE --path '/responses/{response_id}?beta=true'
python3 -B -m unittest tools.serve_audit.test_sdk_recovery_matrix tools.serve_audit.test_single_attempt_guide tools.serve_audit.test_stored_write_matrix
```
