# R08 / R09：原生资源域与新监护者核验

## 采样期间的预留变更

预留总数恢复原值时，完成加载的常驻数据仍可能改变余量。现在申请和释放均更新共享版本，包括零字节元数据。成功读数仅在采样前后版本未变时生效。每次准入或复查最多观察 64 次，持续变更时当次可选申请失败并归还其临时额度。共享锁不跨越系统读数。独立主机压力及驱动分配仍可能变化。[六组内核对照和 TLS 补验](evidence/serve-memory-observation-20261214/README.md)

## 实时连接的合计预留

2026-12-14。启用实时连接时，固定的 8 GiB 预算、主机可用内存和可见资源组余量均需满足。后两项按全部会话预留、同进程其他可选申请和一次 512 MiB 余量计算。并发提交改变预留时再次观察。既有连接仍可用，释放后归还原额度。已实际占用的部分仍按整份预留计算，因此紧张时会保守拒绝。[双客户端记录](evidence/serve-realtime-headroom-20261214/README.md)

ASR、对齐、嵌入、说话人、分离、语音合成、声音条件和 VAD 共用上述预留记录。加载和执行期间，其他调用按整个活动申请计入。加载者复查时仅计自身未分配部分，上传窗口仍保护其他请求。独立小额申请在没有其他安全余量要求时保留原有门槛。普通请求及取消额度独立。外部设备分配和驱动的物理上限仍需单独覆盖。[双向实机验证](evidence/serve-auxiliary-reservations-20261214/README.md)

文件读取器在队列等待后、元数据和每次至多 16 MiB 的权重增长前重新核对共享余量。仅读元数据的申请在原 512 MiB 内检查，VAD 可继续使用独立的小额估算。读取失败不发布部分结果。[读取压力与转写恢复](evidence/serve-asset-transfer-20261214/README.md)

## CPU 辅助进程

通用隔离域、SIP 子进程和实时音频在启动环境中显式传入空的 CUDA_VISIBLE_DEVICES，PDF 二次执行保留空列表。仅省略变量会恢复默认发现。父进程及私有 MPS 启动器不变。此设置用于防止 CPU 插件误用设备，无法强制约束主动重设环境、其他设备入口或外部导入。[设备可见性实测](evidence/serve-worker-visibility-20261214/README.md)

## 外部设备存储与 MPS 限额

2026-12-15 的[并发验证工具](evidence/serve-mps-import-admission-20261215/README.md)在启动两端前按固定大小预留并封印正确的程序副本。两个进程加入资源组且就绪后才允许传输，无法确认回收则不归还额度。覆盖同一监督进程下的受控测试客户端，保留其他导入者和物理硬上限问题。

私有 MPS 拒绝导入后，导入进程的计量仍可能按存储大小增加。2026-12-14 的对照中，三次失败增加 384 MiB，进程退出后紧、宽额度两组差异消失。客户端余量不能单独作为整服务物理内存约束。现有控制器不依据这项辅助监测停掉健康模型。[外部导入对照](evidence/serve-mps-import-20261214/README.md)

一次性导入进程的补验表明，可以保留同一模型和私有 MPS 服务端，同时清掉导入方的进程计量。可信大小超出可用额度时直接关闭描述符能避免这次增长。该检查只用于独占的测试进程。并发资源预留、未知来源的存储和服务端额外分配仍需单独约束。[实机记录](evidence/serve-mps-client-lifetime-20261214/README.md)

## 自动恢复的两组读数

2026-12-14。设置独立资源组并使用主、轻两档时，回到主档前，主机可用内存与资源组余量须分别连续满足 `recovery_seconds`。两组同时观察。重复读数不累计时长，过期、缺失、跨域、超出采样间隔或回收压力都会打断恢复。资源组 `memory.events` 的 `max`、`oom`、`oom_kill` 或可用的 `oom_group_kill` 只要变化，也要重新观察。非零历史计数稳定后可正常恢复。

准备新升档意图和收到回执后请求排空轻量模型都要满足上述条件。普通写入期间继续观察。控制器读到持久回执后，主机和已配置的资源组均须再有新读数。失去就绪、读数中断或新压力会阻止排空，保留同一意图及预算。恢复后按各自有效区间判断。此检查发生在排空开始前，启动前仍独立检查容量。[落盘后复核](evidence/serve-promotion-handoff-20261214/README.md)

原有持续压力降档、生命周期预算、落盘确认及真正设备故障保护保持原状。单次上限事件或监控缺失不会单独发起模型重启。未配置独立资源组时继续沿用主机内存路径。rev782 包内仍是旧逻辑，已有两代历史采集客户端按各自字节和原控制器片段核对。[Thor 证据](evidence/serve-pressure-recovery-20261214/README.md)

资源组的 `pids.events` 中 max 计数只要变化，也会打断升档的恢复时间。进程或线程创建遭拒后，仅看当前任务数可能错过失败。稳定的非零历史值不会阻止升档。单独出现此事件不会重启模型或触发降档，未配置资源组时原路径不变。[内核记录与四组时点](evidence/serve-pid-pressure-20261214/README.md)

## 私有计算服务器退出与受管分配额度

`--capacity-config` 的 v1、v2 配置可选择 `cuda_allocation_limit_mib`。正整数以 MiB 计，0 显式关闭项目的链接分配账本，`"auto"` 按模型内存比例和 MemTotal 解析。省略时沿用引擎默认值。固定额度在配置、主／轻恢复身份、封包和运行读回中核验；默认模式的实际字节数在 `/v1/config` 的 `cuda_allocation_quota.effective_limit_bytes`。选择该字段须由已验引擎声明相应能力。直接模式可独立使用该额度，私有 MPS 可同时约束驱动客户端。

选择私有 MPS 时，启动器在核对服务器父进程、执行文件、唯一模型 PID 和额度时取得 pidfd，通过本机启动套接字交给模型。模型在健康与准入处查询该句柄。服务器退出后 `/livez` 返回 200，`/readyz`、`/healthz` 及新 Chat 返回 503，错误码为 `gpu_unhealthy`。暂停管理接口时计算仍可用。新原生引擎选择私有 MPS 时需要能交接该句柄的随包启动器。原生 Guardian 根据已有的 CUDA 上下文恢复策略核对清理、租约、设备算子和重试预算。 [Thor 回执](evidence/serve-mps-server-custody-20261213/README.md)

## MPS 服务器主机内存与进程级客户额度

测试将私有控制器和服务器放在同一 Linux 叶子，把实际 CUDA 客户端及观察进程放在另一个叶子。空闲服务器所在叶子的 memory.current 约 29 MiB，其中包含匿名页和共享内存。32 MiB 的叶子可以单独启动它；预置 20 MiB 已触页匿名数据后再启动服务器，内核记录域内 OOM，域外叶子 OOM 计数为零。客户端在同一 PID 内创建第二上下文，驱动的客户端清单仍只有该 PID。两个上下文共用原额度，第二方越额被拒后，第一方释放即可在第二方成功分配。初始客户端额度、Linux 的主机收费及 q4t 的请求字节各自强制，独立驱动设备开销仍须覆盖。 [驱动与业务回执](evidence/serve-mps-driver-budget-20261213/README.md)

## 私有 MPS 的后续客户端与计量

服务容量可同时选择首个模型和后续每个客户端的 MiB 额度。启动器先在原额度下确认唯一模型 PID，再依次更新并读回私有控制器默认值与运行中服务器的值，最后重新核对归属才允许读权重。驱动约束后续连接，模型继续使用原额度。实测显式请求原高额度的新客户端同样受低额度约束。省略后续额度时沿用原启动协议。

业务实测的 Linux 服务域包含模型、监护者、控制器、MPS 服务器和获准接入的测试客户端。设置为 24 GiB 的 memory.max、模型链接分配峰值约 79.83 GiB、驱动按客户端报告的 CUDA 余量各有独立口径。一次真实 16 MiB 共享映射在双方都扣费，进一步核算须识别同一底层存储及驱动私有开销。 [Thor 组合实测](evidence/serve-mps-aggregate-20261213/README.md)

## 受管 CUDA 客户端的启动与退出

服务容量中的 `owned_cuda_mps_limit_mib` 启用设备 0 的私有 MPS。启动器继承已持有的 GPU 租约，在私有目录启动前台控制器，设置精确的 MiB 数，并以原 PID 执行模型。原生服务在读取权重前确认 CUDA 连接、客户端的精确额度、私有服务器归属和实际客户端 PID。模型的 pidfd 就绪后，原监护者清理子树，内核报告无子进程后结束并释放其租约副本。

Thor 驱动把 1025、1536、2047 MiB 都显示为 `1G`。启动协议核对控制命令成功、同一实例的读回精度、以及模型实际接收的逐 MiB 配置。独立新 CUDA 上下文的可用显存差值逐字节吻合这些档位。单客户端能力覆盖现有 CUDA 分配合同；页缓存、主机内存、其他客户端和导入分配仍须分别计量。 [L2 回执](evidence/serve-owned-mps-20261213/README.md)

## CUDA MPS 客户端与主机内存

Thor 上的驱动已验证能限制单个 MPS 客户端的四类设备申请。启用 `--require-cuda-mps` 可在模型加载前确认客户端实际连入 MPS。两个各 320 MiB 的客户端可以共用同一个 512 MiB 配置的服务，Linux 与 MPS 各自的 512 MiB 也能容纳单进程同时持有的两块不同类型的 320 MiB 内存。锁页和匿名内存超限时，Linux 仅终止测试域内的进程。生产监护器通过父子关系和驱动 PID 识别连入同一 MPS 的额外兄弟进程。下一步是把受管启动与清理、已准入的客户端数量及全部设备分配通道纳入单服务预算。 [定向设备回执](evidence/serve-mps-resource-limit-20261213/README.md)

## 在登记的主、轻配置复核两处降额

从设备登记的 rev666 单独移植两项内存保护。对照构建逐字节复现已发行引擎，1,122 个运行时输入中变更 26 项。主配置在请求开始前降额，轻配置在实际读取 33.8 MiB ASR 权重后降额。两档均返回可识别的 503，原进程保持就绪并答出 42，恢复额度后成功转写同一段中文录音。同一 GPU 租约内运行 2 个模型进程、6 次 SDK 请求，20 份生产状态摘要一致。设备仍登记 rev666。下一步封装候选并验证监护接管和回退。 [两档实机回执](evidence/serve-model-asset-headroom-20261203/registered-base.json)

## 降额后的同进程 ASR 恢复

在一条真实 TLS 转写请求中，ASR 子进程已从固定权重文件直接读入至少 35.0 MiB 后，才下调独立服务域的额度。该请求返回 503 和 asr_resource_exhausted，设备权重为 0 字节。原进程保持就绪，普通 Chat 答出 42。恢复额度并等待原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”。只启动 1 次模型、发送 3 次 SDK 请求，用时 39.4 秒，内核 OOM 计数为零，测试域和监听已回收。 下一步将通过业务短验的改动合入主线并保留可回退发行。 [实机业务回执](evidence/serve-model-asset-headroom-20261203/business.json)

## 可选权重传输中的内存变化

可选模型在排队后、校验元数据后和传输权重时重新检查主机及 cgroup 剩余内存。在 Thor 的独立进程中，三个时点分别将实际内存上限从 3 GiB 降到 128 MiB，1,876,091,704 字节的 ASR 文件均得到资源不足错误，原输出保留。每次随后都在同一 PID、同一低额度读完并校验 VAD 权重。三个读取子进程和三个后续 VAD 子进程均已回收，内核 OOM 计数为零，另有 9 项接口回归通过。下一步用真实转写请求在权重已经开始传输时降低额度，复核 503、同进程 Chat 和恢复后的完整转写。CUDA 统一内存的物理硬上限仍待解决。 [实际内核与读取器回执](evidence/serve-model-asset-headroom-20261203/kernel.json)

## 真实语音受限时的同进程恢复

真实语音请求在服务祖先只剩约 1.5 GiB 余量时返回 503 和 asr_resource_exhausted。ASR 权重仍为 0 字节，独立文本请求在同一 PID 答出 42。恢复额度并经过原有冷却后，同一录音完整转写为“甚至出现交易几乎停滞的情况。”，设备上读取到 1,876,017,152 字节语音权重。官方 Python SDK 经原生 TLS 发出 3 次请求，模型共启动 1 次，耗时 40.294 秒。临时域及监听均已回收，20 份生产文件逐字节一致。下一步合入并制作可回退的服务包。 [原生 TLS 验证](evidence/serve-optional-memory-20261203/business.json)

## 可选模型的内存余量

22 个服务文件中的 32 处可选内存申请已同时检查整机可用量和可见 cgroup v2 祖先的剩余额度。在真实 128 MiB、无交换的服务域，旧的整机检查对 32 和 256 MiB 均放行，新入口放行 32 MiB、在分配前拒绝 256 MiB。无限额对照均放行，5 项 CPU 检查通过，OOM 计数未增加，临时内核域已删除。普通文本已有独立准入。下一步用同一真实服务进程验证语音受限、Chat 可用和额度恢复后的转写。 [内核实测](evidence/serve-optional-memory-20261203/kernel.json)

该入口读取进程的统一层级成员和挂载根，取叶与可见祖先的最小 `memory.max - memory.current`。读到有限上限却无法确认用量时，沿用各可选功能的资源错误。这是一笔申请前的瞬时观测，并发申请之间没有原子预留。Thor 驱动分配的计量范围仍需分别实测。

Guardian 在独立的私有 seqpacket 通道接收运行中 journal 辅助线程的物理内存样本。
采集与 journal 的事务使用不同套接字。控制循环、进程回收和状态查询均可在读端
阻塞时继续。状态中的 `guardian_memory` 为 `OPEN`、`LOW` 或 `UNKNOWN`。
超过两秒的样本失效，恢复观测需要一次始于缺口之后的读取。低值或缺失会阻止
新的资源授权。已就绪的模型继续服务。版本归因保留进程存活时的样本，并在
故障后重新核验，随后才允许切换。[候选验证](evidence/serve-memory-watchdog-stall-20261128/guardian-cpu.json)


原生资源安装、前后台进入、旧域清理、跨boot续办与冷许可组合已
完成针对性CPU验证。创建/运行路径直接使用Linux能力，systemd
适配是显式选配。当前继续统一DRAM与memcg压力观察/合格profile
切换组合、适用模型业务和可回退发行；R08尚未完成。

## 已确定合同

- 显式管理员安装本项目命名的资源层级，目录/限额控制文件保持root所有，
  不移动、停止、改限额或接管任何既有进程/资源域；普通服务不隐式
  安装。管理状态须持久绑定原服务、部署和内核域，初始化/升级/
  跨boot/卸载不能丢失原停止意图或恢复额度。
- `outer`与`service`分叶，内存及任务限额分别生效；回收旧业务域
  不包含外层监护者。辅助观察失能不能据此杀掉健康业务。
- 子进程在执行Guardian及任何业务前进入已选域；迁移接口只写0，
  只移动调用者自身，不提供任意PID迁移API。root入口FD在降权前关闭；
  普通UID打开service入口，内核共同祖先权限限制迁移在自有安装内。
  不把API只写0称为内核仅允许当前PID，不引入setuid安装
  或外部守护程序。新进程取得完整外层实例/原状态权限后，才可
  对其持久绑定的旧域执行回收；JSON、单次/proc扫描不能提供授权。
- 实际cgroup2文件系统、boot、命名空间、目录inode及控制限额须
  一起核验。内核`populated=0`证明该域无活任务，不等于原GPU设备
  已可用；新模型仍须原设备准入/探测合同。被删换的域不能冒充
  原域，域不存在不能默认为已经完成全部清理。
- memcg不包含所有Thor驱动/物理分配，不能宣称硬物理RAM上限。
  CPU/统一DRAM全局观察与设备计量须分别记录，不能将两者峰值相加
  或把host分配称为SSD卸载。完整压力/降级/恢复组合仍在R08内。

依据：[Linux cgroup v2文档](https://docs.kernel.org/admin-guide/cgroup-v2.html)
及[Linux 6.8 cgroup实现](https://github.com/torvalds/linux/blob/v6.8/kernel/cgroup/cgroup.c)。
仅学习系统接口与权限合同，没有复制外部实现。实际Thor权限行为
由下述CPU检查确认，不能只从上游源码推断已验。

## 当前开发与后续接线

`resource_kernel.py`已开发实际新域创建、fd/inode核验、降权后重新打开FD的
受限自进入、分叶限额和内核整域kill/空域观察。它是内部原语，
没有给用户提供绕过原实例、启动记录或设备合同的重启入口。

冻结7项真实内核CPU：降权进入、监护叶保持、含fork后代的pids
限额/整域回收、64MiB域内OOM、观测失败不发信号、域/命名空间
替换拒绝和普通文件/错误FD拒绝。只新建测试层级，结束回收；
不设置宿主GPU规则，不查询NVML/加载模型，不干预既有服务。

仍须持续完成管理员持久安装/中断续办与卸载、封包/原生启动接线、
新外层按实际旧域退休原slot、与R07冷启动设备域组合及跨boot，
再完成统一DRAM压力保护、针对性业务与可回退交付。当前原语
开发或局部CPU通过均不等于R08/R09完成。

[7不同CPU接受](evidence/serve-resource-kernel-cpu-20261112/README.md)，6.470秒/0GPU。首轮OOM夹具未保证驻留已定点修复并补过，原失败保留。该首组仅核验内核原语；后续封包/持久管理/运行接线进展见下文，R08/R09仍未交付。


## 持久安装与卸载（针对性 CPU 接受）

`q4t service resource-domain init/init-resume/status/remove` 显式管理
root命名空间。private安装意图先持久，再创建实际内核域，最后发布
只读能力回执；原域/服务/UID/限额保持。首次写入中断可续办，已
发布的private历史丢失不能重新bootstrap，ready回执丢失只修复副本。
卸载先撤新准入，不杀业务；确认outer/service均空后先写empty
检查点，再删原inode。中断可续办，换域拒绝，保留removed历史。

冻结12针对性CPU：8安装管理（真实新内核域、原子写入/发布/删除
故障、活动业务不被终止、原身份/权限/锁）+2直接内核权限/身份
回归+2封包库存/搬迁导入。无GPU、无宿主设备策略变更。当前仍须
实现运行接线、跨boot原历史继承及模型业务，不将管理接口当交付。

2026-11-12。资源域持久管理[12不同CPU接受](evidence/serve-resource-install-cpu-20261112/README.md)，累计2.078秒；首8/10内核及封包调用失败的原记录保留，只补4受影响项全过。安装/续办/撤准入/空域删除与历史保持通过，自有域和安装临时目录全清，0GPU/默认保持。继续实际原域绑定、新实例回收、跨boot/冷启动组合及全部任务。


## 原资源绑定与启动接线（针对性 CPU 接受）

`resource-domain enter --directory DIR -- /绝对路径/q4t service outer-run …`
是显式管理员入口。调用者自身先进入outer，再释放安装管理锁，设置
no_new_privs并清除root UID/GID，只保留目标账号已有video/render设备
附加组，exec普通用户外层命令；不继承管理员附加组或新增成员资格。
公开ready回执与实际cgroup身份必须一致。service迁移FD在永久降权后
打开；接收者再按普通UID重新打开。每次子启动先核对原回执，
只写0进入service，然后关闭该FD再exec Guardian。普通run路径
不能静默忽略已给出的资源能力。

原资源回执、实际inode/boot/服务ID随原启动ticket一起先持久，再
允许fork。新观察者必须先取得实际独占guardian实例锁，原启动
记录须匹配所持资源域；仅此时可对原service叶执行cgroup.kill。
先完成内核空域核验，再取原核心账本写锁，避免遗留journal进程
持锁阻塞回收。按原ticket退休slot，保持停止、设备保护、代次、
失败/冷却及额度；写入中断继续，丢回执不重复扣减。新空域、错
部署、仍存活的原实例均不能取得清理授权。

本组冻结28 CPU：10新实际root进入/降权/FD关闭及新实例原域回收
用例（含真实孤儿、旧writer持锁、丢出生回执、换域/部署、活实例、
core写入中断和外层回执丢失），2直接内核、8原策略、4原存储、
2连续运行、2封包。只操作新建自有CPU域，不使用GPU、NVML或
设备规则。跨boot资源再建立、宿主适配及R07组合仍必须继续。

2026-11-12。资源启动/新实例原域核验首28 CPU全过，累计11.182秒；实际孤儿与旧writer回收、停服/设备保护/额度保持及拒绝边界通过。复核补1项实际原生Guardian+CPU四角色组合，检查所有角色进入同一service叶、迁移FD不泄漏、显式stop与卸载闭合；仅运行该新增项，不重复已过28项。0GPU，继续全部计划。

2026-11-12。原资源启动/新实例核验[29不同CPU首过](evidence/serve-resource-launch-cpu-20261112/README.md)，累计14.466秒；原28+新增1实际Guardian四角色组合通过。原域回收/写锁释放、停服/故障/额度保持、角色入域/FD关闭与stop卸载闭合；自有域全清、0GPU/默认保持。继续跨boot、宿主适配、R07组合与全部计划，未发行。


## 跨 boot 再建立（针对性 CPU 接受）

新增 `resource-domain renew`，显式enter也续办该原安装。实际boot
改变且旧路径不存在时，先持久保存原record和新boot的renewing
检查点并撤公开准入，再建立同一服务/域UUID/UID/限额的新内核域。
完成后保留previous_record，公开新的inode/boot与递增revision。
不重置核心、外层、设备预算或人工意图；未选配置不会自动安装。
同boot域消失、其他进程创建同名域、撤销/removed安装均不重新
初始化。中断后只能续办原目标；再次boot必须仍满足旧路径消失。
旧boot卸载可以直接留removed历史，不为了删除而创建新内核域。

冻结13项针对性CPU：8历史boot数据+实际新内核域，覆盖重建、
同boot丢域/新boot同名域拒绝、部分写入、ready回执失败、再次boot、
旧boot卸载与显式进入；2直接管理、1实际Guardian角色、2封包。
不执行宿主重启，不查询GPU/NVML，不把历史夹具称为实机重启验收。
原资源绑定的跨boot未知出生slot核验仍须接续实现。

2026-11-12。资源跨boot再建立[13 CPU首过](evidence/serve-resource-renew-cpu-20261112/README.md)，累计4.722秒；明确历史boot夹具+实际自有内核域，0宿主重启/0GPU。原身份保持、中断续办、同boot丢域/同名域拒绝、撤销不复活与显式进入通过；域全清/默认保持。继续跨boot未知出生slot组合、宿主适配和全部任务。


## 跨 boot 未登记出生与重复重启（针对性 CPU 接受）

原启动必须在fork前持久记录原资源域。新实例持独占实例锁，实际
进入同一管理员安装的新epoch，并确认新service叶为空后，可以
核验原boot的未登记出生slot；来源/目录/域UUID/UID/限额及递增
安装revision必须连续。仍有已知当前boot owner时拒绝，不把它
归入旧资源证明。普通服务启动会在取GPU租约前拒绝未核验的旧
outer attempt，不能从process路径绕过原资源核验。

原ticket/generation/owner先持久写检查点；若核验中再次宿主
重启，只能保持这份检查点并推进实际目标boot。不能重新选择
当前slot、清空停止/设备保护或返还模型/外层额度。资源绑定的
旧记录必须经实际资源入口核验，不能退回仅看JSON的路径。

冻结31针对性CPU：6新增历史资源绑定+实际root域、8跨boot（含
新增检查点再次boot）、8策略、4存储、3运行（含新增绕过拒绝）、
2封包；不执行宿主重启、不用GPU。后续宿主适配、冷准入组合与
真实模型业务/发行继续。

2026-11-12。跨boot原资源核验[31 CPU首过](evidence/serve-resource-reboot-cpu-20261112/README.md)，累计6.995秒；历史boot数据+实际新域能力，0宿主重启/0GPU。出生回执缺失、重复boot检查点续办与原停止/设备保护/额度保持通过；错域/新boot owner/普通启动绕过拒绝。自有域全清、默认保持，继续统一后台/宿主适配、冷准入与全部计划。


## 迁移权限修复（针对性 CPU 接受）

Linux 6.8按cgroup.procs打开时的凭据核验共同祖先权限，原root打开
再传递的方案权限过大。未发行候选改为kernel/installation v2，旧v1
拒绝使用；没有已发行v1资源安装需要迁移，旧证据保留来源身份。
只委托安装根与service的cgroup.procs、service的cgroup.kill给运行UID；
outer入口、所有threads入口、限额/层级控制保持root。父域memory/pids
控制器持续启用，禁止进程进入父域。首次进入outer后关闭root FD、
永久降权，再打开service FD；接收/子启动也重新打开以固定实际凭据。

内核权限按域划界，不按目标PID的UID划界。运行UID可在已委托安装内
向service迁移进程；它不能拉入安装外的进程或逃回root拥有的outer。
同UID服务进程本来共享信号/私有状态信任域，不把它宣称成相互安全隔离。

冻结20 CPU：5新权限负控（实际继承FD针对本次新建的同UID/root域外
进程、业务逃逸、外部自进入、root打开拒绝、控制权限漂移/旧格式）；
4直接内核（自进入/清理、pids、OOM、错误FD），3安装（部分创建、
活动卸载、普通用户读取），4实际启动（降权/关闭FD、完整Runtime旧
writer回收、原生四角色、后台四角色），1跨boot显式进入、1原资源
跨boot核验、2封包。只新建自有CPU进程/域，不设置GPU规则、查询NVML、
操作既有服务或宿主开机项。验证后继续宿主适配/冷准入及全部任务。

2026-11-12。资源迁移权限[20针对性CPU首过](evidence/serve-resource-delegation-cpu-20261112/README.md)，累计11.477秒/0GPU。实际继承FD拒绝自建域外同UID/root进程，业务逃逸/改限额拒绝；普通UID进入、pids/OOM、完整恢复和前后台四角色通过。未发行候选v2采用降权后打开FD，域全清/默认与宿主服务保持。继续宿主适配、冷准入和全部任务。

## 原生资源压力组合（开发中）

controller配置v6绑定外层实际安装回执；CPU采集worker须确认自身
位于原service叶，分别读取memcg、memory.events/pids.events及
固定/proc/meminfo。独立进程2秒上限、单slot，采集错误/超时只撤
观测，健康模型继续；未回收slot不能被新worker或新模型绕过。

memcg当前量持续达到已配置memory.high时，沿用合格profile策略
和持久预算提出light；历史high事件本身不能当当前压力。全局低
MemAvailable仍独立生效。升档须两类观察都持续有效，资源域还须
有容纳已合格primary/light差值的余量；该保守约束是额外准入，
不是把物理内存与memcg相加，也不是GPU分配的计量保证。

新启动仍由现有全局容量、Guardian设备准入与内核已配置限额保护；
新观察不能发放启动权限、抹除保护或覆盖人工STOPPED。硬memcg
OOM整组退出继续由原外层资源清理/恢复链处理，不当观察缺失。

2026-11-12。R08原生资源压力组合开始接线：v6 controller绑定原资源回执，独立有界CPU采集器分开读memcg事件/当前量与全局MemAvailable；失败只报观测降级，不信号模型。持续真实memory.high压力接已有合格light切换，升档须全局与资源域共同恢复；不把两个计量相加或声称物理RAM硬上限。新采集slot纳入原整树回收，原停止/设备保护/切换预算保持。尚未测试；继续成组针对性CPU及必要业务交付，全部总任务继续。

2026-11-12。资源压力组冻结17针对性CPU：10新观察/合格profile提议/缺失隔离/实际自有memory.high与worker回收、4直接原合同/持久profile/原生Guardian角色及3封包。当前接线覆盖普通资源外层启动；源码审查已明确版本恢复命令另建v5 controller配置，需要下一组为当前与保留payload补兼容接线和证据，不能把当前普通路径通过称完整R08。CPU组0GPU/不改宿主服务；全部总任务继续。

2026-11-12。原生资源压力[17不同CPU接受](evidence/serve-resource-memory-cpu-20261112/README.md)，18调用累计20.672秒；首1夹具high节流超时保留，定点修复补过。实际内核high/独立物理计量、采集worker回收、合格profile门控与原生CPU角色入域通过，0GPU/自有域全清/默认保持。继续版本恢复当前及保留payload资源接线、实际冷/恢复业务发行及全部总任务。

## 版本恢复组合实施合同（待实现）

版本恢复为每个payload独立生成controller配置，必须把原资源绑定
传到primary与fallback。保留包原件不修改；为历史v12—v16生成
独立适配副本，只回补资源客户端/配置/清理与profile门控，并组合
既有冷准入及profile历史适配。原模型故障处理等无关方法保持，
不能用当前controller整文件替换旧controller。

资源采集器由固定root包提供，配置同时固定其路径和SHA256。
保留控制器仍使用自己的原依赖；资源客户端可精确嵌入已有纯
profile_memory模块，避免改写历史包source清单。验证副本时从
已接受原包逐字节重建每项修改，其他文件和模型/客户端合同保持。
采集器哈希核验在受限辅助worker内执行，不能给健康主循环增加
文件IO。没有选资源域时维持原v5路径；选择时不得静默丢失观察。

随后冻结这组适配/双payload命令/异步故障与原样回退CPU清单，再
准备实际组合业务；当前所有总任务仍未结束。

2026-11-12。版本恢复资源组冻结18针对性CPU：8新精确适配/原包和无关方法保持/双payload接线/真实sealed worker与身份负控，7直接新客户端/原profile/无资源版本/旧CLI回归及3封包。另冻结1次已接受v16真实旧包的只读来源核验与独立适配封包，不启动模型。全部0GPU；只有具体失败才定点补验，当前默认及冻结R07不变，总任务继续。

2026-11-12。双版本资源[18不同CPU接受](evidence/serve-resource-version-cpu-20261112/README.md)，20调用累计11.908秒；原2夹具错误保留并定点补过。真实已验v12原件10155da3的独立适配59934942逐字节核验通过（两次来源检查3.717秒，首版本断言错误保留），原件/无关故障方法/历史清单保持。0GPU/默认与R07不变；继续实际外层资源业务、冷准入和可回退交付，全部任务保持。

2026-11-12。实际外层资源短验02失败：2次模型派生/0Chat/0探测，24.958秒后重复故障保护；日志明确NvRmMemInitNvmap Permission denied。资源入口清空附加组，导致原运行用户丢video权限；CPU夹具未覆盖CUDA设备DAC。自有进程/端口/资源域已清、原锁released，默认/其他服务不变。已开发仅保留目标账号已有video/render成员资格的永久降权，清除管理员附加组，仍要求no_new_privs；资源及直接设备入口共用。冻结4新CPU（实际文件DAC旧/新对照、nvmap只读access判定、不回root、缺身份/权限负控）+3直接资源/原生角色+3封包，共10项。原GPU预算累计已用2/3启动，完整补验仍需额外启动额度；R07原冻结入口同类问题也保留为待更新，不执行旧计划。

## CUDA 异步池的设备侧计量

已有 256 MiB 探针覆盖匿名、cudaMalloc、cudaMallocHost 和 cudaMallocManaged。cudaMalloc 的已触页负载使主机可用量下降约 257 MiB，memcg 增量接近零。推理代码另外使用流有序分配，进程的请求字节配额、CUDA 池在用字节、该池保留的后备存储和内核资源域属于不同计量。四种旧分配复用原记录。[历史实测](SERVE_STARTUP_MEMORY_RESULT_2026-11-03.md) · [NVIDIA 对池使用量和保留量的定义](https://docs.nvidia.com/cuda/cuda-programming-guide/04-special-topics/stream-ordered-memory-allocation.html)

独占租约内运行两个独立探针进程，每次分配 256 MiB，核对 GPU 写入首尾、同步释放及主动 trim。调用者进程负责观测，每个检查点两次读取内核原服务叶。探针使用临时原生资源域，结束时清理。复验须从当前工作树以普通用户运行，sudo 只用于建立临时域和进入观察者叶。

```sh
mkdir -p build/pool
/usr/local/cuda-13.3/bin/nvcc -std=c++23 -ccbin g++-14 -arch=sm_110a -Xcompiler=-Wall,-Wextra,-Werror tools/serve_startup_memory/memory_probe.cu -o build/pool/memory-probe
python3 -B tools/evalscope/gpu_exclusive.py --compute-backend nvml --inherit-lease --output .q4t-work/async-pool/lease -- python3 -I -B tools/serve_startup_memory/native_pool_stage.py --binary build/pool/memory-probe --output .q4t-work/async-pool/observations
```

Thor 上两次 256 MiB 的 cudaMallocAsync 已由 GPU 全量写入。默认阈值下同步释放后池在用量与保留量均回到基线。阈值设为 256 MiB 时，同步释放后在用增量为零，池仍保留 256 MiB，主动 trim 后保留增量才回到零。两次持有分配期间，服务 cgroup 的四个 memory.current 样本仅比基线高 13.0～13.5 MiB。内存池在用量、保留量及 memcg 应分别读取。下一步仍需解决整机物理 DRAM 的硬边界。使用单一租约、两个独立进程，模型启动 0 次，临时资源域已清理，默认服务状态和文件摘要保持一致。[设备回执](evidence/serve-resource-charge-20261126/device.json)

### 同一资源域的硬上限对照

在上述驱动命令中加入 `--hard-limit-control`，并为本次运行选择新的租约和输出目录。驱动为两个短进程新建同一个 128 MiB 的服务叶，将 `memory.swap.max` 设为零。每个探针在自己的 CUDA 上下文内只申请一次 256 MiB。

第一个探针逐字写入匿名页。观察者位于另一资源叶，核对该进程已进入专有服务叶，记录内核的 `max`、`oom` 和 `oom_kill` 事件及进程退出信号。第二个探针通过 CUDA 池申请相同字节数，在 GPU 上写遍负载，读回首尾数据，同时记录 `memory.current`、池在用量和保留量。同步释放及 trim 各有独立检查点。结束时驱动核对原服务叶和观察者叶均已回收。

若同一内核也在 GPU 探针到达持有检查点前触发专有资源叶 OOM，驱动记录这次内核拒绝、退出信号和事件增量。仅有进程退出、超时或普通 CUDA 错误时保留失败现场。两种分配的结果只能说明这两个实际路径。

### GPU 直接读写系统分页内存

Thor 上的 CUDA 13.3 可以在设备报告 `pageableMemoryAccess=1` 时访问由操作系统分配的分页内存。已有的 CUDA 池实测中，256 MiB 的 GPU 负载能够越过服务叶的 128 MiB 限额。分页对照用于检验另一条实际分配路径，所有页面仍属于 Thor 的统一物理内存。[CUDA for Tegra 13.3](https://docs.nvidia.com/cuda/archive/13.3.0/cuda-for-tegra-appnote/index.html) · [既有 CUDA 池实测](evidence/serve-resource-pool-quota-20261202/memory-max.json)

构建前述探针后，在新的输出目录运行分页对照。单个严格租约覆盖两个独立 CUDA 进程。驱动在自己的资源域内设置 128 MiB `memory.max`、零交换空间和整组 OOM。

```bash
python3 -B tools/evalscope/gpu_exclusive.py --compute-backend nvml --nvml-session --inherit-lease \
  --output .q4t-work/pageable-charge-01/lease -- \
  python3 -I -B tools/serve_startup_memory/native_pool_stage.py \
  --binary build/pool/memory-probe --pageable-control \
  --output .q4t-work/pageable-charge-01/observations
```

每个探针使用同样的私有匿名映射，分别申请 32 和 256 MiB。映射两端的保护页让观察进程按实际地址范围读取 `smaps`。CPU 写入每个字，GPU 原地变换。GPU 同步后、CPU 再次访问前，观察进程读取已驻留匿名页和资源域计量。随后 CPU 逐字复核并解除映射。如果内核回收超额进程，回执同时记录受保护的 PID、退出信号、资源域内 OOM 事件和最后到达的阶段。完整服务的物理 DRAM 上限仍需覆盖其他分配器和子进程。[CPU 和构建记录](evidence/serve-resource-pageable-charge-20261203/cpu.json)

Thor 的 32 MiB 匿名映射经 CPU 初始化后，GPU 原地变换了 8,388,608 个字。GPU 同步后、CPU 再次访问前，两次内核采样均表明整段映射驻留，随后 CPU 逐字读回通过。同一资源叶的 256 MiB 请求在 CPU 填充阶段被内核回收。硬限额为 128 MiB，两个短进程和临时资源域均已回收，模型启动 0 次。后续把已实测的分配路径与实际应用的配额、释放和恢复接通。 [实机记录](evidence/serve-resource-pageable-charge-20261203/device.json)

## 2026-12-07 的 NvMap 进程计量

Thor 上分别用 cudaMalloc 和保留型 CUDA 池分配 256 MiB，并由 GPU 写满。直接分配持有时该进程计数相对基线的增量为 0 字节，异步池持有时该进程计数相对基线的增量为 0 字节。释放与 trim 的池计数、系统总量及该 PID 的原始读数均已记录。全服务统一内存硬上限仍待独立证明。本次 NvMap 全局总量在所有检查点也为零，/proc/meminfo 缺少 NvMapMemUsed。CUDA 池自身记录了完整的 256 MiB，同步释放后仍保留 256 MiB，trim 后回到零。 [设备回执](evidence/serve-resource-nvmap-20261207/device.json)

用资源诊断工具 `tools.serve_startup_memory.nvmap_accounting` 在独占 GPU 租约内传入既有 `memory_probe` 可复验。采集器记录目标子进程所有匹配行和系统总量，保留零值、缺行及多行的区别。设备要求特权读取 debugfs 时，操作员可用 `--sudo-read` 只读固定表。NVIDIA 将该表的 total 用于估计设备已分配内存。 [CUDA for Tegra](https://docs.nvidia.com/cuda/cuda-for-tegra-appnote/index.html#estimating-total-allocatable-device-memory-on-an-integrated-gpu-device)
