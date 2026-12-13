# Thor 综合发行的双包资格

rev774 的主包和回退包来自两条源码谱系。分别从原父提交重建后，CMake 均报告 1,151 个协议输入。28 处原生和构建变更已冻结，同时补入构建所需的一份测试源码，两条谱系各自保留模型评分的三个差异文件。13 个分发客户端文件的字节与各自父包相符。 [冻结输入](../serve-host-trigger-admission-20261213/release-inputs.json) · [两个实际构建](scope.json)

## 已运行的短验

| 配置 | 官方 Node SDK | 公开 HTTP 请求 | 模型生成 |
|---|---|---:|---:|
| 主包，主容量及轻量容量 | 6.34.0 | 28 | 4 |
| 回退包，主容量及轻量容量 | 7.47.0 | 28 | 4 |

每次都通过原生 TLS 创建 Assistant，验证越界采样、跨租户访问和可读的消息与步骤。普通运维交接产生四段正文。同一线程的第二次 Run 用一句话准确转述 rev774、STOPPED 和 13 份受保护文件。容量凭据绑定实测二进制、协议、进程参数、配置、SDK 和 HTTP 原文。每个角色的 72 项篡改反例均被拒绝。普通配置的 CUDA 额度按设备内存计算，计量范围是进程请求的 CUDA 分配。 [四组回包](capacity.wire.tar.gz) · [主包](primary-verification.json) · [回退包](fallback-verification.json) · [GPU 租约](lease.json)

首次执行时，第二个 Run 使用了 192 个输出 token，低于 Assistants 的 256 下限，服务返回 400。此前已成功完成一轮交接。修正验收请求后执行上表四组；初次现场单独保存。资格重放也发现工具历史源码摘要随本次视觉修复发生变化。资格读取器仅接受两个已核验摘要之间的变更，逐字段保留其余模板约束。 [首次原始回包](initial.http.json.gz) · [首次执行](initial-attempt.json)

在仓库根目录执行 `python3 -IB docs/evidence/serve-integrated-recovery-release-20261213/verify.py` 可离线复核容量、原始回包与负例。GPU 登记使用阶段 CI、实际受管回包、主包和独立回退包四者汇合后的事务。 [当前交付队列](../../DELIVERY_QUEUE_2026-12-12.md)
