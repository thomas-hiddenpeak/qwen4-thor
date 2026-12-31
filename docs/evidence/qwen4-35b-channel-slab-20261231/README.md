# 35B 普通预填的 32 通道展开

**先导未通过，保留原程序。** 相对[已验收的普通推理](../qwen4-35b-kv-stride-20261231/README.md)，
1K、4K 首词缩短 1.43%、1.27%，均不足 5%。4K 首条整段增加 31.65 毫秒。
[引擎 #1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732)
仍开放。没有将先导收益计入同机 vLLM 或 pico-thor 的进度。

## 设计与边界

此前[16K 分段](../qwen4-35b-hc-stage-20261231/README.md)中，GDN、全注意力、
超连接三类投影合计占层计时 62.43%。本轮仅修改多行宽投影
`ProjectTile` 的片内展开。原来每次展开 8 个输入通道，总共执行四组。
候选让编译器一次看到 32 个通道及对应的共享区偏移。每个线程计算
8 × 8 个点积，仍从小到大逐通道执行 FP32 乘加，最后才舍入为 BF16。
单行推理、BF16 KV、每步实际 Top-K、前缀策略均沿用原实现。
没有改变 Flash、rev800 停机登记或公开发行。

[事前计划](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8246333442) ·
[实测身份](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8246369039) ·
[工具 #161](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/161)

Jetson AGX Thor，SM110a，CUDA 13.3，g++ 14，Release，EvalScope 1.12.0。
RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53` 只读。
单槽、预填上限 8192、长度上限 208896，启动显式指定 `--no-mtp`。
[对照](../qwen4-35b-kv-stride-20261231/pilot-kvstride-modes.json)和
[候选](pilot-slab-modes.json)请求及生效模式均为 `mtp=0`。没有其他投机。

## 客户端结果

第一项测试为流式 HTTP。[对照原件](../qwen4-35b-kv-stride-20261231/pilot-kvstride.json)
和[本次六条请求](pilot-slab.json)的提示、完整输出摘要和缓存路径逐条相符。
1K 实际输入 1006，三条均未命中。4K 实际输入 4075，后两条恢复 4074。
各生成 256 词元。首词取 1K 中位、4K 第一条。普通解码取每条
255 除以整段减首词秒数，再按档取中位。整段中位包含命中。

| 档位 | 程序 | 首词秒 | 解码中位 词元/秒 | 首条整段秒 | 整段中位秒 |
|---|---|---:|---:|---:|---:|
| 1K | 对照 | 0.946303 | 32.8947 | 8.787447 | 8.697483 |
| 1K | 展开 | 0.932759 | 33.0609 | 8.710832 | 8.646553 |
| 4K | 对照 | 3.792240 | 31.6230 | 11.873488 | 8.300996 |
| 4K | 展开 | 3.744072 | 31.7371 | 11.905136 | 8.277119 |

沿用[多行先导门槛](../qwen4-35b-quadstage-20261231/README.md)。
每档未命中首词至少缩短 5%，解码中位不降，首条和中位整段均缩短。
[逐条判定](pilot-slab-result.json)显示 4K 首条首词节省 48.17 毫秒，
首词之后多用 79.82 毫秒。单行代码未修改，三条样本和历史对照不足以
将这次波动归因于预填变更。两档整段中位虽缩短，依然未通过。
停止此候选，未追加长档、数值、质量、五档或自然文本跨参考测试。

[独占租约](pilot-slab-lease.json)限时 520 秒，用时 112.23 秒。
112 次 NVML 采样覆盖了服务请求，守卫和子进程正常退出。采样间隙的
短时干扰无法排除。两版进程 CUDA 申请峰值均为 31,455,653,408 字节，
1,289 项启动预留均释放。该口径不涵盖整机统一内存。

## 编译结果和身份

| 对齐写回 | 静态指令数 | FFMA | LDS.128 | 每线程寄存器 | 每块共享区字节 |
|---|---:|---:|---:|---:|---:|
| [原版](kvstride-code.json) | 960 | 512 | 36 | 127 | 50176 |
| [展开](slab-code.json) | 2576 | 2048 | 132 | 128 | 50176 |

HTTP 后核对两份原始程序，标量和对齐写回均未使用栈或局部内存。
对齐写回的 512 条乘加静态指令原本需要四轮。展开后每片仍需同样
数量的乘加。静态计数不能推断实际执行周期或缓存命中率。

| 身份 | 对照 | 研究版 |
|---|---|---|
| 引擎 | `c28b7c890cb05165d68af79f376fa8be10b3450f` | [`cbfbdaf41`](https://github.com/thomas-hiddenpeak/qwen4-thor/commit/cbfbdaf41f56b2d49a180773c72d9367eb37bbf3) |
| 工作区 | `9a8bc55415f7993db083fb53d0ff6e45d406b520` | `1d08460971c162ce00dd15552166d640189e4b99` |
| 程序 SHA-256 | `4feab92d9e0a14b13e51b9d74e1708c77fe04cf53dd8c9df2540d4dd2713d960` | `8192f6a0f868b613483eb5e8446574c1b45b0509e8e8509f497e79b31913e786` |

研究版基于 `372c423307cb360d481d4b355c3047b0a471ac10`，实测工具
`3afae670acba41a4d7f3e7c34c6acf5b6f2173e6`。相对实测对照，起点仅调整可选 KV
读回流申请被拒绝时的处理及协议标识。两档均未达到启用分段写入的
2 GiB KV 条件。实测对照与研究起点的投影源码相同，未将两份程序认作同一文件。
构建缓存 SHA-256 为 `d756a846ea7894fab09689404b7b49cbd23d4a2d0b13b5fb2a0e2d92802c9c9e`。
研究分支 `codex/35b-channel-slab` 单独保留。切回起点后重建的开发程序
`af220ff8…` 与试验前保留的 `7e0401c3…` 仅在 ELF 的 `.strtab` 有差异。

## 离线复核

在[独立工作区](../../DEVELOPMENT_WORKSPACE.md)使用含
[工具 #162](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/162)
的配套版本。公开摘录已替换设备私有路径。以下两项无需模型及 GPU。

```bash
(cd docs/evidence/qwen4-35b-channel-slab-20261231 && sha256sum -c SHA256SUMS)
python3 -IB docs/evidence/qwen4-35b-channel-slab-20261231/verify.py
```

输出 `no adoption` 表示复算结果与停止决定相符。
本地 Git 已含研究提交时，可加 `--check-sources ENGINE_ROOT`。
有原始两份程序及 cuobjdump 时，加 `--inspect CONTROL CANDIDATE`。
[回执](change-validation.json)记录输入和证据摘要。如需撤回证据和工具版本，
使用上表研究版起点 `372c42330` 与工具 `3afae670a`。生产运行时未替换。
