# 35B 普通解码与共享前缀分段写入

通过本轮相对严格基线的 L2 门槛，纳入 35B 普通推理源码。
五档普通解码中位提高 4.84%～5.91%。本次未达到同机无投机 vLLM 的速度目标。

## 候选与约束

[冻结顺序和边界](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8245120432)
与[补充说明](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8245190765)。
引擎 [#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
和[工具 #158](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/158)。
同一台 Jetson AGX Thor，SM110a，RadixArk `b5e5f103d` 只读。
只测单槽普通文本。请求和生效日志均为 `mtp=0`，未加载草稿模型，
不使用任何投机。GDN、超连接及输出头保留通道 FP32 累加顺序，
全词表、BF16 KV、每步真实路由和 NVFP4 专家保持原合同。

| 身份 | 严格对照 | 组合候选 |
|---|---|---|
| 引擎 | [66a04789c](../qwen4-35b-prefix-burst-20261231/README.md) | [c28b7c890](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c28b7c890cb05165d68af79f376fa8be10b3450f) |
| 程序 SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` |

实测工作区 `9a8bc55415f7993db083fb53d0ff6e45d406b520`。
代码基于 `09cacd34595909fbf15cab2132d40b750cbf69d1`，已含诊断计时事件的清理。
[上次 GDN 单项试验](../qwen4-35b-gdn-shadow-20261231/README.md)在 200K
首次请求失败。本轮从源代码重建组合，重新验收，原失败记录不变。

## 两处改动

1. 单槽逐词解码时借用已有前向工作区。预填、验证、混合批次与未缓存层
   继续使用原始 BF16 权重。首次使用时每步至多建一层 QKV 与 Z 的
   无损副本。单行保留 134,435,072 字节，最坏每层另用 50,725,120 字节。
   预填上限 8192 可容纳 30 层，4096 只容纳 16 层。多行 GDN 递推
   沿用[同序分列归并](../qwen4-35b-gdn-xor-20261231/README.md)。
2. 仅当 35B 单槽纯文本、无草稿和私有会话、共享前缀冷未命中且
   只有一个写入点、KV 至少 2 GiB 时，尝试在下一段预填提交后搬运
   上一段已经提交的完整 8 MiB KV 块。使用独立 CUDA 流，原隔离工作进程
   按最终文件偏移写入。最后补齐其余 KV、递推、索引和位置状态，
   按原块顺序验证摘要。中转区、每池 32 MiB 的内存约束与共享池 8 GiB
   磁盘上限不变。未完成文件不可见。取消、失败和身份变化不发布，
   CUDA 错误仍影响设备健康。

两个改动一起测，不能据此分摊各自的收益。所有等待和构建都计入客户端时间。
`disk_bytes` 表示池的累计计费，含文件系统分配开销。
单次传输量看 `early_bytes` 与 `tail_bytes`。两段计时之和表示保存工作耗时，
早期部分可与 GPU 并行，不从客户端耗时中扣除。

## 先导及数值

第一项为单独启动的 [200K HTTP](deep-kvstride.json)，再做
[短档](pilot-kvstride.json)和 [44K](cold-kvstride.json)。每档 3 条 × 256，
12 条输入和输出摘要均相同。1K 比较无缓存首词中位，其余比较首条冷首词。
要求首词不增加（200K 严格缩短），首条整段和整段中位缩短，
解码中位提高至少 2%，44K 性能档共享保存不超过 1,911.2056 毫秒。
CUDA 申请峰值不增。下表的负号表示候选耗时更短。

| 目标档 | 首条首词差值 ms | 首条整段差值 ms | 解码中位增幅 | 整段中位缩短 |
|---|---:|---:|---:|---:|
| [200K](deep-kvstride-result.json) | −16,347.23 | −16,862.52 | 5.04% | 4.64% |
| [1K](pilot-kvstride-result.json) | −1.38 | −400.47 | 5.29% | 4.63% |
| [4K](pilot-kvstride-result.json) | −48.23 | −478.04 | 4.98% | 4.57% |
| [44K](cold-kvstride-result.json) | −671.48 | −1,042.99 | 4.93% | 4.35% |

1K 首词中位缩短 0.48%。4K 后两条命中首词分别多用 2.84、6.53 毫秒。
44K 保存 622.170 毫秒，未提前写。独立 200K 只有一份快照，
池计费 4,916,416,512 字节。提前写入 480 块共 4,026,531,840 字节，
最后写入 889,880,576 字节。两次恢复均命中 204,788 词元，
耗时 4,260.611、4,243.770 毫秒。此档在空池启动，与整套五档的前序
负载不同，只用于筛选。

[真实存储探针](staging.cpp.in)核对最终偏移、分段校验和普通写入
的摘要一致、可变尾部与完整恢复。损坏摘要在复制前拒绝。另有
[10 种未完成、取消、失败及身份不符场景](staging.txt)和
[4 项既有会话合同](target.txt)。最初单独链接遗漏工作进程依赖，
会话测试首次也未传指定目录。改为链接同一构建的服务库并设置测试目录后通过。

[实机数值](numeric-kvstride.json)覆盖 754,974,720 个 BF16 值、
370,560 个投影输出、部分容量下的 24 行全词表和 36 个 GDN 递推样例。
45 份捕获与严格路径一致。独立 CPU 参考两步误差 14.422% 和 14.751%，
均未超过 15%。[61 项文本合同](contracts.txt)全部通过。

## 同一顺序的五档对照

[9 条短检索](small.json)与[2 条长检索](long.json)均精确命中。
200K 检索保存 204,799 词元。相比性能档的 204,788，十层 KV
各多 6 个 4 KiB 对齐页，尾部共多 245,760 字节。44K 检索保存
45,055 词元耗时 3333.724 毫秒，波动仍大。
预设的 44K 耗时判定使用 45,049 词元的性能请求。

[严格版](../qwen4-35b-prefix-burst-20261231/performance.json)和
[候选](performance.json)均为单槽，预填上限 8192，总长度上限 208896，
请求限时 5,400,000 毫秒。每档 3 条 × 256。1K 首词取中位，其余首词
只取首次未命中。解码为 255 除以客户端整段与首词时间之差，再取中位。
输入、输出摘要逐条一致。延迟单位为秒，解码单位为词元/秒。

| 档位 | 实际输入 | 首词 | 解码中位 | 增幅 | 首条整段 | 整段中位 |
|---|---:|---:|---:|---:|---:|---:|
| 1K | 1006 | 0.951 → 0.946 | 31.021 → 32.855 | 5.91% | 9.247 → 8.781 | 9.184 → 8.713 |
| 4K | 4075 | 3.852 → 3.783 | 30.004 → 31.456 | 4.84% | 12.399 → 11.958 | 8.754 → 8.335 |
| 8K | 8159 | 7.447 → 7.324 | 30.572 → 32.313 | 5.70% | 15.843 → 15.239 | 8.677 → 8.208 |
| 44K | 45050 | 42.784 → 42.272 | 29.998 → 31.488 | 4.97% | 51.304 → 50.411 | 9.628 → 9.196 |
| 200K | 204789 | 218.366 → 203.535 | 28.289 → 29.772 | 5.24% | 227.448 → 212.142 | 13.753 → 13.110 |

[逐条判定](kvstride-validation-result.json)中，14/15 条首词缩短，
15/15 条整段缩短。44K 保存从 1608.384 到 1728.615 毫秒，
差值 120.231 毫秒。
下列差值保留了未改善的请求。

- 1K 第 1 条首词 1.42 ms、整段 -465.50 ms

200K 的冷首词和整段分别缩短 14.831 秒和 15.306 秒。
[写入日志](performance-modes.json)中，提前搬运 480 块，
累计 7796.038 毫秒，最后补齐 889880576 字节用时 2901.817 毫秒。
原版集中保存 14914.053 毫秒。两端共享池从 1,550,823,424
增至 6,467,239,936 字节。候选后两次恢复均命中 204,788 词元，
耗时 4272.894、4219.200 毫秒。

## 普通推理的自然输入对照

[原始输入](../qwen4-35b-quad-20261230/natural.json)每档 2 次预热、3 次测量，
每次使用不同输入并生成 256 词元。两次 q4t 的 15 条输出摘要逐条一致。
两端单槽，预填上限 4096，总长度上限 17664。q4t 每次只放入 16 层
GDN 视图，其他层直接读权重。没有提前写盘或共享前缀命中。
仅对比[严格 q4t](../qwen4-35b-prefix-burst-20261231/natural.json)、
[候选 q4t](natural.json)、[同机无投机 vLLM](../qwen4-35b-staging-20261230/plain.json)，
每格依此顺序，取客户端中位数。参考为同机留档，未重复启动。
历史带投机的数据仅用于锁定输入字节，不用于本表的速度比较。

| 档位 | 首词秒 | 解码词元/秒 | 整段秒 | 相对严格版解码增幅 |
|---|---:|---:|---:|---:|
| 1K | 0.939 / 0.934 / 0.248 | 31.218 / 32.151 / 42.735 | 9.108 / 8.865 / 6.215 | 2.99% |
| 4K | 3.824 / 3.762 / 0.964 | 29.954 / 30.233 / 42.533 | 12.346 / 12.197 / 6.959 | 0.93% |
| 16K | 15.322 / 15.097 / 3.822 | 30.472 / 31.243 / 42.451 | 23.691 / 23.288 / 9.829 | 2.53% |

两端均无投机。q4t 为 W4A4，PLE 从 SSD 读取。vLLM 为 W4A16 Marlin，
PLE 常驻。缓存、内核和精度路径不同。按相同输入比较实际客户端等待，
不据此宣称数值等价。[参考启动](../qwen4-35b-staging-20261230/plain-server.json)
和[参考租约](../qwen4-35b-staging-20261230/plain-lease.json)另存。
pico-thor 的不同精度或缓存场景不能替代本表。

## 资源与回退

| 阶段 | 独占秒数 | 查询次数 |
|---|---:|---:|
| [独立 200K](deep-kvstride-lease.json) | 276.06 | 273 |
| [1K 和 4K](pilot-kvstride-lease.json) | 112.16 | 112 |
| [独立 44K](cold-kvstride-lease.json) | 103.97 | 104 |
| [数值和 CPU 参考](numeric-kvstride-lease.json) | 67.33 | 68 |
| [11 条检索和五档](kvstride-validation-lease.json) | 771.60 | 760 |
| [三档真实输入](kvstride-natural-lease.json) | 236.31 | 234 |

已验收路径遇到不满足条件的请求仍按原布局读取和集中写入。要完整回退，
在独立目录按同样配置构建上一个引擎提交 `09cacd34595909fbf15cab2132d40b750cbf69d1`。

### 独立评审后对读回流的故障修正

上文的性能和数值均来自 `c28b7c890`。
[评审](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1780#pullrequestreview-6570912915)
发现可选流的创建配额不足会把 GPU 标为永久不健康。
[修复版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/2b53a561781d30fe4abf2934cf4722c7f190f009)
只改动聊天入口和专用读回流。程序 SHA-256
`96af1ed9b83f3b8e88b85d14edbbb3f064accacb6bd5ad99671fd997eba63b23`，工作区
`fb342590a22cfa289e1882ec66b491004ad37abe`。
命令参数、模型、数值计算、存储布局和恢复方式均未改变。

只有创建前无挂起错误、创建报容量不足、未获得句柄、未提交复制、处理已知
容量错误后仍无其他错误时，才放弃本次未发布快照并继续普通生成。
归属未知的句柄不尝试销毁。其他创建错误、复制、同步和释放失败仍保护设备。
[主机模拟](stream-host.cpp.in)覆盖两种降级、13 种错误和一次正常复用，
[结果](stream-host.txt)独立于实机。未在设备上主动制造内存耗尽。

按[补验范围](https://github.com/thomas-hiddenpeak/qwen4-thor/pull/1780#issuecomment-8245992270)
仅重测受影响的 [200K HTTP](deep-kvstream.json)。一次启动，
[独占](deep-kvstream-lease.json) 273.87 秒，271 次监控查询。
首条未命中首词 202.947 秒、整段 211.563 秒。
[提前写入](deep-kvstream-modes.json) 480 块，后两次命中同一个
204,788 词元前缀，恢复用时 4318.937、4280.991 毫秒。
输出摘要逐条一致。相对相同严格对照，解码中位提高
4.87%，[先导要求](deep-kvstream-result.json)均通过。
不将这三条结果替换到原五档或自然输入表。

可用 CUDA 13.3 头文件编译主机模拟，无需链接 CUDA 或访问 GPU。

```sh
set -eu
umask 077
mkdir -p .q4t-work
g++-14 -std=c++23 -Wall -Wextra -Werror -O2 -I. \
  -I/usr/local/cuda-13.3/include -x c++ \
  docs/evidence/qwen4-35b-kv-stride-20261231/stream-host.cpp.in \
  -o .q4t-work/stream-readback-test
.q4t-work/stream-readback-test
```

### 协议身份登记

补验后，服务清单检查发现 `prefix_readback.h` 尚未列入
`cmake/ChatProtocolIdentity.cmake`。补登并重建，未改运行源码。
本机重建程序 SHA-256 为
`7e0401c32e3bc8cd5ca77033cd6325586a69215856ebc62a404e4fbc68b83651`。
对照上节实测程序，两个文件均为 46,805,200 字节。生成头文件只变更
`kProtocol`，从 `faccadb7edf058fe1cf7e811c602d207137d7b4184e965d153edaeb8d17b0a41`
更新为 `fcbd69746c7c76ce0c9930ec9b33967e34e3890306a065c3e5d7da6ca01f3b55`。
逐字节比较确认，差异仅在这一个 ASCII 值和 GNU build ID。
分别以 64 个 `x` 和 20 个 ASCII `0` 等长代入各自唯一位置后，
二者 SHA-256 均为
`baa1a9a9bbf0da314e613cad9ba8d98bf4c623dd959ab07aaf3574763720bcce`。
协议身份随代码变更，复用上节业务与性能证据，未重跑 GPU。

### 复核与边界

在[固定版本的独立工作区](../../DEVELOPMENT_WORKSPACE.md)离线执行。
保留实验提交时可增加 `--check-sources ENGINE_ROOT`，复算源文件身份
和数值探针。核对 [SHA-256](SHA256SUMS) 与 [L2 回执](change-validation.json)。

```sh
python3 -IB docs/evidence/qwen4-35b-kv-stride-20261231/verify.py
```

只复跑主机存储探针时，按上列候选的源码配置独立 Release 构建目录，
让 `f` 指向本记录目录的绝对路径。
下列命令只调用 C++ 主机程序和隔离的 SSD 工作进程。输出目录需为本机
当前用户独占、支持直接 I/O 的目录，不指向运行服务或证据目录。

```sh
set -eu
umask 077
b=.q4t-work/kv-storage-build
: "${f:?set f to the absolute path of this evidence directory}"
cmake --build "$b" --target q4t_session_target_contract
dir=$(mktemp -d "$b/contract.XXXXXXXX")
mkdir "$dir/targets" "$dir/staging"
Q4T_SESSION_TEST_DIRECTORY="$dir/targets" "$b/q4t_session_target_contract"
g++-14 -std=c++23 -Wall -Wextra -Werror -O2 -DNDEBUG \
  -DQ4T_GRAMMAR_PROCESS_TESTS=1 -Iinclude -I. -x c++ "$f/staging.cpp.in" \
  -x none -Wl,--start-group "$b/libq4t_server.a" "$b/libq4t_trace.a" \
  -Wl,--end-group -pthread -o "$dir/probe"
"$dir/probe" "$dir/staging"
```

每阶段使用一次独占租约，NVML 监控正常。轮询无法排除采样间隔内的干扰。
单台机器、每阶段一次启动序列，不推断并发、长稳或其他模型的收益。
未修改 Flash、模型、rev800 的 STOPPED 登记和公开发行。
