# Assistants 文件检索引用与托管 shell 供应商错误的综合发行

本组以 rev770 的两个已登记包为各自的父版本。两份原生源码分别只应用本轮 9 个文件的差异，每个角色从自己的增量 Git 包恢复后，重新核对 CMake 实际列出的 1,148 项输入。回退包保留了三份独有的 Evals 评分实现。各角色继承的 11 份 schema、网关程序和 13 份客户端文件均按摘要复用。 [双包来源](scope.json) · [主包增量](primary-source.bundle) · [回退包增量](fallback-source.bundle)

| 已核对的路径 | 原件与结论 |
|---|---|
| 两个角色各自的主、轻容量 | 4 次独立启动和生成、44 个 HTTPS 请求。每次把真实发行记录上传给 Assistants，从检索结果回答 770。工具开始事件、流式引用增量、引用在文本中的位置、持久消息和实际命中段落一致。其他租户按 ID 读取返回 404。 [容量结果](device.json) · [原始传输和设备采样](capacity.wire.tar.gz) |
| 容量资格与回退 | 两角色分别绑定客户回执、源码摘要、服务进程、配置、环境和网关。每角色的 54 个篡改反例均被拒绝。 [主包](primary-verification.json) · [回退包](fallback-verification.json) |
| 正式服务入口 | 两包正常启动、停服。Node 6.34 和 7.47 分别按消息 ID 读取同一条带引用的回复，共 22 个 HTTP 请求。 [原始 HTTP 与设备采样](registration/managed.http.tar.gz) · [受管结果](registration/managed.json) |
| 供应商拒绝凭据 | 两个发行程序分别观察到一次默认 SDK POST、一次上游 401、文件回滚和同进程后续 Chat 42。共 10 个 HTTPS 请求。 [传输原件](registration/provider.http.tar.gz) · [结果](registration/provider.json) |
| 首次失败 | 验收驱动曾把 SSE 保活注释当成事件。旧驱动在首个请求的响应结束后退出。原流可还原为 65 个应用事件，并包含正确引用。复核另外拒绝缺少终态、缺少消息增量及畸形字段三种回包。 [失败租约](initial-lease.json) · [原流](initial-stream.json.gz) |

可在仓库根目录用 CPU 复核上述结果。

```sh
python3 -IB docs/evidence/serve-citations-provider-release-20261213/verify.py
```

供应商 401 与暂时性故障的六版 SDK 对照复用已验的原始回包。私有账号授权成功路径仍需要运营方提供账号。 [六版 SDK 对照](../serve-shell-provider-retry-20261213/README.md) · [当前交付队列](../../DELIVERY_QUEUE_2026-12-12.md)

双包和操作入口在阶段 CI 测试期间已经就绪。设备登记期间，独立 L1 [消息字段回归](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/490) 通过常规合并保护进入主线。 [并行阶段回执](registration/parallel-ready.json) · [独立合并回执](registration/parallel-source.json)

另用本轮已保存的回包核对了 70 个 HTTP／SSE 对象。8 种对象的实际字段均满足固定官方 OpenAPI 3.1 快照。复核可执行 `registration/check_projections.py <openapi.json>`，无需启动设备。 [样本与快照摘要](registration/projection.json)

设备已登记 rev772。阶段 CI 用时 38 分 53 秒，与受管业务重叠 5 分 47 秒。停止态登记用时 52 分 10 秒。登记期间，消息字段的 L1 回归已独立合入主线。 登记复核命令为 `python3 -IB docs/evidence/serve-citations-provider-release-20261213/registration/verify.py`。 [发行回执](issued.json) · [阶段 CI](https://github.com/thomas-hiddenpeak/qwen4-thor/actions/runs/49009858909)
