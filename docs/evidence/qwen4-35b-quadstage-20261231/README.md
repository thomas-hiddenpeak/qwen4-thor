# 35B 有序预填的四行输入试验

**两版均在第一轮 HTTP 先导停止。** 关闭 MTP 时，寄存器预读版和异步版
都没有达到两档首词至少缩短 5% 的要求。继续使用
[已验收的普通推理](../qwen4-35b-prefix-burst-20261231/README.md)。
[引擎 #1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
仍开放。没有换包、部署、启动 Flash 或改变 rev800 的 STOPPED 意图。

## 试验范围

[以往 16K 分段](../qwen4-35b-ordered-stages-20261231/README.md)中，
GDN、全注意力与超连接投影合占预填层计时的 61.70%。这次只改
`src/model/ordered_projection.cu` 中的多行宽投影。入口条件为输入至少
128 行、输出宽度至少 256 且是 128 的倍数、输入宽度是 32 的倍数。
仍然用 256 线程处理 128 × 128 块，按输入通道递增顺序做 FP32 乘加，
最后转为 BF16。单行计算、BF16 KV、逐步真实 Top-K、前缀策略均不变。

对照中，每个线程分别处理两行输入和两行权重，展开后逐值写入共享区。
两版候选将线程分为两半，分别处理输入和权重。每个线程负责相邻四行的
同一组八个通道，一次写入四个 FP32 值。尾部无效行借用块首行，只写回
有效输出。A 直接预读到寄存器。按[预定条件](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8239701230)，
在看到 A 的 HTTP 和编译结果后，[B 恢复异步 BF16 搬运](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8239784788)，
仍由提交搬运的线程读取中转值。

## 构建身份

Thor SM110a、CUDA 13.3，Release，同一份只读 RadixArk `b5e5f103d`。
引擎主线 `eb55e6653f6a9877b675284da26f6191baaf517d`，
实测候选所用工具 `2557d877f64d6b1ebeb55982c091d38f3314cbb2`，
构建缓存 SHA-256 `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e`。

| 程序 | 源码 | 组合工作区 | 程序 SHA-256 |
|---|---|---|---|
| 对照 | [66a04789c](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/66a04789c0442a8994dd20195a5697b114c0dcff) | `cd3e9b079b010fd3e7ce7c52dabf3297953ac568` | `b9eb38ab3fb98c62b04801d199b4ff1e1d41dce06ed827bfc18f0da3e9ef6e64` |
| A | [db859935a](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/db859935a8a4c941200875e734f341d61e11ea55) | `7bddb84c30359aeb1c8ebf469c4292575a1bdfe9` | `4968de889c0345b783e950cf87c0e1114c122624acf5d362c10a2d6baa64c861` |
| B | [b8e1cf3b4](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/b8e1cf3b48b06d72ba1342f62c780ecdb165a461) | `cb3393af256ed8f107f12f26caeb3cb7087e1fe1` | `3975b7e0d462b0a66219b1e62aaf47a5c0f9a93f31fd52d710aefbeba7c4bbe5` |

复用[原先导实测](../qwen4-35b-prefix-burst-20261231/pilot-burst.json)。
[程序对账](../qwen4-35b-prefix-burst-20261231/README.md#独立语音工具的链接复核)
保留了程序身份的差异。主线程序 `9866c3d8…` 和实测对照的推理代码相同。
本次试验后从主线重新构建开发程序 `9724f5f7…`，与试验前 `9866c3d8…`
只有 `.strtab` 中七个 NVCC 临时文件名变化。研究提交留在
`codex/35b-quadstage`，不合入主线。

## 逐项裁决

每个候选独占限时 520 秒，先进行 EvalScope HTTP。服务使用单槽、
`--no-mtp`、预填上限 8192 和长度上限 208896。启动请求和实际能力
都为 `mtp=0`。两档每档三条，各输出 256 个词元。1K 实际输入 1006，
三次均未使用前缀，首词取中位。4K 实际输入 4075，只有第一条未命中，
其余两条恢复 4074 个词元，首词只计第一条。两档均要求首词至少缩短
5%、普通解码中位不下降、首条整段和整段中位都缩短。整段中位包含
恢复命中。所有值取客户端记录。

| 档位 | 程序 | 首词 s | 首词增幅 | 解码中位 词元/s | 首条整段 s | 整段中位 s |
|---|---|---:|---:|---:|---:|---:|
| 1K | 对照 | 0.950847 | — | 31.2421 | 9.187916 | 9.119774 |
| 1K | [A](pilot-regquad.json) | 1.047207 | 10.13% | 31.2306 | 9.293938 | 9.212263 |
| 1K | [B](pilot-asyncquad.json) | 0.962180 | 1.19% | 31.2501 | 9.197754 | 9.133746 |
| 4K | 对照 | 3.840469 | — | 30.1226 | 12.351532 | 8.698847 |
| 4K | [A](pilot-regquad-result.json) | 4.100679 | 6.78% | 30.1744 | 12.602340 | 8.705413 |
| 4K | [B](pilot-asyncquad-result.json) | 3.881583 | 1.07% | 30.1395 | 12.399860 | 8.706535 |

两版都未通过首词和两项整段保护，A 在 1K 的解码中位也下降了 0.04%。
每版只有一次启动，微小差值不能证明跨启动趋势。4K 保存分别用时
110.994、109.035、108.524 毫秒，保存变短没有带来首词收益。
两版共 12 条输入、输出均与对照逐条相符。三版进程 CUDA 申请峰值均为
31,455,653,408 字节，口径不含进程外或文件页缓存。预留均释放 1,289 项。
[A 租约](pilot-regquad-lease.json) 114.46 秒，[B 租约](pilot-asyncquad-lease.json)
114.36 秒，各有 114 次 NVML 采样，互不重叠，正常退出。轮询无法排除
两个采样点之间的短时干扰。

## 静态指令复核

在各自 HTTP 完成后，从保留的程序提取 `ProjectTile` 的两种写回版本。
下表为对齐写回。共享区计编译器报告的每块总字节，含显式区外的 1024
字节。指令数是静态数量，无法反推出实际执行周期、访存等待或吞吐。

| 程序 | 指令 | 寄存器/线程 | 共享区 B | STS | STS.128 | LDGSTS.E.BYPASS.128 | LDG.E.128.CONSTANT |
|---|---:|---:|---:|---:|---:|---:|---:|
| [对照](burst-code.json) | 960 | 127 | 50176 | 32 | 0 | 8 | 0 |
| [A](regquad-code.json) | 955 | 127 | 33792 | 0 | 8 | 0 | 8 |
| [B](asyncquad-code.json) | 920 | 123 | 50176 | 0 | 8 | 8 | 0 |

六个内核均含 512 条静态 FFMA，栈与局部内存为零。对齐时 16 条
`STG.E.64`，回退时 64 条 `STG.E.U16`。B 减少了共享区写指令并保留
异步搬运，但端到端没有收益。不能仅凭静态报告认定慢在哪个硬件单元。
先导未通过，未开展 44K、专项 GPU 数值、质量、五档或新一轮自然文本验收。
不把先导输出相同计为完整精度通过，不与自然文本参考速度直接换算。

## 复核入口

按[独立工作区](../../DEVELOPMENT_WORKSPACE.md)准备含
[工具 #127](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/127)
的配套目录，在目录根执行以下离线命令。

```bash
(cd docs/evidence/qwen4-35b-quadstage-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-quadstage-20261231/verify.py
```

拥有上述提交时，可追加 `--check-sources ENGINE_ROOT`。
本机另有三个原始程序时可追加 `--programs DIRECTORY`，使用 `cuobjdump`
核对 `DIRECTORY/{burst,regquad,asyncquad}-program/q4t`。不需要 GPU 租约或
模型。回到上个工作区可用上方引擎主线和实测候选所用工具提交。
