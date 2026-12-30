# 35B 普通解码的单行投影与超连接组合

**两项均保留为研究代码。** 第一项只提前重填单行宽投影用的共享缓冲，
1K 和 4K 解码均未过门槛。增加单行超连接调度的组合通过前两档，
44K 的三条整段分别缩短 249、157、188 毫秒，解码中位提高 1.895%，
低于事先规定的 2%。保留[已验收的普通路径](../qwen4-35b-balance-20261231/README.md)。
本轮没有新成绩可用于与 vLLM 或 pico-thor 的正式对比。

## 范围与身份

[单项方案](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232776019)
沿用原始权重布局，保留每组连续 128 字节的协作读取。单行 GDN、QSA、
MoE 门控和普通宽投影共用的 WideDot 在所有线程读完当前槽后，先重填此槽，
再用寄存器中的数据逐通道做 64 次 FP32 乘加。两个共享槽不变，最终写一次
BF16。保留 BF16 KV 和逐步真实 Top-K。多行投影不变。

[组合方案](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232862823)
另取[超连接异步分片](../qwen4-35b-writecheck-20261231/README.md)
和[归一化与激活调度](../qwen4-35b-hc-row-20261231/README.md)
的原生实现。三次独立单项判定继续有效。两项程序的四个宽投影内核指令摘录
一致，每线程寄存器 140～144，栈与本地空间为零。对照
[单项记录](rowlead-instructions.json)和[组合记录](rowmix-instructions.json)。
记录中的序号按反汇编静态位置计算，含分支，不能推导实测访存重叠时间。

| 程序 | 引擎源码 | 合成工作区 | q4t SHA-256 前缀 |
|---|---|---|---|
| 父版 | `9652fd923` | 见[短输入控制](../qwen4-35b-balance-20261231/pilot-balance.json)和[独立 44K 控制](../qwen4-35b-gdn-tiles-20261231/cold-gdnhost.json) | `48b3271a1` |
| [单项](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232793331) | [`1094d2ea6`](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/1094d2ea6c3e97d705f3d1682e08a53f0d16337e) | `79a2a2867` | `b0b6615f2` |
| [组合](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232889170) | [`bbd73e899`](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/bbd73e8998938730b353c0355df6bc4d511028b7) | `e6be15b36` | `9aa1e9bd3` |

Jetson AGX Thor，SM110a，CUDA 13.3、g++ 14、Release，只读 RadixArk
`b5e5f103d`。两项均从引擎 `e04b029d0` 接续，工具 `b29f67d82`。
父版与该引擎主线的 src、include、CMakeLists.txt 和 tools/verify 无差异。
每轮启动均指定 `--no-mtp`。三份启动摘录中请求和实际均为
`mtp=0`，见[单项](pilot-rowlead-modes.json)、
[组合短输入](pilot-rowmix-modes.json)和[组合长输入](cold-rowmix-modes.json)。

## 客户端测量与停损

EvalScope 1.12.0 HTTP，单槽、预填 8192、上下文 208896，每档三条贪心
请求，各 256 输出。1K 三条均无命中，首词列取中位。4K 和 44K 只列首条
未命中的首词，后两条分别恢复 4074 和 45049 个词元。44K 的父版和组合
各自单独启动。解码按每条 255 除以整段与首词的秒数差，再取三条中位。
每档解码中位至少提高 2%，首条和中位整段都要缩短，另核对首词、
缓存、输入输出和资源。用未舍入值判定。

| 测量 | 档位 | 首词秒 | 解码词元/秒 | 解码变化 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|---:|
| 父版 | 1K | 0.987896 | 29.2829 | — | 9.773448 | 9.711409 |
| [单项](pilot-rowlead-result.json) | 1K | 0.987593 | 29.8007 | +1.768% | 9.621468 | 9.555021 |
| [组合](pilot-rowmix-result.json) | 1K | 0.989442 | 30.1431 | +2.938% | 9.525662 | 9.474095 |
| 父版 | 4K | 4.027490 | 28.3935 | — | 13.002607 | 9.277670 |
| 单项 | 4K | 4.018039 | 28.7698 | +1.325% | 12.909865 | 9.167537 |
| 组合 | 4K | 4.014930 | 29.0178 | +2.199% | 12.862068 | 9.104112 |
| 父版 | 44K | 43.604363 | 28.3505 | — | 52.722726 | 10.543773 |
| [组合](cold-rowmix-result.json) | 44K | 43.606417 | 28.8877 | +1.895% | 52.474181 | 10.386359 |

15 条请求的整段均缩短，输入与输出摘要逐条对应。组合的 1K 首词中位增加
1.55 毫秒，4K 与 44K 首条首词分别变化 −12.56 和 +2.05 毫秒。
恢复前缀后，单项 4K 两条首词分别增加 11.64 和 6.34 毫秒，
组合 4K 增加 23.97 和 15.45 毫秒，组合 44K 增加 9.84 和 4.00 毫秒。
这些单次启动样本不足以证明首词无退化。未重复抽样，未进入数值差分、
质量、正式五档或自然文本验收。输出一致仅适用于以上请求。

## 独占、复核与回退

| 阶段 | 秒数与上限 | NVML 查询 |
|---|---:|---:|
| 单项 1K、4K | 118.32 / 520 | 118 |
| 组合 1K、4K | 117.30 / 520 | 117 |
| 组合 44K | 109.12 / 320 | 109 |

每轮只观察到对应服务进程，采样无法排除短于间隔的干扰。三次 CUDA
申请峰值均为 31,455,653,408 字节，与各自对照相同。这是程序申请记账，
整机统一内存还包括其他用量。每次释放 1,289 项启动预留，退出记账清零。

按[独立工作区](../../DEVELOPMENT_WORKSPACE.md)准备包含
[工具 #107](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/107)
的工作区，在其根目录复核。

```bash
(cd docs/evidence/qwen4-35b-row-lead-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-row-lead-20261231/verify.py
```

预期脚本正常退出，依次显示单项 NO_GO、组合短输入 PASS、组合 44K NO_GO。
主线只接收记录与工具版本。研究分支 `codex/35b-row-lead` 保留两个源码提交。
撤回记录时成对恢复引擎 `e04b029d0` 和工具 `b29f67d82`。开发目录按原版
重建，与原实测二进制仅 ELF 的 .strtab 有差异。实测原件留存。Flash、
rev800 停机登记及公开发行包不变，未做长稳。
