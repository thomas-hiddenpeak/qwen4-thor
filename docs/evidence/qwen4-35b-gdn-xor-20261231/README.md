# 35B 普通推理的 GDN 列映射与递推

**1K 未通过，4K 达标，保留原实现。** [冻结条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8243140019)
要求两档各自通过。与[严格版](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)
相比，六条请求的整段都缩短，普通解码中位提高 4.94% 和 3.99%。
1K 首词中位增加 8.77 毫秒，在 HTTP 先导停止。没有追加 44K、设备数值、
检索、完整五档或自然文本对照。没有部署。

## 真实 HTTP

Jetson AGX Thor SM110a，CUDA 13.3，Release，RadixArk `b5e5f103d`
只读。两端均为 EvalScope 1.12.0，单槽流式请求，预填上限 8192，
长度上限 208896。启动命令均有 `--no-mtp`，核对
[原版](../qwen4-35b-prefix-burst-20261231/pilot-burst-modes.json)
与[研究版](pilot-gdnxor-modes.json)的请求和实际模式均为 `mtp=0`。
无其他投机，未启用 Tensor Core 重排试验。每步保留真实 Top-K、
BF16 KV 和完整词表。普通解码按首词后 255 步计。

| 指标 | 1K 严格版 → 研究版 | 4K 严格版 → 研究版 |
|---|---:|---:|
| 未命中首词 s | 0.950847 → 0.959622 | 3.840469 → 3.799851 |
| 普通解码中位 词元/s | 31.2421 → 32.7853 | 30.1226 → 31.3241 |
| 首条整段 s | 9.187916 → 8.828102 | 12.351532 → 11.955442 |
| 整段中位 s | 9.119774 → 8.737491 | 8.698847 → 8.385745 |
| 三条整段差 ms | −359.81 / −382.28 / −389.31 | −396.09 / −313.10 / −387.10 |

[六条实测](pilot-gdnxor.json)的输入、完整输出摘要和缓存路径与对照逐条一致。
每条输出 256 词元。1K 实际输入 1006，三条均未命中，首词分别增加
13.08、8.77、10.23 毫秒。4K 输入 4075，首次未命中首词少用
40.62 毫秒，保存 4074 词元耗时从 110.994 增至 114.059 毫秒。
两次恢复的首词分别多用 5.04、13.85 毫秒。按[原始精度](pilot-gdnxor-result.json)
比较 1K 首词中位和 4K 首次未命中首词，后两条恢复不参与冷首词判断。
解码中位至少提高 2%、首条整段和整段中位均缩短，两档都达到这三项。

## 顺序核对

[研究版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/eb8f81b464936d109b84f56dbf0441953f108c22)
与[递推预读版](../qwen4-35b-gdn-scan-20261231/README.md)的推理代码
仅 `src/model/linear_attention.cu` 不同。沿用 30 层 GDN 投影的可逆格式，
单步边读边还原，多行先展开。矩阵逻辑存储由 2,013,265,920 降为
1,537,645,568 字节。只改 35B 至少 128 行的专用递推，保留逐词元状态更新。

- 线程 L 的槽 j 对应逻辑列 `j XOR (L >> 2)`。状态边界以 `L >> 3`
  置换四对的索引，根据第 2 位交换对内两个元素，写回时取逆。
- 归并距离 16、8、4 时，该列在伙伴线程的槽分别为 j 加 4、2、1。
  当前线程的部分和仍是第一个加数。距离 2、1 时双方都使用槽零。
  各列从原先的第 `4 * 列号` 个线程广播修正量。
- 配套回放器用有序表达式树枚举 32 个线程、8 列、5 轮归并，
  比较每个保留的部分和、修正源和状态映射。反例覆盖错误的列、
  交换加数与错误的源线程。这是对映射的离线检查，不能替代实际设备数值差分。

[反汇编](scan.json)只统计 `Gdn35PrefillScan` 唯一回边以内的指令。
严格版 267 条，预读版 268 条，本轮 242 条。相对预读版，
FSEL 从 28 降至 0，FFMA、FMUL、FADD 仍为 97、33、18 条，
两类 SHFL 仍为 18 和 8 条。边界置换在循环外，循环缩短不能直接推断
内核净耗时，更不能将解码收益归给只在预填执行的改动。

[此前四轮](../qwen4-35b-gdn-mix-20261231/README.md)与本轮共用严格版
先导对照，每版只启动一次。五轮都出现 1K 首词开销，不能用毫秒级的
差异给这几版排序。下一步先分离预填和单步的成本，优先处理主线
[多行投影](../qwen4-35b-hc-stage-20261231/README.md)。
仍以普通推理对齐参考系统，不能将本轮收益叠加到已通过的自然文本速度。

## 资源和复核

[租约](pilot-gdnxor-lease.json)限时 520 秒，实际 112.16 秒，
112 次 NVML 采样未发现干扰，无法排除采样间隔内的短时竞争。
两端 CUDA 申请峰值均为 31,455,653,408 字节，1,289 项启动预留全部释放。
没有测量整机统一内存峰值。恢复开发构建后，`4844dd49…` 相对试验前的
`626dc7b8…` 仅在 `.strtab` 有六个 NVCC 临时文件名不同。
未启动 Flash，设备 rev800 保持 STOPPED。

| 项目 | [冻结身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8243200343) |
|---|---|
| 引擎父提交 | `535a3366850f7933df80de7fd0e2cb4b0a2c3114` |
| 先导工具 | `211168bfe5bb0d31447f92d501da16086911c394` |
| 严格版先导程序 SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` |
| 研究分支 | `codex/35b-gdn-xor`，提交 `eb8f81b464936d109b84f56dbf0441953f108c22` |
| 研究工作区 | `f6743ca9dc4e1f4837dbd9e99f55b5cb96b9b8c7` |
| 先导程序 SHA-256 | `21200d4ccd146db6e72fe52ba3058abb5468d6df8a8a04a1d1d9621454bf6985` |
| 构建缓存 SHA-256 | `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e` |

按[开发工作区](../../DEVELOPMENT_WORKSPACE.md)准备包含
[工具 #147](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/147)
的配套目录。保留各研究提交时可追加 `--check-sources ENGINE_ROOT`。
有 CUDA 13.3 的 `cuobjdump` 和 `burst-program/q4t`、`gdnscan-program/q4t`、
`gdnxor-program/q4t` 时，可加 `--programs DIR` 指定三个子目录的共同父目录。

```bash
(cd docs/evidence/qwen4-35b-gdn-xor-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-gdn-xor-20261231/verify.py
```
