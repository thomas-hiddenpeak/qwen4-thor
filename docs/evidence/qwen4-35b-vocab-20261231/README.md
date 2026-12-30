# 35B 普通解码的完整词表头与前缀保存

**三项研究均保留在独立分支，主线继续使用[严格普通推理](../qwen4-35b-balance-20261231/README.md)。**
只评估无 MTP 的基础路径。第三项在三档的普通解码中位速度都提高了 3% 以上，
但 44K 未命中前缀的首条整段多用 826 毫秒。保留这个失败，停止晋级。
下列 4K 指输入档，所有实测的预填上限均为 **8192**，没有实测上限 4096。

## 测量合同

- Jetson AGX Thor，SM110a，CUDA 13.3，g++ 14，Release，EvalScope 1.12.0。
  只读 RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53`，单流、贪心、
  上下文 208896，服务参数 `--no-mtp`，请求与生效能力均为 `mtp=0`。
  不使用草稿或词表子集。保留逐步真实 Top-K、BF16 KV、原通道分组、
  有序 FP32 乘加、归约树和 BF16 写回。逐元素数值验收尚未启动。
- 严格对照源码 `9652fd923ab999eb4c7e3b0246b976e797c2d79f`，程序
  `48b3271a1906667aa12a8c5569ef7deaa2573d8b253fd1d9eec823917f886231`。
  研究起点 `3d0563fd4fabaf16fda981241ffdeb8ceac3a91e` 与该版的 src、include、
  CMakeLists.txt 和 tools/verify 无差异。五次实测工具版本
  `4dc4db0a13f1f639bc06bb979773c61fcb5aa481`。同一份[短档对照](../qwen4-35b-balance-20261231/pilot-balance.json)
  和[单独启动的 44K 对照](../qwen4-35b-gdn-tiles-20261231/cold-gdnhost.json)。
- 每个候选先测 1K、4K，各三条。通过才单独启动测 44K 三条。
  实际输入 1006、4075、45050。1K 无前缀复用，4K 和 44K 首条保存，
  其余两条分别恢复 4074 和 45049 个词元。24 条输入与输出摘要、
  结束原因和缓存路径均与对应父版一致。每条输出 256 个词元。
  每档要求客户端普通解码中位至少提高 2%，且首条整段和整段中位均缩短。
  记录每次首词，核对资源和清理。三次取中位无法单独代表未命中前缀时的表现。

## 逐条结果

解码速度取每条的 255 除以从首词到结束的秒数，再取三条中位。
两列毫秒数均按请求顺序列候选减对照。末列按各自的整段中位计算变化。

| 方案与实测 | 档位 | 解码中位词元每秒 | 解码变化 | 首词差 ms | 整段差 ms | 整段中位变化 |
|---|---|---:|---:|---|---|---:|
| [双行共用转换](pilot-vocab.json) | 1K | 29.283 → 29.226 | −0.19% | +5.74 / +0.92 / −0.06 | +3.00 / +2.10 / +40.08 | +0.11% |
| 双行共用转换 | 4K | 28.393 → 28.248 | −0.51% | −10.62 / −7.10 / −11.46 | +23.55 / +47.72 / +34.74 | +0.49% |
| [可逆存储](pilot-vocabpack.json) | 1K | 29.283 → 30.357 | +3.67% | +0.01 / −0.31 / −1.08 | −308.15 / −327.77 / −265.79 | −3.04% |
| 可逆存储 | 4K | 28.393 → 29.334 | +3.31% | −9.60 / −2.92 / −8.38 | −264.74 / −292.81 / −302.67 | −3.18% |
| [可逆存储](cold-vocabpack.json) | 44K | 28.351 → 29.184 | +2.94% | +86.07 / +4.53 / −14.97 | −290.55 / −269.60 / −264.12 | −2.56% |
| [双布局](pilot-vocabdual.json) | 1K | 29.283 → 30.268 | +3.36% | −1.05 / −1.29 / −1.18 | −288.33 / −287.48 / −270.33 | −2.96% |
| 双布局 | 4K | 28.393 → 29.277 | +3.11% | −13.42 / −3.38 / −6.88 | −252.64 / −276.36 / −286.25 | −3.00% |
| [双布局](cold-vocabdual.json) | 44K | 28.351 → 29.297 | +3.34% | +1228.34 / +9.49 / +5.91 | +826.41 / −283.60 / −276.82 | −2.69% |

### 三个候选的去向

1. [双行试验](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8233686471)由每个线程束计算相邻两个输出，共用输入转换。
   [实测身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8233711549)和[指令](vocab-instructions.json)保留。
   权重仍须全部读入，六条整段均慢，[短档即停止](pilot-vocab-result.json)。
2. [可逆存储](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8233828148)恢复原计算顺序，每 1024 个 BF16 为一组。
   496640 组中有 451529 组的全部指数域在 108 到 123 之间。用 1 位符号、
   4 位指数差和原 7 位尾数存放，其余组原样保存。加上 248320 行各 4 字节
   的偏移与标记，[逻辑载荷](layout.json)由 1017118720 降为 786929152 字节，
   减少 22.63%。实际设备分配量不变，未用硬件计数器测 DRAM 流量。
   [该版](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8233905497)九条整段均缩短，但跨参考的预填上限为 4096，
   暂存 958726144 字节容不下原矩阵与额外工作空间。在该配置会回到原分派。
   仅保留上限 8192 的[短档](pilot-vocabpack-result.json)和[长档](cold-vocabpack-result.json)结果。
3. [双布局](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8234038858)在较小暂存区中计划放入编码和最多 150994944 字节
   的头部暂存，原矩阵区供层计算及还原使用。未增加总申请量。
   [新程序](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8234098634)与上一版的[五个存储内核](stored-instructions.json)
   静态指令相同。[短档](pilot-vocabdual-modes.json)和[44K](cold-vocabdual-modes.json)
   都为 `split=0`。[短档通过](pilot-vocabdual-result.json)，
   [44K 首条整段失败](cold-vocabdual-result.json)。未运行 `split=1`。
   未继续 GPU 数值、质量、五档或自然输入验收，也未追加外部对照。

### 44K 首词为何变慢

三组保存的共享前缀都为 45049 个词元，计费 1131884544 字节。这个值按
逻辑大小与实际分配量的较大值记账。下表中的保存时间包括复制、摘要、
写入和发布。最后两次是不同请求的恢复，不能加到首条用时里。

| 版本 | 首条保存 ms | 第二条恢复 ms | 第三条恢复 ms |
|---|---:|---:|---:|
| 普通父版 | 1002.367 | 1433.719 | 1433.634 |
| 可逆存储 | 1081.021 | 1438.317 | 1419.120 |
| 双布局 | 2217.653 | 1443.529 | 1440.198 |

双布局的首词增加 1228.337 毫秒，其中保存计时增加 1215.286 毫秒。
两项差值相差 13.051 毫秒。首词后到结束缩短 401.930 毫秒，仍不足以
弥补等待。每版只有一条未命中样本，未采到本次各分段时间，无法确定
慢在文件分配、直接写入、校验还是调度。保留原端到端判定。
下轮需要约束保存耗时波动，并保留完整摘要、磁盘计费、原子发布、
取消与故障隔离。跨参考的长输入差距仍需单独优化预填。

## 身份与复核

独立分支 `codex/35b-vocab-pair` 保留全部源码，未进入主线运行路径。
下列每次独占均以 NVML 正常完成，CUDA 申请峰值 31455653408 字节，与
各自对照相同，1289 项全部归还。秒级采样无法排除采样间的短时干扰。
本批不变更 Flash、设备登记与部署，不执行长稳。

| 实测源码与模式 | 短档独占秒数 / 采样数 | 44K 独占秒数 / 采样数 |
|---|---:|---:|
| [`b4faa1a03`](pilot-vocab-modes.json) | [116.30 / 116](pilot-vocab-lease.json) | 未进入 |
| [`95e564a6a`](pilot-vocabpack-modes.json) | [115.22 / 115](pilot-vocabpack-lease.json) | [109.03 / 109](cold-vocabpack-lease.json) |
| [`206d50f52`](pilot-vocabdual-modes.json) | [116.30 / 116](pilot-vocabdual-lease.json) | [110.06 / 110](cold-vocabdual-lease.json) |

在[固定研发工作区](../../DEVELOPMENT_WORKSPACE.md)执行
`python3 -IB docs/evidence/qwen4-35b-vocab-20261231/verify.py`。
[工具仓 #111](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/111)
按设备租约、指令、模式、输出、客户端时间、显存与预定门槛重算判定。
[本地复核输入](change-validation.json)与[记录清单](SHA256SUMS)可分别核对。
[宿主探针](host.cpp.in)对八个位置逐一替换全部 16 位取值，524288 次选择、
32768 次适用时往返校验和 131072 组混合编码均通过。[宿主结果](host.json)
只覆盖位编码原语。可在有研究提交的引擎仓根目录重建。

```bash
set -eu
mkdir -p .q4t-work
probe=$(mktemp -d .q4t-work/vocab-host.XXXXXXXX)
mkdir -p "$probe/src/model"
git show 206d50f52ded114f1a7d0a40358f889233c76f0e:src/model/vocab_bits.cuh > "$probe/src/model/vocab_bits.cuh"
(cd "$probe" && echo 'c7eba37ef040c1e5c3cf2e907befaca8755ff2748cfa379633fa8fde8eb3cbe3  src/model/vocab_bits.cuh' | sha256sum -c -)
dir=docs/evidence/qwen4-35b-vocab-20261231
g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -I "$probe" -isystem /usr/local/cuda-13.3/include -x c++ "$dir/host.cpp.in" -o "$probe/check"
"$probe/check" > "$probe/result.json"
cmp "$probe/result.json" "$dir/host.json"
```
