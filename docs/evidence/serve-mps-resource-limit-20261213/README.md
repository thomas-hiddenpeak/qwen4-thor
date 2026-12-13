# Thor 上的 CUDA MPS 限额、启动检查与进程归属

2026-12-13 的 L2 覆盖一台 Thor 的 CUDA 上下文、两个临时 Linux 资源域、实际 `q4t serve` 入口和生产监护器的进程归属函数。运行时版本 13030，驱动报告 13020，内核为 6.8.12-1021-tegra。私有 MPS 使用系统现有程序。设备登记仍为 STOPPED 的 rev774。八次独占租约累计 30.898 秒，含一次失败和一次定位，模型启动与客户请求均为 0。 [摘要](summary.json) · [原始记录、执行代码与编译输入](runs.tar.gz) · [登记回执](../serve-assistants-terminal-release-20261213/issued.json)

## 驱动和主机分别约束哪些申请

每种 API 在同一 PID 依次申请 32、768、32 MiB。成功的申请实际写满、校验首尾并释放。MPS 驱动设置与客户端上下文均独立核实。

| 实际路径 | MPS 512 MiB | 同一 MPS 服务调整为 2 GiB | 额外启用 512 MiB 的 Linux 内存域 |
|---|---|---|---|
| `cudaMalloc`、`cuMemAlloc`、`cudaMallocAsync`、`cudaMallocManaged` | 四条 768 MiB 申请均返回 CUDA OOM，原 PID 随后均能申请 32 MiB | 四条 768 MiB 申请均成功 | 复验 `cudaMalloc` 得到相同 OOM，内核没有杀死客户端 |
| `cudaMallocHost`、匿名 `mmap` | 两条 768 MiB 申请均成功 | 两条 768 MiB 申请均成功 | 两次各由内核终止唯一的测试进程。只把主机限额放宽至 2 GiB 后，同一 MPS 服务下两条 768 MiB 申请均成功 |

仅给客户端设置 `CUDA_MPS_PINNED_DEVICE_MEM_LIMIT=0=512M` 时，实际连接到 2 GiB 的 MPS 服务同样能限制前四种申请。若 IPC 路径没有 MPS 服务，CUDA 会建立直接上下文，六项 768 MiB 申请全部成功。运行时、设备属性和驱动报告的总显存，在 512 MiB、2 GiB 和直接上下文中都是 131,920,637,952 字节；可用值随配置与现场而变。 [原始分配和控制命令](runs.tar.gz) · [NVIDIA 对 Tegra 的 MPS 说明](https://docs.nvidia.com/cuda/cuda-for-tegra-appnote/index.html#multi-process-service-mps) · [NVIDIA 客户端内存限额](https://docs.nvidia.com/deploy/mps/595/when-to-use-mps.html#limits)

有两项整服务硬上限反例。两个客户端在各自 512 MiB 设备限额下同时持有 320 MiB。另一个单进程在 MPS 与 Linux 均限为 512 MiB 时，同时写满并保持两块带有不同数据的 320 MiB 设备内存和匿名内存，主机资源域当时读数约 361 MiB。两次主机 OOM 均留下本域内核计数，之后同一个 MPS 服务还能处理新客户端。[分配、OOM 计数与释放记录](runs.tar.gz)

## q4t 启动入口及受管配置

新的可选 `--require-cuda-mps` 会先初始化所选设备，再读取本进程的 `cudaDevAttrMpsEnabled`。五个用例直接运行候选 q4t。缺少 MPS、有无 `--no-budget` 均报告直接上下文；对该进程隐藏 GPU 时返回明确设备错误。已连接的强制模式和未选择该选项的直接模式均到达下一条故意无效的 web policy 并正常报错。五例均在权重读取、业务监听及客户状态创建前结束。 [最终启动租约](lease.json)

首次隐藏 GPU 时，尝试用 `cudaFree(nullptr)` 初始化上下文触发了项目的清理失败保护。保留了首次退出、实际调用栈以及修正后的同例输出。最终实现使用 `cudaGetDevice` 和 `cudaSetDevice` 初始化，原有 CUDA 清理保护继续生效。9 个原生合同和 19 个受管合同检查了默认和显式配置、资格声明、回退档位、签封参数与观测身份。两份配置 schema 经生成器复核。受管签封合同中的模拟发行夹具与真实硬件测试分别记录。[完整证据](runs.tar.gz)

首次 CPU 运行暴露了稀疏检出缺少既有回包，以及新测试对 schema 名称的错误假设。已取回已登记夹具并修正测试。配置生成器另检出 19 个输入摘要需刷新，其中 16 个在本次基线已过期；已按源码重算，输入语义规则内容逐项相同。原始错误记录在归档的 `build/` 内。

监护器另用真实的私有 MPS 和两个同 UID 客户端验证了三次进程快照。管理进程同时拥有前台 MPS 控制器、服务器和原客户端时没有冲突。另一个同 UID 的兄弟进程连进同一路径后，原生进程树、NVML 和 MPS 客户列表交叉确认，现有监护器准确报出其 PID；它退出后冲突消失。只把原模型客户端当所有者时，监护器始终把外部服务器认作冲突。本轮使用的是监护器现有归属函数，真实 LLM 自监护启动和接管仍待单独验证。 [进程树与原始观测](runs.tar.gz)

## 复核和下一步

在仓库根执行 `python3 -IB docs/evidence/serve-mps-resource-limit-20261213/verify.py` 即可离线重算结果。归档包含三个探针源码、所有设备驱动脚本和原始租约。将 `reproduce/` 放到源码的 `build/serve-mps-resource-limit-20261213/` 即可查看各租约的原始命令。三个小型探针用 g++-14 以相同命令重建均获得完全相同的可执行文件摘要。主机构建示例如下。

```sh
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror \
  -I/usr/local/cuda-13.3/include probe.cpp -L/usr/local/cuda-13.3/lib64 \
  -Wl,-rpath,/usr/local/cuda-13.3/lib64 -lcuda -lcudart -o probe
```

若部署要求整服务硬上限，下一步须确定所有可能的 CUDA 客户端和分配通道，在同一服务预算内分配主机、设备、控制进程与驱动开销，再用逃出该预算的反例检验。受管 MPS 的真实启动、异常退出后的清理和设备租约交接可先独立验证。普通 rev774 部署可继续使用原有入口。 [有限队列](../../DELIVERY_QUEUE_2026-12-12.md)
