# 35B 关闭投机的 GDN 预填求和试验

**未通过首个 44K 先导。** 三条输出与对照一致，普通解码中位提高
5.83%，整段中位缩短 4.35%。但首条首词慢 3.770 秒，整段慢
3.152 秒。两项独立保护均未通过。主线继续使用
[普通推理基线](../qwen4-35b-balance-20261231/README.md)。
不以早期 MTP 结果折算速度，未达到同机 vLLM 的目标。

## 试验范围

[事前条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8236734483)
要求首条首词至少缩短 1%，首条整段和整段中位均缩短，普通解码中位
提高至少 2%。[预填层计时](../qwen4-35b-gdn-sector-20261231/README.md)
显示 16K 的 GDN 状态阶段约 1.728 秒。我们保留
[上轮单行与词表组合](../qwen4-35b-ordered-stages-20261231/README.md)，
沿用严格主线的共享缓存，试验减少长预填的重复求和。

[研究改动](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/b09e735c029332803d5cf851db9d17fd333e4074)
在 35B 单槽预填中验证八列寄存器扫描的改动。每个线程在四个通道内依次计算乘加。
线程束按距离 16、8、4、2、1 配对。前三步每对线程各自只保留一半
列的和，后两步在四个线程内完成每列求和。状态更新需要分发结果，
输出则每列仅写一次。没有改变单词元时的递推。保留原生计算、
BF16 KV 和逐步真实 Top-K。尚未进入直接数值差分，不能从 HTTP 摘要
推断所有输入的位级等价。

## 独立 44K 结果

Jetson AGX Thor，RadixArk b5e5f103d，EvalScope 单槽、预填 8192、
上限 208896，贪心输出 256。退出时释放 1289 项，CUDA 申请峰值
31455653408 字节，与对照一致。一次[独占](cold-gdnfold-lease.json)
112.19 秒，112 次 NVML 采样正常。启动命令传入 `--no-mtp`，
[请求与生效能力](cold-gdnfold-modes.json)均为 `mtp=0`。

| 45050 输入 | [严格对照](../qwen4-35b-gdn-tiles-20261231/cold-gdnhost.json) | [候选](cold-gdnfold.json) |
|---|---:|---:|
| 首条首词 s | 43.604363 | 47.374651 |
| 首条整段 s | 52.722726 | 55.874840 |
| 第二条首词 s | 1.549237 | 1.586027 |
| 第三条首词 s | 1.548785 | 1.568408 |
| 解码中位 词元/s | 28.3505 | 30.0021 |
| 整段中位 s | 10.543773 | 10.085431 |
| 首条保存 ms | 1002.367 | 5499.615 |
| 首条首词前其余时间 ms | 42601.996 | 41875.036 |

两次恢复各命中 45049 个词元。首条的保存多用 4497.248 毫秒，
首词前的其余时间少用 726.960 毫秒，首词之后少用 618.174 毫秒。
与[同样单行和词表的旧候选](../qwen4-35b-ordered-stages-20261231/cold-rowhead.json)
相比，运行时源只差 `src/model/linear_attention.cu`，首词前除保存外的时间
从 42612.812 变为 41875.036 毫秒。这里包含主机、模型运行及客户端等待。
只有一次冷请求，不能据此认定具体算子的加速幅度，也不能把差额直接归因于
磁盘空间。完整客户端首词与整段进入[判定](cold-gdnfold-result.json)。
未追加 1K、4K、数值、质量、完整五档或新自然请求。

## 复核、保留与回退

[实测身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8236771966)
以引擎 `b09e735c029332803d5cf851db9d17fd333e4074`、工具
`cbf04fe3ca1dc396d6f016ad3a1774e5ffca1a73` 组合工作区
`2f31fdcf190c82df8192d08dd813b1146dbdc5fb` 为准，程序
`647c0f2ef2aea5cb7eee2bc01ddfe5c811fa2e6aeb9899c4eed784aa7bbd424e`。
候选留在 `codex/35b-gdn-reduce`。严格版开发程序已重建，与原实测
基线程序逐字节比较仅 ELF 的 `.strtab` 符号字符串表不同。没有另计成绩，
没有改变已登记的 Flash 主备包，rev800 保持 STOPPED。

合入后的[独立工作区](../../DEVELOPMENT_WORKSPACE.md)使用
[工具 #119](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/119)。以下离线核对复现两项停止原因。

```bash
cd docs/evidence/qwen4-35b-gdn-reduce-20261231
sha256sum --quiet -c SHA256SUMS
python3 -IB verify.py
```

继续以同机、相同自然输入下的普通首词、普通解码和整段速度为目标。
下一步要在保留冷首词保护的同时辨别写入波动和普通预填的实际变化。
