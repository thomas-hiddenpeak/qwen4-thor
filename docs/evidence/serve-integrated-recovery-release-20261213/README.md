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

## rev776 设备登记

Thor 已登记 rev776。主包和独立回退包均已通过交接写作、同线程续问与并行视觉工具回填。四组容量共 56 个公开请求，两次受管服务共 34 个请求。四版 Python 的同步、异步接口和两版 Node 对这两份包及选配恢复线程完成 60 次原始流读回。设备登记保持 STOPPED，模型启动 0 次，13 份客户和恢复文件均已核对。 第一轮阶段 CI 通过 4,275 项原生合同，与受管业务重叠 4.4 分钟，随后在 2 项 MCP 历史合同处失败。修复后，阶段 CI 在精确提交上通过 4,275 项原生合同，用时 43.8 分钟。两份实际包均与修复提交中固定的清单一致。停止态登记用时 53.4 分钟。 阶段 CI 期间，普通 PR [#509](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/509) 已合入，将这 8 项历史合同提前到受影响改动。 [设备回执](issued.json) · [两份包](registration/packages.json) · [受管业务](registration/managed.json) · [前向与反向迁移](registration/migrations.json)

普通部署使用直接 CUDA。另有显式选择的私有 MPS 文本配置，可复用同一主程序。私有计算服务退出后，守护进程在 63.5 秒恢复业务；恢复前、后的 JSON 和恢复后的 SSE 均成功。跨进程共享物理内存硬上限仍待设备强制接口。 私有配置的模型额度为 98,304 MiB，后续客户端为 1 MiB，仅监听回环。归档分别保留第一次启动观察、初次私有计算进程退出时的两代模型、一次常规续问，以及通过完整租约的两代业务模型。第一次封包读数写成了文件摘要，恢复驱动在启动前拒绝了它。一次恢复后，附加续问驱动在发送请求前找错了夹具目录，补验时把同一线程两次 Run 放在私有驱动恢复前后。首个模型明确拒答缺少的时刻表，恢复后的模型在同一线程正确复述发行记录，持久读回与两个流式终态相符。 [原始回执](registration/optional-mps.tar.gz) · [选配包与额度](registration/optional-mps.json) · [历史复用逐文件核对](registration/source-reuse.json)

停止态容量维护和 GPU 业务共用设备锁。首次槽位规划遇到正在执行的选配验证，未移动文件；租约返还后仅重做规划。13 份客户资料、回退包及长期操作入口均已核验。上午 10 点前已关闭的 3,134 份调试转储经过逐文件校验，净释放 2.21 GiB。 [长稳入口预检](registration/operator-readback.json) · [存储回执](registration/storage.json)

两版 Node SDK 分别对两份封包的持久记录完成 36 次原生 CPU HTTP 读取。中途停止消费后按第 4、18、19 号事件续读，分别得到 15、1、0 帧。最后一组按原 ID 取得终态，两个工具调用及逆序回填均与原记录一致。越界游标为 400，其他租户为 404。 原生读取器使用发行源码构建，在回环地址读取原包生成的对象副本，仅将副本的所有者映射为夹具租户。新旧 SDK 的字段按各自版本验证。 [原始对象](registration/cursor-records.tar.gz) · [36 次客户端读取](registration/cursor-http.json.gz) · [独立核对](registration/cursor_verify.py)
