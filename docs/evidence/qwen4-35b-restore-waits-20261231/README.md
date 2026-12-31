# 35B 共享前缀的主机恢复耗时

[上一轮普通推理](../qwen4-35b-qsa-order-20261231/README.md)中，200K 两次命中各在恢复时
多用约 5 秒。[本轮](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8255310485)
只定位主机上的等待。**未重现 9 秒以上的恢复，原 HTTP 判定不变。**
本次 200K 的校验区间约 2.43 秒，约占恢复的一半。直接读盘约 0.91 秒。
下一步优先验证能否在校验当前块时读取下一块，仍要求每块通过完整校验后才写回，
保留原内存上限、错误处理和取消能力。

## 实测

表中单位为毫秒。每行从 `MatchShared` 前计至 `Restore` 返回。
同一块内，调用开始到直接读取、直接读取、返回、校验和写回依次计时。
余量包括匹配、锁与各块间的时间。表项分别四舍五入。

| 前缀行 / 次数 | 总耗时 | 读取前 | pread | 读取后返回 | 校验区间 | 主机写回 | 余量 |
|---|---:|---:|---:|---:|---:|---:|---:|
| 45049 / 1 | 1116.664 | 16.258 | 208.235 | 289.169 | 558.512 | 44.409 | 0.082 |
| 45049 / 2 | 1144.079 | 18.233 | 228.180 | 290.889 | 561.690 | 44.984 | 0.103 |
| 204788 / 1 | 4853.789 | 67.289 | 906.134 | 1259.103 | 2427.639 | 193.398 | 0.225 |
| 204788 / 2 | 4870.368 | 66.107 | 921.241 | 1256.073 | 2430.068 | 196.638 | 0.241 |

- [调用方](204788-host.txt)和[缓存进程](204788-worker.txt)共用单调时钟。
  `CacheIo::Read` 覆盖表内读取前、pread 和读取后返回三段。
  读取前含分配、调度和发送命令。读取后返回包括进程间传输、数据复制和唤醒。
  两段都不能只算作套接字开销。工作进程在最后一块读完后写出计时记录，
  写记录的时间计入最后一次返回。
- 直接读取统计包含两次线程时钟采样。四次恢复中，工作进程在这个区间内消耗的
  线程 CPU 时间依次为 40.236、41.809、178.842、171.569 毫秒。
  它包含在各自的墙钟耗时中。没有宣称磁盘独占或推断闪存状态。
- 校验区间从每次读取返回计至复制回调入口，含 SHA-256、辅助线程等待、
  摘要比较和少量控制开销。保留原来的完整性检查。
  复制用 `memcpy` 写入主机缓冲区。没有加载权重或测量 CUDA 写回，
  没有扣除任何线上请求的等待时间。
- 本次新建各自独立的私有临时目录，用合成数据顺序执行两档。
  与真实长推理并发、磁盘先前负载、调度和内存压力可能不同。
  这些数据支持下一步试验选型，无法解释历史慢样本的具体成因。

## 布局和完整性

[探针](observer.cpp.in)沿用[目标状态布局](../../../src/server/session_state.cpp)的
94 个区间。每层按顺序保留注意力或递归状态，另有 PLE 和三行位置数据。
通过[真实缓存](../../../src/server/session_cache.cpp)调用隔离子进程，
直接读取无目录项的临时文件。只保留长度、偏移和时间。
8 MiB 分块，末块按 4096 字节对齐。达到 1 MiB 的对齐块分两段校验。

| 记录 | 有效字节 | 对齐字节 | 每遍读取 | 每遍摘要 |
|---|---:|---:|---:|---:|
| [44K](45049-host.txt) · [工作进程](45049-worker.txt) | 1,131,836,844 | 1,131,880,448 | 204 | 374 |
| [200K](204788-host.txt) · [工作进程](204788-worker.txt) | 4,916,373,872 | 4,916,412,416 | 654 | 1274 |

44K 完整保存一次。200K 每 8192 行提交 20 个完整 KV 块，24 次共
480 块，最后写入 889,880,576 字节再发布。每档发布后两次清空目标，
按相同提示匹配，从独立租约恢复，逐字节核对所有有效数据。
这四次恢复共读取 1716 块，全部匹配。运行结束时检查临时目录为空。

## 离线复核和复现

严格版引擎 `04fbbf36e140003ebaeecdb2c8150593d4ee9d95`，实测时工具
`a4fb4dc238869efb6713a3960938a0191d57607f`。见[主机身份](host.json)、
[44K 运行条件](45049-run.txt)和[200K 运行条件](204788-run.txt)。
[工具复核](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/198)
在[配套工作区](../../DEVELOPMENT_WORKSPACE.md)执行，无需 GPU 或权重。

```bash
p=docs/evidence/qwen4-35b-restore-waits-20261231
(cd "$p" && sha256sum -c SHA256SUMS)
python3 -IB "$p/verify.py"
```

下列可选命令仅用于在相同 Thor 平台重新生成主机观察，会实际读写临时文件。
从含本夹具的引擎根执行。需要 GNU 链接器和支持直接 I/O 的本地文件系统。
链接包装使用 AArch64 和当前 C++ ABI，先从未改动的缓存目标文件提取符号。

```bash
set -euo pipefail
umask 077
mkdir -p .q4t-work
p=$(mktemp -d "$PWD/.q4t-work/restore.XXXXXXXX")
probe=docs/evidence/qwen4-35b-restore-waits-20261231/observer.cpp.in
flags=(-std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude)
g++-14 "${flags[@]}" -c src/server/session_cache.cpp -o "$p/cache.o"
symbol=$(nm -u "$p/cache.o" | awk '/CacheIo4ReadE/{print $NF}')
[[ $symbol =~ ^_ZN3q4t6server7CacheIo4ReadE[a-zA-Z0-9_]+$ ]]
src=(src/server/{cache_io,cache_worker,grammar_process,worker_io_broker}.cpp
     src/trace/sha256.cpp src/io/json.cpp)
g++-14 "${flags[@]}" -DREAD_SYMBOL="\"$symbol\"" "$p/cache.o" -x c++ \
  "$probe" "${src[@]}" -Wl,--wrap=pread,--wrap="$symbol" -o "$p/observe"
for k in 45049 204788; do
  free=$(df -B1 --output=avail "$p" | tail -1 | xargs)
  mem=$(awk '/^MemAvailable:/{print $2}' /proc/meminfo)
  test "$free" -ge 17179869184
  test "$mem" -ge 16777216
  mkdir -m 700 "$p/$k"
  (
    cd "$p/$k"
    printf '%d %d %s\n' "$free" "$mem" "$(date +%s%N)" >run.txt
    timeout --kill-after=2s 150s env Q4T_SESSION_SAVE_TIMING=1 \
      ../observe "$k" >host.txt 2>stderr.txt
    test -z "$(find cache -mindepth 1 -print -quit)"
    test ! -s stderr.txt
    test -s worker.txt
    printf '0 %s\n' "$(date +%s%N)" >>run.txt
  )
done
```

本次未改生产代码，保留 `rev800` 停机登记和普通推理对照。
回退交接可用上述两个提交在独立目录重建。
