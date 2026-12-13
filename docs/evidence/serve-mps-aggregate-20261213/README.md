# 私有 MPS 的后续客户端额度与内存归属

2026-12-13，Jetson AGX Thor，CUDA 13.3。源码和有界 L2 业务验收通过。已登记的 rev774 保持 STOPPED。三次真实模型加载、五次 Chat 生成和两次小分配校准共占用五个严格租约，合计约 110 秒。 [回执与文件摘要](summary.json) · [最终业务租约](lease.json)

| 实验 | 驱动和公开业务观察 |
|---|---|
| 独立小客户端，初始 512 MiB | 私有运行中服务器的后续额度设为 1 MiB 后，两个新客户端均在初始化时返回 2，其中一个显式请求原高额度。首次连接的客户端继续成功分配并核对 128 MiB。0 MiB 读回空值，新客户端成功分配 64 MiB，因此配置只接受正整数。 |
| 真实模型 96 GiB，后续 1 MiB | 私有控制器和实际服务器均读回 1M。后来客户端初始化返回 2，原模型通过 JSON 和 SSE 各答出 42，流以 stop 和 [DONE] 结束。服务域 memory.peak 为 16,382,558,208 字节。 |
| 真实模型 96 GiB，后续 256 MiB | 第二个客户端持有并写入 64 MiB，另申请 256 MiB 返回 2，随后申请 1 MiB 成功。两客户端同时在线期间，模型通过 JSON 和 SSE 各答出 42。再从第二个客户端读回首尾字节均为 113。服务域峰值为 16,090,390,528 字节。 |
| 最终构建，未加载诊断库 | 再次拒绝后续客户端，原 PID 的 JSON 回答为 42 并保持就绪。进程映射与 ELF 动态依赖均已核对；服务域峰值为 16,474,308,608 字节。 |
| 共享设备存储校准 | 一个进程创建 16 MiB CUDA VMM 存储，另一进程从 POSIX 文件描述符导入。两端都能读到对方写入的字节，两边的 CUDA 客户端余量均减少 16,777,216 字节，解除映射后均恢复。 |

三个服务域的 memory.high 为 20 GiB，memory.max 为 24 GiB，swap.max 为零。模型、监护者、私有控制器和私有服务器的实际 PID 都属于受管叶子，获准的第二个客户端也属于同一叶子。三次均无内核 OOM 终止；两处监听和服务域均已回收，监护者回收了全部子进程，13 份登记与客户状态逐份核对，独立进程重新取得 GPU 锁。 [原始模型日志、HTTP 回包、内核采样与驱动读回](runs.tar.gz)

在两次带 CUPTI 的模型主进程中，订阅的 127 个公开内存 API 全部启用。两次都记录到 1,626 次同步设备分配、1,124 次异步设备分配、3 次锁页主机分配，两次都未记录到 VMM 创建或设备内存导入。同一采集器在共享存储的阳性对照中捕获了创建、导出、导入和映射。采集范围限于选定 API 和相应 PID，驱动私有开销以及其他客户端或其他负载使用的通道仍需单独处理。 [采集器、原始计数与阳性对照](runs.tar.gz)

此前 96 GiB 限额模型的读数为 `dev_used_gb=114.648`，其计算混入了全设备总量和单客户端余量。新日志分别记录 CUDA 原始字节读数和作用域，MPS 下标注 `mps_client`。本轮 q4t 已链接 CUDA 申请的峰值为 85,714,445,984 字节，Linux 内存域计入的内存和驱动客户端余量分别保留。共享映射已给出重复计量的实物证据。整服务物理内存上限仍需证明独立存储、驱动开销的归属及越额强制。 [既有模型回执](../serve-owned-mps-20261213/README.md) · [剩余工作](../../SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)

最终程序用栈缓冲格式化内存日志；前两次业务使用同样格式及服务逻辑，格式化过程中使用临时字符串。每次使用的 ELF、协议标识及测试驱动摘要均可分别核对。43 项 CPU 合同包括 12 项原生额度、9 项私有 MPS、12 项受管容量和 10 项容量集成。完整配置 schema 另经三个真实回包、一个旧回包、六个字段反例验证；保留了旧 schema 因漏列 `managed_handoff` 而错误拒绝实际回包的记录。 [数据摘要](summary.json) · [离线复核](verify.py)

## 复核与复现

在仓库根目录运行下列命令，可用 Python 标准库复核全部记录。原始档案按实验分目录，`host/` 保存 CPU、schema 和发行状态回执。独立复跑 schema 验证用 Python 的 jsonschema 包。 [定向验收输入](change-validation.json)

```sh
python3 -IB docs/evidence/serve-mps-aggregate-20261213/verify.py
```

若需在相同设备上重做该实验，先将归档中 `drivers/` 下三个阶段目录还原于本源码树的 `build/` 下，按工程文档在 `build/program-python/native` 构建 q4t。实验可执行文件位于 `build/serve-mps-aggregate-20261213/`。在该目录的编译命令如下。

```bash
cuda=/usr/local/cuda
opts=(-std=c++23 -O2 -Wall -Wextra -Werror "-I$cuda/include" "-L$cuda/lib64" "-Wl,-rpath,$cuda/lib64")
g++-14 "${opts[@]}" client.cpp -lcudart -o client
g++-14 "${opts[@]}" holding.cpp -lcudart -o holding
g++-14 "${opts[@]}" sharing.cpp -lcudart -lcuda -o sharing
g++-14 "${opts[@]}" -fPIC -shared cuda_calls.cpp -lcupti -o cuda_calls.so
```

`policy_trial.py`、`calibrate.py`、`business.py`、`business_allowed.py` 和 `business_final.py` 分别对应五份租约。每个驱动接收一个独立的新结果目录，以各自 `lease-*/exit.json` 中的实际 argv 运行。所有 GPU 实验由仓库的 `tools/evalscope/gpu_exclusive.py --compute-backend nvml --nvml-session --inherit-lease --output <租约目录> -- <驱动命令>` 启动。业务驱动通过现有内核资源域工具创建临时 cgroup，在启动实际服务前恢复普通用户身份。最后一组检查服务进程未加载 CUPTI；项目程序与普通服务不依赖该采集器。
