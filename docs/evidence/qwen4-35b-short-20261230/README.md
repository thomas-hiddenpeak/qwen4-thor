# 35B 单槽投机、预填配对与稀疏解码

[#1732](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732) ·
[工具 #70](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/issues/70) ·
[已验收的无投机基线和同机自然文本对比](../qwen4-35b-hc-20261230/README.md)

三项研究均在先导阶段停止。引擎主线只更新验收工具版本和文档。
没有为这些候选重跑五档、任务质量或自然文本，不能用下表更新同机 vLLM 的比较。
Flash、rev800 登记和设备停机意图保持原样。

## 先导读数

Jetson AGX Thor，RadixArk `b5e5f103d0413640b83981af5b9cb932fd0e6d53`，
单槽、贪心、真实逐步 256 选 8、BF16 KV、常驻专家。每格三次 EvalScope
流式 HTTP 的中位数。固定合成输入为 1,006 和 4,075 词元，输出均为 256。
解码速率逐请求按 255 除以首词后经过的秒数计算。

| 记录 | 输入档 | 首词秒 | 解码词元每秒 | 整段秒 | 判定 |
|---|---|---:|---:|---:|---|
| [pilot-wide](../qwen4-35b-hc-20261230/pilot-wide.json) | 1K | 1.3593 | 23.665 | 12.135 | 研究前基线 |
| pilot-draft | 1K | 1.7334 | 11.301 | 24.298 | 三次均分歧 |
| pilot-four | 1K | 1.6129 | 22.504 | 12.944 | 已修复输出，低于基线 4.91% |
| plain-packed | 1K | 1.3644 | 23.632 | 12.155 | 首词未缩短 |
| [performance](../qwen4-35b-hc-20261230/performance.json) | 1K | 1.3613 | 23.658 | 12.139 | 五档原始基线 |
| pilot-split | 1K | 1.3679 | 23.841 | 12.064 | 解码提高 0.77% |
| performance | 4K | 0.6117 | 22.498 | 11.946 | 五档原始基线 |
| pilot-split | 4K | 0.3125 | 22.827 | 11.474 | 解码提高 1.46% |

4K 仅首次全量预填，首词从 5.3183 秒降至 5.3038 秒。余下两次有前缀复用，
父版有一次恢复较慢。两档六次的输出摘要均与对应基线一致。
按[稀疏注意力的预先约定](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8216289631)，
`5fcf5a86e` 将两个线程块的任务按结果列拆分，4K 解码未达 2%，保留供合批评估。
[预填配对](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8216085502)
`6acf0046a` 保持累加顺序，三次输出相同，首词未达缩短 5% 的门槛。

## 单槽投机为什么没有提速

1. [首轮](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8215635520)
   `47d4ed597` 显式使用全量 head、k=3。pilot-draft 和 diag-draft 均偏离
   无投机结果。监控正常，保留参考比较失败的非零退出。
2. [拒绝边界差分](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8215866900)
   diff-rows 在 `ff1832cdc` 复现首行 GDN 状态分歧。批量归约和单步的计算
   顺序不同。研究分支 `13767f12e` 复用单步计算并逐行保存。diff-gdn
   检查接受 0 至 3 个草稿的情形，共十行目标残差、完整 logits 和每行
   64,536,576 字节的状态逐位相同，四次恢复和后续一步均通过。fix-gdn
   单条 HTTP 恢复原输出，解码 10.587 词元每秒。
3. [四行判定卡](https://github.com/thomas-hiddenpeak/qwen4-thor/issues/1732#issuecomment-8215940510)
   对应[投机分支](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/1b43a83f6ab182d80c288c02f08deba225eddd1e)。
   四行共享投影读取、分派 32 组真实专家。diff-four 复验上述边界通过。
   pilot-four 三次输出与原基线一致，每次 101 轮，接受 0 至 3 个草稿的
   轮数分别为 30、25、11、35。共接受 152/303 个草稿，加上每轮一个
   主模型词元得到 253 个，末尾普通解码 3 个。解码未达提高 5% 且整段更慢。
   进程请求的 CUDA 内存峰值由 31,509,970,464 增至 37,017,659,000 字节。
4. 单条计时 diag-four 每轮草稿、验证、接受和回填分别约 12.95、96.90、
   9.72 毫秒。每轮平均提交 2.505 个词元，按父版速率估算打平需约 106 毫秒，
   三段已占约 120 毫秒。diag-draft 原验证为 212.92 毫秒，但当时输出
   和轮数不同，不能由此计算同序列加速比。

## 独立复核与回退

[十份执行摘要与校验清单](https://github.com/thomas-hiddenpeak/qwen4-thor/tree/25484c0c2c2200aaf367358234064f730e6a8100/docs/evidence/qwen4-35b-short-20261230)
保留原始成败、源码、程序摘要、租约和命令。表中名称加 `.json` 即为文件名。
三次命令失败为 pilot-draft、diag-draft 和 diff-rows，其他七次完成。
将清单和文件置于同一目录，先核对清单本身的 SHA-256
`4a3bbc8b349a37ebea085386e7150f032c47c124885f0ab58e9e8fe9eced773f`，
再运行 `sha256sum -c SHA256SUMS`。逐条核对 `rows` 的输入与输出摘要，
从同档的 `ttft`、`decode_tps`、`latency` 各自取中位数。插桩请求不混入。

引擎父版 `a9c8646e2`。投机实机使用工具 `2affec138`，非投机先导使用
`fd6f649d9`。[工具 #71](https://github.com/thomas-hiddenpeak/qwen4-thor-tools/pull/71)
后续加强逐请求活动校验，离线复核五次投机 HTTP 执行的九条响应及日志。
35B 的 `--mtp --mtp-k 3` 只适用于匹配的独立研究引擎。主线验收传入
`--qwen4-35b`，驱动向服务传递 `--no-mtp`。回退工具时将两处工作流固定版本同步还原至
`fd6f649d97674a696ecfcb25db6d0a308751160b`，无需更改设备。
