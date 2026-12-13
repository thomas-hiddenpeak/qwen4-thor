# 私有 MPS 驱动开销、超预算启动与实际业务

2026-12-13，Jetson AGX Thor，NVIDIA r595，CUDA 13.3。生产构建使用同一个哈希的 1,606 项预留计划，合计 85,541,278,088 字节。五次严格 GPU 租约覆盖四次真实启动尝试，其中一个模型进入就绪并完成两次生成。26 项 CPU 合同与协议清单通过。设备登记为 rev774、STOPPED。 [原始回执摘要](summary.json) · [业务租约](lease.json)

| 真实启动 | 结果 |
|---|---|
| 上一阶段实际业务使用的程序，MPS 客户端 8 GiB | 四次分配成功后发生 CUDA OOM，q4t 计入的峰值为 8,502,069,248 字节，四次分配均被回收。 |
| 本次程序，同一计划和 8 GiB MPS 额度 | 返回 `mps_client_limit_exceeded`，包含计划、模型客户端和 q4t 额度的精确字节数。预留分配次数和 CUDA 入账峰值均为零。 |
| 本次程序，MPS 客户端 96 GiB，加原生 `--cuda-allocation-limit-mib 8192` | 返回 `cuda_allocation_limit_exceeded`。预留分配次数和 CUDA 入账峰值均为零。 |
| 本次程序，MPS 客户端 96 GiB，q4t 自动额度 | 完成全部预留，JSON 和 SSE 对 17 + 25 均答出 42，生成以 stop 正常结束，流收到 [DONE]。原 PID 保持就绪，正常退出时回收全部 1,606 项预留。 |

两项检查来自启动时已经验证的配置和必须同时持有的完整预留计划。额度恰好等于计划时准许进入原分配路径。它们是必要条件；CUDA 的实际分配仍可因上下文、可用空间或运行时错误失败，并沿用原回收逻辑。整个准入判断无需 NVML 或采集器采样。使用传统逐项加载的配置继续由原逐笔额度保护。 [原始启动日志与 HTTP](runs.tar.gz)

## 同一 PID 的两个 CUDA 上下文

四个真实客户端各持有 512 MiB 进程额度，分别在后续新客户端额度为 512 和 1 MiB 时，创建第二个 CUDA 上下文。每个 PID 都获得两个不同的 CUDA context ID，MPS 的客户端清单中始终只有该 PID。第二上下文使可用额度从 380,298,288 降至 223,725,664 字节。两种策略下，两个上下文从同一余额扣费。

- 两个上下文同时存活时，任一尝试申请 288 MiB 都会收到 OOM。销毁第二上下文后，原上下文恢复原额度并成功写读 16 MiB。
- 第一上下文实际写满 128 MiB 并核对首尾后，第二个再申请 128 MiB 返回 OOM；第一个仍能读回原数据。先释放第一块后，第二个在同一 PID、同一配置下成功申请和写读 128 MiB。

厂商将 CUDA 内部分配纳入 MPS 的客户端设备限额。本机测得的差值是上下文对客户端额度的扣减，不能作为任意负载的物理页开销常数。 [NVIDIA MPS 客户端限额](https://docs.nvidia.com/deploy/mps/595/when-to-use-mps.html) · [探针与管理接口原始回执](runs.tar.gz)

## 私有服务器的主机内存

私有控制器及其真实服务器位于 Linux 服务叶子，观察者与 CUDA 测试客户端位于单独的外层叶子。通过空闲服务器的 PID、父 PID、可执行文件、cgroup 路径与零个 MPS 客户端核对归属。三次独立空闲观测中服务叶子的 memory.current 为 30,408,704～30,646,272 字节，分别记录了匿名内存、共享内存和内核收费。 [Linux cgroup v2 内存控制](https://docs.kernel.org/admin-guide/cgroup-v2.html) · [原始内核数据](runs.tar.gz)

同一 32 MiB 的服务叶子可以独立启动空闲 MPS 服务器。在另一份相同配置中预置 20 MiB 已触页匿名内存，再创建服务器，内核记录一次成组 OOM 和三个进程被终止，控制器、服务器及占用内存的进程均被回收。外层叶子的 OOM 计数为零，观察者正常结束。这个故障实验期间模型启动次数为零。独立压力域在测试后移除。

## 驱动加载 CUDA 模块产生的隐式分配

各自启动的四个客户端通过 CUDA Driver API 加载含有 32 或 288 MiB 未初始化全局存储的本机 cubin，实际写满存储并运行内核，再读回首、中、尾字节 49、82、113。探针直接链接驱动。EAGER 和 LAZY 两种加载模式都由实际 API 读回。

| 进程额度 | 两种模式的结果 |
|---|---|
| 256 MiB | 32 MiB 模块执行成功，288 MiB 模块在加载时返回 CUDA OOM，同一 PID 随后再次成功执行 32 MiB 模块。 |
| 512 MiB | 32、288、32 MiB 依序执行成功，每次客户端可用额度逐字节减少相应的存储大小，卸载后恢复原值。 |

该结果确定了模块全局存储的收费路径。服务器自身的设备端分配、外部存储及其他驱动通道仍须证明覆盖，整服务物理内存硬上限保持未验。 [物理内存边界](../../SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)

## 复核

在仓库根目录运行 `python3 -IB docs/evidence/serve-mps-driver-budget-20261213/verify.py` 可复核原始 HTTP、驱动、内核计数与旧版回滚。四个临时内核域均已移除，13 份客户及恢复文件逐项核对，最后独立取得并释放了同一 GPU 锁。 [输入摘要](change-validation.json)

归档内的 `driver/` 保存了所有实验源码。复现时将三个历史辅助脚本还原到其原有的 `build/<历史阶段>/` 路径，其余源码放入 `build/serve-mps-driver-budget-20261213/`。首组驱动运行时文件名为 `domain.py` 和 `contexts.cpp`，保存副本分别为 `domain01.py` 和 `contexts288.cpp`；第二组使用其后续版本。从对应的 `lease-*/exit.json` 取得实际命令及参数；每次实验各用一个新结果目录，并通过仓库的严格设备租约执行。对照程序使用上一阶段记录的 ELF，候选使用本提交的生产构建。 [上一阶段 ELF 与业务](../serve-mps-aggregate-20261213/README.md)

```bash
cuda=/usr/local/cuda
flags=(-std=c++23 -O2 -Wall -Wextra -Werror "-I$cuda/include" "-L$cuda/lib64" "-Wl,-rpath,$cuda/lib64")
g++-14 "${flags[@]}" contexts.cpp -lcuda -o contexts
gcc -std=gnu17 -O2 -Wall -Wextra -Werror hold.c -o hold
python3 -IB modules.py
g++-14 "${flags[@]}" module_client.cpp -lcuda -o module_client
```

主机合同使用 `g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -pthread -Iinclude tests/runtime_allocation_quota_test.cpp -o build/serve-mps-driver-budget-20261213/ledger-contract`，然后运行生成的程序。该程序只使用 CPU。
