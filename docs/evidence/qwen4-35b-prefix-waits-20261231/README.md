# 35B 普通推理首次前缀保存的写入等待

[短上下文 HTTP 先导](../qwen4-35b-short-index-20261231/README.md)
在关闭所有投机时，4K 首条等待保存 1052.855 毫秒。
[事前计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8251426109)
限定四轮主机诊断。运行时、缓存策略和已记录的失败判定均不变。
本次不启动模型，不给先导扣减任何时间。

## 观察

在同一文件、同一位置立刻覆盖已经写完的区间，仍出现半秒以上的累计等待。
四次完整保存均校验了 134 个摘要，读回的全部有效字节都与原数据相同。
表中写调用的时间在工作进程内测得，单位为毫秒。每行包含 94 次写入。
B 轮每次增长后紧接一次覆盖，同一轮两行共享一次保存时间。

| 轮次 | 操作 | 保存全程 | 写调用合计 | 线程 CPU | 队列非空采样 / 有效采样 | 两类大块占写入时间 |
|---|---|---:|---:|---:|---:|---:|
| A1 | 增长 | 117.186 | 37.570 | 6.266 | 32 / 37 | 89.19% |
| B1 | 增长 | 218.928 | 65.873 | 8.119 | 55 / 58 | 92.12% |
| B1 | 覆盖 | 同上 | 79.105 | 5.294 | 74 / 75 | 88.05% |
| B2 | 增长 | 1161.859 | 539.219 | 6.613 | 505 / 505 | 89.73% |
| B2 | 覆盖 | 同上 | 554.390 | 3.999 | 515 / 517 | 89.56% |
| A2 | 增长 | 658.530 | 588.909 | 8.342 | 548 / 551 | 89.53% |

两类大块分别是 30 个 2,097,152 字节的循环状态和 10 个
8,343,552 字节的 KV 区间。B2 覆盖前后文件大小逐次不变，
每一笔写入期间线程均主动切换一次，未观察到被动切换。
A1 与 A2 的数据量和代码相同，写入时间却相差 551 毫秒。
文件增长和线程计算都无法单独解释这些样本。下一步优先研究如何
在保持完整状态、校验、发布时点和 32 MiB 池预算的条件下，
减少首词前同步处理的大块数据。普通预填和单词元解码继续独立评估。

## 计量边界

- 复用[原夹具](../qwen4-35b-prefix-groups-20261231/worker.cpp.in)的
  4074 行结构及真实隔离工作进程。输入为 161,056,504 字节合成数据，
  内存复制代替 GPU 传输。每遍对齐写 161,087,488 字节，六遍共
  966,524,928 字节，另有四次初始化探测。覆盖写仅在探针内部发生。
  控制器仍计 94 次逻辑提交。`session-save-timing` 的 `disk_bytes`
  是本次正常提交的对齐字节。HTTP 前缀日志同名字段来自缓存池计费。
- [探针](observer.cpp.in)在匿名直接 I/O 文件上核对长度与返回值，
  以单调时钟和线程 CPU 时钟包围真实写调用。整盘统计和线程切换计数
  在略宽的区间采集。约每 1 毫秒采样一次。只保留读取前后仍处于同一
  写入标记窗口的队列深度，该窗口含调用两侧的时钟读取。短调用可能
  无样本。调度详细统计开关前后均为 0，
  不把 `delay_ns` 当作完整的调度等待。探针本身也引入开销。
- [Linux 块设备统计](https://docs.kernel.org/admin-guide/iostats.html)
  覆盖整盘。每个窗口的读、丢弃、刷新计数均无增量，起止在途量为零，
  写扇区数与调用长度相符。全部 564 个窗口保留。
  并行写请求的累计时间不能当成墙钟时间。计数不能证明设备独占。
  覆盖总在增长之后，无法隔离设备前序负载，也不能据此判断原 HTTP
  样本的具体等待位置、闪存内部状态或硬件健康。

## 离线复核

从引擎根按[工作区说明](../../DEVELOPMENT_WORKSPACE.md)准备配套版本。
在该工作区执行下列命令。复核只读，无需设备或权重。

```bash
cd docs/evidence/qwen4-35b-prefix-waits-20261231
sha256sum -c SHA256SUMS
python3 -IB verify.py
```

## 实验复现

[工具仓 #184](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/184)
固定了原始记录和[历史区间顺序](../qwen4-35b-prefix-groups-20261231/control-calls.txt)。
若另行进行主机实测，从引擎 `a63acb82b` 对应的运行时和本目录探针构建，
在允许直接 I/O 且可读整盘统计的本机分区内执行。复测会写入临时文件。
从含本探针的引擎或配套工作区根目录执行下列命令，只生成新样本，
不覆盖原始记录。

```bash
set -euo pipefail
umask 077
mkdir -p .q4t-work
p=$(mktemp -d "$PWD/.q4t-work/wait-replay.XXXXXXXX")
src=(src/server/{cache_io,cache_worker,grammar_process,worker_io_broker,session_cache}.cpp
     src/trace/sha256.cpp src/io/json.cpp)
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude -x c++ \
  docs/evidence/qwen4-35b-prefix-waits-20261231/observer.cpp.in \
  "${src[@]}" -Wl,--wrap=pwrite -o "$p/worker"
for id in A1 B1 B2 A2; do
  mkdir "$p/$id"
  (
    cd "$p/$id"
    if [[ $id == B* ]]; then touch paired; fi
    timeout --kill-after=2s 45s env Q4T_SESSION_SAVE_TIMING=1 \
      ../worker >timing.txt 2>&1
  )
done
```
