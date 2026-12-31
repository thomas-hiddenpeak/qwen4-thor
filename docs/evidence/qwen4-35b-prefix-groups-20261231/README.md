# 35B 共享前缀合写与工作进程的写入等待

**先导未通过。** 4K 首条冷请求的 94 次提交减至 21 次，保存仍用
1793.370 毫秒，首词和整段分别慢 1636.377 和 1095.526 毫秒。
保留[独立研究版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/7393bb6d90ddd7776c6a137539d0c7f9761bff76)。
主线未采用此组合。[追赶同机无投机参考](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
仍开放。没有进入 44K、完整数值、任务质量、五档或跨参考验收。
Flash、rev800 停机登记及公开二进制不变。

## 方法

依照[事前范围](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249117027)
与[程序记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249187140)，
在 Jetson AGX Thor SM110a 使用只读 RadixArk `b5e5f103d`、
CUDA 13.3、g++ 14、Release 和 EvalScope 1.12.0。两端显式
`--no-mtp`，核对[请求和生效值](pilot-packio-modes.json)均为 `mtp=0`，
没有其他投机。单槽、预填上限 8192、总长度上限 208896。

| 实测身份 | [对照](../qwen4-35b-kv-stride-20261231/README.md) | 研究版 |
|---|---|---|
| 引擎 | `c28b7c890cb05165d68af79f376fa8be10b3450f` | `7393bb6d90ddd7776c6a137539d0c7f9761bff76` |
| 组合工作区 | `9a8bc55415f7993db083fb53d0ff6e45d406b520` | `632d46ce00b0c0ef7bf328cbef0329a45194b965` |
| 程序 SHA-256 | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` | `8983193cd830ae36bdd6e221688afb0b5c800f84c749ae3c750e3a0ac6f70a75` |

研究起点为引擎 `271903db9`、工具 `91135bac2`，沿用
[上轮归一化组合](../qwen4-35b-norm-read-20261231/README.md)的 13 个运行源码文件。
相对 `52b1fb523` 仅修改缓存控制器和会话存储的三个运行源码文件。
原 FP32 累加顺序、BF16 KV、每步真实 Top-K 和完整词表均保留。
速度差异覆盖整组改动，不能把解码增幅归给合写。

合写限 35B 的共享目标、无媒体、非分段保存。按原顺序放入完整的
4096 字节对齐逻辑块，每次最多 16 块、共用原 8 MiB 中转区。
控制器仍持有独立副本，隔离进程写匿名直接 I/O 文件。每个原逻辑块
仍单独校验，达到 1 MiB 时仍分两半各算 SHA-256，覆盖零填充。
写入、校验、代次和截止时间核对成功后才接受摘要。未更改读取格式、
成功后发布条件、每池 32 MiB 内存预算和共享池 8 GiB 磁盘预算。

## 普通推理的客户端结果

首项测试为流式 HTTP。[原六条](../qwen4-35b-kv-stride-20261231/pilot-kvstride.json)
和[本次六条](pilot-packio.json)的提示、完整输出、终态和缓存路径匹配。
每档三条，输出各 256 词元，解码用 255 除以整段与首词之差。1K 实际输入
1006，三次未命中，首词取中位。4K 输入 4075，首词取第一条，后两条
均恢复 4074 词元。整段中位包含命中。

| 档位 | 程序 | 首词秒 | 解码中位 词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 对照 | 0.946303 | 32.8947 | 8.787447 | 8.697483 |
| 1K | 组合 | 0.931566 | 35.1162 | 8.257579 | 8.195157 |
| 4K | 对照 | 3.792240 | 31.6230 | 11.873488 | 8.300996 |
| 4K | 组合 | 5.428617 | 33.8012 | 12.969013 | 7.789277 |

[逐条复算](pilot-packio-result.json)使用未舍入值。解码中位提高 6.75%、6.89%，
通过各档至少 2% 的要求。整段中位均缩短，五条整段缩短 482～530 毫秒。
4K 冷首词增加 43.15%，首条整段变慢，同时违反每条整段均需缩短的要求。
4K 保存由 119.473 增至 1793.370 毫秒，合写覆盖 161087488 个对齐字节，
保留 134 份摘要，实际计费均为 161091584 字节。未从客户端时间扣除保存等待。
8K 的 104 → 40、44K 的 204 → 140 次提交仅为布局推算。

[独占租约](pilot-packio-lease.json)限时 520 秒，实用 110.286 秒。110 次 NVML
查询均完成，未观察到竞争，无法排除采样间隔内的短暂干扰。CUDA 申请峰值
从 31455653408 降至 31448666400 字节，1289 项预留均释放。

## 写入等待的定位

按[主机诊断范围](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8249228829)
用[确定性夹具](worker.cpp.in)模拟 4074 行状态，按层构造 94 个区间。
两端分别保存和逐字节恢复一次，独立核对全部 134 份摘要。
先运行主线 `271903db9`，再运行候选 `7393bb6d9`。仅包裹本进程树内
原有的 `pwrite`，未记录物理地址或请求内容。主机复制代替 GPU 读回。
每次写调用的四列为逻辑偏移、字节数、经过纳秒数和该线程使用的 CPU 纳秒数。

| 毫秒 | [主线主机计时](control-timing.txt) | [合写主机计时](grouped-timing.txt) |
|---|---:|---:|
| 保存总耗时 | 117.706 | 585.221 |
| 调用线程 CPU | 105.579 | 104.625 |
| 主机复制 | 8.648 | 8.638 |
| 写入期间的 SHA-256 | 86.874 | 86.860 |
| 隔离进程实际写入合计 | 39.479 | 523.542 |
| 写入线程 CPU 合计 | 6.793 | 5.801 |

[主线 94 次](control-calls.txt)和[候选 21 次](grouped-calls.txt)中有十次
偏移和长度相同，每次均为 8343552 字节。它们的写入耗时中位分别为
1.468 和 28.573 毫秒，线程 CPU 中位为 0.306 和 0.315 毫秒。
两组文件分别观察到 18 和 21 个区段。摘要计算与写入存在重叠，不能相加。
这组慢样本的等待集中在写调用中。程序、请求顺序和文件分配均有变化，
未确定底层原因，也无法用主机夹具给实机 HTTP 的 1793.370 毫秒分摊耗时。
下一步关注如何减少生成路径同步等待写入的时间并保留完整发布条件。

[35 项缓存合同](contracts.txt)覆盖合写边界、填充、摘要损坏、取消和复制失败。
[短写夹具](short-group.cpp.in)将 2 MiB 与 6 MiB 两块共同送入一次真实写入，
只返回前 4 MiB 的实际结果。[两项短写检查](short.txt)确认不返回成功摘要或发布快照。
[分段保存检查](probe.txt)覆盖规范偏移、可变尾部、恢复和十种失败条件。

## 复核与回退

从[配套工作区](../../DEVELOPMENT_WORKSPACE.md)运行
`python3 -IB docs/evidence/qwen4-35b-prefix-groups-20261231/verify.py`。
[工具 #176](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/176)
核验 15 份材料，复算六条客户端判定和所有主机写入区间。
在保留研究提交的仓库中附加 `--check-sources ENGINE_ROOT` 核对源码范围。
证据与工作区可一同退回上述研究起点。当前程序无需替换。

要复现主机诊断，令 `record` 指向本目录绝对路径，在两个版本各自的源码根
各执行一次以下命令。使用支持匿名直接 I/O 的本地 SSD，输出写入新目录。

```bash
set -eu
umask 077
mkdir -p .q4t-work
out=$(mktemp -d "$PWD/.q4t-work/prefix-host.XXXXXXXX")
flags=(-std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude -x c++)
src=(src/server/{cache_io,cache_worker,grammar_process,worker_io_broker,session_cache}.cpp
     src/trace/sha256.cpp src/io/json.cpp)
g++-14 "${flags[@]}" "$record/worker.cpp.in" "${src[@]}" -Wl,--wrap=pwrite -o "$out/worker"
(cd "$out" && Q4T_SESSION_SAVE_TIMING=1 ./worker)
```

以下额外测试只在候选目录执行，沿用前面的变量。

```bash
flags+=(-Itests -Ithird_party -DQ4T_GRAMMAR_PROCESS_TESTS=1)
diag=docs/evidence/qwen4-35b-balance-20261231
g++-14 "${flags[@]}" "$diag/cache-main.cpp.in" tests/server_cache_io_test.cpp \
  tests/server_session_isolation_test.cpp "${src[@]}" -o "$out/contracts"
Q4T_TEST_OUTPUT_DIR="$out" "$out/contracts"
mkdir "$out/partial" "$out/staging"
g++-14 "${flags[@]}" "$record/short-group.cpp.in" "${src[@]}" -Wl,--wrap=pwrite -o "$out/short"
(cd "$out/partial" && ../short)
g++-14 "${flags[@]}" -DNDEBUG docs/evidence/qwen4-35b-kv-stride-20261231/staging.cpp.in \
  "${src[@]}" -o "$out/probe"
"$out/probe" "$out/staging"
```
