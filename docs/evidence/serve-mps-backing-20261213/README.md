# Thor 私有 MPS 的 CUDA 存储标识

2026-12-13。一个严格 GPU 租约，零次模型启动和业务生成。测试同时持有两块各 16 MiB 的独立设备存储 A、B，把 A 映射到两个不同的虚拟地址。写入 A 后，两个地址的首尾字节都随之改变，B 的首尾保留原值。随后同时保留 A 的首次导出、dup 副本、重新导出以及 B 的导出描述符。 [驱动、原始记录与回收回执](runs.tar.gz)

四个描述符的 `st_dev`、`st_ino`、`mnt_id` 和设备路径全部相同，文件大小均为零。把这些标识当作存储身份会把两块独立分配合并。本台 Thor 的私有 MPS 返回 `CU_DEVICE_ATTRIBUTE_DMA_BUF_SUPPORTED=0`，四个合法映射范围的 DMA-BUF 导出调用均返回 CUDA 错误 1。退出后私有服务已回收，已登记 rev774 的 13 份文件逐份核对。 [数据摘要](device.json) · [严格租约](lease.json)

前一阶段已有的 512 与 256 MiB 客户端还可复算一项独立观察。两次未注入采集器的初始化样本，配置额度减去初始 CUDA 余量均为 156,572,624 字节。带采集器的两次样本均为 166,172,624 字节，相差 9,600,000 字节。这些是四个上下文中的可用额度差，驱动私有物理页的大小和所有负载下的最大开销仍待证明。 [原始数据](../serve-mps-aggregate-20261213/README.md)

精确核算共享用量需要可以确认底层存储的身份。实现一个保守的物理上界允许对共享页重复计费，前提是所有独立分配都被至少一个可强制的额度覆盖，客户端数量和域外驱动开销也有上界。下一步优先查缺少强制额度的通道。 [/proc 与 CUDA 计量边界](../../SERVE_PHYSICAL_RAM_DECISION_2026-11-05.md)

离线核验命令为 `python3 -IB docs/evidence/serve-mps-backing-20261213/verify.py`。复现时将归档的两个驱动源文件还原到 `build/serve-mps-backing-20261213/`，并沿用前一组归档中的 `build/serve-mps-resource-limit-20261213/{startup,stage}.py`。在新目录运行 `g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -I/usr/local/cuda/include -L/usr/local/cuda/lib64 -Wl,-rpath,/usr/local/cuda/lib64 backing.cpp -lcudart -lcuda -o backing`。随后用上一组相同参数的仓库独占工具运行 `run.py`，输出到新目录。 [前一组驱动还原说明](../serve-mps-aggregate-20261213/README.md)
