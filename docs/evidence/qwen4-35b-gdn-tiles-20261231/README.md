# 无投机 GDN 预填的 44K 先导

[引擎 #1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
与[工具 #102](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/102)。
三项均停止。解码中位提高了 3.31%～3.70%，但没有一项让第一次未命中前缀的
请求更快结束。主线保留[已通过的有序普通推理](../qwen4-35b-balance-20261231/README.md)。

## 为什么单独做 44K 对照

[前一轮异步版](../qwen4-35b-gdn-layout-20261231/README.md)通过短档，
到五档才发现 44K、200K 首条整段变慢。这次把 44K 放到最前。
原五档每档启动一次 EvalScope，显式指定长度的先导每条启动一次客户端。
本次复用完全相同的父版程序，补测一次相同客户端生命周期下的 44K。
原五档只用来核对请求、输出、缓存和配置，不替换实测对照。

Thor SM110a，CUDA 13.3，g++ 14，Release，只读 RadixArk `b5e5f103d`。
单流，预填 8192，上下文 208896，目标长度 45056，实际输入 45050，
每条输出 256 词元。EvalScope 1.12.0 流式 HTTP，贪心，显式 `--no-mtp`。
每次核对请求与实际能力两行 `mtp=0`。不运行草稿模型，保留 BF16 KV、
逐步真实 Top-K 和逐通道有序 FP32 乘加，最终写回 BF16。

每个版本启动一次，发三条同输入请求。首条未命中，保存 45049 词元的
共享快照，后两条恢复同一前缀。冷输入仅表示前缀未命中，不表示文件页
缓存或整个设备冷启动。四版十二条的输入、输出摘要一致。
按[预先登记的门槛](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8231761652)，
普通解码中位至少提高 2%，首条整段和整段中位都要缩短，另保护首词、
缓存路径和资源。任一未达标即停止，未追加 1K、4K、数值、质量、五档或
自然输入验收。此次未重新测量参考服务，也没有新的跨参考达标结论。

## 从输入到最后一个词元

| 实现 | 首条首词 s | 首条整段 s | 首条整段增量 s | 解码中位 词元/s | 解码变化 | 整段中位 s |
|---|---:|---:|---:|---:|---:|---:|
| [普通父版](cold-gdnhost.json) | 43.604 | 52.723 | — | 28.3505 | — | 10.5438 |
| [共享写入分工](cold-gdntile-result.json) | 45.409 | 54.082 | +1.359 | 29.3987 | +3.70% | 10.2447 |
| [配对输出](cold-gdnvec-result.json) | 45.056 | 53.794 | +1.072 | 29.3193 | +3.42% | 10.2690 |
| [八块复用](cold-gdnstrip-result.json) | 46.581 | 55.288 | +2.565 | 29.2876 | +3.31% | 10.2849 |

四次首条保存后，共享前缀缓存的磁盘记账均为 1,131,884,544 字节。
记账取对齐大小和实际分配量的较大值。下表分列客户端首词时间与服务内保存计时。
最后一列用两版首词差减去保存差，仍包含主机调度、其他推理和传输开销。

| 实现 | 保存 ms | 相对父版首词增量 ms | 扣除保存增量后 ms |
|---|---:|---:|---:|
| 普通父版 | 1002.367 | — | — |
| 共享写入分工 | 2262.090 | 1804.740 | 545.017 |
| 配对输出 | 1938.693 | 1451.942 | 515.616 |
| 八块复用 | 3430.623 | 2976.461 | 548.205 |

两次前缀命中的整段时间均缩短，首词仍比各自父版多用约 7～27 毫秒。
每组只有一个未命中样本。差分不能证明是哪一个内核或设备部件导致变化。
下一步优先按分段计时区分多行投影、前缀保存与其余时间，再决定是否继续
使用同一份重排权重。普通路径仍是优化对象。

## 版本与复核

[工具版本](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/tree/dac0a31172d98041a36bea7583e7bd5d1a7cd7d6)
固定为 `dac0a3117`。每次独占上限 320 秒。引擎父提交
`2844598b1` 和实测程序的源码 `9652fd923` 在 `src`、
`include`、`CMakeLists.txt`、`tools/verify` 一致。首个对照直接使用保留的
`48b3271a1`。所有工作区和程序的完整身份见对应记录和 `-modes.json`。

| 先导 | 引擎提交 | 工作区 | 程序 SHA-256 前缀 | 独占秒 | NVML 采样 |
|---|---|---|---|---:|---:|
| 严格父版 | [2844598b1](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/2844598b14037f140fdc9f5cf99cfe8a7884cdab) | `e0332fd81` | `48b3271a1` | 109.03 | 109 |
| [分工](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8231884188) | [f461f54e0](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/f461f54e083a9d214147bfec1d8362d019fb2003) | `0a432cf0e` | `90c30542b` | 110.11 | 110 |
| [配对](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8231955994) | [9026e9dc0](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/9026e9dc0cb99fb2e15af5debe2024121fafa4f9) | `b3810280d` | `c27b6f5bb` | 110.22 | 110 |
| [复用](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232023539) | [351bb3cd6](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/351bb3cd6cdf8280638b425a8cdb999374f363b1) | `346a43271` | `e1ba14241` | 111.12 | 111 |

1. 沿用上次单行异步搬运与设备内布局，多行每个线程束处理八行各四个通道包。
2. [配对方案](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8231940446)
   用 `__ffma2_rn` 同时更新相邻两列。没有沿 K 交叉相加。
3. [复用方案](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8232009570)
   恢复第一项标量计算，相邻八个线程块处理相同输入的不同列。
   仅调整网格映射，未假定缓存一定命中。

[静态指令记录](instructions.json)取各实测程序的 `cuobjdump --dump-sass`
输出，经 `c++filt` 选择唯一的 `ProjectTile<true>`。取各指令地址后至第一个
分号前的去首尾空白文本，用换行符拼接，不加末尾换行，记录 SHA-256。
三者均有 512 条以 `FFMA ` 开头的指令。配对写法未减少此计数。
这是静态观察，未测量执行时指令条数或硬件吞吐。

四份租约均由 `tools/evalscope/gpu_exclusive.py --compute-backend nvml --nvml-session`
持有。采样中各次 HTTP 窗口仅有本服务 GPU 进程，无法排除短于采样间隔的干扰。
监控进程均正常回收。各次 CUDA 申请峰值 31,455,653,408 字节，
不代表整机统一内存峰值。启动预留均释放 1,289 项，退出时申请记账清零。

按[独立工作区说明](../../DEVELOPMENT_WORKSPACE.md)准备包含
[工具仓 #103](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/103)
的固定工作区，在该工作区根执行下列离线核对。

```bash
(cd docs/evidence/qwen4-35b-gdn-tiles-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-gdn-tiles-20261231/verify.py
```

正常退出表示记录和停损决定吻合。公开摘录用占位符替代私有路径，
原始运行结果、日志及程序保留在设备上。离线核对无需模型、GPU 或重跑。
本次主线只更新记录、文档和工具版本。研究分支 `codex/35b-gdn-tiles`
保留各次实现。如需撤回本次记录，成对恢复引擎 `2844598b1` 与工具
`dac0a3117`。Flash、rev800 的停机登记和公开发行包保持原状，未做长稳。
