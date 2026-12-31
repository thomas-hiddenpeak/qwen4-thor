# 35B 单词元归一化与 4K 冷首词

**先导未通过。** 在不使用 MTP 或其他投机的普通解码中，1K、4K 解码中位
分别提高 6.58%、6.72%。六条里五条整段缩短，4K 首条的首词慢 559.897 毫秒，
整段慢 17.688 毫秒。按[事前条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8248702868)
停止，保留独立研究版。主线继续使用[已验收的普通路径](../qwen4-35b-kv-stride-20261231/README.md)。
未测这版的 44K、全模型数值、任务质量、五档或参考速度。未部署，Flash、rev800
停机登记及公开程序均不变。

## 试验与身份

[问题 #1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)的
[时间线分析](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8248673606)
显示，原程序后 225 个单词元步骤的两种 `NormRow35` 合计约 1.158 毫秒/步。
本次沿用[临时区复用与多行展开研究](../qwen4-35b-row-scratch-20261231/README.md)
的 `3b7e3e362`，保留它的 44K 失败。相对此研究版，运行源码仅改
`src/model/hyperconnection.cu`，单词元归一化提前读取每线程的 16 个权重，
合并分支只读一次门值。残差舍入到 BF16 后参与原顺序的 FP32 平方和，
归约后才写回同一份残差和归一化结果。未加入新的指针互斥假设。
保持原分段与归约顺序、BF16 KV、逐步真实 Top-K、完整词表和前缀策略。

| 实测身份 | 对照 | [研究版](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/52b1fb52315f173b314fc4bddf65985c278a4ab8) |
|---|---|---|
| 引擎 | `c28b7c890cb05165d68af79f376fa8be10b3450f` | `52b1fb52315f173b314fc4bddf65985c278a4ab8` |
| 组合工作区 | `9a8bc55415f7993db083fb53d0ff6e45d406b520` | `ce23dfc9c082210d1fa8247bc6e1f314d14b7654` |
| 程序 SHA-256 | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` | `d07d9047f5bba9b0e9516d0ab84ac8fdec625813b10208247b0b1d1b1080e7d4` |

[启动前记录](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8248738889)
固定了研究版。起点为引擎 `c2a7fb7c2` 和工具 `a7cf88cf7`。
起点相对对照的运行时差异限于可选 KV 读回流申请失败处理及协议身份。
短档未达到 2 GiB 分段写入条件。

## 客户端实测

Jetson AGX Thor SM110a、CUDA 13.3、g++ 14、Release、只读 RadixArk
`b5e5f103d`。首项为 EvalScope 流式 HTTP。单槽，预填上限 8192，
长度上限 208896，两端显式 `--no-mtp`，[请求与生效值](pilot-normread-modes.json)
均为 `mtp=0`。逐条核对[对照](../qwen4-35b-kv-stride-20261231/pilot-kvstride.json)
和[研究版](pilot-normread.json)的提示、完整输出、终态和缓存路径。每档三条，
每条输出 256 词元，解码按 255 除以整段与首词的秒差。1K 输入 1006，
三条均未命中，首词取中位。4K 输入 4075，首词取第一条，后两条恢复
4074 词元，整段中位包含缓存命中。

| 档位 | 程序 | 首词秒 | 解码中位 词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 对照 | 0.946303 | 32.8947 | 8.787447 | 8.697483 |
| 1K | 研究 | 0.932050 | 35.0599 | 8.285950 | 8.217753 |
| 4K | 对照 | 3.792240 | 31.6230 | 11.873488 | 8.300996 |
| 4K | 研究 | 4.352137 | 33.7489 | 11.891176 | 7.810559 |

[逐项复算](pilot-normread-result.json)要求各档解码中位至少提高 2%、未命中
首词不增加、首条和中位整段均缩短、六条整段分别缩短。4K 冷请求违反三项，
判定用未舍入值。和[此前组合](../qwen4-35b-row-scratch-20261231/pilot-rowunroll.json)
单独比较，解码中位再高 2.38% 和 2.25%。各版本各一次启动，
无法据此确定归一化一项的独立收益。

## 前缀与资源

4K 首条的共享保存从 119.473 增至 715.759 毫秒，均计费 161,091,584 字节。
额外的 596.286 毫秒是排查重点。此次没有分段插桩，无法从总时间区分
读回、校验、工作进程调度和实际写入等待，也不能将保存时间从首词中扣除。

另查同一批提示的历史记录，均关闭 MTP，输入输出与终态一致。六次此前的保存
用时分别为对照 119.473、[通道分块](../qwen4-35b-channel-slab-20261231/pilot-slab.json)
110.864、[QSA](../qwen4-35b-qsa-heads-20261231/pilot-qsaheads.json) 116.990、
[独立临时区](../qwen4-35b-row-scratch-20261231/pilot-rowowned.json) 120.542、
此前组合 116.635、[8×16](../qwen4-35b-rect-tile-20261231/pilot-rect.json) 125.589 毫秒。
其中通道分块的磁盘计费少 4096 字节。这是跨程序的线索，不能替代本次对照。

[独占租约](pilot-normread-lease.json)限时 520 秒，实用 110.165 秒。
110 次 NVML 查询均完成，未观察到竞争，短于采样间隔的干扰仍可能漏检。
CUDA 申请峰值从 31,455,653,408 降至 31,448,666,400 字节，1289 项预留均释放。
这组数值只计程序申请。HTTP 后比对[对照](kvstride-memory.json)与
[候选](normread-memory.json)的静态指令，合并分支第一次写回前的全局加载
从 3/64 变为 49/49，另一分支从 17/32 变为 32/32。每线程寄存器分别从
40、39 增至 64、48，栈与局部内存为零。静态排序不能证明调用耗时或数值一致。

## 离线复核

从[配套工作区](../../DEVELOPMENT_WORKSPACE.md)根执行
`python3 -IB docs/evidence/qwen4-35b-norm-read-20261231/verify.py`。
[工具 #174](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/174)
固定八份记录和原对照，复算解码、冷首词、整段、资源和未通过原因。
附加 `--check-sources ENGINE_ROOT` 核对含研究提交的仓库，附加
`--inspect CONTROL CANDIDATE` 用 cuobjdump 核对原程序。
回退证据及工具固定版本可恢复上述起点。运行时无需回退。
