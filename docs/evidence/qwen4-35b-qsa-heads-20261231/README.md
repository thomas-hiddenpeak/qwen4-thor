# 35B 八头稀疏注意力的普通推理先导

**六条请求的整段均缩短，未达到采用条件。** 1K、4K 普通解码中位提高
0.78%、1.28%，均低于事先设定的 2%。4K 冷首词增加 2.76 毫秒。
保留[研究提交](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/6fad145f7bd22b78e31f4bfcea9f3b6792cbedbd)，
主线仍使用[上轮已验收的实现](../qwen4-35b-kv-stride-20261231/README.md)。
没有换包、部署或运行长稳。Flash 和 rev800 停机登记不变。

[事前判定](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8246588536) ·
[实测身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8246618160) ·
[复核工具 #163](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/163)

## 为什么改这一段

[严格版 16K 诊断](../qwen4-35b-hc-stage-20261231/profile-strict-current-timing.txt)
前四段的稀疏注意力耗时合计 1,228.144 毫秒。逐词也会走这个内核。
35B 每个 KV 头有 8 个查询头。原有概率乘值矩阵的输出块是 16 个头乘以
8 个维度，后 8 个头是填充行。试验做了两项相互关联的改动。

- 每个线程束负责一个查询头。保留最大值、分母从左到右的 FP32 次序，
  每个位置独立算指数。分母使用未舍入概率，乘值使用 BF16 概率。
  从线程块同步改为线程束内交接，减少两次线程块同步。
- 计算转置后的乘积，每块覆盖 16 个维度乘以 8 个有效头。维持 16 个位置
  的归约次序，使用现有 BF16 矩阵指令。每个 KV 头的 2,048 个输出坐标
  正好覆盖一次。归一化后仍先舍入到 BF16，再做门控和最终舍入。

该改动不涉及 QK 的点积、有序投影、选择列表及其顺序和重复项、
BF16 KV、真实 Top-K、模型存储或前缀策略。坐标枚举不能证明设备上的
矩阵结果逐位等价。先导止步后没有开展直接算子差分或模型精度验收。

## HTTP 比较

Jetson AGX Thor，SM110a，CUDA 13.3，g++ 14，Release，EvalScope 1.12.0。
只读 RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53`。
单槽、预填上限 8192、长度上限 208896。两版均显式指定 `--no-mtp`，
[原始对照](../qwen4-35b-kv-stride-20261231/pilot-kvstride-modes.json)
和[研究程序](pilot-qsaheads-modes.json)请求与生效模式均为 `mtp=0`，
没有使用其他投机。

候选首先执行流式 HTTP。[对照](../qwen4-35b-kv-stride-20261231/pilot-kvstride.json)
与[研究版](pilot-qsaheads.json)的六对提示、输出摘要和缓存路径逐一相同。
1K 实际输入 1006，三条均无缓存，首词取中位。4K 实际输入 4075，
第一条未命中，后两条恢复 4074 个词元，冷首词只取第一条。
每次生成 256 个词元，普通解码取每条的 255 除以整段减首词秒数，
再逐档取中位。整段中位包含恢复请求。

| 档位 | 程序 | 冷首词秒 | 解码中位 词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 对照 | 0.946303 | 32.8947 | 8.787447 | 8.697483 |
| 1K | 研究版 | 0.945995 | 33.1523 | 8.716142 | 8.639080 |
| 4K | 对照 | 3.792240 | 31.6230 | 11.873488 | 8.300996 |
| 4K | 研究版 | 3.795003 | 32.0279 | 11.795106 | 8.210094 |

每档要求普通解码中位至少提升 2%、冷首词不增加、首条整段和整段中位
均缩短。[逐项结果](pilot-qsaheads-result.json)显示整段各缩短
44.94～109.74 毫秒，1K 首词中位缩短 0.31 毫秒。4K 保存耗时从
119.473 变为 116.990 毫秒，整条冷首词仍增加 2.76 毫秒。
使用历史对照且每档只有三条，不足以证明微小变化的成因或统计显著性。
未追加长档、质量、五档或跨参考测试，未计入主线收益。

[独占租约](pilot-qsaheads-lease.json)在 520 秒预算内用时 112.22 秒。
112 次监控查询覆盖 HTTP 窗口，子进程与守卫正常退出。轮询无法排除短于
采样间隔的干扰。两版进程 CUDA 申请峰值均为 31,455,653,408 字节，
1,289 项启动预留均释放。此值不涵盖整机内存。

## 静态检查

HTTP 完成后用 cuobjdump 提取稀疏注意力的三种特化。下表统计
[原版](kvstride-code.json)与[研究版](qsaheads-code.json)的八头静态指令。

| 程序 | 指令总数 | HMMA | BAR.SYNC | 每线程寄存器 | 每块共享区字节 |
|---|---:|---:|---:|---:|---:|
| 对照 | 1708 | 20 | 7 | 40 | 49488 |
| 研究版 | 1656 | 18 | 5 | 48 | 48976 |

两版都没有栈或局部内存。Flash 十二头的普通及并行 softmax 两个
特化分别有 2267 和 2097 条指令，对应指令序列的 SHA-256 和资源报告相同。
未启动 Flash。指令数量和寄存器使用的变化不能推导具体运行周期。

## 身份与复核

| 身份 | 对照 | 研究版 |
|---|---|---|
| 引擎 | `c28b7c890cb05165d68af79f376fa8be10b3450f` | `6fad145f7bd22b78e31f4bfcea9f3b6792cbedbd` |
| 工作区 | `9a8bc55415f7993db083fb53d0ff6e45d406b520` | `f3a7265dab47a7d093b134adc7f7ca3fa9f69f6f` |
| 程序 SHA-256 | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` | `4d54dc781d9471a1758a4f5b01409cf19612c8917d8067d3e5e7015833526fc6` |

研究分支 `codex/35b-qsa-heads` 基于 `c4308298de1dd277089e442928ae96bac4d811ae`，
实测工具 `efbe05f2c6415e0d4ac3491b7209c948ba3df610`。实测对照与研究起点的
运行时差异仅涉及可选 KV 读回流分配失败处理和协议标识，未达到
2 GiB KV 分段保存条件。两者的稀疏注意力源码相同。
构建缓存 SHA-256 为 `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e`。
退回主线重建的程序 `e5459ac3…` 与试验前保留的 `af220ff8…` 仅在
ELF 字符串表的一个 NVCC 临时文件名上不同。

在含[工具 #164](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/164)
的[配套工作区](../../DEVELOPMENT_WORKSPACE.md)执行以下离线核对。

```bash
(cd docs/evidence/qwen4-35b-qsa-heads-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-qsa-heads-20261231/verify.py
```

输出 `no adoption` 表示复算确认停止。持有历史提交时可加
`--check-sources ENGINE_ROOT`，持有原始程序及 CUDA 工具时可加
`--inspect CONTROL CANDIDATE`。均无需启动模型。公开摘录替换了本机私有路径。
[回执](change-validation.json)列出输入和证据。撤回本轮记录及工具更新时，
配对使用研究起点 `c4308298d` 和工具 `efbe05f2c`。
