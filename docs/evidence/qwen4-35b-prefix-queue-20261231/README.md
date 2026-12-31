# 35B 普通预填按行重算

**修复后六条输出一致，首词仍慢于严格版。** 不采用研究路径，不追加长档。
首个错误程序、修正及对照均保留。[计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8241995595)
与[缺陷复验边界](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8242068072)
均先于对应运行。关闭全部投机。主线有序算法、Flash 与 rev800 停机登记不变。

## 为什么改队列

[上轮](../qwen4-35b-prefix-peak-20261231/README.md)以每 16 通道的 BF16
MMA 部分和峰值及幅度、范数筛查舍入边界。每块的有序重算一次可处理
512 项，超出就再读一遍。新研究版保留这套经验判据，按 64×64 块的输入行
分别收集风险列。每个线程负责一行中的至多四列，共用输入。每组用
低 24 位存四个列号，接着六位存行号，最高两位存有效列数减一。
每行最多 16 组，每块最多 1024 组，每轮处理 256 组。只有有效列写回。

两版只在研究分支使用 `Q4T_STUDY_PREFIX_PEAK=1`，受影响的多行投影
与上轮相同。保留 BF16 KV、逐步真实 Top-K、单行路径和完整词表。
每个需重算的输出仍按 0 至 2047 的顺序做 FP32 乘加，然后写回 BF16。
未重算坐标的估计仍有未覆盖输入的风险。

## 首版失败和修复

[首版 HTTP](pilot-peakqueue.json) 1K 三对提示摘要相同，三个输出摘要均与
严格版不同。验收器报 `performance output/prompt differs from reference`，
退出 1，4K 未执行。保留 [COMMAND_FAILED 回执](pilot-peakqueue-lease.json)，
该版的时间不计作性能结果。服务本身正常退出，启动预留结清。

在首版 `AppendRow` 中，仅当整行都已处理时才写入组长，后面还有列的完整组
被按一列处理。直接在主机编译抽出的原函数，用串行原子加及位操作替代设备
内建函数。[最小反例](host.json)选中前五列，原写回掩码为 `0x11`，
缺失第 1、2、3 列。[修复](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/c7dafbc191af88731f196c9b1301e4d994356e31)
让每组独立记录最后一个有效下标。64 个行号分别覆盖 65 种连续长度和
旋转后的全部 16 位掩码。4,198,464 次检查中原版失败 4,037,056 次，修复后无遗漏。
该检查不模拟并发调度。探针仅对修复后的程序执行。

## 修复后与严格版对照

Thor SM110a、CUDA 13.3、g++ 14、Release、RadixArk `b5e5f103d` 只读。
[严格对照](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)复用
[上轮已核对的实测程序](../qwen4-35b-prefix-peak-20261231/README.md#复核)。
上轮后主线推理源码未变。两端 EvalScope 1.12.0 流式 HTTP，单槽，
预填 8192、长度 208896，显式 `--no-mtp`，[实际能力](pilot-peakfixed-modes.json)
为 `mtp=0`。1K 三条均未命中，各 1006 词元。4K 各 4075 词元，后两条各
恢复 4074 词元。六条均生成 256 词元，[完整输出摘要](pilot-peakfixed.json)与严格版相符。

| 档位 | 版本 | 未命中首词秒 | 普通解码词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 严格 | 0.950847 | 31.2421 | 9.187916 | 9.119774 |
| 1K | 修复 | 0.960110 | 31.2587 | 9.201408 | 9.117752 |
| 4K | 严格 | 3.840469 | 30.1226 | 12.351532 | 8.698847 |
| 4K | 修复 | 3.936311 | 30.0667 | 12.431677 | 8.735827 |

每档未命中首词需缩短至少 5%，取 1K 三条中位和 4K 第一条。实际分别
增加 0.97%、2.50%。相比上一研究版本缩短 7.01%、6.81%，不改变与严格版的
判定。两档还要求普通解码中位不降、首条整段和整段中位都缩短。
解码按每条 255 除以整段减首词的秒数，再取中位。变化为 +0.05%、−0.19%。
两档首条整段都变慢，4K 整段中位也变慢。时延含共享缓存读写。
各一次启动，不能将波动全部归因于调度。严格和修复版进程申请的 CUDA
峰值均为 31,455,653,408 字节，退出后记账为零，不代表物理内存峰值。

## 独立算子检查

[九组算子](probe-peakfixed.json)有 6,173,696 个坐标，1,312,391 个
按原序重算。实测逐组原始差异、选中数和重算后差异均与上轮相同。
[探针](probe.cu.in)以非有限值初始化输出，核对普通调用与跟踪调用，
并与有序 CUDA 对照逐位比较，最终零差异。

| 输入 | 风险坐标 | 四列组 | 原计划扫描 | 按行扫描 |
|---|---:|---:|---:|---:|
| 512×8192 随机 | 591,215 | 172,328 | 2,047 | 1,024 |
| 四组随机合计（含上行） | 755,335 | 220,140 | 2,799 | 1,504 |
| 九组合计 | 1,312,391 | 359,404 | 3,951 | 2,112 |

每块依据修复版实际选中的坐标数和逐行组数，分别除以 512、256 后向上取整
再求和。这是逻辑扫描轮次，不能代替实际 DRAM 流量或模型层耗时。每轮仍须
重新取数，组内还可能有无效槽。有限样本无法证明一般等价。两次 HTTP 与
一次算子检查独占时长分别为 66.35、115.31、1.17 秒，NVML 查询 67、115、3 次，
均正常释放。前两次观测到各自服务 PID，短算子未采到 GPU 进程。探针运行由
子进程、输出及退出记录核对。轮询不能排除间隔内的干扰。

不再调节组宽。未追加短模型、检索、五档或自然文本，不沿用上轮的模型数值结果
给本版签发资格。35B 速度目标仍按双方无投机执行。

## 身份与复核

| 项目 | 首版 | 修复版 |
|---|---|---|
| 引擎 | `40274f9752c133a5b1f9e347c86b42d56b0fa5d4` | `c7dafbc191af88731f196c9b1301e4d994356e31` |
| 工作区 | `162dd821de92d76c7fc7c60c148a97c6a40cae2e` | `940251de98a066691f8d2d235110b7f236d8d2e2` |
| q4t SHA-256 | `b6ec55f5e4849ae8f31411f3f4fbdce889acd767a4289370bbb5d33e7c451ac6` | `7b242b9ba6c3af5f7bc40b38a0642be253511ff25678c229b56591bfb7c194a9` |

研究分支 `codex/35b-prefix-queue`，起点 `208f9cf84149ec12c07f6eca25a38b713c3d7d7d`，
测量工具 `d513158f7af1392a8d6357735951888badd3344c`。恢复开发构建与本次试验前的开发程序
只在 `.strtab` 有 13 个 NVCC 临时文件名不同。按[开发工作区](../../DEVELOPMENT_WORKSPACE.md)
准备含[工具 #141](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/141) 的配套目录。
保留研究提交时可选 `--check-sources ENGINE_ROOT`，有实测程序时可加
`--programs DIR` 核对 `peakqueue-program` 与 `peakfixed-program`，无需 GPU。

```bash
(cd docs/evidence/qwen4-35b-prefix-queue-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-prefix-queue-20261231/verify.py
```

在含研究提交的引擎仓库复核主机反例。预期首版退出 1、修复版退出 0。

```bash
set -euo pipefail
mkdir -p .q4t-work
dir=$(mktemp -d .q4t-work/queue-check.XXXXXX)
for rev in 40274f975 c7dafbc19; do
  git show "$rev:src/model/projection_peak.cuh" |
    sed -n '/^__device__ __forceinline__ void AppendRow/,/^}/p' > "$dir/append_row.h"
  g++-14 -std=c++23 -O2 -Wall -Wextra -Werror -Wno-unknown-pragmas \
    -I"$dir" -x c++ docs/evidence/qwen4-35b-prefix-queue-20261231/host.cpp.in -o "$dir/test"
  rc=0
  "$dir/test" || rc=$?
  if [ "$rev" = 40274f975 ]; then test "$rc" = 1; else test "$rc" = 0; fi
done
```
