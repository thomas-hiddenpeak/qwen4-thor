# 35B 普通推理的前缀校验与端到端耗时

通过本轮相对严格版的改进门槛，纳入 35B 普通文本推理。五档解码中位
提高 5.64%～6.82%，15 条请求的客户端首词和整段耗时均缩短。
三档自然文本仍未追平关闭投机的同机 vLLM。

## 对照与边界

按 [#1732 预设计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8238785921)
在一台 Jetson AGX Thor 上使用 CUDA 13.3、SM110a、g++ 14、Release
和只读 RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53`。
两端 q4t 均传 `--no-mtp`，核对请求与实际能力均为 `mtp=0`。
普通推理速度只与同机、同权重和同输入的无投机 vLLM 比较。
保留 FP32 有序累加、BF16 KV、真实逐步 Top-K 和完整词表。
Flash、设备主备、rev800 的 STOPPED 登记和公开版本保持原状。

| 实测对象 | 身份 |
|---|---|
| 严格程序 | [9652fd923](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/9652fd923ab999eb4c7e3b0246b976e797c2d79f)，与 `e9b66bc9d21cd9a129c4f990970e69f59c948f54` 的运行时源码相同 |
| 严格程序 SHA-256 | `48b3271a1906667aa12a8c5569ef7deaa2573d8b253fd1d9eec823917f886231` |
| 严格版诊断工作区 | `a50d16b05613e2617ce4aa4607baf127c6234674` |
| 研究源码 | [66a04789c0442a8994dd20195a5697b114c0dcff](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/66a04789c0442a8994dd20195a5697b114c0dcff) |
| 研究程序 SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` |
| 研究工作区 | `cd3e9b079b010fd3e7ce7c52dabf3297953ac568` |
| 实测工具 | [e936f57950de11a681ad3198ec1d6742f45e282a](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/e936f57950de11a681ad3198ec1d6742f45e282a) |
| 构建缓存 SHA-256 | `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e` |

## 同一严格程序的两种请求顺序

[诊断范围](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8238637261)
覆盖两次启动。先[单跑 44K](alone.json)，再在独立目录、全新进程中
[依次运行 1K、4K、8K、44K](sequence.json)。每档三条请求，输出均为
256 个词元。1K 无保存，其余档一次写入、两次恢复。输入和输出逐条与
[原版五档](../qwen4-35b-balance-20261231/performance.json)一致。
诊断只增加 `Q4T_SESSION_SAVE_TIMING=1` 和约 1 毫秒间隔的本进程组
缓存子进程采样。选档模式为每条请求重建客户端，完整五档在每档内复用客户端。
两种模式的请求间隔不同，完整检索也会向同一 SSD 写入。

| 44K 观测 | 单独运行 | 连续运行 |
|---|---:|---:|
| 首条首词 s | 43.619 | 43.641 |
| 完整保存 ms | 1008.236 | 1119.422 |
| 调用线程 CPU ms | 964.096 | 962.834 |
| 复制 API ms | 34.070 | 13.213 |
| 写入期间 SHA-256 ms | 894.759 | 895.184 |
| 估计工作进程 pwrite ms | 126.279 | 359.484 |
| 最长单块写入调用 ms | 13.998 | 25.564 |

[独立窗口](alone-worker.json)和[连续窗口](sequence-worker.json)各覆盖
1,131,880,448 字节，复制、校验与隔离写入按原实现执行。校验与写入
有重叠，不能直接相加。连续运行的写调用占比从约 13% 升至 32%，
增加集中于偏移 768 MiB 以后的区段。两次均未出现超过 50 毫秒的写调用。
这次没有复现[上次](../qwen4-35b-layer-save-20261231/README.md)的
3807.617 毫秒。不能单凭运行顺序推断磁盘或介质故障。
优先处理两次都消耗约 895 毫秒的完整性校验。

[独立轨迹](alone-worker.txt)与[连续轨迹](sequence-worker.txt)每行一个
非空前缀事件，以日志到达时间减去报告时长估算起点，记录相对微秒数。
沿用[前次分类](../qwen4-35b-prefix-io-20261231/README.md)，W 后的整数为
写操作起始偏移向下整除 64 MiB 的结果。以区间左样本代表相邻点间状态，
裁剪到保存或恢复窗口。采样受调度和日志延迟影响。未保留其他进程信息、
系统调用地址或用户文本。

## 候选与安全边界

复用[投影组合](../qwen4-35b-projection-store-20261231/README.md)的
有序投影写回、GDN 列归并、单行超连接、完整词表可逆存储。仍在序列
提交后保存。不进行提前分层写入，保留原 8 MiB 中转区、每池 32 MiB
内存预算、共享池 8 GiB 磁盘预算和隔离进程。性能差异包含整组改动。

仅 35B 共享目标快照采用双摘要。对齐到 4096 字节后至少 1 MiB 的块，
按字节对半分，各自计算 SHA-256，覆盖末尾零填充。按顺序保存两份
摘要，实际数据仍整块写入，原始块大小和磁盘记账不变。
每次传输按需启动至多一个辅助线程，设置 256 KiB 栈，借用后半段，
只在调用线程执行用户取消检查。失败和取消都会等待读取结束再复用缓冲。
无法创建线程时串行核验两段。保留原写入截止时间和代次校验。
校验完整块后才允许将该块恢复到设备。摘要表与匿名文件属于同一进程，
不跨重启。私有、增量及其他模型的缓存保持原格式。

## HTTP 先导

EvalScope 1.12.0，单槽、预填上限 8192、上下文 208896、
请求截止 5400000 毫秒。每档三条，贪心输出 256。
[短档](pilot-burst.json)对[原短档](../qwen4-35b-balance-20261231/pilot-balance.json)，
[独立 44K](cold-burst.json)对[原独立 44K](../qwen4-35b-gdn-tiles-20261231/cold-gdnhost.json)。
1K 首词取三次中位，其余取第一条未命中。解码为词元每秒的中位。
整段差为候选减对照，按发送顺序列出。所有统计均含实际缓存时间。

| 档位 | 首词秒，对照 → 候选 | 缩短 | 解码，对照 → 候选 | 提高 | 三条整段差 ms | 整段中位差 ms |
|---|---:|---:|---:|---:|---|---:|
| 1K | 0.9879 → 0.9508 | 3.75% | 29.283 → 31.242 | +6.69% | -585.53 / -591.64 / -576.87 | -591.64 |
| 4K | 4.0275 → 3.8405 | 4.64% | 28.393 → 30.123 | +6.09% | -651.07 / -576.52 / -581.55 | -578.82 |
| 44K | 43.6044 → 41.9165 | 3.87% | 28.351 → 30.013 | +5.86% | -2259.51 / -926.62 / -929.95 | -926.62 |

[短档判定](pilot-burst-result.json)与[44K 判定](cold-burst-result.json)
通过。4K 保存从 170.358 降至 110.994 毫秒。44K 保存 669.297 毫秒，
恢复中位从本轮严格版独立诊断的 1437.296 降至 1009.684 毫秒。
后者是缓存恢复时长，两组首词和整段仍按表中历史 HTTP 对照计算。
九条请求输出与对应原版逐条相同。

## 数值和缓存故障

[实机记录](numeric-burst.json)包含 36 组 GDN 测试，339,345,408 个输出、
18,874,368 个状态值无差异或非有限值。超连接、[24 组对齐与尾块投影](row-mix.cu.in)、
两种各含 508,559,360 个 BF16 值的词表布局和专家解码通过。
45 份模型捕获与严格版逐字节相同。独立 CPU 两步贪心结果同为 11751 和 13，
相对 L2 分别 14.422% 和 14.751%，符合 15% 上限。
[61 项文本合同](contracts.txt)全部通过。这些样本不能证明任意任务质量。

[33 项主机检查](cache-contracts.txt)包括原有 31 项和
[两项新测试](pair.cpp.in)。实际拦截一次辅助线程创建并返回 EAGAIN，
核对串行退路和正常路径、奇数长度、回调归属、取消、抛异常后复用、
末尾填充、两段任一摘要错误或缺失时不执行目标复制。
[两次真实短写](short-write.txt)均在隔离进程中令 8 MiB 请求只完成
4 MiB，确认不返回成功摘要或发布损坏的快照。

## 实际任务与五档

[九条短检索](small.json)和[两条长检索](long.json)全部精确匹配，
每条输出七个词元。短检索中，三个同长度但检索目标不同的 4K 请求分别
保存 102.777、97.555、602.393 毫秒。8K 的三次保存分别用了
148.507、369.824、142.329 毫秒。校验并行后仍有写入波动。

[五档 HTTP](performance.json)与[严格程序](../qwen4-35b-balance-20261231/performance.json)
逐请求核对输入输出。解码中位要求 1K、4K 至少提高 5%，其余至少 2%。
首词按先导口径比较，44K 和 200K 至少缩短 1%，其余须缩短。
各档首条整段和整段中位均须缩短。44K 的保存时间不得超过
[早期组合](../qwen4-35b-joint-20261230/performance.json)的
2389.007 毫秒乘以 0.8，即 1911.2056 毫秒。

| 档位 | 首词秒，对照 → 候选 | 缩短 | 解码，对照 → 候选 | 提高 | 三条整段差 ms | 整段中位差 ms |
|---|---:|---:|---:|---:|---|---:|
| 1K | 0.9876 → 0.9511 | 3.69% | 29.111 → 31.021 | +6.56% | -578.82 / -573.89 / -566.89 | -573.89 |
| 4K | 4.0185 → 3.8522 | 4.14% | 28.210 → 30.004 | +6.36% | -635.82 / -590.77 / -649.87 | -634.01 |
| 8K | 7.7647 → 7.4472 | 4.09% | 28.621 → 30.572 | +6.82% | -818.79 / -664.88 / -703.61 | -692.02 |
| 44K | 44.4412 → 42.7843 | 3.73% | 28.282 → 29.998 | +6.07% | -2135.67 / -993.86 / -967.33 | -989.39 |
| 200K | 229.8394 → 218.3659 | 4.99% | 26.779 → 28.289 | +5.64% | -11913.57 / -2252.59 / -2335.51 | -2252.59 |

[判定](burst-validation-result.json)按未舍入值执行，保留全部请求。
每档仅有一次冷前缀写入。此处只给出本轮工程判断，无统计非劣结论。

| 档位 | 冷保存 ms，对照 → 候选 | 恢复中位 ms，对照 → 候选 | 两次恢复首词差 ms |
|---|---:|---:|---:|
| 4K | 162.607 → 123.162 | 229.916 → 178.522 | -50.41 / -55.56 |
| 8K | 230.106 → 162.087 | 356.040 → 258.099 | -96.41 / -102.10 |
| 44K | 1906.247 → 1608.384 | 1467.468 → 1014.667 | -456.18 / -451.71 |
| 200K | 20092.258 → 14914.053 | 6183.146 → 4414.059 | -1737.61 / -1812.43 |

44K 和 200K 的冷首词分别缩短 3.73% 和 4.99%。44K 保存低于上限
302.8216 毫秒，但比独立先导慢 939.087 毫秒。200K 首条首词和整段
分别缩短 11.473 秒和 11.914 秒。八次恢复的首词均提前。


## 原版自然输入的无投机对照

[候选](natural.json)与[严格版](../qwen4-35b-balance-20261231/natural.json)
同为单槽，预填上限 4096，上下文 17664，每档两条预热、三条计入中位。
15 条各自独立，均流式输出 256 个词元。逐条核对两套 q4t 的输入和
输出摘要，均相同。两种预填上限触发了不同的词表存储布局。
8192 时沿用矩阵和工作区分工，4096 时借用原工作区存放可逆词表及
输出头临时数据，原矩阵空间可做解码工作区并在需要时还原完整词表。
本机该表载荷从 1,017,118,720 降至 786,929,152 字节。两份分配均保留，
单行少读 22.63% 的逻辑载荷，不能据此推算整机内存用量或带宽。

[vLLM 数据](../qwen4-35b-staging-20261230/plain.json)复用同机同权重
普通推理实测，核对了相同输入、零前缀命中和关闭投机。旧记录内嵌的
投机组仅用于核对输入来源。vLLM 使用 W4A16 Marlin、常驻 PLE 并忽略
EOS，q4t 使用 W4A4、按需读取 PLE 和原结束策略。计时从客户端观测，
跨引擎不要求生成相同词元。

| 输入 | q4t 首词 s | q4t 解码词元/秒 | q4t 整段 s | vLLM 首词 s / 解码词元每秒 / 整段 s |
|---|---:|---:|---:|---:|
| 1K | 0.9675 → 0.9392 | 29.1651 → 31.2178 | 9.7103 → 9.1079 | 0.2484 / 42.7352 / 6.2152 |
| 4K | 3.9829 → 3.8240 | 28.3426 → 29.9542 | 12.9850 → 12.3459 | 0.9637 / 42.5335 / 6.9591 |
| 16K | 15.9238 → 15.3221 | 28.5982 → 30.4722 | 24.8408 → 23.6907 | 3.8219 / 42.4512 / 9.8291 |

q4t 各列为严格版 → 候选。首词中位缩短 2.93%～3.99%，解码中位提高
5.69%～7.04%，整段中位缩短 4.63%～6.20%。对比同机普通 vLLM，
解码为其 70.4%～73.0%，首词耗时为其 3.78～4.01 倍，三个指标均未追平。
16K 首词中位相差 11.50 秒，整段中位相差 13.86 秒。两项中位独立计算。
下一步优先减少普通预填的有序投影成本，继续按关闭 MTP 的结果验收。

## 源码交付身份

将 `src/server/prefix_hash.h` 加入协议清单后重新构建，清单仅增加该项。
配套工具的输入语义、请求合同和审计清单检查通过。首次选择器指出回执
漏列协议生成器，补入实测生成器的摘要后重新核对。复核入口为
`python3 -IB tools/serve_protocol/build_contract.py --check-semantics`、
`python3 -IB tools/serve_protocol/build_contract.py --check` 与
`python3 -IB tools/serve_audit/check_inventory.py`。
本机重新链接的 q4t 摘要为
`37873f5e0fe9809baad9f7455a6b58facef745df46b694dba643fc803f8bf7d2`。
与实测的 `b9eb38ab…` 分别提取并逐字节核对了下列段。

| ELF 段 | 字节数 | 两版相同的 SHA-256 |
|---|---:|---|
| `.text` | 23,780,604 | `be61b9c699631a0ac65bb2f6808dbc68266d2e6da098613ca61a43a729597098` |
| `.nv_fatbin` | 4,055,424 | `a1cc33f7194a8991019e0efaccc22c77fcd382a28a3b58d664c641e96626529f` |

两个 ELF 仅协议摘要和 GNU Build ID 不同。原协议摘要
`e215d85f94b0b728c083fbd5259055adc8e16cb3401d6ebfba71fdea7c999cf6`，
补全后为 `b8ec47945c34bbc8e08e034d4857ee627f0f4b86984b7269b2066b5169916a6b`。
将各自唯一一处的 20 字节 GNU Build ID 和 64 字节协议摘要分别换为同长度
的 ASCII x 和 y，两个完整文件重算 SHA-256 同为
`a0bdcb13e0121333d1a42f7583833e637dedb1717712e74ad4e2eb7836687124`。
全部实机 HTTP 与性能记录归属实测程序。交付源码还纳入两项常规主机
回归，连同原有 31 项重新编译执行，33 项通过。

### 独立语音工具的链接复核

独立评审发现 `tools/native_asr` 单独编译共享的 `gemv.cu`，不链接
语言模型输出头。修正前的 `2df2cb9fd` 在 Thor 复现了两个可执行文件
链接失败，新增的 `ModelHeadWorkspaceBytes` 引用无法解析，原构建清单
也漏列了 `OrderedProjection`。只为该独立目标的 `gemv.cu` 排除词表实现，
并在独立库中加入有序投影。下列两种构建均成功。三个可执行文件的
符号表均含有序投影的实现，均无输出头工作区或可逆词表的引用。

```bash
for trace in OFF ON; do
  dir=".q4t-work/burst-asr-$trace"
  cmake -G Ninja -S tools/native_asr -B "$dir" -DCMAKE_BUILD_TYPE=Release \
    -DCMAKE_CXX_COMPILER=g++-14 -DCMAKE_CUDA_HOST_COMPILER=g++-14 \
    -DQ4T_ASR_DECODER_TRACE="$trace"
  cmake --build "$dir" --parallel 8
done
```

主程序也重新构建，实得 SHA-256
`9866c3d8dacbf655cc4d113c03fd6baad2014f9ef19f44db0ef848928289dff6`。
与上方更新协议后的 `37873f5e…` 逐字节比较，唯一差异为未加载的
`.strtab` 中 NVCC 的 `gemv.cudafe1.cpp` 临时文件名前缀有四个字符变化。
GNU Build ID、所有加载段及设备代码保持一致。复用同一数值实现的实机
结果，未重新运行模型或语音服务。
## 复核与回退

所有阶段均经跨会话独占入口，单槽，按 NVML 会话查询记录核对进程顺序、
退出和端口。轮询不能排除采样间隔内的短暂干扰。没有重新采样被拒绝的
历史版本。以下各次记录均为本轮独立租约。

| 阶段 | 秒 | 查询次数 |
|---|---:|---:|
| [burst-natural](burst-natural-lease.json) | 240.43 | 238 |
| [burst-profile](burst-profile-lease.json) | 378.07 | 373 |
| [burst-validation](burst-validation-lease.json) | 805.74 | 794 |
| [cold-burst](cold-burst-lease.json) | 104.96 | 105 |
| [numeric-burst](numeric-burst-lease.json) | 56.11 | 57 |
| [pilot-burst](pilot-burst-lease.json) | 114.29 | 114 |

两版进程请求的 CUDA 字节峰值在五档均为 31,455,653,408，自然输入均为
25,557,807,648。退出时未结清的 CUDA 申请均为零。进程申请口径不包含
整机物理内存，也不等于线程栈、磁盘缓存或驱动总开销。

源码回退可使用引擎 `e9b66bc9d21cd9a129c4f990970e69f59c948f54`
和表中实测工具。前缀仅进程内有效，停止实验进程后重新建立，无须迁移
任何登记或持久化状态。

按[独立工作区](../../DEVELOPMENT_WORKSPACE.md)建立匹配工具的工作区，
从其根目录执行以下命令。最后一步还需要能在引擎 Git 历史中读取研究
提交和严格版。初次检出如缺研究提交，先取回 `codex/35b-prefix-burst`。

```bash
record=docs/evidence/qwen4-35b-prefix-burst-20261231
(cd "$record" && sha256sum -c SHA256SUMS)
python3 -IB "$record/verify.py"
python3 -IB "$record/verify.py" --check-sources .
```

重建主机故障探针时，先将 `record` 指向本目录的绝对路径，切换到
实测引擎提交的独立工作区根目录，使用本地 SSD 运行以下 Bash 命令。
不加载模型。实际 GPU 验证须另外按独占要求执行。

```bash
set -eu
: "${record:?Set the absolute evidence directory}"
out=$(mktemp -d "$PWD/.q4t-work/burst-cpu-XXXXXXXX")
diag="$PWD/docs/evidence/qwen4-35b-balance-20261231"
sed "/^struct SessionCacheTestPeer {$/r $record/peer.cpp.in" \
  tests/server_session_isolation_test.cpp > "$out/prefix-cpu.cpp"
printf '\n' >> "$out/prefix-cpu.cpp"
cat "$record/pair.cpp.in" >> "$out/prefix-cpu.cpp"
flags=(-std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude -Itests
       -Ithird_party -DQ4T_GRAMMAR_PROCESS_TESTS=1 -x c++)
sources=(src/server/{cache_io,cache_worker,grammar_process,worker_io_broker,session_cache}.cpp
         src/trace/sha256.cpp src/io/json.cpp)
g++-14 "${flags[@]}" "$diag/cache-main.cpp.in" tests/server_cache_io_test.cpp \
  "$out/prefix-cpu.cpp" "${sources[@]}" -Wl,--wrap=pthread_create -o "$out/cache-contracts"
g++-14 "${flags[@]}" "$diag/short-write.cpp.in" "${sources[@]}" \
  -Wl,--wrap=pwrite -o "$out/cache-short"
Q4T_TEST_OUTPUT_DIR="$out" "$out/cache-contracts"
(cd "$out" && ./cache-short)
```

线程创建失败测试只证明回退行为。另用下面的独立主机探针记录成功创建，
在引擎源码根目录和上面的 `out` 下执行。实测返回
`threads=1 stack=262144 blocks=2 digests=4`。这只能确认该环境下两次计算
复用一个线程，不能把端到端收益全部归于并行校验。

```bash
cat > "$out/thread-start.cpp" <<'CPP'
#include "src/server/prefix_hash.h"
#include <cstdio>
#include <vector>

static int started = 0;
static size_t stack = 0;
extern "C" int __real_pthread_create(pthread_t*, const pthread_attr_t*,
                                     void* (*)(void*), void*);
extern "C" int __wrap_pthread_create(pthread_t* tid, const pthread_attr_t* attr,
                                     void* (*run)(void*), void* data) {
  const auto rc = __real_pthread_create(tid, attr, run, data);
  if (!rc && attr && !pthread_attr_getstacksize(attr, &stack)) ++started;
  return rc;
}

int main() {
  std::vector<uint8_t> bytes(8 << 20);
  q4t::server::PrefixHash pair;
  std::span<const uint8_t> block{bytes};
  for (int i : {0, 1}) {
    bytes.back() = i;
    q4t::trace::Digest digest;
    if (!pair.Compute(block, &digest, {}) ||
        digest != q4t::trace::Sha256(block.first(4 << 20)) ||
        pair.second() != q4t::trace::Sha256(block.last(4 << 20)))
      return 1;
  }
  std::printf("threads=%d stack=%zu blocks=2 digests=4\n", started, stack);
  return started == 1 && stack == (256 << 10) ? 0 : 1;
}
CPP
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude -Ithird_party \
  "$out/thread-start.cpp" src/trace/sha256.cpp -Wl,--wrap=pthread_create \
  -o "$out/thread-start"
"$out/thread-start"
```

本轮没有做 24 小时长稳、生产部署、Flash 模型复验或 NVIDIA 版
35B 推理。pico-thor 的[精度、缓存和任务差异](../qwen4-35b-speed-20261230/README.md#算术约束和其他参考)
仍需保留，同场景速度待实测。#1732 继续开放。
