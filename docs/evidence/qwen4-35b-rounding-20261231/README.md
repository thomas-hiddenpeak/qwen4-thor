# 35B 普通推理的 GDN 舍入筛查

**拒绝候选，保留严格实现。** 本轮只比较关闭投机的单槽推理。
[事前条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8229731823)
要求两档首词至少缩短 5%，首条与中位整段时间均缩短、前缀路径及输出一致、资源不增加。
4K 的输出和整段中位均未通过。另有一个可独立复现的数值反例。
未继续质量、五档或自然文本验收。无投机参考速度仍用
[已通过的组合版](../qwen4-35b-balance-20261231/README.md)。

## 候选与测量

Thor SM110a，CUDA 13.3，g++ 14，Release，同一构建缓存、只读 RadixArk
`b5e5f103d`。工具 `8822f54ce3318ca8b3bdf13538606d7bf5f56c05`。
[严格父版](../qwen4-35b-balance-20261231/pilot-balance.json)
实测源码 `9652fd923ab999eb4c7e3b0246b976e797c2d79f`，程序 SHA-256
`48b3271a1906667aa12a8c5569ef7deaa2573d8b253fd1d9eec823917f886231`。
与主线 `e0874a24c568e3a9c6d54d282b9318b18eb53877` 的推理源码相同。

| 用途 | 研究提交 | 组合工作区 | 程序 SHA-256 |
|---|---|---|---|
| 筛查 | [a10a5c595](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/a10a5c5959f2a3a9335f40a5a5a9212da8c338df) | `f3ef7c72814a6ff1221e9b429bc5e35eb7b7e801` | `ec1ef8e6dac44a1f5345296c2c7d28d5a9ab45c8128bfcba43e74a2541ed6b23` |
| 有序结果送往下游 | [e362a3cd6](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/e362a3cd61fbe58c1befbba60816362fa5931eb5) | `98f0a9a2c6b3eaabb9706c326dd7bc9b0239601c` | `ed7acfa5d88d9fdb36d69ab12804d214498e7107efbdd0c00bab945dc0119aa5` |

实验代码只在 `codex/35b-gdn-rounding`。第一版显式设置
`Q4T_STUDY_GDN_ROUNDING=1`，只对多行 GDN 输入的 QKV、Z
用 cuBLASLt 求 BF16 输入的 FP32 估计值 v。未采样硬件指令。
取半径 `2^-15 × max(|v|, ||x||₂ ||w||₂ / (2√2048))`，
若两端舍入到不同 BF16、半径为零或输入统计异常，按原通道顺序重算。
单行保持原路径。复用已有 GEMM 暂存区，BF16 KV、真实 Top-K 保持原设定。

[先导记录](pilot-screen.json)使用 EvalScope 1.12.0 流式 HTTP，
预填上限 8192，长度上限 208896。1K、4K 实际输入为 1006、4075，
每档三条各输出 256 个词元。[两次启动日志摘录](modes.json)均核对了
请求和实际生效的 `mtp=0`，启动参数包含 `--no-mtp`。

| 指标 | 1K 严格 → 筛查 | 4K 严格 → 筛查 |
|---|---:|---:|
| 首词，秒 | 0.987896 → 0.875368 | 4.027490 → 3.576490 |
| 首词缩短 | 11.39% | 11.20% |
| 普通解码中位，词元/秒 | 29.283 → 29.148 | 28.393 → 28.342 |
| 首条整段，秒 | 9.773448 → 9.749536 | 13.002607 → 12.582378 |
| 整段中位，秒 | 9.711409 → 9.624873 | 9.277670 → 9.299923 |
| 与严格输出全文摘要相符 | 3/3 | 0/3 |

1K 首词取中位，4K 只取首条未命中。4K 后两条各恢复 4074 个词元，
整段中位受命中影响。三条 4K 输出均由 `3450c512…` 变为 `883bf711…`，
提示摘要逐条相同。普通解码中位分别下降 0.46%、0.18%，单次启动无法
判断跨启动退化。输出已变，首词差值不计入可交付提速。

## 两种独立差分

[短输入捕获与算子探针](numeric-screen.json)复现 45 份捕获，
两步 CPU 相对 L2 为 14.422%、14.751%，均低于 15%，词元 11751 和 13
相同。此次运行的是常规捕获程序，额外覆盖 24 个有序投影案例和三层专家解码，
未重跑父版扩展程序的全部探针。

| 算子输入行 × 输出列 | 估计舍入不同 | 重算 | 重算后不同 |
|---|---:|---:|---:|
| 5 × 8192 | 40 | 1,243 | 0 |
| 257 × 4096 | 959 | 32,918 | 0 |
| 512 × 8192 | 3,795 | 131,149 | 0 |
| 半 ULP，128 × 4096 | 114,688 | 65,536 | 81,920 |

[构造程序](probe.cu.in)中最后一组权重全为 1。第 0 行先累加
`1 + 2^-8`，随后 2046 次各加 `2^-24`。每次都恰落在相邻 FP32
的中点，舍入到偶数后部分和保持 1.00390625，最后 BF16 取 1。
实测估计值 1.0040282 的筛查下界仍高于该中点，得到 1.0078125。
这一例足以否定一般等价性。81,920 个不同元素来自 20 行各重复 4096 列。

[另行登记的旁路诊断](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8229916269)
在第二版设置 `Q4T_STUDY_GDN_ROUNDING=observe`。始终把严格结果
传到下游，在单独暂存区检查筛查结果。[一条原始 4K 请求](strict-4k.json)
完整复现严格输出。诊断同步会改变时序，其时间不参与性能评价。

[60 组原始计数](observe.txt)逐行记录层、行、列、估计错误数，
随后依次为原半径、两倍、四倍的选中数与遗漏数，最后为首个遗漏扁平下标
（无则为 −1）和异常数。30 层各含 4074 行的 QKV 与 Z，
共 1,501,839,360 项。直接估计有 1,386,902 项 BF16 不同。
原筛查重算 34,904,035 项，仍漏 1 项，位于层 30 的 QKV，
扁平下标 26,545,312，即行 3240、列 3232，均从零计数。
全部异常计数为零。此处只定位严格输入上的分歧，未通过单点干预证明
最终答案变化的全部原因。两倍和四倍半径在这些输入上分别选中
64,183,386 和 117,154,874 项，均未漏判。它们只是计数推演，
没有独立 HTTP 结果，不能排除其他反例。

## 回执与复核

| 独占记录 | 查询数 | 子进程退出 | 含义 |
|---|---:|---:|---|
| [准备失败](pilot-round-lease.json) | 3 | 1 | [缺少版本查询环境](pilot-round.json)，仅启动驱动。[修复记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8229743589) |
| [HTTP](pilot-screen-lease.json) | 117 | 1 | 原始响应对照失败，服务退出 0 |
| [数值](numeric-screen-lease.json) | 49 | 2 | 探针有遗漏，CPU 参考退出 0 |
| [有序旁路](strict-4k-lease.json) | 36 | 0 | 仅诊断通过 |

每次保留同名的 `-window.json` 与 `-queries.jsonl`。轮询无法排除采样间隙干扰。
两次 HTTP 服务各释放 1289 个预留项，CUDA 申请峰值均为
31,455,653,408 字节，结束计费为零。申请量不表示整机物理内存。
[分级回执](change-validation.json)只以实际完成的独立旁路为设备记录。
前三次失败均保留。无模型、请求正文、设备路径或运行凭据随材料交付。

在[固定组合工作区](../../DEVELOPMENT_WORKSPACE.md)根目录离线复核。
命令返回成功表示重现拒绝判定，输出应含 `NO_GO`。

```bash
(cd docs/evidence/qwen4-35b-rounding-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-rounding-20261231/verify.py
```

如需重建独立探针，在第一版研究提交的开发目录构建 `q4t` 与
`q4t_text_capture`，把本目录的 `probe.cu.in` 按原字节复制到
`.q4t-work/probe.cu`。下例只编译，运行仍须使用独占驱动。

```bash
b=.q4t-work/dev-build
nvcc -std=c++23 -O3 -arch=sm_110a -ccbin=/usr/bin/g++-14 \
  -Xcompiler=-Wall,-Wextra -Isrc/model -Iinclude .q4t-work/probe.cu \
  "$b/CMakeFiles/q4t_model.dir/src/model/ordered_projection.cu.o" \
  "$b/CMakeFiles/q4t_quant.dir/src/quant/lt_cache.cpp.o" \
  -lcublasLt -o .q4t-work/probe
```

回退资料固定点为引擎 `e0874a24c` 与工具 `8822f54ce`。
主线不引入研究环境开关或计算代码。Flash 及 rev800 停机登记不变。
