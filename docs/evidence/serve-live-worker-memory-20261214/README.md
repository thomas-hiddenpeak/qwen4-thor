# 通话进程与向量权重的内存准入

在同一台 Thor 上对照了 [e286c9add 的服务](../serve-media-retirement-20261214/native.json)和[本次程序](native.json)。验证级别为 L2，使用本机原生 TLS、临时租户、真实模型、单个双向认证 SIP 中继及其通知进程、WebRTC 回环。两者各启动一次，均正常退出。rev782 的设备登记、主备程序和 13 份受保护状态文件保持原样，服务维持停止。

## 发生了什么

旧版分别约束进程，但其他调用只看到了已占用的内存和会话预留。新版在创建子进程前，把整组进程的地址空间限额加入与会话、模型共用的额度。任一进程退出超时都继续持有预留。共享预留只计算一次，不扩大单进程上限。

| 同一业务顺序 | 原版 | 新版 |
|---|---|---|
| SIP 监听、通知已就绪 | 共享指标缺失 | 预留 1280 MiB |
| 第一条 WebRTC 已完成 DTLS 协商 | 会话 3688 MiB | 会话 3688 MiB，另有监听、通知和媒体 1792 MiB |
| 首次加载向量权重，余量足以覆盖原预算，无法再覆盖全部子进程 | HTTP 200 | HTTP 503，未分配权重，原连接保持 |
| 压力下另一租户执行 Chat | HTTP 200，回答 42 | HTTP 200，回答 42 |
| 挂断后调整余量，保留会话和中继所需额度，缺少新媒体进程额度 | HTTP 201，建立连接 | HTTP 503，无新媒体进程，中继仍在 |
| 解除限制 | 既有向量结果留作对照 | 冷却后向量请求 200，建立通话 201，挂断 200，回到 1280 MiB |

两次成功的 1024 维向量响应与[更早的数值验收结果](../serve-memory-observation-20261214/answer.wire)逐字节相同。两端均无内核压力事件、进程被杀或中继损失。仅调节两个一次性测试资源组的服务叶节点，均已撤销。全程持有同一 [GPU 租约](lease.json) 83.65 秒，84 个 NVML 观测均正常。采样无法排除间隔内的短暂干扰。

该预留会保守计入已经驻留的部分，可能提前拒绝新工作。指标不含统一安全余量。未证明整服务物理内存上限、未覆盖外部设备分配、未执行宿主接管或 R07 冷启动。外呼与延迟退出有针对性进程测试，本轮模型对照没有拨打外部电话。

## 核验和复用

- [43 项请求和内存合同](unit.log)、[6 项退出和环境检查](retirement.log)、[6 项进程限额检查](limits.log)、[9 项 SIP 媒体检查](rtp.log)、[两次真实加密回环和按键传输](loop.log)通过。媒体测试使用的 Python 标准库 audioop 有弃用提示。
- 精简缓存缺少四个构建配置项，首次依赖分析还把启动计划的归档成员算作单独链接对象。保留[配置失败](first-workers.log)和[依赖检查失败](first-build.log)。改用原生产缓存，并独立重编该成员，与原归档逐字节相同。另重编 353 个服务对象、8 个直接链接对象，保留 26 个输入。两套程序及对应接入层均核对实际运行身份。
- [原版](before-business.json)、[新版](after-business.json)、[权重拒绝](after-pressure.wire)、[通话拒绝](after-limited.wire)绑定到[验收回执](change-validation.json)。在仓库根目录执行下列命令即可离线复核，不会运行模型。

~~~sh
python3 -IB docs/evidence/serve-live-worker-memory-20261214/verify.py
~~~

## 留给综合发行

[分发计划](plan.json)的主备分发文件与[上一份预演](../serve-live-distribution-20261214/plan.json)相同。三项程序中仅 q4t-sip-media 字节改变。下一次发行须核对两份包的[最新媒体记录](workers.json)、引擎和验收决定。与已登记主包相比，[迁移预演](preview.json)有 68 处输入变化，独立回退保留 3 处差异，六个实际迁移方向均待验。未触发新一轮完整构建、登记和全模型验证。

~~~sh
p=docs/evidence/serve-live-worker-memory-20261214
r=docs/evidence/serve-inference-contract-release-20261214
python3 -IB tools/ci/release_preflight.py plan-distribution \
  --registration "$r/issued.json" --packages "$r/registration/packages.json" \
  --source-commit "$(cat "$p/code.txt")" --live-worker-record "$p/workers.json" \
  > build/live-worker-memory-plan.json
cmp "$p/plan.json" build/live-worker-memory-plan.json
~~~

正式交付选定新提交后重新生成计划。两种角色分别使用新计划的摘要执行 verify-seal，保留原有全链路资格检查。
