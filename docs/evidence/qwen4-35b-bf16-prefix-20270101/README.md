# 35B 共享前缀无损存储和无投机推理

**研究组合通过本轮本机对照，仍未追平同机 vLLM。** 1K、4K、16K 原始自然文本的
普通解码比严格版提高 2.76%～3.05%，首词缩短 7.36%～9.51%，整段缩短 3.45%～6.47%。
三档输入、输出摘要均与严格版相符。Tensor Core 筛查尚无普遍数值等价证明，
本轮仅保留研究实现与回放记录。主线仍用严格计算。

## 实现和对照

[#1732 事前计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8263125888)
与[后续条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8263257332)
使用同机只读 RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53`。
Jetson AGX Thor SM110a，CUDA 13.3，g++ 14，Release。实测[研究源码](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/5d7acefab99b866bc7c3c4fb3936e1a65eb800bb)
的配对工作区是 `ecd2a888b1e3f41cde53ac8a10992333d5623472`，工具仓为
`177270339470e65c9b1dc0d07d0bdb805a05d88f`。
程序 SHA-256 为 `86a0acbca1478d76e7dc8d811e5e7e24dbc3de5d876de401abe80f711b39b5ed`。

- [对首块研究程序的增量](https://github.com/thomas-hiddenpeak/qwen4-thor/compare/375f1efcbd562c9175238b8ef6dce1d876e4f9f3..5d7acefab99b866bc7c3c4fb3936e1a65eb800bb)
  限于 35B 普通共享目标快照和对应的协议标识。未分段预写时，尝试对至少 2 MiB
  的 BF16 KV 和索引块[无损编码](https://github.com/thomas-hiddenpeak/qwen4-thor/blob/5d7acefab99b866bc7c3c4fb3936e1a65eb800bb/src/server/prefix_bf16.h)。
  按 4096 字节分页，完整保留低字节。两项的高字节若去掉符号位均在 57～64 内，
  用两个四位码表示。越界或遇到保留码 `0xff` 时另存两个高字节。没有空间收益就原样保存。
  摘要覆盖编码、填充和长度表。完整核验后逆序原地还原，不删行，不转换浮点数。
- 逻辑计费至少覆盖原始对齐长度和文件实占两者的较大值。下文写入量为工作进程成功写入的
  对齐字节，包含长度表和填充。缓存累计计费、文件系统实占和闪存内部写入量各有含义。
  仍用匿名直接 I/O，32 MiB 池和单个 8 MiB 中转块。私有、增量、分段预写及 Flash 沿用原布局。
- 和[上轮](../qwen4-35b-first-prefix-20270101/README.md)一样，研究程序显式启用
  `Q4T_STUDY_GDN_PAIR=1`。多行 GDN QKV 与 Z 的 Tensor Core 投影改变部分加法顺序，
  筛出的舍入边界按原序重算。单行沿输入通道顺序 FP32 累加，保留 30 层等值 GDN 布局、
  BF16 KV、逐步真实 Top-K 与完整词表。性能比较反映这些改动的组合，无法从中拆出单项提速。
- EvalScope 1.12.0 流式 HTTP，贪心、单槽、预填 4096、总长 208896。双方显式
  `--no-mtp`，核对[请求和生效配置](performance-modes.json)均为 `mtp=0`。
  每档三条，每条输出 256 词元。普通解码速度为 255 除以整段和首词的秒数差。
  1K 三条均为冷请求，首词取中位，其余档取冷请求首词，后两条恢复共享前缀。
  客户端计入所有等待。所有阶段经独占监控，轮询间隔内的短暂干扰仍有可能。

## 先导、精度和故障路径

[严格先导](../qwen4-35b-view-capacity-20261231/pilot-viewbase.json)与[候选先导](pilot-bfstore.json)
每条重启客户端。1K、4K 首词缩短 7.64%、38.15%，解码中位提高 3.51%、3.60%，
六条整段均缩短。4K 首词为 3.325131 秒，低于 3.682722 秒上限。
首次保存 1962.749 毫秒，含等待分层事件的 1571.084 毫秒。
写入 161,087,488 → 140,513,280 字节，减少 12.77%，达到预定的 8%。

- [独立 4K 诊断](audit-bfstore-modes.json)逐项对照 60 个矩阵中的 1,501,839,360 个
  BF16 结果，均与原序相同。覆盖原来漏判的坐标，诊断耗时未算作性能样本。
  额外的筛查仍依赖经验界，单个输入无法证明普遍等价。
- [数值核验](numeric-bfstore.json)通过 61 项合同、卷积、36 组 GDN、超连接、
  156 组评分、45 份捕获和 42 行全词表。CPU 两步全词表相对 L2 为 14.422% 和
  14.751%，均低于 15%，贪心编号同为 11751 和 13。
  [短检索](small.json) 9 题、[长检索](long.json) 44K 和 200K 各 1 题精确通过。
- [主机合同](cache-contracts.txt)覆盖 33 项，[流式检查](cache-stream.txt)覆盖 16 项。
  [真实短写](cache-events.txt)包含提交前后各一次 4096/8192 字节写入，均未发布，释放后计费为零。
  [最初探针](initial.cpp.in)把高字节对 `0xc0,0xc0` 当作可压缩值，实际触发转义。
  保留[第 108 行失败](initial.txt)，只改夹具。修正后验证该对原样回退与混合压缩。
  [结果](cache-checked.txt)覆盖所有 65536 种 BF16 位模式、所有高字节对、7 种非法记录、
  混合快照、两半损坏及取消。
- 从已关闭的 EvalScope 客户端库按响应 ID 复核[43 条流式记录](fragments.txt)，含对照和候选的
  先导、诊断和五档。每条 256 个非空内容片段，逐档相同。
  用[两份词表与 tiktoken.model 查表](../qwen4-35b-prefix-waves-20261231/README.md)后
  对小端编号序列取摘要。此检查仅适用于可逐片查表的这些输出，未导出引擎内部编号。

## 五档结果

[严格对照](../qwen4-35b-view-capacity-20261231/control.json)与[候选](performance.json)
在同一档内复用客户端。沿用[原门槛](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8260395916)，
每档普通解码中位至少提高 2%，冷首词不增，首条和整段中位都缩短。
1K、4K 和 200K 另要求每条整段缩短。五档通过，15 条请求整段均缩短。

| 长度 | 冷首词（秒） | 普通解码（词元/秒） | 解码变化 | 首条整段（秒） | 整段中位（秒） |
|---|---:|---:|---:|---:|---:|
| 1K | 0.925768 → 0.852194 | 36.3808 → 37.4462 | +2.928% | 8.01428 → 7.73204 | 7.94280 → 7.66197 |
| 4K | 3.682722 → 3.298826 | 35.7376 → 36.8721 | +3.174% | 10.81806 → 10.22019 | 7.39075 → 7.14286 |
| 8K | 7.250210 → 6.663663 | 35.5349 → 36.5955 | +2.985% | 14.43165 → 13.63173 | 7.46793 → 7.26321 |
| 44K | 41.760780 → 37.450216 | 34.7281 → 35.7644 | +2.984% | 49.10419 → 44.58782 | 8.14984 → 7.91304 |
| 200K | 200.302754 → 188.195793 | 32.3553 → 33.2314 | +2.708% | 208.18954 → 195.87641 | 10.90474 → 10.65670 |

44K 的 45049 行快照对齐写入从 1,131,880,448 降至 868,605,952 字节，减少 23.26%，
达到预定的 15%。保存从 1778.615 降至 584.500 毫秒，低于 1911.2056 毫秒上限。
两次恢复分别用 669.455、669.073 毫秒。[实际块记录](performance-modes.json)
逐次核对行数、逻辑量、写入量及恢复。44K 质量用例另有 45055 行，未参与性能判定。

200K 的 204788 行沿用原分段布局，提前写入 490 个 8 MiB 块，末段 805,994,496 字节。
保存合计由 11861.066 增至 18103.075 毫秒。提前写入的 14455.338 毫秒与计算存在重叠。
两次恢复耗时从 2726.417、2733.977 毫秒降至 2711.813、2702.908 毫秒。
冷首词仍缩短 12.107 秒。所有这些耗时都已计入业务测量，不能直接相加或扣除。

五档双方 CUDA 申请峰值均为 30,456,303,904 字节，预留 1289 项均释放。
该值只衡量 CUDA 分配，不能用作整机统一内存峰值。
对照和候选在不同时段运行，同档样本少。
[主机写入波动](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8263062223)
仍存在，不能把本次保存降幅当作稳定保证。

## 原始自然输入

[本轮请求](natural.json)复用原始 1024、4096、16384 词元输入，各生成 256 词元。
两版 q4t 都使用 4096/17664 容量、单槽、流式贪心，显式关闭 MTP。
每档两次预热和三次计分，三项指标分别取计分中位。自然文本解码速度用首末内容片段间的 255 步计算，
整段计至请求完成。15 条输入互异，均未复用前缀。
[速度表](ordinary.json)仅比较[严格版](../qwen4-35b-read-overlap-20261231/natural.json)
与[同机无投机 vLLM](../qwen4-35b-staging-20261230/plain.json)的普通路径。
原始参考档案中另有投机计时，仅借用其输入，投机速度未参与判定。

| 自然输入 | 系统 | 首词（秒） | 普通解码（词元/秒） | 整段（秒） |
|---|---|---:|---:|---:|
| 1K | q4t 严格版 | 0.90280 | 36.3447 | 7.91867 |
| 1K | q4t 研究版 | 0.83637 | 37.4518 | 7.64539 |
| 1K | vLLM 无投机 | 0.24843 | 42.7352 | 6.21523 |
| 4K | q4t 严格版 | 3.63649 | 35.7918 | 10.76033 |
| 4K | q4t 研究版 | 3.29070 | 36.8355 | 10.20900 |
| 4K | vLLM 无投机 | 0.96374 | 42.5335 | 6.95908 |
| 16K | q4t 严格版 | 14.63416 | 35.4294 | 21.83554 |
| 16K | q4t 研究版 | 13.41810 | 36.4086 | 20.42268 |
| 16K | vLLM 无投机 | 3.82188 | 42.4512 | 9.82911 |

本轮通过相对严格版的三档首词、普通解码和整段保护。包括预热在内的 15 组输入与回答摘要
逐条相同。对照 vLLM 的九项指标均未追平。普通解码达到其 85.77%～87.64%，
各档平均每步仍多用约 3.30、3.64、3.91 毫秒。16K 首词相差 9.596 秒，
整段相差 10.594 秒。以上分别比较中位，分项不一定能直接相加。
下一步优先减少预填投影的计算时间，并单独缩短普通单步解码。
[以往时间线](../qwen4-35b-qsa-order-20261231/README.md)来自不同版本，
仅供选择排查方向。

[参考设置](../qwen4-35b-staging-20261230/README.md)的 vLLM 使用 Marlin W4A16 和常驻 PLE，
q4t 专家用 W4A4，PLE 按需读。速度对照不证明两套实现数值等价。
[pico-thor](../qwen4-35b-speed-20261230/README.md)的精度、KV 与任务有差异，
缺少同机同输入的可比实测。

## 资源记录

| GPU 独占 | 时长（秒） | NVML 采样数 |
|---|---:|---:|
| [pilot-bfstore](pilot-bfstore-lease.json) | 105.022 | 105 |
| [audit-bfstore](audit-bfstore-lease.json) | 32.735 | 34 |
| [numeric-bfstore](numeric-bfstore-lease.json) | 72.409 | 73 |
| [bfstore-validation](bfstore-validation-lease.json) | 700.530 | 689 |
| [bfstore-natural](bfstore-natural-lease.json) | 205.814 | 204 |

## 复核和回退

按[独立工作区](../../DEVELOPMENT_WORKSPACE.md)在组合目录运行
`python3 -IB docs/evidence/qwen4-35b-bf16-prefix-20270101/verify.py`。
[工具 #222](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/222)
离线复算门槛、请求、共享保存和恢复、数值与独占记录。具备研究提交时可加
`--check-sources ENGINE_ROOT`，保留实测驱动和二进制时可加 `--programs DIR`。
[摘要表](SHA256SUMS)覆盖实测和检查材料。反例包含请求或生效模式误开 MTP、
保存和恢复次序不匹配、少计逻辑长度、遗漏事件及跨越实际写入量上限。

在研究提交 `5d7acefab` 的独立检出根目录中，可用以下命令复核存储逻辑。
将本页的 [storage.cpp.in](storage.cpp.in) 复制为 `.q4t-work/storage.cpp.in`。
使用支持直接 I/O 的 Thor 本地文件系统。测试只使用主机和匿名缓存文件。

```bash
out=$(mktemp -d .q4t-work/bf16-prefix.XXXXXXXX)
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -pthread -I. -Iinclude -Itests \
  -Ithird_party -isystem /usr/local/cuda-13.3/include \
  -DQ4T_GRAMMAR_PROCESS_TESTS=1 -x c++ .q4t-work/storage.cpp.in \
  src/server/{cache_io,cache_worker,grammar_process,worker_io_broker,session_cache}.cpp \
  src/trace/sha256.cpp src/io/json.cpp -o "$out/storage" &&
  (cd "$out" && ./storage)
```

研究分支 `codex/35b-bfstore` 保留。严格引擎回退点
`680222623f60e9d5e0a305313dee236b831bacdc`，工具回退点
`177270339470e65c9b1dc0d07d0bdb805a05d88f`。未更换 Flash、rev800 或任何设备包。

开发目录已重建严格程序。与保留的严格版逐个核对了 `q4t` 和 `q4t_text_capture`
的[可加载段](../qwen4-35b-split-mask-20261231/README.md)，两项内容均相同。
