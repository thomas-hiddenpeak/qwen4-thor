# 当前Thor整机物理RAM硬上限：有限可行性结论

2026-11-05，结论为 **NO_GO_CURRENT_CONTRACT**。对当前内核/驱动和本项目
实现，不将“全部物理RAM可强制限制”列为已交付能力。本次审查结束该
交付关卡；不是对未来硬件/驱动或所有可能机制的不可能性证明，也不
阻塞明确容量配置下的受控服务。没有新增GPU探针、压力或OOM测试。

## 2026-12-14 引擎内大请求体与可选任务

请求体总额度仍为 192 MiB。单份应用预留超过 64 KiB 时，整个预留向上取整到 MiB 后纳入可选模型、通话和隔离进程共用的准入检查。取消与隧道仍有独立额度。该规则保护引擎内尚未实际占用的内存。入口进程独立缓冲、解析副本、驱动和设备分配没有因此获得跨进程硬上限。[Thor 拒绝、释放与恢复](evidence/serve-body-headroom-20261214/README.md)

## 2026-12-14 实时信令与媒体辅助进程

SIP 信令限制为 256 MiB，SIP 音频和 WebRTC 各为 512 MiB。进入业务前检查既有映射，保留继承的更小限制。两种启动环境下验证了 42 个进程的实际限制、回环音频以及独立的超额拒绝和小额恢复。限制适用于各进程虚拟地址空间，不能推导出服务总驻留量。[实机观察和边界](evidence/serve-live-address-space-20261214/README.md)

## 2026-12-14 隔离进程回收与模型连续性

同一私有服务端内，超额导入失败后，单笔消费进程的 NVML 计量增加了 128 MiB。结束该进程即可清除对应记录，原分配方、模型和服务端仍在场。提前检查可信大小与成功导入 16 MiB 两个对照均无额外计量。首次推理同时改变模型用量，进程归属记录无法推断物理页释放量。继续保留整服务硬上限问题。[实机记录](evidence/serve-mps-client-lifetime-20261214/README.md)

## 2026-12-14 外部存储导入被拒后的计量

同一 256 MiB 客户端三次导入 128 MiB 外部存储，均在导入调用返回 CUDA 错误 2。客户端自报余量保持不变，NVML 计入的进程用量增加 384 MiB，另一直接进程的 CUDA 余量扣除主机空闲变化后也有同量差异。只收取并关闭描述符、512 MiB 成功路径均未见该增量。客户端退出后仍保留私有服务器的对照已无组间差异。这个现象尚不能归因为具体驱动实现或现网模型。后续需核验调用前的强制计量、无法计量的导入者隔离与独立回收。[原始读数、程序符号与校验](evidence/serve-mps-import-20261214/README.md)

## 2026-12-13 空闲服务器的设备用量

在客户端列表为空时，独立的直接 CUDA 进程观测到服务器 PID 的 NVML 用量为 47,984,640 字节。客户端额度分别为 1 MiB、512 MiB，两次各取三次读数，终止各自服务器后该 PID 从计算进程表消失。对照中，128 MiB 已写读的 CUDA 分配把观测进程计数增加恰好 128 MiB。申请 128 MiB 已触页匿名主机内存时，该进程所在 Linux 域增加约 128 MiB，NVML 的进程用量保持原值，CUDA 全局空闲量也随之变化。主机内存、按进程计量和全局余量应按各自作用域解释。 [Thor 回执](evidence/serve-mps-server-custody-20261213/README.md)

本机 SDK 是 13.3，已装 NVML 缺少驱动按域读写 GPU 内存额度的入口。NVIDIA 的 MPS v3 分区文档要求 CUDA 13.4 起，并说明了 managed/UVM 的覆盖条件。若部署必须具备整服务物理硬上限，待有可用的平台接口后，先验证服务域超额拒绝、域外正常以及共享和 UVM 分配，再核定可交付范围。 [NVIDIA 内存分区文档](https://docs.nvidia.com/deploy/mps/latest/mpsv3-memory-partitioning.html)

## 2026-12-13 控制进程、服务器与客户端上下文

独立资源域的对照已证明私有服务器启动产生的部分主机内存会由该域收费并在受压时触发本地 OOM。四个真实客户端各自创建第二上下文后，原额度的可用量减少 156,572,624 字节。在 512 MiB 原额度下，同一进程的两个上下文不能同时各用 128 MiB；前者释放后后者立即成功。显式限制后续新进程为 1 MiB 仍允许已连接 PID 创建第二上下文。另在驱动直接加载 CUDA 模块的路径上，512 MiB 配置下实际触页的 32／288 MiB 全局存储均逐字节扣入客户端额度，卸载后额度恢复。256 MiB 配置拒绝 288 MiB 模块，同 PID 后续的 32 MiB 模块照常运行；EAGER、LAZY 两种配置结果一致。以上数据分别证明了可强制的主机开销与进程级客户端额度；服务器自身及外部驱动设备分配是否全部落入这些额度仍需核验。 [驱动与业务回执](evidence/serve-mps-driver-budget-20261213/README.md)

## 2026-12-13 存储身份与可强制上界

两块不同 CUDA 存储与同一块的重新导出，在本机私有 MPS 下都报告同一设备节点的 inode。用该 inode 去重会少计独立分配。精确使用量需要可靠的底层身份；保守上界允许重复计费，但须覆盖每种实际分配、可准入客户端数量和驱动自身开销，并能拒绝越额申请。下一步优先验证额度未覆盖的分配。 [驱动存储标识实测](evidence/serve-mps-backing-20261213/README.md)

## 2026-12-13 真实模型、多客户端与同一物理存储

在 20 GiB 高水位、24 GiB 上限的 Linux 服务域运行 96 GiB 额度的 MPS 模型。驱动对新客户端单独实行 1 或 256 MiB 限额，三次真实模型的域内主机峰值为 14.99～15.34 GiB。q4t 链接申请峰值为 85,714,445,984 字节。一次独立实验仅创建一块 16 MiB 的 CUDA 存储，通过 POSIX 句柄让另一进程导入；双向读写相符，两端余量均下降 16 MiB。两次模型进程采集覆盖 127 个公开 CUDA 内存 API，记录到了同步、异步和锁页申请，本次文本负载未观测到导入。驱动私有内存、外部存储归属与可强制额度仍需解决。 [Thor 组合实测](evidence/serve-mps-aggregate-20261213/README.md)

## 2026-12-13 驱动限额与组合反例

当前 CUDA 13.3 的传统 MPS 已能在本机限制客户端的设备分配，含绕过 q4t 链接包装的直接驱动 API。主机锁页和匿名分配需依靠 Linux 资源域。实测两个 512 MiB 限额仍允许同进程同时持有 320 MiB 设备和 320 MiB 匿名内存；两个 MPS 客户端也可各自持有 320 MiB。整服务上限仍须处理跨域求和、客户端数量、驱动自身和其他分配路径。后续可在当前板卡验证独立监护树和预算覆盖。 [本次实机结果](evidence/serve-mps-resource-limit-20261213/README.md)

## 2026-11-25 平台复核

本机运行 Jetson Linux R39.2.1、内核 6.8.12-1021-tegra 和 CUDA 13.3.0。cgroup v2 根层级列出了 cpuset、cpu、io、memory、hugetlb 和 pids；其中没有 dmem 或 misc。NVIDIA 的 MPS v3 设备内存分区要求 CUDA 13.4 以上（含 13.4）和非 MIG 设备，托管内存还有单独的计量条件。Jetson 示例中的 MIG 配置列出 0 GB 的专用内存。上述资料给出了后续板卡升级时可验证的候选机制；本机的 CUDA 申请额度、memcg 和全局水位仍应分别报告。[本机只读记录](evidence/serve-cold-driver-cpu-20261112/rev484-preflight.json) · [NVIDIA MPS 内存分区](https://docs.nvidia.com/deploy/mps/latest/mpsv3-memory-partitioning.html) · [Jetson R39.2.1 MIG](https://docs.nvidia.com/jetson/archives/r39.2.1/DeveloperGuide/SD/MiG.html)

## 已有反例与代码覆盖

[SRV-02e的实机分配](SERVE_STARTUP_MEMORY_RESULT_2026-11-03.md)已经给出
充分反例：256MiB cudaMalloc实际触页后，全局可用内存减少约257MiB，
memcg增量约−0.008至0MiB。不能把host MemoryMax推导为全部CUDA物理
内存上限；其他三个分配类别的正例也只覆盖当时的有限条件。

| 机制及代码入口 | 实际约束 | 未覆盖的硬保证 |
|---|---|---|
| `src/runtime/cuda_allocation_quota.cpp`、`CMakeLists.txt`链接wrap列表 | 项目已链接的device/pinned/managed/async申请字节及生命周期账本 | DSO/driver内部申请、池物理保留、host堆及其他进程 |
| `tools/serve_service/resources.py` | 明确owned payload的host memcg与pids，control另有预算 | 上述未被该域完整计量的CUDA；域外物理占用 |
| 启动容量检查及`include/q4t/server/cuda_quota_policy.h` | 启动前容量估算、按MemTotal比例解析申请额度 | 物理预留、动态外部竞争或峰值同时性 |
| `tools/serve_service/memory.py` | 启动采样未知时拒绝新分配。运行中以连续低水位终止受管进程；样本未知时保持服务，监控线程缺失时由控制器循环采样并重建线程 | 两次观察之间的快速耗尽、硬实时退场或不可中断任务退出 |

本机host、device、managed共用DRAM；CPU迁移不是容量卸载。文件缓存、
staging、库内部缓冲都要考虑，但RSS、memcg、CUDA账和MemAvailable有
重叠与遗漏，不能直接求和或将未观测项置零。已验CUDA额度仍有实际
约束作用，不能把其“请求字节额度”名称替换成物理峰值保证。

## 可交付合同与重新开启条件

本轮采用固定单槽8192/prefill2048/MTP3、明确客户端请求预算、可选
host high/max/pids、现有CUDA账和全机水位退场的组合。各机制分别
记录配置和观测；短验成功也不自动接受其他上下文、媒体、卸载配置或
整机硬上限。组合接受见当前阶段结果，本文不预先宣布它通过。

只有出现能覆盖CUDA/driver物理驻留的可强制机制，或业务明确需要
不同进程/设备隔离边界时才重新立项。届时先给出计量归属、完整覆盖
清单、并发及快速分配的强制失败路径，再冻结有限验证；不靠长稳未
出OOM、重复相同memcg探针或无限降低水位来证明硬上限。
