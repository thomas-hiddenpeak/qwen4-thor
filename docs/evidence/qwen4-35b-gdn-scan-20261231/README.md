# 35B 无投机 GDN 递推与可逆存储

4K 通过了[独立的先导条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8240663844)，
**1K 首词中位仍增加 11.50 毫秒，组合在此停止**。两档普通解码中位
分别提高 5.12% 和 3.85%，六条请求整段均缩短。保留原版。未进行
44K、独立数值、检索、完整五档或自然文本复测。设备和公开版本未变。

## 改动与对照

复用[普通推理严格版 HTTP](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)。
[前一研究版](../qwen4-35b-gdn-store-20261231/README.md)已在 30 层的
输入、门控和输出投影试用指数差值存储，单步读取时还原，预填先写到
工作区。其冷首词两档都未达标。[此次研究提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/da5e310f74c3f3f610efb36928b0a2114aa29b64)
与该版的推理源码只在 `linear_attention.cu` 有差异。对至少 128 行的
35B 专用递推，预先取下一行的 Q、K、V 与门值。线程束中每四个线程
保留同一列的点积，在原广播源先做乘加和单独舍入的乘法，再分发该列的
修正值。状态仍按词元依次更新。保持原 FP32 点积顺序、BF16 KV、
完整词表与实际逐步 Top-K。未改变注意力选择或前缀策略。

Jetson AGX Thor、SM110a、CUDA 13.3、Release、RadixArk `b5e5f103d`
只读。EvalScope 1.12.0 单槽流式 HTTP，预填上限 8192，长度上限 208896。
两端显式 `--no-mtp`，启动请求和实际能力均为 `mtp=0`。每档三条，
1K 实际 1006 词元、4K 实际 4075 词元，各输出 256 个词元。
[实测](pilot-gdnscan.json)与严格版逐条输入输出摘要、前缀路径一致。

| 指标 | 1K 严格版 → 组合 | 4K 严格版 → 组合 |
|---|---:|---:|
| 未命中首词 s | 0.950847 → 0.962346 | 3.840469 → 3.823214 |
| 普通解码中位 词元/s | 31.2421 → 32.8412 | 30.1226 → 31.2826 |
| 首条整段 s | 9.187916 → 8.807629 | 12.351532 → 11.973784 |
| 整段中位 s | 9.119774 → 8.734874 | 8.698847 → 8.395375 |
| 三条整段差 ms | −380.29 / −384.90 / −386.46 | −377.75 / −303.47 / −310.73 |

1K 首词按三条中位，逐条增加 17.13、11.50、12.95 毫秒。4K 首词取
首次未命中，缩短 17.25 毫秒，其中保存 4074 个词元的时间由 110.994 增至
123.234 毫秒。后两条恢复同一前缀，首词分别变动 −4.68、+3.18 毫秒。
解码只计首词后 255 步。按[未舍入值](pilot-gdnscan-result.json)，
解码至少提高 2%、首条整段和整段中位均缩短，两档都符合。
1K 未满足首词不增加这一项。未用 4K 收益冲抵该差值。

与[前一研究版的同类测量](../qwen4-35b-gdn-store-20261231/pilot-gdnstore.json)
相比，1K 首词中位只少 1.55 毫秒，4K 冷首词少 40.58 毫秒。各版只有一次
启动，未插入分段计时，不能将差异全部归于递推内核。4K 解码中位也低于
前一研究版的 31.4695。后续优先研究如何免去多行投影前的独立还原，避免
每次经过 30 层时先读约 1.54 GB 并写出约 2.01 GB 的逻辑工作量。
不从这些短档外推已达到同机无投机 vLLM 或其他参考系统的速度。

## 离线复核

[静态指令](scan.json)对 CUDA 13.3 的 `cuobjdump` 输出提取
`Gdn35PrefillScan` 唯一循环的回跳范围。父版和前一存储版的循环指令
文本摘要相同。组合的 FFMA、FMUL 各减少七条，但 PRMT 从 8 增至 18，
MOV 从 4 增至 8。计入所有变化，循环从 267 条变为 268 条。
静态数目包含带执行条件的指令，无法从中推算实测延迟或证明数值等价。

[独占租约](pilot-gdnscan-lease.json)限时 520 秒，实际 111.24 秒，
111 次 NVML 采样，正常退出。轮询无法排除间隔内的短时干扰。
CUDA 申请峰值与严格版相同，均为 31,455,653,408 字节。全部 1,289 项
预留已释放。未测整机物理峰值。已恢复开发构建，重建的 `e39c8dda…`
与原 `267fc0eb…` 仅在 `.strtab` 有六处 NVCC 临时文件名不同。
未启动 Flash，rev800 保持 STOPPED。

| 项目 | 身份 |
|---|---|
| 引擎父提交 | `33a57d851a3a682da5cd452dfb708f3b958d6431` |
| 先导工具 | `f66711397d27b2f2af882129e561a4220c2e1822` |
| [严格版 HTTP 程序](../qwen4-35b-prefix-burst-20261231/README.md) SHA-256 | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` |
| 研究分支 | `codex/35b-gdn-scan`，提交 `da5e310f74c3f3f610efb36928b0a2114aa29b64` |
| 研究工作区 | `5c3fa55ad370227ef031714fdc77a129951158db` |
| 程序 SHA-256 | `da3565429604d3cb6aa3f1530c7be6ef2cf9a149aafa3442ba1621f20ea04e1c` |
| 构建缓存 SHA-256 | `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e` |

回到试验前的研发环境可配套使用上表的父提交与先导工具。
按[开发工作区](../../DEVELOPMENT_WORKSPACE.md)准备含
[工具 #133](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/133) 的配套目录。
本地有两个研究提交可追加 `--check-sources ENGINE_ROOT`。
有三个保留程序和 CUDA 13.3 的 `cuobjdump` 时可追加 `--programs DIR`，
其中包含 `gdn-scan-parent/q4t`、`gdnstore-program/q4t`、`gdnscan-program/q4t`。

```bash
(cd docs/evidence/qwen4-35b-gdn-scan-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-gdn-scan-20261231/verify.py
```
