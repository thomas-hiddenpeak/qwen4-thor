# SRV-02j2 生产CUDA申请额度接线合同

继续工业化资源可靠性工作：把02j1额度核心接入生产GNU link wrapper，
覆盖实际物理启动预留、运行期device/pinned/managed/async申请。核心
请求字节额度不等于物理RAM硬限额，DSO内部、driver、host堆、文件
缓存及CUDA池保留仍独立。模型数值、模板、分词与GPU kernel不改。

默认`--cuda-allocation-limit-mib auto`按mem_fraction×MemTotal解析；
0显式关闭，正整数明确指定MiB。该额度独立于--no-budget，不自动
退回无保护路径。配置公开来源/有效上限和覆盖边界，metrics公开
实际charged/live/pending/unknown/peak、表容量与拒绝原因。

生产quota采用进程生命周期：既有argmax/MoE静态缓存也必须计额，
不能在ChatServer析构时遗失账本后允许第二轮重新占满。配置仅一次，
已有进程缓存的剩余live明确报告；不把process退出前的live全称泄漏
或宣称逐字节物理回收。重配通过受控新进程完成，不新增热改额度API。

同一预留块物理申请只记一次，Take交付不记第二次。保留CUDA flags、
零字节/null free和原cleanup-fatal合同。异步free必须保留pending到
同步成功；stream creation/destroy映射有界代次，原始handle复用不能
误退旧额度。legacy与显式per-thread stream分别处理；event和stream
destroy不冒充完成，默认流同步不能消掉其他流pending。

拒绝分配映射现有capacity失败路径；可恢复的serve缓冲拒绝返回
503并保留quota原因，内部forward部分执行失败继续按既有GPU不健康
退场，不能用一次容量拒绝掩盖部分模型状态。未知释放/完成沿用
停止/退场合同。指标读取不等待长CUDA同步持有的全局锁。

## 服务异步内存池

`--cuda-async-pool-limit-mib N` 为项目链接的 `cudaMallocAsync` 建立私有池。正整数按 MiB 指定，启动时回读 CUDA 的最大值。设备拒绝、回读失败或取整后不相等时，启动返回错误。默认值 0 沿用设备的分配策略。外部库、普通 `cudaMalloc`、驱动与 Linux 文件缓存仍有各自的分配路径。显式池保持设备默认池的身份；在私有池模式下，跨设备流和 CUDA Graph 捕获中的申请会失败。

托管容量 v1、v2 可显式写入 `"cuda_async_pool_limit_mib": 1024`。主、轻两个恢复配置绑定同一上限；历史容量文件省略该字段时生成原启动参数。显式填写 0 也需要支持新选项的发行包。运行中可在 `/v1/config` 的 `cuda_async_pool` 查看请求来源与生效字节数。`/metrics` 提供 `q4t_cuda_quota_async_pool_limit_bytes` 和 `q4t_cuda_quota_async_pool_allocations_total`。抓取指标仅读取进程内快照。

已有进程申请额度继续核算 live 与 pending 请求字节。在池上限内，CUDA 可以保留已经同步释放的物理 backing；设备专用池的增长由驱动执行上限。两项限制可独立配置。 [针对性 CPU 回执](evidence/serve-private-async-pool-20261202/cpu.json)

替代模型启动前，监护器会复用同一主机、同一容量在上一次成功启动时通过的内存需求。若状态显示 `WAIT_DEPENDENCY`、原因是 `startup_memory_floor`，可将 Linux 的 `MemAvailable` 与此前 `/v1/config` 中 `startup_memory.checks.before_allocations.required_bytes` 对照。低于该值时等待内核回收。达到该值但仍处在上一次进程的启动开销量级内时，最多再等待已配置的 `unavailable_seconds`，随后由原生内存检查决定是否放行。已有就绪模型继续处理请求。 [Thor 模型重建记录](evidence/serve-observed-startup-floor-20261202/recovery.json)

本机 R39.2.1 / CUDA 13.3 上，128 MiB 的服务 cgroup 会回收写满 256 MiB 匿名页的进程；同一限制下，CUDA 成功写满 256 MiB 池分配，服务域只记录约 54 MiB。因此 R08 的整机统一内存硬上限仍待交付。NVIDIA 已公布的 MPS v3 设备内存分区要求 CUDA 13.4 及以上、非 MIG 设备，并对托管内存另有计量限制。后续平台需分别验证普通设备、托管、锁页与宿主页的分配拒绝和释放。 [Thor 对照实验](evidence/serve-resource-pool-quota-20261202/memory-max.json) · [平台条件](SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md) · [NVIDIA 内存分区说明](https://docs.nvidia.com/deploy/mps/latest/mpsv3-memory-partitioning.html)

## 成组验收

先完成原wrapper fake CUDA、纯host选项/配置/指标与协议schema核对，
再同一GPU租约做原生接线和真实业务，不在中间释放锁。必要构建不
算测试；零警告，按源/依赖身份复用既有数值和核心证据。失败保留，
只修正与重验受影响项；没有性能收益或非劣声明。

计划上限：6个原生接线模式（含关闭、混合/flags/零值、async/代次、
startup owner组合等）；真实serve3次启动尝试，其中1MiB额度启动
拒绝、默认auto/full-head MTP k3五生成（普通JSON/SSE、strict JSON、
真实项目工具与回填）、正显式额度/startup-plan off/no-MTP两并发生成。
最多7生成、120控制请求、600秒总GPU窗口；另在锁内复用25原生HTTP
生命周期检查。每短进程采用已验的WNOWAIT保管，未知身份记ENV_ABORT。
不做物理OOM、不执行小时/day验证、不启动/恢复vLLM。

完成后才按既定授权封存回退包、发布适用默认pair、做有界安装检查，
并为新默认准备新的用户长验交接，旧day计划/证据不覆盖。若接线尚
未通过业务验收，默认保持，开发提交明确标记未交付。实际部署LAN/
证书/来源限制、通知接收方及整机RAM硬保护仍是独立未完成项。
